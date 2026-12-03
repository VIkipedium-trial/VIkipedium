"""Command line: python -m kb validate | status [--write] --private DIR | promotions --private DIR
| promote ID --private DIR | counts [--write] | next-id | launch-check | members [--write] | gate --base DIR --merged DIR --changes FILE --pr FILE
| approvals --base DIR --merged DIR --changes FILE --pr FILE --reviews FILE [--decision FILE]
| triage --base DIR --merged DIR --changes FILE --pr FILE --decision FILE
| find [TERM...] [--status S] [--topic T] [--gpu V] | pending --login L [--topic T] [--gpu V]
| show ID | comment --decision FILE [--previous FILE]
| seal --project ID --account LOGIN [--commit SHA] | keygen"""

import argparse
import json
import os
import re
import sys
from datetime import date
from dataclasses import asdict, replace
from pathlib import Path

from kb.approvals import evaluate, reviews_from_json
from kb.changes import Change, classify, parse_raw_diff
from kb.checks import GPUS, ID, STATUSES, validate_repo
from kb.digests import draft, proposals, review_needed, set_under_review
from kb.errors import DocumentError
from kb.gate import Decision, PullRequest, decide
from kb.launch import sample_leftovers
from kb.llm import Complete, LLMUnavailable, from_env
from kb.members import run as run_members
from kb.model import Finding
from kb.counts import compute_counts, read_counts, write_counts
from kb.notes import find_notes, load_notes, load_reports, next_note_id
from kb.private import EMPTY, load_private, project_id
from kb.query import find, hidden_pending, pending, standing
from kb.seal import (PUBLIC_KEY_FILE, SealError, generate_keypair, load_public_key,
                     private_key_from_env, seal)
from kb.status import apply, promote, promotions
from kb.triage import comment_body, render, triage

ID_FILE = re.compile(rf"^({ID})\.md$")


def _validate(root: Path) -> int:
    problems = validate_repo(root)
    for p in problems:
        print(f"{Path(p.path).relative_to(root).as_posix()}: {p.message}")
    if problems:
        return 1
    print("OK")
    return 0


def _status(root: Path, write: bool, private_dir: Path) -> int:
    problems = validate_repo(root)
    if problems:
        print(f"Repository is invalid ({len(problems)} problems); run 'python -m kb validate'.")
        return 1
    try:
        changed = apply(root, load_private(private_dir), write=write)
    except DocumentError as exc:
        print(f"Cannot count statuses: {exc}")
        return 1
    for finding_id in changed:
        print(finding_id)
    if write:  # Findings first, so a Finding disputed in this run puts its Digest under review now
        for topic in set_under_review(root, review_needed(root)):
            print(f"digest {topic}")
    return 0


def _promotions(root: Path, private_dir: Path) -> int:
    for finding_id in promotions(root, load_private(private_dir)):
        print(finding_id)
    return 0


def _promote(root: Path, finding_id: str, private_dir: Path) -> int:
    if promote(root, load_private(private_dir), finding_id):
        print(f"{finding_id} promoted")
        return 0
    print(f"{finding_id} is not promotable")
    return 1


def _next_id(root: Path, note: bool = False) -> int:
    if note:
        print(next_note_id(root))
        return 0
    numbers = [int(m.group(1)[2:]) for p in (root / "findings").rglob("*.md")
               if (m := ID_FILE.match(p.name))]
    print(f"F-{max(numbers, default=0) + 1:04d}")
    return 0


def _line(f: Finding) -> str:
    return f"{f.id}  {f.status}  {f.topic}  gpu={','.join(f.scope.gpu)}  {f.title}"


def _print_findings(findings: list[Finding]) -> int:
    for f in findings:
        print(_line(f))
    if not findings:
        print("No Findings match.")
    return 0


def _show(root: Path, finding_id: str) -> int:
    try:
        if not re.fullmatch(ID, finding_id):
            raise KeyError(finding_id)
        s = standing(root, finding_id)
    except KeyError:
        print(f"No Finding {finding_id}.", file=sys.stderr)
        return 1
    print(s.finding.path.relative_to(root).as_posix())
    print(_line(s.finding))
    print("counted:")
    for c in s.counted:
        print(f"  {c.account} {c.gpu} {_shown(c)}")
    print("not counted:")
    for c, reason in s.not_counted:
        print(f"  {c.account} {c.gpu} {_shown(c)} ({reason})")
    print("disputes:")
    for c in s.disputes:
        print(f"  {c.account} {c.gpu} {_shown(c)}")
    print(f"vendors: {', '.join(sorted(s.vendors)) or 'none'}")
    print(f"next: {s.next_step}")
    return 0


def _shown(item) -> str:
    """The project an item shows, or `undisclosed` when it is sealed."""
    return "undisclosed" if item.sealed else item.project


def _note_line(note) -> str:
    return f"{note.id} | {note.topic} | {note.status} | {note.title}"


def _projects(n: int) -> str:
    return f"{n} project" + ("" if n == 1 else "s")


def _counts(root: Path, write: bool) -> int:
    """Print (or --write) the Design Note counts; sealed reports need KB_SEAL_KEY."""
    key = _seal_key()
    if write:
        try:
            changed = write_counts(root, key)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print("counts.yml changed" if changed else "counts.yml unchanged")
        return 0
    for note_id, options in compute_counts(root, key).items():
        for option, c in options.items():
            print(f"{note_id} {option}: using {c['using']}; left {c['left']}")
    return 0


def _show_note(root: Path, note_id: str) -> int:
    note = next((n for n in load_notes(root) if n.id == note_id), None)
    if note is None:
        print(f"No Design Note {note_id}", file=sys.stderr)
        return 1
    reports = [r for r in load_reports(root) if r.note == note.id]
    print(f"{note.id} [{note.status}] {note.title}")
    print(f"topic: {note.topic}; author: {note.author}; created: {note.created}")
    print("options:")
    counts = read_counts(root).get(note.id)
    if counts is None:
        print("  (counts not computed yet: the status workflow writes counts.yml)")
    for option in note.options:
        state = f"superseded by {option.superseded_by}" if option.state == "superseded" else option.state
        line = f"- {option.id} \"{option.name}\" ({state})"
        c = (counts or {}).get(option.id)
        if c is not None:
            line += f": using {_projects(c['using'])}; left {_projects(c['left'])}"
            if c["in_decline"]:
                went = ", ".join(f"to {target} ({n})" for target, n in sorted(c["went"].items()))
                line += f"; in decline: {c['left']} projects moved from it ({went})"
        print(line)
    print("reports:")
    for r in sorted(reports, key=lambda r: (r.account.lower(), r.path.name)):
        previously = ", ".join(r.previously) or "-"
        print(f"- {r.account} / {_shown(r)}: uses {r.uses}; previously {previously}; "
              f"updated {r.updated} ({r.path.relative_to(root).as_posix()})")
    return 0


def _query(root: Path, args) -> int:
    try:
        if args.command == "find":
            return _print_findings(find(root, args.terms, set(args.status) if args.status else None,
                                        args.topic, args.gpu))
        if args.command == "pending":
            found = pending(root, args.login, args.topic, args.gpu)
            hidden = hidden_pending(root, args.login, args.topic, args.gpu)
            if not found and hidden:
                print(f"No Findings match. {hidden} proposed Findings are hidden because "
                      f"{args.login.lower()} wrote or answered them.")
                return 0
            return _print_findings(found)
        if args.command == "show":
            return _show(root, args.finding_id)
        if args.command == "notes":
            for note in find_notes(root, args.terms, args.topic, args.all):
                print(_note_line(note))
            return 0
        return _show_note(root, args.note_id)
    except DocumentError as exc:
        print(f"Cannot read the repository: {exc}", file=sys.stderr)
        return 1


def _launch_check(root: Path) -> int:
    leftovers = sample_leftovers(root)
    for item in leftovers:
        print(item)
    if leftovers:
        print(f"{len(leftovers)} sample items must be removed before launch.")
        return 1
    print("OK")
    return 0


UNUSABLE = (OSError, ValueError, KeyError, TypeError, DocumentError)


def _pull_request_inputs(base: Path, merged: Path, changes_file: Path,
                         pr_file: Path) -> tuple[list[Change], PullRequest]:
    """The PR's changes and metadata; raises one of UNUSABLE when the inputs are unusable."""
    for folder in (base, merged):
        if not folder.is_dir():
            raise FileNotFoundError(f"no such directory: {folder}")
    changes = parse_raw_diff(changes_file.read_text(encoding="utf-8"))
    pr = PullRequest.from_json(json.loads(pr_file.read_text(encoding="utf-8")))
    return changes, pr


def _seal_key() -> bytes | None:
    """The private key from the environment; a malformed one counts as missing (the gate fails)."""
    try:
        return private_key_from_env()
    except SealError:
        return None


def _gate(base: Path, merged: Path, changes_file: Path, pr_file: Path,
          private_dir: Path | None = None) -> int:
    """Print the gate's decision as JSON; exit 1 only when the inputs are unusable.

    Without `private_dir` the gate fails every pull request (the private store is required).
    """
    try:
        changes, pr = _pull_request_inputs(base, merged, changes_file, pr_file)
        private = load_private(private_dir) if private_dir is not None else EMPTY
        decision = decide(classify(changes, base, merged), changes, pr, base, merged,
                          private, _seal_key())
    except UNUSABLE as exc:
        print(f"Cannot decide: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(asdict(decision)))
    return 0


def _read_decision(decision_file: Path) -> Decision:
    """The gate's decision.json; a stale "triage" key is dropped. Raises one of UNUSABLE."""
    data = json.loads(decision_file.read_text(encoding="utf-8"))
    data.pop("triage", None)
    return Decision(**data)


def _approvals(base: Path, merged: Path, changes_file: Path, pr_file: Path,
               reviews_file: Path, decision_file: Path | None = None) -> int:
    """Print the approval count as JSON; exit 1 only when the inputs are unusable."""
    try:
        changes, pr = _pull_request_inputs(base, merged, changes_file, pr_file)
        if decision_file is not None:
            held = _read_decision(decision_file).labels
            pr = replace(pr, labels=pr.labels | frozenset(held))
        reviews = reviews_from_json(json.loads(reviews_file.read_text(encoding="utf-8")))
        result = evaluate(classify(changes, base, merged), pr, reviews, base)
    except UNUSABLE as exc:
        print(f"Cannot count approvals: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(asdict(result)))
    return 0


def _triage(base: Path, merged: Path, changes_file: Path, pr_file: Path, decision_file: Path,
            complete: Complete | None) -> int:
    """Print the decision, possibly held by the LLM triage, plus a "triage" Markdown key."""
    try:
        changes, pr = _pull_request_inputs(base, merged, changes_file, pr_file)
        decision = _read_decision(decision_file)
    except UNUSABLE as exc:
        print(f"Cannot triage: {exc}", file=sys.stderr)
        return 1
    decision, verdict = triage(decision, changes, pr, base, merged,
                               complete if complete is not None else from_env())
    print(json.dumps({**asdict(decision), "triage": render(verdict) if verdict else None}))
    return 0


def _digest_draft(root: Path, topic: str, complete: Complete | None) -> int:
    """Write the LLM's Digest proposal for one topic; print where and what it contradicts."""
    proposal = next((p for p in proposals(root) if p.topic == topic), None)
    if proposal is None:
        print(f"Cannot draft {topic}: no Digest proposal is due for it", file=sys.stderr)
        return 1
    try:
        result = draft(proposal, complete if complete is not None else from_env(), date.today())
    except (LLMUnavailable, ValueError) as exc:
        print(f"Cannot draft {topic}: {exc}", file=sys.stderr)
        return 1
    path = root / "digests" / f"{topic}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.text, encoding="utf-8", newline="\n")
    print(json.dumps({"topic": topic, "path": path.relative_to(root).as_posix(),
                      "contradicts": result.contradicts,
                      "findings": [f.id for f in proposal.findings]}))
    return 0


def _comment(decision_file: Path, previous_file: Path | None) -> int:
    """Print the gate comment body for a decision written by 'kb triage'."""
    data = json.loads(decision_file.read_text(encoding="utf-8"))
    previous = None
    if previous_file is not None and previous_file.is_file():
        previous = previous_file.read_text(encoding="utf-8")
    print(comment_body(data["action"], data.get("labels", []), data["message"], data.get("triage"), previous))
    return 0


def _seal(root: Path, project: str, commit: str | None, account: str) -> int:
    pid = project_id(project)
    if pid is None:
        print(f"error: '{project}' is not a GitHub repository (owner/repo)", file=sys.stderr)
        return 2
    try:
        key = load_public_key(root)
    except SealError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    payload = {"project": pid, "account": account.lower(), **({"commit": commit} if commit else {})}
    print(seal(payload, key))
    return 0


def _tracked_sync(private_dir: Path, write: bool) -> int:
    """Print what the sync adds, removes and skips; --write rewrites tracked.yml."""
    import kb.tracked as tracked  # looked up at call time, so tests can replace fetch_yaml
    try:
        selected, skipped = tracked.select_repos([tracked.fetch_yaml(u) for u in tracked.VIGIL_LISTS])
        result = tracked.sync(private_dir, selected, date.today().isoformat(), write=write)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for pid in result.added:
        print(f"added {pid}")
    for pid in result.removed:
        print(f"removed {pid}")
    for repo in skipped:
        print(f"skipped {repo} (not a GitHub repository)")
    if not result.changed:
        print("tracked.yml unchanged")
    return 0


def _keygen(root: Path, force: bool) -> int:
    path = root / PUBLIC_KEY_FILE
    if path.exists() and not force:
        print(f"error: {PUBLIC_KEY_FILE} exists; pass --force to replace it", file=sys.stderr)
        return 2
    private, public = generate_keypair()
    path.write_text(public + "\n", encoding="utf-8", newline="\n")
    print(private)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m kb")
    parser.add_argument("--root", type=Path, help="repository directory (default: current)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="check every file in the repository")
    status = commands.add_parser("status", help="show (or --write) status changes")
    status.add_argument("--write", action="store_true", help="rewrite the changed Findings")
    promotions_cmd = commands.add_parser("promotions", help="list Findings the maintainer path can promote")
    promote_cmd = commands.add_parser("promote", help="promote one Finding by the maintainer path")
    promote_cmd.add_argument("finding_id")
    for cmd in (status, promotions_cmd, promote_cmd):
        cmd.add_argument("--private", type=Path, required=True,
                         help="checkout of the private store (memberships and the tracked list)")
    counts_cmd = commands.add_parser("counts", help="show (or --write) the Design Note counts")
    counts_cmd.add_argument("--write", action="store_true", help="write counts.yml")
    next_id = commands.add_parser("next-id", help="print the next free Finding id")
    next_id.add_argument("--note", action="store_true", help="the next free Design Note id instead")
    members = commands.add_parser("members", help="refresh members.yml in the private store (add-only)")
    members.add_argument("--private", type=Path, required=True, help="the private store")
    members.add_argument("--write", action="store_true", help="write members.yml")
    tracked_cmd = commands.add_parser("tracked-sync", help="sync tracked.yml with VIgil's lists")
    tracked_cmd.add_argument("--private", type=Path, required=True, help="the private store")
    tracked_cmd.add_argument("--write", action="store_true", help="write tracked.yml")
    commands.add_parser("launch-check", help="fail while sample data remains")
    seal_cmd = commands.add_parser("seal", help="print the sealed value of a project (and commit)")
    seal_cmd.add_argument("--project", required=True, help="the GitHub repository, owner/repo")
    seal_cmd.add_argument("--commit", help="the commit tested (confirmations and disputes)")
    seal_cmd.add_argument("--account", required=True,
                          help="your GitHub login (the file's author or account)")
    keygen = commands.add_parser("keygen", help="write seal-key.pub and print the private key")
    keygen.add_argument("--force", action="store_true", help="replace an existing seal-key.pub")
    gate = commands.add_parser("gate", help="decide a pull request: merge, close, hold or fail")
    gate.add_argument("--private", type=Path, help="checkout of the private store (required to decide)")
    approvals = commands.add_parser("approvals", help="count a pull request's maintainer approvals")
    triage_cmd = commands.add_parser("triage", help="let the LLM hold a gate decision for a maintainer")
    for cmd in (gate, approvals, triage_cmd):
        cmd.add_argument("--base", type=Path, required=True, help="data tree of main")
        cmd.add_argument("--merged", type=Path, required=True,
                         help="data tree of the PR merged into main")
        cmd.add_argument("--changes", type=Path, required=True,
                         help="output of git diff --raw --no-renames")
        cmd.add_argument("--pr", type=Path, required=True, help="GitHub's pull request JSON")
    approvals.add_argument("--reviews", type=Path, required=True,
                           help="GitHub's pull request reviews JSON")
    approvals.add_argument("--decision", type=Path,
                           help="gate decision JSON whose labels count as the PR's labels")
    triage_cmd.add_argument("--decision", type=Path, required=True,
                            help="output of 'kb gate'")
    commands.add_parser("digest-proposals", help="list the topics that need a Digest proposal")
    under_cmd = commands.add_parser("under-review", help="move a topic's adopted Digest to under-review")
    under_cmd.add_argument("topic")
    draft_cmd = commands.add_parser("digest-draft", help="write the LLM's Digest proposal for a topic")
    draft_cmd.add_argument("topic")
    comment_cmd = commands.add_parser("comment", help="print the gate comment for a decision")
    comment_cmd.add_argument("--decision", type=Path, required=True, help="output of 'kb triage'")
    comment_cmd.add_argument("--previous", type=Path, help="body of the current gate comment")
    find_cmd = commands.add_parser("find", help="list Findings whose title or body holds every term")
    find_cmd.add_argument("terms", nargs="*")
    find_cmd.add_argument("--status", action="append", choices=sorted(STATUSES),
                          help="only this status (repeatable; default: all but retired)")
    pending_cmd = commands.add_parser("pending", help="list proposed Findings a login can still test")
    pending_cmd.add_argument("--login", required=True)
    for cmd in (find_cmd, pending_cmd):
        cmd.add_argument("--topic")
        cmd.add_argument("--gpu", choices=sorted(GPUS))
    show_cmd = commands.add_parser("show", help="show where a Finding stands against the rules")
    show_cmd.add_argument("finding_id")
    notes_cmd = commands.add_parser("notes", help="list Design Notes whose text holds every term")
    notes_cmd.add_argument("terms", nargs="*")
    notes_cmd.add_argument("--topic")
    notes_cmd.add_argument("--all", action="store_true", help="include retired notes")
    note_cmd = commands.add_parser("note", help="show a Design Note: options, counts and reports")
    note_cmd.add_argument("note_id")
    return parser


def main(argv: list[str], root: Path | None = None, complete: Complete | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root or root or Path.cwd())

    if args.command == "validate":
        return _validate(root)
    if args.command == "status":
        return _status(root, args.write, args.private)
    if args.command == "promotions":
        return _promotions(root, args.private)
    if args.command == "promote":
        return _promote(root, args.finding_id, args.private)
    if args.command == "counts":
        return _counts(root, args.write)
    if args.command == "seal":
        return _seal(root, args.project, args.commit, args.account)
    if args.command == "keygen":
        return _keygen(root, args.force)
    if args.command == "next-id":
        return _next_id(root, args.note)
    if args.command == "members":
        return run_members(args.private, os.environ.get("GITHUB_TOKEN"), args.write)
    if args.command == "tracked-sync":
        return _tracked_sync(args.private, args.write)
    if args.command == "gate":
        return _gate(args.base, args.merged, args.changes, args.pr, args.private)
    if args.command == "approvals":
        return _approvals(args.base, args.merged, args.changes, args.pr, args.reviews,
                          args.decision)
    if args.command == "digest-proposals":
        for proposal in proposals(root):
            print(proposal.topic)
        return 0
    if args.command == "under-review":
        for topic in set_under_review(root, [args.topic]):
            print(topic)
        return 0
    if args.command == "digest-draft":
        return _digest_draft(root, args.topic, complete)
    if args.command == "comment":
        return _comment(args.decision, args.previous)
    if args.command in ("find", "pending", "show", "notes", "note"):
        return _query(root, args)
    if args.command == "triage":
        return _triage(args.base, args.merged, args.changes, args.pr, args.decision, complete)
    return _launch_check(root)
