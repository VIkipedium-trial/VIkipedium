"""Generate members.yml from the contributors of the tracked repositories."""

import json
import re
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

import yaml

from kb.load import load_tracked_projects

API = "https://api.github.com"
NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')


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


def build_members(projects: list[dict], contributors: Callable[[str], list[str]],
                  current: dict) -> dict[str, list[str]]:
    """Project name -> sorted lowercased logins; a project that fails keeps its current list."""
    result: dict[str, list[str]] = {}
    for project in projects:
        name, repo = str(project["name"]), str(project["repo"])
        existing = [str(login) for login in current.get(name) or []]
        try:
            logins = {login.lower() for login in contributors(repo)}
        except (OSError, ValueError) as exc:
            print(f"warning: {repo}: {exc}; keeping the current list for {name}", file=sys.stderr)
            result[name] = existing
            continue
        logins |= {login for login in existing if login.lower().startswith("sample-")}
        result[name] = sorted(logins)
    return result


def render(members: dict[str, list[str]], header: str) -> str:
    return header + yaml.safe_dump(members, sort_keys=False, default_flow_style=False)


def run(root: Path, token: str | None, write: bool,
        contributors: Callable[[str], list[str]] | None = None) -> int:
    path = root / "members.yml"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    header = "".join(line for line in text.splitlines(keepends=True) if line.startswith("#"))
    current = yaml.safe_load(text) or {}
    members = build_members(
        load_tracked_projects(root),
        contributors or (lambda repo: github_contributors(repo, token)), current)
    output = render(members, header)
    if write:
        path.write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 0
