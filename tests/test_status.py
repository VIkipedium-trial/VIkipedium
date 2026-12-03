from datetime import date
from pathlib import Path

from kb.load import load_findings
from kb.model import Confirmation, Finding, Scope
from kb.status import StatusResult, apply, compute, promotable
from tests.helpers import make_repo, rules

RULES = rules()


def conf(acct, project="owner/alpha", gpu="nvidia", kind="confirm", resolved=False):
    return Confirmation("F-0001", acct, kind, project, "abc1234", gpu, "1.0", resolved, "ok", Path("x.md"))


def finding(status="proposed", gpu=("any",), author="author1"):
    return Finding("F-0001", "t", status, "memory/placement", "owner/alpha", author, Scope(gpu, "any"),
                   None, date(2026, 12, 1), "b", Path("F-0001.md"))


def accounts(n):
    return {f"d{i}" for i in range(n)}


# d0, d1 belong to owner/alpha; d2, d3 to owner/beta; anyone else is an outsider.
MEMBERS = {"owner/alpha": {"d0", "d1"}, "owner/beta": {"d2", "d3"}}


def test_four_from_two_projects_confirms():
    cs = [conf(f"d{i}", gpu="nvidia" if i % 2 else "amd") for i in range(4)]
    assert compute(finding(), cs, accounts(4), MEMBERS, RULES) == StatusResult("confirmed", ("any",))


def test_four_from_one_project_and_an_outsider_confirms():
    members = {"owner/alpha": {"d0", "d1", "d2"}}
    cs = [conf(f"d{i}") for i in range(4)]
    assert compute(finding(), cs, accounts(4), members, RULES).status == "confirmed"


def test_four_outsiders_stay_proposed():
    cs = [conf(f"d{i}") for i in range(4)]
    assert compute(finding(), cs, accounts(4), {}, RULES).status == "proposed"


def test_four_from_one_project_stay_proposed():
    members = {"owner/alpha": accounts(4)}
    cs = [conf(f"d{i}") for i in range(4)]
    assert compute(finding(), cs, accounts(4), members, RULES).status == "proposed"


def test_three_is_not_enough():
    cs = [conf(f"d{i}") for i in range(3)]
    assert compute(finding(), cs, accounts(3), MEMBERS, RULES).status == "proposed"


def test_declared_project_is_not_the_origin():
    members = {"owner/alpha": accounts(4)}
    cs = [conf(f"d{i}", "owner/beta") for i in range(4)]
    assert compute(finding(), cs, accounts(4), members, RULES).status == "proposed"


def test_one_vendor_narrows_scope():
    cs = [conf(f"d{i}", gpu="amd") for i in range(4)]
    assert compute(finding(), cs, accounts(4), MEMBERS, RULES) == StatusResult("confirmed", ("amd",))


def test_author_and_ineligible_do_not_count():
    cs = [conf("author1"), conf("outsider")] + [conf(f"d{i}") for i in range(3)]
    members = {**MEMBERS, "owner/alpha": {"author1", "d0", "d1"}}
    assert compute(finding(), cs, {"author1"} | accounts(3), members, RULES).status == "proposed"


def test_case_variants_count_once():
    cs = [conf("Alice"), conf("alice")] + [conf(f"d{i}") for i in range(2)]
    assert compute(finding(), cs, {"alice"} | accounts(2), MEMBERS, RULES).status == "proposed"


def test_out_of_scope_gpu_ignored():
    cs = [conf(f"d{i}", gpu="amd") for i in range(4)]
    assert compute(finding(gpu=("nvidia",)), cs, accounts(4), MEMBERS, RULES).status == "proposed"


def test_unresolved_dispute_disputes_even_confirmed():
    assert compute(finding("confirmed"), [conf("d1", kind="dispute")], {"d1"}, MEMBERS, RULES).status == "disputed"


def test_dispute_from_ineligible_account_is_ignored():
    assert compute(finding(), [conf("outsider", kind="dispute")], set(), MEMBERS, RULES).status == "proposed"


def test_resolved_dispute_does_not_flip_back():
    result = compute(finding("confirmed"), [conf("d1", kind="dispute", resolved=True)], {"d1"}, MEMBERS, RULES)
    assert result.status == "confirmed"


def test_disputed_and_retired_are_sticky():
    many = [conf(f"d{i}") for i in range(4)]
    for s in ("disputed", "retired"):
        assert compute(finding(s), many, accounts(4), MEMBERS, RULES).status == s


def _confs(gpus):
    return [{"finding": "F-0001", "account": f"d{i}", "gpu": g} for i, g in enumerate(gpus)]


def _repo(tmp_path, gpus, **finding_extra):
    return make_repo(tmp_path, findings=[{"id": "F-0001", **finding_extra}, {"id": "F-0002"}],
                     confirmations=_confs(gpus),
                     members={"owner/alpha": ["d0", "d1"], "owner/beta": ["d2", "d3"]})


def test_apply_rewrites_only_changed_files(tmp_path):
    root = _repo(tmp_path, ["amd", "nvidia", "amd", "nvidia"])
    untouched = (root / "findings/memory/placement/F-0002.md").read_text(encoding="utf-8")
    assert apply(root) == ["F-0001"]
    statuses = {f.id: f.status for f in load_findings(root)}
    assert statuses == {"F-0001": "confirmed", "F-0002": "proposed"}
    assert (root / "findings/memory/placement/F-0002.md").read_text(encoding="utf-8") == untouched


def test_apply_writes_narrowed_scope(tmp_path):
    root = _repo(tmp_path, ["amd"] * 4)
    apply(root)
    f = next(f for f in load_findings(root) if f.id == "F-0001")
    assert (f.status, f.scope.gpu, f.scope.wave) == ("confirmed", ("amd",), "any")


def _cs(gpus):
    return [conf(f"d{i}", gpu=g) for i, g in enumerate(gpus)]


def test_list_scope_counts_only_listed_vendors():
    members = {"owner/alpha": {"d0", "d1"}, "owner/beta": {"d2", "d3", "i0"}}
    cs = _cs(["amd", "nvidia", "amd", "nvidia"]) + [conf("i0", gpu="intel")]
    result = compute(finding(gpu=("amd", "nvidia")), cs, accounts(4) | {"i0"}, members, RULES)
    assert result == StatusResult("confirmed", ("amd", "nvidia"))
    only_intel = [conf(f"i{i}", gpu="intel") for i in range(4)]
    members = {"owner/alpha": {"i0", "i1"}, "owner/beta": {"i2", "i3"}}
    assert compute(finding(gpu=("amd", "nvidia")), only_intel, {f"i{i}" for i in range(4)}, members,
                   RULES).status == "proposed"


def test_list_scope_narrows_to_seen_vendors():
    cs = _cs(["amd"] * 4)
    assert compute(finding(gpu=("amd", "nvidia")), cs, accounts(4), MEMBERS, RULES) == StatusResult("confirmed", ("amd",))


def test_any_with_two_vendors_below_three_narrows_to_both():
    cs = _cs(["nvidia", "amd"] * 2)
    assert compute(finding(), cs, accounts(4), MEMBERS, rules(broad_scope_min_vendors=3)) == StatusResult(
        "confirmed", ("amd", "nvidia"))


def test_apply_writes_single_vendor_as_string(tmp_path):
    root = _repo(tmp_path, ["amd"] * 4)
    apply(root)
    text = (root / "findings/memory/placement/F-0001.md").read_text(encoding="utf-8")
    assert "gpu: amd" in text and "- amd" not in text


def test_apply_keeps_non_ascii_titles_readable(tmp_path):
    root = _repo(tmp_path, ["amd"] * 4, title="Café")
    apply(root)
    text = (root / "findings/memory/placement/F-0001.md").read_text(encoding="utf-8")
    assert "title: Café" in text


def test_apply_writes_multi_vendor_scope_as_list(tmp_path):
    root = _repo(tmp_path, ["amd", "nvidia", "amd", "nvidia"], scope={"gpu": ["nvidia", "amd"], "wave": "any"})
    apply(root)
    text = (root / "findings/memory/placement/F-0001.md").read_text(encoding="utf-8")
    assert "- amd" in text and "- nvidia" in text
    f = next(f for f in load_findings(root) if f.id == "F-0001")
    assert (f.status, f.scope.gpu) == ("confirmed", ("amd", "nvidia"))


def test_two_confirmations_are_promotable():
    cs = [conf("d0", gpu="nvidia"), conf("d1", gpu="nvidia")]
    assert promotable(finding(), cs, accounts(2), MEMBERS, RULES) == StatusResult("confirmed", ("nvidia",))


def test_one_confirmation_is_not():
    assert promotable(finding(), [conf("d0")], accounts(1), MEMBERS, RULES) is None


def test_disputed_is_not_promotable():
    cs = [conf("d0"), conf("d1"), conf("d2", kind="dispute")]
    assert promotable(finding(), cs, accounts(3), MEMBERS, RULES) is None


def test_community_confirmed_is_not_promotable():
    cs = [conf(f"d{i}", gpu="nvidia" if i % 2 else "amd") for i in range(4)]
    assert promotable(finding(), cs, accounts(4), MEMBERS, RULES) is None
