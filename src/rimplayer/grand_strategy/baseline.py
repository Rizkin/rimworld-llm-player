"""Deterministic day-0 doctrine. This module does not call RIMAPI or emit actions."""

from __future__ import annotations

from uuid import uuid4

from rimplayer.grand_strategy.cadence import grand_strategy_ticks, phase_windows
from rimplayer.grand_strategy.models import (
    BaseLayoutDoctrine,
    ColonyStrategicIdentity,
    DefenseDoctrine,
    DiplomacyDoctrine,
    EconomyDoctrine,
    GrandAnalysisSummary,
    GrandConstraint,
    GrandConstraintCode,
    GrandDoctrineStatus,
    GrandDoctrineVector,
    GrandInvalidationCondition,
    GrandObjective,
    GrandStrategicRisk,
    GrandStrategyPlan,
    InfrastructureDoctrine,
    PawnDevelopmentDoctrine,
    PopulationDoctrine,
    RecruitmentDoctrine,
    ResearchDoctrine,
    ResourceDoctrine,
    StrategicAssumption,
    TradeDoctrine,
    TwentyDayPhaseGuidance,
    WealthDoctrine,
    validate_phase_guidance,
)
from rimplayer.strategy.models import Doctrine, ObjectiveCategory, StrategyProfile

BASELINE_GRAND_DOCTRINE = "BASELINE_GRAND_DOCTRINE"

_PHASE_FOCUS = (
    "stabilize food and medicine",
    "expand productive capacity",
    "accelerate research",
    "upgrade defenses",
    "grow population only inside doctrine",
    "consolidate and prepare the next cycle",
)


def baseline_grand_doctrine(
    *,
    profile: StrategyProfile,
    start_tick: int,
    colony_day: float,
    population: int,
    food_days: float,
    grand_days: float,
    epoch_days: float,
    grand_strategy_id: str | None = None,
) -> GrandStrategyPlan:
    """Survival-first doctrine from the user personality and the current colony."""
    vector = profile.vector
    end_tick = start_tick + grand_strategy_ticks(grand_days)
    people = max(1, population)
    food_target = max(4.0, min(15.0, 3.0 + vector.survival_priority / 10.0))
    cycle_id = grand_strategy_id or f"grand-{uuid4().hex[:12]}"
    goals = [
        _goal(
            "g-food",
            ObjectiveCategory.SURVIVAL,
            "Food reserve",
            "Hold a multi-day food reserve.",
            "food_days",
            food_target,
            grand_days,
        ),
        _goal(
            "g-med",
            ObjectiveCategory.SURVIVAL,
            "Medicine reserve",
            "Keep a medicine reserve for injuries.",
            "medicine",
            5,
            grand_days,
        ),
        _goal(
            "g-shelter",
            ObjectiveCategory.INFRASTRUCTURE,
            "Shelter",
            "Keep beds for the living population.",
            "beds",
            float(people),
            grand_days,
        ),
        _goal(
            "g-defense",
            ObjectiveCategory.COMBAT_DEFENSE,
            "Defensible home",
            "Keep a fallback the colony can hold.",
            "defense",
            1,
            grand_days,
        ),
    ]
    constraints = [
        GrandConstraint(
            code=GrandConstraintCode.MAX_POPULATION_UNTIL_FOOD,
            statement=f"Do not grow past {people} until food days stay at or above {food_target:.0f}.",
        ),
        GrandConstraint(
            code=GrandConstraintCode.PRESERVE_SPECIALISTS,
            statement="Do not spend the only doctor, cook, or researcher on optional risk.",
        ),
    ]
    if vector.recruitment_appetite < 50:
        constraints.append(
            GrandConstraint(
                code=GrandConstraintCode.NO_RECRUIT,
                statement="Do not recruit until food and beds can absorb another colonist.",
            )
        )
    phases = [
        TwentyDayPhaseGuidance(
            phase_index=index,
            start_day_offset=start,
            end_day_offset=end,
            focus=_PHASE_FOCUS[(index - 1) % len(_PHASE_FOCUS)],
        )
        for index, start, end in phase_windows(grand_days, epoch_days)
    ]
    optional = Doctrine(title="DLC", bullets=["Follow the user personality. Do not invent a DLC path."])
    plan = GrandStrategyPlan(
        grand_strategy_id=cycle_id,
        start_tick=start_tick,
        target_end_tick=end_tick,
        personality=profile.preset.value,
        strategic_thesis=f"{profile.preset.value} baseline: survive first, then follow the personality.",
        colony_identity=ColonyStrategicIdentity(
            summary=f"Population {people} on day {colony_day:.0f} with {food_days:.1f} food days.",
            stage="baseline",
            population=people,
        ),
        doctrine_vector=GrandDoctrineVector(
            survival=vector.survival_priority,
            growth=vector.expansion_appetite,
            research=vector.research_ambition,
            defense=vector.defense_investment,
            wealth=vector.wealth_tolerance,
            diplomacy=vector.trade_appetite,
            redundancy=vector.redundancy_preference,
        ),
        primary_goals=goals,
        hard_constraints=constraints,
        strategic_preferences=[profile.doctrine.bullets[0]],
        population_doctrine=PopulationDoctrine(
            minimum=1,
            preferred=min(40, max(people, people + (1 if vector.expansion_appetite >= 70 else 0))),
            statement="Grow only when food and shelter can carry the new colonist.",
        ),
        pawn_development_doctrine=PawnDevelopmentDoctrine(
            statement="Train replacements for scarce medical, cooking, and research skill.",
            protect_roles=["doctor", "cook"],
        ),
        economy_doctrine=EconomyDoctrine(
            statement="Food and medicine reserves outrank wealth and expansion.",
            food_reserve_days=food_target,
        ),
        resource_doctrine=ResourceDoctrine(
            statement="Watch food, medicine, steel, and components before luxury goods.",
            watch=["food", "medicine", "steel", "components"],
        ),
        infrastructure_doctrine=InfrastructureDoctrine(statement="Finish shelter and production before new wings."),
        base_layout_doctrine=BaseLayoutDoctrine(statement="Keep the hospital, kitchen, and bedrooms close."),
        research_doctrine=ResearchDoctrine(
            statement="Research power, food, and medicine before optional branches.",
            priorities=["power", "food", "medicine"],
        ),
        defense_doctrine=DefenseDoctrine(
            statement="Hold a fallback position. Do not chase unless the personality allows it."
        ),
        recruitment_doctrine=RecruitmentDoctrine(
            statement="Recruit only inside the food and bed constraints.",
            allowed=vector.recruitment_appetite >= 50,
        ),
        diplomacy_doctrine=DiplomacyDoctrine(statement="Keep existing goodwill. Do not start wars for loot."),
        trade_doctrine=TradeDoctrine(statement="Trade surplus food or textiles only after reserves are safe."),
        ideology_doctrine=optional if profile.plan_ideology else None,
        royalty_doctrine=optional if profile.plan_royalty else None,
        biotech_doctrine=optional if profile.plan_biotech else None,
        anomaly_doctrine=optional if profile.plan_anomaly else None,
        wealth_doctrine=WealthDoctrine(
            statement="Avoid a wealth spike that the defenses cannot cover.",
            tolerance=vector.wealth_tolerance,
        ),
        strategic_risks=[
            GrandStrategicRisk(risk_id="food", title="Food buffer can fail before the next cycle", severity="high"),
        ],
        assumptions=[
            StrategicAssumption(statement="The map, population identity, and personality stay stable for this cycle."),
        ],
        invalidation_conditions=[
            GrandInvalidationCondition(
                code="PERSONALITY_CHANGE",
                statement="A personality change requires a new doctrine.",
            ),
            GrandInvalidationCondition(
                code="NEAR_DESTRUCTION",
                statement="Near destruction requires a new doctrine.",
            ),
        ],
        phase_guidance=phases,
        commander_brief=(
            f"Grand baseline for {profile.preset.value}. Hold food near {food_target:.0f} days. "
            "Obey the hard constraints. Choose epoch tactics inside that doctrine."
        ),
        analysis_summary=GrandAnalysisSummary(
            evidence=[f"Population {people}.", f"Food days {food_days:.1f}.", f"Personality {profile.preset.value}."],
            conclusions=["Survival and redundancy come before expansion."],
            tradeoffs=["Growth waits on food and beds."],
            assumptions=["The observed snapshot is the colony being planned."],
            selected_doctrine=BASELINE_GRAND_DOCTRINE,
            rejected_alternatives=["Unbounded recruitment.", "Wealth-first expansion."],
            risks=["A thin food buffer invalidates growth."],
        ),
        status=GrandDoctrineStatus.ACTIVE,
        fallback=BASELINE_GRAND_DOCTRINE,
    )
    validate_phase_guidance(plan, grand_days=grand_days, epoch_days=epoch_days)
    return plan


def _goal(
    objective_id: str,
    category: ObjectiveCategory,
    title: str,
    description: str,
    metric_name: str,
    target_value: float,
    horizon_day: float,
) -> GrandObjective:
    return GrandObjective(
        objective_id=objective_id,
        category=category,
        title=title,
        description=description,
        metric_name=metric_name,
        target_value=target_value,
        horizon_day=horizon_day,
    )
