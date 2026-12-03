import pytest
import yaml

from kb.cli import main
from kb.tracked import SyncError, fetch_yaml, select_repos, sync
from tests.helpers import make_private

PORTWATCH = {"source": "https://portwatch-vi.xyz/data/tracker.json",
             "repos": [{"repo": "Owner/Alpha", "added": "2026-12-02", "portwatch": "lab"},
                       {"repo": "owner/beta", "added": "2026-12-02", "portwatch": "tool"},
                       {"repo": "codefloe.com/TrustNo1/Darner", "added": "2026-12-02"}]}
APPROVED = {"repos": [{"repo": "owner/gamma", "added": "2026-12-02"}, {"repo": "owner/beta"}]}


def entries(store):
    data = yaml.safe_load((store / "tracked.yml").read_text(encoding="utf-8"))
    return {e["repo"]: e for e in data["repos"]}


def test_select_unions_both_lists():
    selected, skipped = select_repos([PORTWATCH, APPROVED])
    assert selected == {"owner/alpha", "owner/beta", "owner/gamma"}
    assert skipped == ["codefloe.com/TrustNo1/Darner"]


def test_non_github_entries_are_skipped():
    selected, skipped = select_repos([{"repos": [{"repo": "gitlab.com/a/b"}, {"repo": "nonsense"},
                                                 {"repo": "https://github.com/A/B"}]}])
    assert selected == {"a/b"}
    assert skipped == ["gitlab.com/a/b", "nonsense"]


@pytest.mark.parametrize("doc", [{}, {"repos": None}, {"repos": "a/b"}, ["a/b"]])
def test_missing_repos_list_refuses(doc):
    with pytest.raises(SyncError):
        select_repos([PORTWATCH, doc])


def test_sync_adds_and_removes_vigil_entries(tmp_path):
    store = make_private(tmp_path / "store", tracked=())
    (store / "tracked.yml").write_text(yaml.safe_dump({"repos": [
        {"repo": f"owner/r{i}", "source": "vigil", "added": "2026-12-01"} for i in range(10)]}),
        encoding="utf-8")
    result = sync(store, {f"owner/r{i}" for i in range(1, 10)} | {"owner/new"}, "2026-12-03")
    assert (result.added, result.removed, result.changed) == (["owner/new"], ["owner/r0"], True)
    kept = entries(store)
    assert kept["owner/new"] == {"repo": "owner/new", "source": "vigil", "added": "2026-12-03"}
    assert kept["owner/r1"]["added"] == "2026-12-01"
    assert sync(store, set(kept), "2026-12-04").changed is False


def test_sync_keeps_manual_entries(tmp_path):
    store = make_private(tmp_path / "store", tracked=())
    (store / "tracked.yml").write_text(yaml.safe_dump({"repos": [
        {"repo": "owner/hand", "source": "manual", "added": "2026-12-01"},
        {"repo": "owner/alpha", "source": "vigil", "added": "2026-12-01"}]}), encoding="utf-8")
    result = sync(store, {"owner/alpha", "owner/beta"}, "2026-12-03")
    assert result.removed == [] and entries(store)["owner/hand"]["source"] == "manual"
    sync(store, {"owner/hand", "owner/alpha"}, "2026-12-04")
    assert entries(store)["owner/hand"]["source"] == "manual"


def test_sync_refuses_mass_removal(tmp_path):
    store = make_private(tmp_path / "store", tracked=[f"owner/r{i}" for i in range(60)])
    before = (store / "tracked.yml").read_text(encoding="utf-8")
    with pytest.raises(SyncError, match="remove"):
        sync(store, {f"owner/r{i}" for i in range(40)}, "2026-12-03")  # 20 of 60 > 25 %
    with pytest.raises(SyncError):
        sync(store, set(), "2026-12-03")
    with pytest.raises(SyncError):
        sync(store, {f"owner/n{i}" for i in range(301)} | {f"owner/r{i}" for i in range(60)}, "2026-12-03")
    assert (store / "tracked.yml").read_text(encoding="utf-8") == before


def test_fetch_yaml_sends_user_agent():
    seen = []

    class Response:
        def __init__(self):
            self.body = b"repos: []\n"

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

    def opener(request, timeout=None):
        seen.append(request)
        return Response()

    assert fetch_yaml("https://example.invalid/x.yml", opener=opener) == {"repos": []}
    assert seen[0].get_header("User-agent") == "vikipedium-sync"


def test_cli_tracked_sync_prints_changes(tmp_path, capsys, monkeypatch):
    store = make_private(tmp_path / "store", tracked=("owner/alpha",))
    monkeypatch.setattr("kb.tracked.fetch_yaml", lambda url: PORTWATCH if "portwatch" in url else APPROVED)
    assert main(["tracked-sync", "--private", str(store)], tmp_path) == 0
    out = capsys.readouterr().out
    assert "added owner/beta" in out and "skipped codefloe.com/TrustNo1/Darner" in out
    assert set(entries(store)) == {"owner/alpha"}  # dry run
    assert main(["tracked-sync", "--private", str(store), "--write"], tmp_path) == 0
    assert set(entries(store)) == {"owner/alpha", "owner/beta", "owner/gamma"}
