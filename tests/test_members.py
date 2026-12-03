import io
import json

import pytest

from kb.members import build_members, github_contributors

PROJECTS = [{"name": "owner/alpha", "repo": "ivall/xcl"}, {"name": "owner/beta", "repo": "a/b"}]


def test_members_from_contributors():
    logins = {"ivall/xcl": ["Zed", "alice"], "a/b": ["Bob"]}
    result = build_members(PROJECTS, lambda repo: logins[repo], {})
    assert result == {"owner/alpha": ["alice", "zed"], "owner/beta": ["bob"]}


def test_sample_logins_are_kept():
    current = {"owner/alpha": ["sample-a", "old"], "owner/beta": []}
    result = build_members(PROJECTS, lambda repo: ["Alice"], current)
    assert result["owner/alpha"] == ["alice", "sample-a"]
    assert result["owner/beta"] == ["alice"]


def test_failed_project_keeps_current_list():
    def contributors(repo):
        if repo == "a/b":
            raise OSError("404")
        return ["alice"]

    current = {"owner/beta": ["sample-d", "kept"]}
    result = build_members(PROJECTS, contributors, current)
    assert result == {"owner/alpha": ["alice"], "owner/beta": ["sample-d", "kept"]}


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
