"""Builds small repositories on disk for tests."""

import os
import tempfile
from pathlib import Path

import yaml

from kb.model import Rules

FINDING_DEFAULTS = {
    "id": "F-0001",
    "title": "Sample claim",
    "status": "proposed",
    "topic": "memory/placement",
    "project": "owner/alpha",
    "author": "author1",
    "scope": {"gpu": "any", "wave": "any"},
    "created": "2026-12-01",
}
FINDING_BODY = "A claim about the layer.\n\nHow to verify: run it.\n"

CONFIRMATION_DEFAULTS = {
    "finding": "F-0001",
    "account": "alice",
    "kind": "confirm",
    "project": "owner/alpha",
    "commit": "abc1234",
    "gpu": "nvidia",
    "driver": "1.0",
    "resolved": False,
}
CONFIRMATION_BODY = "Works as described.\n"

DIGEST_BODY = "Placement matters (F-0001).\n"

NOTE_DEFAULTS = {
    "id": "DN-0001",
    "title": "Unified memory on a dedicated GPU: mirrored copies or tracked placement?",
    "topic": "memory/placement",
    "author": "author1",
    "status": "open",
    "created": "2026-12-02",
    "options": [
        {"id": "mirrored-copies", "name": "Mirrored copies", "state": "current"},
        {"id": "tracked-placement", "name": "Tracked placement", "state": "current"},
    ],
}
NOTE_BODY = "The console shares one memory pool.\n\nMirrored copies keep both.\n\nTracked placement moves.\n"

REPORT_DEFAULTS = {
    "note": "DN-0001",
    "account": "alice",
    "project": "owner/alpha",
    "uses": "tracked-placement",
    "previously": [],
    "updated": "2026-12-02",
}
REPORT_BODY = "In owner/alpha we track placement; it works on NVIDIA cards.\n"


RULES_YML = (
    "community_confirmations: 4\ncommunity_min_origins: 2\nbroad_scope_min_vendors: 2\n"
    "maintainer_path_confirmations: 2\nmaintainer_approvals: 2\nheld_approvals: 1\nowner: bgschf\n"
    "digest_min_findings: 4\ndigest_min_projects: 3\ndesign_decline_min_projects: 2\n"
)


def rules(**overrides) -> Rules:
    values = {"community_confirmations": 4, "community_min_origins": 2, "broad_scope_min_vendors": 2,
              "maintainer_path_confirmations": 2, "maintainer_approvals": 2, "held_approvals": 1,
              "owner": "bgschf", "digest_min_findings": 4, "digest_min_projects": 3,
              "design_decline_min_projects": 2}
    return Rules(**{**values, **overrides})


def can_symlink() -> bool:
    """Creating symlinks needs privileges on Windows."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "target"
        target.write_text("x", encoding="utf-8")
        try:
            os.symlink(target, Path(tmp) / "link")
        except (OSError, NotImplementedError):
            return False
    return True


def _merged(defaults: dict, spec: dict) -> dict:
    """Defaults overridden by the spec; a None value in the spec leaves the field out."""
    return {k: v for k, v in {**defaults, **spec}.items() if v is not None}


def write_document(path: Path, meta: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    front = yaml.safe_dump(meta, sort_keys=False)
    path.write_text(f"---\n{front}---\n{body}", encoding="utf-8")


TRACKED = ("owner/alpha", "owner/beta", "owner/gamma")


def private_for(root: Path) -> Path:
    """Where make_repo puts the repository's private store: next to it, never inside it."""
    return Path(root).parent / f"{Path(root).name}-private"


def make_private(path: Path, tracked=TRACKED, members=None) -> Path:
    """A private store: tracked.yml and members.yml (project id -> logins)."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    repos = [{"repo": r, "source": "vigil", "added": "2026-12-02"} for r in tracked]
    (path / "tracked.yml").write_text(yaml.safe_dump({"repos": repos}), encoding="utf-8")
    (path / "members.yml").write_text(yaml.safe_dump(members or {}), encoding="utf-8")
    return path


def make_repo(tmp: Path, findings=(), confirmations=(), contributors=(), members=None, maintainers=(),
              digests=(), notes=(), reports=()) -> Path:
    root = Path(tmp)
    root.mkdir(parents=True, exist_ok=True)
    (root / "rules.yml").write_text(RULES_YML, encoding="utf-8")
    (root / "topics.yml").write_text("- memory/placement\n- shaders/wave-size\n", encoding="utf-8")
    make_private(private_for(root), members=members)
    (root / "CONTRIBUTORS").write_text("".join(f"{c}\n" for c in contributors), encoding="utf-8")
    (root / "MAINTAINERS").write_text("".join(f"{m}\n" for m in maintainers), encoding="utf-8")
    (root / "findings").mkdir(exist_ok=True)
    (root / "confirmations").mkdir(exist_ok=True)

    for spec in findings:
        meta = _merged(FINDING_DEFAULTS, spec)
        body = meta.pop("body", FINDING_BODY)
        write_document(root / "findings" / meta["topic"] / f"{meta['id']}.md", meta, body)

    for spec in confirmations:
        meta = _merged(CONFIRMATION_DEFAULTS, spec)
        body = meta.pop("body", CONFIRMATION_BODY)
        login = meta.pop("file_login", meta["account"]).lower()
        write_document(root / "confirmations" / meta["finding"] / f"{login}.md", meta, body)

    for spec in digests:
        meta = {"topic": "memory/placement", "status": "adopted", "findings": ["F-0001"],
                "adopted": "2026-12-02", **spec}
        body = meta.pop("body", DIGEST_BODY)
        write_document(root / "digests" / f"{meta['topic']}.md", meta, body)

    for spec in notes:
        meta = {**NOTE_DEFAULTS, **spec}
        body = meta.pop("body", NOTE_BODY)
        write_document(root / "design-notes" / meta["id"] / "note.md", meta, body)

    for spec in reports:
        meta = _merged(REPORT_DEFAULTS, spec)
        body = meta.pop("body", REPORT_BODY)
        name = meta.pop("file_name", str(meta["account"]).lower())
        write_document(root / "design-notes" / meta["note"] / f"{name}.md", meta, body)

    return root
