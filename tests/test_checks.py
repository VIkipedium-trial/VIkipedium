import base64

import pytest

from kb import checks
from kb.checks import check_body, validate_repo
from tests.helpers import FINDING_BODY, FINDING_DEFAULTS, can_symlink, make_repo, write_document



def test_valid_repo_has_no_problems(tmp_path):
    assert validate_repo(make_repo(tmp_path, findings=[{"id": "F-0001"}])) == []


@pytest.mark.parametrize("body", ["```\nmov eax, 1\n```", "    mov eax, 1",
    "48 8B 05 00 00 00 00 48", "See C:\\Users\\me\\log.txt", "x" * 4001])
def test_check_body_rejects(body):
    assert check_body(body + "\nHow to verify: run it.") != []


def test_check_body_allows_indented_list_continuation():
    body = "- first point\n    continued under the list item\n\nHow to verify: run it."
    assert check_body(body) == []


def test_missing_how_to_verify(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "body": "Claim only."}])
    assert any("How to verify" in p.message for p in validate_repo(root))


def test_unknown_topic_and_project(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "topic": "nope", "project": "nope"}])
    assert len(validate_repo(root)) >= 2


SEALED = base64.b64encode(b"s" * 80).decode()


def _problems(root):
    return [f"{p.path.as_posix()}: {p.message}" for p in validate_repo(root)]


@pytest.mark.parametrize("kind", ["finding", "confirmation", "report"])
@pytest.mark.parametrize("fields, ok", [
    ({"project": "owner/alpha"}, True),
    ({"project": None, "sealed": SEALED}, True),
    ({"project": "owner/alpha", "sealed": SEALED}, False),
    ({"project": None}, False),
])
def test_item_needs_exactly_one_of_project_or_sealed(tmp_path, kind, fields, ok):
    if kind == "confirmation" and "sealed" in fields:
        fields = {**fields, "commit": None}
    root = make_repo(tmp_path, findings=[{"id": "F-0001", **(fields if kind == "finding" else {})}],
                     confirmations=[fields] if kind == "confirmation" else [],
                     notes=[{}] if kind == "report" else [],
                     reports=[fields] if kind == "report" else [])
    problems = _problems(root)
    assert (problems == []) is ok, problems


@pytest.mark.parametrize("value", ["alpha", "owner/re po", "codefloe.com/owner/repo"])
def test_project_must_be_an_id(tmp_path, value):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "project": value}])
    assert any("owner/repo" in p for p in _problems(root))


def test_sealed_must_look_sealed(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "project": None, "sealed": "owner/alpha"}])
    assert any("python -m kb seal" in p for p in _problems(root))


def test_sealed_confirmation_has_no_commit(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"project": None, "sealed": SEALED}])
    assert any("commit" in p for p in _problems(root))


def test_validate_ignores_tracked_membership(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "project": "someone/untracked"}])
    assert _problems(root) == []


def test_duplicate_ids(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}, {"id": "F-0001", "topic": "shaders/wave-size"}])
    assert any("duplicate" in p.message for p in validate_repo(root))


def test_sample_flag_is_accepted(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "sample": True}],
                     confirmations=[{"finding": "F-0001", "account": "alice", "sample": True}])
    assert validate_repo(root) == []


def test_spoofed_confirmation_account(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"finding": "F-0001", "account": "bob", "file_login": "alice"}])
    assert any("account" in p.message for p in validate_repo(root))


def test_confirmations_differing_only_in_case_are_duplicates(tmp_path, monkeypatch):
    # Case-insensitive filesystems (Windows) cannot hold both files, so the second is added to the listing.
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], confirmations=[{"account": "alice"}])
    real = checks._documents

    def listing(folder, problems):
        documents = real(folder, problems)
        if folder.name == "confirmations":
            path, meta, body = documents[0]
            documents.append((path.with_name("ALICE.md"), {**meta, "account": "ALICE"}, body))
        return documents

    monkeypatch.setattr(checks, "_documents", listing)
    assert [p.message for p in validate_repo(root)] == ["duplicate confirmation for account alice"]


def test_confirmation_for_missing_finding(tmp_path):
    root = make_repo(tmp_path, confirmations=[{"finding": "F-0099", "account": "alice"}])
    assert any("F-0099" in p.message for p in validate_repo(root))


def test_unparseable_file_is_a_problem_not_a_crash(tmp_path):
    root = make_repo(tmp_path)
    (root / "findings" / "bad.md").write_text("no frontmatter")
    assert len(validate_repo(root)) == 1


# --- final review fixes ---

def test_unknown_frontmatter_key_rejected(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "notes": "mov eax, 1"}])
    assert any("notes" in p.message for p in validate_repo(root))


@pytest.mark.parametrize("field,value", [("evidence", r"C:\Users\me\dump.bin"),
                                         ("title", "C:/Projetos/alpha/log.txt"),
                                         ("evidence", "x" * 201)])
def test_frontmatter_values_are_checked(tmp_path, field, value):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", field: value}])
    assert validate_repo(root) != []


@pytest.mark.parametrize("body", [
    "\tint main() { return 0; }",
    "- item\n\n      mov eax, [rbx+8]",
    "- item\n\n    ```\n    mov eax, 1\n    ```",
    "<pre>int main(){}</pre>",
    "0x48 0x8B 0x05 0x00 0x00 0x00 0x00 0x48",
    "48,8B,05,00,00,00,00,48",
    "Bytes: " + "488B05" * 12,
    "48 8B 05 00\n00 00 00 48\n89 44 24 20",
    "See C:/Projetos/alpha/log.txt",
    r"See \\server\share\log",
    "See ~/logs/run.txt",
    "mov eax, [rbx+8]\nadd eax, 1\nret",
])
def test_check_body_rejects_bypasses(body):
    assert check_body(body + "\nHow to verify: run it.") != []


def test_decimal_timings_are_not_a_hex_dump():
    assert check_body("Timings 10 12 15 20 25 30 40 50 ms.\nHow to verify: run it.") == []


def test_commit_sha_in_body_is_allowed():
    assert check_body("Fixed in " + "a1b2c3d4" * 5 + ".\nHow to verify: run it.") == []


@pytest.mark.parametrize("author", ["@alice", "alice smith", ""])
def test_author_must_be_a_github_login(tmp_path, author):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "author": author}])
    assert validate_repo(root) != []


def test_confirmation_account_must_be_a_github_login(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"finding": "F-0001", "account": "@alice", "file_login": "@alice"}])
    assert any("login" in p.message for p in validate_repo(root))


@pytest.mark.parametrize("key", ["resolved", "sample"])
def test_flags_must_be_booleans(tmp_path, key):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}],
                     confirmations=[{"finding": "F-0001", "account": "alice", "kind": "dispute", key: "true"}])
    assert any(key in p.message for p in validate_repo(root))


def test_sample_flag_on_finding_must_be_boolean(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "sample": "true"}])
    assert any("sample" in p.message for p in validate_repo(root))


def test_missing_rules_file_is_a_problem(tmp_path):
    root = make_repo(tmp_path)
    (root / "rules.yml").unlink()
    assert any("rules.yml" in str(p.path) for p in validate_repo(root))


@pytest.mark.parametrize("gpu, ok", [(["nvidia", "amd"], True), ("any", True), ([], False),
                                     (["any", "amd"], False), (["amd", "amd"], False), (["arm"], False)])
def test_scope_gpu_list_rules(tmp_path, gpu, ok):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "scope": {"gpu": gpu, "wave": "any"}}])
    assert (validate_repo(root) == []) is ok


@pytest.mark.parametrize("field, value", [("commit", 1234567), ("driver", 551.86)])
def test_commit_and_driver_must_be_strings(tmp_path, field, value):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], confirmations=[{field: value}])
    assert any(f"'{field}' must be a quoted string" in p.message for p in validate_repo(root))


def test_title_must_be_a_string(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001", "title": ["a", "b"]}])
    assert any("'title' must be a string" in p.message for p in validate_repo(root))


def test_missing_id_is_not_reported_as_duplicate(tmp_path):
    root = make_repo(tmp_path)
    for name in ("a", "b"):
        meta = {k: v for k, v in FINDING_DEFAULTS.items() if k != "id"}
        write_document(root / "findings" / "memory/placement" / f"{name}.md", meta, FINDING_BODY)
    problems = validate_repo(root)
    assert problems and not any("duplicate id" in p.message for p in problems)


@pytest.mark.skipif(not can_symlink(), reason="symlinks need privileges on Windows")
def test_symlinked_document_is_refused(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}])
    real = root / "findings/memory/placement/F-0001.md"
    other = tmp_path / "outside.md"
    other.write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    real.unlink()
    real.symlink_to(other)
    assert any("symbolic links are not allowed" in p.message for p in validate_repo(root))


def test_maintainers_file_is_validated(tmp_path):
    root = make_repo(tmp_path, maintainers=["not a login!"])
    assert [p.path.name for p in validate_repo(root)] == ["MAINTAINERS"]


def test_invalid_owner_is_a_problem(tmp_path):
    root = make_repo(tmp_path)
    path = root / "rules.yml"
    path.write_text(path.read_text(encoding="utf-8").replace("owner: bgschf", "owner: not a login!"), encoding="utf-8")
    assert any("owner" in p.message for p in validate_repo(root))


@pytest.mark.parametrize("finding_id", ["F-0001", "F-9999", "F-10000", "F-123456"])
def test_id_accepts_four_or_more_digits(tmp_path, finding_id):
    root = make_repo(tmp_path, findings=[{"id": finding_id}])
    assert not any("must look like" in p.message for p in validate_repo(root))


@pytest.mark.parametrize("finding_id", ["F-001", "F-00001", "F-01234", "F-1a34"])
def test_id_rejects_short_or_padded(tmp_path, finding_id):
    root = make_repo(tmp_path, findings=[{"id": finding_id}])
    assert any("F-0001" in p.message for p in validate_repo(root))


def digest_problems(tmp_path, **spec):
    findings = [{"id": "F-0001", "status": "confirmed"}, {"id": "F-0002"}]
    return [p.message for p in validate_repo(make_repo(tmp_path, findings=findings, digests=[spec]))]


def test_valid_digest(tmp_path):
    assert digest_problems(tmp_path) == []


@pytest.mark.parametrize("spec, expected", [
    ({"status": "draft"}, "status"),
    ({"findings": ["F-0099"]}, "F-0099"),
    ({"findings": []}, "findings"),
    ({"body": "Also F-0002 matters.\n"}, "F-0002"),
    ({"body": "```\nx\n```\n"}, "code blocks"),
    ({"body": "word " * 1700}, "8000"),
    ({"adopted": "yesterday"}, "adopted"),
    ({"extra": 1}, "extra"),
])
def test_digest_problems(tmp_path, spec, expected):
    assert any(expected in m for m in digest_problems(tmp_path, **spec))


def test_digest_topic_must_match_path(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], digests=[{}])
    moved = root / "digests" / "shaders" / "wave-size.md"
    moved.parent.mkdir(parents=True)
    (root / "digests" / "memory" / "placement.md").rename(moved)
    assert any("digests/memory/placement.md" in p.message for p in validate_repo(root))


def test_digest_body_may_be_longer_than_a_finding(tmp_path):
    assert digest_problems(tmp_path, body="Placement (F-0001). " + "word " * 1000) == []


def test_digest_topic_must_be_known(tmp_path):
    root = make_repo(tmp_path, findings=[{"id": "F-0001"}], digests=[{"topic": "nope/x"}])
    assert any("topics.yml" in p.message for p in validate_repo(root))


@pytest.mark.parametrize("topic", ["Memory/Placement", "a--b/c", "-x/y", "a/../b", "a b", "a//b", "a/b/"])
def test_topic_names_must_be_slugs(tmp_path, topic):
    root = make_repo(tmp_path)
    (root / "topics.yml").write_text(f"- memory/placement\n- '{topic}'\n", encoding="utf-8")
    assert any("topic" in p.message for p in validate_repo(root))


TWO_OPTIONS = [{"id": "mirrored-copies", "name": "Mirrored copies", "state": "current"},
               {"id": "tracked-placement", "name": "Tracked placement", "state": "current"}]


def note_problems(tmp_path, note=None, reports=None, extra_files=()):
    root = make_repo(tmp_path, notes=[note or {}],
                     reports=reports if reports is not None else [{}, {"account": "bob", "project": "owner/beta"}])
    for path, text in extra_files:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    return [f"{p.path.as_posix()}: {p.message}" for p in validate_repo(root)]


def test_valid_note_and_reports(tmp_path):
    assert note_problems(tmp_path) == []


@pytest.mark.parametrize("note, expected", [
    ({"options": TWO_OPTIONS[:1]}, "at least 2 options"),
    ({"options": [TWO_OPTIONS[0], dict(TWO_OPTIONS[0])]}, "duplicate option"),
    ({"options": [{**TWO_OPTIONS[0], "state": "superseded"}, TWO_OPTIONS[1]]}, "superseded_by"),
    ({"options": [{**TWO_OPTIONS[0], "state": "superseded", "superseded_by": "nope"}, TWO_OPTIONS[1]]},
     "superseded_by 'nope'"),
    ({"options": [{**TWO_OPTIONS[0], "superseded_by": "tracked-placement"}, TWO_OPTIONS[1]]},
     "superseded_by"),
    ({"options": [{**TWO_OPTIONS[0], "id": "Mirrored Copies"}, TWO_OPTIONS[1]]}, "option id"),
    ({"options": [{**TWO_OPTIONS[0], "state": "old"}, TWO_OPTIONS[1]]}, "state 'old'"),
    ({"status": "draft"}, "status 'draft'"),
    ({"topic": "nope/x"}, "topics.yml"),
    ({"author": "a b"}, "author"),
    ({"created": "yesterday"}, "created"),
    ({"body": "```\nx\n```\n"}, "code blocks"),
    ({"extra": 1}, "extra"),
])
def test_note_problems(tmp_path, note, expected):
    assert any(expected in p for p in note_problems(tmp_path, note=note, reports=[]))


def test_note_folder_must_match_id(tmp_path):
    root = make_repo(tmp_path, notes=[{}])
    (root / "design-notes" / "DN-0001").rename(root / "design-notes" / "DN-0002")
    assert any("design-notes/DN-0001/" in p.message for p in validate_repo(root))


@pytest.mark.parametrize("report, expected", [
    ({"uses": "nope"}, "uses 'nope'"),
    ({"previously": ["tracked-placement"]}, "previously"),
    ({"previously": ["nope"]}, "previously 'nope'"),
    ({"previously": ["mirrored-copies", "mirrored-copies"]}, "previously"),
    ({"file_name": "bob"}, "file name"),
    ({"file_name": "alice--owner"}, "file name"),
    ({"file_name": "alice--1"}, "file name"),
    ({"file_name": "alice--100"}, "file name"),
    ({"body": ""}, "experience"),
    ({"body": "```\nx\n```\n"}, "code blocks"),
    ({"updated": "soon"}, "updated"),
    ({"account": "a b", "file_name": "a b"}, "account"),
])
def test_report_problems(tmp_path, report, expected):
    assert any(expected in p for p in note_problems(tmp_path, reports=[report]))


@pytest.mark.parametrize("name", ["alice", "Alice", "alice--2", "alice--99"])
def test_report_file_names(tmp_path, name):
    assert note_problems(tmp_path, reports=[{"file_name": name}]) == []


def test_report_uses_none_is_valid(tmp_path):
    assert note_problems(tmp_path, reports=[{"uses": "none", "previously": ["mirrored-copies"]}]) == []


def test_report_note_must_be_its_folder(tmp_path):
    problems = note_problems(tmp_path, note={}, reports=[], extra_files=[(
        "design-notes/DN-0001/alice.md",
        "---\nnote: DN-0002\naccount: alice\nproject: owner/alpha\nuses: none\npreviously: []\n"
        "updated: 2026-12-02\n---\nWe tried it.\n")])
    assert any("DN-0002" in p for p in problems)


def test_report_without_note_is_a_problem(tmp_path):
    root = make_repo(tmp_path, reports=[{"note": "DN-0005"}])
    assert any("note.md" in p.message for p in validate_repo(root))


def test_unknown_file_in_design_notes_is_a_problem(tmp_path):
    problems = note_problems(tmp_path, extra_files=[("design-notes/DN-0001/readme.md", "x\n")])
    assert any("readme.md" in p for p in problems)


def test_reports_differing_only_in_case_are_duplicates(tmp_path, monkeypatch):
    # As for confirmations: a case-insensitive filesystem cannot hold both files.
    root = make_repo(tmp_path, notes=[{}], reports=[{}])
    real = checks._documents

    def listing(folder, problems):
        documents = real(folder, problems)
        if folder.name == "design-notes":
            path, meta, body = next(d for d in documents if d[0].name != "note.md")
            documents.append((path.with_name("ALICE.md"), {**meta, "account": "ALICE"}, body))
        return documents

    monkeypatch.setattr(checks, "_documents", listing)
    assert any("duplicate report" in p.message for p in validate_repo(root))
