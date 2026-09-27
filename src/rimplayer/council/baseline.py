"""Baseline survival directive when the provider call fails validation."""

from __future__ import annotations

import hashlib

from rimplayer.council.catalog import ObjectiveKind
from rimplayer.council.models import (
    DirectiveObjective,
    FiveDayDirective,
    GuardianId,
    InstallSource,
)
from rimplayer.grand_strategy.cadence import COUNCIL_DAYS, COUNCIL_INTERVAL_TICKS


def baseline_survival_directive(
    *,
    snapshot_id: str,
    start_tick: int,
    hard_constraints: list[str] | None = None,
) -> FiveDayDirective:
    end_tick = start_tick + COUNCIL_INTERVAL_TICKS
    digest = hashlib.sha256(f"baseline:{snapshot_id}:{start_tick}".encode()).hexdigest()[:12]
    constraints = list(hard_constraints or [])
    if not any("food" in item.lower() for item in constraints):
        constraints.append("Prioritize food buffer before expansion")
    if not any("recruit" in item.lower() for item in constraints):
        constraints.append("Freeze recruitment while council baseline is active")
    return FiveDayDirective(
        directive_id=f"baseline-{digest}",
        snapshot_id=snapshot_id,
        window_start_tick=start_tick,
        window_end_tick=end_tick,
        window_days=COUNCIL_DAYS,
        objectives=[
            DirectiveObjective(
                objective_id=ObjectiveKind.BASELINE_FOOD.value,
                title="Food buffer",
                description="Hold a multi-day food reserve.",
                guardian_id=GuardianId.FOOD_AGRICULTURE,
                priority=1,
                metric_name="food_days",
                target_value=5.0,
            ),
            DirectiveObjective(
                objective_id=ObjectiveKind.BASELINE_MED.value,
                title="Medicine buffer",
                description="Keep medicine available for tending.",
                guardian_id=GuardianId.MEDICAL_HEALTH,
                priority=2,
                metric_name="medicine_reserve",
                target_value=2.0,
            ),
            DirectiveObjective(
                objective_id=ObjectiveKind.BASELINE_SHELTER.value,
                title="Shelter",
                description="Keep roofed beds for living colonists.",
                guardian_id=GuardianId.ENVIRONMENT_SHELTER,
                priority=3,
                metric_name="beds",
                target_value=1.0,
            ),
        ],
        needle_operating_brief=(
            "Council provider unavailable. Keep food, medicine, and shelter first. "
            "Freeze expansion. P0/P1 reflexes remain above this brief."
        ),
        hard_constraints=constraints,
        allocations=[],
        invalidation_conditions=["COLONIST_DEATH", "FOOD_COLLAPSE", "HOSTILE_BREACH"],
        install_source=InstallSource.BASELINE_SURVIVAL,
    )


def extend_previous_directive(
    previous: FiveDayDirective,
    *,
    start_tick: int,
) -> FiveDayDirective:
    """At most one extra council interval of the previous safe directive."""
    return previous.model_copy(
        update={
            "window_start_tick": start_tick,
            "window_end_tick": start_tick + COUNCIL_INTERVAL_TICKS,
            "install_source": InstallSource.EXTEND_PREVIOUS,
            "extended_from_directive_id": previous.directive_id,
        }
    )
