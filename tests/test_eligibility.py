from kb.eligibility import load_eligible, load_maintainers, read_logins
from kb.private import EMPTY, Private
from tests.helpers import make_repo


def test_eligible_unions_contributors_and_members(tmp_path):
    root = make_repo(tmp_path, contributors=["# approved", "Carol"])
    private = Private(frozenset({"owner/xcl"}), {"owner/xcl": frozenset({"alice"})}, True)
    assert load_eligible(root, private) == {"carol", "alice"}


def test_missing_files_mean_nobody(tmp_path):
    root = make_repo(tmp_path)
    (root / "CONTRIBUTORS").unlink()
    assert load_eligible(root, EMPTY) == set()


def test_read_logins_strips_comments_and_lowercases(tmp_path):
    path = tmp_path / "LOGINS"
    path.write_text("# header\nAlice  # note\n\nbob\n", encoding="utf-8")
    assert read_logins(path) == {"alice", "bob"}
    assert read_logins(tmp_path / "missing") == set()


def test_load_maintainers_reads_file(tmp_path):
    assert load_maintainers(make_repo(tmp_path, maintainers=["Maint1"])) == {"maint1"}
