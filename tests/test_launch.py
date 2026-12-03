from kb.launch import sample_leftovers
from tests.helpers import make_repo


def test_launch_check_reports_sample_comment_lines(tmp_path):
    root = make_repo(tmp_path, contributors=["carol  # Sample entry"], maintainers=["bgschf  # sample: trial only"])
    assert sample_leftovers(root) == ["CONTRIBUTORS: carol", "MAINTAINERS: bgschf"]


def test_launch_check_ignores_real_comments(tmp_path):
    root = make_repo(tmp_path, maintainers=["bgschf  # owner"])
    assert sample_leftovers(root) == []


def test_launch_check_lists_sample_digests(tmp_path):
    from kb.launch import sample_leftovers
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], digests=[{"sample": True}])
    assert "digests/memory/placement.md" in sample_leftovers(root)


def test_launch_check_lists_sample_notes(tmp_path):
    root = make_repo(tmp_path, notes=[{"sample": True}], reports=[{"sample": True}])
    leftovers = sample_leftovers(root)
    assert "design-notes/DN-0001/note.md" in leftovers
    assert "design-notes/DN-0001/alice.md" in leftovers
