"""Who may submit, confirm and dispute."""

from pathlib import Path

from kb.private import Private


def read_logins(path: Path) -> set[str]:
    """Lowercased logins, one per line, with `#` comments stripped (empty when the file is missing)."""
    if not path.is_file():
        return set()
    lines = (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return {line.lower() for line in lines if line}


def load_maintainers(root: Path) -> set[str]:
    return read_logins(Path(root) / "MAINTAINERS")


def load_eligible(root: Path, private: Private) -> set[str]:
    """Lowercased logins from CONTRIBUTORS and from the private membership snapshot."""
    return read_logins(Path(root) / "CONTRIBUTORS") | private.eligible()
