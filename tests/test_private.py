import pytest

from kb.private import EMPTY, Private, load_private, project_id


@pytest.mark.parametrize("text", ["Owner/Repo", "owner/repo", "https://github.com/owner/repo",
                                  "http://www.github.com/Owner/repo/", "www.github.com/owner/repo/",
                                  "owner/repo.git", " owner/repo "])
def test_project_id_normalizes_spellings(text):
    assert project_id(text) == "owner/repo"


@pytest.mark.parametrize("text", ["owner", "a/b/c", "owner/re po", "", "/repo", "owner/",
                                  "codefloe.com/owner/repo", "-owner/repo"])
def test_project_id_rejects_other_text(text):
    assert project_id(text) is None


def test_load_private_reads_tracked_and_members(tmp_path):
    (tmp_path / "tracked.yml").write_text(
        "repos:\n  - repo: Owner/One\n    source: vigil\n    added: 2026-12-02\n"
        "  - repo: owner/two\n    source: manual\n", encoding="utf-8")
    (tmp_path / "members.yml").write_text("owner/one: [Alice, bob]\nowner/gone: [carol]\n",
                                          encoding="utf-8")
    private = load_private(tmp_path)
    assert private.configured
    assert private.tracked == frozenset({"owner/one", "owner/two"})
    assert private.projects() == {"owner/one", "owner/two", "owner/gone"}
    assert private.eligible() == {"alice", "bob", "carol"}
    assert private.is_member("ALICE", "Owner/One")
    assert not private.is_member("alice", "owner/two")


def test_load_private_none_is_empty(tmp_path):
    assert load_private(None) == EMPTY
    assert load_private(tmp_path / "missing") == EMPTY
    assert not EMPTY.configured
    assert EMPTY.projects() == set() and EMPTY.eligible() == set()


def test_store_without_members_file_is_not_configured(tmp_path):
    (tmp_path / "tracked.yml").write_text("repos: []\n", encoding="utf-8")
    assert not load_private(tmp_path).configured


def test_private_is_a_value():
    assert Private(frozenset(), {}, False) == EMPTY


def test_malformed_members_file_is_a_document_error(tmp_path):
    import pytest
    from kb.errors import DocumentError
    (tmp_path / "members.yml").write_text("- a" + chr(10), encoding="utf-8")
    with pytest.raises(DocumentError, match="members.yml"):
        load_private(tmp_path)
