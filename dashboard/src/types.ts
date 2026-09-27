/** Primary deck views: Overview / Colony / Feed. /runs redirects into Feed. */
export type Page = "overview" | "colony" | "feed";

export interface Colonist {
  pawn_id: number;
  name: string;
  health: string | null;
  downed: boolean | null;
  bleeding: boolean | null;
  hunger: number | null;
  rest: number | null;
  mood: number | null;
  current_job: string | null;
  drafted: boolean | null;
  weapon: string | null;
  traits: string[];
  incapabilities: string[];
  skills: string[];
  stale: boolean;
  role: { primary_roles: string[]; secondary_roles: string[]; explanation: string[]; suitability: Record<string, number> };
  ownership: { owner: string; priority: number; age_ticks: number; unusually_long: boolean } | null;
}

export interface ActionRow {
  intent_id: string;
  kind: string;
  result: string;
  target: string | null;
  game_tick: number | null;
  category: string | null;
  source: string | null;
  priority: number | null;
  semantic: string | null;
  created_at: string | null;
}

export interface AlertRow {
  alert_key: string;
  label: string;
  normalized_kind: string | null;
  category?: string | null;
  priority: string;
  severity?: string | null;
  severity_value?: number | null;
  active: boolean;
  target_pawn_ids: number[];
  opened_tick: number;
  last_seen_tick: number;
  cleared_tick: number | null;
  caused_replan: boolean;
  caused_pause: boolean;
  response_summary: string | null;
  origin: string | null;
  response_class: "pause" | "review" | "reflex" | "log-only" | "not_recorded";
  source_type?: string | null;
  lifecycle_state?: string | null;
  fingerprint?: string | null;
}

export interface AlertPanel {
  active: Record<string, unknown>[];
  critical_count: number;
  warning_count: number;
  watch_count: number;
  unknown_count: number;
  clear: boolean;
}

export interface Concern {
  key: string;
  title: string;
  severity: string;
  category: string;
  summary: string;
  first_seen_tick: number;
  last_seen_tick: number;
  controller_response: string | null;
}

export interface Objective {
  objective_id: string;
  title: string;
  status: string;
  source: string;
  priority: number;
  completion_description: string | null;
  blocked_reason: string | null;
}

export interface TimelineRow {
  event_id: string;
  game_tick: number;
  wall_time: string | null;
  category: string;
  severity: string;
  title: string;
  summary: string;
  actor: string | null;
}

export interface Metric {
  game_tick: number;
  population: number | null;
  food_days: number | null;
  outside_temperature: number | null;
  active_critical_alerts: number | null;
  active_high_alerts: number | null;
  combat_phase: string | null;
  power_generation?: number | null;
  power_demand?: number | null;
  power_margin?: number | null;
  critical_unpowered?: number | null;
  wealth?: number | null;
  research_project?: string | null;
  research_progress?: number | null;
  medicine?: number | null;
  meal_count?: number | null;
  raw_food_count?: number | null;
  population_downed?: number | null;
  hostile_count?: number | null;
  under_attack?: number | null;
  grand_status?: string | null;
  commander_status?: string | null;
  needle_runtime?: string | null;
  ai_mode?: string | null;
  grand_latency_ms?: number | null;
  commander_latency_ms?: number | null;
  needle_latency_ms?: number | null;
  rag_mode?: string | null;
  rag_latency_ms?: number | null;
  rag_selected_count?: number | null;
  loop_duration_ms?: number | null;
  controller_loop_ms?: number | null;
  intelligence_refresh_ms?: number | null;
  observer_poll_latency_ms?: number | null;
  get_count_per_min?: number | null;
  mutation_count_per_min?: number | null;
  controller_rss_mb?: number | null;
  dashboard_rss_mb?: number | null;
  sqlite_size_mb?: number | null;
  log_size_mb?: number | null;
  power_grid_status?: "OK" | "NO_GRID" | "NOT_RECORDED" | null;
  wealth_status?: "OK" | "UNKNOWN" | "NOT_RECORDED" | null;
}

export interface DoctrinePanel {
  present: boolean;
  title: string;
  summary: string;
  goal: string | null;
  constraints: string[];
  risks: string[];
  objectives: string[];
  personality: string | null;
  status: string | null;
  next_review: string | null;
}

export interface EpochPanel {
  present: boolean;
  title: string;
  summary: string;
  window: string | null;
  goal: string | null;
  constraints: string[];
  risks: string[];
  objectives: string[];
  personality: string | null;
  status: string | null;
  needle_focus: string | null;
  next_review: string | null;
}

export interface DialogPanel {
  instrumented: boolean;
  status: "NONE" | "DETECTED" | "RESOLVING" | "RESOLVED" | "ESCALATED" | "FAILED_SAFE" | "NOT_INSTRUMENTED";
  dialog_type: string | null;
  title: string | null;
  dialog_class: string | null;
  first_seen_tick: number | null;
  retries: number | null;
  last_action: string | null;
  note: string;
}

export type DataHealthStatus =
  | "OK"
  | "NO_DATA"
  | "DEGRADED"
  | "DATA_ERROR"
  | "DB_MISMATCH"
  | "DASHBOARD_DB_MISMATCH";

export interface ProjectionError {
  section: string;
  status:
    | "QUERY_FAILED"
    | "DB_MISSING"
    | "DB_UNREACHABLE"
    | "DB_MISMATCH"
    | "DASHBOARD_DB_MISMATCH"
    | "CORRUPT_ROW";
  message: string;
}

export interface DataHealth {
  status: DataHealthStatus;
  section_status: Record<string, string>;
  projection_errors: ProjectionError[];
  note: string | null;
}

export type RagModeLabel = "SHADOW" | "ACTIVE" | "OFF" | "UNKNOWN";

/** Optional until Track D projects it; frontend renders when present (E014). */
export interface RagPanel {
  grand: RagModeLabel;
  commander: RagModeLabel;
  needle: RagModeLabel;
  note: string | null;
}

export type IntelDomainStatus =
  | "OK"
  | "PARTIAL"
  | "AVAILABLE"
  | "NEEDS_PROBE"
  | "NOT_EXPOSED"
  | "DEFERRED"
  | "UNKNOWN"
  | "NO_DATA"
  | "DEGRADED"
  | "DATA_ERROR";

export interface IntelDomainCard {
  domain: string;
  status: IntelDomainStatus;
  title: string;
  summary: string;
  highlights: string[];
  evidence_gaps: string[];
  observation_tick: number | null;
  freshness_label: string;
  provenance_note: string | null;
}

export interface StrategicItemView {
  item_id: string;
  kind: string;
  category: string;
  severity: string;
  title: string;
  evidence: string[];
  provenance: string;
}

export interface IntelligenceSwotView {
  present: boolean;
  strengths: StrategicItemView[];
  weaknesses: StrategicItemView[];
  opportunities: StrategicItemView[];
  threats: StrategicItemView[];
  hard_constraints: StrategicItemView[];
  single_point_failures: StrategicItemView[];
  bottlenecks: StrategicItemView[];
  note: string | null;
}

export interface CapabilityRoleView {
  role: string;
  coverage: string;
  primary_name: string | null;
  primary_pawn_id: number | null;
  capable_count: number | null;
  fragility: number | null;
  notes: string[];
}

export interface RecruitmentNeedView {
  role: string;
  priority: string;
  coverage: string;
  reason_codes: string[];
}

export interface ColonistStrategicCard {
  pawn_id: number;
  name: string | null;
  primary_role: string | null;
  secondary_role: string | null;
  backup_roles: string[];
  development_targets: string[];
  avoid_roles: string[];
  equipment_risk_posture: string;
  reason_codes: string[];
}

export interface MapCandidateView {
  candidate_id: string;
  buildable_score: number | null;
  fertility_score: number | null;
  defense_score: number | null;
  reasons: string[];
  risks: string[];
}

export interface WorldFactionView {
  faction_id: string | null;
  name: string | null;
  posture: string;
  goodwill: number | null;
  trade_relevant: boolean | null;
  notes: string[];
}

export interface QuestOpportunityView {
  quest_id: string | null;
  label: string;
  band: string;
  status: string;
  reasons: string[];
  auto_accept_forbidden: boolean;
}

export interface ConstructionBucketView {
  phase: string;
  must: string[];
  next: string[];
  later: string[];
  deferred: string[];
  material_note: string | null;
  labor_note: string | null;
  note: string | null;
}

export interface UpcomingDeadlineView {
  deadline_id: string;
  kind: string;
  label: string;
  severity: string;
  horizon: string;
  days_estimate: number | null;
  needle_near_term: boolean;
  status: string;
}

export interface EvidenceGapView {
  gap_id: string;
  domain: string;
  label: string;
  status: string;
}

export interface ProvenancedMetricView {
  key: string;
  label: string;
  display: string;
  numeric_value: number | null;
  band: string;
  provenance: string;
}

export interface IntelligencePanel {
  present: boolean;
  status: "OK" | "PARTIAL" | "NO_DATA" | "DEGRADED" | "DATA_ERROR" | "UNKNOWN";
  store_path: string | null;
  store_reachable: boolean;
  observation_tick: number | null;
  freshness_label: string;
  overview: IntelDomainCard[];
  swot: IntelligenceSwotView;
  capability_roles: CapabilityRoleView[];
  recruitment_needs: RecruitmentNeedView[];
  colonist_cards: ColonistStrategicCard[];
  map_candidates: MapCandidateView[];
  factions: WorldFactionView[];
  quests: QuestOpportunityView[];
  construction: ConstructionBucketView;
  calendar_deadlines: UpcomingDeadlineView[];
  evidence_gaps: EvidenceGapView[];
  metrics: ProvenancedMetricView[];
  truth_note: string | null;
  combat_frozen_note: string;
}

export interface DashState {
  generated_at: string;
  run: {
    run_id: string | null;
    badge: string;
    ai_mode: string | null;
    world_seed: string | null;
    starting_tile: string | null;
    storyteller: string | null;
    difficulty: string | null;
    started_at: string | null;
    timeline_id: string | null;
    outcome?: string | null;
  };
  game: {
    day: number | null;
    game_tick: number | null;
    speed: number | null;
    paused: boolean | null;
    population: number | null;
    food_days: number | null;
    outside_temperature: number | null;
    combat_phase: string | null;
    hostile_count: number | null;
    snapshot_stale: boolean;
    snapshot_age_seconds: number | null;
    medicine: number | null;
    accessible_food_stacks: number | null;
    forbidden_food_stacks: number | null;
    bed_capacity: number | null;
  };
  controller: {
    planner_route: string;
    needle_confidence: number | null;
    last_action: string | null;
    last_verified_save: string | null;
    watchdog: string | null;
    note: string | null;
    needle_runtime: string | null;
    epoch_phase: string | null;
    commander_status: string | null;
    grand_strategy_phase: string | null;
    live_status?: string | null;
  };
  strategy: {
    title: string;
    summary: string;
    rationale: string | null;
    review_trigger: string | null;
    confidence: number | null;
  };
  concerns: Concern[];
  objectives: Objective[];
  alerts: AlertRow[];
  alert_panel?: AlertPanel;
  colonists: Colonist[];
  actions: ActionRow[];
  pending_actions: { intent_id: string; kind: string }[];
  planner: {
    trigger: string | null;
    short_rationale: string | null;
    result: string | null;
    rejected_summary: string | null;
    accepted_summary: string | null;
    planner_route: string;
  };
  knowledge: { cards: { card_id: string; title: string }[]; note: string };
  watchdog: {
    reason: string | null;
    failure_count: number;
    live_status?: string | null;
    recent_failures?: Array<{
      failure_id: string;
      component: string | null;
      category: string;
      severity: string | null;
      message: string | null;
      game_tick: number | null;
      recoverable: boolean | null;
      fallback_used: string | null;
      occurrence_count: number;
      created_at: string | null;
    }>;
  };
  lifecycle: { last_verified_save: string | null; last_save_tick: number | null; timeline_id: string | null };
  metrics: {
    samples: Metric[];
    controller_loop_ms_latest?: number | null;
    intelligence_refresh_ms_latest?: number | null;
    note?: string | null;
  };
  timeline: TimelineRow[];
  doctrine: DoctrinePanel;
  epoch: EpochPanel;
  council?: {
    present: boolean;
    strategy_system: string;
    model: string | null;
    status_label: string | null;
    run_id: string | null;
    cycle_id?: string | null;
    snapshot_id: string | null;
    directive_id: string | null;
    install_source: string | null;
    install_label: string | null;
    is_qwen_success: boolean;
    strategic_intent: string | null;
    valid_until_tick?: number | null;
    guardians: Array<Record<string, unknown>>;
    guardian_count: number;
    arbiter_conflicts: Array<Record<string, unknown>>;
    arbiter?: Record<string, unknown> | null;
    needle_source: string | null;
    needle_source_id: string | null;
    model_order_status?: string | null;
    failure_class?: string | null;
    grand_state: string;
    commander_state: string;
    legacy_label: string;
    cost: Record<string, unknown>;
    openrouter?: {
      present: boolean;
      model?: string | null;
      requested_model?: string | null;
      response_model?: string | null;
      logical_call_id?: string | null;
      run_id?: string | null;
      cycle_id?: string | null;
      provider?: string;
      provider_success?: boolean | null;
      failure_class?: string | null;
      outcome?: string | null;
      input_tokens?: number | null;
      output_tokens?: number | null;
      total_tokens?: number | null;
      reported_cost_usd?: number | null;
      latency_ms?: number | null;
      request?: { text?: string | null; size?: number; sha256?: string | null; truncated?: boolean };
      response?: { text?: string | null; size?: number; sha256?: string | null; truncated?: boolean };
      parsed_summary?: string | null;
      product_summary?: string | null;
      request_persisted?: boolean;
    };
    /** Why-this-directive fields (lane B). Missing → NOT AVAILABLE in UI. */
    top_risk?: string | null;
    top_objective?: string | null;
    material_conflict?: string | null;
    model_requested_order?: string[];
    effective_compiled_order?: string[];
    corrections?: Array<Record<string, unknown>>;
    council_schema_version?: string | null;
    arbiter_policy_version?: string | null;
    compiler_policy_version?: string | null;
    historical?: boolean;
    cycles?: Array<Record<string, unknown>>;
    amendment_id?: string | null;
  };
  dialogs: DialogPanel;
  data_health: DataHealth;
  rag?: RagPanel | null;
  intelligence: IntelligencePanel;
}

export interface RunItem {
  run_id: string;
  started_at: string | null;
  ai_mode: string | null;
  badge: string;
  game_day: number | null;
  population: number | null;
  starting_tile: string | null;
  outcome?: string | null;
}

export interface RouteState {
  page: Page;
  runId: string | null;
  /** True when /system (or #diagnostics) should expand collapsed diagnostics on Overview. */
  diagnostics?: boolean;
  /** Feed tab: highlight the Runs phosphor window (from /runs or #runs). */
  feedFocus?: "live" | "runs";
}

export type DeckMode = "normal" | "paused" | "review" | "emergency";
export type DeckLamp = "SAFE" | "WATCH" | "DANGER" | "CRITICAL" | "PAUSED" | "REVIEWING" | "BLOCKED";
export type SeverityWord = "INFO" | "NOTICE" | "WATCH" | "WARNING" | "DANGER" | "CRITICAL";
export type ActionClass = "strategic" | "operational" | "emergency" | "recovery" | "dialog";

export interface LayerView {
  id: string;
  name: string;
  tone: "violet" | "magenta" | "cyan" | "orange" | "amber" | "blue" | "teal";
  status: string;
  detail: string;
  nextReview: string;
  actionClass: ActionClass;
  active: boolean;
}

export interface AiChainStep {
  id: "grand" | "commander" | "needle" | "reflex" | "council" | "directive" | "executor";
  name: string;
  tone: "violet" | "magenta" | "cyan" | "orange" | "teal";
  sentences: string[];
}
