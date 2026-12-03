import json

from kb.approvals import ApprovalResult, Review, evaluate, latest_states, reviews_from_json
from kb.changes import (CONFIRMATION, DIGEST, GOVERNANCE, INVALID, NEW_NOTE, NEW_OPTION, NEW_TOPIC,
                        NOTE_CHANGE, PROMOTION, REPORT, RESOLUTION, RULE_CHANGE, SUBMISSION,
                        Classification)
from kb.cli import main
from kb.gate import PullRequest
from tests.helpers import make_repo

MAINTAINERS = ["m1", "m2", "m3", "author1", "bgschf"]
HEAD, OLD = "head5678", "old01234"


def repo(tmp_path, **extra):
    spec = {"findings": [{"id": "F-0001", "author": "author1", "project": "owner/alpha"}],
            "maintainers": MAINTAINERS, **extra}
    return make_repo(tmp_path, **spec)


def pr(author="alice", labels=()):
    return PullRequest(number=7, author=author, labels=frozenset(labels), head_sha=HEAD)


def approved(*logins, commit=HEAD):
    return [Review(login, "APPROVED", f"2026-12-01T10:00:0{i}Z", commit)
            for i, login in enumerate(logins)]


def run(tmp_path, kind, reviews, author="alice", labels=(), finding="F-0001", **extra):
    return evaluate(Classification(kind, finding), pr(author, labels), reviews, repo(tmp_path, **extra))


# --- reviews ---

def test_reviews_from_github_json():
    data = [{"user": {"login": "M1"}, "state": "APPROVED", "submitted_at": "2026-12-01T10:00:00Z",
             "commit_id": HEAD}]
    assert reviews_from_json(data) == [Review("M1", "APPROVED", "2026-12-01T10:00:00Z", HEAD)]


def test_latest_state_wins():
    reviews = [Review("m1", "APPROVED", "2026-12-01T10:00:00Z", HEAD),
               Review("M1", "CHANGES_REQUESTED", "2026-12-01T11:00:00Z", HEAD),
               Review("m2", "APPROVED", "2026-12-01T10:00:00Z", HEAD),
               Review("m2", "COMMENTED", "2026-12-01T11:00:00Z", HEAD)]
    assert latest_states(reviews) == {"m1": "CHANGES_REQUESTED", "m2": "APPROVED"}


def test_latest_state_orders_by_submission_time():
    reviews = [Review("m1", "APPROVED", "2026-12-02T10:00:00Z", HEAD),
               Review("m1", "CHANGES_REQUESTED", "2026-12-01T10:00:00Z", HEAD)]
    assert latest_states(reviews) == {"m1": "APPROVED"}


def test_dismissed_approval_does_not_count(tmp_path):
    reviews = [*approved("m1", "m2"), Review("m2", "DISMISSED", "2026-12-01T12:00:00Z", HEAD)]
    assert latest_states(reviews)["m2"] == "DISMISSED"
    result = run(tmp_path, GOVERNANCE, reviews)
    assert not result.ok and result.approvers == ["m1"]


def test_latest_state_compares_times_not_strings():
    reviews = [Review("m1", "CHANGES_REQUESTED", "2026-12-01T10:00:00Z", HEAD),
               Review("m1", "APPROVED", "2026-12-01T09:30:00-01:00", HEAD)]
    assert latest_states(reviews) == {"m1": "APPROVED"}


def test_approval_on_an_old_commit_does_not_count(tmp_path):
    result = run(tmp_path, GOVERNANCE, [*approved("m1"), *approved("m2", commit=OLD)])
    assert (result.ok, result.approvers) == (False, ["m1"])


def test_approval_on_the_head_commit_counts(tmp_path):
    result = run(tmp_path, GOVERNANCE, approved("m1", "m2"))
    assert (result.ok, result.approvers) == (True, ["m1", "m2"])


def test_approval_without_a_commit_never_counts(tmp_path):
    no_head = PullRequest(number=7, author="alice", labels=frozenset(), head_sha="")
    result = evaluate(Classification(GOVERNANCE), no_head, approved("m1", "m2", commit=""), repo(tmp_path))
    assert (result.ok, result.approvers) == (False, [])


def test_changes_requested_on_an_old_commit_still_cancels(tmp_path):
    reviews = [*approved("m1", "m2"), Review("m2", "CHANGES_REQUESTED", "2026-12-01T12:00:00Z", OLD)]
    assert run(tmp_path, GOVERNANCE, reviews).approvers == ["m1"]


def test_owner_approval_on_an_old_commit_does_not_count(tmp_path):
    result = run(tmp_path, RULE_CHANGE, [*approved("m1", "m2"), *approved("bgschf", commit=OLD)])
    assert (result.ok, result.owner_ok) == (False, False)


def test_pending_review_is_ignored():
    reviews = [*approved("m1"), Review("m1", "PENDING", "", HEAD)]
    assert latest_states(reviews) == {"m1": "APPROVED"}


# --- counting ---

def test_confirmer_approval_does_not_count(tmp_path):
    result = run(tmp_path, PROMOTION, approved("m1", "m2"), confirmations=[{"account": "M2"}])
    assert isinstance(result, ApprovalResult)
    assert (result.ok, result.approvers, result.need) == (False, ["m1"], 2)
    assert result.message == "1 of 2 maintainer approvals"


def test_member_of_source_project_approval_now_counts(tmp_path):
    result = run(tmp_path, PROMOTION, approved("m1", "m2"), members={"owner/alpha": ["M2"]})
    assert (result.ok, result.approvers) == (True, ["m1", "m2"])


def test_promotion_with_two_independent_maintainers_passes(tmp_path):
    result = run(tmp_path, PROMOTION, approved("m1", "m2"), members={"owner/beta": ["m2"]})
    assert result.ok and result.approvers == ["m1", "m2"]
    assert result.message == "2 of 2 maintainer approvals"


def test_finding_author_does_not_count(tmp_path):
    result = run(tmp_path, RESOLUTION, approved("m1", "Author1"))
    assert (result.ok, result.approvers) == (False, ["m1"])


def test_pr_author_does_not_count(tmp_path):
    result = run(tmp_path, GOVERNANCE, approved("m1", "m2"), author="M2")
    assert (result.ok, result.approvers) == (False, ["m1"])


def test_non_maintainer_does_not_count(tmp_path):
    result = run(tmp_path, GOVERNANCE, approved("m1", "bob"))
    assert (result.ok, result.approvers) == (False, ["m1"])


def test_maintainers_are_read_case_insensitively(tmp_path):
    result = run(tmp_path, GOVERNANCE, approved("M1", "m3"))
    assert result.ok and result.approvers == ["m1", "m3"]


def test_rule_change_needs_owner(tmp_path):
    result = run(tmp_path, RULE_CHANGE, approved("m1", "m2"))
    assert (result.ok, result.owner_required, result.owner_ok) == (False, True, False)
    assert result.message == "2 of 2 maintainer approvals; waiting for the owner"


def test_rule_change_with_owner_approval_passes(tmp_path):
    result = run(tmp_path, RULE_CHANGE, approved("m1", "m2", "BGSCHF"))
    assert (result.ok, result.owner_ok) == (True, True)


def test_owner_never_counts_as_a_maintainer_for_rule_changes(tmp_path):
    result = run(tmp_path, RULE_CHANGE, approved("m1", "bgschf"))
    assert (result.ok, result.approvers, result.owner_ok) == (False, ["m1"], True)
    assert result.message == "1 of 2 maintainer approvals; owner approved"
    result = run(tmp_path, RULE_CHANGE, approved("m1", "m2", "bgschf"))
    assert (result.ok, result.approvers, result.owner_ok) == (True, ["m1", "m2"], True)


def test_rule_change_by_owner_counts_owner(tmp_path):
    result = run(tmp_path, RULE_CHANGE, approved("m1", "m2"), author="BgSchf")
    assert (result.ok, result.owner_required, result.owner_ok) == (True, True, True)


def test_rule_change_by_owner_still_needs_other_maintainers(tmp_path):
    result = run(tmp_path, RULE_CHANGE, approved("m1", "bgschf"), author="bgschf")
    assert (result.ok, result.approvers, result.owner_ok) == (False, ["m1"], True)


def test_new_topic_needs_one(tmp_path):
    assert not run(tmp_path, NEW_TOPIC, [], finding="F-0002").ok
    result = run(tmp_path, NEW_TOPIC, approved("m1"), finding="F-0002")
    assert (result.ok, result.need, result.approvers) == (True, 1, ["m1"])
    assert result.message == "1 of 1 maintainer approvals"


def test_held_confirmation_needs_one_not_from_the_findings_author(tmp_path):
    result = run(tmp_path, CONFIRMATION, approved("author1"), labels={"Needs-Maintainer"})
    assert (result.ok, result.need, result.approvers) == (False, 1, [])
    assert run(tmp_path, CONFIRMATION, approved("m1"), labels={"needs-maintainer"}).ok


def test_unheld_submission_has_no_maintainer_approval(tmp_path):
    result = run(tmp_path, SUBMISSION, approved("m1", "m2"), finding="F-0002")
    assert not result.ok and result.message == "no maintainer approval applies"


def test_invalid_fails_naming_the_problems(tmp_path):
    c = Classification(INVALID, None, ["symbolic links are not allowed"])
    result = evaluate(c, pr(), approved("m1", "m2"), repo(tmp_path))
    assert not result.ok and "symbolic links are not allowed" in result.message


def test_promotion_of_a_finding_missing_on_main_fails(tmp_path):
    result = run(tmp_path, PROMOTION, approved("m1", "m2"), finding="F-0009")
    assert not result.ok and "F-0009" in result.message


def test_maintainers_are_read_from_base(tmp_path):
    base = repo(tmp_path)
    result = evaluate(Classification(GOVERNANCE), pr(), approved("m1", "mallory"), base)
    assert not result.ok


# --- CLI ---

def test_cli_approvals_prints_json(tmp_path, capsys):
    (tmp_path / "base").mkdir()
    (tmp_path / "merged").mkdir()
    base = repo(tmp_path / "base")
    merged = repo(tmp_path / "merged")
    (merged / "CONTRIBUTORS").write_text("carol\n", encoding="utf-8")
    (tmp_path / "changes.txt").write_text(":100644 100644 1234567 7654321 M\tCONTRIBUTORS\n",
                                          encoding="utf-8")
    (tmp_path / "pr.json").write_text(json.dumps({"number": 3, "user": {"login": "alice"},
                                                  "labels": [], "head": {"sha": HEAD}}), encoding="utf-8")
    reviews = [{"user": {"login": login}, "state": "APPROVED", "submitted_at": "2026-12-01T10:00:00Z",
                "commit_id": HEAD} for login in ("m1", "m2")]
    (tmp_path / "reviews.json").write_text(json.dumps(reviews), encoding="utf-8")
    args = ["approvals", "--base", str(base), "--merged", str(merged),
            "--changes", str(tmp_path / "changes.txt"), "--pr", str(tmp_path / "pr.json"),
            "--reviews", str(tmp_path / "reviews.json")]
    assert main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"ok": True, "approvers": ["m1", "m2"], "need": 2, "owner_required": False,
                   "owner_ok": False, "message": "2 of 2 maintainer approvals"}

    (tmp_path / "reviews.json").write_text("{bad", encoding="utf-8")
    assert main(args) == 1


def test_rule_change_message_names_the_owner_when_approved(tmp_path):
    result = run(tmp_path, RULE_CHANGE, [], author="bgschf")
    assert result.message == "0 of 2 maintainer approvals; owner approved"


def test_rule_change_message_waits_for_the_owner(tmp_path):
    result = run(tmp_path, RULE_CHANGE, [])
    assert result.message == "0 of 2 maintainer approvals; waiting for the owner"


# --- Digests ---

def test_digest_needs_two_maintainers(tmp_path):
    assert not run(tmp_path / "a", DIGEST, approved("m1"), finding=None).ok
    assert run(tmp_path / "b", DIGEST, approved("m1", "m2"), finding=None).ok


def test_digest_author_does_not_count(tmp_path):
    result = run(tmp_path, DIGEST, approved("m1", "m2"), author="m1", finding=None)
    assert not result.ok and result.approvers == ["m2"]


def test_bot_digest_counts_both_maintainers(tmp_path):
    result = run(tmp_path, DIGEST, approved("m1", "bgschf"), author="github-actions[bot]", finding=None)
    assert result.ok and result.approvers == ["bgschf", "m1"]


# --- Design Notes ---

REP = "design-notes/DN-0001/alice.md"


def note_eval(tmp_path, kind, reviews, author="alice", labels=(), reports=()):
    root = make_repo(tmp_path, maintainers=MAINTAINERS, notes=[{"author": "m3"}], reports=list(reports))
    c = Classification(kind, None, note="DN-0001", report=REP)
    return evaluate(c, pr(author, labels), reviews, root)


def test_new_note_and_new_option_need_one_maintainer_not_the_note_author(tmp_path):
    for kind in (NEW_NOTE, NEW_OPTION):
        assert note_eval(tmp_path / kind, kind, approved("m3")).ok is False
        result = note_eval(tmp_path / f"{kind}-ok", kind, approved("m1"))
        assert (result.ok, result.need) == (True, 1)


def test_note_change_needs_two_maintainers_not_the_author(tmp_path):
    result = note_eval(tmp_path / "a", NOTE_CHANGE, approved("m1", "bgschf"), author="bgschf")
    assert (result.ok, result.approvers, result.need) == (False, ["m1"], 2)
    assert note_eval(tmp_path / "b", NOTE_CHANGE, approved("m1", "m2"), author="bgschf").ok is True


def test_redaction_needs_two_maintainers(tmp_path):
    result = note_eval(tmp_path, REPORT, approved("bgschf", "m1"), author="bgschf", reports=[{}])
    assert (result.ok, result.approvers, result.need) == (False, ["m1"], 2)


def test_held_report_needs_one_maintainer(tmp_path):
    result = note_eval(tmp_path, REPORT, approved("m1"), labels=["needs-maintainer"])
    assert (result.ok, result.need) == (True, 1)


def test_own_report_needs_no_approval(tmp_path):
    assert note_eval(tmp_path, REPORT, approved("m1"), reports=[{}]).ok is False
