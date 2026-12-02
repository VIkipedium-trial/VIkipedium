from kb.eligibility import load_eligible, load_maintainers, origins, read_logins
from tests.helpers import make_repo


def test_contributors_and_members_are_eligible(tmp_path):
    root = make_repo(tmp_path, contributors=["# approved", "Carol"], members={"xcl": ["Alice"]})
    assert load_eligible(root) == {"carol", "alice"}


def test_missing_files_mean_nobody(tmp_path):
    root = make_repo(tmp_path)
    (root / "CONTRIBUTORS").unlink(); (root / "members.yml").unlink()
    assert load_eligible(root) == set()


def test_origins():
    members = {"xcl": {"a"}, "victory": {"a", "b"}}
    assert origins("A", members) == {"xcl", "victory"}
    assert origins("z", members) == {"outside"}


def test_read_logins_strips_comments_and_lowercases(tmp_path):
    path = tmp_path / "LOGINS"
    path.write_text("# header\nAlice  # note\n\nbob\n", encoding="utf-8")
    assert read_logins(path) == {"alice", "bob"}
    assert read_logins(tmp_path / "missing") == set()


def test_load_maintainers_reads_file(tmp_path):
    assert load_maintainers(make_repo(tmp_path, maintainers=["Maint1"])) == {"maint1"}
