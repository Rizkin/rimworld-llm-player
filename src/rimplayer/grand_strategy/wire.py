"""Provider-facing Grand Strategy wire schema.

Internal domain remains GrandStrategyPlan. The cloud model returns this flatter
wire object; deterministic code converts it into the rich plan.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from pydantic import Field, field_validator

from rimplayer.cloud.strict_schema import make_provider_strict_schema, validate_provider_schema
from rimplayer.grand_strategy.cadence import grand_strategy_ticks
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
    GrandModel,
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
    reject_route_text,
    validate_phase_guidance,
)
from rimplayer.strategy.models import Doctrine, ObjectiveCategory

_CATEGORY_ALIASES = {
    "COMBAT": ObjectiveCategory.COMBAT_DEFENSE.value,
    "DEFENSE": ObjectiveCategory.COMBAT_DEFENSE.value,
    "COMBATDEFENSE": ObjectiveCategory.COMBAT_DEFENSE.value,
    "TECH": ObjectiveCategory.TECHNOLOGY.value,
    "SOCIAL": ObjectiveCategory.SOCIAL_RECRUITMENT.value,
    "RECRUITMENT": ObjectiveCategory.SOCIAL_RECRUITMENT.value,
    "SOCIALRECRUITMENT": ObjectiveCategory.SOCIAL_RECRUITMENT.value,
    "DLC": ObjectiveCategory.DLC_SPECIAL.value,
    "DLCSPECIAL": ObjectiveCategory.DLC_SPECIAL.value,
}


def _normalize_objective_category(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = value.strip().upper().replace(" ", "_").replace("-", "_")
    compact = text.replace("_", "")
    if text in {item.value for item in ObjectiveCategory}:
        return text
    if compact in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[compact]
    if text in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[text]
    return text


def _normalize_constraint_code(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = value.strip().upper().replace(" ", "_").replace("-", "_")
    allowed = {item.value for item in GrandConstraintCode}
    if text in allowed:
        return text
    return text


class GrandGoalWire(GrandModel):
    objective_id: str
    category: ObjectiveCategory
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    metric_name: str = Field(min_length=1)
    target_value: float
    horizon_day: float = Field(ge=0)

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, value: object) -> object:
        return _normalize_objective_category(value)


class GrandConstraintWire(GrandModel):
    code: GrandConstraintCode
    statement: str = Field(min_length=1)

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value: object) -> object:
        return _normalize_constraint_code(value)


class GrandRiskWire(GrandModel):
    risk_id: str
    title: str = Field(min_length=1)
    severity: str = Field(min_length=1)


class GrandPhaseWire(GrandModel):
    phase_index: int = Field(ge=1, le=24)
    start_day_offset: int = Field(ge=0)
    end_day_offset: int = Field(ge=1)
    focus: str = Field(min_length=1)


class GrandStrategyWirePlan(GrandModel):
    """Flat structured-output contract for OpenRouter / Azure."""

    strategic_thesis: str = Field(min_length=1)
    colony_identity_summary: str = Field(min_length=1)
    colony_identity_stage: str = Field(min_length=1)
    colony_population: int = Field(ge=0)
    personality: str = Field(min_length=1)

    survival: int = Field(ge=0, le=100)
    growth: int = Field(ge=0, le=100)
    research: int = Field(ge=0, le=100)
    defense: int = Field(ge=0, le=100)
    wealth: int = Field(ge=0, le=100)
    diplomacy: int = Field(ge=0, le=100)
    redundancy: int = Field(ge=0, le=100)

    goals: list[GrandGoalWire]
    hard_constraints: list[GrandConstraintWire]
    strategic_preferences: list[str]

    population_minimum: int = Field(ge=1, le=40)
    population_preferred: int = Field(ge=1, le=40)
    population_statement: str = Field(min_length=1)

    pawn_development_statement: str = Field(min_length=1)
    protect_roles: list[str] | None = None

    economy_statement: str = Field(min_length=1)
    food_reserve_days: float = Field(ge=0, le=120)
    resource_statement: str = Field(min_length=1)
    resource_watch: list[str]
    infrastructure_statement: str = Field(min_length=1)
    base_layout_statement: str = Field(min_length=1)
    research_statement: str = Field(min_length=1)
    research_priorities: list[str]
    defense_statement: str = Field(min_length=1)
    recruitment_statement: str = Field(min_length=1)
    recruitment_allowed: bool
    diplomacy_statement: str = Field(min_length=1)
    trade_statement: str = Field(min_length=1)
    wealth_statement: str = Field(min_length=1)
    wealth_tolerance: int = Field(ge=0, le=100)

    ideology_doctrine: str | None = None
    royalty_doctrine: str | None = None
    biotech_doctrine: str | None = None
    anomaly_doctrine: str | None = None

    risks: list[GrandRiskWire]
    assumptions: list[str]
    invalidation_conditions: list[str]
    phase_guidance: list[GrandPhaseWire]
    commander_brief: str = Field(min_length=1)

    analysis_evidence: list[str]
    analysis_conclusions: list[str]
    analysis_tradeoffs: list[str]
    analysis_assumptions: list[str]
    analysis_selected_doctrine: str = Field(min_length=1)
    analysis_rejected_alternatives: list[str]
    analysis_risks: list[str]

    @field_validator(
        "strategic_thesis",
        "colony_identity_summary",
        "colony_identity_stage",
        "personality",
        "population_statement",
        "pawn_development_statement",
        "economy_statement",
        "resource_statement",
        "infrastructure_statement",
        "base_layout_statement",
        "research_statement",
        "defense_statement",
        "recruitment_statement",
        "diplomacy_statement",
        "trade_statement",
        "wealth_statement",
        "commander_brief",
        "analysis_selected_doctrine",
        mode="before",
    )
    @classmethod
    def _no_routes(cls, value: object) -> object:
        if isinstance(value, str):
            return reject_route_text(value)
        return value


def grand_wire_provider_schema() -> dict[str, Any]:
    raw = GrandStrategyWirePlan.model_json_schema()
    strict = make_provider_strict_schema(raw)
    validate_provider_schema(strict)
    return strict


def wire_to_grand_plan(
    wire: GrandStrategyWirePlan,
    *,
    start_tick: int,
    grand_days: float,
    epoch_days: float,
    grand_strategy_id: str | None = None,
) -> GrandStrategyPlan:
    """Deterministic conversion from the cloud wire object to the domain plan."""
    goals = [
        GrandObjective(
            objective_id=item.objective_id,
            category=item.category,
            title=item.title,
            description=item.description,
            metric_name=item.metric_name,
            target_value=item.target_value,
            horizon_day=item.horizon_day,
        )
        for item in wire.goals
    ]
    constraints = [
        GrandConstraint(code=item.code, statement=item.statement)
        for item in wire.hard_constraints
    ]
    phases = [
        TwentyDayPhaseGuidance(
            phase_index=item.phase_index,
            start_day_offset=item.start_day_offset,
            end_day_offset=item.end_day_offset,
            focus=item.focus,
        )
        for item in wire.phase_guidance
    ]
    plan = GrandStrategyPlan(
        grand_strategy_id=grand_strategy_id or f"grand-{uuid4().hex[:12]}",
        start_tick=start_tick,
        target_end_tick=start_tick + grand_strategy_ticks(grand_days),
        personality=wire.personality,
        strategic_thesis=wire.strategic_thesis,
        colony_identity=ColonyStrategicIdentity(
            summary=wire.colony_identity_summary,
            stage=wire.colony_identity_stage,
            population=wire.colony_population,
        ),
        doctrine_vector=GrandDoctrineVector(
            survival=wire.survival,
            growth=wire.growth,
            research=wire.research,
            defense=wire.defense,
            wealth=wire.wealth,
            diplomacy=wire.diplomacy,
            redundancy=wire.redundancy,
        ),
        primary_goals=goals,
        hard_constraints=constraints,
        strategic_preferences=list(wire.strategic_preferences),
        population_doctrine=PopulationDoctrine(
            minimum=wire.population_minimum,
            preferred=wire.population_preferred,
            statement=wire.population_statement,
        ),
        pawn_development_doctrine=PawnDevelopmentDoctrine(
            statement=wire.pawn_development_statement,
            protect_roles=list(wire.protect_roles or []),
        ),
        economy_doctrine=EconomyDoctrine(
            statement=wire.economy_statement,
            food_reserve_days=wire.food_reserve_days,
        ),
        resource_doctrine=ResourceDoctrine(
            statement=wire.resource_statement,
            watch=list(wire.resource_watch),
        ),
        infrastructure_doctrine=InfrastructureDoctrine(statement=wire.infrastructure_statement),
        base_layout_doctrine=BaseLayoutDoctrine(statement=wire.base_layout_statement),
        research_doctrine=ResearchDoctrine(
            statement=wire.research_statement,
            priorities=list(wire.research_priorities),
        ),
        defense_doctrine=DefenseDoctrine(statement=wire.defense_statement),
        recruitment_doctrine=RecruitmentDoctrine(
            statement=wire.recruitment_statement,
            allowed=wire.recruitment_allowed,
        ),
        diplomacy_doctrine=DiplomacyDoctrine(statement=wire.diplomacy_statement),
        trade_doctrine=TradeDoctrine(statement=wire.trade_statement),
        ideology_doctrine=_doctrine(wire.ideology_doctrine),
        royalty_doctrine=_doctrine(wire.royalty_doctrine),
        biotech_doctrine=_doctrine(wire.biotech_doctrine),
        anomaly_doctrine=_doctrine(wire.anomaly_doctrine),
        wealth_doctrine=WealthDoctrine(
            statement=wire.wealth_statement,
            tolerance=wire.wealth_tolerance,
        ),
        strategic_risks=[
            GrandStrategicRisk(risk_id=item.risk_id, title=item.title, severity=item.severity)
            for item in wire.risks
        ],
        assumptions=[StrategicAssumption(statement=item) for item in wire.assumptions],
        invalidation_conditions=[
            GrandInvalidationCondition(code=f"inv-{index + 1}", statement=item)
            for index, item in enumerate(wire.invalidation_conditions)
        ],
        phase_guidance=phases,
        commander_brief=wire.commander_brief,
        analysis_summary=GrandAnalysisSummary(
            evidence=list(wire.analysis_evidence),
            conclusions=list(wire.analysis_conclusions),
            tradeoffs=list(wire.analysis_tradeoffs),
            assumptions=list(wire.analysis_assumptions),
            selected_doctrine=wire.analysis_selected_doctrine,
            rejected_alternatives=list(wire.analysis_rejected_alternatives),
            risks=list(wire.analysis_risks),
        ),
        status=GrandDoctrineStatus.ACTIVE,
        fallback=None,
    )
    validate_phase_guidance(plan, grand_days=grand_days, epoch_days=epoch_days)
    return plan


def plan_to_wire(plan: GrandStrategyPlan) -> GrandStrategyWirePlan:
    """Deterministic reverse mapping used by offline tests and schema dumps."""
    return GrandStrategyWirePlan(
        strategic_thesis=plan.strategic_thesis,
        colony_identity_summary=plan.colony_identity.summary,
        colony_identity_stage=plan.colony_identity.stage,
        colony_population=plan.colony_identity.population,
        personality=plan.personality,
        survival=plan.doctrine_vector.survival,
        growth=plan.doctrine_vector.growth,
        research=plan.doctrine_vector.research,
        defense=plan.doctrine_vector.defense,
        wealth=plan.doctrine_vector.wealth,
        diplomacy=plan.doctrine_vector.diplomacy,
        redundancy=plan.doctrine_vector.redundancy,
        goals=[
            GrandGoalWire(
                objective_id=item.objective_id,
                category=(
                    item.category
                    if isinstance(item.category, ObjectiveCategory)
                    else ObjectiveCategory(getattr(item.category, "value", item.category))
                ),
                title=item.title,
                description=item.description,
                metric_name=item.metric_name,
                target_value=item.target_value,
                horizon_day=item.horizon_day,
            )
            for item in plan.primary_goals
        ],
        hard_constraints=[
            GrandConstraintWire(
                code=(
                    item.code
                    if isinstance(item.code, GrandConstraintCode)
                    else GrandConstraintCode(getattr(item.code, "value", item.code))
                ),
                statement=item.statement,
            )
            for item in plan.hard_constraints
        ],
        strategic_preferences=list(plan.strategic_preferences),
        population_minimum=plan.population_doctrine.minimum,
        population_preferred=plan.population_doctrine.preferred,
        population_statement=plan.population_doctrine.statement,
        pawn_development_statement=plan.pawn_development_doctrine.statement,
        protect_roles=list(plan.pawn_development_doctrine.protect_roles) or None,
        economy_statement=plan.economy_doctrine.statement,
        food_reserve_days=plan.economy_doctrine.food_reserve_days,
        resource_statement=plan.resource_doctrine.statement,
        resource_watch=list(plan.resource_doctrine.watch),
        infrastructure_statement=plan.infrastructure_doctrine.statement,
        base_layout_statement=plan.base_layout_doctrine.statement,
        research_statement=plan.research_doctrine.statement,
        research_priorities=list(plan.research_doctrine.priorities),
        defense_statement=plan.defense_doctrine.statement,
        recruitment_statement=plan.recruitment_doctrine.statement,
        recruitment_allowed=plan.recruitment_doctrine.allowed,
        diplomacy_statement=plan.diplomacy_doctrine.statement,
        trade_statement=plan.trade_doctrine.statement,
        wealth_statement=plan.wealth_doctrine.statement,
        wealth_tolerance=plan.wealth_doctrine.tolerance,
        ideology_doctrine=_doctrine_text(plan.ideology_doctrine),
        royalty_doctrine=_doctrine_text(plan.royalty_doctrine),
        biotech_doctrine=_doctrine_text(plan.biotech_doctrine),
        anomaly_doctrine=_doctrine_text(plan.anomaly_doctrine),
        risks=[
            GrandRiskWire(risk_id=item.risk_id, title=item.title, severity=item.severity)
            for item in plan.strategic_risks
        ],
        assumptions=[item.statement for item in plan.assumptions],
        invalidation_conditions=[item.statement for item in plan.invalidation_conditions],
        phase_guidance=[
            GrandPhaseWire(
                phase_index=item.phase_index,
                start_day_offset=item.start_day_offset,
                end_day_offset=item.end_day_offset,
                focus=item.focus,
            )
            for item in plan.phase_guidance
        ],
        commander_brief=plan.commander_brief,
        analysis_evidence=list(plan.analysis_summary.evidence),
        analysis_conclusions=list(plan.analysis_summary.conclusions),
        analysis_tradeoffs=list(plan.analysis_summary.tradeoffs),
        analysis_assumptions=list(plan.analysis_summary.assumptions),
        analysis_selected_doctrine=plan.analysis_summary.selected_doctrine,
        analysis_rejected_alternatives=list(plan.analysis_summary.rejected_alternatives),
        analysis_risks=list(plan.analysis_summary.risks),
    )


def _doctrine_text(item: Doctrine | None) -> str | None:
    if item is None:
        return None
    lines = [item.title, *[f"- {bullet}" for bullet in item.bullets]]
    return "\n".join(lines)


def _doctrine(text: str | None) -> Doctrine | None:
    if text is None or not text.strip():
        return None
    lines = [line.strip("- ").strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    title = lines[0]
    bullets = lines[1:] or [title]
    return Doctrine(title=title, bullets=bullets)
