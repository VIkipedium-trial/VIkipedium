"""Who may submit, confirm and dispute, and where their confirmations come from."""

from pathlib import Path

from kb.load import load_members

OUTSIDE = "outside"


def read_logins(path: Path) -> set[str]:
    """Lowercased logins, one per line, with `#` comments stripped (empty when the file is missing)."""
    if not path.is_file():
        return set()
    lines = (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return {line.lower() for line in lines if line}


def load_maintainers(root: Path) -> set[str]:
    return read_logins(Path(root) / "MAINTAINERS")


def load_eligible(root: Path) -> set[str]:
    """Lowercased logins from CONTRIBUTORS and from every project in members.yml."""
    root = Path(root)
    eligible: set[str] = set()

    eligible |= read_logins(root / "CONTRIBUTORS")
    for logins in load_members(root).values():
        eligible.update(logins)

    return eligible


def origins(login: str, members: dict[str, set[str]]) -> set[str]:
    """The tracked projects that list the login; accounts in none share the origin "outside"."""
    login = login.lower()
    found = {project for project, logins in members.items() if login in logins}
    return found or {OUTSIDE}
