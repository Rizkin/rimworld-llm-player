"""Loop-facing facade for typed commitments. Reads ColonyState only; never touches transport."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rimplayer.commitments.actionability import actionability
from rimplayer.commitments.candidates import actionable_only, generate_candidates
from rimplayer.commitments.domain import GAME_TICKS_PER_HOUR
from rimplayer.commitments.ledger import CommitmentLedger, MaterializeResult
from rimplayer.commitments.linkage import CommitmentLinker, LinkStore, ProposalVerdict, Target
from rimplayer.commitments.models import (
    CandidateExclusion,
    CandidateSet,
    Commitment,
    CommitmentEventKind,
    CommitmentStatus,
    StrictValue,
)
from rimplayer.commitments.monitor import CommitmentMonitor, MonitorPass, PathCheck
from rimplayer.commitments.store import CommitmentStore
from rimplayer.council.models import (
    MAX_PACKET_ACTIVE_COMMITMENTS,
    MAX_PACKET_COMMITMENT_CANDIDATES,
    MAX_PACKET_SUMMARY_CHARS,
    CouncilCommitmentContext,
    InstallSource,
)
from rimplayer.logging import get_logger
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState

log = get_logger(__name__)

MAX_ACTIVE_IN_PACKET = MAX_PACKET_ACTIVE_COMMITMENTS
MAX_NEEDLE_COMMITMENTS = 4


def _hours(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(float(value), 1)


def candidate_packet_row(candidate: Any) -> dict[str, Any]:
    low, high = candidate.allowed_horizon_hours
    return {
        "objective_id": candidate.objective_id,
        "domain": candidate.domain.value,
        "summary": str(candidate.summary)[:MAX_PACKET_SUMMARY_CHARS],
        "horizon_h": [_hours(low), _hours(high)],
    }


def active_packet_row(commitment: Commitment, now_tick: int) -> dict[str, Any]:
    remaining = None
    if commitment.due_tick is not None:
        remaining = round(max(commitment.due_tick - now_tick, 0) / GAME_TICKS_PER_HOUR, 1)
    return {
        "objective_id": commitment.objective_id,
        "status": commitment.status.value,
        "priority_order": commitment.priority_order,
        "due_in_game_hours": remaining,
    }


def packet_candidate_set(candidates: CandidateSet) -> CandidateSet:
    """The candidates actually offered to the Council (packet cap); the rest are recorded exclusions."""
    kept = candidates.candidates[:MAX_PACKET_COMMITMENT_CANDIDATES]
    dropped = [
        CandidateExclusion(rule=row.objective_id, reason="NOT_APPLICABLE", detail="council packet cap")
        for row in candidates.candidates[MAX_PACKET_COMMITMENT_CANDIDATES:]
    ]
    return CandidateSet(tick=candidates.tick, candidates=kept, exclusions=[*candidates.exclusions, *dropped])


def path_block(commitment: Commitment, state: ColonyState) -> str | None:
    return actionability(commitment.completion_predicate_id, commitment.completion_args, state).reason


def _combined_path_check(extra: PathCheck) -> PathCheck:
    def check(commitment: Commitment, state: ColonyState) -> str | None:
        return path_block(commitment, state) or extra(commitment, state)

    return check


def open_by_priority(rows: list[Commitment]) -> list[Commitment]:
    return sorted(
        (row for row in rows if row.is_open),
        key=lambda row: (row.priority_order, row.due_tick or 0, row.commitment_id),
    )


class CommitmentRuntime:
    def __init__(
        self,
        store: CommitmentStore,
        run_id: str,
        *,
        signals_provider: Callable[[], list[str]] | None = None,
        actions_enabled: bool = False,
        link_store: LinkStore | None = None,
        capability_check: PathCheck | None = None,
    ) -> None:
        self.ledger = CommitmentLedger(store, run_id)
        self.actions_enabled = actions_enabled
        # ADR-V2_1-HIERARCHY-THAW-06: set only when needle_commitment_schema_enabled is effective.
        check: PathCheck | None = None
        if actions_enabled:
            check = path_block if capability_check is None else _combined_path_check(capability_check)
        self.monitor = CommitmentMonitor(self.ledger, path_check=check)
        self.linker = CommitmentLinker(self.ledger, store=link_store) if actions_enabled else None
        self.signals_provider = signals_provider
        self.last_candidates: CandidateSet | None = None
        self.last_result: MaterializeResult | None = None
        self.last_pass: MonitorPass | None = None
        self.materialized_directives: set[str] = set()
        self.errors = 0

    def context_factory(self, state: ColonyState) -> Callable[[list[str]], CouncilCommitmentContext | None]:
        def build(guardians: list[str]) -> CouncilCommitmentContext | None:
            try:
                generated = generate_candidates(state, active_guardians=guardians)
                if self.actions_enabled:
                    generated = actionable_only(generated)
                candidates = packet_candidate_set(generated)
                self.last_candidates = candidates
                now = int(state.game_tick)
                active = open_by_priority(self.ledger.all())[:MAX_ACTIVE_IN_PACKET]
                signals = self.signals_provider() if self.signals_provider is not None else None
                return CouncilCommitmentContext(
                    commitment_candidates=[candidate_packet_row(c) for c in candidates.candidates],
                    active_commitments=[active_packet_row(c, now) for c in active],
                    monitoring_signals=signals,
                )
            except Exception:
                self.errors += 1
                log.warning("commitment context build failed; council runs without it", exc_info=True)
                return None

        return build

    def after_council(self, council: Any, tick: int) -> MaterializeResult | None:
        """Materialize the installed PROVIDER directive's proposals once per directive."""
        try:
            directive = getattr(council, "directive", None)
            proposal = getattr(council, "last_proposal", None)
            if directive is None or proposal is None or self.last_candidates is None:
                return None
            if directive.install_source != InstallSource.PROVIDER:
                return None
            if directive.directive_id in self.materialized_directives:
                return None
            result = self.ledger.materialize(
                directive_id=directive.directive_id,
                proposals=list(proposal.commitments),
                parse_rejections=proposal.commitment_rejections,
                candidates=self.last_candidates,
                tick=tick,
            )
            self.materialized_directives.add(directive.directive_id)
            self.last_result = result
            log.info(
                "commitments materialized directive=%s created=%s reaffirmed=%s superseded=%s rejected=%s",
                directive.directive_id,
                len(result.created),
                len(result.reaffirmed),
                len(result.superseded),
                len(result.rejected),
            )
            return result
        except Exception:
            self.errors += 1
            log.warning("commitment materialization failed", exc_info=True)
            return None

    def on_tick(self, state: ColonyState, *, now_tick: int | None = None) -> MonitorPass | None:
        """``now_tick`` (SSE heartbeat) keeps the cadence while polls are blocked; data stays ``state``."""
        base = int(state.game_tick)
        tick = base if now_tick is None else max(int(now_tick), base)
        if base <= 0 or not self.monitor.due(tick):
            return None
        try:
            report = self.monitor.run(state, tick)
            self.last_pass = report
            return report
        except Exception:
            self.errors += 1
            log.warning("commitment monitor failed", exc_info=True)
            return None

    def needle_targets(self, state: ColonyState) -> list[Target]:
        if self.linker is None:
            return []
        try:
            return self.linker.targets(state)
        except Exception:
            self.errors += 1
            log.warning("commitment target build failed; Needle runs without targets", exc_info=True)
            return []

    def validate_proposals(
        self, proposals: list[SemanticProposal], state: ColonyState, targets: list[Target]
    ) -> list[ProposalVerdict] | None:
        """None means 'route unchanged' (flag OFF or validation error)."""
        if self.linker is None:
            return None
        try:
            return self.linker.validate(proposals, state, targets)
        except Exception:
            self.errors += 1
            log.warning("commitment proposal validation failed; routing unchanged", exc_info=True)
            return None

    def record_link(self, verdict: ProposalVerdict, tick: int, intents: list[Any], route: str) -> None:
        if self.linker is None:
            return
        try:
            self.linker.record(verdict, tick, intents, route=route)
        except Exception:
            self.errors += 1
            log.warning("commitment link record failed", exc_info=True)

    def end_needle_cycle(self, targets: list[Target], verdicts: list[ProposalVerdict], tick: int) -> None:
        if self.linker is None:
            return
        try:
            self.linker.end_cycle(targets, verdicts, tick)
        except Exception:
            self.errors += 1
            log.warning("commitment needle cycle bookkeeping failed", exc_info=True)

    def note_intent_outcome(
        self, intent_id: str, result: str | None, outcome_class: str | None, tick: int
    ) -> None:
        if self.linker is None or not self.linker.tracks(intent_id):
            return
        try:
            self.linker.note_outcome(intent_id, result, outcome_class, tick)
        except Exception:
            self.errors += 1
            log.warning("commitment outcome bookkeeping failed", exc_info=True)

    def block_for_capability(
        self, commitment_id: str, reason: str, tick: int, evidence: dict[str, StrictValue | None]
    ) -> Commitment | None:
        """THAW-06 §2.3: existing BLOCKED transition; nothing when already blocked for the same reason."""
        try:
            row = next((r for r in self.ledger.all() if r.commitment_id == commitment_id), None)
            if row is None or not row.is_open:
                return None
            if row.status == CommitmentStatus.BLOCKED and row.block_reason == reason:
                return None
            return self.ledger.transition(
                row,
                CommitmentStatus.BLOCKED,
                CommitmentEventKind.BLOCKED,
                tick=tick,
                reason=reason,
                evidence=evidence,
                block_reason=reason,
            )
        except Exception:
            self.errors += 1
            log.warning("commitment capability block failed", exc_info=True)
            return None

    def needle_lines(self, now_tick: int, limit: int = MAX_NEEDLE_COMMITMENTS) -> list[str]:
        lines: list[str] = []
        for row in open_by_priority(self.ledger.all())[:limit]:
            item = active_packet_row(row, now_tick)
            due = "" if item["due_in_game_hours"] is None else f" due {item['due_in_game_hours']}h"
            lines.append(f"{row.objective_id} [{row.status.value}]{due}")
        return lines
