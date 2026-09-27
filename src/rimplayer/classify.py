from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rimplayer.models import EngineeringFailure, GameplayOutcome, RunStatus
from rimplayer.state import ColonyState


@dataclass
class DiagnosticSignals:
    controller_crash: bool = False
    rimworld_dead: bool = False
    api_wedged: bool = False
    lifecycle_block: bool = False
    unhandled_dialog: bool = False
    simulation_stalled: bool = False
    save_failure: bool = False
    save_recovery_failure: bool = False
    mod_config_failure: bool = False
    needle_unavailable: bool = False
    cloud_unavailable: bool = False
    planner_routing_failure: bool = False
    needle_bad_strategy: bool = False
    cloud_bad_strategy: bool = False
    bad_spatial_plan: bool = False
    bad_work_policy: bool = False
    resource_deadlock: bool = False
    mental_break_cascade: bool = False
    forbidden: bool = False
    manual: bool = False
    god_mode: bool = False
    last_bleeding: bool = False
    last_hostiles: bool = False
    last_food_critical: bool = False
    last_starving: bool = False
    last_temp_emergency: bool = False


@dataclass
class ClassifiedRun:
    status: RunStatus
    outcome: str
    failure: str | None
    ended: bool
    diagnostic: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        if self.failure and (self.ended or self.status == RunStatus.ENGINEERING):
            if self.outcome in {
                GameplayOutcome.HEALTHY_COLONY_PASS.value,
                GameplayOutcome.SURVIVAL_PASS.value,
            }:
                return self.outcome
            return self.failure
        return self.outcome

    def unclassified(self) -> bool:
        if not self.ended:
            return False
        if self.outcome in {
            GameplayOutcome.HEALTHY_COLONY_PASS.value,
            GameplayOutcome.SURVIVAL_PASS.value,
            GameplayOutcome.COLONY_WIPE.value,
        }:
            return False
        return self.failure is None


def classify_run(
    state: ColonyState,
    *,
    days: int | None = None,
    signals: DiagnosticSignals | None = None,
) -> ClassifiedRun:
    """Classify a run. Ended runs always have a gameplay outcome or engineering failure."""
    sig = signals or DiagnosticSignals()
    day = int(days if days is not None else state.day)
    pop = int(state.derived.living_colonists)
    food = float(state.derived.food_days)
    diagnostic = {
        "day": day,
        "population": pop,
        "food_days": food,
        "hostiles": bool(state.derived.hostile_presence or sig.last_hostiles),
        "bleeding": int(state.derived.bleeding_count) or sig.last_bleeding,
        "fire": bool(state.derived.fire_emergency),
        "temperature_emergency": bool(state.derived.temperature_emergency or sig.last_temp_emergency),
        "food_band": state.derived.food_band.value,
        "god_mode": sig.god_mode,
    }
    engineering = _engineering_failure(state, sig)
    if engineering in {
        EngineeringFailure.CONTROLLER_CRASH.value,
        EngineeringFailure.RIMWORLD_CRASH.value,
        EngineeringFailure.RIMAPI_FAILURE.value,
        EngineeringFailure.MOD_CONFIGURATION_FAILURE.value,
        EngineeringFailure.LIFECYCLE_BLOCK.value,
        EngineeringFailure.UNHANDLED_DIALOG.value,
        EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value,
        EngineeringFailure.SAVE_FAILURE.value,
        EngineeringFailure.SAVE_RECOVERY_FAILURE.value,
    }:
        return ClassifiedRun(
            status=RunStatus.ENGINEERING,
            outcome=RunStatus.IN_PROGRESS.value if pop > 0 else GameplayOutcome.COLONY_WIPE.value,
            failure=engineering,
            ended=True,
            diagnostic=diagnostic,
        )
    if pop <= 0:
        wipe_failure = _wipe_failure(state, sig)
        wipe_status = (
            RunStatus.ENGINEERING
            if wipe_failure != EngineeringFailure.COLONY_WIPE.value
            else RunStatus.GAMEPLAY
        )
        return ClassifiedRun(
            status=wipe_status,
            outcome=GameplayOutcome.COLONY_WIPE.value,
            failure=wipe_failure,
            ended=True,
            diagnostic=diagnostic,
        )
    if sig.forbidden or sig.manual or sig.god_mode:
        return ClassifiedRun(
            status=RunStatus.ENGINEERING,
            outcome=RunStatus.IN_PROGRESS.value,
            failure=EngineeringFailure.OTHER_CLASSIFIED.value,
            ended=True,
            diagnostic=diagnostic,
        )
    if day >= 15:
        if pop >= 3 and food >= 1:
            outcome = GameplayOutcome.HEALTHY_COLONY_PASS.value
        else:
            outcome = GameplayOutcome.SURVIVAL_PASS.value
        return ClassifiedRun(
            status=RunStatus.GAMEPLAY,
            outcome=outcome,
            failure=engineering,
            ended=True,
            diagnostic=diagnostic,
        )
    return ClassifiedRun(
        status=RunStatus.ENGINEERING if engineering else RunStatus.IN_PROGRESS,
        outcome=RunStatus.IN_PROGRESS.value,
        failure=engineering,
        ended=False,
        diagnostic=diagnostic,
    )


def _engineering_failure(state: ColonyState, sig: DiagnosticSignals) -> str | None:
    if sig.controller_crash:
        return EngineeringFailure.CONTROLLER_CRASH.value
    if sig.rimworld_dead:
        return EngineeringFailure.RIMWORLD_CRASH.value
    if sig.api_wedged:
        return EngineeringFailure.RIMAPI_FAILURE.value
    if sig.mod_config_failure:
        return EngineeringFailure.MOD_CONFIGURATION_FAILURE.value
    if sig.lifecycle_block:
        return EngineeringFailure.LIFECYCLE_BLOCK.value
    if sig.unhandled_dialog:
        return EngineeringFailure.UNHANDLED_DIALOG.value
    if sig.simulation_stalled:
        return EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value
    if sig.save_recovery_failure:
        return EngineeringFailure.SAVE_RECOVERY_FAILURE.value
    if sig.save_failure:
        return EngineeringFailure.SAVE_FAILURE.value
    if sig.planner_routing_failure:
        return EngineeringFailure.PLANNER_ROUTING_FAILURE.value
    if sig.needle_bad_strategy:
        return EngineeringFailure.NEEDLE_BAD_STRATEGY.value
    if sig.cloud_bad_strategy:
        return EngineeringFailure.CLOUD_BAD_STRATEGY.value
    if sig.bad_spatial_plan:
        return EngineeringFailure.BAD_SPATIAL_PLAN.value
    if sig.bad_work_policy:
        return EngineeringFailure.BAD_WORK_POLICY.value
    if sig.resource_deadlock:
        return EngineeringFailure.RESOURCE_DEADLOCK.value
    if sig.mental_break_cascade:
        return EngineeringFailure.MENTAL_BREAK_CASCADE.value
    if sig.needle_unavailable:
        return EngineeringFailure.NEEDLE_UNAVAILABLE.value
    if sig.cloud_unavailable:
        return EngineeringFailure.CLOUD_UNAVAILABLE.value
    return None


def _wipe_failure(state: ColonyState, sig: DiagnosticSignals) -> str:
    # A live "Starvation" alert while colonists were alive outranks whatever finished them.
    if state.derived.starving_colonists or sig.last_starving:
        return EngineeringFailure.STARVATION.value
    if state.derived.hostile_presence or sig.last_hostiles:
        return EngineeringFailure.COMBAT_FAILURE.value
    if state.derived.bleeding_count or sig.last_bleeding:
        return EngineeringFailure.MEDICAL.value
    if (
        state.derived.food_band.value == "CRITICAL"
        or state.derived.food_days < 1
        or sig.last_food_critical
    ):
        return EngineeringFailure.STARVATION.value
    if state.derived.temperature_emergency or sig.last_temp_emergency:
        return EngineeringFailure.TEMPERATURE.value
    return EngineeringFailure.COLONY_WIPE.value
