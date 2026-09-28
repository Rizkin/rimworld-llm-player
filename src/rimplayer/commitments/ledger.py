"""Commitment ledger: deterministic materialization and audited lifecycle transitions.

Every status change writes a CommitmentEvent. Nothing is ever deleted; a later directive
preserves open commitments unless a proposal supersedes one explicitly with a reason.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field

from rimplayer.commitments.domain import hours_to_ticks
from rimplayer.commitments.models import (
    TERMINAL_STATUSES,
    CandidateSet,
    Commitment,
    CommitmentEvent,
    CommitmentEventKind,
    CommitmentStatus,
    StrictValue,
)
from rimplayer.commitments.predicates import validate_args
from rimplayer.commitments.store import CommitmentStore
from rimplayer.council.models import CommitmentProposal, CommitmentProposalRejection

MAX_COMMITMENTS_PER_DIRECTIVE = 5
MIN_REVIEW_TICKS = 1250


class CommitmentError(ValueError):
    pass


def commitment_id_for(run_id: str, directive_id: str, objective_id: str) -> str:
    digest = hashlib.sha256(f"{run_id}|{directive_id}|{objective_id}".encode()).hexdigest()
    return f"cmt-{digest[:16]}"


@dataclass
class MaterializeResult:
    created: list[str] = field(default_factory=list)
    reaffirmed: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)


class CommitmentLedger:
    def __init__(self, store: CommitmentStore, run_id: str) -> None:
        self.store = store
        self.run_id = run_id

    def all(self) -> list[Commitment]:
        return self.store.load_all(self.run_id)

    def open(self) -> list[Commitment]:
        return [row for row in self.all() if row.is_open]

    def record_event(
        self,
        kind: CommitmentEventKind,
        *,
        objective_id: str,
        tick: int,
        commitment: Commitment | None = None,
        from_status: CommitmentStatus | None = None,
        to_status: CommitmentStatus | None = None,
        reason: str = "",
        evidence: dict[str, StrictValue | None] | None = None,
        directive_id: str | None = None,
    ) -> CommitmentEvent:
        event = CommitmentEvent(
            run_id=self.run_id,
            commitment_id=None if commitment is None else commitment.commitment_id,
            objective_id=objective_id,
            kind=kind,
            tick=max(tick, 0),
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            evidence=evidence or {},
            directive_id=directive_id or (None if commitment is None else commitment.directive_id),
        )
        self.store.append_event(event)
        return event

    def _reject(
        self, result: MaterializeResult, objective_id: str, reason: str, *, tick: int, directive_id: str
    ) -> None:
        result.rejected.append((objective_id, reason))
        self.record_event(
            CommitmentEventKind.REJECTED,
            objective_id=objective_id,
            tick=tick,
            reason=reason,
            directive_id=directive_id,
        )

    def transition(
        self,
        commitment: Commitment,
        to_status: CommitmentStatus,
        kind: CommitmentEventKind,
        *,
        tick: int,
        reason: str = "",
        evidence: dict[str, StrictValue | None] | None = None,
        **updates: object,
    ) -> Commitment:
        if commitment.status in TERMINAL_STATUSES:
            raise CommitmentError(f"{commitment.commitment_id} is terminal ({commitment.status.value})")
        changes: dict[str, object] = {"status": to_status, "last_checked_tick": max(tick, 0), **updates}
        if to_status in TERMINAL_STATUSES:
            changes["closed_tick"] = max(tick, 0)
        updated = commitment.model_copy(update=changes)
        self.store.save(updated)
        self.record_event(
            kind,
            objective_id=commitment.objective_id,
            tick=tick,
            commitment=updated,
            from_status=commitment.status,
            to_status=to_status,
            reason=reason,
            evidence=evidence,
        )
        return updated

    def cancel(self, commitment_id: str, *, reason: str, tick: int) -> Commitment:
        if not reason or not reason.strip():
            raise CommitmentError("cancellation reason is mandatory")
        target = next((row for row in self.all() if row.commitment_id == commitment_id), None)
        if target is None:
            raise CommitmentError(f"unknown commitment {commitment_id}")
        return self.transition(
            target,
            CommitmentStatus.CANCELLED,
            CommitmentEventKind.CANCELLED,
            tick=tick,
            reason=reason.strip(),
            cancellation_reason=reason.strip(),
        )

    def materialize(
        self,
        *,
        directive_id: str,
        proposals: Sequence[CommitmentProposal],
        candidates: CandidateSet,
        tick: int,
        parse_rejections: Sequence[CommitmentProposalRejection] = (),
    ) -> MaterializeResult:
        result = MaterializeResult()
        for rejection in parse_rejections:
            self._reject(
                result,
                rejection.objective_id or f"<unparsed:{rejection.index}>",
                f"SCHEMA_INVALID: {rejection.error}",
                tick=tick,
                directive_id=directive_id,
            )
        by_id = candidates.by_id()
        existing = {row.commitment_id: row for row in self.all()}
        seen: set[str] = set()
        accepted = 0
        ordered = sorted(enumerate(proposals), key=lambda item: (item[1].priority_order, item[0]))
        for _, proposal in ordered:
            oid = proposal.objective_id
            if oid in seen:
                self._reject(result, oid, "DUPLICATE_IN_PROPOSAL", tick=tick, directive_id=directive_id)
                continue
            seen.add(oid)
            candidate = by_id.get(oid)
            if candidate is None:
                self._reject(result, oid, "UNKNOWN_OBJECTIVE", tick=tick, directive_id=directive_id)
                continue
            if proposal.domain != candidate.domain:
                self._reject(
                    result,
                    oid,
                    f"DOMAIN_MISMATCH: {proposal.domain.value} != {candidate.domain.value}",
                    tick=tick,
                    directive_id=directive_id,
                )
                continue
            low, high = candidate.allowed_horizon_hours
            due_hours = high if proposal.due_in_game_hours is None else proposal.due_in_game_hours
            if not low <= due_hours <= high:
                self._reject(
                    result,
                    oid,
                    f"DUE_OUT_OF_BOUNDS: {due_hours:g}h not in [{low:g}, {high:g}]",
                    tick=tick,
                    directive_id=directive_id,
                )
                continue
            cid = commitment_id_for(self.run_id, directive_id, oid)
            if cid in existing:
                result.unchanged.append(cid)
                continue
            open_same = next(
                (row for row in existing.values() if row.is_open and row.objective_id == oid), None
            )
            if open_same is not None:
                result.reaffirmed.append(open_same.commitment_id)
                self.record_event(
                    CommitmentEventKind.REAFFIRMED,
                    objective_id=oid,
                    tick=tick,
                    commitment=open_same,
                    reason=proposal.strategic_reason,
                    directive_id=directive_id,
                )
                continue
            if accepted >= MAX_COMMITMENTS_PER_DIRECTIVE:
                self._reject(result, oid, "OVER_DIRECTIVE_CAP", tick=tick, directive_id=directive_id)
                continue
            validate_args(candidate.completion_predicate_id, dict(candidate.completion_args))
            due_ticks = hours_to_ticks(due_hours)
            review_ticks = max(min(hours_to_ticks(proposal.review_in_game_hours), due_ticks), MIN_REVIEW_TICKS)
            commitment = Commitment(
                commitment_id=cid,
                run_id=self.run_id,
                directive_id=directive_id,
                objective_id=oid,
                domain=candidate.domain,
                created_tick=max(tick, 0),
                due_tick=max(tick, 0) + due_ticks,
                review_tick=max(tick, 0) + review_ticks,
                review_interval_ticks=review_ticks,
                priority_order=proposal.priority_order,
                phase=proposal.phase,
                status=CommitmentStatus.PLANNED,
                completion_predicate_id=candidate.completion_predicate_id,
                completion_args=dict(candidate.completion_args),
                predicate_hash=candidate.predicate_hash(),
                source_guardian=candidate.source_guardian,
                strategic_reason=proposal.strategic_reason,
                evidence_ids=list(candidate.evidence_ids),
                last_checked_tick=max(tick, 0),
            )
            if proposal.supersedes_objective_id is not None:
                target = next(
                    (
                        row
                        for row in existing.values()
                        if row.is_open and row.objective_id == proposal.supersedes_objective_id
                    ),
                    None,
                )
                if target is None:
                    self._reject(
                        result,
                        proposal.supersedes_objective_id,
                        f"SUPERSEDE_TARGET_NOT_OPEN (by {oid})",
                        tick=tick,
                        directive_id=directive_id,
                    )
                else:
                    updated = self.transition(
                        target,
                        CommitmentStatus.SUPERSEDED,
                        CommitmentEventKind.SUPERSEDED,
                        tick=tick,
                        reason=proposal.supersession_reason or "",
                        superseded_by=cid,
                    )
                    existing[updated.commitment_id] = updated
                    result.superseded.append(target.commitment_id)
            self.store.save(commitment)
            existing[cid] = commitment
            accepted += 1
            result.created.append(cid)
            self.record_event(
                CommitmentEventKind.MATERIALIZED,
                objective_id=oid,
                tick=tick,
                commitment=commitment,
                to_status=CommitmentStatus.PLANNED,
                reason=proposal.strategic_reason,
                evidence={"predicate": commitment.completion_predicate_id, "due_tick": commitment.due_tick},
            )
        return result
