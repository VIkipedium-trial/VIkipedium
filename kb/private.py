"""The private store: the tracked list and the membership snapshot, kept out of the public repository.

The workflows check the store out next to the trusted main checkout; on a plain clone it is absent
and `load_private` returns `EMPTY`.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from kb.errors import DocumentError
from kb.load import _read_yaml

_URL = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/", re.IGNORECASE)
_ID = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38})/[a-z0-9._-]{1,100}$")


def project_id(text: str) -> str | None:
    """The lowercased `owner/repo` of a GitHub repository, from `owner/repo` or its URL; None otherwise."""
    value = _URL.sub("", str(text or "").strip()).rstrip("/")
    if value.lower().endswith(".git"):
        value = value[:-4]
    value = value.lower()
    return value if _ID.match(value) and value.split("/")[1] not in {".", ".."} else None


@dataclass(frozen=True)
class Private:
    tracked: frozenset[str]
    members: dict[str, frozenset[str]]
    configured: bool = False

    def projects(self) -> set[str]:
        """Tracked projects and every project the snapshot remembers (also after a take-down)."""
        return set(self.tracked) | set(self.members)

    def is_member(self, login: str, project: str) -> bool:
        return login.lower() in self.members.get(project_id(project) or "", frozenset())

    def eligible(self) -> set[str]:
        return set().union(*self.members.values()) if self.members else set()


EMPTY = Private(frozenset(), {}, False)


def load_private(path: Path | None) -> Private:
    """Read `tracked.yml` and `members.yml` from the store; `EMPTY` when there is no store."""
    if path is None or not Path(path).is_dir():
        return EMPTY
    root = Path(path)
    tracked_file, members_file = root / "tracked.yml", root / "members.yml"
    data = _read_quietly(tracked_file)
    entries = data.get("repos") if isinstance(data, dict) else None
    tracked = frozenset(pid for e in entries if isinstance(e, dict)
                        and (pid := project_id(str(e.get("repo", ""))))) \
        if isinstance(entries, list) else frozenset()
    data = _read_quietly(members_file)
    members: dict[str, frozenset[str]] = {}
    if data is not None:
        if not isinstance(data, dict) or not all(isinstance(v, list | None) for v in data.values()):
            raise DocumentError(members_file, "must map each owner/repo to a list of logins")
        for project, logins in data.items():
            if pid := project_id(str(project)):
                members[pid] = members.get(pid, frozenset()) | {str(login).lower() for login in logins or []}
    # Usable only with a tracked list and a membership mapping: an empty or truncated store
    # would close eligible people, so the gate fails instead.
    return Private(tracked, members, bool(tracked) and isinstance(data, dict))


def _read_quietly(path: Path):
    """The YAML in `path` (None when missing or empty); errors never quote the file."""
    if not path.is_file():
        return None
    try:
        return _read_yaml(path)
    except DocumentError:
        raise DocumentError(path, "cannot be read (not valid YAML)") from None
