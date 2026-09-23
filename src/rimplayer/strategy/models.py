"""Strict strategy documents. These never contain RIMAPI routes or raw actions."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrategyModel(BaseModel):
    """Serialized strategy documents. Unknown fields fail. JSON enums are accepted."""

    model_config = ConfigDict(extra="forbid")


class NeedleRuntimeKind(StrEnum):
    HEURISTIC = "HEURISTIC"
    REAL_LOCAL_AI = "REAL_LOCAL_AI"
    UNAVAILABLE = "UNAVAILABLE"


class ObjectiveCategory(StrEnum):
    SURVIVAL = "SURVIVAL"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    ECONOMY = "ECONOMY"
    COMBAT_DEFENSE = "COMBAT_DEFENSE"
    TECHNOLOGY = "TECHNOLOGY"
    SOCIAL_RECRUITMENT = "SOCIAL_RECRUITMENT"
    DLC_SPECIAL = "DLC_SPECIAL"


class ObjectiveStatus(StrEnum):
    PROPOSED = "PROPOSED"
    ACTIVE = "ACTIVE"
    AT_RISK = "AT_RISK"
    BLOCKED = "BLOCKED"
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    INVALIDATED_BY_REGIME_CHANGE = "INVALIDATED_BY_REGIME_CHANGE"


class EpochAssessment(StrEnum):
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    INVALIDATED_BY_REGIME_CHANGE = "INVALIDATED_BY_REGIME_CHANGE"


class PersonalityPreset(StrEnum):
    SURVIVALIST = "Survivalist"
    MODERATE = "Moderate"
    AGGRESSIVE = "Aggressive"
    BUILDER = "Builder"
    TECHNOLOGIST = "Technologist"
    MILITARIST = "Militarist"
    EXPANSIONIST = "Expansionist"
    TRADER = "Trader"
    IDEOLOGUE = "Ideologue"
    ROYAL_COURT = "Royal Court"
    BIOTECH_ARCHITECT = "Biotech Architect"
    ANOMALY_SCHOLAR = "Anomaly Scholar"
    ADAPTIVE = "Adaptive"


class RegimeChangeKind(StrEnum):
    POPULATION_SHOCK = "POPULATION_SHOCK"
    KEY_SPECIALIST_LOSS = "KEY_SPECIALIST_LOSS"
    SURVIVAL_COLLAPSE = "SURVIVAL_COLLAPSE"
    STRATEGIC_RESOURCE_FAILURE = "STRATEGIC_RESOURCE_FAILURE"
    MAJOR_COMBAT_LOSS = "MAJOR_COMBAT_LOSS"
    COLONY_RELOCATION = "COLONY_RELOCATION"
    OBJECTIVES_INFEASIBLE = "OBJECTIVES_INFEASIBLE"
    MAJOR_TECH_BREAKTHROUGH = "MAJOR_TECH_BREAKTHROUGH"
    MAJOR_DLC_OPPORTUNITY = "MAJOR_DLC_OPPORTUNITY"
    SOCIAL_REGIME_CHANGE = "SOCIAL_REGIME_CHANGE"
    PERSONALITY_CHANGED = "PERSONALITY_CHANGED"
    NEEDLE_ESCALATION = "NEEDLE_ESCALATION"
    COLONY_EXISTENTIAL_CRISIS = "COLONY_EXISTENTIAL_CRISIS"


class ConstraintCode(StrEnum):
    MAX_POPULATION_UNTIL_FOOD = "MAX_POPULATION_UNTIL_FOOD"
    NO_RECRUIT = "NO_RECRUIT"
    NO_RISKY_COMBAT = "NO_RISKY_COMBAT"
    NO_WEALTH_SPIKE = "NO_WEALTH_SPIKE"


class PolicyVector(StrategyModel):
    survival_priority: int = Field(ge=0, le=100)
    expansion_appetite: int = Field(ge=0, le=100)
    combat_aggression: int = Field(ge=0, le=100)
    research_ambition: int = Field(ge=0, le=100)
    recruitment_appetite: int = Field(ge=0, le=100)
    wealth_tolerance: int = Field(ge=0, le=100)
    comfort_investment: int = Field(ge=0, le=100)
    redundancy_preference: int = Field(ge=0, le=100)
    quest_appetite: int = Field(ge=0, le=100)
    stockpile_conservatism: int = Field(ge=0, le=100)
    construction_ambition: int = Field(ge=0, le=100)
    trade_appetite: int = Field(ge=0, le=100)
    medicine_conservation: int = Field(ge=0, le=100)
    crop_diversification: int = Field(ge=0, le=100)
    hunting_reliance: int = Field(ge=0, le=100)
    prisoner_recruitment: int = Field(ge=0, le=100)
    weak_pawn_acceptance: int = Field(ge=0, le=100)
    passion_first_bias: int = Field(ge=0, le=100)
    trait_strictness: int = Field(ge=0, le=100)
    ideology_purity: int = Field(ge=0, le=100)
    retreat_threshold: int = Field(ge=0, le=100)
    injury_risk_tolerance: int = Field(ge=0, le=100)
    enemy_pursuit: int = Field(ge=0, le=100)
    defense_investment: int = Field(ge=0, le=100)
    ranged_bias: int = Field(ge=0, le=100)
    royalty_interest: int = Field(ge=0, le=100)
    ideology_interest: int = Field(ge=0, le=100)
    biotech_interest: int = Field(ge=0, le=100)
    mech_interest: int = Field(ge=0, le=100)
    anomaly_risk: int = Field(ge=0, le=100)


class Doctrine(StrategyModel):
    title: str
    bullets: list[str]

    @field_validator("bullets")
    @classmethod
    def _bullets(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("doctrine needs at least one bullet")
        return value


class HardConstraint(StrategyModel):
    code: ConstraintCode
    statement: str
    max_population: int | None = None
    min_food_days: float | None = None


class SuccessMetric(StrategyModel):
    name: str
    target_value: float
    unit: str


class StrategicObjective(StrategyModel):
    objective_id: str
    category: ObjectiveCategory
    title: str
    description: str
    priority: int = Field(ge=1, le=7)
    status: ObjectiveStatus = ObjectiveStatus.ACTIVE
    success_metric: SuccessMetric
    target_day: float
    hard_dependencies: list[str] = Field(default_factory=list)
    blocked_reason: str | None = None
    created_day: float
    completed_day: float | None = None


class OperationalObjective(StrategyModel):
    objective_id: str
    parent_objective_id: str
    title: str
    status: ObjectiveStatus = ObjectiveStatus.ACTIVE
    short_rationale: str


class StrategicRisk(StrategyModel):
    risk_id: str
    title: str
    severity: str


class StrategicLesson(StrategyModel):
    text: str


class ObjectiveScore(StrategyModel):
    objective_id: str
    title: str
    target: str
    result: str
    assessment: EpochAssessment
    short_rationale: str


class EpochReview(StrategyModel):
    scores: list[ObjectiveScore]
    summary: str


class StrategyProfile(StrategyModel):
    name: str
    preset: PersonalityPreset
    custom: bool = False
    vector: PolicyVector
    doctrine: Doctrine
    epoch_length_days: float = Field(default=2, ge=0.5, le=60)
    emergency_reviews: bool = True
    plan_royalty: bool = True
    plan_ideology: bool = True
    plan_biotech: bool = True
    plan_anomaly: bool = True
    commander_model: str = "~deepseek/deepseek-flash-latest"


class StrategicEpochPlan(StrategyModel):
    epoch_id: str
    start_day: float
    target_end_day: float
    personality_name: str
    policy_vector: PolicyVector
    previous_epoch_review: EpochReview | None = None
    lessons: list[StrategicLesson] = Field(default_factory=list)
    objectives: list[StrategicObjective]
    hard_constraints: list[HardConstraint]
    soft_preferences: list[str]
    risk_register: list[StrategicRisk] = Field(default_factory=list)
    combat_doctrine: Doctrine
    recruitment_doctrine: Doctrine
    wealth_doctrine: Doctrine
    research_doctrine: Doctrine
    economy_doctrine: Doctrine
    dlc_doctrine: Doctrine
    success_metrics: list[SuccessMetric]
    early_review_triggers: list[str] = Field(default_factory=list)
    needle_operating_brief: str
    short_rationale: str
    commander_model: str = "~deepseek/deepseek-flash-latest"
    fallback: str | None = None
    grand_strategy_id: str = ""
    grand_hard_constraints: list[str] = Field(default_factory=list)

    @field_validator("lessons")
    @classmethod
    def _lesson_cap(cls, value: list[StrategicLesson]) -> list[StrategicLesson]:
        if len(value) > 5:
            raise ValueError("at most 5 lessons")
        return value

    @model_validator(mode="after")
    def _shape(self) -> StrategicEpochPlan:
        count = len(self.objectives)
        if count < 3 or count > 7:
            raise ValueError("an epoch plan needs 3 to 7 objectives")
        if not self.short_rationale.strip() or not self.needle_operating_brief.strip():
            raise ValueError("rationale and needle brief are required")
        if self.target_end_day <= self.start_day:
            raise ValueError("target_end_day must be after start_day")
        span = self.target_end_day - self.start_day
        if span < 0.5 or span > 60:
            raise ValueError("epoch length must be 0.5 to 60 days")
        blob = " ".join(
            [
                self.short_rationale,
                self.needle_operating_brief,
                *(item.statement for item in self.hard_constraints),
            ]
        ).lower()
        if "/api/" in blob or "actionexecutor" in blob:
            raise ValueError("a strategic plan cannot name a RIMAPI route or the executor")
        return self


class EpochDossier(StrategyModel):
    epoch_id: str
    start_day: float
    end_day: float
    personality_name: str
    population_before: int
    population_after: int
    food_days_before: float
    food_days_after: float
    deaths: int = 0
    recruits: int = 0
    objective_scores: list[ObjectiveScore] = Field(default_factory=list)
    alert_counts: dict[str, int] = Field(default_factory=dict)
    alert_counts_by_category: dict[str, int] = Field(default_factory=dict)
    alert_max_severity: int = 0
    alert_critical_durations_ticks: dict[str, int] = Field(default_factory=dict)
    alert_repeated_kinds: list[str] = Field(default_factory=list)
    alert_unresolved: list[str] = Field(default_factory=list)
    alert_strategic_lessons: list[str] = Field(default_factory=list)
    alert_summary_lines: list[str] = Field(default_factory=list)
    needle_plan_count: int = 0
    commander_calls: int = 0
    policy_rejections: int = 0
    strategy_card_ids: list[str] = Field(default_factory=list)
    controller_failures: int = 0
    summary: str
    grand_doctrine_json: str = ""


class StrategicReviewRequest(StrategyModel):
    reason: RegimeChangeKind
    affected_objectives: list[str] = Field(default_factory=list)
    evidence: str
    suggested_problem_summary: str


class RegimeChange(StrategyModel):
    kind: RegimeChangeKind
    evidence: str
    bypass_cooldown: bool = False


class ReflexOverride(StrategyModel):
    reflex: str
    superseded_policy: str
    short_rationale: str


class OperationalProposal(StrategyModel):
    tool: str
    rationale: str = ""


class PolicyVerdict(StrategyModel):
    accepted: bool
    code: str
    short_rationale: str


class ColonyEpochSignals(StrategyModel):
    """Facts the regime detector may use. Callers fill this from ColonyState."""

    population: int
    baseline_population: int
    colonist_died: bool = False
    critical_specialist_lost: bool = False
    starving_colonists: int = 0
    food_days_sustained_critical: bool = False
    rescue_targets: int = 0
    severe_medical: int = 0
    shelter_unusable: bool = False
    temperature_threat_sustained: bool = False
    strategic_resource_missing: bool = False
    objective_blocked: bool = False
    downed_colonists: int = 0
    death_during_attack: bool = False
    major_base_destruction: bool = False
    defense_doctrine_failed: bool = False
    colony_relocated: bool = False
    major_tech_breakthrough: bool = False
    major_dlc_opportunity: bool = False
    social_regime_change: bool = False
    personality_changed: bool = False
    needle_requested_review: bool = False
    days_since_last_review: float = 99.0
    emergency_reviews_enabled: bool = True
