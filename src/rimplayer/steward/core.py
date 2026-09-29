"""Steward v1 core: decision records, loop prevention and telemetry. Never calls RIMAPI.

The Steward is the lowest-priority emitter (P9, PHASE_3A_SUMMARY binding order). Rules propose
``ActionIntent`` objects only; the ActionExecutor is the single writer. Each rule is admitted by its
own ADR and flag (``STEWARD_RULE_ADRS``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import Field, StrictInt, StrictStr

from rimplayer.arbiter import STEWARD_SOURCE
from rimplayer.intents import ActionIntent
from rimplayer.models import ActionResult, FrozenModel
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.state import ColonyState

log = logging.getLogger("rimplayer.steward")

__all__ = [
    "STEWARD_SOURCE",
    "STEWARD_RULE_ADRS",
    "RULE_BREAKER_THRESHOLD",
    "NOT_SENT_RESULTS",
    "StewardDecision",
    "StewardRule",
    "StewardStore",
    "RuleGuard",
    "RuleTelemetry",
    "Proposal",
    "digest_ids",
]

# Every Steward rule id -> the ADR that admits it (§16 admission rule; tests require ACCEPTED status).
STEWARD_RULE_ADRS: dict[str, str] = {
    "STEWARD-UNFORBID-01": "docs/adr/ADR-V2_1-STEWARD-UNFORBID-01.md",
    "STEWARD-BILLS-02": "docs/adr/ADR-V2_1-STEWARD-BILLS-02.md",
}

# Consecutive sent-but-not-verified attempts after which a rule is off for the rest of the run.
RULE_BREAKER_THRESHOLD = 3

# The executor did not send these to RimWorld; they neither count as attempts nor as failures.
NOT_SENT_RESULTS = frozenset(
    {
        ActionResult.DEFERRED,
        ActionResult.DEFERRED_PAUSED_UNKNOWN,
        ActionResult.CIRCUIT_OPEN,
        ActionResult.CAPABILITY_MISSING,
        ActionResult.INVALIDATED_BY_ROLLBACK,
    }
)
NO_EFFECT_OUTCOMES = frozenset(
    {MutationOutcome.NO_EFFECT, MutationOutcome.SUBMITTED_UNVERIFIED, MutationOutcome.AMBIGUOUS_TIMEOUT}
)


class StewardDecision(FrozenModel):
    """One Steward decision (plan §16): why a target was touched and which commitment owns it."""

    decision_id: StrictStr = Field(default_factory=lambda: str(uuid.uuid4()))
    rule_id: StrictStr
    event: StrictStr = "PROPOSED"
    game_tick: StrictInt
    target: dict[str, Any]
    evidence: dict[str, Any]
    desired_effect: StrictStr
    owning_commitment_id: StrictStr | None = None
    intent_id: StrictStr | None = None
    idempotency_key: StrictStr | None = None

    def row(self, run_id: str | None) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "run_id": run_id,
            "game_tick": self.game_tick,
            "rule_id": self.rule_id,
            "event": self.event,
            "target_json": json.dumps(self.target, sort_keys=True),
            "evidence_json": json.dumps(self.evidence, sort_keys=True, default=str),
            "desired_effect": self.desired_effect,
            "owning_commitment_id": self.owning_commitment_id,
            "intent_id": self.intent_id,
            "idempotency_key": self.idempotency_key,
        }


class StewardStore(Protocol):
    """Steward persistence (implemented by ``Ledger``); separate from controller action history."""

    def record_steward_decision(self, row: dict[str, Any]) -> None: ...

    def update_steward_decision(self, decision_id: str, *, result: str, outcome_class: str | None) -> None: ...


@dataclass(frozen=True)
class Proposal:
    intent: ActionIntent
    decision: StewardDecision


@dataclass
class RuleTelemetry:
    """Per-rule counters; ``no_effect`` counts sent attempts whose effect was not verified."""

    evaluations: int = 0
    proposed: int = 0
    sent: int = 0
    verified: int = 0
    no_effect: int = 0
    rejected: int = 0
    not_sent: int = 0
    manual_touch: int = 0
    stuck: int = 0
    skips: Counter[str] = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "evaluations": self.evaluations,
            "proposed": self.proposed,
            "sent": self.sent,
            "verified": self.verified,
            "no_effect": self.no_effect,
            "rejected": self.rejected,
            "not_sent": self.not_sent,
            "manual_touch": self.manual_touch,
            "stuck": self.stuck,
            "skips": dict(sorted(self.skips.items())),
        }


@dataclass
class RuleGuard:
    """Loop prevention shared by every rule: evaluation cadence and a per-rule circuit breaker."""

    rule_id: str
    eval_interval_ticks: int
    breaker_threshold: int = RULE_BREAKER_THRESHOLD
    last_eval_tick: int | None = None
    consecutive_failures: int = 0
    tripped: bool = False
    telemetry: RuleTelemetry = field(default_factory=RuleTelemetry)

    def due(self, tick: int) -> bool:
        if self.tripped:
            self.telemetry.skips["rule_tripped"] += 1
            return False
        if self.last_eval_tick is not None and 0 <= tick - self.last_eval_tick < self.eval_interval_ticks:
            return False
        return True

    def evaluated(self, tick: int) -> None:
        self.last_eval_tick = tick
        self.telemetry.evaluations += 1

    def skip(self, reason: str) -> None:
        self.telemetry.skips[reason] += 1

    def record(self, result: ActionResult, outcome: MutationOutcome | None) -> str:
        """Classify one executor result for this rule: ``not_sent`` | ``verified`` | ``no_effect`` | ``rejected``."""
        if result in NOT_SENT_RESULTS:
            self.telemetry.not_sent += 1
            return "not_sent"
        if outcome == MutationOutcome.VERIFIED_EFFECT:
            self.telemetry.sent += 1
            self.telemetry.verified += 1
            self.consecutive_failures = 0
            return "verified"
        if result == ActionResult.ALREADY_SATISFIED and outcome in {None, MutationOutcome.UNCHANGED}:
            self.telemetry.not_sent += 1
            self.consecutive_failures = 0
            return "not_sent"
        self.telemetry.sent += 1
        if result in {ActionResult.REJECTED, ActionResult.FAILED_VERIFIED} or outcome in {
            MutationOutcome.GAME_REJECTED,
            MutationOutcome.REJECTED_PRECONDITION,
            MutationOutcome.TRANSPORT_FAILURE,
        }:
            self.telemetry.rejected += 1
            label = "rejected"
        else:
            self.telemetry.no_effect += 1
            label = "no_effect"
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.breaker_threshold and not self.tripped:
            self.tripped = True
            log.warning("steward rule %s tripped after %d failures", self.rule_id, self.consecutive_failures)
        return label


class StewardRule(Protocol):
    rule_id: str
    guard: RuleGuard

    def propose(self, state: ColonyState, stronger: list[ActionIntent], *, day0_active: bool) -> list[Proposal]: ...

    def note(self, item: ActionIntent, result: ActionResult, outcome: MutationOutcome | None) -> str: ...

    def drain_events(self) -> list[StewardDecision]: ...


def digest_ids(ids: Iterable[int]) -> str:
    return hashlib.sha1(",".join(str(i) for i in ids).encode()).hexdigest()[:12]
