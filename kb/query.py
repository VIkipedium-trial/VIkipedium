"""Read-only questions the skills ask: what matches, what is pending, where a Finding stands."""

from dataclasses import dataclass
from pathlib import Path

from kb.eligibility import load_eligible, load_maintainers
from kb.private import EMPTY
from kb.load import load_confirmations, load_findings, load_members, load_rules
from kb.model import Confirmation, Finding
from kb.status import compute, in_scope, promotable

STATUS_ORDER = ("confirmed", "proposed", "disputed", "retired")


@dataclass(frozen=True)
class Standing:
    finding: Finding
    counted: list[Confirmation]
    not_counted: list[tuple[Confirmation, str]]
    disputes: list[Confirmation]
    origins: set[str]
    vendors: set[str]
    next_step: str


@dataclass(frozen=True)
class Eligibility:
    login: str
    eligible: bool
    origins: set[str]
    maintainer: bool


def _sort_key(finding: Finding) -> tuple[int, str]:
    rank = STATUS_ORDER.index(finding.status) if finding.status in STATUS_ORDER else len(STATUS_ORDER)
    return rank, finding.id


def _in_area(finding: Finding, topic: str | None, gpu: str | None) -> bool:
    if topic is not None and finding.topic != topic:
        return False
    return gpu is None or "any" in finding.scope.gpu or gpu.lower() in finding.scope.gpu


def find(root: Path, terms: list[str], statuses: set[str] | None = None,
         topic: str | None = None, gpu: str | None = None) -> list[Finding]:
    """Findings whose title or body holds every term; all statuses but retired by default."""
    wanted = [t.lower() for t in terms]
    found = []
    for f in load_findings(Path(root)):
        if (f.status not in statuses) if statuses is not None else f.status == "retired":
            continue
        text = f"{f.title}\n{f.body}".lower()
        if all(t in text for t in wanted) and _in_area(f, topic, gpu):
            found.append(f)
    return sorted(found, key=_sort_key)


def pending(root: Path, login: str, topic: str | None = None, gpu: str | None = None) -> list[Finding]:
    """Proposed Findings in the area that the login neither wrote nor answered yet."""
    root, login = Path(root), login.lower()
    answered = {c.finding for c in load_confirmations(root) if c.account.lower() == login}
    return sorted((f for f in load_findings(root)
                   if f.status == "proposed" and f.author.lower() != login
                   and f.id not in answered and _in_area(f, topic, gpu)),
                  key=lambda f: f.id)


def hidden_pending(root: Path, login: str, topic: str | None = None, gpu: str | None = None) -> int:
    """Proposed Findings in the area that `pending` leaves out because the login wrote or answered them."""
    in_area = [f for f in load_findings(Path(root)) if f.status == "proposed" and _in_area(f, topic, gpu)]
    return len(in_area) - len(pending(root, login, topic, gpu))


def _plural(n: int, word: str) -> str:
    return f"{n} more {word}" + ("" if n == 1 else "s")


def _next_step(finding, confirmations, eligible, members, rules, counted, found) -> str:
    if finding.status in ("confirmed", "retired"):
        return finding.status
    if finding.status == "disputed" or compute(finding, confirmations, eligible, members,
                                               rules).status == "disputed":
        return "disputed: waiting for a maintainer resolution"
    if compute(finding, confirmations, eligible, members, rules).status == "confirmed":
        return "meets the community path: the next status run confirms it"
    if promotable(finding, confirmations, eligible, members, rules):
        return (f"promotable by the maintainer path "
                f"({rules.maintainer_approvals} maintainer approvals)")
    missing = []
    if len(counted) < rules.community_confirmations:
        missing.append(_plural(rules.community_confirmations - len(counted), "confirmation"))
    if len(found) < rules.community_min_origins:
        missing.append(_plural(rules.community_min_origins - len(found), "origin"))
    step = "needs " + " and ".join(missing) + " for the community path"
    if len(counted) < rules.maintainer_path_confirmations:
        step += (f", or {rules.maintainer_path_confirmations - len(counted)} more for the "
                 f"maintainer path")
    return step


def standing(root: Path, finding_id: str) -> Standing:
    """Where a Finding stands against the rules; KeyError when the id is unknown."""
    root = Path(root)
    finding = next((f for f in load_findings(root) if f.id == finding_id), None)
    if finding is None:
        raise KeyError(finding_id)
    confirmations = load_confirmations(root)
    eligible, members, rules = load_eligible(root, EMPTY), load_members(root), load_rules(root)
    counted_by_login = in_scope(finding, confirmations, eligible)
    counted = list(counted_by_login.values())
    not_counted, disputes = [], []
    for c in (c for c in confirmations if c.finding == finding.id):
        login = c.account.lower()
        if c.kind == "dispute":
            if login in eligible and login != finding.author.lower() and not c.resolved:
                disputes.append(c)
            continue
        if any(c is kept for kept in counted):
            continue
        if login == finding.author.lower():
            reason = "author"
        elif login not in eligible:
            reason = "not eligible"
        elif login in counted_by_login:
            reason = "duplicate account"
        else:
            reason = "out of scope"
        not_counted.append((c, reason))
    found = set().union(*(origins(login, members) for login in counted_by_login))
    vendors = {c.gpu for c in counted}
    return Standing(finding, counted, not_counted, disputes, found, vendors,
                    _next_step(finding, confirmations, eligible, members, rules, counted, found))


def eligibility(root: Path, login: str) -> Eligibility:
    root, lower = Path(root), login.lower()
    eligible = lower in load_eligible(root, EMPTY)
    return Eligibility(login, eligible, origins(lower, load_members(root)) if eligible else set(),
                       lower in load_maintainers(root))
