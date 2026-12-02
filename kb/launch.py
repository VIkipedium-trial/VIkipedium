"""Sample data must be gone before the repository is launched."""

from pathlib import Path

import yaml

from kb.errors import DocumentError
from kb.load import read_document

SAMPLE_PREFIX = "sample-"


def sample_leftovers(root: Path) -> list[str]:
    root = Path(root)
    leftovers = []
    for folder in ("findings", "confirmations", "digests", "design-notes"):
        for path in sorted((root / folder).rglob("*.md")) if (root / folder).is_dir() else []:
            try:
                meta, _ = read_document(path)
            except DocumentError:
                continue
            if meta.get("sample") is True:
                leftovers.append(path.relative_to(root).as_posix())

    for name in ("CONTRIBUTORS", "MAINTAINERS"):
        path = root / name
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                login, _, comment = line.partition("#")
                login = login.strip()
                if login and (login.lower().startswith(SAMPLE_PREFIX) or "sample" in comment.lower()):
                    leftovers.append(f"{name}: {login}")

    members = root / "members.yml"
    if members.is_file():
        text = members.read_text(encoding="utf-8")
        for line in text.splitlines():  # a login kept for a trial carries a "# sample" comment
            entry, _, comment = line.partition("#")
            login = entry.strip().removeprefix("-").strip()
            if login and "sample" in comment.lower():
                leftovers.append(f"members.yml: {login}")
        data = yaml.safe_load(text) or {}
        for project, logins in data.items():
            for login in logins or []:
                if str(login).lower().startswith(SAMPLE_PREFIX):
                    leftovers.append(f"members.yml ({project}): {login}")
    return leftovers
