"""Commitment ↔ Needle linkage (ADR-V2_1-HIERARCHY-THAW-03 items 2–3).

Validates Needle proposals against open actionable commitments, attributes routed intents to the
owning commitment, and tracks outcomes. Emits no ActionIntent and never touches transport: routing
stays in ``planner.capability_router`` and execution in the single-writer executor.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from rimplayer.commitments.actionability import (
    ACTION_PATH_INEFFECTIVE,
    Actionability,
    actionability,
    matching_path,
    primary_label,
)
from rimplayer.commitments.domain import GAME_TICKS_PER_HOUR
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.models import Commitment, CommitmentEventKind, CommitmentStatus
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState

REF_KEYS: tuple[str, ...] = ("owning_commitment_id", "commitment_id", "commitment")
MAX_TARGETS = 3
MAX_TARGET_LINE_CHARS = 96
NO_ACTION_CYCLES = 3
INEFFECTIVE_FAILURES = 3
FAILURE_OUTCOMES = frozenset({"NO_EFFECT", "GAME_REJECTED"})
VERIFIED_OUTCOME = "VERIFIED_EFFECT"
ACTIVE_STATUSES = frozenset({CommitmentStatus.PLANNED, CommitmentStatus.ACTIVE})

LINKED = "LINKED"
UNLINKED = "UNLINKED"
REJECTED = "REJECTED"
EXPLICIT = "EXPLICIT"
PATH_MATCH = "PATH_MATCH"


@dataclass(frozen=True)
class Target:
    ref: str
    commitment: Commitment
    actionability: Actionability

    def line(self, now_tick: int) -> str:
        due = ""
        if self.commitment.due_tick is not None:
            hours = max(self.commitment.due_tick - now_tick, 0) / GAME_TICKS_PER_HOUR
            due = f" due {hours:.0f}h"
        text = f"TARGET {self.ref} {self.commitment.objective_id}: {primary_label(self.actionability)}{due}"
        return text[:MAX_TARGET_LINE_CHARS]


@dataclass
class ProposalVerdict:
    proposal: SemanticProposal
    verdict: str
    link_method: str = ""
    commitment_id: str | None = None
    objective_id: str | None = None
    reason: str = ""
    ref: str | None = None
    # ADR-V2_1-NEEDLE-SCHEMA-01: slot token when the proposal came from advance_commitment.
    via_slot: str | None = None

    @property
    def routable(self) -> bool:
        return self.verdict != REJECTED


@dataclass
class LinkRecord:
    run_id: str
    tick: int
    cycle: int
    tool: str
    args: dict[str, Any]
    verdict: str
    link_method: str
    reason: str
    commitment_id: str | None
    objective_id: str | None
    route: str = ""
    intent_id: str | None = None
    kind: str | None = None
    result: str | None = None
    outcome_class: str | None = None
    via_slot: str | None = None


VIA_SLOT_REASON_PREFIX = "via_slot="
_SLOT_TOKENS = frozenset({"T1", "T2", "T3"})


def _slot_token(args: dict[str, Any] | None) -> str | None:
    """Slot named by a stored advance_commitment row, only when its args were well formed."""
    if not isinstance(args, dict) or set(args) != {"target"}:
        return None
    target = args["target"]
    return target if isinstance(target, str) and target in _SLOT_TOKENS else None


class LinkStore(Protocol):
    def add(self, record: LinkRecord) -> None: ...

    def set_outcome(self, intent_id: str, result: str | None, outcome_class: str | None) -> None: ...

    def all(self, run_id: str) -> list[LinkRecord]: ...


class MemoryLinkStore:
    def __init__(self) -> None:
        self.rows: list[LinkRecord] = []

    def add(self, record: LinkRecord) -> None:
        self.rows.append(record)

    def set_outcome(self, intent_id: str, result: str | None, outcome_class: str | None) -> None:
        for row in self.rows:
            if row.intent_id == intent_id:
                row.result = result
                row.outcome_class = outcome_class

    def all(self, run_id: str) -> list[LinkRecord]:
        return [row for row in self.rows if row.run_id == run_id]


class LedgerLinkStore:
    """SQLite-backed link store (additive ``commitment_intent_links`` table)."""

    _FIELDS = frozenset(LinkRecord.__dataclass_fields__)

    def __init__(self, ledger: Any) -> None:
        self._ledger = ledger

    def add(self, record: LinkRecord) -> None:
        self._ledger.insert_commitment_link(dict(record.__dict__))

    def set_outcome(self, intent_id: str, result: str | None, outcome_class: str | None) -> None:
        self._ledger.update_commitment_link_outcome(intent_id, result, outcome_class)

    def all(self, run_id: str) -> list[LinkRecord]:
        records: list[LinkRecord] = []
        for row in self._ledger.list_commitment_links(run_id):
            record = LinkRecord(**{k: v for k, v in row.items() if k in self._FIELDS})
            reason = record.reason or ""
            if record.via_slot is None and reason.startswith(VIA_SLOT_REASON_PREFIX):
                record.via_slot = reason[len(VIA_SLOT_REASON_PREFIX) :]
            elif record.via_slot is None and record.tool == "advance_commitment":
                record.via_slot = _slot_token(record.args)
            records.append(record)
        return records


def target_fields(targets: list[Target], now_tick: int) -> dict[str, list[str]]:
    """PlannerObservation update for Needle: TARGET lines + tools that must be retrievable."""
    return {
        "commitment_targets": CommitmentLinker.target_lines(targets, now_tick),
        "commitment_tools": CommitmentLinker.target_tools(targets),
    }


def _open_by_priority(rows: Iterable[Commitment]) -> list[Commitment]:
    return sorted(
        (row for row in rows if row.is_open),
        key=lambda row: (row.priority_order, row.due_tick or 0, row.commitment_id),
    )


def strip_refs(proposal: SemanticProposal) -> tuple[SemanticProposal, str | None]:
    args = dict(proposal.args)
    ref: str | None = None
    for key in REF_KEYS:
        if key in args:
            value = args.pop(key)
            if ref is None and value not in (None, ""):
                ref = str(value).strip()
    if ref is None and len(args) == len(proposal.args):
        return proposal, None
    return proposal.model_copy(update={"args": args}), ref


@dataclass
class _Tally:
    verified: int = 0
    failures: int = 0
    idle_cycles: int = 0
    proposed: list[str] = field(default_factory=list)


class CommitmentLinker:
    def __init__(self, ledger: CommitmentLedger, *, store: LinkStore | None = None) -> None:
        self.ledger = ledger
        self.store: LinkStore = store if store is not None else MemoryLinkStore()
        self.cycle = 0
        self._tally: dict[str, _Tally] = {}
        self._intent_owner: dict[str, str] = {}
        self._cycle_linked: set[str] = set()
        self._recorded: set[str] = set()

    @property
    def run_id(self) -> str:
        return self.ledger.run_id

    def targets(self, state: ColonyState, limit: int = MAX_TARGETS) -> list[Target]:
        found: list[Target] = []
        for row in _open_by_priority(self.ledger.all()):
            if row.status not in ACTIVE_STATUSES:
                continue
            result = actionability(row.completion_predicate_id, row.completion_args, state)
            if not result.actionable:
                continue
            found.append(Target(ref=f"c{len(found) + 1}", commitment=row, actionability=result))
            if len(found) >= limit:
                break
        return found

    @staticmethod
    def target_lines(targets: list[Target], now_tick: int) -> list[str]:
        return [target.line(now_tick) for target in targets]

    @staticmethod
    def target_tools(targets: list[Target]) -> list[str]:
        names: list[str] = []
        for target in targets:
            for path in target.actionability.paths[:2]:
                if path.tool not in names:
                    names.append(path.tool)
        return names

    def validate(
        self, proposals: list[SemanticProposal], state: ColonyState, targets: list[Target]
    ) -> list[ProposalVerdict]:
        by_ref = {target.ref: target.commitment for target in targets}
        rows = {row.commitment_id: row for row in self.ledger.all()}
        verdicts: list[ProposalVerdict] = []
        for original in proposals:
            proposal, ref = strip_refs(original)
            if ref is not None:
                verdicts.append(self._explicit(proposal, ref, by_ref.get(ref) or rows.get(ref), state))
                continue
            verdict = ProposalVerdict(proposal=proposal, verdict=UNLINKED)
            for target in targets:
                if matching_path(target.actionability, proposal.tool, proposal.args, state) is not None:
                    verdict = ProposalVerdict(
                        proposal=proposal,
                        verdict=LINKED,
                        link_method=PATH_MATCH,
                        commitment_id=target.commitment.commitment_id,
                        objective_id=target.commitment.objective_id,
                    )
                    break
            verdicts.append(verdict)
        return verdicts

    def _explicit(
        self, proposal: SemanticProposal, ref: str, row: Commitment | None, state: ColonyState
    ) -> ProposalVerdict:
        if row is None:
            return ProposalVerdict(proposal, REJECTED, EXPLICIT, reason="COMMITMENT_UNKNOWN", ref=ref)
        base = {"commitment_id": row.commitment_id, "objective_id": row.objective_id, "ref": ref}
        if row.status not in ACTIVE_STATUSES:
            return ProposalVerdict(
                proposal, REJECTED, EXPLICIT, reason=f"COMMITMENT_NOT_ACTIVE: {row.status.value}", **base
            )
        result = actionability(row.completion_predicate_id, row.completion_args, state)
        if not result.actionable:
            return ProposalVerdict(proposal, REJECTED, EXPLICIT, reason=str(result.reason), **base)
        if matching_path(result, proposal.tool, proposal.args, state) is None:
            return ProposalVerdict(proposal, REJECTED, EXPLICIT, reason="INTENT_OUT_OF_PATH", **base)
        return ProposalVerdict(proposal, LINKED, EXPLICIT, **base)

    def record(
        self, verdict: ProposalVerdict, tick: int, intents: list[Any] | None = None, *, route: str = ""
    ) -> list[LinkRecord]:
        """One record per routed intent (or one for a rejected / intent-less proposal)."""
        reason = verdict.reason
        if verdict.via_slot is not None and not reason:
            # The ledger table has no via_slot column; the reason carries it for linked slot rows.
            reason = f"{VIA_SLOT_REASON_PREFIX}{verdict.via_slot}"
        common: dict[str, Any] = {
            "run_id": self.run_id,
            "route": route,
            "tick": int(tick),
            "cycle": self.cycle,
            "tool": verdict.proposal.tool,
            "args": dict(verdict.proposal.args),
            "verdict": verdict.verdict,
            "link_method": verdict.link_method,
            "reason": reason,
            "commitment_id": verdict.commitment_id,
            "objective_id": verdict.objective_id,
            "via_slot": verdict.via_slot,
        }
        records: list[LinkRecord] = []
        for item in intents or []:
            records.append(LinkRecord(**common, intent_id=item.intent_id, kind=item.kind))
            self._recorded.add(item.intent_id)
            if verdict.verdict == LINKED and verdict.commitment_id is not None:
                self._intent_owner[item.intent_id] = verdict.commitment_id
                self._cycle_linked.add(verdict.commitment_id)
        if not records:
            records.append(LinkRecord(**common))
        for record in records:
            self.store.add(record)
        return records

    def owner(self, intent_id: str) -> str | None:
        return self._intent_owner.get(intent_id)

    def tracks(self, intent_id: str) -> bool:
        return intent_id in self._recorded

    def note_outcome(
        self, intent_id: str, result: str | None, outcome_class: str | None, tick: int
    ) -> Commitment | None:
        """Copy the executor outcome onto the link; block a commitment whose path keeps failing."""
        self.store.set_outcome(intent_id, result, outcome_class)
        owner = self._intent_owner.get(intent_id)
        if owner is None:
            return None
        tally = self._tally.setdefault(owner, _Tally())
        if outcome_class == VERIFIED_OUTCOME:
            tally.verified += 1
        elif outcome_class in FAILURE_OUTCOMES:
            tally.failures += 1
        if tally.verified or tally.failures < INEFFECTIVE_FAILURES:
            return None
        row = next((r for r in self.ledger.all() if r.commitment_id == owner), None)
        if row is None or not row.is_open or (row.block_reason or "").startswith(ACTION_PATH_INEFFECTIVE):
            return None
        reason = (
            f"{ACTION_PATH_INEFFECTIVE}: {tally.failures} linked NO_EFFECT/GAME_REJECTED outcomes, "
            "0 VERIFIED_EFFECT"
        )
        return self.ledger.transition(
            row,
            CommitmentStatus.BLOCKED,
            CommitmentEventKind.BLOCKED,
            tick=tick,
            reason=reason,
            evidence={"linked_failures": tally.failures, "linked_verified": 0, "last_outcome": outcome_class},
            block_reason=reason,
        )

    def end_cycle(self, targets: list[Target], verdicts: list[ProposalVerdict], tick: int) -> list[str]:
        """Count Needle cycles without a valid linked intent per target; bounded NEEDLE_NO_ACTION."""
        linked = set(self._cycle_linked)
        self._cycle_linked.clear()
        tools = "|".join(v.proposal.tool for v in verdicts)[:120]
        flagged: list[str] = []
        for target in targets:
            cid = target.commitment.commitment_id
            tally = self._tally.setdefault(cid, _Tally())
            if cid in linked:
                tally.idle_cycles = 0
                tally.proposed = []
                continue
            tally.idle_cycles += 1
            tally.proposed.append(tools or "<none>")
            if tally.idle_cycles < NO_ACTION_CYCLES:
                continue
            self.ledger.record_event(
                CommitmentEventKind.NEEDLE_NO_ACTION,
                objective_id=target.commitment.objective_id,
                tick=tick,
                commitment=target.commitment,
                reason=f"no valid linked Needle intent in {tally.idle_cycles} targeted cycles",
                evidence={
                    "cycles": tally.idle_cycles,
                    "allowed_path": primary_label(target.actionability),
                    "proposed": ";".join(tally.proposed)[:200],
                },
            )
            flagged.append(cid)
            tally.idle_cycles = 0
            tally.proposed = []
        self.cycle += 1
        return flagged
