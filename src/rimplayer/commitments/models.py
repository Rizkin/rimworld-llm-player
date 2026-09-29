"""Typed commitment contracts. Separate from the catalog ``council.models.ObjectiveCandidate``."""

from __future__ import annotations

import hashlib
import json
import re
from enum import StrEnum
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from rimplayer.commitments.domain import COMMITMENT_DOMAINS, Domain

StrictValue = StrictBool | StrictInt | StrictFloat | StrictStr

OBJECTIVE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+(:[A-Za-z0-9_.-]{1,40})*$")
MAX_OBJECTIVE_ID_LEN = 80
MAX_EVIDENCE_IDS = 8
MAX_ACTION_PATHS = 8


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetRef(_Model):
    """Symbolic target. Never a pawn / thing id or map coordinate."""

    kind: Literal["colony", "work_type", "research_project"]
    key: str = Field(min_length=1, max_length=60)


class ObjectiveCandidate(_Model):
    objective_id: str
    domain: Domain
    target: TargetRef | None = None
    completion_predicate_id: str
    completion_args: dict[str, StrictValue] = Field(default_factory=dict)
    allowed_horizon_hours: tuple[float, float]
    source_guardian: str
    evidence_ids: list[str] = Field(default_factory=list, max_length=MAX_EVIDENCE_IDS)
    summary: str = Field(default="", max_length=120)
    # Verified Needle action paths (commitments.actionability); empty = not actionable now.
    action_paths: list[str] = Field(default_factory=list, max_length=MAX_ACTION_PATHS)

    @field_validator("objective_id")
    @classmethod
    def _id(cls, value: str) -> str:
        if len(value) > MAX_OBJECTIVE_ID_LEN or not OBJECTIVE_ID_PATTERN.match(value):
            raise ValueError("objective_id must be a deterministic candidate id")
        return value

    @model_validator(mode="after")
    def _shape(self) -> ObjectiveCandidate:
        low, high = self.allowed_horizon_hours
        if not 0 < low <= high:
            raise ValueError("allowed_horizon_hours must satisfy 0 < low <= high")
        if self.domain not in COMMITMENT_DOMAINS:
            raise ValueError(f"domain {self.domain.value} cannot carry commitments")
        return self

    def predicate_hash(self) -> str:
        return predicate_fingerprint(self.completion_predicate_id, self.completion_args)


def predicate_fingerprint(predicate_id: str, args: dict[str, bool | int | float | str]) -> str:
    payload = json.dumps({"id": predicate_id, "args": args}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class CandidateExclusion(_Model):
    """Why a rule produced no candidate this cycle (auditable, not silent)."""

    rule: str
    reason: Literal[
        "SATISFIED", "READBACK_UNAVAILABLE", "DOMAIN_INACTIVE", "NOT_APPLICABLE", "NO_VERIFIED_ACTION_PATH"
    ]
    detail: str = ""


class CandidateSet(_Model):
    tick: int = Field(ge=0)
    candidates: list[ObjectiveCandidate] = Field(default_factory=list)
    exclusions: list[CandidateExclusion] = Field(default_factory=list)

    def by_id(self) -> dict[str, ObjectiveCandidate]:
        return {candidate.objective_id: candidate for candidate in self.candidates}


class PredicateOutcome(StrEnum):
    SATISFIED = "SATISFIED"
    NOT_SATISFIED = "NOT_SATISFIED"
    UNKNOWN = "UNKNOWN"


class PredicateResult(_Model):
    predicate_id: str
    outcome: PredicateOutcome
    observed: dict[str, StrictValue | None] = Field(default_factory=dict)
    detail: str = ""


class CommitmentStatus(StrEnum):
    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    BLOCKED = "BLOCKED"
    DONE = "DONE"
    CANCELLED = "CANCELLED"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"


TERMINAL_STATUSES: frozenset[CommitmentStatus] = frozenset(
    {
        CommitmentStatus.DONE,
        CommitmentStatus.CANCELLED,
        CommitmentStatus.SUPERSEDED,
        CommitmentStatus.EXPIRED,
    }
)
OPEN_STATUSES: frozenset[CommitmentStatus] = frozenset(
    {CommitmentStatus.PLANNED, CommitmentStatus.ACTIVE, CommitmentStatus.BLOCKED}
)


class Commitment(_Model):
    commitment_id: str
    run_id: str
    directive_id: str
    objective_id: str
    domain: Domain
    created_tick: int = Field(ge=0)
    due_tick: int | None = None
    review_tick: int = Field(ge=0)
    review_interval_ticks: int = Field(gt=0)
    priority_order: int = Field(ge=1, le=16)
    phase: str
    status: CommitmentStatus
    completion_predicate_id: str
    completion_args: dict[str, StrictValue] = Field(default_factory=dict)
    predicate_hash: str
    source_guardian: str
    strategic_reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    last_checked_tick: int = Field(ge=0)
    block_reason: str | None = None
    cancellation_reason: str | None = None
    superseded_by: str | None = None
    closed_tick: int | None = None

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES


class CommitmentEventKind(StrEnum):
    MATERIALIZED = "MATERIALIZED"
    REAFFIRMED = "REAFFIRMED"
    REJECTED = "REJECTED"
    ACTIVATED = "ACTIVATED"
    BLOCKED = "BLOCKED"
    UNBLOCKED = "UNBLOCKED"
    DONE = "DONE"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    SUPERSEDED = "SUPERSEDED"
    REVIEW_DUE = "REVIEW_DUE"
    NEEDLE_NO_ACTION = "NEEDLE_NO_ACTION"


class CommitmentEvent(_Model):
    run_id: str
    commitment_id: str | None
    objective_id: str
    kind: CommitmentEventKind
    tick: int = Field(ge=0)
    from_status: CommitmentStatus | None = None
    to_status: CommitmentStatus | None = None
    reason: str = ""
    evidence: dict[str, StrictValue | None] = Field(default_factory=dict)
    directive_id: str | None = None
