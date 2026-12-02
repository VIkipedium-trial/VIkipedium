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
    "project": "xcl",
    "author": "author1",
    "scope": {"gpu": "any", "wave": "any"},
    "created": "2026-12-01",
}
FINDING_BODY = "A claim about the layer.\n\nHow to verify: run it.\n"

CONFIRMATION_DEFAULTS = {
    "finding": "F-0001",
    "account": "alice",
    "kind": "confirm",
    "project": "xcl",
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
    "project": "xcl",
    "uses": "tracked-placement",
    "previously": [],
    "updated": "2026-12-02",
}
REPORT_BODY = "In xcl we track placement; it works on NVIDIA cards.\n"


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


def write_document(path: Path, meta: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    front = yaml.safe_dump(meta, sort_keys=False)
    path.write_text(f"---\n{front}---\n{body}", encoding="utf-8")


def make_repo(tmp: Path, findings=(), confirmations=(), contributors=(), members=None, maintainers=(),
              digests=(), notes=(), reports=()) -> Path:
    root = Path(tmp)
    root.mkdir(parents=True, exist_ok=True)
    (root / "rules.yml").write_text(RULES_YML, encoding="utf-8")
    (root / "topics.yml").write_text("- memory/placement\n- shaders/wave-size\n", encoding="utf-8")
    projects = [{"name": n, "repo": f"owner/{n}"} for n in ("xcl", "five-star-recomp", "victory")]
    (root / "tracked-projects.yml").write_text(yaml.safe_dump(projects), encoding="utf-8")
    (root / "members.yml").write_text(yaml.safe_dump(members or {}), encoding="utf-8")
    (root / "CONTRIBUTORS").write_text("".join(f"{c}\n" for c in contributors), encoding="utf-8")
    (root / "MAINTAINERS").write_text("".join(f"{m}\n" for m in maintainers), encoding="utf-8")
    (root / "findings").mkdir(exist_ok=True)
    (root / "confirmations").mkdir(exist_ok=True)

    for spec in findings:
        meta = {**FINDING_DEFAULTS, **spec}
        body = meta.pop("body", FINDING_BODY)
        write_document(root / "findings" / meta["topic"] / f"{meta['id']}.md", meta, body)

    for spec in confirmations:
        meta = {**CONFIRMATION_DEFAULTS, **spec}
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
        meta = {**REPORT_DEFAULTS, **spec}
        body = meta.pop("body", REPORT_BODY)
        name = meta.pop("file_name", f"{str(meta['account']).lower()}--{meta['project']}")
        write_document(root / "design-notes" / meta["note"] / f"{name}.md", meta, body)

    return root
