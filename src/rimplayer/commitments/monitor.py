"""CommitmentMonitor: evaluates immutable completion predicates on a fixed game-tick cadence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from rimplayer.commitments.actionability import STICKY_BLOCK_PREFIXES
from rimplayer.commitments.domain import GAME_TICKS_PER_HOUR
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.models import (
    TERMINAL_STATUSES,
    Commitment,
    CommitmentEventKind,
    CommitmentStatus,
    PredicateOutcome,
    StrictValue,
)
from rimplayer.commitments.predicates import evaluate
from rimplayer.state import ColonyState

MONITOR_CADENCE_TICKS = GAME_TICKS_PER_HOUR
# An open commitment unchecked for this many cadences counts as a silent drop.
SILENT_DROP_CADENCES = 3

PathCheck = Callable[[Commitment, ColonyState], str | None]


@dataclass
class MonitorPass:
    tick: int
    checked: int = 0
    transitions: list[tuple[str, str, str]] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)


class CommitmentMonitor:
    def __init__(
        self,
        ledger: CommitmentLedger,
        cadence_ticks: int = MONITOR_CADENCE_TICKS,
        *,
        path_check: PathCheck | None = None,
    ) -> None:
        self.ledger = ledger
        self.cadence_ticks = cadence_ticks
        self.last_run_tick: int | None = None
        # THAW-03: returns a block reason when the commitment has no verified action path now.
        self.path_check = path_check

    def due(self, tick: int) -> bool:
        return self.last_run_tick is None or tick - self.last_run_tick >= self.cadence_ticks

    def run(self, state: ColonyState, tick: int | None = None) -> MonitorPass:
        now = int(state.game_tick if tick is None else tick)
        self.last_run_tick = now
        report = MonitorPass(tick=now)
        for commitment in self.ledger.open():
            report.checked += 1
            self._check(commitment, state, now, report)
        return report

    def _check(self, commitment: Commitment, state: ColonyState, now: int, report: MonitorPass) -> None:
        result = evaluate(commitment.completion_predicate_id, dict(commitment.completion_args), state)
        evidence: dict[str, StrictValue | None] = {"outcome": result.outcome.value, **result.observed}
        if now > int(state.game_tick):
            evidence["observed_tick"] = int(state.game_tick)
        if result.detail:
            evidence["detail"] = result.detail[:120]
        current = commitment
        if result.outcome == PredicateOutcome.SATISFIED:
            self._move(current, CommitmentStatus.DONE, CommitmentEventKind.DONE, now, report, evidence)
            return
        # Evaluated ahead of the cached data (heartbeat tick): data observed before the due tick cannot
        # prove failure, so expiry waits for an evaluation on data from at/after the due tick.
        if current.due_tick is not None and now >= current.due_tick and int(state.game_tick) >= min(
            current.due_tick, now
        ):
            self._move(
                current,
                CommitmentStatus.EXPIRED,
                CommitmentEventKind.EXPIRED,
                now,
                report,
                evidence,
                reason="due tick passed before the completion predicate held",
            )
            return
        if result.outcome == PredicateOutcome.UNKNOWN:
            if current.status != CommitmentStatus.BLOCKED:
                reason = f"READBACK_UNAVAILABLE: {result.detail}"[:200]
                current = self._move(
                    current,
                    CommitmentStatus.BLOCKED,
                    CommitmentEventKind.BLOCKED,
                    now,
                    report,
                    evidence,
                    reason=reason,
                    block_reason=reason,
                )
        elif (block := self._path_block(current, state)) is not None:
            if current.status != CommitmentStatus.BLOCKED or current.block_reason != block:
                current = self._move(
                    current,
                    CommitmentStatus.BLOCKED,
                    CommitmentEventKind.BLOCKED,
                    now,
                    report,
                    evidence,
                    reason=block,
                    block_reason=block,
                )
        elif current.status == CommitmentStatus.PLANNED:
            current = self._move(
                current, CommitmentStatus.ACTIVE, CommitmentEventKind.ACTIVATED, now, report, evidence
            )
        elif current.status == CommitmentStatus.BLOCKED and self._sticky(current):
            pass
        elif current.status == CommitmentStatus.BLOCKED:
            current = self._move(
                current,
                CommitmentStatus.ACTIVE,
                CommitmentEventKind.UNBLOCKED,
                now,
                report,
                evidence,
                block_reason=None,
            )
        if now >= current.review_tick:
            report.reviews.append(current.commitment_id)
            self.ledger.record_event(
                CommitmentEventKind.REVIEW_DUE,
                objective_id=current.objective_id,
                tick=now,
                commitment=current,
                reason="review tick reached",
                evidence=evidence,
            )
            current = current.model_copy(
                update={"review_tick": now + current.review_interval_ticks, "last_checked_tick": now}
            )
        else:
            current = current.model_copy(update={"last_checked_tick": now})
        self.ledger.store.save(current)

    def _path_block(self, commitment: Commitment, state: ColonyState) -> str | None:
        if self.path_check is None:
            return None
        return self.path_check(commitment, state)

    def _sticky(self, commitment: Commitment) -> bool:
        if self.path_check is None:
            return False
        reason = commitment.block_reason or ""
        return reason.startswith(STICKY_BLOCK_PREFIXES)

    def _move(
        self,
        commitment: Commitment,
        to_status: CommitmentStatus,
        kind: CommitmentEventKind,
        now: int,
        report: MonitorPass,
        evidence: dict[str, StrictValue | None],
        *,
        reason: str = "",
        **updates: object,
    ) -> Commitment:
        report.transitions.append((commitment.commitment_id, commitment.status.value, to_status.value))
        return self.ledger.transition(
            commitment, to_status, kind, tick=now, reason=reason, evidence=evidence, **updates
        )


def silent_drop_audit(
    ledger: CommitmentLedger, *, now_tick: int, cadence_ticks: int = MONITOR_CADENCE_TICKS
) -> dict[str, list[str]]:
    """Commitments whose lifecycle is not fully evidenced by events."""
    events = ledger.store.events(ledger.run_id)
    materialized = {e.commitment_id for e in events if e.kind == CommitmentEventKind.MATERIALIZED}
    terminal_events = {
        (e.commitment_id, e.to_status) for e in events if e.to_status in TERMINAL_STATUSES
    }
    missing_materialized: list[str] = []
    terminal_without_event: list[str] = []
    unwatched_open: list[str] = []
    for row in ledger.all():
        if row.commitment_id not in materialized:
            missing_materialized.append(row.commitment_id)
        if row.status in TERMINAL_STATUSES and (row.commitment_id, row.status) not in terminal_events:
            terminal_without_event.append(row.commitment_id)
        if row.is_open and now_tick - row.last_checked_tick > SILENT_DROP_CADENCES * cadence_ticks:
            unwatched_open.append(row.commitment_id)
    return {
        "missing_materialized_event": missing_materialized,
        "terminal_without_event": terminal_without_event,
        "open_unwatched": unwatched_open,
    }


def silent_drop_count(
    ledger: CommitmentLedger, *, now_tick: int, cadence_ticks: int = MONITOR_CADENCE_TICKS
) -> int:
    audit = silent_drop_audit(ledger, now_tick=now_tick, cadence_ticks=cadence_ticks)
    return len({cid for ids in audit.values() for cid in ids})
