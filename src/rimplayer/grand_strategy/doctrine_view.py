"""Compact doctrine for the Commander, and the still-smaller brief for Needle."""

from __future__ import annotations

import json
from enum import StrEnum

from rimplayer.grand_strategy.cadence import phase_index_for_elapsed_day
from rimplayer.grand_strategy.models import (
    DefenseDoctrine,
    DiplomacyDoctrine,
    EconomyDoctrine,
    GrandConstraint,
    GrandConstraintCode,
    GrandInvalidationCondition,
    GrandModel,
    GrandObjective,
    GrandStrategicRisk,
    GrandStrategyPlan,
    PopulationDoctrine,
    RecruitmentDoctrine,
    ResearchDoctrine,
    TwentyDayPhaseGuidance,
)
from rimplayer.strategy.models import ConstraintCode, HardConstraint, StrategicEpochPlan

_COMMANDER_CODES = {
    GrandConstraintCode.MAX_POPULATION_UNTIL_FOOD: ConstraintCode.MAX_POPULATION_UNTIL_FOOD,
    GrandConstraintCode.NO_RECRUIT: ConstraintCode.NO_RECRUIT,
    GrandConstraintCode.NO_RISKY_COMBAT: ConstraintCode.NO_RISKY_COMBAT,
    GrandConstraintCode.NO_WEALTH_SPIKE: ConstraintCode.NO_WEALTH_SPIKE,
}

_DOSSIER_MARKERS = (
    "replacement_difficulty",
    "previous_grand_strategy",
    "strategic_history",
    "user_personality",
)


class StrategySource(StrEnum):
    COMMANDER = "COMMANDER"
    GUARDIAN_COUNCIL = "GUARDIAN_COUNCIL"


class CompactGrandDoctrine(GrandModel):
    """What the Commander may see. Not the original grand dossier."""

    grand_strategy_id: str
    strategic_thesis: str
    objectives: list[GrandObjective]
    hard_constraints: list[GrandConstraint]
    population_doctrine: PopulationDoctrine
    economy_doctrine: EconomyDoctrine
    research_doctrine: ResearchDoctrine
    defense_doctrine: DefenseDoctrine
    recruitment_doctrine: RecruitmentDoctrine
    diplomacy_doctrine: DiplomacyDoctrine
    current_phase: TwentyDayPhaseGuidance
    strategic_risks: list[GrandStrategicRisk]
    invalidation_conditions: list[GrandInvalidationCondition]
    commander_brief: str


class NeedleBrief(GrandModel):
    """Operational brief. The raw grand dossier is not a field on this model."""

    strategy_source: StrategySource = StrategySource.COMMANDER
    strategy_source_id: str = ""
    commander_epoch_id: str | None = None
    commander_brief: str
    objectives: list[str]
    hard_constraints: list[str]


def compact_doctrine(
    plan: GrandStrategyPlan,
    *,
    elapsed_day: int,
    grand_days: float,
    epoch_days: float,
) -> CompactGrandDoctrine:
    index = phase_index_for_elapsed_day(elapsed_day, grand_days, epoch_days)
    phase = next((item for item in plan.phase_guidance if item.phase_index == index), plan.phase_guidance[0])
    return CompactGrandDoctrine(
        grand_strategy_id=plan.grand_strategy_id,
        strategic_thesis=plan.strategic_thesis,
        objectives=list(plan.primary_goals),
        hard_constraints=list(plan.hard_constraints),
        population_doctrine=plan.population_doctrine,
        economy_doctrine=plan.economy_doctrine,
        research_doctrine=plan.research_doctrine,
        defense_doctrine=plan.defense_doctrine,
        recruitment_doctrine=plan.recruitment_doctrine,
        diplomacy_doctrine=plan.diplomacy_doctrine,
        current_phase=phase,
        strategic_risks=list(plan.strategic_risks),
        invalidation_conditions=list(plan.invalidation_conditions),
        commander_brief=plan.commander_brief,
    )


def bind_commander_plan(plan: StrategicEpochPlan, grand: GrandStrategyPlan) -> StrategicEpochPlan:
    """Copy grand hard constraints onto the commander plan. Do not rewrite the thesis."""
    statements = [item.statement for item in grand.hard_constraints]
    constraints = list(plan.hard_constraints)
    present = {item.code for item in constraints}
    for item in grand.hard_constraints:
        code = _COMMANDER_CODES.get(item.code)
        if code is None or code in present:
            continue
        constraints.append(HardConstraint(code=code, statement=item.statement))
        present.add(code)
    return plan.model_copy(
        update={
            "grand_strategy_id": grand.grand_strategy_id,
            "grand_hard_constraints": statements,
            "hard_constraints": constraints,
        }
    )


def needle_brief_from_commander(plan: StrategicEpochPlan) -> NeedleBrief:
    constraints = [item.statement for item in plan.hard_constraints]
    constraints.extend(text for text in plan.grand_hard_constraints if text not in constraints)
    return NeedleBrief(
        strategy_source=StrategySource.COMMANDER,
        strategy_source_id=plan.epoch_id,
        commander_epoch_id=plan.epoch_id,
        commander_brief=plan.needle_operating_brief,
        objectives=[item.title for item in plan.objectives],
        hard_constraints=constraints,
    )


def grand_dossier_leaked(payload: object) -> bool:
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    return any(marker in text for marker in _DOSSIER_MARKERS)
