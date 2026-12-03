from kb.load import load_rules
from kb.notes import (NOTE_PATH, REPORT_PATH, load_notes, load_reports, next_note_id, option_counts,
                      project_positions)
from tests.helpers import REPORT_BODY, RULES_YML, make_repo, write_document


def SHOWN(report):
    return report.project


def test_report_path_splits_login_and_number():
    assert REPORT_PATH.match("design-notes/DN-0001/sample-a.md").groups() == ("DN-0001", "sample-a", None)
    assert REPORT_PATH.match("design-notes/DN-0001/sample-a--2.md").groups() == ("DN-0001", "sample-a", "2")
    for name in ("a--b--c", "a--1", "a--100", "a--gamma", "note", "Note", "NOTE"):
        assert REPORT_PATH.match(f"design-notes/DN-0001/{name}.md") is None, name
    assert REPORT_PATH.match("design-notes/DN-0001/notes.md") is not None
    assert NOTE_PATH.match("design-notes/DN-0001/note.md").group(1) == "DN-0001"
    assert NOTE_PATH.match("design-notes/DN-001/note.md") is None


def test_next_note_id(tmp_path):
    assert next_note_id(make_repo(tmp_path / "a")) == "DN-0001"
    root = make_repo(tmp_path / "b", notes=[{"id": "DN-0001"}, {"id": "DN-0002"}])
    assert next_note_id(root) == "DN-0003"


def test_load_notes_and_reports(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[{}, {"account": "bob", "project": "owner/beta",
                                                         "previously": ["mirrored-copies"]}])
    [note] = load_notes(root)
    assert [o.id for o in note.options] == ["mirrored-copies", "tracked-placement"]
    assert note.options[0].superseded_by is None
    reports = load_reports(root)
    assert sorted((r.account, r.project, tuple(r.previously)) for r in reports) == [
        ("alice", "owner/alpha", ()), ("bob", "owner/beta", ("mirrored-copies",))]


def counts(tmp_path, reports, rules_yml=None):
    root = make_repo(tmp_path, notes=[{}], reports=reports)
    if rules_yml:
        (root / "rules.yml").write_text(rules_yml, encoding="utf-8")
    [note] = load_notes(root)
    return {c.option: c for c in option_counts(note, load_reports(root), load_rules(root), SHOWN)}


LEFT_MIRRORED = {"uses": "tracked-placement", "previously": ["mirrored-copies"]}


def test_decline_needs_min_projects_and_more_left_than_using(tmp_path):
    two_left_one_using = [{"account": "a", "project": "owner/alpha", **LEFT_MIRRORED},
                          {"account": "b", "project": "owner/beta", **LEFT_MIRRORED},
                          {"account": "c", "project": "owner/gamma", "uses": "mirrored-copies"}]
    c = counts(tmp_path / "1", two_left_one_using)["mirrored-copies"]
    assert (c.using, c.left, c.went, c.in_decline) == (
        1, 2, {"tracked-placement": 2}, True)
    assert counts(tmp_path / "1", two_left_one_using)["tracked-placement"].in_decline is False

    one_left = [{"account": "a", "project": "owner/alpha", **LEFT_MIRRORED}]
    assert counts(tmp_path / "3", one_left)["mirrored-copies"].in_decline is False

    stricter = RULES_YML.replace("design_decline_min_projects: 2", "design_decline_min_projects: 3")
    assert counts(tmp_path / "4", two_left_one_using, stricter)["mirrored-copies"].in_decline is False


def test_decline_not_when_as_many_use_it(tmp_path):
    reports = [{"account": "a", "project": "owner/alpha", **LEFT_MIRRORED},
               {"account": "b", "project": "owner/beta", **LEFT_MIRRORED},
               {"account": "c", "project": "owner/gamma", "uses": "mirrored-copies"}]
    root = make_repo(tmp_path, notes=[{}], reports=reports)
    (root / "rules.yml").write_text(RULES_YML, encoding="utf-8")
    write_document(root / "design-notes" / "DN-0001" / "d.md",
                   {"note": "DN-0001", "account": "d", "project": "owner/delta", "uses": "mirrored-copies",
                    "previously": [], "updated": "2026-12-02"}, REPORT_BODY)
    [note] = load_notes(root)
    c = {c.option: c for c in option_counts(note, load_reports(root), load_rules(root), SHOWN)}
    assert c["mirrored-copies"].using == 2
    assert c["mirrored-copies"].in_decline is False


def test_latest_report_of_a_project_decides(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[
        {"account": "a", "project": "owner/alpha", "uses": "mirrored-copies", "updated": "2026-11-01"},
        {"account": "b", "project": "owner/alpha", **LEFT_MIRRORED, "updated": "2026-12-01"}])
    assert project_positions(load_reports(root), SHOWN) == {"owner/alpha": ("tracked-placement", {"mirrored-copies"})}


def test_tie_breaks_by_account(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[
        {"account": "Zed", "project": "owner/alpha", "uses": "mirrored-copies"},
        {"account": "amy", "project": "owner/alpha", "uses": "tracked-placement"}])
    assert project_positions(load_reports(root), SHOWN)["owner/alpha"][0] == "mirrored-copies"


def test_project_back_on_an_option_is_not_left(tmp_path):
    c = counts(tmp_path, [
        {"account": "a", "project": "owner/alpha", **LEFT_MIRRORED, "updated": "2026-11-01"},
        {"account": "b", "project": "owner/alpha", "uses": "mirrored-copies", "updated": "2026-12-01"}])
    assert (c["mirrored-copies"].using, c["mirrored-copies"].left) == (1, 0)


def test_none_counts_as_left_and_went_none(tmp_path):
    c = counts(tmp_path, [{"account": "a", "project": "owner/alpha", "uses": "none",
                           "previously": ["mirrored-copies"]}])
    assert (c["mirrored-copies"].left, c["mirrored-copies"].went) == (1, {"none": 1})


def test_positions_skip_reports_without_a_project(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[{"account": "a"}, {"account": "b", "project": "owner/beta"}])
    positions = project_positions(load_reports(root), lambda r: None if r.account == "a" else r.project)
    assert list(positions) == ["owner/beta"]
