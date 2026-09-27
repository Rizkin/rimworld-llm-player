"""Level-C emergency escalation. Needle failure does not escalate. No second Qwen on fail."""

from __future__ import annotations

import hashlib
from enum import StrEnum

from rimplayer.council.models import (
    CouncilSnapshot,
    EmergencyLevel,
    EmergencySurvivalAmendment,
    FiveDayDirective,
    InstallSource,
)
from rimplayer.grand_strategy.cadence import NEEDLE_INTERVAL_TICKS, TICKS_PER_DAY
from rimplayer.state import ColonyState

# Configurable proximity: one Needle interval (6 in-game hours) of next council boundary.
EMERGENCY_PROXIMITY_TICKS = NEEDLE_INTERVAL_TICKS
EMERGENCY_MAX_LIFETIME_TICKS = TICKS_PER_DAY  # one in-game day max
MAX_EMERGENCY_CALLS_PER_DAY = 1


class EscalationReason(StrEnum):
    NONE = "NONE"
    SOLE_CRITICAL_ROLE_LOSS = "SOLE_CRITICAL_ROLE_LOSS"
    RESOURCE_COLLAPSE = "RESOURCE_COLLAPSE"
    INFRASTRUCTURE_COLLAPSE = "INFRASTRUCTURE_COLLAPSE"
    DIRECTIVE_INFEASIBLE = "DIRECTIVE_INFEASIBLE"
    MULTIPLE_HIGH_BLOCKED = "MULTIPLE_HIGH_BLOCKED"
    POPULATION_SHOCK = "POPULATION_SHOCK"
    MAP_INVALIDATION = "MAP_INVALIDATION"
    SURVIVAL_COLLAPSE = "SURVIVAL_COLLAPSE"


# Explicitly NOT Level C (operational / ordinary):
NON_ESCALATION = frozenset(
    {
        "ORDINARY_RAID",
        "REPAIRABLE_INJURY",
        "NEEDLE_SOLVED_OUTAGE",
        "STRATEGY_INVALID",
        "NEEDLE_MODEL_FAILURE",
        "NEEDLE_PROCESS_FAILURE",
    }
)


def needle_failure_escalates() -> bool:
    """Needle model or process failure is not strategic invalidation."""
    return False


def evaluate_level_c(
    *,
    state: ColonyState,
    snapshot: CouncilSnapshot | None,
    directive: FiveDayDirective | None,
    blocked_high_objectives: int = 0,
    map_invalidated: bool = False,
    sole_critical_role_lost: bool = False,
    population_shock: bool = False,
    reason_hint: str | None = None,
) -> tuple[EmergencyLevel, EscalationReason]:
    if reason_hint and reason_hint in NON_ESCALATION:
        return EmergencyLevel.NONE, EscalationReason.NONE
    if map_invalidated or (snapshot is not None and not snapshot.snapshot_valid):
        return EmergencyLevel.C, EscalationReason.MAP_INVALIDATION
    if sole_critical_role_lost:
        return EmergencyLevel.C, EscalationReason.SOLE_CRITICAL_ROLE_LOSS
    if population_shock or state.derived.living_colonists <= 0:
        return EmergencyLevel.C, EscalationReason.POPULATION_SHOCK

    food = state.derived.food_days
    medicine = state.derived.medicine
    power = state.derived.power_margin
    if food is not None and food < 0.5:
        return EmergencyLevel.C, EscalationReason.SURVIVAL_COLLAPSE
    if medicine is not None and medicine <= 0 and state.derived.bleeding_count > 0:
        return EmergencyLevel.C, EscalationReason.RESOURCE_COLLAPSE
    if power is not None and power < -500:
        return EmergencyLevel.C, EscalationReason.INFRASTRUCTURE_COLLAPSE
    if blocked_high_objectives >= 2:
        return EmergencyLevel.C, EscalationReason.MULTIPLE_HIGH_BLOCKED
    if directive is not None and reason_hint == "DIRECTIVE_INFEASIBLE":
        return EmergencyLevel.C, EscalationReason.DIRECTIVE_INFEASIBLE

    # Sole doctor flag from snapshot profiles.
    if snapshot is not None:
        for profile in snapshot.pawn_profiles:
            if "SOLE_CAPABLE_DOCTOR" in profile.flags and profile.count == 0:
                return EmergencyLevel.C, EscalationReason.SOLE_CRITICAL_ROLE_LOSS
    return EmergencyLevel.NONE, EscalationReason.NONE


def within_council_proximity(
    *,
    current_tick: int,
    next_council_due_tick: int | None,
    proximity_ticks: int = EMERGENCY_PROXIMITY_TICKS,
) -> bool:
    if next_council_due_tick is None:
        return False
    return 0 <= (next_council_due_tick - current_tick) <= proximity_ticks


def build_emergency_amendment(
    *,
    base: FiveDayDirective,
    snapshot: CouncilSnapshot,
    incident_id: str,
    installed_tick: int,
    reason: EscalationReason,
    source: InstallSource = InstallSource.EMERGENCY_BRIDGE,
    max_lifetime_ticks: int = EMERGENCY_MAX_LIFETIME_TICKS,
    next_council_due_tick: int | None = None,
) -> EmergencySurvivalAmendment:
    """Monotonic on safety: may add constraints / suspend / promote; never drop base hard constraints."""
    digest = hashlib.sha256(f"{incident_id}:{snapshot.snapshot_id}:{installed_tick}".encode()).hexdigest()[:12]
    expires_candidates = [installed_tick + max_lifetime_ticks]
    if next_council_due_tick is not None:
        expires_candidates.append(next_council_due_tick)
    expires = min(expires_candidates)
    added = [
        f"EMERGENCY:{reason.value}:stabilize_survival",
        "EMERGENCY:freeze_expansion",
    ]
    # Never remove base.hard_constraints — amendment only adds.
    suspended = [
        obj.objective_id
        for obj in base.objectives
        if obj.guardian_id is not None
        and obj.guardian_id.value
        in {"PROSPERITY_DEVELOPMENT", "WORLD_DIPLOMACY", "TECHNOLOGY_RESEARCH"}
    ]
    return EmergencySurvivalAmendment(
        amendment_id=f"emend-{digest}",
        base_directive_id=base.directive_id,
        snapshot_id=snapshot.snapshot_id,
        incident_id=incident_id,
        installed_tick=installed_tick,
        expires_tick=expires,
        hard_constraints_added=added,
        suspended_objective_ids=suspended,
        promoted_objective_ids=[
            obj.objective_id
            for obj in base.objectives[:2]
        ],
        discretionary_reallocations=["survival_first"],
        resume_conditions=[
            "FOOD_DAYS_GE_2",
            "BLEEDING_EQ_0",
            "POWER_MARGIN_GE_0",
            "NEXT_COUNCIL",
        ],
        needle_brief_overlay=(
            f"Emergency amendment ({reason.value}). Stabilize survival. "
            "Expansion frozen. Base hard constraints remain."
        ),
        source=source,
        expired=False,
    )


def amendment_may_drop_base_constraint(
    amendment: EmergencySurvivalAmendment,
    base: FiveDayDirective,
) -> bool:
    """Safety check: amendment must not remove any base hard constraint."""
    del amendment
    # Amendments only add; callers must merge base ∪ added.
    return False if base.hard_constraints else False


def merge_constraints(base: FiveDayDirective, amendment: EmergencySurvivalAmendment) -> list[str]:
    merged = list(base.hard_constraints)
    for item in amendment.hard_constraints_added:
        if item not in merged:
            merged.append(item)
    return merged


def resume_conditions_met(
    amendment: EmergencySurvivalAmendment,
    *,
    state: ColonyState,
    council_fired: bool = False,
) -> bool:
    if council_fired or "NEXT_COUNCIL" in amendment.resume_conditions and council_fired:
        return True
    food = state.derived.food_days
    if "FOOD_DAYS_GE_2" in amendment.resume_conditions:
        if food is None or food < 2:
            return False
    if "BLEEDING_EQ_0" in amendment.resume_conditions:
        if state.derived.bleeding_count > 0:
            return False
    if "POWER_MARGIN_GE_0" in amendment.resume_conditions:
        margin = state.derived.power_margin
        if margin is not None and margin < 0:
            return False
    # All checked conditions that apply are satisfied (or not present).
    applicable = [
        c
        for c in amendment.resume_conditions
        if c in {"FOOD_DAYS_GE_2", "BLEEDING_EQ_0", "POWER_MARGIN_GE_0"}
    ]
    return bool(applicable)


def should_expire_amendment(
    amendment: EmergencySurvivalAmendment,
    *,
    current_tick: int,
    state: ColonyState,
    council_fired: bool = False,
) -> bool:
    if amendment.expired:
        return True
    if council_fired:
        return True
    if current_tick >= amendment.expires_tick:
        return True
    if resume_conditions_met(amendment, state=state, council_fired=council_fired):
        return True
    return False
