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


@pytest.mark.parametrize("name,text", [
    ("members.yml", "secret-owner/secret-repo: [alice, bob" + chr(10)),
    ("tracked.yml", "repos:" + chr(10) + "  - repo: secret-owner/secret-repo" + chr(10) + "    source: [x" + chr(10)),
])
def test_store_errors_hold_no_values(tmp_path, name, text):
    from kb.errors import DocumentError
    from tests.helpers import make_private
    store = make_private(tmp_path / "store")
    (store / name).write_text(text, encoding="utf-8")
    with pytest.raises(DocumentError) as exc:
        load_private(store)
    assert "secret" not in str(exc.value) and "alice" not in str(exc.value)


def test_string_logins_are_rejected(tmp_path):
    from kb.errors import DocumentError
    from tests.helpers import make_private
    store = make_private(tmp_path / "store")
    (store / "members.yml").write_text("owner/alpha: alice" + chr(10), encoding="utf-8")
    with pytest.raises(DocumentError):
        load_private(store)


@pytest.mark.parametrize("name,text", [("members.yml", ""), ("tracked.yml", ""),
                                       ("tracked.yml", "- a" + chr(10)), ("tracked.yml", "repos: []" + chr(10))])
def test_empty_or_shapeless_store_is_not_configured(tmp_path, name, text):
    from tests.helpers import make_private
    store = make_private(tmp_path / "store")
    (store / name).write_text(text, encoding="utf-8")
    assert load_private(store).configured is False


def test_member_keys_differing_in_case_are_merged(tmp_path):
    from tests.helpers import make_private
    store = make_private(tmp_path / "store")
    (store / "members.yml").write_text("Owner/Alpha: [a]" + chr(10) + "owner/alpha: [b]" + chr(10), encoding="utf-8")
    assert load_private(store).members["owner/alpha"] == frozenset({"a", "b"})
