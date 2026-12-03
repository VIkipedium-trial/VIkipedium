"""Maintainer approvals: count the reviews that let a held pull request merge.

Maintainers, rules, the Finding and its confirmations are read from `base` (main), never from the PR.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from kb.changes import (CONFIRMATION, DIGEST, GOVERNANCE, INVALID, NEW_NOTE, NEW_OPTION, NEW_TOPIC,
                        NOTE_CHANGE, PROMOTION, REPORT, RESOLUTION, RULE_CHANGE, SUBMISSION,
                        Classification)
from kb.eligibility import load_maintainers
from kb.gate import PullRequest, has_needs_maintainer
from kb.load import load_confirmations, load_findings, load_rules
from kb.model import Finding
from kb.notes import load_notes, report_account

APPROVED, COMMENTED, PENDING = "APPROVED", "COMMENTED", "PENDING"


@dataclass(frozen=True)
class Review:
    login: str
    state: str
    submitted_at: str
    commit_id: str


@dataclass
class ApprovalResult:
    ok: bool
    approvers: list[str]
    need: int
    owner_required: bool
    owner_ok: bool
    message: str


def reviews_from_json(data: list[dict]) -> list[Review]:
    """From GitHub's review objects: `user.login`, `state`, `submitted_at`, `commit_id`.

    Reviews by deleted accounts (`user: null`) are skipped; they cannot be maintainers.
    """
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ValueError("reviews must be a JSON list of objects")
    return [Review(str(r["user"]["login"]), str(r["state"]).upper(),
                   str(r.get("submitted_at") or ""), str(r.get("commit_id") or ""))
            for r in data if r.get("user") is not None]


def _latest_reviews(reviews: list[Review]) -> dict[str, Review]:
    """Per lowercased login, the latest review that is not COMMENTED (or PENDING).

    Times are parsed (a trailing `Z` is accepted); an unparsable time raises ValueError.
    """
    counted = [r for r in reviews if r.state not in {COMMENTED, PENDING}]
    latest: dict[str, Review] = {}
    for review in sorted(counted, key=lambda r: datetime.fromisoformat(r.submitted_at)):
        latest[review.login.lower()] = review
    return latest


def latest_states(reviews: list[Review]) -> dict[str, str]:
    """Per lowercased login, the state of the latest review that is not COMMENTED (or PENDING)."""
    return {login: review.state for login, review in _latest_reviews(reviews).items()}


def _failed(message: str, need: int = 0) -> ApprovalResult:
    return ApprovalResult(False, [], need, False, False, message)


def _base_finding(base: Path, finding_id: str | None) -> Finding | None:
    return next((f for f in load_findings(base) if f.id == finding_id), None)


def evaluate(c: Classification, pr: PullRequest, reviews: list[Review], base: Path) -> ApprovalResult:
    """Whether the maintainers (and, for rule changes, the owner) approved the pull request."""
    base = Path(base)
    if c.kind == INVALID:
        return _failed("the pull request is invalid: " + "; ".join(c.problems))
    rules = load_rules(base)
    author = pr.author.lower()
    held = c.kind in {SUBMISSION, CONFIRMATION, REPORT} and has_needs_maintainer(pr)
    owner = report_account(base, c.report) if c.kind == REPORT else None
    redaction = owner is not None and owner != author
    if c.kind in {PROMOTION, RESOLUTION, GOVERNANCE, RULE_CHANGE, DIGEST, NOTE_CHANGE} or redaction:
        need = rules.maintainer_approvals
    elif c.kind in {NEW_TOPIC, NEW_NOTE, NEW_OPTION} or held:
        need = rules.held_approvals
    else:
        return _failed("no maintainer approval applies")

    excluded = {author}
    if c.note is not None:  # Design Notes: never the note's author
        excluded |= {n.author.lower() for n in load_notes(base) if n.id == c.note}
    if c.kind in {PROMOTION, RESOLUTION, NEW_TOPIC} or held and c.kind != REPORT:
        finding = _base_finding(base, c.finding)
        if finding is None and c.kind in {PROMOTION, RESOLUTION, CONFIRMATION}:
            return _failed(f"Finding {c.finding} does not exist on main.", need)
        if finding is not None:
            excluded.add(finding.author.lower())
            if c.kind == PROMOTION:  # never one of the Finding's confirmers
                excluded |= {k.account.lower() for k in load_confirmations(base)
                             if k.finding == finding.id and k.kind == "confirm"}

    if c.kind == RULE_CHANGE:
        excluded.add(rules.owner)  # the owner approves separately, never as one of the maintainers

    # An approval counts only for the commit it approved; any later push makes it stale.
    current = {login for login, review in _latest_reviews(reviews).items()
               if review.state == APPROVED and review.commit_id
               and review.commit_id == pr.head_sha}
    maintainers = load_maintainers(base)
    approvers = sorted(login for login in current if login in maintainers and login not in excluded)

    owner_required = c.kind == RULE_CHANGE
    owner_ok = owner_required and (author == rules.owner or rules.owner in current)
    message = f"{len(approvers)} of {need} maintainer approvals"
    if owner_required:
        message += "; owner approved" if owner_ok else "; waiting for the owner"
    ok = len(approvers) >= need and (owner_ok or not owner_required)
    return ApprovalResult(ok, approvers, need, owner_required, owner_ok, message)
