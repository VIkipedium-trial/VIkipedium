"""The status counter: applies the community path and disputes to every Finding."""

from dataclasses import dataclass
from pathlib import Path

from kb import frontmatter
from kb.eligibility import load_eligible
from kb.private import EMPTY
from kb.load import gpu_value, load_confirmations, load_findings, load_members, load_rules
from kb.model import Confirmation, Finding, Rules

STICKY = {"retired", "disputed"}


@dataclass(frozen=True)
class StatusResult:
    status: str
    gpu: tuple[str, ...]


def narrow(scope: tuple[str, ...], vendors: set[str], rules: Rules) -> tuple[str, ...]:
    if scope == ("any",):
        return scope if len(vendors) >= rules.broad_scope_min_vendors else tuple(sorted(vendors))
    return tuple(sorted(set(scope) & vendors))


def _counted(finding: Finding, confirmations: list[Confirmation],
             eligible: set[str]) -> list[Confirmation]:
    author = finding.author.lower()
    return [c for c in confirmations
            if c.finding == finding.id
            and c.account.lower() in eligible
            and c.account.lower() != author]


def _disputed(counted: list[Confirmation]) -> bool:
    return any(c.kind == "dispute" and not c.resolved for c in counted)


def in_scope(finding: Finding, confirmations: list[Confirmation],
             eligible: set[str]) -> dict[str, Confirmation]:
    """Counted confirmations within the Finding's scope, one per login."""
    found: dict[str, Confirmation] = {}
    for c in _counted(finding, confirmations, eligible):
        if c.kind == "confirm" and ("any" in finding.scope.gpu or c.gpu in finding.scope.gpu):
            found.setdefault(c.account.lower(), c)
    return found


def compute(finding: Finding, confirmations: list[Confirmation], eligible: set[str],
            members: dict[str, set[str]], rules: Rules) -> StatusResult:
    current = StatusResult(finding.status, finding.scope.gpu)
    if finding.status in STICKY:
        return current

    if _disputed(_counted(finding, confirmations, eligible)):
        return StatusResult("disputed", finding.scope.gpu)

    if finding.status == "confirmed":
        return current

    confirming = in_scope(finding, confirmations, eligible)
    found = set().union(*(origins(login, members) for login in confirming))
    if (len(confirming) >= rules.community_confirmations
            and len(found) >= rules.community_min_origins):
        vendors = {c.gpu for c in confirming.values()}
        return StatusResult("confirmed", narrow(finding.scope.gpu, vendors, rules))

    return current


def promotable(finding: Finding, confirmations: list[Confirmation], eligible: set[str],
               members: dict[str, set[str]], rules: Rules) -> StatusResult | None:
    """The result of promoting a proposed Finding by the maintainer path, or None."""
    if finding.status != "proposed" or _disputed(_counted(finding, confirmations, eligible)):
        return None
    confirming = in_scope(finding, confirmations, eligible)
    if len(confirming) < rules.maintainer_path_confirmations:
        return None
    if compute(finding, confirmations, eligible, members, rules).status == "confirmed":
        return None
    vendors = {c.gpu for c in confirming.values()}
    return StatusResult("confirmed", narrow(finding.scope.gpu, vendors, rules))


def _write(finding: Finding, result: StatusResult) -> None:
    text = finding.path.read_text(encoding="utf-8")
    meta, _ = frontmatter.parse(text)
    scope = {**(meta.get("scope") or {}), "gpu": gpu_value(result.gpu)}
    updated = frontmatter.update(text, {"status": result.status, "scope": scope})
    finding.path.write_text(updated, encoding="utf-8", newline="\n")


def apply(root: Path, write: bool = True) -> list[str]:
    """Rewrite status and scope.gpu of every Finding whose result changed; return their ids.

    With write=False nothing is written; the ids that would change are returned.
    """
    root = Path(root)
    confirmations = load_confirmations(root)
    eligible = load_eligible(root, EMPTY)
    members = load_members(root)
    rules = load_rules(root)
    changed = []
    for finding in load_findings(root):
        result = compute(finding, confirmations, eligible, members, rules)
        if result == StatusResult(finding.status, finding.scope.gpu):
            continue
        changed.append(finding.id)
        if not write:
            continue
        _write(finding, result)
    return changed


def promotions(root: Path) -> list[str]:
    """Ids of the Findings that the maintainer path could promote now."""
    root = Path(root)
    confirmations, eligible = load_confirmations(root), load_eligible(root, EMPTY)
    members, rules = load_members(root), load_rules(root)
    return [f.id for f in load_findings(root)
            if promotable(f, confirmations, eligible, members, rules)]


def promote(root: Path, finding_id: str) -> bool:
    """Write the promotion into the Finding file; False when it is not promotable."""
    root = Path(root)
    result = None
    for finding in load_findings(root):
        if finding.id == finding_id:
            result = promotable(finding, load_confirmations(root), load_eligible(root, EMPTY),
                                load_members(root), load_rules(root))
            if result:
                _write(finding, result)
    return result is not None
