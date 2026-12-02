import pytest

from kb.changes import (CONFIRMATION, DIGEST, GOVERNANCE, INVALID, NEW_NOTE, NEW_OPTION, NEW_TOPIC,
                        NOTE_CHANGE, PROMOTION, REPORT, RESOLUTION, RULE_CHANGE, SUBMISSION, Change,
                        classify, parse_raw_diff)
from tests.helpers import NOTE_BODY, NOTE_DEFAULTS, make_repo

F1 = "findings/memory/placement/F-0001.md"
F2 = "findings/memory/placement/F-0002.md"
SPLIT = "split this into one pull request per Finding or confirmation"


def trees(tmp_path, base=None, merged=None):
    """Two data trees: `base` (main) and `merged` (the PR merged into main)."""
    base = base or {}
    merged = base if merged is None else merged
    (tmp_path / "base").mkdir()
    (tmp_path / "merged").mkdir()
    return make_repo(tmp_path / "base", **base), make_repo(tmp_path / "merged", **merged)


def one(status, path, mode="100644"):
    return [Change(status, path, mode)]


# --- parse_raw_diff ---

def test_parse_raw_diff():
    text = (":000000 100644 0000000 1234567 A\tfindings/memory/placement/F-0002.md\n"
            ":100644 000000 7654321 0000000 D\tkb/old.py\n")
    assert parse_raw_diff(text) == [Change("A", "findings/memory/placement/F-0002.md", "100644"),
                                    Change("D", "kb/old.py", "100644")]


def test_parse_raw_diff_ignores_blank_lines():
    assert parse_raw_diff("\n:100644 100644 a b M\tMAINTAINERS\n\n") == [Change("M", "MAINTAINERS", "100644")]


def test_parse_raw_diff_rejects_a_malformed_line():
    with pytest.raises(ValueError):
        parse_raw_diff("M\tMAINTAINERS\n")


# --- INVALID: symlinks and submodules ---

def test_symlink_is_invalid(tmp_path):
    base, merged = trees(tmp_path)
    c = classify(one("A", F2, "120000"), base, merged)
    assert c.kind == INVALID and "symbolic links" in c.problems[0]


def test_submodule_is_invalid(tmp_path):
    base, merged = trees(tmp_path)
    c = classify(one("A", "vendor/lib", "160000"), base, merged)
    assert c.kind == INVALID and "submodules" in c.problems[0]


# --- INVALID: mixing and splitting ---

def test_finding_plus_workflow_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0002"}]})
    c = classify([Change("A", F2, "100644"), Change("M", ".github/workflows/gate.yml", "100644")], base, merged)
    assert c.kind == INVALID and c.problems == [SPLIT]


def test_two_findings_are_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0001"}, {"id": "F-0002"}]})
    c = classify([Change("A", F1, "100644"), Change("A", F2, "100644")], base, merged)
    assert c.kind == INVALID and c.problems == [SPLIT]


def test_finding_plus_its_confirmation_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0001"}], "confirmations": [{"account": "alice"}]})
    c = classify([Change("A", F1, "100644"), Change("A", "confirmations/F-0001/alice.md", "100644")],
                 base, merged)
    assert c.kind == INVALID and c.problems == [SPLIT]


def test_finding_plus_contributors_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0002"}], "contributors": ["alice"]})
    c = classify([Change("A", F2, "100644"), Change("M", "CONTRIBUTORS", "100644")], base, merged)
    assert c.kind == INVALID and c.problems == [SPLIT]


# --- SUBMISSION ---

def test_one_added_finding_is_a_submission(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001"}, {"id": "F-0002"}]})
    c = classify(one("A", F2), base, merged)
    assert (c.kind, c.finding, c.problems) == (SUBMISSION, "F-0002", [])


def test_submission_that_does_not_parse_is_invalid(tmp_path):
    base, merged = trees(tmp_path)
    (merged / F2).parent.mkdir(parents=True, exist_ok=True)
    (merged / F2).write_text("no frontmatter\n", encoding="utf-8")
    c = classify(one("A", F2), base, merged)
    assert c.kind == INVALID and "frontmatter" in c.problems[0] and c.problems[0].startswith(F2)


def test_added_file_with_a_wrong_name_under_findings_is_invalid(tmp_path):
    base, merged = trees(tmp_path)
    c = classify(one("A", "findings/memory/placement/notes.md"), base, merged)
    assert c.kind == INVALID and "expected" in c.problems[0]


def test_path_escaping_the_data_folder_is_invalid(tmp_path):
    base, merged = trees(tmp_path)
    c = classify(one("A", "findings/../F-0002.md"), base, merged)
    assert c.kind == INVALID


# --- NEW_TOPIC ---

def add_topic(root, topic):
    path = root / "topics.yml"
    path.write_text(path.read_text(encoding="utf-8") + f"- {topic}\n", encoding="utf-8")


def test_finding_with_its_new_topic_is_new_topic(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0002", "topic": "audio/mixing"}]})
    add_topic(merged, "audio/mixing")
    c = classify([Change("A", "findings/audio/mixing/F-0002.md", "100644"), Change("M", "topics.yml", "100644")],
                 base, merged)
    assert (c.kind, c.finding, c.problems) == (NEW_TOPIC, "F-0002", [])


def test_new_topic_that_adds_another_topic_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0002", "topic": "audio/mixing"}]})
    add_topic(merged, "audio/mixing")
    add_topic(merged, "audio/other")
    c = classify([Change("A", "findings/audio/mixing/F-0002.md", "100644"), Change("M", "topics.yml", "100644")],
                 base, merged)
    assert c.kind == INVALID and "audio/mixing" in c.problems[0]


def test_new_topic_that_removes_a_topic_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0002", "topic": "audio/mixing"}]})
    (merged / "topics.yml").write_text("- memory/placement\n- audio/mixing\n", encoding="utf-8")
    c = classify([Change("A", "findings/audio/mixing/F-0002.md", "100644"), Change("M", "topics.yml", "100644")],
                 base, merged)
    assert c.kind == INVALID


def test_new_topic_for_an_existing_topic_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"findings": [{"id": "F-0002"}]})
    (merged / "topics.yml").write_text("- memory/placement\n- shaders/wave-size\n# c\n", encoding="utf-8")
    c = classify([Change("A", F2, "100644"), Change("M", "topics.yml", "100644")], base, merged)
    assert c.kind == INVALID


# --- CONFIRMATION ---

def test_one_added_confirmation_is_a_confirmation(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001"}], "confirmations": [{"account": "alice"}]})
    c = classify(one("A", "confirmations/F-0001/alice.md"), base, merged)
    assert (c.kind, c.finding, c.problems) == (CONFIRMATION, "F-0001", [])


def test_one_added_dispute_is_a_confirmation(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001"}],
                          "confirmations": [{"account": "bob", "kind": "dispute"}]})
    c = classify(one("A", "confirmations/F-0001/bob.md"), base, merged)
    assert c.kind == CONFIRMATION


def test_added_confirmation_differing_only_in_case_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}], "confirmations": [{"account": "alice"}]},
                         {"findings": [{"id": "F-0001"}],
                          "confirmations": [{"account": "ALICE", "file_login": "x"}]})
    # Only the new file is written to `merged`: a case-insensitive filesystem cannot hold both.
    (merged / "confirmations/F-0001/x.md").rename(merged / "confirmations/F-0001/ALICE.md")
    c = classify(one("A", "confirmations/F-0001/ALICE.md"), base, merged)
    assert c.kind == INVALID and "already exists for F-0001" in c.problems[0]


def test_modified_confirmation_alone_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}], "confirmations": [{"account": "alice"}]},
                         {"findings": [{"id": "F-0001"}], "confirmations": [{"account": "alice", "gpu": "amd"}]})
    assert classify(one("M", "confirmations/F-0001/alice.md"), base, merged).kind == RULE_CHANGE


# --- PROMOTION ---

def test_promotion_is_a_promotion(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "status": "confirmed",
                                        "scope": {"gpu": ["amd", "nvidia"], "wave": "any"}}]})
    c = classify(one("M", F1), base, merged)
    assert (c.kind, c.finding, c.problems) == (PROMOTION, "F-0001", [])


def test_promotion_that_edits_the_body_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "status": "confirmed", "body": "Changed.\n"}]})
    c = classify(one("M", F1), base, merged)
    assert c.kind == INVALID and "promotion" in c.problems[0]


def test_promotion_that_edits_another_field_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "status": "confirmed", "title": "Other"}]})
    assert classify(one("M", F1), base, merged).kind == INVALID


def test_promotion_that_edits_scope_wave_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "status": "confirmed",
                                        "scope": {"gpu": "any", "wave": "32"}}]})
    assert classify(one("M", F1), base, merged).kind == INVALID


def test_edit_without_a_status_change_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "scope": {"gpu": "amd", "wave": "any"}}]})
    assert classify(one("M", F1), base, merged).kind == INVALID


# --- RESOLUTION ---

DISPUTED = {"findings": [{"id": "F-0001", "status": "disputed"}],
            "confirmations": [{"account": "alice"}, {"account": "bob", "kind": "dispute"},
                              {"account": "carol", "kind": "dispute"}]}


def resolved(status="confirmed", logins=("bob", "carol")):
    return {"findings": [{"id": "F-0001", "status": status}],
            "confirmations": [{"account": "alice"}]
            + [{"account": a, "kind": "dispute", "resolved": a in logins} for a in ("bob", "carol")]}


def test_resolution_is_a_resolution(tmp_path):
    base, merged = trees(tmp_path, DISPUTED, resolved())
    changes = [Change("M", F1, "100644"), Change("M", "confirmations/F-0001/bob.md", "100644"),
               Change("M", "confirmations/F-0001/carol.md", "100644")]
    c = classify(changes, base, merged)
    assert (c.kind, c.finding, c.problems) == (RESOLUTION, "F-0001", [])


def test_resolution_that_retires_is_a_resolution(tmp_path):
    base, merged = trees(tmp_path, DISPUTED, resolved("retired"))
    changes = [Change("M", F1, "100644"), Change("M", "confirmations/F-0001/bob.md", "100644"),
               Change("M", "confirmations/F-0001/carol.md", "100644")]
    assert classify(changes, base, merged).kind == RESOLUTION


def test_resolution_leaving_a_dispute_unresolved_is_invalid(tmp_path):
    base, merged = trees(tmp_path, DISPUTED, resolved(logins=("bob",)))
    changes = [Change("M", F1, "100644"), Change("M", "confirmations/F-0001/bob.md", "100644")]
    c = classify(changes, base, merged)
    assert c.kind == INVALID and "carol" in c.problems[0]


def test_resolution_that_edits_a_confirmation_otherwise_is_invalid(tmp_path):
    target = resolved()
    target["confirmations"][1]["gpu"] = "amd"
    base, merged = trees(tmp_path, DISPUTED, target)
    changes = [Change("M", F1, "100644"), Change("M", "confirmations/F-0001/bob.md", "100644"),
               Change("M", "confirmations/F-0001/carol.md", "100644")]
    assert classify(changes, base, merged).kind == INVALID


def test_resolution_back_to_proposed_is_invalid(tmp_path):
    base, merged = trees(tmp_path, DISPUTED, resolved("proposed"))
    changes = [Change("M", F1, "100644"), Change("M", "confirmations/F-0001/bob.md", "100644"),
               Change("M", "confirmations/F-0001/carol.md", "100644")]
    assert classify(changes, base, merged).kind == INVALID


def test_edit_touching_another_findings_confirmation_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, DISPUTED, resolved())
    changes = [Change("M", F1, "100644"), Change("M", "confirmations/F-0003/bob.md", "100644")]
    assert classify(changes, base, merged).kind == RULE_CHANGE


def test_edit_with_an_added_confirmation_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, DISPUTED, resolved())
    changes = [Change("M", F1, "100644"), Change("A", "confirmations/F-0001/dave.md", "100644")]
    assert classify(changes, base, merged).kind == RULE_CHANGE


# --- GOVERNANCE ---

def test_maintainers_and_contributors_are_governance(tmp_path):
    base, merged = trees(tmp_path, {}, {"contributors": ["alice"], "maintainers": ["bob"]})
    c = classify([Change("M", "MAINTAINERS", "100644"), Change("M", "CONTRIBUTORS", "100644")], base, merged)
    assert (c.kind, c.finding, c.problems) == (GOVERNANCE, None, [])


def test_deleting_maintainers_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path)
    assert classify(one("D", "MAINTAINERS"), base, merged).kind == RULE_CHANGE


# --- RULE_CHANGE ---

def test_code_change_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path)
    c = classify([Change("M", "kb/x.py", "100644"), Change("M", "rules.yml", "100644")], base, merged)
    assert (c.kind, c.finding, c.problems) == (RULE_CHANGE, None, [])


def test_maintainers_plus_code_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path)
    c = classify([Change("M", "MAINTAINERS", "100644"), Change("A", "docs/x.md", "100644")], base, merged)
    assert c.kind == RULE_CHANGE


def test_topics_alone_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path)
    add_topic(merged, "audio/mixing")
    assert classify(one("M", "topics.yml"), base, merged).kind == RULE_CHANGE


def test_topic_move_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "topic": "audio/mixing"}]})
    add_topic(merged, "audio/mixing")
    changes = [Change("D", F1, "100644"), Change("A", "findings/audio/mixing/F-0001.md", "100644"),
               Change("M", "topics.yml", "100644")]
    c = classify(changes, base, merged)
    assert (c.kind, c.finding, c.problems) == (RULE_CHANGE, None, [])


def test_two_deleted_findings_are_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}, {"id": "F-0002"}]}, {})
    changes = [Change("D", F1, "100644"), Change("D", F2, "100644")]
    assert classify(changes, base, merged).kind == RULE_CHANGE


def test_modified_finding_plus_workflow_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]},
                         {"findings": [{"id": "F-0001", "title": "Other"}]})
    changes = [Change("M", F1, "100644"), Change("M", ".github/workflows/gate.yml", "100644")]
    assert classify(changes, base, merged).kind == RULE_CHANGE


def test_symlink_in_a_topic_move_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]}, {})
    changes = [Change("D", F1, "100644"), Change("A", "findings/audio/mixing/F-0001.md", "120000")]
    assert classify(changes, base, merged).kind == INVALID


def test_deleting_a_finding_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-0001"}]}, {})
    c = classify(one("D", F1), base, merged)
    assert c.kind == RULE_CHANGE and c.finding is None


def test_five_digit_finding_is_a_submission(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-9999"}]},
                         {"findings": [{"id": "F-9999"}, {"id": "F-10000"}]})
    c = classify(one("A", "findings/memory/placement/F-10000.md"), base, merged)
    assert (c.kind, c.finding, c.problems) == (SUBMISSION, "F-10000", [])


def test_five_digit_confirmation(tmp_path):
    base, merged = trees(tmp_path, {"findings": [{"id": "F-10000"}]},
                         {"findings": [{"id": "F-10000"}],
                          "confirmations": [{"finding": "F-10000", "account": "alice"}]})
    c = classify(one("A", "confirmations/F-10000/alice.md"), base, merged)
    assert (c.kind, c.finding, c.problems) == (CONFIRMATION, "F-10000", [])


# --- Digests ---

D = "digests/memory/placement.md"
CONFIRMED = {"findings": [{"id": "F-0001", "status": "confirmed"}]}


def test_added_digest(tmp_path):
    base, merged = trees(tmp_path, CONFIRMED, {**CONFIRMED, "digests": [{}]})
    assert classify(one("A", D), base, merged).kind == DIGEST


def test_modified_digest(tmp_path):
    base, merged = trees(tmp_path, {**CONFIRMED, "digests": [{}]},
                         {**CONFIRMED, "digests": [{"status": "retired"}]})
    assert classify(one("M", D), base, merged).kind == DIGEST


def test_deleted_digest_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {**CONFIRMED, "digests": [{}]}, CONFIRMED)
    assert classify(one("D", D), base, merged).kind == RULE_CHANGE


def test_digest_with_other_changes_is_not_a_digest(tmp_path):
    base, merged = trees(tmp_path, CONFIRMED, {**CONFIRMED, "digests": [{}]})
    assert classify(one("A", D) + one("M", "MAINTAINERS"), base, merged).kind == RULE_CHANGE
    assert classify(one("A", D) + one("A", "findings/memory/placement/F-0002.md"),
                    base, merged).kind == INVALID


def test_unreadable_digest_is_invalid(tmp_path):
    base, merged = trees(tmp_path, CONFIRMED, CONFIRMED)
    c = classify(one("A", D), base, merged)
    assert c.kind == INVALID and "missing" in c.problems[0]


# --- Design Notes ---

NOTE = "design-notes/DN-0001/note.md"
REP = "design-notes/DN-0001/alice--xcl.md"
NEW_OPTION_SPEC = {"options": [*NOTE_DEFAULTS["options"],
                               {"id": "host-visible-heap", "name": "Host-visible heap", "state": "current"}],
                   "body": NOTE_BODY + "\nA host-visible heap avoids copies.\n"}


def note_trees(tmp_path, base_reports=(), merged_reports=({},), merged_note=None):
    base = {"notes": [{}], "reports": list(base_reports)}
    merged = {"notes": [merged_note or {}], "reports": list(merged_reports)}
    return trees(tmp_path, base, merged)


@pytest.mark.parametrize("status, base_reports, merged_reports", [
    ("A", (), ({},)), ("M", ({},), ({"body": "We moved.\n"},)), ("D", ({},), ())])
def test_one_report_is_a_report(tmp_path, status, base_reports, merged_reports):
    base, merged = note_trees(tmp_path, base_reports, merged_reports)
    c = classify(one(status, REP), base, merged)
    assert (c.kind, c.note, c.report) == (REPORT, "DN-0001", REP)


def test_note_and_first_report_is_a_new_note(tmp_path):
    base, merged = trees(tmp_path, {}, {"notes": [{}], "reports": [{}]})
    c = classify([Change("A", NOTE, "100644"), Change("A", REP, "100644")], base, merged)
    assert (c.kind, c.note, c.report) == (NEW_NOTE, "DN-0001", REP)


def test_appended_option_with_report_is_a_new_option(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({"uses": "host-visible-heap"},),
                              merged_note=NEW_OPTION_SPEC)
    c = classify([Change("M", NOTE, "100644"), Change("A", REP, "100644")], base, merged)
    assert (c.kind, c.note, c.report) == (NEW_OPTION, "DN-0001", REP)


def test_note_edit_beyond_appending_next_to_a_report_is_invalid(tmp_path):
    base, merged = note_trees(tmp_path, merged_note={**NEW_OPTION_SPEC, "title": "Another question?"})
    c = classify([Change("M", NOTE, "100644"), Change("A", REP, "100644")], base, merged)
    assert c.kind == INVALID and "may only append options" in c.problems[0]


def test_note_alone_is_a_note_change(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=(), merged_note={"title": "Better worded?"})
    c = classify(one("M", NOTE), base, merged)
    assert (c.kind, c.note) == (NOTE_CHANGE, "DN-0001")


def test_note_with_a_finding_is_a_rule_change(tmp_path):
    base, merged = trees(tmp_path, {"notes": [{}]},
                         {"notes": [{"title": "Other?"}], "findings": [{"id": "F-0002"}]})
    changes = [Change("M", NOTE, "100644"), Change("A", F2, "100644")]
    assert classify(changes, base, merged).kind == RULE_CHANGE


def test_two_added_reports_must_be_split(tmp_path):
    base, merged = note_trees(tmp_path, merged_reports=({}, {"account": "bob", "project": "victory"}))
    changes = [Change("A", REP, "100644"), Change("A", "design-notes/DN-0001/bob--victory.md", "100644")]
    c = classify(changes, base, merged)
    assert c.kind == INVALID and SPLIT in c.problems[0]


def test_added_note_without_report_is_invalid(tmp_path):
    base, merged = trees(tmp_path, {}, {"notes": [{}]})
    c = classify(one("A", NOTE), base, merged)
    assert c.kind == INVALID and "design-notes/<id>/<login>--<project>.md" in c.problems[0]


@pytest.mark.parametrize("appended", ["\n===\n", "\nNew.\n\n[x]: https://example.com\n", "Glued to the last line.\n"])
def test_new_option_body_may_only_append_plain_paragraphs(tmp_path, appended):
    note = {**NEW_OPTION_SPEC, "body": NOTE_BODY + appended}
    base, merged = note_trees(tmp_path, merged_reports=({"uses": "host-visible-heap"},), merged_note=note)
    c = classify([Change("M", NOTE, "100644"), Change("A", REP, "100644")], base, merged)
    assert c.kind == INVALID and "may only append options" in c.problems[0]
