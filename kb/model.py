from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class Scope:
    gpu: tuple[str, ...]
    wave: str


@dataclass
class Finding:
    id: str
    title: str
    status: str
    topic: str
    project: str
    author: str
    scope: Scope
    evidence: str | None
    created: date
    body: str
    path: Path
    sample: bool = False
    sealed: str | None = None


@dataclass
class Confirmation:
    finding: str
    account: str
    kind: str
    project: str
    commit: str
    gpu: str
    driver: str
    resolved: bool
    body: str
    path: Path
    sample: bool = False
    sealed: str | None = None


@dataclass
class Digest:
    topic: str
    status: str
    findings: list[str]
    adopted: date | None
    body: str
    path: Path
    sample: bool = False


@dataclass(frozen=True)
class NoteOption:
    id: str
    name: str
    state: str
    superseded_by: str | None


@dataclass
class DesignNote:
    id: str
    title: str
    topic: str
    author: str
    status: str
    created: date | None
    options: list[NoteOption]
    body: str
    path: Path
    sample: bool = False


@dataclass
class Report:
    note: str
    account: str
    project: str
    uses: str
    previously: list[str]
    updated: date | None
    body: str
    path: Path
    sample: bool = False
    sealed: str | None = None


@dataclass(frozen=True)
class Rules:
    community_confirmations: int
    community_min_origins: int
    broad_scope_min_vendors: int
    maintainer_path_confirmations: int
    maintainer_approvals: int
    held_approvals: int
    owner: str
    digest_min_findings: int
    digest_min_projects: int
    design_decline_min_projects: int
