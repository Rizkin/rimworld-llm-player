"""Steward orchestration: runs the admitted rules, records decisions, feeds executor results back."""

from __future__ import annotations

import logging
from typing import Any

from rimplayer.arbiter import STEWARD_SOURCE
from rimplayer.intents import ActionIntent
from rimplayer.models import ActionResult
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.state import ColonyState
from rimplayer.steward.bills import BillTargetRule
from rimplayer.steward.core import StewardDecision, StewardRule, StewardStore
from rimplayer.steward.unforbid import UnforbidRule

log = logging.getLogger("rimplayer.steward")


def day0_plan_active(state: ColonyState, day0_completed: set[str] | None) -> bool:
    """Exact condition under which ``collect_deterministic_intents`` runs the Day-0 plan."""
    if day0_completed is None:
        return False
    return state.day <= 0 or "storage_exists" not in day0_completed or "supplies_accessible" not in day0_completed


class Steward:
    """Lowest-priority chore owner. ``plan`` returns P9 intents; the ActionExecutor decides and writes."""

    def __init__(self, rules: list[StewardRule], store: StewardStore | None = None) -> None:
        self.rules = rules
        self.store = store
        self.run_id: str | None = None
        self._pending: dict[str, tuple[StewardRule, StewardDecision]] = {}
        self._stand_down: dict[str, str | None] = {}

    @property
    def rule_ids(self) -> list[str]:
        return [rule.rule_id for rule in self.rules]

    def _save(self, decision: StewardDecision) -> None:
        if self.store is None:
            return
        try:
            self.store.record_steward_decision(decision.row(self.run_id))
        except Exception as exc:  # noqa: BLE001 - telemetry must never break the control loop
            log.warning("steward decision not stored: %s", exc)

    def plan(
        self, state: ColonyState, intents: list[ActionIntent], *, day0_completed: set[str] | None
    ) -> list[ActionIntent]:
        """Proposals for this cycle. ``intents`` are every stronger emitter's intents of the same cycle."""
        stronger = [item for item in intents if item.source != STEWARD_SOURCE]
        day0_active = day0_plan_active(state, day0_completed)
        out: list[ActionIntent] = []
        for rule in self.rules:
            first = rule.guard.telemetry.evaluations == 0
            skips_before = dict(rule.guard.telemetry.skips)
            proposals = rule.propose(state, stronger, day0_active=day0_active)
            reason = next(
                (k for k, n in rule.guard.telemetry.skips.items() if n > skips_before.get(k, 0)), None
            )
            if reason is not None and reason != self._stand_down.get(rule.rule_id):
                log.info("steward %s standing down: %s at tick %d", rule.rule_id, reason, state.game_tick)
            if reason is not None or proposals:
                self._stand_down[rule.rule_id] = reason
            if first and rule.guard.telemetry.evaluations > 0:
                self._save(
                    StewardDecision(
                        rule_id=rule.rule_id,
                        event="RULE_ACTIVE",
                        game_tick=state.game_tick,
                        target={},
                        evidence={"day": state.day, "living_colonists": state.derived.living_colonists},
                        desired_effect="none (first evaluation with preconditions met)",
                    )
                )
                log.info("steward %s active at tick %d", rule.rule_id, state.game_tick)
            for event in rule.drain_events():
                log.info("steward %s %s target=%s", event.rule_id, event.event, event.target)
                self._save(event)
            for proposal in proposals:
                self._pending[proposal.intent.intent_id] = (rule, proposal.decision)
                self._save(proposal.decision)
                log.info(
                    "steward %s proposes %s target=%s effect=%s",
                    proposal.decision.rule_id,
                    proposal.intent.kind,
                    proposal.decision.target,
                    proposal.decision.desired_effect,
                )
                out.append(proposal.intent)
        return out

    def note_result(self, item: ActionIntent, result: ActionResult, outcome: MutationOutcome | None) -> None:
        pending = self._pending.pop(item.intent_id, None)
        if pending is None:
            return
        rule, decision = pending
        label = rule.note(item, result, outcome)
        if label in {"no_effect", "rejected"}:
            log.warning(
                "steward %s %s result=%s outcome=%s target=%s",
                decision.rule_id,
                label,
                result.value,
                outcome.value if outcome is not None else None,
                decision.target,
            )
        for event in rule.drain_events():
            self._save(event)
        log.info("steward summary %s", self.summary())
        if self.store is None:
            return
        try:
            self.store.update_steward_decision(
                decision.decision_id,
                result=result.value,
                outcome_class=outcome.value if outcome is not None else None,
            )
        except Exception as exc:  # noqa: BLE001 - telemetry must never break the control loop
            log.warning("steward decision result not stored: %s", exc)

    def drop_unexecuted(self) -> None:
        """Forget proposals the loop did not execute this cycle (dialog hold, cycle abort)."""
        self._pending.clear()

    def summary(self) -> dict[str, Any]:
        return {rule.rule_id: {**rule.guard.telemetry.as_dict(), "tripped": rule.guard.tripped} for rule in self.rules}


def build_steward(settings: Any, store: StewardStore | None = None) -> Steward | None:
    """None unless at least one Steward flag is ON (flag OFF: no Steward object, no intents)."""
    rules: list[StewardRule] = []
    if getattr(settings, "steward_unforbid_enabled", False) is True:
        rules.append(UnforbidRule())
    if getattr(settings, "steward_bills_enabled", False) is True:
        rules.append(BillTargetRule())
    if not rules:
        return None
    return Steward(rules, store)
