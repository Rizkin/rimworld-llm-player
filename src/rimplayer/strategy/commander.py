"""Commander plan checks and the conservative fallback. This module does not call RIMAPI."""

from __future__ import annotations

from rimplayer.strategy.models import (
    ConstraintCode,
    Doctrine,
    HardConstraint,
    ObjectiveCategory,
    ObjectiveStatus,
    PersonalityPreset,
    PolicyVector,
    StrategicEpochPlan,
    StrategicObjective,
    SuccessMetric,
)
from rimplayer.strategy.profiles import food_reserve_target_days, preset_profile

COMMANDER_MODEL = "~deepseek/deepseek-flash-latest"
FALLBACK_NAME = "CONSERVATIVE_CONTINUITY"


def validate_epoch_plan(plan: StrategicEpochPlan) -> list[str]:
    """Return problems. An empty list means the plan is usable."""
    problems: list[str] = []
    if not plan.commander_model.strip():
        problems.append("commander model is required")
    ids = [item.objective_id for item in plan.objectives]
    if len(ids) != len(set(ids)):
        problems.append("objective ids must be unique")
    return problems


def conservative_continuity(
    *,
    start_day: float,
    epoch_length_days: float,
    epoch_id: str,
    previous: StrategicEpochPlan | None = None,
) -> StrategicEpochPlan:
    """Used when the Commander provider is unavailable. Keeps food, medicine, and shelter first."""
    profile = preset_profile(PersonalityPreset.SURVIVALIST, epoch_length_days=epoch_length_days)
    vector: PolicyVector = previous.policy_vector if previous is not None else profile.vector
    food_target = food_reserve_target_days(vector)
    end_day = start_day + epoch_length_days
    food = _objective(
        "surv-food",
        ObjectiveCategory.SURVIVAL,
        "Food buffer",
        f"Reach {food_target} food days and hold it.",
        1,
        "food_days",
        food_target,
        "days",
        start_day,
        end_day,
    )
    medicine = _objective(
        "surv-med",
        ObjectiveCategory.SURVIVAL,
        "Medicine buffer",
        "Keep industrial medicine above a two-tending reserve.",
        2,
        "medicine_reserve",
        2,
        "tendings",
        start_day,
        end_day,
    )
    shelter = _objective(
        "surv-shelter",
        ObjectiveCategory.INFRASTRUCTURE,
        "Shelter",
        "Keep a roofed bedroom for every colonist.",
        3,
        "beds",
        1,
        "per colonist",
        start_day,
        end_day,
    )
    return StrategicEpochPlan(
        epoch_id=epoch_id,
        start_day=start_day,
        target_end_day=end_day,
        personality_name=previous.personality_name if previous is not None else profile.name,
        policy_vector=vector,
        objectives=[food, medicine, shelter],
        hard_constraints=[
            HardConstraint(
                code=ConstraintCode.NO_RECRUIT,
                statement="Freeze recruitment while the Commander is unavailable.",
            ),
            HardConstraint(
                code=ConstraintCode.MAX_POPULATION_UNTIL_FOOD,
                statement=f"Do not grow population until food_days >= {food_target}.",
                max_population=previous_population_cap(previous),
                min_food_days=food_target,
            ),
        ],
        soft_preferences=["Delay research expansion.", "Prefer repair over new wealth."],
        combat_doctrine=Doctrine(title="Defensive", bullets=["Hold. Do not pursue."]),
        recruitment_doctrine=Doctrine(title="Frozen", bullets=["No new colonists this epoch."]),
        wealth_doctrine=Doctrine(title="Conservative", bullets=["Do not stockpile wealth."]),
        research_doctrine=Doctrine(title="Hold", bullets=["Finish only research already started."]),
        economy_doctrine=Doctrine(title="Food first", bullets=["Meals and medicine before trade goods."]),
        dlc_doctrine=Doctrine(title="Paused", bullets=["Do not open a new DLC project."]),
        success_metrics=[food.success_metric, medicine.success_metric, shelter.success_metric],
        early_review_triggers=["COLONIST_DEATH", "FOOD_COLLAPSE"],
        needle_operating_brief=(
            "Commander unavailable. Keep the previous hard constraints, freeze expansion, "
            "and spend labor on food, medicine, and shelter."
        ),
        short_rationale="COMMANDER_UNAVAILABLE. Conservative continuity is active until the provider returns.",
        commander_model=COMMANDER_MODEL,
        fallback=FALLBACK_NAME,
    )


def previous_population_cap(previous: StrategicEpochPlan | None) -> int:
    if previous is None:
        return 6
    for rule in previous.hard_constraints:
        if rule.max_population is not None:
            return rule.max_population
    return 6


def _objective(
    objective_id: str,
    category: ObjectiveCategory,
    title: str,
    description: str,
    priority: int,
    metric: str,
    target: float,
    unit: str,
    start_day: float,
    end_day: float,
) -> StrategicObjective:
    return StrategicObjective(
        objective_id=objective_id,
        category=category,
        title=title,
        description=description,
        priority=priority,
        status=ObjectiveStatus.ACTIVE,
        success_metric=SuccessMetric(name=metric, target_value=target, unit=unit),
        target_day=end_day,
        created_day=start_day,
    )
