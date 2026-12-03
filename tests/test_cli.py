import base64
import json

import pytest

from kb.cli import main
from kb.counts import write_counts
from kb.load import load_findings
from kb.seal import generate_keypair, seal
from tests.helpers import make_repo, private_for


def private(root):
    return ["--private", str(private_for(root))]


def confirmed_repo(tmp_path, **extra):
    confs = [{"finding": "F-0001", "account": f"d{i}", "project": "owner/alpha" if i < 3 else "owner/beta",
              "gpu": "nvidia" if i % 2 else "amd"} for i in range(4)]
    return make_repo(tmp_path, confirmations=confs, contributors=[],
                     members={"owner/alpha": ["d0", "d1"], "owner/beta": ["d2", "d3"]}, **extra)


def test_validate_ok(tmp_path, capsys):
    assert main(["validate"], make_repo(tmp_path, findings=[{"id": "F-0001"}])) == 0
    assert "OK" in capsys.readouterr().out


def test_validate_fails_with_message(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "topic": "nope"}])
    assert main(["validate"], root) == 1 and "nope" in capsys.readouterr().out


def test_status_dry_run_writes_nothing(tmp_path, capsys):
    root = confirmed_repo(tmp_path, findings=[{"id": "F-0001"}])
    assert main(["status", *private(root)], root) == 0
    assert "F-0001" in capsys.readouterr().out
    assert load_findings(root)[0].status == "proposed"


def test_status_write_applies(tmp_path):
    root = confirmed_repo(tmp_path, findings=[{"id": "F-0001"}])
    assert main(["status", "--write", *private(root)], root) == 0
    assert load_findings(root)[0].status == "confirmed"


def test_status_write_refuses_invalid_repo(tmp_path):
    root = confirmed_repo(tmp_path, findings=[{"id": "F-0001", "body": "No verification line."}])
    assert main(["status", "--write", *private(root)], root) == 1
    assert load_findings(root)[0].status == "proposed"


def test_status_requires_private(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    for argv in (["status"], ["status", "--write"], ["promotions"], ["promote", "F-0001"]):
        with pytest.raises(SystemExit) as exc:
            main(argv, root)
        assert exc.value.code == 2


def test_next_id(tmp_path, capsys):
    main(["next-id"], make_repo(tmp_path, findings=[{"id": "F-0001"}, {"id": "F-0007"}]))
    assert capsys.readouterr().out.strip() == "F-0008"


def test_next_id_when_empty(tmp_path, capsys):
    main(["next-id"], make_repo(tmp_path))
    assert capsys.readouterr().out.strip() == "F-0001"


def test_launch_check_fails_on_samples(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "sample": True}], contributors=["sample-a"])
    assert main(["launch-check"], root) == 1
    out = capsys.readouterr().out
    assert "F-0001" in out and "sample-a" in out


def test_launch_check_without_members_file(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    (root / "members.yml").write_text("owner/alpha: [sample-b]\n", encoding="utf-8")
    assert main(["launch-check"], root) == 0


def test_launch_check_ok_without_samples(tmp_path):
    assert main(["launch-check"], make_repo(tmp_path, findings=[{"id": "F-0001"}])) == 0


def test_status_reports_bad_members_without_traceback(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    (private_for(root) / "members.yml").write_text("- a\n")
    assert main(["status", *private(root)], root) == 1
    assert "Traceback" not in capsys.readouterr().err


def test_launch_check_sees_quoted_sample_flag_as_invalid(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "sample": "true"}])
    assert main(["validate"], root) == 1


def _two_confirmations(tmp_path):
    confs = [{"finding": "F-0001", "account": f"d{i}", "project": "owner/alpha", "gpu": "nvidia"} for i in range(2)]
    return make_repo(tmp_path, findings=[{"id": "F-0001"}], confirmations=confs, contributors=[],
                     members={"owner/alpha": ["d0", "d1"]})


def test_cli_promotions_lists_ids(tmp_path, capsys):
    root = _two_confirmations(tmp_path)
    assert main(["promotions", *private(root)], root) == 0
    assert capsys.readouterr().out.split() == ["F-0001"]


def test_cli_promote_writes_and_refuses(tmp_path):
    root = _two_confirmations(tmp_path)
    assert main(["promote", "F-0001", *private(root)], root) == 0
    assert load_findings(root)[0].status == "confirmed"
    assert main(["promote", "F-0001", *private(root)], root) == 1


def test_cli_root_option(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    assert main(["--root", str(root), "validate"]) == 0
    assert "OK" in capsys.readouterr().out


def test_next_id_grows_past_9999(tmp_path, capsys):
    main(["next-id"], make_repo(tmp_path, findings=[{"id": "F-9999"}]))
    assert capsys.readouterr().out.strip() == "F-10000"


def test_next_id_uses_numeric_max(tmp_path, capsys):
    main(["next-id"], make_repo(tmp_path, findings=[{"id": "F-0002"}, {"id": "F-10000"}]))
    assert capsys.readouterr().out.strip() == "F-10001"


# --- triage and approvals --decision ---

_BASE_FINDINGS = [{"id": "F-0001", "title": "Memory claim"}]
_F2 = "findings/memory/placement/F-0002.md"


def _submission_inputs(tmp_path, labels=()):
    (tmp_path / "base").mkdir()
    (tmp_path / "merged").mkdir()
    common = {"contributors": ["alice"], "maintainers": ["m1"]}
    base = make_repo(tmp_path / "base", findings=_BASE_FINDINGS, **common)
    merged = make_repo(tmp_path / "merged", **common, findings=[
        *_BASE_FINDINGS, {"id": "F-0002", "title": "New claim", "author": "alice"}])
    (tmp_path / "changes.txt").write_text(f":000000 100644 0000000 1234567 A\t{_F2}\n",
                                          encoding="utf-8")
    (tmp_path / "pr.json").write_text(json.dumps({
        "number": 3, "user": {"login": "alice"}, "labels": [{"name": n} for n in labels],
        "head": {"sha": "abc123"}}), encoding="utf-8")
    return ["--base", str(base), "--merged", str(merged), "--changes", str(tmp_path / "changes.txt"),
            "--pr", str(tmp_path / "pr.json")]


def _decision_file(tmp_path, **extra):
    data = {"action": "merge", "kind": "submission", "finding": "F-0002", "labels": [],
            "message": "ok", **extra}
    (tmp_path / "decision.json").write_text(json.dumps(data), encoding="utf-8")
    return data


def _stub(answer):
    def complete(system, prompt, schema):
        return answer
    return complete


def test_triage_cli_holds_on_flag(tmp_path, capsys):
    args = _submission_inputs(tmp_path)
    _decision_file(tmp_path)
    answer = {"flags": ["scope"], "related": [], "reasons": ["off topic"], "summary": "s"}
    code = main(["triage", *args, "--decision", str(tmp_path / "decision.json")],
                complete=_stub(answer))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["action"] == "hold" and "needs-maintainer" in out["labels"]
    assert "Automated triage" in out["triage"]


def test_triage_cli_passes_non_targets_through(tmp_path, capsys):
    args = _submission_inputs(tmp_path)
    data = _decision_file(tmp_path, action="close", kind="invalid", finding=None,
                          **{"triage": "stale"})

    def never(system, prompt, schema):
        raise AssertionError("must not be called")

    assert main(["triage", *args, "--decision", str(tmp_path / "decision.json")],
                complete=never) == 0
    data.pop("triage")
    assert json.loads(capsys.readouterr().out) == {**data, "triage": None}


def test_triage_cli_unusable_inputs_exit_1(tmp_path):
    args = _submission_inputs(tmp_path)
    decision = tmp_path / "decision.json"
    decision.write_text("{bad", encoding="utf-8")
    assert main(["triage", *args, "--decision", str(decision)], complete=_stub({})) == 1
    decision.write_text(json.dumps({"action": "merge"}), encoding="utf-8")
    assert main(["triage", *args, "--decision", str(decision)], complete=_stub({})) == 1
    assert main(["triage", *args, "--decision", str(tmp_path / "missing.json")],
                complete=_stub({})) == 1


def test_approvals_decision_labels_count_as_held(tmp_path, capsys):
    args = _submission_inputs(tmp_path)
    (tmp_path / "reviews.json").write_text("[]", encoding="utf-8")
    _decision_file(tmp_path, labels=["needs-maintainer"])
    base = ["approvals", *args, "--reviews", str(tmp_path / "reviews.json")]
    assert main(base) == 0
    assert "0 of 1" not in json.loads(capsys.readouterr().out)["message"]
    assert main([*base, "--decision", str(tmp_path / "decision.json")]) == 0
    assert json.loads(capsys.readouterr().out)["message"] == "0 of 1 maintainer approvals"


def test_find_prints_line_format(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "scope": {"gpu": ["nvidia", "amd"], "wave": "any"}}])
    assert main(["find", "claim"], root) == 0
    assert capsys.readouterr().out.strip() == "F-0001  proposed  memory/placement  gpu=amd,nvidia  Sample claim"


def test_find_empty_message(tmp_path, capsys):
    assert main(["find", "absent"], make_repo(tmp_path, findings=[{"id": "F-0001"}])) == 0
    assert capsys.readouterr().out.strip() == "No Findings match."


def test_pending_command(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}, {"id": "F-0002", "author": "bob"}])
    assert main(["pending", "--login", "BOB"], root) == 0
    out = capsys.readouterr().out
    assert "F-0001" in out and "F-0002" not in out


def test_show_prints_standing(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"account": "alice"}, {"account": "stranger"}], contributors=["alice"])
    assert main(["show", "F-0001"], root) == 0
    out = capsys.readouterr().out
    assert "findings/memory/placement/F-0001.md" in out
    assert "alice nvidia owner/alpha" in out and "stranger nvidia owner/alpha" in out
    assert "not eligible" not in out and "origins" not in out
    assert "next: " in out


def test_show_prints_undisclosed_for_a_sealed_confirmation(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"account": "alice", "project": None, "commit": None,
                                     "sealed": "QUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJDQUJD"}])
    assert main(["show", "F-0001"], root) == 0
    assert "alice nvidia undisclosed" in capsys.readouterr().out


def test_show_unknown_id_exit_1(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    for bad in ("F-9999", "f-0001", "0001"):
        assert main(["show", bad], root) == 1
        err = capsys.readouterr().err
        assert bad in err and "Traceback" not in err


def test_eligible_command_is_gone(tmp_path):
    with pytest.raises(SystemExit):
        main(["eligible", "bob"], make_repo(tmp_path))


def test_query_commands_write_nothing(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], confirmations=[{"account": "alice"}],
                     contributors=["alice"])
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    for argv in (["find"], ["pending", "--login", "alice"], ["show", "F-0001"]):
        main(argv, root)
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_comment_command(tmp_path, capsys):
    decision = tmp_path / "decision.json"
    decision.write_text(json.dumps({"action": "hold", "labels": ["needs-maintainer"], "message": "Held.", "triage": None}), encoding="utf-8")
    previous = tmp_path / "previous.md"
    previous.write_text("x\n\n<!-- kb-triage -->\nNo problems found.\n<!-- /kb-triage -->", encoding="utf-8")
    assert main(["comment", "--decision", str(decision), "--previous", str(previous)]) == 0
    assert capsys.readouterr().out.rstrip("\n") == (
        "Held.\n\nTriage notes from an earlier commit:\n\n"
        "<!-- kb-triage -->\nNo problems found.\n<!-- /kb-triage -->")
    assert main(["comment", "--decision", str(decision), "--previous", str(tmp_path / "missing.md")]) == 0
    assert capsys.readouterr().out.rstrip("\n") == "Held."


def test_show_prints_vendors(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"account": "alice"}, {"account": "bob", "gpu": "amd"}])
    main(["show", "F-0001"], root)
    out = capsys.readouterr().out
    assert "vendors: amd, nvidia" in out and "origins" not in out


def test_find_rejects_unknown_status_and_gpu(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    for argv in (["find", "--status", "confirmd"], ["find", "--gpu", "nvdia"],
                 ["pending", "--login", "a", "--gpu", "nvdia"]):
        with pytest.raises(SystemExit):
            main(argv, root)


def test_status_write_puts_digest_under_review(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "status": "confirmed"}],
                     confirmations=[{"account": "bob", "kind": "dispute", "body": "Did not hold.\n"}],
                     contributors=["bob"], digests=[{}])
    assert main(["status", *private(root)], root) == 0
    assert capsys.readouterr().out.split() == ["F-0001"]
    assert main(["status", "--write", *private(root)], root) == 0
    assert capsys.readouterr().out.split() == ["F-0001", "digest", "memory/placement"]
    assert "status: under-review" in (root / "digests/memory/placement.md").read_text(encoding="utf-8")


def test_cli_digest_proposals_lists_topics(tmp_path, capsys):
    findings = [{"id": f"F-000{i}", "status": "confirmed", "author": a}
                for i, a in enumerate(("author1", "author2", "author3", "author1"), 1)]
    assert main(["digest-proposals"], make_repo(tmp_path, findings=findings)) == 0
    assert capsys.readouterr().out.split() == ["memory/placement"]


def test_cli_under_review(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "status": "confirmed"}], digests=[{}])
    assert main(["under-review", "memory/placement"], root) == 0
    assert capsys.readouterr().out.strip() == "memory/placement"
    assert main(["under-review", "memory/placement"], root) == 0
    assert capsys.readouterr().out.strip() == ""


def test_pending_empty_explains_hidden(tmp_path, capsys):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "author": "bob"}, {"id": "F-0002"}],
                     confirmations=[{"finding": "F-0002", "account": "bob"}])
    assert main(["pending", "--login", "Bob"], root) == 0
    assert capsys.readouterr().out.strip() == (
        "No Findings match. 2 proposed Findings are hidden because bob wrote or answered them.")


def test_cli_next_id_note(tmp_path, capsys):
    main(["next-id", "--note"], make_repo(tmp_path, notes=[{"id": "DN-0001"}, {"id": "DN-0004"}]))
    assert capsys.readouterr().out.strip() == "DN-0005"


DECLINE_REPORTS = [
    {"account": "a", "project": "owner/alpha", "uses": "tracked-placement", "previously": ["mirrored-copies"]},
    {"account": "b", "project": "owner/beta", "uses": "tracked-placement", "previously": ["mirrored-copies"]},
    {"account": "c", "project": "owner/gamma", "uses": "mirrored-copies"},
]


def test_cli_note_shows_decline_and_destinations(tmp_path, capsys):
    root = make_repo(tmp_path, notes=[{}], reports=DECLINE_REPORTS)
    write_counts(root, None)
    assert main(["note", "DN-0001"], root) == 0
    out = capsys.readouterr().out
    assert "DN-0001" in out and "memory/placement" in out
    line = next(l for l in out.splitlines() if "mirrored-copies" in l and "Mirrored copies" in l)
    assert "using 1 project; left 2 projects" in line
    assert "in decline: 2 projects moved from it (to tracked-placement (2))" in line
    tracked = next(l for l in out.splitlines() if "tracked-placement" in l and "Tracked placement" in l)
    assert "in decline" not in tracked
    assert "design-notes/DN-0001/a.md" in out


def test_note_reads_counts_and_shows_undisclosed(tmp_path, capsys):
    _, public = generate_keypair()
    hidden = {"account": "d", "project": None, "sealed": seal({"project": "owner/delta"},
                                                                base64.b64decode(public))}
    root = make_repo(tmp_path, notes=[{}], reports=[*DECLINE_REPORTS, hidden])
    assert main(["note", "DN-0001"], root) == 0
    out = capsys.readouterr().out
    assert "counts not computed yet" in out
    assert "d / undisclosed: uses tracked-placement" in out
    assert "a / owner/alpha: uses tracked-placement" in out


def test_cli_note_shows_superseded(tmp_path, capsys):
    options = [{"id": "mirrored-copies", "name": "Mirrored copies", "state": "superseded",
                "superseded_by": "tracked-placement"},
               {"id": "tracked-placement", "name": "Tracked placement", "state": "current"}]
    main(["note", "DN-0001"], make_repo(tmp_path, notes=[{"options": options}]))
    assert "superseded by tracked-placement" in capsys.readouterr().out


def test_cli_note_missing(tmp_path, capsys):
    assert main(["note", "DN-0009"], make_repo(tmp_path)) == 1
    assert "No Design Note DN-0009" in capsys.readouterr().err


def test_cli_notes_filters_and_hides_retired(tmp_path, capsys):
    root = make_repo(tmp_path, notes=[
        {}, {"id": "DN-0002", "title": "Wave size emulation or native?", "topic": "shaders/wave-size",
         "body": "Waves of 32 or 64 lanes.\n"},
        {"id": "DN-0003", "title": "Old question about memory", "status": "retired"}])
    main(["notes", "MEMORY"], root)
    assert capsys.readouterr().out.splitlines() == [
        "DN-0001 | memory/placement | open | " + "Unified memory on a dedicated GPU: mirrored copies "
        "or tracked placement?"]
    main(["notes", "memory", "--all"], root)
    assert len(capsys.readouterr().out.splitlines()) == 2
    main(["notes", "--topic", "shaders/wave-size"], root)
    assert capsys.readouterr().out.startswith("DN-0002 |")
    main(["notes", "tracked placement"], root)
    assert capsys.readouterr().out.startswith("DN-0001 |")
