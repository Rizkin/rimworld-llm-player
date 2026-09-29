"""Guardian Council contracts. No RIMAPI routes, ActionIntents, or pawn ids."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from rimplayer.commitments.domain import Domain

_ROUTE_MARKERS = ("/api/", "actionintent", "actionexecutor", "set_draft", "set_work_priority")
_PAWN_ID_MARKERS = ("pawn_id", "pawnid", "thing_id")
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")

UNKNOWN_CAPACITY = "UNKNOWN_CAPACITY"

PHYSICAL_BUDGET_KEYS = (
    "steel",
    "components",
    "wood",
    "medicine",
    "food_reserve",
    "power_margin",
)
CAPACITY_BUDGET_KEYS = (
    "construction_capacity",
    "cooking_capacity",
    "growing_capacity",
    "medical_capacity",
    "research_capacity",
    "hauling_capacity",
    "combat_capacity",
)
ALL_BUDGET_KEYS = PHYSICAL_BUDGET_KEYS + CAPACITY_BUDGET_KEYS

MAX_CANDIDATES_PER_GUARDIAN = 3
MAX_CANDIDATES_TO_QWEN = 16


class CouncilModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuardianId(StrEnum):
    HOSTILE_DEFENSE = "HOSTILE_DEFENSE"
    MEDICAL_HEALTH = "MEDICAL_HEALTH"
    FOOD_AGRICULTURE = "FOOD_AGRICULTURE"
    ENVIRONMENT_SHELTER = "ENVIRONMENT_SHELTER"
    POPULATION_WORKFORCE = "POPULATION_WORKFORCE"
    POWER_INFRASTRUCTURE = "POWER_INFRASTRUCTURE"
    RESOURCES_LOGISTICS = "RESOURCES_LOGISTICS"
    TECHNOLOGY_RESEARCH = "TECHNOLOGY_RESEARCH"
    WORLD_DIPLOMACY = "WORLD_DIPLOMACY"
    PROSPERITY_DEVELOPMENT = "PROSPERITY_DEVELOPMENT"


GUARDIAN_RANK: tuple[GuardianId, ...] = (
    GuardianId.HOSTILE_DEFENSE,
    GuardianId.MEDICAL_HEALTH,
    GuardianId.FOOD_AGRICULTURE,
    GuardianId.ENVIRONMENT_SHELTER,
    GuardianId.POPULATION_WORKFORCE,
    GuardianId.POWER_INFRASTRUCTURE,
    GuardianId.RESOURCES_LOGISTICS,
    GuardianId.TECHNOLOGY_RESEARCH,
    GuardianId.WORLD_DIPLOMACY,
    GuardianId.PROSPERITY_DEVELOPMENT,
)

GUARDIAN_RANK_INDEX = {guardian: index for index, guardian in enumerate(GUARDIAN_RANK)}


class Severity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    OPPORTUNISTIC = "OPPORTUNISTIC"


SEVERITY_RANK = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.OPPORTUNISTIC: 4,
}


class PriorityTier(StrEnum):
    TIER_0 = "TIER_0"  # mandatory immediate
    TIER_1 = "TIER_1"  # high
    TIER_2 = "TIER_2"  # normal
    TIER_3 = "TIER_3"  # discretionary


TIER_RANK = {
    PriorityTier.TIER_0: 0,
    PriorityTier.TIER_1: 1,
    PriorityTier.TIER_2: 2,
    PriorityTier.TIER_3: 3,
}


class CoverageStatus(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"


class InstallSource(StrEnum):
    PROVIDER = "PROVIDER"
    EXTEND_PREVIOUS = "EXTEND_PREVIOUS"
    BASELINE_SURVIVAL = "BASELINE_SURVIVAL"
    EMERGENCY_AMENDMENT = "EMERGENCY_AMENDMENT"
    EMERGENCY_BRIDGE = "EMERGENCY_BRIDGE"


class ModelOrderStatus(StrEnum):
    """Compiler order outcome. INVALID still maps to MODEL_RESULT_INVALID (no second call)."""

    ACCEPTED = "MODEL_ORDER_ACCEPTED"
    CANONICALIZED = "MODEL_ORDER_CANONICALIZED"
    INVALID = "MODEL_ORDER_INVALID"


class OrderCorrection(CouncilModel):
    """One objective whose compiled index differs from the model-requested index."""

    objective_id: str
    model_requested_index: int = Field(ge=1)
    effective_compiled_index: int = Field(ge=1)
    reason: str = Field(min_length=1)

    @field_validator("objective_id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("objective_id must be a stable catalog id")
        return value

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return reject_forbidden_text(value)


class ProposalPhase(StrEnum):
    IMMEDIATE = "IMMEDIATE"
    NEAR = "NEAR"
    WINDOW = "WINDOW"
    DISCRETIONARY = "DISCRETIONARY"


class BudgetQuantity(CouncilModel):
    """Concrete budget amount, or UNKNOWN_CAPACITY when state is missing."""

    key: str
    amount: float | None = None
    unknown: bool = False

    @model_validator(mode="after")
    def _shape(self) -> BudgetQuantity:
        if self.key not in ALL_BUDGET_KEYS:
            raise ValueError(f"unknown budget key: {self.key}")
        if self.unknown:
            if self.amount is not None:
                raise ValueError("UNKNOWN_CAPACITY must not carry a numeric amount")
            return self
        if self.amount is None:
            raise ValueError("known budget quantity requires amount")
        # power_margin may be negative (deficit); other keys stay non-negative.
        if self.key != "power_margin" and self.amount < 0:
            raise ValueError("budget amount must be non-negative")
        return self


class ResourceBudgets(CouncilModel):
    """Physical stocks plus labor capacity. Missing → UNKNOWN_CAPACITY, never invented."""

    quantities: list[BudgetQuantity] = Field(default_factory=list)

    def get(self, key: str) -> BudgetQuantity | None:
        for item in self.quantities:
            if item.key == key:
                return item
        return None

    def known_amount(self, key: str) -> float | None:
        item = self.get(key)
        if item is None or item.unknown:
            return None
        return item.amount

    def is_unknown(self, key: str) -> bool:
        item = self.get(key)
        return item is None or item.unknown


def reject_forbidden_text(value: str) -> str:
    lowered = value.lower()
    if any(marker in lowered for marker in _ROUTE_MARKERS):
        raise ValueError("council text cannot name a RIMAPI route or an action intent")
    if any(marker in lowered for marker in _PAWN_ID_MARKERS):
        raise ValueError("council text cannot allocate pawn ids")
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


class DomainCoverage(CouncilModel):
    """Provenance for one snapshot domain. Analyst confidence follows this record."""

    domain: str
    coverage: CoverageStatus
    sources: list[str] = Field(default_factory=list)
    observed_fields: list[str] = Field(default_factory=list)
    expected_fields: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class PawnStrategicProfile(CouncilModel):
    """Workforce capacity flags from ColonyState.pawns. No pawn-id job assignment."""

    role_key: str
    count: int = Field(ge=0)
    flags: list[str] = Field(default_factory=list)
    capacity_domain: str | None = None


class MapStrategicSummary(CouncilModel):
    """Projected from StrategicMapAnalysis. Missing features stay in missing."""

    biome: str | None = None
    expansion_zones: list[str] = Field(default_factory=list)
    agricultural_zones: list[str] = Field(default_factory=list)
    defensive_zones: list[str] = Field(default_factory=list)
    weak_approaches: list[str] = Field(default_factory=list)
    resource_clusters: list[str] = Field(default_factory=list)
    geothermal: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    coverage: CoverageStatus = CoverageStatus.UNKNOWN


class CouncilSnapshot(CouncilModel):
    """Frozen once per cycle. Analysts and arbiter are read-only against this.

    snapshot_id is the capture identity (council-<run_id>-<cycle_id>).
    material_hash is strategic equivalence. observation_hash is full payload digest.
    """

    snapshot_id: str
    run_id: str
    cycle_id: str
    material_hash: str
    observation_hash: str
    timeline_id: str
    map_id: int | None = None
    current_tick: int = Field(ge=0)
    colony_day: float = Field(ge=0)
    population_ids: list[int] = Field(default_factory=list)
    personality_version: str
    population_count: int = Field(ge=0)
    global_summary: str
    budgets: ResourceBudgets
    food_days: float | None = None
    medicine_reserve: float | None = None
    power_margin: float | None = None
    hostile_count: int = Field(ge=0, default=0)
    combat_capable: int = Field(ge=0, default=0)
    bleeding: int = Field(ge=0, default=0)
    doctors: int = Field(ge=0, default=0)
    beds: int = Field(ge=0, default=0)
    unfinished_critical: int = Field(ge=0, default=0)
    research_current: str | None = None
    wealth: float | None = None
    silver: float | None = None
    factions: list[str] = Field(default_factory=list)
    major_event_summaries: list[str] = Field(default_factory=list)
    risk_summaries: list[str] = Field(default_factory=list)
    defense_summary: str = ""
    food_summary: str = ""
    medical_summary: str = ""
    power_summary: str = ""
    environment_summary: str = ""
    research_summary: str = ""
    diplomacy_summary: str = ""
    economy_summary: str = ""
    infrastructure_summary: str = ""
    resources_summary: str = ""
    coverage: list[DomainCoverage] = Field(default_factory=list)
    pawn_profiles: list[PawnStrategicProfile] = Field(default_factory=list)
    map_summary: MapStrategicSummary | None = None
    snapshot_valid: bool = True
    invalid_reason: str | None = None

    @field_validator("snapshot_id", "run_id", "cycle_id", "timeline_id", "material_hash", "observation_hash")
    @classmethod
    def _ids(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("identity field must be non-empty")
        return value

    @field_validator("personality_version")
    @classmethod
    def _personality(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("personality_version must be non-empty")
        return value


class GuardianClaim(CouncilModel):
    claim_id: str
    statement: str = Field(min_length=1)
    confidence: str = "BOUNDED"

    @field_validator("statement")
    @classmethod
    def _text(cls, value: str) -> str:
        return reject_forbidden_text(value)


class ObjectiveCandidate(CouncilModel):
    """Catalog-backed candidate. objective_id must be a catalog id, never free text."""

    objective_id: str
    guardian_id: GuardianId
    severity: Severity
    evidence: list[str] = Field(default_factory=list)
    locked: bool = False
    deadline_day: float | None = None
    parameters: dict[str, float | str | bool | None] = Field(default_factory=dict)

    @field_validator("objective_id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("objective_id must be a stable catalog id")
        return value

    @field_validator("evidence")
    @classmethod
    def _texts(cls, value: list[str]) -> list[str]:
        return [reject_forbidden_text(item) for item in value]


class GuardianReport(CouncilModel):
    guardian_id: GuardianId
    severity: Severity
    risks: list[str] = Field(default_factory=list)
    objectives: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    claims: list[GuardianClaim] = Field(default_factory=list)
    candidates: list[ObjectiveCandidate] = Field(default_factory=list)
    budget_demand: ResourceBudgets = Field(default_factory=ResourceBudgets)
    constraints: list[str] = Field(default_factory=list)
    deadline_day: float | None = None

    @field_validator("risks", "objectives", "evidence", "constraints")
    @classmethod
    def _texts(cls, value: list[str]) -> list[str]:
        return [reject_forbidden_text(item) for item in value]

    @model_validator(mode="after")
    def _cap_candidates(self) -> GuardianReport:
        if len(self.candidates) > MAX_CANDIDATES_PER_GUARDIAN:
            raise ValueError(
                f"guardian {self.guardian_id.value} exceeds {MAX_CANDIDATES_PER_GUARDIAN} candidates"
            )
        for candidate in self.candidates:
            if candidate.guardian_id != self.guardian_id:
                raise ValueError("candidate guardian_id must match report")
        return self


class ExecutionDigest(CouncilModel):
    previous_directive_id: str | None = None
    completed_objectives: list[str] = Field(default_factory=list)
    partial_objectives: list[str] = Field(default_factory=list)
    blocked_objectives: list[str] = Field(default_factory=list)
    material_changes: list[str] = Field(default_factory=list)
    major_events: list[str] = Field(default_factory=list)
    safety_overrides: list[str] = Field(default_factory=list)
    resource_budget_outcomes: list[str] = Field(default_factory=list)
    manpower_conflicts: list[str] = Field(default_factory=list)
    not_attempted: list[str] = Field(default_factory=list)
    known_reasons: list[str] = Field(default_factory=list)


class ArbiterAllocation(CouncilModel):
    key: str
    guardian_id: GuardianId
    amount: float | None = None
    unknown: bool = False

    @model_validator(mode="after")
    def _shape(self) -> ArbiterAllocation:
        if self.key not in ALL_BUDGET_KEYS:
            raise ValueError(f"unknown budget key: {self.key}")
        if self.unknown and self.amount is not None:
            raise ValueError("unknown allocation must not invent an amount")
        if not self.unknown and self.amount is None:
            raise ValueError("known allocation requires amount")
        return self


class MustPrecedeEdge(CouncilModel):
    before_id: str
    after_id: str
    reason: str = ""

    @field_validator("before_id", "after_id")
    @classmethod
    def _ids(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("must_precede ids must be stable catalog ids")
        return value


class ArbiterDecision(CouncilModel):
    locked_priorities: list[GuardianId]
    locked_allocations: list[ArbiterAllocation] = Field(default_factory=list)
    hard_constraints: list[str] = Field(default_factory=list)
    discretionary_capacity: list[str] = Field(default_factory=list)
    deferred_conflicts: list[str] = Field(default_factory=list)
    ordered_guardians: list[GuardianId] = Field(default_factory=list)
    locked_objective_ids: list[str] = Field(default_factory=list)
    allowed_objective_ids: list[str] = Field(default_factory=list)
    deferred_objective_ids: list[str] = Field(default_factory=list)
    priority_tiers: dict[str, PriorityTier] = Field(default_factory=dict)
    must_precede: list[MustPrecedeEdge] = Field(default_factory=list)
    # Deterministic deadline_day per objective_id (earlier wins). Missing → no deadline preference.
    deadlines: dict[str, float] = Field(default_factory=dict)

    @field_validator("hard_constraints", "discretionary_capacity", "deferred_conflicts")
    @classmethod
    def _texts(cls, value: list[str]) -> list[str]:
        return [reject_forbidden_text(item) for item in value]


class DirectiveObjective(CouncilModel):
    objective_id: str
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    guardian_id: GuardianId | None = None
    priority: int = Field(ge=1, le=7)
    metric_name: str = Field(min_length=1)
    target_value: float | None = None

    @field_validator("title", "description", "metric_name")
    @classmethod
    def _text(cls, value: str) -> str:
        return reject_forbidden_text(value)

    @field_validator("objective_id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("objective_id must be a stable id")
        return value


class FiveDayDirective(CouncilModel):
    directive_id: str
    snapshot_id: str
    window_start_tick: int = Field(ge=0)
    window_end_tick: int = Field(ge=0)
    window_days: int = Field(ge=5, le=5, default=5)
    objectives: list[DirectiveObjective]
    needle_operating_brief: str = Field(min_length=1)
    hard_constraints: list[str] = Field(default_factory=list)
    allocations: list[ArbiterAllocation] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    install_source: InstallSource = InstallSource.PROVIDER
    extended_from_directive_id: str | None = None

    @field_validator("directive_id", "snapshot_id")
    @classmethod
    def _ids(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("id required")
        return value

    @field_validator("needle_operating_brief", "hard_constraints", "invalidation_conditions")
    @classmethod
    def _forbid(cls, value: str | list[str]) -> str | list[str]:
        if isinstance(value, str):
            return reject_forbidden_text(value)
        return [reject_forbidden_text(item) for item in value]

    @model_validator(mode="after")
    def _shape(self) -> FiveDayDirective:
        if self.window_end_tick < self.window_start_tick:
            raise ValueError("window_end_tick must be >= window_start_tick")
        count = len(self.objectives)
        if count < 3 or count > 7:
            raise ValueError("directive must have 3 to 7 objectives")
        ids = [item.objective_id for item in self.objectives]
        if len(ids) != len(set(ids)):
            raise ValueError("objective ids must be unique")
        for text in _strings(self.model_dump()):
            reject_forbidden_text(text)
        return self


class ObjectivePlanEntry(CouncilModel):
    """Qwen may only sequence catalog ids. No free-text objectives."""

    objective_id: str
    priority_order: int = Field(ge=1, le=16)
    phase: ProposalPhase = ProposalPhase.WINDOW

    @field_validator("objective_id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError("objective_id must be a stable catalog id")
        return value


MAX_COMMITMENT_PROPOSALS = 8
MAX_DUE_GAME_HOURS = 240.0
MAX_REVIEW_GAME_HOURS = 120.0
# Phase 2 packet sections sent to the Council (commitments_enabled only).
MAX_PACKET_COMMITMENT_CANDIDATES = 6
MAX_PACKET_ACTIVE_COMMITMENTS = 4
MAX_PACKET_SIGNALS = 4
MAX_PACKET_SUMMARY_CHARS = 60
MAX_PACKET_SIGNAL_CHARS = 48
PHASE2_PACKET_BYTE_BUDGET = 2048
COMMITMENTS_REQUIRED = "COMMITMENTS_REQUIRED"


class CommitmentProposal(CouncilModel):
    """Typed commitment selection. objective_id must come from the packet commitment_candidates;
    the completion predicate is copied from that candidate, never from the model."""

    objective_id: str
    domain: Domain
    priority_order: int = Field(ge=1, le=16)
    phase: Literal["IMMEDIATE", "NEAR", "WINDOW", "DISCRETIONARY"]
    due_in_game_hours: float | None = Field(default=None, gt=0, le=MAX_DUE_GAME_HOURS)
    review_in_game_hours: float = Field(gt=0, le=MAX_REVIEW_GAME_HOURS)
    strategic_reason: str = Field(min_length=1, max_length=240)
    supersedes_objective_id: str | None = None
    supersession_reason: str | None = Field(default=None, max_length=240)

    @field_validator("objective_id", "supersedes_objective_id")
    @classmethod
    def _id(cls, value: str | None) -> str | None:
        if value is not None and not _ID_PATTERN.match(value):
            raise ValueError("objective_id must be a candidate id")
        return value

    @field_validator("strategic_reason", "supersession_reason")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not value.strip():
            raise ValueError("reason must be non-empty")
        return reject_forbidden_text(value)

    @model_validator(mode="after")
    def _supersession(self) -> CommitmentProposal:
        if self.supersedes_objective_id is not None:
            if not self.supersession_reason:
                raise ValueError("supersedes_objective_id requires supersession_reason")
            if self.supersedes_objective_id == self.objective_id:
                raise ValueError("a commitment cannot supersede itself")
        elif self.supersession_reason is not None:
            raise ValueError("supersession_reason requires supersedes_objective_id")
        return self


class CommitmentProposalRejection(CouncilModel):
    index: int = Field(ge=0)
    objective_id: str | None = None
    error: str


class CouncilCommitmentContext(CouncilModel):
    """Optional Phase 2 packet additions. None on the manager path keeps the request unchanged."""

    commitment_candidates: list[dict[str, Any]] | None = None
    active_commitments: list[dict[str, Any]] | None = None
    monitoring_signals: list[str] | None = None
    # Phase 4 read-only context; bounded by its own builders, outside the Phase 2 budget.
    strategic_digest: dict[str, Any] | None = None
    scene_relations: list[str] | None = None

    @property
    def allows_commitments(self) -> bool:
        return self.commitment_candidates is not None

    def packet_bytes(self) -> int:
        """Compact JSON size of the Phase 2 sections as they appear in the Council packet."""
        return len(self.model_dump_json(exclude_none=True, exclude=set(_PHASE4_PACKET_FIELDS)).encode("utf-8"))

    def bounded(self, budget: int = PHASE2_PACKET_BYTE_BUDGET) -> CouncilCommitmentContext:
        """Apply the packet caps, then drop trailing rows (signals, active, candidates) until under budget."""
        candidates = None if self.commitment_candidates is None else list(
            self.commitment_candidates[:MAX_PACKET_COMMITMENT_CANDIDATES]
        )
        active = None if self.active_commitments is None else list(
            self.active_commitments[:MAX_PACKET_ACTIVE_COMMITMENTS]
        )
        signals = None if self.monitoring_signals is None else [
            str(item)[:MAX_PACKET_SIGNAL_CHARS] for item in self.monitoring_signals[:MAX_PACKET_SIGNALS]
        ]
        context = CouncilCommitmentContext(
            commitment_candidates=candidates,
            active_commitments=active,
            monitoring_signals=signals,
            strategic_digest=self.strategic_digest,
            scene_relations=None if self.scene_relations is None else list(self.scene_relations),
        )
        for field in ("monitoring_signals", "active_commitments", "commitment_candidates"):
            while context.packet_bytes() > budget:
                rows = getattr(context, field)
                if not rows:
                    break
                context = context.model_copy(update={field: rows[:-1]})
        return context


class CouncilDirectiveProposal(CouncilModel):
    """Small Qwen output. Prose is non-authoritative UI-only storage."""

    snapshot_id: str
    objective_plan: list[ObjectivePlanEntry] = Field(min_length=1, max_length=7)
    strategic_intent: str = ""
    rationale_summary: str = ""
    risk_notes: str = ""
    discretionary_notes: str = ""
    commitments: list[CommitmentProposal] = Field(default_factory=list, max_length=MAX_COMMITMENT_PROPOSALS)
    _commitment_rejections: list[CommitmentProposalRejection] = PrivateAttr(default_factory=list)

    @property
    def commitment_rejections(self) -> list[CommitmentProposalRejection]:
        return list(self._commitment_rejections)

    @field_validator("snapshot_id")
    @classmethod
    def _snap(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("snapshot_id required")
        return value

    @field_validator("strategic_intent", "rationale_summary", "risk_notes", "discretionary_notes")
    @classmethod
    def _prose(cls, value: str) -> str:
        if value:
            return reject_forbidden_text(value)
        return value

    @model_validator(mode="after")
    def _unique(self) -> CouncilDirectiveProposal:
        ids = [item.objective_id for item in self.objective_plan]
        if len(ids) != len(set(ids)):
            raise ValueError("objective_plan ids must be unique")
        return self


class CouncilSynthesisPacket(CouncilModel):
    """Persisted before the provider call. Never includes raw dossier or cell grid."""

    snapshot_id: str
    material_hash: str
    compact_summary: str
    guardian_reports: list[dict[str, Any]]
    pruned_candidates: list[dict[str, Any]]
    arbiter: dict[str, Any]
    previous_directive_summary: dict[str, Any] | None = None
    execution_digest: dict[str, Any]
    synthesis_packet_hash: str
    logical_call_id: str


class CouncilCallRecord(CouncilModel):
    model: str
    requested_model: str
    response_model: str | None = None
    provider: str = "openrouter"
    provider_success: bool = False
    schema_valid: bool = False
    semantic_valid: bool = False
    failure_class: str | None = None
    latency_ms: float | None = None
    outcome: str = ""
    install_source: InstallSource | None = None
    logical_call_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    reported_cost_usd: float | None = None
    reused_persisted_response: bool = False
    provider_call_id: str | None = None
    sanitized_request: dict[str, Any] | None = None
    request_storage: str | None = None
    sanitized_response: dict[str, Any] | None = None
    parsed_result: dict[str, Any] | None = None
    product_result: dict[str, Any] | None = None
    observability_status: str | None = None


class CouncilPacket(CouncilModel):
    """Compact packet sent to Qwen. Never the raw dossier."""

    snapshot_id: str
    material_hash: str
    timeline_id: str
    map_id: int | None = None
    current_tick: int
    colony_day: float
    global_summary: str
    guardian_summaries: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    arbiter: dict[str, Any]
    previous_directive: dict[str, Any] | None = None
    execution_digest: dict[str, Any]
    synthesis_packet_hash: str
    logical_call_id: str
    commitment_candidates: list[dict[str, Any]] | None = None
    active_commitments: list[dict[str, Any]] | None = None
    monitoring_signals: list[str] | None = None
    strategic_digest: dict[str, Any] | None = None
    scene_relations: list[str] | None = None

    def request_json(self) -> str:
        """Unset Phase 2/4 fields are omitted so a flag-OFF request is byte-identical."""
        omit = {name for name in (*_PHASE2_PACKET_FIELDS, *_PHASE4_PACKET_FIELDS) if getattr(self, name) is None}
        return self.model_dump_json(exclude=omit)


_PHASE2_PACKET_FIELDS = ("commitment_candidates", "active_commitments", "monitoring_signals")
_PHASE4_PACKET_FIELDS = ("strategic_digest", "scene_relations")


class StrategyOverride(CouncilModel):
    """Recorded when a P0/P1 reflex acts against a council constraint. Reflexes unchanged."""

    tick: int = Field(ge=0)
    reflex: str
    constraint: str
    statement: str
    directive_id: str | None = None

    @field_validator("constraint", "statement")
    @classmethod
    def _text(cls, value: str) -> str:
        return reject_forbidden_text(value)

    @field_validator("reflex")
    @classmethod
    def _reflex(cls, value: str) -> str:
        # Reflex kind names (e.g. set_draft) are operational labels, not council prose.
        if not value.strip():
            raise ValueError("reflex required")
        return value.strip()


class DirectiveCompileResult(CouncilModel):
    """Compiler output: directive plus order audit. Canonicalized is not a fallback."""

    directive: FiveDayDirective
    model_order_status: ModelOrderStatus
    model_requested_order: list[str] = Field(default_factory=list)
    effective_compiled_order: list[str] = Field(default_factory=list)
    corrections: list[OrderCorrection] = Field(default_factory=list)

    @model_validator(mode="after")
    def _order_shape(self) -> DirectiveCompileResult:
        if self.model_order_status == ModelOrderStatus.INVALID:
            raise ValueError("DirectiveCompileResult must not carry INVALID; raise CompilerError")
        if len(self.model_requested_order) != len(self.effective_compiled_order):
            raise ValueError("requested and compiled orders must be the same length")
        if set(self.model_requested_order) != set(self.effective_compiled_order):
            raise ValueError("compiled order must be a permutation of requested order")
        if self.model_order_status == ModelOrderStatus.ACCEPTED:
            if self.model_requested_order != self.effective_compiled_order:
                raise ValueError("ACCEPTED requires identical requested and compiled order")
            if self.corrections:
                raise ValueError("ACCEPTED must not carry corrections")
        if self.model_order_status == ModelOrderStatus.CANONICALIZED:
            if self.model_requested_order == self.effective_compiled_order:
                raise ValueError("CANONICALIZED requires a reordered plan")
            if not self.corrections:
                raise ValueError("CANONICALIZED requires at least one OrderCorrection")
        return self


class EmergencyLevel(StrEnum):
    NONE = "NONE"
    C = "C"


class EmergencySurvivalAmendment(CouncilModel):
    """Monotonic-on-safety bridge or post-failure amendment. Does not move council clock."""

    amendment_id: str
    base_directive_id: str
    snapshot_id: str
    incident_id: str
    installed_tick: int = Field(ge=0)
    expires_tick: int = Field(ge=0)
    hard_constraints_added: list[str] = Field(default_factory=list)
    suspended_objective_ids: list[str] = Field(default_factory=list)
    promoted_objective_ids: list[str] = Field(default_factory=list)
    discretionary_reallocations: list[str] = Field(default_factory=list)
    resume_conditions: list[str] = Field(default_factory=list)
    needle_brief_overlay: str = ""
    source: InstallSource = InstallSource.EMERGENCY_BRIDGE
    expired: bool = False

    @field_validator("hard_constraints_added", "discretionary_reallocations", "resume_conditions")
    @classmethod
    def _texts(cls, value: list[str]) -> list[str]:
        return [reject_forbidden_text(item) for item in value]

    @field_validator("needle_brief_overlay")
    @classmethod
    def _brief(cls, value: str) -> str:
        if value:
            return reject_forbidden_text(value)
        return value
