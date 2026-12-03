"""The gate: decide whether a classified pull request is merged, closed, held or failed.

Eligibility, Findings, confirmations and rules come from `base` (main) and from the private
store (tracked projects and memberships). Only the PR's own new or changed file is read from
`merged`. A sealed project is read with the private key and never written into a decision: no
message names a project.
"""

from dataclasses import dataclass
from pathlib import Path

from kb.changes import (CONFIRMATION, DIGEST, GOVERNANCE, INVALID, NEW_NOTE, NEW_OPTION, NEW_TOPIC,
                        NOTE_CHANGE, PROMOTION, REPORT, RESOLUTION, RULE_CHANGE, SUBMISSION, Change,
                        Classification)
from kb.checks import OPTION_ID, validate_repo
from kb.eligibility import load_eligible, load_maintainers
from kb.private import Private
from kb.errors import DocumentError
from kb.load import (confirmation_from, digest_from, finding_from, gpu_value, load_confirmations,
                     load_findings, load_rules, read_document)
from kb.model import DesignNote, Finding, Report
from kb.notes import NONE, load_reports, note_from, report_account, report_from
from kb.seal import SealError, item_project
from kb.status import StatusResult, promotable

MERGE, CLOSE, HOLD, FAIL = "merge", "close", "hold", "fail"
NEEDS_MAINTAINER = "needs-maintainer"
REDACTION = "report-redaction"  # a Decision kind: a maintainer changing someone else's report
DESIGN_NOTE = "design-note"
HELD = {
    RESOLUTION: ("disputed", "Resolving the dispute on {finding} needs maintainer approvals."),
    GOVERNANCE: ("governance", "Changes to MAINTAINERS or CONTRIBUTORS need maintainer approvals."),
    RULE_CHANGE: ("rule-change", "This changes rules or tooling; it needs maintainer approvals "
                                 "and the owner's approval."),
}
ACCESS = ("Only contributors of a tracked project and accounts listed in CONTRIBUTORS "
          "can submit or confirm Findings. To be added, open an \"Access request\" issue.")
NO_STORE = ("the gate cannot read the private store; a maintainer must check the configuration "
            "(nothing was decided)")
NO_KEY = ("the gate cannot read sealed fields; a maintainer must check the configuration "
          "(nothing was decided)")
RESEAL = ("{path}: the sealed field cannot be read; run `python -m kb seal --project <owner/repo>` "
          "again and replace it")
UNTRACKED = "{path}: the stated project is not a tracked project"


@dataclass(frozen=True)
class PullRequest:
    number: int
    author: str
    labels: frozenset[str]
    head_sha: str

    @classmethod
    def from_json(cls, data: dict) -> "PullRequest":
        """From GitHub's pull request object: `number`, `user.login`, `labels[].name`, `head.sha`."""
        return cls(int(data["number"]), str(data["user"]["login"]),
                   frozenset(str(label["name"]) for label in data.get("labels") or []),
                   str(data["head"]["sha"]))


@dataclass
class Decision:
    action: str
    kind: str
    finding: str | None
    labels: list[str]
    message: str


class _Stop(Exception):
    """A rule decided the pull request before the end of its checks."""

    def __init__(self, action: str, message: str, labels: list[str] | None = None):
        super().__init__(message)
        self.action, self.message, self.labels = action, message, labels or []


def _relative(path: Path, root: Path) -> str | None:
    """The path relative to `root`, or None when it lies outside it."""
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        try:
            return Path(path).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return None


def _touched_problems(changes: list[Change], merged: Path) -> list[str]:
    """Problems in the files the PR touches; a problem outside `merged` counts (fail closed)."""
    touched = {c.path for c in changes}
    problems = []
    for problem in validate_repo(merged):
        path = _relative(problem.path, merged)
        if path is None or path in touched:
            problems.append(f"{path or Path(problem.path).as_posix()}: {problem.message}")
    return problems


def _own_file(changes: list[Change], folder: str) -> Change:
    return next(c for c in changes if c.path.startswith(folder) and c.status in {"A", "M"})


def _base_finding(base: Path, finding_id: str) -> Finding:
    for finding in load_findings(base):
        if finding.id == finding_id:
            return finding
    raise _Stop(FAIL, f"Finding {finding_id} does not exist on main.")


@dataclass(frozen=True)
class _Store:
    """What the gate reads outside the public trees: the private store and the sealing key."""
    private: Private
    key: bytes | None


def _eligible(login: str, base: Path, store: _Store, verb: str) -> None:
    if login.lower() not in load_eligible(base, store.private):
        raise _Stop(CLOSE, f"@{login} is not eligible to {verb}. {ACCESS}")


def _project(item, path: str, store: _Store) -> str:
    """The item's project id, shown or sealed; it must be a tracked project. Never put in a message."""
    try:
        project = item_project(item.project, item.sealed, store.key, _account(item))
    except SealError:
        raise _Stop(FAIL, RESEAL.format(path=path)) from None
    if project is None:
        raise _Stop(FAIL, NO_KEY if item.sealed else UNTRACKED.format(path=path))
    if project not in store.private.projects():
        raise _Stop(FAIL, UNTRACKED.format(path=path))
    return project


def has_needs_maintainer(pr: PullRequest) -> bool:
    return NEEDS_MAINTAINER in {label.lower() for label in pr.labels}


def _needs_maintainer(pr: PullRequest) -> None:
    if has_needs_maintainer(pr):
        raise _Stop(HOLD, "This pull request is held for a maintainer (label needs-maintainer).",
                    [NEEDS_MAINTAINER])


def _id_free(base: Path, finding_id: str) -> None:
    findings = load_findings(base)
    if finding_id in {f.id for f in findings} | {f.path.stem for f in findings}:
        raise _Stop(FAIL, f"id {finding_id} is already taken; run `python -m kb next-id` and rename")


def _submission(c: Classification, changes: list[Change], pr: PullRequest,
                base: Path, merged: Path, store: _Store) -> Decision:
    _eligible(pr.author, base, store, "submit Findings")
    change = _own_file(changes, "findings/")
    finding = finding_from(*read_document(merged / change.path), merged / change.path)
    if finding.author.lower() != pr.author.lower():
        raise _Stop(FAIL, f"{change.path}: author '{finding.author}' must be the pull request's "
                          f"author '{pr.author}'")
    if finding.status != "proposed":
        raise _Stop(FAIL, f"{change.path}: status must be 'proposed', not '{finding.status}'")
    _project(finding, change.path, store)
    if c.kind == NEW_TOPIC:
        return Decision(HOLD, c.kind, c.finding, [NEW_TOPIC],
                        f"{c.finding} adds the new topic '{finding.topic}'; "
                        "a maintainer must approve the topic.")
    _needs_maintainer(pr)
    return Decision(MERGE, c.kind, c.finding, [], f"{c.finding} passes every check.")


def _confirmation(c: Classification, changes: list[Change], pr: PullRequest,
                  base: Path, merged: Path, store: _Store) -> Decision:
    change = _own_file(changes, "confirmations/")
    file = merged / change.path
    confirmation = confirmation_from(*read_document(file), file)
    login = pr.author.lower()
    if file.stem.lower() != login or confirmation.account.lower() != login:
        raise _Stop(FAIL, "a confirmation must be opened by the account it names "
                          f"('{confirmation.account}'), not by '{pr.author}'")
    _eligible(pr.author, base, store, "confirm Findings")
    _project(confirmation, change.path, store)
    finding = _base_finding(base, c.finding)
    if finding.author.lower() == login:
        raise _Stop(FAIL, f"the author of {c.finding} cannot confirm or dispute it")
    if finding.status == "retired":
        raise _Stop(FAIL, f"{c.finding} is retired and takes no confirmations")
    _needs_maintainer(pr)
    return Decision(MERGE, c.kind, c.finding, [], f"The {confirmation.kind} of {c.finding} "
                                                  "passes every check.")


def _promotion(c: Classification, changes: list[Change], base: Path, merged: Path,
               store: _Store) -> Decision:
    change = _own_file(changes, "findings/")
    new = finding_from(*read_document(merged / change.path), merged / change.path)
    expected = promotable(_base_finding(base, c.finding), load_confirmations(base),
                          load_eligible(base, store.private), load_rules(base))
    if expected is None:
        raise _Stop(FAIL, f"{c.finding} is not promotable by the maintainer path on main")
    if StatusResult(new.status, new.scope.gpu) != expected:
        raise _Stop(FAIL, f"{c.finding} must be promoted to status '{expected.status}' with "
                          f"scope.gpu {gpu_value(expected.gpu)!r}")
    return Decision(HOLD, c.kind, c.finding, [PROMOTION],
                    f"{c.finding} can be promoted by the maintainer path; it needs maintainer approvals.")


def _digest(changes: list[Change], base: Path, merged: Path) -> Decision:
    """A Digest waits for maintainers; an adopted one may cite only Findings confirmed on main."""
    digest = digest_from(*read_document(merged / changes[0].path), merged / changes[0].path)
    old_file = base / changes[0].path
    if digest.status == "under-review" and old_file.is_file():
        old = digest_from(*read_document(old_file), old_file)
        if old.status == "under-review" and (old.body, old.findings) != (digest.body, digest.findings):
            raise _Stop(FAIL, "this Digest went under review on main; a new text must set its status "
                              "(adopted or retired). Close this pull request; the status workflow "
                              "proposes a new one.")
    findings = {f.id: f for f in load_findings(base)}
    if other := [i for i in digest.findings if i in findings and findings[i].topic != digest.topic]:
        raise _Stop(FAIL, f"a Digest may cite only Findings of its Topic: {', '.join(other)}")
    if digest.status == "adopted":
        status = {i: f.status for i, f in findings.items()}
        if bad := [i for i in digest.findings if status.get(i) != "confirmed"]:
            raise _Stop(FAIL, f"an adopted Digest may cite only confirmed Findings: {', '.join(bad)}")
    return Decision(HOLD, DIGEST, None, [DIGEST], "This Digest needs maintainer approvals.")


def _note_file(tree: Path, note_id: str) -> DesignNote | None:
    file = tree / "design-notes" / note_id / "note.md"
    return note_from(*read_document(file), file) if file.is_file() else None


def _report_file(tree: Path, path: str) -> Report:
    return report_from(*read_document(tree / path), tree / path)


def _named(report: Report) -> set[str]:
    return ({report.uses} | set(report.previously)) - {NONE}


def _listed_on_main(c: Classification, base: Path, merged: Path) -> None:
    """A lone report may name only the options of the note on main (checked before validation,
    whose message would not say how to add an option)."""
    try:
        note, report = _note_file(base, c.note), _report_file(merged, c.report)
    except (DocumentError, OSError):
        return  # validation reports it
    if note is None:
        return
    if unlisted := sorted(_named(report) - {o.id for o in note.options}):
        # Only option-shaped ids are echoed: the gate comment must not carry untrusted text.
        named = ", ".join(i if OPTION_ID.match(i) else "(an invalid option id)" for i in unlisted)
        raise _Stop(FAIL, f"not an option of {c.note}: {named}; append it to the note's options in "
                          "this pull request; a maintainer approves it")


def _open_note(base: Path, note_id: str) -> DesignNote:
    note = _note_file(base, note_id)
    if note is None:
        raise _Stop(FAIL, f"Design Note {note_id} does not exist on main.")
    if note.status != "open":
        raise _Stop(FAIL, f"{note_id} is {note.status} and takes no reports")
    return note


def _own_report(c: Classification, change: Change, pr: PullRequest, base: Path,
                merged: Path, store: _Store) -> tuple[Report, str]:
    """The added or edited report of the pull request's author and its project, with the checks
    every report needs."""
    login = pr.author.lower()
    report = _report_file(merged, c.report)
    if report.account.lower() != login:
        raise _Stop(FAIL, f"a report must be opened by the account it names ('{report.account}'), "
                          f"not by '{pr.author}'")
    _eligible(pr.author, base, store, "report on Design Notes")
    _open_note(base, c.note)
    project = _project(report, c.report, store)
    if change.status == "A":
        stem = Path(c.report).stem.lower()
        folder = base / "design-notes" / c.note
        if folder.is_dir() and any(p.stem.lower() == stem for p in folder.glob("*.md")):
            raise _Stop(FAIL, f"{c.report} already exists on {c.note}; edit it instead")
    others = [other for other in load_reports(base)
              if other.note == c.note and other.account.lower() == login
              and other.path.name.lower() != Path(c.report).name.lower()]
    if store.key is None and any(other.sealed for other in others):
        raise _Stop(FAIL, NO_KEY)  # cannot tell whether this report duplicates a sealed one
    if any(_same_project(other, project, store) for other in others):
        raise _Stop(FAIL, f"you already reported for this project on {c.note}; edit that report")
    return report, project


def _account(item) -> str:
    """The account that owns an item: a Finding's author, a confirmation's or report's account."""
    return item.author if isinstance(item, Finding) else item.account


def _same_project(report: Report, project: str, store: _Store) -> bool:
    """Whether a report on main states `project`; an unreadable one never matches."""
    try:
        return item_project(report.project, report.sealed, store.key, report.account) == project
    except SealError:
        return False


def _member_or_held(project: str, pr: PullRequest, store: _Store) -> None:
    if not store.private.is_member(pr.author, project):
        raise _Stop(HOLD, f"@{pr.author} is not a member of the stated project; a maintainer must "
                          "approve this report.", [NEEDS_MAINTAINER])
    _needs_maintainer(pr)


def _report(c: Classification, changes: list[Change], pr: PullRequest,
            base: Path, merged: Path, store: _Store) -> Decision:
    change = changes[0]
    owner = report_account(base, c.report)
    if owner is not None and owner != pr.author.lower():
        if pr.author.lower() in load_maintainers(base):
            return Decision(HOLD, REDACTION, None, [DESIGN_NOTE],
                            f"A maintainer is changing @{owner}'s report on {c.note}; it needs "
                            "maintainer approvals.")
        raise _Stop(FAIL, "only the report's author may change it; a maintainer may redact it with "
                          "2 approvals")
    if change.status == "D":
        return Decision(MERGE, REPORT, None, [], f"@{pr.author} removes their own report on {c.note}.")
    _, project = _own_report(c, change, pr, base, merged, store)
    _member_or_held(project, pr, store)
    return Decision(MERGE, REPORT, None, [], f"The report on {c.note} passes every check.")


def _new_note(c: Classification, changes: list[Change], pr: PullRequest,
              base: Path, merged: Path, store: _Store) -> Decision:
    note, report = _note_file(merged, c.note), _report_file(merged, c.report)
    login = pr.author.lower()
    if note.author.lower() != login or report.account.lower() != login:
        raise _Stop(FAIL, f"the note's author and its first report must be the pull request's author "
                          f"'{pr.author}'")
    _eligible(pr.author, base, store, "open Design Notes")
    project = _project(report, c.report, store)
    if note.status != "open":
        raise _Stop(FAIL, f"a new note must be open, not '{note.status}'")
    if old := [o.id for o in note.options if o.state != "current"]:
        raise _Stop(FAIL, f"every option of a new note must be current: {', '.join(old)}")
    message = (f"{c.note} is a new Design Note; a maintainer checks that its question and options "
               "are neutral.")
    labels = [DESIGN_NOTE]
    if not store.private.is_member(login, project):
        labels.append(NEEDS_MAINTAINER)
        message += f" @{pr.author} is not a member of the stated project."
    return Decision(HOLD, NEW_NOTE, None, labels, message)


def _new_option(c: Classification, changes: list[Change], pr: PullRequest,
                base: Path, merged: Path, store: _Store) -> Decision:
    owner = report_account(base, c.report)
    if owner is not None and owner != pr.author.lower():
        raise _Stop(FAIL, "only the report's author may change it; a maintainer may redact it with "
                          "2 approvals")
    change = next(ch for ch in changes if ch.path == c.report)
    report, project = _own_report(c, change, pr, base, merged, store)
    listed = {o.id for o in _note_file(base, c.note).options}
    appended = [o for o in _note_file(merged, c.note).options if o.id not in listed]
    if bad := [o.id for o in appended if o.state != "current" or o.superseded_by is not None]:
        raise _Stop(FAIL, f"an appended option must be current: {', '.join(bad)}")
    if unnamed := [o.id for o in appended if o.id not in _named(report)]:
        raise _Stop(FAIL, f"an appended option must be named by the report: {', '.join(unnamed)}")
    message = (f"This report adds the option {', '.join(o.id for o in appended)} to {c.note}; "
               "a maintainer must approve it.")
    labels = [DESIGN_NOTE]
    if not store.private.is_member(pr.author, project):
        labels.append(NEEDS_MAINTAINER)
        message += f" @{pr.author} is not a member of the stated project."
    return Decision(HOLD, NEW_OPTION, None, labels, message)


def _note_change(c: Classification, base: Path, merged: Path) -> Decision:
    path = f"design-notes/{c.note}/note.md"
    (old, _), (new, _) = read_document(base / path), read_document(merged / path)
    if changed := [k for k in ("id", "author", "created") if old.get(k) != new.get(k)]:
        raise _Stop(FAIL, f"a note's {', '.join(changed)} never change")
    kept = {o.id for o in _note_file(merged, c.note).options}
    if gone := [o.id for o in _note_file(base, c.note).options if o.id not in kept]:
        raise _Stop(FAIL, f"options are never removed or renamed by id: {', '.join(gone)}")
    return Decision(HOLD, NOTE_CHANGE, None, [DESIGN_NOTE],
                    f"Changes to {c.note} need maintainer approvals.")


def _note_id_free(base: Path, note_id: str) -> None:
    if (base / "design-notes" / note_id).exists():
        raise _Stop(FAIL, f"id {note_id} is already taken; run `python -m kb next-id --note` and rename")


def _decide(c: Classification, changes: list[Change], pr: PullRequest,
            base: Path, merged: Path, store: _Store) -> Decision:
    if not store.private.configured:
        raise _Stop(FAIL, NO_STORE)
    if c.kind == INVALID:
        raise _Stop(FAIL, "\n".join(c.problems))
    if c.kind in {SUBMISSION, NEW_TOPIC}:
        _id_free(base, c.finding)  # before validation, which reports the clash less helpfully
    if c.kind == NEW_NOTE:
        _note_id_free(base, c.note)
    if c.kind == REPORT and changes[0].status != "D":
        _listed_on_main(c, base, merged)
    if problems := _touched_problems(changes, merged):
        raise _Stop(FAIL, "\n".join(problems))
    if c.kind in {SUBMISSION, NEW_TOPIC}:
        return _submission(c, changes, pr, base, merged, store)
    if c.kind == CONFIRMATION:
        return _confirmation(c, changes, pr, base, merged, store)
    if c.kind == PROMOTION:
        return _promotion(c, changes, base, merged, store)
    if c.kind == DIGEST:
        return _digest(changes, base, merged)
    if c.kind == REPORT:
        return _report(c, changes, pr, base, merged, store)
    if c.kind == NEW_NOTE:
        return _new_note(c, changes, pr, base, merged, store)
    if c.kind == NEW_OPTION:
        return _new_option(c, changes, pr, base, merged, store)
    if c.kind == NOTE_CHANGE:
        return _note_change(c, base, merged)
    if c.kind in HELD:
        label, message = HELD[c.kind]
        return Decision(HOLD, c.kind, c.finding, [label], message.format(finding=c.finding))
    raise _Stop(FAIL, f"unknown kind '{c.kind}'")


def decide(c: Classification, changes: list[Change], pr: PullRequest,
           base: Path, merged: Path, private: Private, key: bytes | None) -> Decision:
    """What the gate does with the pull request: merge, close, hold or fail.

    Without a configured private store it fails (nothing is merged or closed); a sealed project
    needs `key`.
    """
    try:
        return _decide(c, changes, pr, Path(base), Path(merged), _Store(private, key))
    except _Stop as stop:
        return Decision(stop.action, c.kind, c.finding, stop.labels, stop.message)
