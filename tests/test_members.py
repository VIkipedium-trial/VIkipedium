import io
import json

import pytest

from urllib.error import HTTPError

import yaml

from kb.members import build_members, github_contributors, run
from tests.helpers import make_private

PROJECTS = ["owner/alpha", "owner/beta"]


def test_members_from_contributors():
    logins = {"owner/alpha": ["Zed", "alice"], "owner/beta": ["Bob"]}
    result = build_members(PROJECTS, lambda repo: logins[repo], {})
    assert result == {"owner/alpha": ["alice", "zed"], "owner/beta": ["bob"]}


def test_members_add_only():
    current = {"owner/alpha": ["old", "Alice"]}
    result = build_members(PROJECTS, lambda repo: ["alice", "new"], current)
    assert result["owner/alpha"] == ["alice", "new", "old"]


def test_unreachable_repo_keeps_members():
    def contributors(repo):
        if repo == "owner/beta":
            raise HTTPError("https://api.github.com/repos/owner/beta/contributors", 451,
                            "Unavailable For Legal Reasons", None, None)
        return ["alice"]

    result = build_members(PROJECTS, contributors, {"owner/beta": ["kept"]})
    assert result == {"owner/alpha": ["alice"], "owner/beta": ["kept"]}


def test_dropped_project_keeps_members():
    result = build_members(["owner/alpha"], lambda repo: ["alice"], {"owner/gone": ["bob"]})
    assert result == {"owner/alpha": ["alice"], "owner/gone": ["bob"]}


def test_run_writes_the_private_store(tmp_path):
    store = make_private(tmp_path / "store", tracked=("owner/alpha",), members={"owner/gone": ["bob"]})
    assert run(store, None, True, contributors=lambda repo: ["Alice"]) == 0
    assert yaml.safe_load((store / "members.yml").read_text(encoding="utf-8")) == {
        "owner/alpha": ["alice"], "owner/gone": ["bob"]}


class FakeResponse(io.BytesIO):
    def __init__(self, data, link=""):
        super().__init__(json.dumps(data).encode())
        self.headers = {"Link": link} if link else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_bots_are_dropped():
    page = [{"login": "alice", "type": "User"}, {"login": "dependabot[bot]", "type": "Bot"}]
    assert github_contributors("a/b", None, opener=lambda req: FakeResponse(page)) == ["alice"]


def test_pagination_follows_link_header_and_sends_token():
    seen = []

    def opener(req):
        seen.append(req)
        if len(seen) == 1:
            return FakeResponse([{"login": "a", "type": "User"}],
                                '<https://api.github.com/next>; rel="next"')
        return FakeResponse([{"login": "b", "type": "User"}])

    assert github_contributors("a/b", "tok", opener=opener) == ["a", "b"]
    assert seen[1].full_url == "https://api.github.com/next"
    assert seen[0].get_header("Authorization") == "Bearer tok"


def test_member_keys_are_normalized_and_merged():
    result = build_members(["owner/alpha"], lambda repo: ["new"], {"Owner/Alpha": ["Old"]})
    assert result == {"owner/alpha": ["new", "old"]}
