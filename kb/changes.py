"""Classify a pull request by what it changes, to pick the gate that decides it."""

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import yaml

from kb.checks import ID
from kb.errors import DocumentError
from kb.load import read_document
from kb.notes import NOTE_PATH, REPORT_PATH

SUBMISSION = "submission"
NEW_TOPIC = "new-topic"
CONFIRMATION = "confirmation"
PROMOTION = "promotion"
RESOLUTION = "resolution"
GOVERNANCE = "governance"
RULE_CHANGE = "rule-change"
DIGEST = "digest"
REPORT = "report"
NEW_NOTE = "new-note"
NEW_OPTION = "new-option"
NOTE_CHANGE = "note-change"
INVALID = "invalid"

FORBIDDEN_MODES = {"120000", "160000"}
SEGMENT = r"[A-Za-z0-9_-][A-Za-z0-9._-]*"
FINDING_PATH = re.compile(rf"^findings/(?:{SEGMENT}/)*({ID})\.md$")
CONFIRMATION_PATH = re.compile(rf"^confirmations/({ID})/[A-Za-z0-9][A-Za-z0-9-]{{0,38}}\.md$")
DIGEST_PATH = re.compile(rf"^digests/(?:{SEGMENT}/)*{SEGMENT}\.md$")
DATA_FOLDERS = ("findings/", "confirmations/", "design-notes/")
GOVERNANCE_FILES = {"MAINTAINERS", "CONTRIBUTORS"}
# Appended note text must not restyle what is already there: no setext underline, no link reference.
RESTYLING = re.compile(r"^\s{0,3}(?:=+|-+|\[[^\]]+\]:)", re.MULTILINE)
SPLIT = "split this into one pull request per Finding or confirmation"


@dataclass(frozen=True)
class Change:
    status: str
    path: str
    mode: str


@dataclass
class Classification:
    kind: str
    finding: str | None = None
    problems: list[str] = field(default_factory=list)
    note: str | None = None
    report: str | None = None


def parse_raw_diff(text: str) -> list[Change]:
    """Changes from `git diff --raw --no-renames`: `:old new sha sha STATUS<TAB>path` per line."""
    changes = []
    for line in text.splitlines():
        if not line.strip():
            continue
        meta, tab, path = line.partition("\t")
        parts = meta.split()
        if not tab or not path or len(parts) != 5 or not parts[0].startswith(":"):
            raise ValueError(f"not a raw diff line: {line!r}")
        old_mode, new_mode, status = parts[0][1:], parts[1], parts[4]
        changes.append(Change(status, path, old_mode if status == "D" else new_mode))
    return changes


class _Invalid(Exception):
    pass


def _is_data(path: str) -> bool:
    return path.startswith(DATA_FOLDERS)


def _finding_id(change: Change, status: str) -> str | None:
    match = FINDING_PATH.match(change.path)
    return match.group(1) if match and change.status == status else None


def _confirmation_of(change: Change, status: str) -> str | None:
    match = CONFIRMATION_PATH.match(change.path)
    return match.group(1) if match and change.status == status else None


def _read(tree: Path, path: str) -> tuple[dict, str]:
    file = tree / path
    if not file.is_file() and not file.is_symlink():
        raise _Invalid(f"{path}: file is missing")
    try:
        return read_document(file)
    except DocumentError as exc:
        raise _Invalid(f"{path}: {exc.message}") from exc


def _topics(tree: Path) -> list:
    try:
        data = yaml.safe_load((tree / "topics.yml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise _Invalid(f"topics.yml: {exc}") from exc
    if not isinstance(data, list):
        raise _Invalid("topics.yml: must be a list of topics")
    return data


def _without(meta: dict, *keys: str) -> dict:
    return {k: v for k, v in meta.items() if k not in keys}


def _new_topic(finding_change: Change, base: Path, merged: Path) -> Classification:
    fid = _finding_id(finding_change, "A")
    meta, _ = _read(merged, finding_change.path)
    topic = meta.get("topic")
    old, new = _topics(base), _topics(merged)
    if not isinstance(topic, str) or topic in old or [t for t in new if t != topic] != old \
            or new.count(topic) != 1:
        raise _Invalid(f"expected a new topic: topics.yml may only add the Finding's topic '{topic}'")
    return Classification(NEW_TOPIC, fid)


def _promotion(change: Change, base: Path, merged: Path) -> Classification:
    fid = _finding_id(change, "M")
    (old, old_body), (new, new_body) = _read(base, change.path), _read(merged, change.path)
    old_scope, new_scope = old.get("scope"), new.get("scope")
    if not (old.get("status") == "proposed" and new.get("status") == "confirmed"
            and _without(old, "status", "scope") == _without(new, "status", "scope")
            and isinstance(old_scope, dict) and isinstance(new_scope, dict)
            and _without(old_scope, "gpu") == _without(new_scope, "gpu")
            and old_body == new_body):
        raise _Invalid("expected a promotion: only status (proposed to confirmed) and scope.gpu may change")
    return Classification(PROMOTION, fid)


def _resolution(finding_change: Change, confirmations: list[Change], base: Path, merged: Path) -> Classification:
    fid = _finding_id(finding_change, "M")
    (old, old_body), (new, new_body) = _read(base, finding_change.path), _read(merged, finding_change.path)
    if not (old.get("status") == "disputed" and new.get("status") in {"confirmed", "retired"}
            and _without(old, "status") == _without(new, "status") and old_body == new_body):
        raise _Invalid("expected a resolution: only status may change, from disputed to confirmed or retired")
    for change in confirmations:
        (old, old_body), (new, new_body) = _read(base, change.path), _read(merged, change.path)
        if not (old.get("resolved") is not True and new.get("resolved") is True
                and _without(old, "resolved") == _without(new, "resolved") and old_body == new_body):
            raise _Invalid(f"{change.path}: expected a resolution: a confirmation may only set resolved: true")
    folder = merged / "confirmations" / fid
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        meta, _ = _read(merged, path.relative_to(merged).as_posix())
        if meta.get("kind") == "dispute" and meta.get("resolved") is not True:
            raise _Invalid(f"the dispute in confirmations/{fid}/{path.name} is still unresolved")
    return Classification(RESOLUTION, fid)


def _new_paragraphs(old_body: str, appended: str) -> bool:
    """Appended text starts a new paragraph and cannot change how the text above it renders."""
    starts_apart = appended.startswith("\n\n") or old_body.endswith("\n") and appended.startswith("\n")
    return (not appended or starts_apart) and not RESTYLING.search(appended)


def _appends_options(path: str, base: Path, merged: Path) -> None:
    """The note on main, with options and body text only appended."""
    (old, old_body), (new, new_body) = _read(base, path), _read(merged, path)
    old_options, new_options = old.get("options"), new.get("options")
    if not (isinstance(old_options, list) and isinstance(new_options, list)
            and new_options[:len(old_options)] == old_options and len(new_options) > len(old_options)
            and _without(old, "options") == _without(new, "options")
            and new_body.startswith(old_body) and _new_paragraphs(old_body, new_body[len(old_body):])):
        raise _Invalid(f"{path}: a report may only append options to its note (and text to its body); "
                       "any other change to the note is a separate pull request")


def _design_note(changes: list[Change], base: Path, merged: Path) -> Classification | None:
    """The Design Note shapes: a report, a new note, a new option, a note change; None otherwise."""
    if not changes or not all(c.path.startswith("design-notes/") for c in changes):
        return None
    notes = [c for c in changes if NOTE_PATH.match(c.path)]
    reports = [c for c in changes if REPORT_PATH.match(c.path)]
    if len(changes) == 1 and reports:
        report = reports[0]
        if report.status in {"A", "M"}:
            _read(merged, report.path)
        return Classification(REPORT, note=REPORT_PATH.match(report.path).group(1), report=report.path)
    if len(changes) == 1 and notes and notes[0].status == "M":
        _read(merged, notes[0].path)
        return Classification(NOTE_CHANGE, note=NOTE_PATH.match(notes[0].path).group(1))
    if len(changes) != 2 or len(notes) != 1 or len(reports) != 1:
        return None
    note, report = notes[0], reports[0]
    note_id = NOTE_PATH.match(note.path).group(1)
    if REPORT_PATH.match(report.path).group(1) != note_id:
        return None
    if note.status == "A" and report.status == "A":
        _read(merged, note.path)
        _read(merged, report.path)
        return Classification(NEW_NOTE, note=note_id, report=report.path)
    if note.status == "M" and report.status in {"A", "M"}:
        _appends_options(note.path, base, merged)
        _read(merged, report.path)
        return Classification(NEW_OPTION, note=note_id, report=report.path)
    return None


def _single(change: Change, base: Path, merged: Path) -> Classification:
    """The one data change of a pull request that touches nothing else.

    A deletion or an edit that is not a modified Finding is maintainer work (RULE_CHANGE);
    an addition that is neither a Finding nor a confirmation is INVALID.
    """
    if fid := _finding_id(change, "A"):
        _read(merged, change.path)
        return Classification(SUBMISSION, fid)
    if fid := _confirmation_of(change, "A"):
        _read(merged, change.path)
        login = PurePosixPath(change.path).stem.lower()
        folder = base / "confirmations" / fid
        if folder.is_dir() and any(p.stem.lower() == login for p in folder.glob("*.md")):
            raise _Invalid(f"a confirmation from {login} already exists for {fid}; "
                           "ask a maintainer to edit it instead")
        return Classification(CONFIRMATION, fid)
    if _finding_id(change, "M"):
        if _read(base, change.path)[0].get("status") == "disputed":
            return _resolution(change, [], base, merged)
        return _promotion(change, base, merged)
    if change.status != "A":
        return Classification(RULE_CHANGE)
    raise _Invalid(f"{change.path}: expected an added findings/<topic>/F-<four or more digits>.md, "
                   "an added confirmations/F-<four or more digits>/<login>.md, or a Design Note "
                   "report design-notes/<id>/<login>--<project>.md (a new note comes with its first "
                   "report)")


def _classify(changes: list[Change], base: Path, merged: Path) -> Classification:
    if any(c.mode in FORBIDDEN_MODES for c in changes):
        raise _Invalid("symbolic links and submodules are not allowed")

    if note := _design_note(changes, base, merged):
        return note

    added = [c for c in changes if _finding_id(c, "A")]
    topics = [c for c in changes if c.path == "topics.yml" and c.status == "M"]
    if len(changes) == 2 and len(added) == 1 and len(topics) == 1:
        return _new_topic(added[0], base, merged)

    modified = [c for c in changes if _finding_id(c, "M")]
    if len(modified) == 1:
        fid = _finding_id(modified[0], "M")
        rest = [c for c in changes if c is not modified[0]]
        if rest and all(_confirmation_of(c, "M") == fid for c in rest):
            return _resolution(modified[0], rest, base, merged)

    if len(changes) == 1 and changes[0].status in {"A", "M"} and DIGEST_PATH.match(changes[0].path):
        _read(merged, changes[0].path)
        return Classification(DIGEST)

    data = [c for c in changes if _is_data(c.path)]
    if data and (len(data) > 1 or len(changes) > 1):
        if all(c.status == "A" for c in data):
            raise _Invalid(SPLIT)
        # Moving, deleting or editing several data files (e.g. a topic merge) is maintainer work.
        return Classification(RULE_CHANGE)
    if data:
        return _single(data[0], base, merged)
    if changes and all(c.path in GOVERNANCE_FILES and c.status == "M" for c in changes):
        return Classification(GOVERNANCE)
    return Classification(RULE_CHANGE)


def classify(changes: list[Change], base: Path, merged: Path) -> Classification:
    """The kind of a pull request; INVALID carries the problems that block it."""
    try:
        return _classify(changes, Path(base), Path(merged))
    except _Invalid as exc:
        return Classification(INVALID, None, [str(exc)])
