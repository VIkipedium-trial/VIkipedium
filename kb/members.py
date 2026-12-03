"""The membership snapshot in the private store: who has merged work in each tracked repository.

Add-only: a login stays a member of a project after the repository is blocked (HTTP 451),
deleted or dropped from the tracked list. Removal is a manual owner action. Runs in the private
repository; nothing here is public.
"""

import json
import re
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

import yaml

from kb.private import load_private, project_id

API = "https://api.github.com"
NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
MEMBERS_FILE = "members.yml"
HEADER = ("# Membership snapshot: refreshed by `python -m kb members --write`, add-only.\n"
          "# A login is removed only by hand.\n")


def github_contributors(repo: str, token: str | None, opener=urllib.request.urlopen) -> list[str]:
    """Logins of the human contributors of owner/name; raises OSError or ValueError on failure."""
    url: str | None = f"{API}/repos/{repo}/contributors?per_page=100"
    logins: list[str] = []
    while url:
        request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        with opener(request) as response:
            data = json.load(response)
            link = response.headers.get("Link") or ""
        logins += [str(c["login"]) for c in data if c.get("type") == "User"]
        match = NEXT_LINK.search(link)
        url = match.group(1) if match else None
    return logins


def build_members(projects: list[str], contributors: Callable[[str], list[str]],
                  current: dict[str, list[str]]) -> dict[str, list[str]]:
    """Project id -> sorted lowercased logins: the current lists plus what each project's
    contributors are now. A project that fails (HTTP 451, 404, network) keeps its list."""
    result: dict[str, set[str]] = {}
    for key, logins in current.items():  # hand-edited keys may differ in case or form
        project = project_id(str(key)) or str(key)
        result.setdefault(project, set()).update(str(login).lower() for login in logins or [])
    for project in projects:
        try:
            fetched = {login.lower() for login in contributors(project)}
        except (OSError, ValueError) as exc:  # this runs in the private repository only
            print(f"warning: {project}: {exc}; keeping its current list", file=sys.stderr)
            continue
        result[project] = result.get(project, set()) | fetched
    return {project: sorted(logins) for project, logins in sorted(result.items())}


def run(private_root: Path, token: str | None, write: bool,
        contributors: Callable[[str], list[str]] | None = None) -> int:
    path = Path(private_root) / MEMBERS_FILE
    current = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None) or {}
    members = build_members(sorted(load_private(private_root).tracked),
                            contributors or (lambda repo: github_contributors(repo, token)), current)
    output = HEADER + yaml.safe_dump(members, sort_keys=False, default_flow_style=False)
    if write:
        path.write_text(output, encoding="utf-8", newline="\n")
    else:
        print(f"{len(members)} projects, {sum(map(len, members.values()))} memberships")
    return 0
