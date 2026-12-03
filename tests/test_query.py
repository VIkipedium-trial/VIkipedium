import pytest

from kb.query import find, pending, standing
from tests.helpers import RULES_YML, make_repo


def ids(findings):
    return [f.id for f in findings]


def test_find_all_terms_case_insensitive(tmp_path):
    root = make_repo(tmp_path, findings=[
        {"id": "F-0001", "body": "The wave size matters.\n\nHow to verify: run it.\n"},
        {"id": "F-0002", "body": "A wave of writes.\n\nHow to verify: run it.\n"},
    ])
    assert ids(find(root, ["WAVE", "size"])) == ["F-0001"]


def test_find_matches_title(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "title": "Pipeline cache keys"}])
    assert ids(find(root, ["cache"])) == ["F-0001"]


def test_find_orders_confirmed_first_and_hides_retired(tmp_path):
    root = make_repo(tmp_path, findings=[
        {"id": "F-0001"}, {"id": "F-0002", "status": "confirmed"},
        {"id": "F-0003", "status": "retired"}, {"id": "F-0004", "status": "disputed"},
    ])
    assert ids(find(root, [])) == ["F-0002", "F-0001", "F-0004"]
    assert ids(find(root, [], statuses={"retired"})) == ["F-0003"]


def test_find_topic_filter(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}, {"id": "F-0002", "topic": "shaders/wave-size"}])
    assert ids(find(root, [], topic="shaders/wave-size")) == ["F-0002"]


def test_find_gpu_filter_keeps_any_and_lists(tmp_path):
    root = make_repo(tmp_path, findings=[
        {"id": "F-0001"},
        {"id": "F-0002", "scope": {"gpu": ["nvidia", "amd"], "wave": "any"}},
        {"id": "F-0003", "scope": {"gpu": "intel", "wave": "any"}},
    ])
    assert ids(find(root, [], gpu="amd")) == ["F-0001", "F-0002"]


def test_pending_skips_own_and_already_answered(tmp_path):
    root = make_repo(tmp_path, findings=[
        {"id": "F-0001", "author": "alice"},
        {"id": "F-0002"},
        {"id": "F-0003", "status": "confirmed"},
        {"id": "F-0004"},
    ], confirmations=[{"finding": "F-0002", "account": "alice", "kind": "dispute", "resolved": False}])
    assert ids(pending(root, "Alice")) == ["F-0004"]


def test_pending_gpu_filter(tmp_path):
    root = make_repo(tmp_path, findings=[
        {"id": "F-0001", "scope": {"gpu": "intel", "wave": "any"}}, {"id": "F-0002"}])
    assert ids(pending(root, "bob", gpu="nvidia")) == ["F-0002"]


def test_standing_reasons(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "scope": {"gpu": "nvidia", "wave": "any"}}],
                     confirmations=[
                         {"account": "author1"}, {"account": "stranger"},
                         {"account": "carol", "gpu": "intel"},
                         {"account": "alice"}, {"account": "bob"},
                     ], contributors=["author1", "carol", "alice", "bob"])
    s = standing(root, "F-0001")
    # A clone has no membership list: every merged confirmation was admitted by the gate.
    assert sorted(c.account for c in s.counted) == ["alice", "bob", "stranger"]
    assert sorted((c.account, reason) for c, reason in s.not_counted) == [
        ("author1", "author"), ("carol", "out of scope")]
    assert s.vendors == {"nvidia"} and not hasattr(s, "origins")


def test_standing_lists_open_disputes(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "status": "disputed"}],
                     confirmations=[{"account": "bob", "kind": "dispute", "resolved": False}],
                     contributors=["bob"])
    s = standing(root, "F-0001")
    assert [c.account for c in s.disputes] == ["bob"]
    assert "disputed" in s.next_step


def test_standing_next_step_maintainer_path(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"account": "alice"}, {"account": "bob", "gpu": "amd"}],
                     contributors=["alice", "bob"])
    assert "maintainer path" in standing(root, "F-0001").next_step


def test_standing_next_step_community_uses_rules(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    assert "4 more confirmations" in standing(root, "F-0001").next_step
    (root / "rules.yml").write_text(RULES_YML.replace("community_confirmations: 4",
                                                      "community_confirmations: 5"), encoding="utf-8")
    assert "5 more confirmations" in standing(root, "F-0001").next_step


def test_standing_confirmed(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "status": "confirmed"}])
    assert standing(root, "F-0001").next_step == "confirmed"


def test_standing_unknown_id_raises_keyerror(tmp_path):
    with pytest.raises(KeyError):
        standing(make_repo(tmp_path), "F-0001")


def test_next_step_never_mentions_origins(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], confirmations=[{"account": "alice"}])
    assert "origin" not in standing(root, "F-0001").next_step


def test_show_without_store(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"account": f"d{i}"} for i in range(4)], contributors=[])
    import shutil
    from tests.helpers import private_for
    shutil.rmtree(private_for(root), ignore_errors=True)
    s = standing(root, "F-0001")
    assert len(s.counted) == 4
    assert s.next_step == "meets the community path: the next status run confirms it"
