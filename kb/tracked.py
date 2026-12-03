"""The tracked list in the private store, synced from VIgil's repository lists.

VIgil (bgschf/VIgil) curates `portwatch.yml` (synced from the PortWatch VI tracker) and
`repos.yml` (added by its maintainer). Every GitHub repository in either list is tracked here,
with `source: vigil`; entries with `source: manual` are the owner's and are never removed. The
sync runs in the private repository and opens a pull request there; nothing here is public.
"""

import urllib.request
from dataclasses import dataclass
from pathlib import Path

import yaml

from kb.private import project_id

VIGIL_LISTS = ("https://raw.githubusercontent.com/bgschf/VIgil/main/portwatch.yml",
               "https://raw.githubusercontent.com/bgschf/VIgil/main/repos.yml")
TRACKED_FILE = "tracked.yml"
HEADER = ("# Tracked repositories: synced from VIgil's lists by `python -m kb tracked-sync`.\n"
          "# Add a repository by hand with source: manual; the sync never removes those.\n")
MAX_ENTRIES = 300
_GITHUB_PREFIXES = ("https://github.com/", "http://github.com/", "github.com/", "www.github.com/")


class SyncError(ValueError):
    pass


@dataclass(frozen=True)
class SyncResult:
    added: list[str]
    removed: list[str]
    changed: bool


def fetch_yaml(url: str, opener=urllib.request.urlopen) -> dict:
    """The YAML document at `url`; raises OSError or ValueError on failure."""
    request = urllib.request.Request(url, headers={"User-Agent": "vikipedium-sync"})
    with opener(request, timeout=30) as response:
        return yaml.safe_load(response.read().decode("utf-8"))


def _github_id(repo: str) -> str | None:
    """owner/name for a GitHub repository (bare or as a github.com URL); None for other hosts."""
    text = repo.strip()
    lowered = text.lower()
    if "/" in text and "." in text.split("/", 1)[0] and not lowered.startswith(_GITHUB_PREFIXES):
        return None  # another host, such as codefloe.com/owner/name
    return project_id(text)


def select_repos(lists: list[dict]) -> tuple[set[str], list[str]]:
    """(project ids, skipped entries) from VIgil's documents; SyncError when one has no list."""
    selected: set[str] = set()
    skipped: list[str] = []
    for doc in lists:
        repos = doc.get("repos") if isinstance(doc, dict) else None
        if not isinstance(repos, list):
            raise SyncError("a VIgil list has no repos list; refusing to sync")
        for entry in repos:
            repo = str(entry.get("repo", "")) if isinstance(entry, dict) else str(entry)
            if pid := _github_id(repo):
                selected.add(pid)
            else:
                skipped.append(repo)
    return selected, skipped


def _current(private_root: Path) -> list[dict]:
    path = Path(private_root) / TRACKED_FILE
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    repos = data.get("repos") if isinstance(data, dict) else None
    return [e for e in repos or [] if isinstance(e, dict) and project_id(str(e.get("repo", "")))]


def sync(private_root: Path, selected: set[str], today: str, write: bool = True) -> SyncResult:
    """Make the `source: vigil` entries match `selected`; manual entries stay as they are."""
    if not selected:
        raise SyncError("VIgil's lists selected no repository; refusing to empty the tracked list")
    current = _current(private_root)
    by_id = {project_id(str(e["repo"])): e for e in current}
    vigil = {pid for pid, e in by_id.items() if e.get("source") != "manual"}
    added = sorted(selected - set(by_id))
    removed = sorted(vigil - selected)
    limit = max(10, len(vigil) // 4)
    if len(removed) > limit:
        raise SyncError(f"the sync would remove {len(removed)} repositories (limit {limit}); "
                        "check VIgil's lists and remove them by hand if intended")
    kept = {pid: e for pid, e in by_id.items() if pid not in removed}
    for pid in added:
        kept[pid] = {"repo": pid, "source": "vigil", "added": today}
    if len(kept) > MAX_ENTRIES:
        raise SyncError(f"the tracked list would hold {len(kept)} repositories (limit {MAX_ENTRIES})")
    entries = [{"repo": pid, "source": str(e.get("source", "vigil")), "added": str(e.get("added", today))}
               for pid, e in sorted(kept.items())]
    text = HEADER + yaml.safe_dump({"repos": entries}, sort_keys=False, default_flow_style=False)
    path = Path(private_root) / TRACKED_FILE
    changed = not path.is_file() or path.read_text(encoding="utf-8") != text
    if write and changed:
        path.write_text(text, encoding="utf-8", newline="\n")
    return SyncResult(added, removed, changed)
