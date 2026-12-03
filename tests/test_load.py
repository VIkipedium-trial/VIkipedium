import pytest

from kb.errors import DocumentError
from kb.load import load_findings, load_rules
from tests.helpers import RULES_YML, make_repo, rules


def test_load_findings_reads_nested_topic_folders(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "topic": "memory/placement"}])
    [f] = load_findings(root)
    assert f.id == "F-0001" and f.scope.gpu == ("any",) and f.path.name == "F-0001.md"


def test_load_rules_reads_thresholds(tmp_path):
    assert load_rules(make_repo(tmp_path)) == rules()


def test_unparseable_file_raises_document_error(tmp_path):
    root = make_repo(tmp_path)
    (root / "findings" / "bad.md").write_text("no frontmatter")
    with pytest.raises(DocumentError):
        load_findings(root)


def test_scope_gpu_string_and_list_load_as_tuples(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "scope": {"gpu": "amd", "wave": "any"}},
                                         {"id": "F-0002", "scope": {"gpu": ["nvidia", "amd"], "wave": "any"}}])
    assert [f.scope.gpu for f in load_findings(root)] == [("amd",), ("amd", "nvidia")]


def test_load_rules_reads_governance_fields(tmp_path):
    root = make_repo(tmp_path)
    (root / "rules.yml").write_text(RULES_YML.replace("owner: bgschf", "owner: BGSCHF"), encoding="utf-8")
    loaded = load_rules(root)
    assert (loaded.maintainer_path_confirmations, loaded.maintainer_approvals, loaded.held_approvals) == (2, 2, 1)
    assert loaded.owner == "bgschf"


def test_load_rules_requires_owner(tmp_path):
    root = make_repo(tmp_path)
    (root / "rules.yml").write_text(RULES_YML.replace("owner: bgschf\n", ""), encoding="utf-8")
    with pytest.raises(DocumentError, match="owner"):
        load_rules(root)


def test_rules_without_origins_load(tmp_path):
    from kb.load import load_rules
    from tests.helpers import rules
    root = make_repo(tmp_path)
    assert load_rules(root) == rules()
    assert rules().digest_min_authors == 3


def test_old_rules_keys_are_rejected(tmp_path):
    import pytest
    from kb.errors import DocumentError
    from kb.load import load_rules
    root = make_repo(tmp_path)
    with (root / "rules.yml").open("a", encoding="utf-8") as f:
        f.write("community_min_origins: 2" + chr(10))
    with pytest.raises(DocumentError, match="community_min_origins"):
        load_rules(root)
