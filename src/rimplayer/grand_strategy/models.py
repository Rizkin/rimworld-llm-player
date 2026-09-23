"""Strict grand-strategy plans. These never contain RIMAPI routes or ActionIntents."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rimplayer.grand_strategy.cadence import phase_count
from rimplayer.strategy.models import Doctrine, ObjectiveCategory

_ROUTE_MARKERS = ("/api/", "actionintent", "actionexecutor", "set_draft", "set_work_priority")
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


class GrandModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GrandDoctrineStatus(StrEnum):
    ACTIVE = "ACTIVE"
    AT_RISK = "AT_RISK"
    INVALIDATED = "INVALIDATED"
    DEGRADED = "DEGRADED"
    SUPERSEDED = "SUPERSEDED"
    CLOSED = "CLOSED"


class GrandObjectiveOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    INVALIDATED = "INVALIDATED"
    ABANDONED = "ABANDONED"


class GrandConstraintCode(StrEnum):
    MAX_POPULATION_UNTIL_FOOD = "MAX_POPULATION_UNTIL_FOOD"
    NO_RECRUIT = "NO_RECRUIT"
    NO_RISKY_COMBAT = "NO_RISKY_COMBAT"
    NO_WEALTH_SPIKE = "NO_WEALTH_SPIKE"
    PRESERVE_SPECIALISTS = "PRESERVE_SPECIALISTS"


class GrandPhase(StrEnum):
    UNINITIALIZED = "UNINITIALIZED"
    INITIAL_REVIEW_REQUIRED = "INITIAL_REVIEW_REQUIRED"
    ACTIVE = "ACTIVE"
    BOUNDARY_DUE = "BOUNDARY_DUE"
    REVIEWING = "REVIEWING"
    DEGRADED = "DEGRADED"


def reject_route_text(value: str) -> str:
    lowered = value.lower()
    if any(marker in lowered for marker in _ROUTE_MARKERS):
        raise ValueError("grand doctrine cannot name a RIMAPI route or an action intent")
    return value


def _strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_strings(item))
    return found


class ColonyStrategicIdentity(GrandModel):
    summary: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    population: int = Field(ge=0)


class GrandDoctrineVector(GrandModel):
    survival: int = Field(ge=0, le=100)
    growth: int = Field(ge=0, le=100)
    research: int = Field(ge=0, le=100)
    defense: int = Field(ge=0, le=100)
    wealth: int = Field(ge=0, le=100)
    diplomacy: int = Field(ge=0, le=100)
    redundancy: int = Field(ge=0, le=100)


class GrandObjective(GrandModel):
    objective_id: str
    category: ObjectiveCategory
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    metric_name: str = Field(min_length=1)
    target_value: float
    horizon_day: float = Field(ge=0)

    @field_validator("objective_id")
    @classmethod
    def _objective_id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("objective_id has an invalid shape")
        return value


class GrandConstraint(GrandModel):
    code: GrandConstraintCode
    statement: str = Field(min_length=1)


class PopulationDoctrine(GrandModel):
    minimum: int = Field(ge=1, le=40)
    preferred: int = Field(ge=1, le=40)
    statement: str = Field(min_length=1)


class PawnDevelopmentDoctrine(GrandModel):
    statement: str = Field(min_length=1)
    protect_roles: list[str] = Field(default_factory=list)


class EconomyDoctrine(GrandModel):
    statement: str = Field(min_length=1)
    food_reserve_days: float = Field(ge=0, le=120)


class ResourceDoctrine(GrandModel):
    statement: str = Field(min_length=1)
    watch: list[str] = Field(default_factory=list)


class InfrastructureDoctrine(GrandModel):
    statement: str = Field(min_length=1)


class BaseLayoutDoctrine(GrandModel):
    statement: str = Field(min_length=1)


class ResearchDoctrine(GrandModel):
    statement: str = Field(min_length=1)
    priorities: list[str] = Field(default_factory=list)


class DefenseDoctrine(GrandModel):
    statement: str = Field(min_length=1)


class RecruitmentDoctrine(GrandModel):
    statement: str = Field(min_length=1)
    allowed: bool


class DiplomacyDoctrine(GrandModel):
    statement: str = Field(min_length=1)


class TradeDoctrine(GrandModel):
    statement: str = Field(min_length=1)


class WealthDoctrine(GrandModel):
    statement: str = Field(min_length=1)
    tolerance: int = Field(ge=0, le=100)


class GrandStrategicRisk(GrandModel):
    risk_id: str
    title: str = Field(min_length=1)
    severity: str = Field(min_length=1)


class StrategicAssumption(GrandModel):
    statement: str = Field(min_length=1)


class GrandInvalidationCondition(GrandModel):
    code: str = Field(min_length=1)
    statement: str = Field(min_length=1)


class TwentyDayPhaseGuidance(GrandModel):
    phase_index: int = Field(ge=1, le=24)
    start_day_offset: int = Field(ge=0)
    end_day_offset: int = Field(ge=1)
    focus: str = Field(min_length=1)

    @model_validator(mode="after")
    def _span(self) -> TwentyDayPhaseGuidance:
        if self.end_day_offset <= self.start_day_offset:
            raise ValueError("phase end must be after phase start")
        return self


class GrandAnalysisSummary(GrandModel):
    evidence: list[str] = Field(min_length=1)
    conclusions: list[str] = Field(min_length=1)
    tradeoffs: list[str] = Field(min_length=1)
    assumptions: list[str] = Field(min_length=1)
    selected_doctrine: str = Field(min_length=1)
    rejected_alternatives: list[str] = Field(min_length=1)
    risks: list[str] = Field(min_length=1)


class GrandStrategyPlan(GrandModel):
    grand_strategy_id: str
    start_tick: int = Field(ge=0)
    target_end_tick: int = Field(ge=1)
    personality: str = Field(min_length=1)
    strategic_thesis: str = Field(min_length=1)
    colony_identity: ColonyStrategicIdentity
    doctrine_vector: GrandDoctrineVector
    primary_goals: list[GrandObjective]
    hard_constraints: list[GrandConstraint]
    strategic_preferences: list[str]
    population_doctrine: PopulationDoctrine
    pawn_development_doctrine: PawnDevelopmentDoctrine
    economy_doctrine: EconomyDoctrine
    resource_doctrine: ResourceDoctrine
    infrastructure_doctrine: InfrastructureDoctrine
    base_layout_doctrine: BaseLayoutDoctrine
    research_doctrine: ResearchDoctrine
    defense_doctrine: DefenseDoctrine
    recruitment_doctrine: RecruitmentDoctrine
    diplomacy_doctrine: DiplomacyDoctrine
    trade_doctrine: TradeDoctrine
    ideology_doctrine: Doctrine | None = None
    royalty_doctrine: Doctrine | None = None
    biotech_doctrine: Doctrine | None = None
    anomaly_doctrine: Doctrine | None = None
    wealth_doctrine: WealthDoctrine
    strategic_risks: list[GrandStrategicRisk]
    assumptions: list[StrategicAssumption]
    invalidation_conditions: list[GrandInvalidationCondition]
    phase_guidance: list[TwentyDayPhaseGuidance] = Field(min_length=1)
    commander_brief: str = Field(min_length=1)
    analysis_summary: GrandAnalysisSummary
    status: GrandDoctrineStatus = GrandDoctrineStatus.ACTIVE
    fallback: str | None = None

    @field_validator("grand_strategy_id")
    @classmethod
    def _cycle_id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("grand_strategy_id has an invalid shape")
        return value

    @model_validator(mode="after")
    def _shape(self) -> GrandStrategyPlan:
        count = len(self.primary_goals)
        if count < 4 or count > 10:
            raise ValueError("a grand plan needs 4 to 10 objectives")
        if self.target_end_tick <= self.start_tick:
            raise ValueError("target_end_tick must be after start_tick")
        ids = [item.objective_id for item in self.primary_goals]
        if len(ids) != len(set(ids)):
            raise ValueError("grand objective ids must be unique")
        indexes = [item.phase_index for item in self.phase_guidance]
        if indexes != list(range(1, len(indexes) + 1)):
            raise ValueError("phase guidance must be contiguous from 1")
        for text in _strings(self.model_dump(mode="python")):
            reject_route_text(text)
        return self


def validate_phase_guidance(plan: GrandStrategyPlan, *, grand_days: float, epoch_days: float) -> None:
    expected = phase_count(grand_days, epoch_days)
    if len(plan.phase_guidance) != expected:
        raise ValueError(f"phase guidance must contain {expected} phases")
    last = plan.phase_guidance[-1]
    if last.end_day_offset != grand_days:
        raise ValueError("the last phase must end on the grand cadence day")
    for index, phase in enumerate(plan.phase_guidance):
        start = 0 if index == 0 else plan.phase_guidance[index - 1].end_day_offset
        if phase.start_day_offset != start:
            raise ValueError("phase windows must meet without a gap")


class GrandCallRecord(GrandModel):
    model: str
    requested_model: str = ""
    resolved_model: str = ""
    provider: str
    provider_success: bool = False
    failure_class: str | None = None
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    ttft_ms: float | None = None
    latency_ms: float = 0
    cost_usd: float | None = None
    schema_valid: bool = False
    retry_count: int = 0
    outcome: str = ""


class GrandStrategyReviewRequest(GrandModel):
    request_id: str
    grand_strategy_id: str | None
    reason: str
    evidence: str
    created_tick: int = Field(ge=0)


class DossierStamp(GrandModel):
    timeline_id: str
    map_id: int | None = None
    population_ids: list[int]
    current_tick: int = Field(ge=0)
    personality_version: str


def same_material(left: DossierStamp, right: DossierStamp) -> bool:
    """True when the paused colony is still the colony the dossier describes."""
    return (
        left.timeline_id == right.timeline_id
        and left.map_id == right.map_id
        and set(left.population_ids) == set(right.population_ids)
        and left.personality_version == right.personality_version
        and abs(left.current_tick - right.current_tick) <= 2500
    )
