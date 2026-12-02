from kb.load import load_rules
from kb.notes import (NOTE_PATH, REPORT_PATH, load_notes, load_reports, next_note_id, option_counts,
                      project_positions)
from tests.helpers import REPORT_BODY, RULES_YML, make_repo, write_document


def test_report_path_splits_login_and_project():
    match = REPORT_PATH.match("design-notes/DN-0001/sample-a--five-star-recomp.md")
    assert match.groups() == ("DN-0001", "sample-a", "five-star-recomp")
    assert REPORT_PATH.match("design-notes/DN-0001/a--b--c.md") is None
    assert REPORT_PATH.match("design-notes/DN-0001/note.md") is None
    assert NOTE_PATH.match("design-notes/DN-0001/note.md").group(1) == "DN-0001"
    assert NOTE_PATH.match("design-notes/DN-001/note.md") is None


def test_next_note_id(tmp_path):
    assert next_note_id(make_repo(tmp_path / "a")) == "DN-0001"
    root = make_repo(tmp_path / "b", notes=[{"id": "DN-0001"}, {"id": "DN-0002"}])
    assert next_note_id(root) == "DN-0003"


def test_load_notes_and_reports(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[{}, {"account": "bob", "project": "victory",
                                                         "previously": ["mirrored-copies"]}])
    [note] = load_notes(root)
    assert [o.id for o in note.options] == ["mirrored-copies", "tracked-placement"]
    assert note.options[0].superseded_by is None
    reports = load_reports(root)
    assert sorted((r.account, r.project, tuple(r.previously)) for r in reports) == [
        ("alice", "xcl", ()), ("bob", "victory", ("mirrored-copies",))]


def counts(tmp_path, reports, rules_yml=None):
    root = make_repo(tmp_path, notes=[{}], reports=reports)
    if rules_yml:
        (root / "rules.yml").write_text(rules_yml, encoding="utf-8")
    [note] = load_notes(root)
    return {c.option: c for c in option_counts(note, load_reports(root), load_rules(root))}


LEFT_MIRRORED = {"uses": "tracked-placement", "previously": ["mirrored-copies"]}


def test_decline_needs_min_projects_and_more_left_than_using(tmp_path):
    two_left_one_using = [{"account": "a", "project": "xcl", **LEFT_MIRRORED},
                          {"account": "b", "project": "victory", **LEFT_MIRRORED},
                          {"account": "c", "project": "five-star-recomp", "uses": "mirrored-copies"}]
    c = counts(tmp_path / "1", two_left_one_using)["mirrored-copies"]
    assert (c.using, c.left, c.went, c.in_decline) == (
        ["five-star-recomp"], ["victory", "xcl"], {"tracked-placement": 2}, True)
    assert counts(tmp_path / "1", two_left_one_using)["tracked-placement"].in_decline is False

    one_left = [{"account": "a", "project": "xcl", **LEFT_MIRRORED}]
    assert counts(tmp_path / "3", one_left)["mirrored-copies"].in_decline is False

    stricter = RULES_YML.replace("design_decline_min_projects: 2", "design_decline_min_projects: 3")
    assert counts(tmp_path / "4", two_left_one_using, stricter)["mirrored-copies"].in_decline is False


def test_decline_not_when_as_many_use_it(tmp_path):
    reports = [{"account": "a", "project": "xcl", **LEFT_MIRRORED},
               {"account": "b", "project": "victory", **LEFT_MIRRORED},
               {"account": "c", "project": "five-star-recomp", "uses": "mirrored-copies"}]
    root = make_repo(tmp_path, notes=[{}], reports=reports)
    projects = "".join(f"- name: {n}\n  repo: owner/{n}\n"
                       for n in ("xcl", "five-star-recomp", "victory", "kelvaroq"))
    (root / "tracked-projects.yml").write_text(projects, encoding="utf-8")
    (root / "rules.yml").write_text(RULES_YML, encoding="utf-8")
    write_document(root / "design-notes" / "DN-0001" / "d--kelvaroq.md",
                   {"note": "DN-0001", "account": "d", "project": "kelvaroq", "uses": "mirrored-copies",
                    "previously": [], "updated": "2026-12-02"}, REPORT_BODY)
    [note] = load_notes(root)
    c = {c.option: c for c in option_counts(note, load_reports(root), load_rules(root))}
    assert c["mirrored-copies"].using == ["five-star-recomp", "kelvaroq"]
    assert c["mirrored-copies"].in_decline is False


def test_latest_report_of_a_project_decides(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[
        {"account": "a", "project": "xcl", "uses": "mirrored-copies", "updated": "2026-11-01"},
        {"account": "b", "project": "xcl", **LEFT_MIRRORED, "updated": "2026-12-01"}])
    assert project_positions(load_reports(root)) == {"xcl": ("tracked-placement", {"mirrored-copies"})}


def test_tie_breaks_by_account(tmp_path):
    root = make_repo(tmp_path, notes=[{}], reports=[
        {"account": "Zed", "project": "xcl", "uses": "mirrored-copies"},
        {"account": "amy", "project": "xcl", "uses": "tracked-placement"}])
    assert project_positions(load_reports(root))["xcl"][0] == "mirrored-copies"


def test_project_back_on_an_option_is_not_left(tmp_path):
    c = counts(tmp_path, [
        {"account": "a", "project": "xcl", **LEFT_MIRRORED, "updated": "2026-11-01"},
        {"account": "b", "project": "xcl", "uses": "mirrored-copies", "updated": "2026-12-01"}])
    assert (c["mirrored-copies"].using, c["mirrored-copies"].left) == (["xcl"], [])


def test_none_counts_as_left_and_went_none(tmp_path):
    c = counts(tmp_path, [{"account": "a", "project": "xcl", "uses": "none",
                           "previously": ["mirrored-copies"]}])
    assert (c["mirrored-copies"].left, c["mirrored-copies"].went) == (["xcl"], {"none": 1})
