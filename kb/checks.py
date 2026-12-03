"""Deterministic checks every file must pass before it can be merged."""

import re
from dataclasses import dataclass
from pathlib import Path


from kb.errors import DocumentError
from kb.load import confirmation_from, digest_from, finding_from, load_rules, load_topics, read_document
from kb.notes import NONE, NOTE_ID_PATTERN, REPORT_NAME, note_from, report_from
from kb.private import project_id
from kb.seal import looks_sealed

STATUSES = {"proposed", "confirmed", "disputed", "retired"}
GPUS = {"nvidia", "amd", "intel"}
SCOPE_WAVES = {"any", "32", "64"}
KINDS = {"confirm", "dispute"}
FINDING_FIELDS = ("id", "title", "status", "topic", "author", "scope", "created")
CONFIRMATION_FIELDS = ("finding", "account", "kind", "gpu", "driver")
ID = r"F-(?:\d{4}|[1-9]\d{4,})"  # four digits, or more without a leading zero
ID_PATTERN = re.compile(rf"^{ID}$")
ID_IN_TEXT = re.compile(rf"\b{ID}\b")
DIGEST_FIELDS = ("topic", "status", "findings", "adopted")
DIGEST_KEYS = set(DIGEST_FIELDS) | {"sample"}
DIGEST_STATUSES = {"adopted", "under-review", "retired"}
MAX_DIGEST_BODY = 8000
NOTE_FIELDS = ("id", "title", "topic", "author", "status", "created", "options")
NOTE_KEYS = set(NOTE_FIELDS) | {"sample"}
NOTE_STATUSES = {"open", "retired"}
OPTION_KEYS = {"id", "name", "state", "superseded_by"}
OPTION_STATES = {"current", "superseded"}
OPTION_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_OPTION_ID = 40
MIN_OPTIONS = 2
REPORT_FIELDS = ("note", "account", "uses", "previously", "updated")
REPORT_KEYS = set(REPORT_FIELDS) | {"project", "sealed", "sample"}
TOPIC = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)*$")
MAX_TITLE = 100
MAX_BODY = 4000

FINDING_KEYS = set(FINDING_FIELDS) | {"project", "sealed", "evidence", "sample"}
CONFIRMATION_KEYS = set(CONFIRMATION_FIELDS) | {"project", "commit", "sealed", "resolved", "sample"}
FLAGS = ("resolved", "sample")
MAX_FIELD = {"title": MAX_TITLE, "evidence": 200, "commit": 64, "driver": 50, "sealed": 700}
OPAQUE = {"sealed"}  # ciphertext: only its shape is checked
MAX_FIELD_DEFAULT = 100
LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")


def _valid_gpu(gpu: tuple[str, ...]) -> bool:
    if gpu == ("any",):
        return True
    return bool(gpu) and len(set(gpu)) == len(gpu) and set(gpu) <= GPUS


FENCE = re.compile(r"^\s*(```|~~~)")
LIST_ITEM = re.compile(r"^\s{0,3}([-*+]|\d+[.)])\s")
HTML_CODE = re.compile(r"<\s*(pre|code|script)\b", re.IGNORECASE)
# Byte runs: 8+ hex pairs separated by spaces/newlines or commas, 0x-prefixed
# bytes, or one long unbroken hex string. A run made only of decimal digits
# (timings, counts) is not treated as a dump.
HEX_PAIRS = re.compile(r"(?:\b[0-9A-Fa-f]{2}\b[\s,;]+){7}\b[0-9A-Fa-f]{2}\b")
HEX_0X = re.compile(r"(?:0[xX][0-9A-Fa-f]{1,2}[\s,;]+){7}0[xX][0-9A-Fa-f]{1,2}")
HEX_LONG = re.compile(r"[0-9A-Fa-f]{64,}")
LOCAL_PATH = re.compile(r"[A-Za-z]:[\\/]|\\\\[A-Za-z0-9]|(?:^|\s)~/|/home/|/Users/")
# An assembly line: a lowercase mnemonic and a comma-separated operand list, or a bare ret/nop.
ASM_LINE = re.compile(r"^\s*(?:[a-z][a-z0-9_.]{1,12}\s+[\w\[\]+\-*.:#]+(?:\s*,\s*[\w\[\]+\-*.:#]+)+|ret|nop)\s*$")
ASM_RUN = 2


@dataclass(frozen=True)
class Problem:
    path: Path
    message: str


def _content_problems(text: str) -> list[str]:
    """Checks that apply to any text, in the body or in a frontmatter value."""
    problems = []
    if any(re.search(r"[A-Fa-f]", m.group()) for m in HEX_PAIRS.finditer(text)) \
            or HEX_0X.search(text) or HEX_LONG.search(text):
        problems.append("hex dumps are not allowed")
    if LOCAL_PATH.search(text):
        problems.append("local file paths are not allowed")
    if HTML_CODE.search(text):
        problems.append("HTML code elements are not allowed")
    return problems


def check_body(body: str, limit: int = MAX_BODY) -> list[str]:
    problems = []
    if len(body) > limit:
        problems.append(f"body is longer than {limit} characters")
    in_list = False
    asm_lines = 0
    for number, line in enumerate(body.splitlines(), start=1):
        indent = len(line) - len(line.lstrip(" "))
        if FENCE.match(line):
            problems.append(f"line {number}: code blocks are not allowed")
        if line.startswith("\t"):
            problems.append(f"line {number}: indented code blocks are not allowed")
        elif LIST_ITEM.match(line):
            in_list = True
        elif line.strip() and (indent >= 6 or (indent >= 4 and not in_list)):
            problems.append(f"line {number}: indented code blocks are not allowed")
        elif line.strip() and indent < 4:
            in_list = False
        asm_lines = asm_lines + 1 if ASM_LINE.match(line) else 0
        if asm_lines == ASM_RUN:
            problems.append(f"line {number}: assembly is not allowed")
    problems += _content_problems(body)
    return problems


def _string_values(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _string_values(v)
    elif isinstance(value, list):
        for v in value:
            yield from _string_values(v)
    elif isinstance(value, str):
        yield value


def check_frontmatter(meta: dict, allowed: set[str]) -> list[str]:
    problems = [f"unknown field '{k}'" for k in meta if k not in allowed]
    for key in FLAGS:
        if key in meta and not isinstance(meta[key], bool):
            problems.append(f"'{key}' must be true or false")
    for key, value in meta.items():
        for text in _string_values(value):
            limit = MAX_FIELD.get(key, MAX_FIELD_DEFAULT)
            if len(text) > limit:
                problems.append(f"'{key}' is longer than {limit} characters")
            if "\n" in text:
                problems.append(f"'{key}' must be a single line")
            if key not in OPAQUE:
                problems += [f"'{key}': {p}" for p in _content_problems(text)]
    return problems


def _missing(meta: dict, fields) -> list[str]:
    return [f"missing field '{f}'" for f in fields if meta.get(f) in (None, "")]


def _given(meta: dict, key: str) -> bool:
    return meta.get(key) not in (None, "")


def _project_or_sealed(meta: dict, shown: tuple[str, ...] = ("project",)) -> list[str]:
    """Exactly one of the shown project (with its companion fields) or a sealed value."""
    if _given(meta, "sealed"):
        problems = [f"a sealed item must not show '{k}'; it lives inside the sealed value"
                    for k in shown if _given(meta, k)]
        if not looks_sealed(str(meta["sealed"])):
            problems.append("sealed is not a value printed by `python -m kb seal`")
        return problems
    problems = _missing(meta, shown)
    if problems:
        problems.append("give 'project' to show it, or 'sealed' (from `python -m kb seal`) to hide it")
    elif project_id(str(meta["project"])) is None:
        problems.append(f"project '{meta['project']}' must be a GitHub repository written owner/repo")
    return problems


def _check_finding(path, meta, body, root, topics) -> list[str]:
    problems = _missing(meta, FINDING_FIELDS) + _project_or_sealed(meta)
    f = finding_from(meta, body, path)
    if f.id and not ID_PATTERN.match(f.id):
        problems.append(f"id '{f.id}' must look like F-0001 (four digits, or more without a leading zero)")
    if f.id and path.stem != f.id:
        problems.append(f"file name must be {f.id}.md")
    if f.status and f.status not in STATUSES:
        problems.append(f"status '{f.status}' must be one of {sorted(STATUSES)}")
    if f.topic and f.topic not in topics:
        problems.append(f"topic '{f.topic}' is not in topics.yml")
    folder = path.parent.relative_to(root / "findings").as_posix()
    if f.topic and folder != f.topic:
        problems.append(f"file must live in findings/{f.topic}/")
    if "scope" in meta and not _valid_gpu(f.scope.gpu):
        problems.append(f"scope.gpu {list(f.scope.gpu)} must be 'any', one vendor, or a list of "
                        f"distinct vendors from {sorted(GPUS)}")
    if "scope" in meta and f.scope.wave not in SCOPE_WAVES:
        problems.append(f"scope.wave '{f.scope.wave}' must be one of {sorted(SCOPE_WAVES)}")
    if "title" in meta and not isinstance(meta["title"], str):
        problems.append("'title' must be a string")
    if len(f.title) > MAX_TITLE:
        problems.append(f"title is longer than {MAX_TITLE} characters")
    if meta.get("created") is not None and f.created is None:
        problems.append("created must be a date like 2026-12-01")
    if f.author and not LOGIN.match(f.author):
        problems.append(f"author '{f.author}' must be a GitHub login (no '@', no spaces)")
    if "How to verify:" not in body:
        problems.append("body must contain 'How to verify:'")
    return problems + check_frontmatter(meta, FINDING_KEYS) + check_body(body)


def _check_confirmation(path, meta, body, finding_ids) -> list[str]:
    problems = _missing(meta, CONFIRMATION_FIELDS) + _project_or_sealed(meta, ("project", "commit"))
    c = confirmation_from(meta, body, path)
    if c.finding and c.finding not in finding_ids:
        problems.append(f"finding '{c.finding}' does not exist")
    if c.finding and path.parent.name != c.finding:
        problems.append(f"file must live in confirmations/{c.finding}/")
    if c.account and path.stem.lower() != c.account.lower():
        problems.append(f"account '{c.account}' does not match the file name '{path.stem}'")
    if c.kind and c.kind not in KINDS:
        problems.append(f"kind '{c.kind}' must be one of {sorted(KINDS)}")
    if c.gpu and c.gpu not in GPUS:
        problems.append(f"gpu '{c.gpu}' must be one of {sorted(GPUS)}")
    if c.account and not LOGIN.match(c.account):
        problems.append(f"account '{c.account}' must be a GitHub login (no '@', no spaces)")
    for key in ("commit", "driver"):
        if key in meta and not isinstance(meta[key], str):
            problems.append(f"'{key}' must be a quoted string")
    if c.kind == "dispute" and not body.strip():
        problems.append("a dispute must give its evidence in the body")
    return problems + check_frontmatter(meta, CONFIRMATION_KEYS) + check_body(body)


def _check_digest(path, meta, body, root, finding_ids, topics) -> list[str]:
    problems = _missing(meta, DIGEST_FIELDS)
    d = digest_from(meta, body, path)
    if d.topic and d.topic not in topics:
        problems.append(f"topic '{d.topic}' is not in topics.yml")
    if d.status and d.status not in DIGEST_STATUSES:
        problems.append(f"status '{d.status}' must be one of {sorted(DIGEST_STATUSES)}")
    if d.topic and path != root / "digests" / f"{d.topic}.md":
        problems.append(f"file must be digests/{d.topic}.md")
    if "findings" in meta and (not isinstance(meta["findings"], list) or not d.findings):
        problems.append("findings must be a non-empty list of Finding ids")
    for fid in d.findings:
        if fid not in finding_ids:
            problems.append(f"cited Finding {fid} does not exist")
    for fid in sorted(set(ID_IN_TEXT.findall(body)) - set(d.findings)):
        problems.append(f"the body mentions {fid}, which is not in findings")
    if meta.get("adopted") is not None and d.adopted is None:
        problems.append("adopted must be a date like 2026-12-02")
    return problems + check_frontmatter(meta, DIGEST_KEYS) + check_body(body, MAX_DIGEST_BODY)


def _check_options(meta: dict) -> list[str]:
    options = meta.get("options")
    if "options" not in meta:
        return []
    if not isinstance(options, list) or not all(isinstance(o, dict) for o in options):
        return ["options must be a list of {id, name, state} entries"]
    problems = []
    if len(options) < MIN_OPTIONS:
        problems.append(f"a note needs at least {MIN_OPTIONS} options")
    ids = [str(o.get("id", "")) for o in options]
    for option in options:
        oid = str(option.get("id", ""))
        problems += [f"option '{oid}': unknown field '{k}'" for k in option if k not in OPTION_KEYS]
        if not OPTION_ID.match(oid) or len(oid) > MAX_OPTION_ID:
            problems.append(f"option id '{oid}' must be lowercase words joined by '-', "
                            f"at most {MAX_OPTION_ID} characters")
        if ids.count(oid) > 1:
            problems.append(f"duplicate option id '{oid}'")
        if not isinstance(option.get("name"), str) or not option["name"].strip():
            problems.append(f"option '{oid}' needs a name")
        state, successor = option.get("state"), option.get("superseded_by")
        if state not in OPTION_STATES:
            problems.append(f"option '{oid}': state '{state}' must be one of {sorted(OPTION_STATES)}")
        if state == "superseded" and successor is None:
            problems.append(f"option '{oid}' is superseded and needs superseded_by")
        if state != "superseded" and successor is not None:
            problems.append(f"option '{oid}' has superseded_by but is not superseded")
        if successor is not None and (str(successor) == oid or str(successor) not in ids):
            problems.append(f"option '{oid}': superseded_by '{successor}' is not another option "
                            "of the note")
    return problems


def _check_note(path, meta, body, topics) -> list[str]:
    problems = _missing(meta, NOTE_FIELDS)
    n = note_from(meta, body, path)
    if n.id and not NOTE_ID_PATTERN.match(n.id):
        problems.append(f"id '{n.id}' must look like DN-0001")
    if n.id and path.parent.name != n.id:
        problems.append(f"file must be design-notes/{n.id}/note.md")
    if n.status and n.status not in NOTE_STATUSES:
        problems.append(f"status '{n.status}' must be one of {sorted(NOTE_STATUSES)}")
    if n.topic and n.topic not in topics:
        problems.append(f"topic '{n.topic}' is not in topics.yml")
    if n.author and not LOGIN.match(n.author):
        problems.append(f"author '{n.author}' must be a GitHub login (no '@', no spaces)")
    if "title" in meta and not isinstance(meta["title"], str):
        problems.append("'title' must be a string")
    if meta.get("created") is not None and n.created is None:
        problems.append("created must be a date like 2026-12-02")
    problems += _check_options(meta)
    return problems + check_frontmatter(meta, NOTE_KEYS) + check_body(body)


def _check_report(path, meta, body, notes) -> list[str]:
    problems = _missing(meta, REPORT_FIELDS) + _project_or_sealed(meta)
    r = report_from(meta, body, path)
    folder = path.parent.name
    if r.note and r.note != folder:
        problems.append(f"report for {r.note} must live in design-notes/{r.note}/")
    if folder not in notes:
        problems.append(f"design-notes/{folder}/note.md does not exist")
    if r.account and not LOGIN.match(r.account):
        problems.append(f"account '{r.account}' must be a GitHub login (no '@', no spaces)")
    name = REPORT_NAME.match(path.stem)
    if r.account and (not name or name.group(1).lower() != r.account.lower()):
        problems.append(f"file name must be {r.account.lower()}.md, or {r.account.lower()}--<n>.md "
                        "(n from 2 to 99) for a further project")
    options = {o.id for o in notes[folder].options} if folder in notes else set()
    if folder in notes and r.uses and r.uses not in options | {NONE}:
        problems.append(f"uses '{r.uses}' must be an option id of {folder} or '{NONE}'")
    if "previously" in meta and not isinstance(meta["previously"], list):
        problems.append("previously must be a list of option ids")
    for oid in sorted(set(r.previously)):
        if folder in notes and oid not in options:
            problems.append(f"previously '{oid}' is not an option of {folder}")
        if r.previously.count(oid) > 1:
            problems.append(f"previously lists '{oid}' twice")
    if r.uses and r.uses in r.previously:
        problems.append(f"previously must not contain '{r.uses}', the option in uses")
    if meta.get("updated") is not None and r.updated is None:
        problems.append("updated must be a date like 2026-12-02")
    if not body.strip():
        problems.append("a report must describe the experience in the body")
    return problems + check_frontmatter(meta, REPORT_KEYS) + check_body(body)


def _check_design_notes(root: Path, topics: set[str]) -> list[Problem]:
    problems: list[Problem] = []
    folder = root / "design-notes"
    notes, reports = {}, []
    for path, meta, body in _documents(folder, problems):
        if path.parent.parent != folder:
            problems.append(Problem(path, "must be design-notes/<id>/note.md or "
                                          "design-notes/<id>/<login>.md"))
        elif path.name == "note.md":
            problems += [Problem(path, m) for m in _check_note(path, meta, body, topics)]
            notes[path.parent.name] = note_from(meta, body, path)
        else:
            reports.append((path, meta, body))
    seen: set[tuple[str, str]] = set()
    for path, meta, body in reports:
        problems += [Problem(path, m) for m in _check_report(path, meta, body, notes)]
        key = (path.parent.name, path.stem.lower())
        if key in seen:
            problems.append(Problem(path, f"duplicate report for {path.stem.lower()}"))
        seen.add(key)
    return problems


def _check_config(root: Path) -> list[Problem]:
    """The files the status counter reads must have the shape it expects."""
    problems = []
    try:
        rules = load_rules(root)
    except DocumentError as exc:
        problems.append(Problem(exc.path, exc.message))
    else:
        if not LOGIN.match(rules.owner):
            problems.append(Problem(root / "rules.yml", f"owner is not a valid GitHub login: {rules.owner}"))

    for name in ("CONTRIBUTORS", "MAINTAINERS"):
        path = root / name
        if path.is_file():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                login = line.split("#", 1)[0].strip()
                if login and not LOGIN.match(login):
                    problems.append(Problem(path, f"line {number}: '{login}' is not a GitHub login"))
    return problems


def _documents(folder: Path, problems: list[Problem]):
    if not folder.is_dir():
        return []
    documents = []
    for path in sorted(folder.rglob("*.md")):
        try:
            documents.append((path, *read_document(path)))
        except DocumentError as exc:
            problems.append(Problem(path, exc.message))
    return documents


def validate_repo(root: Path) -> list[Problem]:
    root = Path(root)
    problems: list[Problem] = []
    try:
        topics = load_topics(root)
    except DocumentError as exc:
        return [Problem(exc.path, exc.message)]
    problems += _check_config(root)
    problems += [Problem(root / "topics.yml", f"topic '{topic}' must be lowercase words joined by "
                                              "single '-', in segments separated by '/'")
                 for topic in sorted(topics) if not TOPIC.match(topic)]

    findings =_documents(root / "findings", problems)
    seen: dict[str, Path] = {}
    for path, meta, body in findings:
        problems += [Problem(path, m) for m in _check_finding(path, meta, body, root, topics)]
        fid = str(meta.get("id", ""))
        if fid and fid in seen:
            problems.append(Problem(path, f"duplicate id {fid} (also in {seen[fid]})"))
        seen.setdefault(fid, path)

    accounts: set[tuple[str, str]] = set()
    for path, meta, body in _documents(root / "confirmations", problems):
        problems += [Problem(path, m) for m in _check_confirmation(path, meta, body, seen)]
        key = (path.parent.as_posix(), path.stem.lower())
        if key in accounts:
            problems.append(Problem(path, f"duplicate confirmation for account {path.stem.lower()}"))
        accounts.add(key)

    for path, meta, body in _documents(root / "digests", problems):
        problems += [Problem(path, m) for m in _check_digest(path, meta, body, root, seen, topics)]

    problems += _check_design_notes(root, topics)
    return problems
