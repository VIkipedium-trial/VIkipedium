import base64
import json
from dataclasses import asdict

import pytest

from kb.changes import Change, classify
from kb.checks import Problem
from kb.cli import main
from kb.gate import Decision, PullRequest, decide
from kb.private import EMPTY, load_private
from kb.seal import generate_keypair, seal
from tests.helpers import NOTE_BODY, NOTE_DEFAULTS, make_private, make_repo, private_for

_PRIVATE_B64, _PUBLIC_B64 = generate_keypair()
KEY, PUBLIC = base64.b64decode(_PRIVATE_B64), base64.b64decode(_PUBLIC_B64)


def sealed(project, account="alice", **extra):
    """A sealed value as `python -m kb seal` prints it."""
    return seal({"project": project, "account": account, **extra}, PUBLIC)

F1 = "findings/memory/placement/F-0001.md"
F2 = "findings/memory/placement/F-0002.md"
C1 = "confirmations/F-0001/{}.md"
ELIGIBLE = {"contributors": ["alice", "bob", "author1"]}


def trees(tmp_path, base=None, merged=None):
    """Two data trees: `base` (main) and `merged` (the PR merged into main)."""
    base = {**ELIGIBLE, **(base or {})}
    merged = base if merged is None else {**ELIGIBLE, **merged}
    (tmp_path / "base").mkdir(parents=True)
    (tmp_path / "merged").mkdir(parents=True)
    return make_repo(tmp_path / "base", **base), make_repo(tmp_path / "merged", **merged)


def pr(author="alice", labels=()):
    return PullRequest(number=7, author=author, labels=frozenset(labels), head_sha="abc123")


def gate(changes, author, base, merged, labels=(), private=None, key=KEY):
    private = load_private(private_for(base)) if private is None else private
    return decide(classify(changes, base, merged), changes, pr(author, labels), base, merged, private, key)


def added(path):
    return [Change("A", path, "100644")]


def modified(path):
    return [Change("M", path, "100644")]


def submission(tmp_path, base=None, **finding):
    base = base or {}
    spec = {"id": "F-0002", "author": "alice", **finding}
    return trees(tmp_path, base, {**base, "findings": [*base.get("findings", []), spec]})


def confirmation(tmp_path, account="alice", finding=None, **conf):
    base = {"findings": [{"id": "F-0001", **(finding or {})}]}
    merged = {**base, "confirmations": [{"account": account, **conf}]}
    return trees(tmp_path, base, merged)


# --- PullRequest ---

def test_pull_request_from_github_json():
    data = {"number": 12, "user": {"login": "Alice"}, "labels": [{"name": "needs-maintainer"}],
            "head": {"sha": "abc123"}}
    assert PullRequest.from_json(data) == PullRequest(12, "Alice", frozenset({"needs-maintainer"}),
                                                      "abc123")


# --- INVALID and validation problems ---

def test_invalid_fails_with_the_problems(tmp_path):
    base, merged = trees(tmp_path)
    d = gate([Change("A", F2, "120000")], "alice", base, merged)
    assert d.action == "fail" and d.kind == "invalid" and "symbolic links" in d.message


def test_problem_in_touched_file_fails(tmp_path):
    base, merged = submission(tmp_path, title=123)
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "fail" and F2 in d.message and "'title' must be a string" in d.message


def test_problem_in_touched_file_fails_even_for_held_kinds(tmp_path):
    base, merged = trees(tmp_path)
    (merged / "CONTRIBUTORS").write_text("not a login!\n", encoding="utf-8")
    d = gate(modified("CONTRIBUTORS"), "alice", base, merged)
    assert d.action == "fail" and d.kind == "governance" and "CONTRIBUTORS" in d.message


def test_problem_outside_the_merged_tree_counts_as_touched(tmp_path, monkeypatch):
    base, merged = submission(tmp_path)
    outside = tmp_path / "elsewhere" / "x.md"
    monkeypatch.setattr("kb.gate.validate_repo", lambda root: [Problem(outside, "unreadable")])
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "fail" and "unreadable" in d.message


def test_problems_in_untouched_files_are_ignored(tmp_path):
    base, merged = submission(tmp_path, {"findings": [{"id": "F-0001", "title": 123}]})
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "merge"


# --- SUBMISSION ---

def test_valid_submission_merges(tmp_path):
    base, merged = submission(tmp_path)
    d = gate(added(F2), "alice", base, merged)
    assert isinstance(d, Decision)
    assert (d.action, d.kind, d.finding, d.labels) == ("merge", "submission", "F-0002", [])


def test_duplicate_id_against_base_fails(tmp_path):
    base = {"findings": [{"id": "F-0002", "topic": "shaders/wave-size"}]}
    base_dir, merged = submission(tmp_path, base)
    d = gate(added(F2), "alice", base_dir, merged)
    assert d.action == "fail"
    assert "id F-0002 is already taken; run `python -m kb next-id` and rename" in d.message


def test_ineligible_submission_is_closed(tmp_path):
    base, merged = submission(tmp_path, author="mallory")
    d = gate(added(F2), "mallory", base, merged)
    assert d.action == "close" and d.labels == []
    assert "CONTRIBUTORS" in d.message and "Access request" in d.message


def test_eligibility_is_read_from_base_not_from_the_pr(tmp_path):
    base, merged = submission(tmp_path, author="mallory")
    (merged / "CONTRIBUTORS").write_text("mallory\n", encoding="utf-8")
    assert gate(added(F2), "mallory", base, merged).action == "close"


def test_member_of_a_tracked_project_is_eligible(tmp_path):
    base, merged = submission(tmp_path, {"members": {"owner/alpha": ["Carol"]}}, author="carol")
    assert gate(added(F2), "CAROL", base, merged).action == "merge"


def test_submission_author_field_must_be_the_pr_author(tmp_path):
    base, merged = submission(tmp_path, author="bob")
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "fail" and "author" in d.message


def test_submission_author_compares_case_insensitively(tmp_path):
    base, merged = submission(tmp_path, author="Alice")
    assert gate(added(F2), "ALICE", base, merged).action == "merge"


def test_submission_status_must_be_proposed(tmp_path):
    base, merged = submission(tmp_path, status="confirmed")
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "fail" and "proposed" in d.message


def test_needs_maintainer_label_holds(tmp_path):
    base, merged = submission(tmp_path)
    d = gate(added(F2), "alice", base, merged, labels={"needs-maintainer"})
    assert d.action == "hold" and d.labels == ["needs-maintainer"]
    assert d.message == "This pull request is held for a maintainer (label needs-maintainer)."


def test_needs_maintainer_label_compares_case_insensitively(tmp_path):
    base, merged = submission(tmp_path)
    d = gate(added(F2), "alice", base, merged, labels={"Needs-Maintainer"})
    assert d.action == "hold" and d.labels == ["needs-maintainer"]


# --- NEW_TOPIC ---

def new_topic(tmp_path, **finding):
    base, merged = submission(tmp_path, topic="memory/new", **finding)
    (merged / "topics.yml").write_text("- memory/placement\n- shaders/wave-size\n- memory/new\n",
                                       encoding="utf-8")
    return base, merged, [*added("findings/memory/new/F-0002.md"), *modified("topics.yml")]


def test_new_topic_holds(tmp_path):
    base, merged, changes = new_topic(tmp_path)
    d = gate(changes, "alice", base, merged)
    assert (d.action, d.kind, d.finding, d.labels) == ("hold", "new-topic", "F-0002", ["new-topic"])


def test_new_topic_from_ineligible_author_is_closed(tmp_path):
    base, merged, changes = new_topic(tmp_path, author="mallory")
    assert gate(changes, "mallory", base, merged).action == "close"


def test_new_topic_with_wrong_status_fails(tmp_path):
    base, merged, changes = new_topic(tmp_path, status="retired")
    assert gate(changes, "alice", base, merged).action == "fail"


# --- CONFIRMATION ---

def test_confirmation_merges(tmp_path):
    base, merged = confirmation(tmp_path)
    d = gate(added(C1.format("alice")), "alice", base, merged)
    assert (d.action, d.kind, d.finding, d.labels) == ("merge", "confirmation", "F-0001", [])


def test_confirmation_from_same_login_other_case_merges(tmp_path):
    base, merged = confirmation(tmp_path)
    assert gate(added(C1.format("alice")), "Alice", base, merged).action == "merge"


def test_confirmation_opened_by_someone_else_fails(tmp_path):
    base, merged = confirmation(tmp_path)
    d = gate(added(C1.format("alice")), "bob", base, merged)
    assert d.action == "fail" and "a confirmation must be opened by the account it names" in d.message


def test_confirmation_from_ineligible_account_is_closed(tmp_path):
    base, merged = confirmation(tmp_path, account="mallory")
    d = gate(added(C1.format("mallory")), "mallory", base, merged)
    assert d.action == "close" and "Access request" in d.message


def test_confirmation_by_the_findings_author_fails(tmp_path):
    base, merged = confirmation(tmp_path, account="author1")
    d = gate(added(C1.format("author1")), "Author1", base, merged)
    assert d.action == "fail" and "author" in d.message


def test_confirmation_of_a_retired_finding_fails(tmp_path):
    base, merged = confirmation(tmp_path, finding={"status": "retired"})
    d = gate(added(C1.format("alice")), "alice", base, merged)
    assert d.action == "fail" and "retired" in d.message


def test_confirmation_with_needs_maintainer_holds(tmp_path):
    base, merged = confirmation(tmp_path)
    d = gate(added(C1.format("alice")), "alice", base, merged, labels={"needs-maintainer"})
    assert d.action == "hold" and d.labels == ["needs-maintainer"]


# --- PROMOTION ---

def promotion(tmp_path, merged_finding):
    confs = [{"account": "alice", "gpu": "nvidia"}, {"account": "bob", "gpu": "nvidia"}]
    base = {"findings": [{"id": "F-0001"}], "confirmations": confs}
    return trees(tmp_path, base, {**base, "findings": [{"id": "F-0001", **merged_finding}]})


def test_promotion_matching_the_count_holds(tmp_path):
    base, merged = promotion(tmp_path, {"status": "confirmed", "scope": {"gpu": "nvidia", "wave": "any"}})
    d = gate(modified(F1), "alice", base, merged)
    assert (d.action, d.kind, d.finding, d.labels) == ("hold", "promotion", "F-0001", ["promotion"])


def test_promotion_with_a_wrong_gpu_fails(tmp_path):
    base, merged = promotion(tmp_path, {"status": "confirmed", "scope": {"gpu": "any", "wave": "any"}})
    assert gate(modified(F1), "alice", base, merged).action == "fail"


def test_promotion_without_enough_confirmations_fails(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "status": "confirmed"}]})
    d = gate(modified(F1), "alice", base, merged)
    assert d.action == "fail" and "not promotable" in d.message


# --- held kinds ---

def test_resolution_holds_as_disputed(tmp_path):
    confs = [{"account": "alice", "kind": "dispute", "resolved": True, "body": "Fails on amd.\n"}]
    base, merged = trees(tmp_path,
                         {"findings": [{"id": "F-0001", "status": "disputed"}], "confirmations": confs},
                         {"findings": [{"id": "F-0001", "status": "retired"}], "confirmations": confs})
    d = gate(modified(F1), "alice", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "resolution", ["disputed"])


def test_governance_holds(tmp_path):
    base, merged = trees(tmp_path)
    (merged / "CONTRIBUTORS").write_text("alice\nbob\nauthor1\ncarol\n", encoding="utf-8")
    d = gate(modified("CONTRIBUTORS"), "alice", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "governance", ["governance"])


def test_rule_change_holds(tmp_path):
    base, merged = trees(tmp_path)
    d = gate(modified("kb/gate.py"), "alice", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "rule-change", ["rule-change"])


# --- CLI ---

def cli_files(tmp_path, author="alice"):
    base, merged = submission(tmp_path)
    (tmp_path / "changes.txt").write_text(f":000000 100644 0000000 1234567 A\t{F2}\n", encoding="utf-8")
    pr_json = {"number": 3, "user": {"login": author}, "labels": [], "head": {"sha": "abc123"}}
    (tmp_path / "pr.json").write_text(json.dumps(pr_json), encoding="utf-8")
    return ["gate", "--base", str(base), "--merged", str(merged), "--private", str(private_for(base)),
            "--changes", str(tmp_path / "changes.txt"), "--pr", str(tmp_path / "pr.json")]


def test_cli_gate_prints_json(tmp_path, capsys):
    assert main(cli_files(tmp_path)) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"action", "kind", "finding", "labels", "message"}
    assert (out["action"], out["kind"], out["finding"]) == ("merge", "submission", "F-0002")
    assert out["labels"] == []


def test_cli_gate_exits_zero_on_close(tmp_path, capsys):
    assert main(cli_files(tmp_path, author="mallory")) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "close"


def test_cli_gate_exits_one_on_bad_json(tmp_path, capsys):
    args = cli_files(tmp_path)
    (tmp_path / "pr.json").write_text("{not json", encoding="utf-8")
    assert main(args) == 1


def test_cli_gate_exits_one_on_missing_file(tmp_path, capsys):
    args = cli_files(tmp_path)
    (tmp_path / "changes.txt").unlink()
    assert main(args) == 1


# --- Digests ---

DIGEST_PATH = "digests/memory/placement.md"


def digest_trees(tmp_path, finding_status="confirmed", **digest):
    base = {"findings": [{"id": "F-0001", "status": finding_status}]}
    return trees(tmp_path, base, {**base, "digests": [digest]})


def test_digest_is_held_for_maintainers(tmp_path):
    base, merged = digest_trees(tmp_path)
    d = gate(added(DIGEST_PATH), "github-actions[bot]", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "digest", ["digest"])


def test_adopted_digest_citing_an_unconfirmed_finding_fails(tmp_path):
    base, merged = digest_trees(tmp_path, finding_status="proposed")
    d = gate(added(DIGEST_PATH), "mallory", base, merged)
    assert d.action == "fail" and "F-0001" in d.message


def test_retired_digest_may_cite_an_unconfirmed_finding(tmp_path):
    base, merged = digest_trees(tmp_path, finding_status="disputed", status="retired")
    assert gate(added(DIGEST_PATH), "m1", base, merged).action == "hold"


def test_invalid_digest_fails(tmp_path):
    base, merged = digest_trees(tmp_path, findings=["F-0042"])
    d = gate(added(DIGEST_PATH), "m1", base, merged)
    assert d.action == "fail" and "F-0042" in d.message


def test_text_change_to_an_under_review_digest_must_set_its_status(tmp_path):
    base = {"findings": [{"id": "F-0001", "status": "confirmed"}],
            "digests": [{"status": "under-review"}]}
    merged = {**base, "digests": [{"status": "under-review", "body": "New text (F-0001).\n"}]}
    b, m = trees(tmp_path, base, merged)
    d = gate(modified(DIGEST_PATH), "github-actions[bot]", b, m)
    assert d.action == "fail" and "under review" in d.message


def test_under_review_digest_may_be_adopted_again(tmp_path):
    base = {"findings": [{"id": "F-0001", "status": "confirmed"}],
            "digests": [{"status": "under-review"}]}
    merged = {**base, "digests": [{"status": "adopted", "body": "New text (F-0001).\n"}]}
    b, m = trees(tmp_path, base, merged)
    assert gate(modified(DIGEST_PATH), "m1", b, m).action == "hold"


def test_digest_may_cite_only_findings_of_its_topic(tmp_path):
    base = {"findings": [{"id": "F-0001", "status": "confirmed"},
                         {"id": "F-0002", "status": "confirmed", "topic": "shaders/wave-size"}]}
    merged = {**base, "digests": [{"findings": ["F-0001", "F-0002"], "body": "A (F-0001), B (F-0002).\n"}]}
    b, m = trees(tmp_path, base, merged)
    d = gate(added(DIGEST_PATH), "m1", b, m)
    assert d.action == "fail" and "F-0002" in d.message


# --- Design Notes ---

NOTE = "design-notes/DN-0001/note.md"
REP = "design-notes/DN-0001/alice.md"
NOTE_BASE = {"members": {"owner/alpha": ["alice"]}, "maintainers": ["bgschf"]}
HOST_HEAP = {"id": "host-visible-heap", "name": "Host-visible heap", "state": "current"}


def note_trees(tmp_path, base_reports=(), merged_reports=({},), base_note=None, merged_note=None):
    base = {**NOTE_BASE, "notes": [base_note or {}], "reports": list(base_reports)}
    merged = {**NOTE_BASE, "notes": [merged_note or base_note or {}], "reports": list(merged_reports)}
    return trees(tmp_path, base, merged)


def test_own_report_by_a_member_merges(tmp_path):
    base, merged = note_trees(tmp_path)
    d = gate(added(REP), "alice", base, merged)
    assert (d.action, d.kind) == ("merge", "report")


def test_own_report_by_a_non_member_is_held(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"account": "bob"},))
    d = gate(added("design-notes/DN-0001/bob.md"), "bob", base, merged)
    assert (d.action, d.labels) == ("hold", ["needs-maintainer"])
    assert "not a member of the stated project" in d.message


def test_needs_maintainer_label_holds_a_report(tmp_path):
    base, merged = note_trees(tmp_path)
    assert gate(added(REP), "alice", base, merged, labels=["needs-maintainer"]).action == "hold"


def test_report_opened_by_someone_else_fails(tmp_path):
    base, merged = note_trees(tmp_path)
    d = gate(added(REP), "bob", base, merged)
    assert d.action == "fail" and "opened by the account it names" in d.message


def test_ineligible_reporter_is_closed(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"account": "carol"},))
    assert gate(added("design-notes/DN-0001/carol.md"), "carol", base, merged).action == "close"


def test_report_author_compares_case_insensitively(tmp_path):
    base, merged = note_trees(tmp_path, ({},), ({"body": "We moved, because of stalls.\n"},))
    assert gate(modified(REP), "Alice", base, merged).action == "merge"


def test_another_account_editing_a_report_fails(tmp_path):
    base, merged = note_trees(tmp_path, ({},), ({"body": "Rewritten.\n"},))
    d = gate(modified(REP), "bob", base, merged)
    assert d.action == "fail" and "only the report's author" in d.message


def test_maintainer_editing_a_report_is_a_redaction(tmp_path):
    base, merged = note_trees(tmp_path, ({},), ({"body": "Redacted.\n"},))
    d = gate(modified(REP), "bgschf", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "report-redaction", ["design-note"])


def test_deleting_own_report_merges(tmp_path):
    base, merged = note_trees(tmp_path, ({},), ())
    assert gate([Change("D", REP, "100644")], "alice", base, merged).action == "merge"


def test_deleting_another_report_fails_or_is_a_redaction(tmp_path):
    base, merged = note_trees(tmp_path, ({},), ())
    assert gate([Change("D", REP, "100644")], "bob", base, merged).action == "fail"
    assert gate([Change("D", REP, "100644")], "bgschf", base, merged).kind == "report-redaction"


def test_report_on_a_retired_note_fails(tmp_path):
    base, merged = note_trees(tmp_path, base_note={"status": "retired"})
    d = gate(added(REP), "alice", base, merged)
    assert d.action == "fail" and "retired" in d.message


def test_report_naming_an_unlisted_option_fails_with_the_instruction(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"uses": "host-visible-heap"},))
    d = gate(added(REP), "alice", base, merged)
    assert d.action == "fail" and "append it to the note's options" in d.message


def test_second_report_of_an_account_in_other_case_fails(tmp_path):
    base, merged = note_trees(tmp_path, base_reports=({"account": "Alice", "file_name": "Alice"},))
    d = gate(added(REP), "alice", base, merged)
    assert d.action == "fail" and "already exists" in d.message


def new_note_trees(tmp_path, base_notes=({},), **note):
    spec = {"id": "DN-0002", "author": "alice", **note}
    merged = {**NOTE_BASE, "notes": [{}, spec], "reports": [{"note": "DN-0002"}]}
    return trees(tmp_path, {**NOTE_BASE, "notes": list(base_notes)}, merged)


NEW_NOTE_CHANGES = [Change("A", "design-notes/DN-0002/note.md", "100644"),
                    Change("A", "design-notes/DN-0002/alice.md", "100644")]


def test_new_note_is_held(tmp_path):
    base, merged = new_note_trees(tmp_path)
    d = gate(NEW_NOTE_CHANGES, "alice", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "new-note", ["design-note"])


def test_new_note_with_a_taken_id_fails(tmp_path):
    base, merged = new_note_trees(tmp_path, base_notes=({}, {"id": "DN-0002"}))
    d = gate(NEW_NOTE_CHANGES, "alice", base, merged)
    assert d.action == "fail" and "next-id --note" in d.message


def test_new_note_author_must_be_the_pr_author(tmp_path):
    base, merged = new_note_trees(tmp_path, author="bob")
    assert gate(NEW_NOTE_CHANGES, "alice", base, merged).action == "fail"


def test_new_note_options_must_be_current(tmp_path):
    options = [{**NOTE_DEFAULTS["options"][0], "state": "superseded", "superseded_by": "tracked-placement"},
               NOTE_DEFAULTS["options"][1]]
    base, merged = new_note_trees(tmp_path, options=options)
    assert gate(NEW_NOTE_CHANGES, "alice", base, merged).action == "fail"


def new_option(tmp_path, option=HOST_HEAP, uses="host-visible-heap"):
    note = {"options": [*NOTE_DEFAULTS["options"], option], "body": NOTE_BODY + "\nAnother way.\n"}
    return note_trees(tmp_path, merged_reports=({"uses": uses},), merged_note=note)


NEW_OPTION_CHANGES = [Change("M", NOTE, "100644"), Change("A", REP, "100644")]


def test_new_option_is_held(tmp_path):
    base, merged = new_option(tmp_path)
    d = gate(NEW_OPTION_CHANGES, "alice", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "new-option", ["design-note"])


def test_new_option_must_be_current(tmp_path):
    base, merged = new_option(tmp_path, {**HOST_HEAP, "state": "superseded",
                                         "superseded_by": "tracked-placement"})
    d = gate(NEW_OPTION_CHANGES, "alice", base, merged)
    assert d.action == "fail" and "current" in d.message


def test_new_option_must_be_named_by_the_report(tmp_path):
    base, merged = new_option(tmp_path, uses="tracked-placement")
    d = gate(NEW_OPTION_CHANGES, "alice", base, merged)
    assert d.action == "fail" and "named by the report" in d.message


def test_new_option_with_another_accounts_report_fails(tmp_path):
    base, merged = new_option(tmp_path)
    assert gate(NEW_OPTION_CHANGES, "bob", base, merged).action == "fail"


def test_note_change_is_held(tmp_path):
    note = {"options": [{**NOTE_DEFAULTS["options"][0], "name": "Mirrored copies (both sides)"},
                        NOTE_DEFAULTS["options"][1]]}
    base, merged = note_trees(tmp_path, merged_reports=(), merged_note=note)
    d = gate(modified(NOTE), "bgschf", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "note-change", ["design-note"])


def test_note_change_removing_an_option_id_fails(tmp_path):
    note = {"options": [NOTE_DEFAULTS["options"][0], {**NOTE_DEFAULTS["options"][1], "id": "tracked"}]}
    base, merged = note_trees(tmp_path, merged_reports=(), merged_note=note)
    d = gate(modified(NOTE), "bgschf", base, merged)
    assert d.action == "fail" and "tracked-placement" in d.message


def test_note_change_of_author_fails(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=(), merged_note={"author": "bgschf"})
    d = gate(modified(NOTE), "bgschf", base, merged)
    assert d.action == "fail" and "author" in d.message


def test_new_option_from_a_non_member_is_flagged(tmp_path):
    note = {"options": [*NOTE_DEFAULTS["options"], HOST_HEAP], "body": NOTE_BODY + "\nAnother way.\n"}
    base, merged = note_trees(tmp_path, merged_reports=({"account": "bob", "uses": "host-visible-heap"},),
                              merged_note=note)
    changes = [Change("M", NOTE, "100644"), Change("A", "design-notes/DN-0001/bob.md", "100644")]
    d = gate(changes, "bob", base, merged)
    assert (d.action, d.kind, d.labels) == ("hold", "new-option", ["design-note", "needs-maintainer"])
    assert "not a member of the stated project" in d.message


def test_new_note_from_a_non_member_is_flagged(tmp_path):
    base, merged = new_note_trees(tmp_path)
    make_private(private_for(base), members={"owner/alpha": ["someone"]})
    d = gate(NEW_NOTE_CHANGES, "alice", base, merged)
    assert d.labels == ["design-note", "needs-maintainer"] and "not a member of the stated project" in d.message


def test_unlisted_option_message_does_not_echo_untrusted_text(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"uses": "@everyone [x](https://evil.example)"},))
    d = gate(added(REP), "alice", base, merged)
    assert d.action == "fail" and "@everyone" not in d.message and "evil" not in d.message


# --- the private store and sealed fields ---

def sealed_submission(tmp_path, project="owner/alpha", base=None):
    return submission(tmp_path, base, project=None, sealed=sealed(project))


def test_missing_private_store_fails_closed(tmp_path):
    base, merged = submission(tmp_path)
    d = gate(added(F2), "alice", base, merged, private=EMPTY)
    assert d.action == "fail" and "private store" in d.message


def test_sealed_item_without_key_fails_closed(tmp_path):
    base, merged = sealed_submission(tmp_path)
    d = gate(added(F2), "alice", base, merged, key=None)
    assert d.action == "fail" and "configuration" in d.message


def test_bad_sealed_value_fails_with_reseal_hint(tmp_path):
    other = base64.b64decode(generate_keypair()[1])
    base, merged = submission(tmp_path, project=None, sealed=seal({"project": "owner/alpha"}, other))
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "fail" and "python -m kb seal" in d.message


def test_sealed_submission_merges(tmp_path):
    base, merged = sealed_submission(tmp_path)
    assert gate(added(F2), "alice", base, merged).action == "merge"


@pytest.mark.parametrize("hidden", [True, False])
def test_untracked_project_fails(tmp_path, hidden):
    spec = {"project": None, "sealed": sealed("someone/else")} if hidden else {"project": "someone/else"}
    base, merged = submission(tmp_path, **spec)
    d = gate(added(F2), "alice", base, merged)
    assert d.action == "fail" and "not a tracked project" in d.message


def test_taken_down_project_still_counts(tmp_path):
    base, merged = sealed_submission(tmp_path, project="owner/gone")
    make_private(private_for(base), members={"owner/gone": ["alice"]})
    assert gate(added(F2), "alice", base, merged).action == "merge"


def test_sealed_confirmation_merges(tmp_path):
    base, merged = confirmation(tmp_path, project=None, commit=None,
                                sealed=sealed("owner/beta", commit="abc1234"))
    assert gate(added(C1.format("alice")), "alice", base, merged).action == "merge"


def test_sealed_report_from_non_member_is_held(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"project": None, "sealed": sealed("owner/beta")},))
    d = gate(added(REP), "alice", base, merged)
    assert (d.action, d.labels) == ("hold", ["needs-maintainer"])
    assert "not a member of the stated project" in d.message


def test_sealed_report_from_member_merges(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"project": None, "sealed": sealed("owner/alpha")},))
    assert gate(added(REP), "alice", base, merged).action == "merge"


def test_duplicate_sealed_report_is_rejected_without_naming_it(tmp_path):
    first = {"project": None, "sealed": sealed("owner/alpha")}
    second = {"project": None, "sealed": sealed("owner/alpha"), "file_name": "alice--2"}
    base, merged = note_trees(tmp_path, base_reports=(first,), merged_reports=(first, second))
    d = gate(added("design-notes/DN-0001/alice--2.md"), "alice", base, merged)
    assert d.action == "fail" and "already reported for this project" in d.message
    assert "owner/alpha" not in d.message


def test_second_project_report_merges(tmp_path):
    first = {"project": None, "sealed": sealed("owner/alpha")}
    second = {"project": None, "sealed": sealed("owner/beta"), "file_name": "alice--2"}
    base, merged = note_trees(tmp_path, base_reports=(first,), merged_reports=(first, second))
    make_private(private_for(base), members={"owner/alpha": ["alice"], "owner/beta": ["alice"]})
    assert gate(added("design-notes/DN-0001/alice--2.md"), "alice", base, merged).action == "merge"


def _leak_cases(tmp_path):
    hidden = {"project": None, "sealed": sealed("owner/secret", commit="feedbeef42")}
    yield "untracked", gate(added(F2), "alice", *submission(tmp_path / "a", project=None,
                                                             sealed=hidden["sealed"]))
    base, merged = submission(tmp_path / "b", project=None, sealed=sealed("owner/secret"))
    make_private(private_for(base), members={"owner/secret": ["alice"]})
    yield "merge", gate(added(F2), "alice", base, merged)
    base, merged = confirmation(tmp_path / "c", commit=None, **hidden)
    make_private(private_for(base), members={"owner/secret": ["alice"]})
    yield "confirmation", gate(added(C1.format("alice")), "alice", base, merged)
    base, merged = note_trees(tmp_path / "d", merged_reports=(hidden,))
    make_private(private_for(base), tracked=("owner/secret",), members={"owner/alpha": ["alice"]})
    yield "held report", gate(added(REP), "alice", base, merged)
    base, merged = note_trees(tmp_path / "e", base_reports=(hidden,),
                              merged_reports=(hidden, {**hidden, "file_name": "alice--2"}))
    make_private(private_for(base), members={"owner/secret": ["alice"]})
    yield "duplicate", gate(added("design-notes/DN-0001/alice--2.md"), "alice", base, merged)
    base, merged = sealed_submission(tmp_path / "f", project="owner/secret")
    yield "no key", gate(added(F2), "alice", base, merged, key=None)
    note = {"id": "DN-0002", "author": "alice"}
    base, merged = trees(tmp_path / "g", {**NOTE_BASE, "notes": [{}]},
                         {**NOTE_BASE, "notes": [{}, note], "reports": [{"note": "DN-0002", **hidden}]})
    make_private(private_for(base), tracked=("owner/secret",), members={"owner/alpha": ["alice"]})
    yield "new note", gate(NEW_NOTE_CHANGES, "alice", base, merged)
    option = {"options": [*NOTE_DEFAULTS["options"], HOST_HEAP], "body": NOTE_BODY + "\nAnother way.\n"}
    base, merged = note_trees(tmp_path / "h", merged_reports=({"uses": "host-visible-heap", **hidden},),
                              merged_note=option)
    make_private(private_for(base), tracked=("owner/secret",), members={"owner/alpha": ["alice"]})
    yield "new option", gate([Change("M", NOTE, "100644"), Change("A", REP, "100644")], "alice", base, merged)


def test_no_decision_text_names_a_project(tmp_path):
    for name, decision in _leak_cases(tmp_path):
        text = json.dumps(asdict(decision))
        assert "owner/secret" not in text and "feedbeef42" not in text, name


def test_cli_gate_reads_private_and_env_key(tmp_path, capsys, monkeypatch):
    args = cli_files(tmp_path)
    merged = tmp_path / "merged"
    path = merged / F2
    text = path.read_text(encoding="utf-8").replace("project: owner/alpha", "sealed: " + sealed("owner/alpha"))
    path.write_text(text, encoding="utf-8")
    monkeypatch.setenv("KB_SEAL_KEY", _PRIVATE_B64)
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "merge"
    monkeypatch.delenv("KB_SEAL_KEY")
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "fail"
    no_store = [a for a in args if a not in ("--private", str(private_for(tmp_path / "base")))]
    monkeypatch.setenv("KB_SEAL_KEY", _PRIVATE_B64)
    assert main(no_store) == 0
    assert "private store" in json.loads(capsys.readouterr().out)["message"]


def test_copied_sealed_value_fails_with_reseal_hint(tmp_path):
    bobs = {"account": "bob", "project": None, "sealed": sealed("owner/alpha", account="bob"), "file_name": "bob"}
    copied = {"project": None, "sealed": bobs["sealed"], "file_name": "alice--2"}
    first = {"project": None, "sealed": sealed("owner/alpha")}
    base, merged = note_trees(tmp_path, base_reports=(first, bobs), merged_reports=(first, bobs, copied))
    d = gate(added("design-notes/DN-0001/alice--2.md"), "alice", base, merged)
    assert d.action == "fail" and "python -m kb seal" in d.message
    assert "already reported" not in d.message


def test_shown_duplicate_of_a_sealed_report_without_key_fails_closed(tmp_path):
    first = {"project": None, "sealed": sealed("owner/alpha")}
    second = {"project": "owner/alpha", "file_name": "alice--2"}
    base, merged = note_trees(tmp_path, base_reports=(first,), merged_reports=(first, second))
    d = gate(added("design-notes/DN-0001/alice--2.md"), "alice", base, merged, key=None)
    assert d.action == "fail" and "configuration" in d.message
