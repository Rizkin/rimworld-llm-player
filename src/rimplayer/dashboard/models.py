from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RunBadge = Literal[
    "LIVE",
    "GAME_PAUSED_AI_REVIEW",
    "GAME_PAUSED_DIALOG",
    "GAME_PAUSED_LIFECYCLE",
    "CONTROLLER_ALIVE_STATE_STALE",
    "CONTROLLER_DISCONNECTED",
    "RUNNING",
    "PAUSED",
    "RECOVERING",
    "GAME_DISCONNECTED",
    "CONTROLLER_ERROR",
    "COLONY_WIPE",
    "FINISHED",
    "NO_RUN",
]
PlannerRoute = Literal["deterministic", "needle", "cloud", "hybrid", "none"]
Severity = Literal["critical", "high", "medium", "low", "info"]
ObjectiveStatus = Literal["planned", "active", "blocked", "completed", "failed", "cancelled"]
ResponseClass = Literal["pause", "review", "reflex", "log-only", "not_recorded"]
DialogStatus = Literal[
    "NONE",
    "DETECTED",
    "RESOLVING",
    "RESOLVED",
    "RESOLVED_EXTERNALLY",
    "ESCALATED",
    "FAILED_SAFE",
    "NOT_INSTRUMENTED",
]


class RunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = None
    timeline_id: str | None = None
    ai_mode: str | None = None
    storyteller: str | None = None
    difficulty: str | None = None
    world_seed: str | None = None
    starting_tile: str | None = None
    environment_classes: list[str] = Field(default_factory=list)
    started_at: str | None = None
    game_day: int | None = None
    game_tick: int | None = None
    outcome: str | None = None
    badge: RunBadge = "NO_RUN"


class GameSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int | None = None
    game_tick: int | None = None
    speed: int | None = None
    paused: bool | None = None
    population: int | None = None
    food_days: float | None = None
    outside_temperature: float | None = None
    combat_phase: str | None = None
    hostile_count: int | None = None
    insectoid_count: int | None = None
    medicine: float | None = None
    accessible_food_stacks: int | None = None
    forbidden_food_stacks: int | None = None
    bed_capacity: int | None = None
    shelter_capacity: int | None = None
    snapshot_age_seconds: float | None = None
    snapshot_stale: bool = True


class ControllerSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_mode: str | None = None
    planner_route: PlannerRoute = "none"
    needle_confidence: float | None = None
    last_action: str | None = None
    last_verified_save: str | None = None
    watchdog: str | None = None
    note: str | None = None
    needle_runtime: str | None = None
    needle_generation: int | None = None
    needle_layers: int | None = None
    needle_weights_path: str | None = None
    needle_weights_sha256: str | None = None
    epoch_phase: str | None = None
    commander_status: str | None = None
    grand_strategy_phase: str | None = None
    blocking_dialog: str | None = None
    connectivity_state: str | None = None
    heartbeat_age_seconds: float | None = None
    live_status: str | None = None


class StrategyCardRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_id: str
    title: str
    category: str = "unspecified"
    relevance: float | None = None
    source_names: list[str] = Field(default_factory=list)
    applicable_conditions: list[str] = Field(default_factory=list)


class StrategySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_id: str | None = None
    title: str
    summary: str
    rationale: str | None = None
    created_tick: int | None = None
    updated_tick: int | None = None
    planner_route: PlannerRoute = "none"
    review_due_tick: int | None = None
    review_trigger: str | None = None
    confidence: float | None = None


class ObjectiveView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective_id: str
    title: str
    priority: int
    status: ObjectiveStatus
    created_tick: int
    target_tick: int | None = None
    completion_description: str | None = None
    blocked_reason: str | None = None
    source: Literal["planner", "derived"] = "derived"


class ConcernView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    title: str
    severity: Severity
    category: str
    summary: str
    affected_pawn_ids: list[int] = Field(default_factory=list)
    first_seen_tick: int = 0
    last_seen_tick: int = 0
    controller_response: str | None = None


class AlertView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert_key: str
    label: str
    normalized_kind: str | None = None
    category: str | None = None
    priority: str
    severity: str | None = None
    severity_value: int | None = None
    active: bool
    target_pawn_ids: list[int] = Field(default_factory=list)
    opened_tick: int = 0
    last_seen_tick: int = 0
    cleared_tick: int | None = None
    caused_replan: bool = False
    caused_pause: bool = False
    response_summary: str | None = None
    origin: str | None = None
    response_class: ResponseClass = "not_recorded"
    source_type: str | None = None
    lifecycle_state: str | None = None
    fingerprint: str | None = None


class AlertPanelView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: list[dict[str, object]] = Field(default_factory=list)
    critical_count: int = 0
    warning_count: int = 0
    watch_count: int = 0
    unknown_count: int = 0
    clear: bool = True


class PawnRoleView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_roles: list[str] = Field(default_factory=list)
    secondary_roles: list[str] = Field(default_factory=list)
    suitability: dict[str, float] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    explanation: list[str] = Field(default_factory=list)


class OwnershipView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner: str
    priority: int
    granted_tick: int
    age_ticks: int
    unusually_long: bool = False


class ColonistView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pawn_id: int
    name: str
    health: str | None = None
    downed: bool | None = None
    bleeding: bool | None = None
    hunger: float | None = None
    rest: float | None = None
    mood: float | None = None
    current_job: str | None = None
    drafted: bool | None = None
    weapon: str | None = None
    traits: list[str] = Field(default_factory=list)
    incapabilities: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    role: PawnRoleView = Field(default_factory=PawnRoleView)
    ownership: OwnershipView | None = None
    stale: bool = False
    stale_ticks: int | None = None


class ActionView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_id: str
    source: str | None = None
    priority: int | None = None
    kind: str
    semantic: str | None = None
    target: str | None = None
    game_tick: int | None = None
    result: str
    category: str | None = None
    created_at: str | None = None


class PendingActionView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_id: str
    kind: str
    semantic: str | None = None
    created_game_tick: int | None = None
    deadline_game_tick: int | None = None
    invalidated: bool = False


class PlannerView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: str | None = None
    observation_tick: int | None = None
    trigger: str | None = None
    planner_route: PlannerRoute = "none"
    confidence: float | None = None
    result: str | None = None
    short_rationale: str | None = None
    escalation_reason: str | None = None
    accepted_summary: str | None = None
    rejected_summary: str | None = None


class KnowledgeView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cards: list[StrategyCardRef] = Field(default_factory=list)
    note: str = "Strategy cards are not loaded yet. Knowledge informs planning only."


class RagLayerModes(BaseModel):
    """Per-layer RAG mode labels for the dashboard (no retrieved prose)."""

    model_config = ConfigDict(extra="forbid")

    grand: Literal["SHADOW", "ACTIVE", "OFF", "UNKNOWN"] = "UNKNOWN"
    commander: Literal["SHADOW", "ACTIVE", "OFF", "UNKNOWN"] = "UNKNOWN"
    needle: Literal["SHADOW", "ACTIVE", "OFF", "UNKNOWN"] = "OFF"
    note: str | None = None


class ProjectionErrorView(BaseModel):
    """One failed or degraded projection section. Quiet empty is not allowed here."""

    model_config = ConfigDict(extra="forbid")

    section: str
    status: Literal[
        "QUERY_FAILED",
        "DB_MISSING",
        "DB_UNREACHABLE",
        "DB_MISMATCH",
        "DASHBOARD_DB_MISMATCH",
        "CORRUPT_ROW",
    ]
    message: str


class DataHealthView(BaseModel):
    """Distinguishes healthy empty (NO_DATA) from query failure (DATA_ERROR / DEGRADED)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "OK",
        "NO_DATA",
        "DEGRADED",
        "DATA_ERROR",
        "DB_MISMATCH",
        "DASHBOARD_DB_MISMATCH",
    ] = "NO_DATA"
    section_status: dict[str, str] = Field(default_factory=dict)
    projection_errors: list[ProjectionErrorView] = Field(default_factory=list)
    note: str | None = None


class DashboardTruth(BaseModel):
    """SQLite truth object for diagnostics and dashboard-check."""

    model_config = ConfigDict(extra="forbid")

    db_path: str
    controller_db_path: str | None = None
    db_paths_match: bool = True
    db_reachable: bool = False
    run_id: str | None = None
    timeline_id: str | None = None
    latest_snapshot_at: str | None = None
    controller_heartbeat_at: str | None = None
    snapshot_age_seconds: float | None = None
    heartbeat_age_seconds: float | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    row_counts: dict[str, int] = Field(default_factory=dict)
    projection_row_counts: dict[str, int] = Field(default_factory=dict)
    mismatches: list[str] = Field(default_factory=list)
    projection_errors: list[ProjectionErrorView] = Field(default_factory=list)
    data_health: DataHealthView = Field(default_factory=DataHealthView)
    websocket_status: Literal["N/A", "IDLE", "CONNECTED", "UNKNOWN"] = "N/A"


class WatchdogView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = None
    failure_count: int = 0
    live_status: str | None = None
    recent_failures: list[FailureView] = Field(default_factory=list)
    data_health: DataHealthView = Field(default_factory=DataHealthView)


class FailureView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    failure_id: str
    component: str | None = None
    category: str
    severity: str | None = None
    message: str | None = None
    game_tick: int | None = None
    recoverable: bool | None = None
    fallback_used: str | None = None
    occurrence_count: int = 1
    created_at: str | None = None


class LifecycleView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_verified_save: str | None = None
    last_save_tick: int | None = None
    timeline_id: str | None = None


class DoctrinePanel(BaseModel):
    """Human doctrine summary. Analysis text is intentionally omitted."""

    model_config = ConfigDict(extra="forbid")

    present: bool = False
    title: str = "No doctrine recorded"
    summary: str = "Grand Strategist doctrine is not in the ledger for this run."
    goal: str | None = None
    constraints: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    objectives: list[str] = Field(default_factory=list)
    personality: str | None = None
    status: str | None = None
    next_review: str | None = None


class EpochPanel(BaseModel):
    """Commander epoch summary. Hidden reasoning is not copied onto this card."""

    model_config = ConfigDict(extra="forbid")

    present: bool = False
    title: str = "No epoch recorded"
    summary: str = "No Commander epoch is stored for this run."
    window: str | None = None
    goal: str | None = None
    constraints: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    objectives: list[str] = Field(default_factory=list)
    personality: str | None = None
    status: str | None = None
    needle_focus: str | None = None
    next_review: str | None = None


class DialogPanel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrumented: bool = False
    status: DialogStatus = "NOT_INSTRUMENTED"
    dialog_type: str | None = None
    title: str | None = None
    dialog_class: str | None = None
    first_seen_tick: int | None = None
    retries: int | None = None
    last_action: str | None = None
    note: str = (
        "Blocking Dialog Manager is not instrumented. "
        "This card cannot report NONE, DETECTED, or RESOLVING until dialog state is written to the ledger."
    )


class MetricPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    game_tick: int
    population: int | None = None
    food_days: float | None = None
    outside_temperature: float | None = None
    active_critical_alerts: int | None = None
    active_high_alerts: int | None = None
    combat_phase: str | None = None
    power_generation: float | None = None
    power_demand: float | None = None
    power_margin: float | None = None
    critical_unpowered: int | None = None
    wealth: float | None = None
    research_project: str | None = None
    research_progress: float | None = None
    medicine: float | None = None
    meal_count: int | None = None
    raw_food_count: int | None = None
    population_downed: int | None = None
    hostile_count: int | None = None
    under_attack: int | None = None
    grand_status: str | None = None
    commander_status: str | None = None
    needle_runtime: str | None = None
    ai_mode: str | None = None
    grand_latency_ms: float | None = None
    commander_latency_ms: float | None = None
    needle_latency_ms: float | None = None
    rag_mode: str | None = None
    rag_latency_ms: float | None = None
    rag_selected_count: int | None = None
    loop_duration_ms: float | None = None
    controller_loop_ms: float | None = None
    intelligence_refresh_ms: float | None = None
    observer_poll_latency_ms: float | None = None
    get_count_per_min: float | None = None
    mutation_count_per_min: float | None = None
    controller_rss_mb: float | None = None
    dashboard_rss_mb: float | None = None
    sqlite_size_mb: float | None = None
    log_size_mb: float | None = None
    power_grid_status: Literal["OK", "NO_GRID", "NOT_RECORDED"] | None = None
    wealth_status: Literal["OK", "UNKNOWN", "NOT_RECORDED"] | None = None


class ColonyMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    samples: list[MetricPoint] = Field(default_factory=list)
    controller_loop_ms_latest: float | None = None
    intelligence_refresh_ms_latest: float | None = None
    note: str | None = None


class TimelineEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    game_tick: int
    wall_time: str | None = None
    category: str
    severity: str
    title: str
    summary: str
    pawn_ids: list[int] = Field(default_factory=list)
    related_action_id: str | None = None
    related_planner_decision_id: str | None = None
    actor: str | None = None


# --- WAVE 4 / Agent L: intelligence surfaces (read-only) ---


class IntelDomainCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    status: Literal[
        "OK",
        "PARTIAL",
        "AVAILABLE",
        "NEEDS_PROBE",
        "NOT_EXPOSED",
        "DEFERRED",
        "UNKNOWN",
        "NO_DATA",
        "DEGRADED",
        "DATA_ERROR",
    ] = "NO_DATA"
    title: str
    summary: str
    highlights: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    observation_tick: int | None = None
    freshness_label: str = "NO_DATA"
    provenance_note: str | None = None


class StrategicItemView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    kind: str
    category: str
    severity: str = "UNKNOWN"
    title: str
    evidence: list[str] = Field(default_factory=list)
    provenance: str = "DERIVED"


class IntelligenceSwotView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool = False
    strengths: list[StrategicItemView] = Field(default_factory=list)
    weaknesses: list[StrategicItemView] = Field(default_factory=list)
    opportunities: list[StrategicItemView] = Field(default_factory=list)
    threats: list[StrategicItemView] = Field(default_factory=list)
    hard_constraints: list[StrategicItemView] = Field(default_factory=list)
    single_point_failures: list[StrategicItemView] = Field(default_factory=list)
    bottlenecks: list[StrategicItemView] = Field(default_factory=list)
    note: str | None = None


class CapabilityRoleView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    coverage: str = "UNKNOWN"
    primary_name: str | None = None
    primary_pawn_id: int | None = None
    capable_count: int | None = None
    fragility: float | None = None
    notes: list[str] = Field(default_factory=list)


class RecruitmentNeedView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    priority: str = "P2"
    coverage: str = "UNKNOWN"
    reason_codes: list[str] = Field(default_factory=list)


class ColonistStrategicCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pawn_id: int
    name: str | None = None
    primary_role: str | None = None
    secondary_role: str | None = None
    backup_roles: list[str] = Field(default_factory=list)
    development_targets: list[str] = Field(default_factory=list)
    avoid_roles: list[str] = Field(default_factory=list)
    equipment_risk_posture: str = "UNKNOWN"
    reason_codes: list[str] = Field(default_factory=list)


class MapCandidateView(BaseModel):
    """Planner-safe map candidate — IDs + scores only; no cell grids."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    buildable_score: float | None = None
    fertility_score: float | None = None
    defense_score: float | None = None
    reasons: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


class WorldFactionView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    faction_id: str | None = None
    name: str | None = None
    posture: str = "UNKNOWN"
    goodwill: int | None = None
    trade_relevant: bool | None = None
    notes: list[str] = Field(default_factory=list)


class QuestOpportunityView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quest_id: str | None = None
    label: str
    band: str = "UNKNOWN"
    status: str = "UNKNOWN"
    reasons: list[str] = Field(default_factory=list)
    auto_accept_forbidden: bool = True


class ConstructionBucketView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: str = "UNKNOWN"
    must: list[str] = Field(default_factory=list)
    next: list[str] = Field(default_factory=list)
    later: list[str] = Field(default_factory=list)
    deferred: list[str] = Field(default_factory=list)
    material_note: str | None = None
    labor_note: str | None = None
    note: str | None = None


class UpcomingDeadlineView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deadline_id: str
    kind: str
    label: str
    severity: str = "UNKNOWN"
    horizon: str = "UNKNOWN"
    days_estimate: float | None = None
    needle_near_term: bool = False
    status: str = "PARTIAL"


class EvidenceGapView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gap_id: str
    domain: str
    label: str
    status: str = "UNKNOWN"


class ProvenancedMetricView(BaseModel):
    """Dashboard metric that refuses silent zero-fill when unknown."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    display: str = "UNKNOWN"
    numeric_value: float | None = None
    band: str = "UNKNOWN"
    provenance: str = "UNKNOWN"


class IntelligencePanel(BaseModel):
    """WAVE 4 intelligence overview for Strategy page (read-only)."""

    model_config = ConfigDict(extra="forbid")

    present: bool = False
    status: Literal["OK", "PARTIAL", "NO_DATA", "DEGRADED", "DATA_ERROR", "UNKNOWN"] = "NO_DATA"
    store_path: str | None = None
    store_reachable: bool = False
    observation_tick: int | None = None
    freshness_label: str = "NO_DATA"
    overview: list[IntelDomainCard] = Field(default_factory=list)
    swot: IntelligenceSwotView = Field(default_factory=IntelligenceSwotView)
    capability_roles: list[CapabilityRoleView] = Field(default_factory=list)
    recruitment_needs: list[RecruitmentNeedView] = Field(default_factory=list)
    colonist_cards: list[ColonistStrategicCard] = Field(default_factory=list)
    map_candidates: list[MapCandidateView] = Field(default_factory=list)
    factions: list[WorldFactionView] = Field(default_factory=list)
    quests: list[QuestOpportunityView] = Field(default_factory=list)
    construction: ConstructionBucketView = Field(default_factory=ConstructionBucketView)
    calendar_deadlines: list[UpcomingDeadlineView] = Field(default_factory=list)
    evidence_gaps: list[EvidenceGapView] = Field(default_factory=list)
    metrics: list[ProvenancedMetricView] = Field(default_factory=list)
    truth_note: str | None = None
    combat_frozen_note: str = "Combat remains FROZEN — defense panel is analysis only."


class SanitizedPayloadView(BaseModel):
    """Redacted, size-capped OpenRouter body for Feed detail. Never stores secrets."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    size: int = 0
    sha256: str | None = None
    truncated: bool = False


class OpenRouterCallView(BaseModel):
    """Provider call detail projected from council_cycles call_record / raw_response.

    Prefer existing call_record fields (cost/tokens/model/logical_call_id) — no
    separate provider table. Sanitized request fills only when source is present
    and call_record lacks a prior sanitized blob.
    """

    model_config = ConfigDict(extra="forbid")

    present: bool = False
    model: str | None = None
    requested_model: str | None = None
    response_model: str | None = None
    logical_call_id: str | None = None
    provider_call_id: str | None = None
    run_id: str | None = None
    cycle_id: str | None = None
    provider: str = "openrouter"
    provider_success: bool | None = None
    failure_class: str | None = None
    outcome: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    reported_cost_usd: float | None = None
    latency_ms: float | None = None
    request: SanitizedPayloadView = Field(default_factory=SanitizedPayloadView)
    response: SanitizedPayloadView = Field(default_factory=SanitizedPayloadView)
    parsed_summary: str | None = None
    product_summary: str | None = None
    request_persisted: bool = False
    observability_status: str | None = None


class CouncilPanel(BaseModel):
    """Guardian Council live panel. Grand/Commander are legacy when this is active."""

    model_config = ConfigDict(extra="forbid")

    present: bool = False
    strategy_system: str = "INACTIVE"
    model: str | None = None
    status_label: str | None = None
    run_id: str | None = None
    cycle_id: str | None = None
    snapshot_id: str | None = None
    directive_id: str | None = None
    install_source: str | None = None
    install_label: str | None = None
    is_qwen_success: bool = False
    strategic_intent: str | None = None
    valid_until_tick: int | None = None
    guardians: list[dict[str, Any]] = Field(default_factory=list)
    guardian_count: int = 0
    arbiter_conflicts: list[dict[str, Any]] = Field(default_factory=list)
    needle_source: str | None = None
    needle_source_id: str | None = None
    model_order_status: str | None = None
    failure_class: str | None = None
    grand_state: str = "LEGACY"
    commander_state: str = "LEGACY"
    legacy_label: str = "LEGACY / HISTORICAL"
    cost: dict[str, Any] = Field(default_factory=dict)
    openrouter: OpenRouterCallView = Field(default_factory=OpenRouterCallView)
    raw: dict[str, Any] = Field(default_factory=dict)


class DashboardState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    run: RunSummary
    game: GameSummary
    controller: ControllerSummary
    strategy: StrategySummary
    concerns: list[ConcernView] = Field(default_factory=list)
    objectives: list[ObjectiveView] = Field(default_factory=list)
    alerts: list[AlertView] = Field(default_factory=list)
    alert_panel: AlertPanelView = Field(default_factory=AlertPanelView)
    colonists: list[ColonistView] = Field(default_factory=list)
    actions: list[ActionView] = Field(default_factory=list)
    pending_actions: list[PendingActionView] = Field(default_factory=list)
    planner: PlannerView
    knowledge: KnowledgeView = Field(default_factory=KnowledgeView)
    watchdog: WatchdogView = Field(default_factory=WatchdogView)
    lifecycle: LifecycleView = Field(default_factory=LifecycleView)
    metrics: ColonyMetrics = Field(default_factory=ColonyMetrics)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    doctrine: DoctrinePanel = Field(default_factory=DoctrinePanel)
    epoch: EpochPanel = Field(default_factory=EpochPanel)
    council: CouncilPanel = Field(default_factory=CouncilPanel)
    dialogs: DialogPanel = Field(default_factory=DialogPanel)
    data_health: DataHealthView = Field(default_factory=DataHealthView)
    truth: DashboardTruth | None = None
    rag: RagLayerModes | None = None
    intelligence: IntelligencePanel = Field(default_factory=IntelligencePanel)


class RunListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    started_at: str | None = None
    ai_mode: str | None = None
    outcome: str | None = None
    game_day: int | None = None
    game_tick: int | None = None
    population: int | None = None
    starting_tile: str | None = None
    world_seed: str | None = None
    badge: RunBadge = "FINISHED"
