"""Read repository files into model objects."""

from datetime import date
from pathlib import Path

import yaml

from kb import frontmatter
from kb.errors import DocumentError
from kb.model import Confirmation, Digest, Finding, Rules, Scope


def read_document(path: Path) -> tuple[dict, str]:
    if path.is_symlink():
        raise DocumentError(path, "symbolic links are not allowed")
    try:
        return frontmatter.parse(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise DocumentError(path, str(exc)) from exc


def _read_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DocumentError(path, str(exc)) from exc


def _text(meta: dict, key: str) -> str:
    value = meta.get(key)
    return "" if value is None else str(value)


def _optional(meta: dict, key: str) -> str | None:
    value = meta.get(key)
    return None if value in (None, "") else str(value)


def _date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _gpu(value) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(sorted(str(v) for v in value))
    return ()


def gpu_value(gpu: tuple[str, ...]) -> str | list[str]:
    """A one-item tuple is written as a string, anything else as a list."""
    return gpu[0] if len(gpu) == 1 else list(gpu)


def finding_from(meta: dict, body: str, path: Path) -> Finding:
    scope = meta.get("scope") if isinstance(meta.get("scope"), dict) else {}
    evidence = meta.get("evidence")
    return Finding(
        id=_text(meta, "id"),
        title=_text(meta, "title"),
        status=_text(meta, "status"),
        topic=_text(meta, "topic"),
        project=_text(meta, "project"),
        author=_text(meta, "author"),
        scope=Scope(gpu=_gpu(scope.get("gpu")), wave=str(scope.get("wave", ""))),
        evidence=None if evidence is None else str(evidence),
        created=_date(meta.get("created")),
        body=body,
        path=path,
        sample=meta.get("sample") is True,
        sealed=_optional(meta, "sealed"),
    )


def confirmation_from(meta: dict, body: str, path: Path) -> Confirmation:
    return Confirmation(
        finding=_text(meta, "finding"),
        account=_text(meta, "account"),
        kind=_text(meta, "kind"),
        project=_text(meta, "project"),
        commit=_text(meta, "commit"),
        gpu=_text(meta, "gpu"),
        driver=_text(meta, "driver"),
        resolved=meta.get("resolved") is True,
        body=body,
        path=path,
        sample=meta.get("sample") is True,
        sealed=_optional(meta, "sealed"),
    )


def digest_from(meta: dict, body: str, path: Path) -> Digest:
    cited = meta.get("findings")
    return Digest(
        topic=_text(meta, "topic"),
        status=_text(meta, "status"),
        findings=[str(f) for f in cited] if isinstance(cited, list) else [],
        adopted=_date(meta.get("adopted")),
        body=body,
        path=path,
        sample=meta.get("sample") is True,
    )


def _documents(folder: Path):
    if not folder.is_dir():
        return
    for path in sorted(folder.rglob("*.md")):
        yield path, *read_document(path)


def load_findings(root: Path) -> list[Finding]:
    return [finding_from(m, b, p) for p, m, b in _documents(Path(root) / "findings")]


def load_confirmations(root: Path) -> list[Confirmation]:
    return [confirmation_from(m, b, p) for p, m, b in _documents(Path(root) / "confirmations")]


def load_digests(root: Path) -> list[Digest]:
    return [digest_from(m, b, p) for p, m, b in _documents(Path(root) / "digests")]


REMOVED_RULES = {"community_min_origins", "digest_min_projects"}


def load_rules(root: Path) -> Rules:
    path = Path(root) / "rules.yml"
    data = _read_yaml(path)
    if isinstance(data, dict) and (stale := sorted(set(data) & REMOVED_RULES)):
        raise DocumentError(path, f"rule removed in plan 7: {', '.join(stale)}")
    try:
        return Rules(
            community_confirmations=int(data["community_confirmations"]),
            broad_scope_min_vendors=int(data["broad_scope_min_vendors"]),
            maintainer_path_confirmations=int(data["maintainer_path_confirmations"]),
            maintainer_approvals=int(data["maintainer_approvals"]),
            held_approvals=int(data["held_approvals"]),
            owner=str(data["owner"]).lower(),
            digest_min_findings=int(data["digest_min_findings"]),
            digest_min_authors=int(data["digest_min_authors"]),
            design_decline_min_projects=int(data["design_decline_min_projects"]),
        )
    except (TypeError, KeyError, ValueError) as exc:
        raise DocumentError(path, f"missing or invalid rule: {exc}") from exc


def load_members(root: Path) -> dict[str, set[str]]:
    """Project name -> lowercased logins, from members.yml (empty when the file is missing)."""
    path = Path(root) / "members.yml"
    if not path.is_file():
        return {}
    data = _read_yaml(path) or {}
    return {str(project): {str(login).lower() for login in logins or []}
            for project, logins in data.items()}


def load_topics(root: Path) -> set[str]:
    data = _read_yaml(Path(root) / "topics.yml") or []
    return {str(t) for t in data}


def load_tracked_projects(root: Path) -> list[dict]:
    """The entries of tracked-projects.yml that have a name and a repo."""
    data = _read_yaml(Path(root) / "tracked-projects.yml") or []
    return [p for p in data if isinstance(p, dict) and "name" in p and "repo" in p]


def load_projects(root: Path) -> set[str]:
    data = _read_yaml(Path(root) / "tracked-projects.yml") or []
    return {str(p["name"]) for p in data if isinstance(p, dict) and "name" in p}
