"""Design Notes: one design question, with each project's lived experience as reports."""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from kb.load import _date, _optional, read_document
from kb.model import DesignNote, NoteOption, Report, Rules

NOTE_ID = r"DN-(?:\d{4}|[1-9]\d{4,})"  # like Finding ids
NOTE_ID_PATTERN = re.compile(rf"^{NOTE_ID}$")
LOGIN_PART = r"[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}"  # a GitHub login never holds "--"
NOTE_PATH = re.compile(rf"^design-notes/({NOTE_ID})/note\.md$")
NUMBER_PART = r"[2-9]|[1-9][0-9]"  # a further report of the same account on the note: <login>--2 ...
NOT_NOTE = r"(?i:(?!note(?:\.md)?$))"  # note.md is the note itself, never a report
REPORT_PATH = re.compile(rf"^design-notes/({NOTE_ID})/{NOT_NOTE}({LOGIN_PART})(?:--({NUMBER_PART}))?\.md$")
REPORT_NAME = re.compile(rf"^{NOT_NOTE}({LOGIN_PART})(?:--({NUMBER_PART}))?$")
NONE = "none"


def _text(meta: dict, key: str) -> str:
    value = meta.get(key)
    return "" if value is None else str(value)


def _option(data) -> NoteOption:
    data = data if isinstance(data, dict) else {}
    superseded_by = data.get("superseded_by")
    return NoteOption(_text(data, "id"), _text(data, "name"), _text(data, "state"),
                      None if superseded_by is None else str(superseded_by))


def note_from(meta: dict, body: str, path: Path) -> DesignNote:
    options = meta.get("options")
    return DesignNote(
        id=_text(meta, "id"),
        title=_text(meta, "title"),
        topic=_text(meta, "topic"),
        author=_text(meta, "author"),
        status=_text(meta, "status"),
        created=_date(meta.get("created")),
        options=[_option(o) for o in options] if isinstance(options, list) else [],
        body=body,
        path=path,
        sample=meta.get("sample") is True,
    )


def report_from(meta: dict, body: str, path: Path) -> Report:
    previously = meta.get("previously")
    return Report(
        note=_text(meta, "note"),
        account=_text(meta, "account"),
        project=_text(meta, "project"),
        uses=_text(meta, "uses"),
        previously=[str(p) for p in previously] if isinstance(previously, list) else [],
        updated=_date(meta.get("updated")),
        body=body,
        path=path,
        sample=meta.get("sample") is True,
        sealed=_optional(meta, "sealed"),
    )


def _files(root: Path):
    folder = Path(root) / "design-notes"
    return sorted(folder.rglob("*.md")) if folder.is_dir() else []


def load_notes(root: Path) -> list[DesignNote]:
    return [note_from(*read_document(p), p) for p in _files(root) if p.name == "note.md"]


def load_reports(root: Path) -> list[Report]:
    return [report_from(*read_document(p), p) for p in _files(root) if p.name != "note.md"]


def next_note_id(root: Path) -> str:
    folder = Path(root) / "design-notes"
    numbers = [int(p.name[3:]) for p in folder.iterdir()
               if p.is_dir() and NOTE_ID_PATTERN.match(p.name)] if folder.is_dir() else []
    return f"DN-{max(numbers, default=0) + 1:04d}"


@dataclass(frozen=True)
class OptionCount:
    """How many projects use an option now and how many left it; counts only, no names."""
    option: str
    using: int
    left: int
    went: dict[str, int]
    in_decline: bool


def project_positions(reports: list[Report],
                      project_of: Callable[[Report], str | None]) -> dict[str, tuple[str, set[str]]]:
    """Per project: what it uses now (its latest report; ties go to the account sorting last)
    and the union of what its reports list in `previously`. A report whose project is None
    (sealed and unreadable here) is skipped."""
    by_project: dict[str, list[Report]] = {}
    for report in reports:
        project = project_of(report)
        if project is not None:
            by_project.setdefault(project, []).append(report)
    positions = {}
    for project, group in by_project.items():
        latest = max(group, key=lambda r: (r.updated or date.min, r.account.lower()))
        positions[project] = (latest.uses, {o for r in group for o in r.previously})
    return positions


def option_counts(note: DesignNote, reports: list[Report], rules: Rules,
                  project_of: Callable[[Report], str | None]) -> list[OptionCount]:
    """Per option, in the note's order: how many projects use it now, how many left it and
    where they went; in decline when enough projects left it and more left than use it."""
    positions = project_positions([r for r in reports if r.note == note.id], project_of)
    counts = []
    for option in note.options:
        using = [p for p, (uses, _) in positions.items() if uses == option.id]
        left = [p for p, (uses, before) in positions.items()
                if option.id in before and uses != option.id]
        went = dict(sorted(Counter(positions[p][0] for p in left).items()))
        in_decline = len(left) >= rules.design_decline_min_projects and len(left) > len(using)
        counts.append(OptionCount(option.id, len(using), len(left), went, in_decline))
    return counts


def find_notes(root: Path, terms: list[str], topic: str | None = None,
               include_retired: bool = False) -> list[DesignNote]:
    """Notes holding every term (case-insensitive) in the title, body or option names."""
    found = []
    for note in load_notes(root):
        text = " ".join([note.title, note.body, *(o.name for o in note.options)]).lower()
        if (include_retired or note.status != "retired") and (topic is None or note.topic == topic) \
                and all(term.lower() in text for term in terms):
            found.append(note)
    return sorted(found, key=lambda n: (len(n.id), n.id))  # DN-9999 before DN-10000


def report_account(base: Path, path: str) -> str | None:
    """The lowercased account of the report at `path` on main; None when it is new."""
    file = Path(base) / path
    if not file.is_file():
        return None
    return report_from(*read_document(file), file).account.lower()
