import type {
  ActionRow,
  AiChainStep,
  AlertRow,
  Colonist,
  Concern,
  DashState,
  DataHealth,
  DeckLamp,
  DeckMode,
  DialogPanel,
  DoctrinePanel,
  EpochPanel,
  IntelligencePanel,
  LayerView,
  Page,
  RagPanel,
  RouteState,
  SeverityWord,
} from "./types";

export const DECK_LAMPS: DeckLamp[] = ["SAFE", "WATCH", "DANGER", "CRITICAL", "PAUSED", "REVIEWING", "BLOCKED"];

const DIALOG_NOTE =
  "Blocking Dialog Manager is not instrumented. This card cannot report NONE, DETECTED, or RESOLVING until dialog state is written to the ledger.";

export const emptyDataHealth: DataHealth = {
  status: "NO_DATA",
  section_status: {},
  projection_errors: [],
  note: null,
};

export const emptyRag: RagPanel = {
  grand: "UNKNOWN",
  commander: "UNKNOWN",
  needle: "UNKNOWN",
  note: "RAG layer modes are not projected yet.",
};

export const emptyIntelligence: IntelligencePanel = {
  present: false,
  status: "NO_DATA",
  store_path: null,
  store_reachable: false,
  observation_tick: null,
  freshness_label: "NO_DATA",
  overview: [],
  swot: {
    present: false,
    strengths: [],
    weaknesses: [],
    opportunities: [],
    threats: [],
    hard_constraints: [],
    single_point_failures: [],
    bottlenecks: [],
    note: "Intelligence not loaded.",
  },
  capability_roles: [],
  recruitment_needs: [],
  colonist_cards: [],
  map_candidates: [],
  factions: [],
  quests: [],
  construction: {
    phase: "UNKNOWN",
    must: [],
    next: [],
    later: [],
    deferred: [],
    material_note: null,
    labor_note: null,
    note: "Construction plan UNKNOWN — not an empty MUST list.",
  },
  calendar_deadlines: [],
  evidence_gaps: [],
  metrics: [],
  truth_note: "NO_DATA: intelligence panel not projected.",
  combat_frozen_note: "Combat remains FROZEN — defense panel is analysis only.",
};

export const emptyDoctrine: DoctrinePanel = {
  present: false,
  title: "No doctrine recorded",
  summary: "Grand Strategist doctrine is not in the ledger for this run.",
  goal: null,
  constraints: [],
  risks: [],
  objectives: [],
  personality: null,
  status: null,
  next_review: null,
};

export const emptyEpoch: EpochPanel = {
  present: false,
  title: "No epoch recorded",
  summary: "No Commander epoch is stored for this run.",
  window: null,
  goal: null,
  constraints: [],
  risks: [],
  objectives: [],
  personality: null,
  status: null,
  needle_focus: null,
  next_review: null,
};

export const emptyDialog: DialogPanel = {
  instrumented: false,
  status: "NOT_INSTRUMENTED",
  dialog_type: null,
  title: null,
  dialog_class: null,
  first_seen_tick: null,
  retries: null,
  last_action: null,
  note: DIALOG_NOTE,
};

export const emptyState: DashState = {
  generated_at: "",
  run: {
    run_id: null,
    badge: "NO_RUN",
    ai_mode: null,
    world_seed: null,
    starting_tile: null,
    storyteller: null,
    difficulty: null,
    started_at: null,
    timeline_id: null,
  },
  game: {
    day: null,
    game_tick: null,
    speed: null,
    paused: null,
    population: null,
    food_days: null,
    outside_temperature: null,
    combat_phase: null,
    hostile_count: null,
    snapshot_stale: true,
    snapshot_age_seconds: null,
    medicine: null,
    accessible_food_stacks: null,
    forbidden_food_stacks: null,
    bed_capacity: null,
  },
  controller: {
    planner_route: "none",
    needle_confidence: null,
    last_action: null,
    last_verified_save: null,
    watchdog: null,
    note: null,
    needle_runtime: null,
    epoch_phase: null,
    commander_status: null,
    grand_strategy_phase: null,
    live_status: null,
  },
  strategy: { title: "Waiting", summary: "", rationale: null, review_trigger: null, confidence: null },
  concerns: [],
  objectives: [],
  alerts: [],
  alert_panel: { active: [], critical_count: 0, warning_count: 0, watch_count: 0, unknown_count: 0, clear: true },
  colonists: [],
  actions: [],
  pending_actions: [],
  planner: {
    trigger: null,
    short_rationale: null,
    result: null,
    rejected_summary: null,
    accepted_summary: null,
    planner_route: "none",
  },
  knowledge: { cards: [], note: "" },
  watchdog: { reason: null, failure_count: 0, live_status: null, recent_failures: [] },
  lifecycle: { last_verified_save: null, last_save_tick: null, timeline_id: null },
  metrics: { samples: [], controller_loop_ms_latest: null, intelligence_refresh_ms_latest: null, note: null },
  timeline: [],
  doctrine: emptyDoctrine,
  epoch: emptyEpoch,
  council: {
    present: false,
    strategy_system: "INACTIVE",
    model: null,
    status_label: null,
    run_id: null,
    cycle_id: null,
    snapshot_id: null,
    directive_id: null,
    install_source: null,
    install_label: null,
    is_qwen_success: false,
    strategic_intent: null,
    guardians: [],
    guardian_count: 0,
    arbiter_conflicts: [],
    arbiter: null,
    needle_source: null,
    needle_source_id: null,
    grand_state: "LEGACY",
    commander_state: "LEGACY",
    legacy_label: "LEGACY / HISTORICAL",
    cost: {},
    openrouter: { present: false },
    top_risk: null,
    top_objective: null,
    material_conflict: null,
    model_order_status: null,
    model_requested_order: [],
    effective_compiled_order: [],
    corrections: [],
    council_schema_version: null,
    arbiter_policy_version: null,
    compiler_policy_version: null,
    historical: false,
    cycles: [],
    amendment_id: null,
    failure_class: null,
  },
  dialogs: emptyDialog,
  data_health: emptyDataHealth,
  rag: null,
  intelligence: emptyIntelligence,
};

function merge<T>(base: T, patch: Partial<T> | undefined): T {
  if (!patch) return base;
  return { ...base, ...patch };
}

export function normalizeState(body: Partial<DashState> | null | undefined): DashState {
  if (!body) return emptyState;
  return {
    ...emptyState,
    ...body,
    run: merge(emptyState.run, body.run),
    game: merge(emptyState.game, body.game),
    controller: merge(emptyState.controller, body.controller),
    strategy: merge(emptyState.strategy, body.strategy),
    planner: merge(emptyState.planner, body.planner),
    knowledge: merge(emptyState.knowledge, body.knowledge),
    watchdog: merge(emptyState.watchdog, body.watchdog),
    lifecycle: merge(emptyState.lifecycle, body.lifecycle),
    metrics: {
      ...emptyState.metrics,
      ...(body.metrics ?? {}),
      samples: body.metrics?.samples ?? emptyState.metrics.samples,
    },
    doctrine: merge(emptyDoctrine, body.doctrine),
    epoch: merge(emptyEpoch, body.epoch),
    council: merge(emptyState.council!, body.council),
    dialogs: merge(emptyDialog, body.dialogs),
    data_health: merge(emptyDataHealth, body.data_health),
    rag: body.rag ? merge(emptyRag, body.rag) : body.rag === null ? null : emptyState.rag,
    intelligence: body.intelligence
      ? {
          ...emptyIntelligence,
          ...body.intelligence,
          swot: merge(emptyIntelligence.swot, body.intelligence.swot),
          construction: merge(emptyIntelligence.construction, body.intelligence.construction),
          overview: body.intelligence.overview ?? [],
          capability_roles: body.intelligence.capability_roles ?? [],
          recruitment_needs: body.intelligence.recruitment_needs ?? [],
          colonist_cards: body.intelligence.colonist_cards ?? [],
          map_candidates: body.intelligence.map_candidates ?? [],
          factions: body.intelligence.factions ?? [],
          quests: body.intelligence.quests ?? [],
          calendar_deadlines: body.intelligence.calendar_deadlines ?? [],
          evidence_gaps: body.intelligence.evidence_gaps ?? [],
          metrics: body.intelligence.metrics ?? [],
        }
      : emptyIntelligence,
    concerns: body.concerns ?? [],
    objectives: body.objectives ?? [],
    alerts: body.alerts ?? [],
    alert_panel: body.alert_panel ?? emptyState.alert_panel,
    colonists: body.colonists ?? [],
    actions: body.actions ?? [],
    pending_actions: body.pending_actions ?? [],
    timeline: body.timeline ?? [],
  };
}

/** Canonical three primary views. Old paths redirect here. */
const PRIMARY: Page[] = ["overview", "colony", "feed"];

export function parseRoute(pathname: string, hash = ""): RouteState {
  const clean = pathname.replace(/\/+$/, "") || "/";
  const hashClean = hash.replace(/^#/, "").toLowerCase();
  const run = /^\/run\/([^/]+)$/.exec(clean);
  if (run) return { page: "overview", runId: decodeURIComponent(run[1]) };
  if (clean === "/" || clean === "/overview") return { page: "overview", runId: null };
  // Legacy → Overview (Command + Strategy absorbed).
  if (clean === "/strategy" || clean === "/live") return { page: "overview", runId: null };
  // Legacy System → Overview with diagnostics open.
  if (clean === "/system") return { page: "overview", runId: null, diagnostics: true };
  // Legacy Colonists → Colony.
  if (clean === "/colonists" || clean === "/colony") return { page: "colony", runId: null };
  // Legacy Timeline + Dialogs → Feed. /runs folds into Feed with Runs window focused.
  if (clean === "/timeline" || clean === "/dialogs") return { page: "feed", runId: null };
  if (clean === "/runs") return { page: "feed", runId: null, feedFocus: "runs" };
  if (clean === "/feed") {
    return {
      page: "feed",
      runId: null,
      feedFocus: hashClean === "runs" ? "runs" : "live",
    };
  }
  const name = clean.slice(1);
  if ((PRIMARY as string[]).includes(name)) return { page: name as Page, runId: null };
  return { page: "overview", runId: null };
}

export function pagePath(page: Page, runId: string | null): string {
  if (page === "overview") return runId ? `/run/${encodeURIComponent(runId)}` : "/";
  return `/${page}`;
}

export function num(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "NOT_RECORDED";
  return value.toFixed(digits);
}

export function metricOrUnknown(
  value: number | null | undefined,
  status: string | null | undefined,
  digits = 1,
): string {
  if (status === "NO_GRID") return "NO_GRID";
  if (status === "UNKNOWN") return "UNKNOWN";
  if (status === "NOT_RECORDED" || value === null || value === undefined || Number.isNaN(value)) {
    return "NOT_RECORDED";
  }
  return value.toFixed(digits);
}

export function pct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "unknown";
  if (value >= 0 && value <= 1) return `${Math.round(value * 100)}%`;
  return String(value);
}

export function severityWord(value: string | null | undefined): SeverityWord {
  const text = (value ?? "").toLowerCase();
  if (text.includes("crit")) return "CRITICAL";
  if (text.includes("danger")) return "DANGER";
  if (text === "high" || text.includes("warn")) return "WARNING";
  if (text === "medium" || text.includes("watch")) return "WATCH";
  if (text === "low" || text.includes("notice")) return "NOTICE";
  return "INFO";
}

export function priorityBand(severity: string): "P0" | "P1" | "P2" | "P3" {
  const word = severityWord(severity);
  if (word === "CRITICAL") return "P0";
  if (word === "DANGER" || word === "WARNING") return "P1";
  if (word === "WATCH") return "P2";
  return "P3";
}

export function ownerForConcern(concern: Concern): string {
  const category = (concern.category || "").toLowerCase();
  if (category === "ownership") return "Lifecycle recovery";
  if (["food", "needs", "fire", "medical", "combat", "alert"].includes(category)) return "Reflex";
  if (concern.controller_response) return "Reflex";
  return "Needle 3";
}

export function threatLabel(state: DashState): string {
  const phase = state.game.combat_phase;
  if (!phase) return "unknown";
  if (phase === "NO_THREAT" || phase === "THREAT_CLEAR") return "clear";
  if (state.game.hostile_count === null) return phase;
  return `${phase} · ${state.game.hostile_count}`;
}

export function tempRisk(celsius: number | null): string {
  if (celsius === null) return "unknown";
  if (celsius <= -5) return "cold";
  if (celsius >= 40) return "heat";
  return "stable";
}

export function moodAverage(people: Colonist[]): number | null {
  const values = people.map((pawn) => pawn.mood).filter((value): value is number => value !== null);
  if (values.length === 0) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

export function injuryCount(people: Colonist[]): number {
  return people.filter((pawn) => pawn.bleeding || pawn.downed).length;
}

const THREAT_HOT = new Set(["ENGAGE", "DRAFT", "RALLY", "PREPARE", "THREAT_DETECTED"]);

export function deckLamps(state: DashState): DeckLamp[] {
  const lit = new Set<DeckLamp>();
  const mode = runMode(state);
  if (state.run.run_id && (mode === "paused" || state.game.paused === true)) lit.add("PAUSED");
  if (state.run.run_id && mode === "review") lit.add("REVIEWING");
  if (
    state.dialogs.instrumented &&
    (state.dialogs.status === "DETECTED" ||
      state.dialogs.status === "RESOLVING" ||
      state.dialogs.status === "ESCALATED" ||
      state.dialogs.status === "FAILED_SAFE")
  ) {
    lit.add("BLOCKED");
  }
  const concernWords = state.concerns.map((item) => severityWord(item.severity));
  const alertWords = state.alerts
    .filter((item) => item.active)
    .map((item) => severityWord(item.severity || item.priority));
  const phase = (state.game.combat_phase || "").toUpperCase();
  if (
    state.run.badge === "COLONY_WIPE" ||
    state.run.badge === "CONTROLLER_ERROR" ||
    concernWords.includes("CRITICAL") ||
    alertWords.includes("CRITICAL")
  ) {
    lit.add("CRITICAL");
  }
  if (
    THREAT_HOT.has(phase) ||
    concernWords.includes("DANGER") ||
    alertWords.includes("DANGER") ||
    concernWords.includes("WARNING") ||
    alertWords.includes("WARNING")
  ) {
    lit.add("DANGER");
  }
  if (state.run.run_id && state.game.snapshot_stale) lit.add("WATCH");
  if (concernWords.includes("WATCH") || alertWords.includes("WATCH")) lit.add("WATCH");
  const colonyHot = lit.has("CRITICAL") || lit.has("DANGER") || lit.has("WATCH") || lit.has("BLOCKED");
  const threatClear = phase === "NO_THREAT" || phase === "THREAT_CLEAR";
  if (state.run.run_id && threatClear && !colonyHot && mode !== "emergency") lit.add("SAFE");
  return DECK_LAMPS.filter((lamp) => lit.has(lamp));
}

export function lampHint(state: DashState, lamp: DeckLamp, lit: boolean): string {
  if (!lit) {
    if (!state.run.run_id && deckLamps(state).length === 0) return "No run is loaded. This lamp stays dark.";
    return `${lamp} is not indicated by the ledger.`;
  }
  if (lamp === "WATCH" && state.game.snapshot_stale) return "The colony snapshot is stale.";
  if (lamp === "SAFE") return "Threat is clear and nothing ranked watch or above is open.";
  return `${lamp} is indicated by the current ledger reading.`;
}

export function runMode(state: DashState): DeckMode {
  if (state.run.badge === "COLONY_WIPE" || state.run.badge === "CONTROLLER_ERROR") return "emergency";
  const phase = (state.game.combat_phase || "").toUpperCase();
  if (["ENGAGE", "DRAFT", "RALLY", "PREPARE", "THREAT_DETECTED"].includes(phase)) return "emergency";
  if (state.concerns.some((item) => severityWord(item.severity) === "CRITICAL")) return "emergency";
  if (state.game.paused === true || state.run.badge.startsWith("GAME_PAUSED_") || state.run.badge === "PAUSED") return "paused";
  const phaseText = `${state.controller.epoch_phase || ""} ${state.controller.grand_strategy_phase || ""}`.toUpperCase();
  if (phaseText.includes("REVIEW")) return "review";
  return "normal";
}

/** True when this run recorded Grand/Commander architecture (no live Council). */
export function runUsesLegacyHierarchy(state: DashState): boolean {
  if (state.council?.present) return false;
  return Boolean(
    state.doctrine.present ||
      state.epoch.present ||
      state.controller.grand_strategy_phase ||
      state.controller.commander_status ||
      state.controller.epoch_phase,
  );
}

export function councilModeActive(state: DashState): boolean {
  return Boolean(state.council?.present);
}

export function needleStatusLabel(state: DashState): string {
  return needleStatus(state);
}

export function activeLayerName(state: DashState): string {
  if (!state.run.run_id) return "none";
  const dialogHot = state.dialogs.instrumented && ["DETECTED", "RESOLVING", "ESCALATED"].includes(state.dialogs.status);
  if (dialogHot) return "Blocking Dialog Manager";
  if (state.run.badge === "RECOVERING" || /recover/i.test(state.controller.watchdog || "")) return "Lifecycle recovery";
  const phase = (state.game.combat_phase || "").toUpperCase();
  if (THREAT_HOT.has(phase) || state.concerns.some((item) => severityWord(item.severity) === "CRITICAL")) return "Reflex";
  if (councilModeActive(state)) {
    if (state.controller.planner_route === "needle" || state.controller.planner_route === "hybrid") return "Needle";
    return "Guardian Council";
  }
  if (runUsesLegacyHierarchy(state)) {
    const grand = (state.controller.grand_strategy_phase || "").toUpperCase();
    if (grand.includes("REVIEW") || grand.includes("PLAN")) return "Grand Strategist";
    const epochPhase = (state.controller.epoch_phase || "").toUpperCase();
    const commander = (state.controller.commander_status || "").toUpperCase();
    if (epochPhase.includes("REVIEW") || commander.includes("REVIEW")) return "Commander";
    if (state.epoch.present) return "Commander";
    if (state.doctrine.present) return "Grand Strategist";
  }
  if (state.controller.planner_route === "needle" || state.controller.planner_route === "hybrid") return "Needle";
  if (state.controller.planner_route === "deterministic") return "Reflex";
  return "Needle";
}

export function colonySummary(state: DashState): string {
  if (!state.run.run_id) {
    return "No colony snapshot is loaded. Metrics stay unknown until a run writes the ledger.";
  }
  if (state.game.snapshot_stale) {
    return "The colony snapshot is stale. Treat these figures as the last reading, not a live picture.";
  }
  const pop = state.game.population ?? "unknown";
  const food = state.game.food_days === null ? "unknown" : `${state.game.food_days.toFixed(1)} days`;
  return `Population ${pop}. Food buffer ${food}. Threat ${threatLabel(state)}.`;
}

export function concernSummary(concerns: Concern[]): string {
  if (concerns.length === 0) return "No active concerns. The colony has nothing ranked P0 through P3.";
  const p0 = concerns.filter((item) => priorityBand(item.severity) === "P0").length;
  if (p0 > 0) return `${p0} critical concern${p0 === 1 ? "" : "s"} ${p0 === 1 ? "needs" : "need"} attention before lower work.`;
  return `${concerns.length} open concern${concerns.length === 1 ? "" : "s"}. None are critical.`;
}

export function controlSummary(state: DashState): string {
  if (!state.run.run_id) return "No run is loaded. No AI layer is in control.";
  return `${activeLayerName(state)} is the active owner. Deck mode is ${runMode(state)}.`;
}

export function planSummary(state: DashState): string {
  if (!state.doctrine.present && !state.epoch.present) {
    return "No grand doctrine or Commander epoch is stored. The visible plan is the latest ledger strategy title.";
  }
  if (state.doctrine.present && state.epoch.present) {
    return "Grand doctrine sets the goal. The open epoch tells Needle what to do inside that window.";
  }
  if (state.doctrine.present) return "A grand doctrine is stored. No Commander epoch is on the ledger yet.";
  return "A Commander epoch is stored. Grand doctrine is not on the ledger for this run.";
}

export function dialogSummary(dialog: DialogPanel): string {
  if (!dialog.instrumented) return dialog.note;
  if (dialog.status === "NONE") return "No blocking dialog is open.";
  return dialog.title || dialog.dialog_class || `Dialog status ${dialog.status}.`;
}

/** True when this ledger section failed and must not look like a healthy empty list (E017). */
export function sectionQueryFailed(state: DashState, section: string): boolean {
  const health = state.data_health;
  if (!health) return false;
  if (health.status === "DATA_ERROR" || health.status === "DB_MISMATCH" || health.status === "DASHBOARD_DB_MISMATCH") {
    return true;
  }
  if (health.projection_errors.some((item) => item.section === section && item.status === "QUERY_FAILED")) {
    return true;
  }
  const sectionStatus = health.section_status[section];
  return sectionStatus === "QUERY_FAILED" || sectionStatus === "DB_MISSING" || sectionStatus === "DB_UNREACHABLE";
}

export function emptyAlertsMessage(state: DashState): string {
  if (sectionQueryFailed(state, "alerts")) {
    const err = state.data_health.projection_errors.find((item) => item.section === "alerts");
    return `DATA_ERROR: alerts unavailable${err?.message ? ` (${err.message})` : ""}.`;
  }
  return "No alerts in the ledger.";
}

export function emptyActionsMessage(state: DashState): string {
  if (sectionQueryFailed(state, "actions")) {
    const err = state.data_health.projection_errors.find((item) => item.section === "actions");
    return `DATA_ERROR: actions unavailable${err?.message ? ` (${err.message})` : ""}.`;
  }
  return "No actions recorded.";
}

export function ragSummary(rag: RagPanel | null | undefined): string {
  if (!rag) return "RAG modes not projected.";
  return `Grand ${rag.grand} · Commander ${rag.commander} · Needle ${rag.needle}`;
}

export function healthLabel(pawn: Colonist): string {
  if (pawn.downed) return "downed";
  if (pawn.bleeding) return "bleeding";
  if (pawn.health) return pawn.health;
  return "unknown";
}

export function pawnRisks(pawn: Colonist): string[] {
  const risks: string[] = [];
  if (pawn.bleeding) risks.push("bleeding");
  if (pawn.downed) risks.push("downed");
  if (pawn.hunger !== null && pawn.hunger <= 0.2) risks.push("hunger");
  if (pawn.mood !== null && pawn.mood <= 0.3) risks.push("low mood");
  if (pawn.stale) risks.push("stale");
  if (pawn.ownership?.unusually_long) risks.push("ownership long");
  if (pawn.incapabilities.length > 0) risks.push(pawn.incapabilities.join(", "));
  return risks;
}

function needleStatus(state: DashState): string {
  const runtime = state.controller.needle_runtime;
  if (runtime === "REAL_LOCAL_AI" || runtime === "REAL_LOCAL_AI_16L") return runtime.replaceAll("_", " ");
  if (runtime === "HEURISTIC" || runtime === "HEURISTIC_FALLBACK") return "heuristic fallback";
  if (runtime) return runtime.replaceAll("_", " ");
  if (state.controller.planner_route === "none") return "unavailable";
  return state.controller.planner_route;
}

export function layersFrom(state: DashState): LayerView[] {
  const active = activeLayerName(state);
  if (councilModeActive(state) || !runUsesLegacyHierarchy(state)) {
    return [
      {
        id: "council",
        name: "Guardian Council",
        tone: "violet",
        status: state.council?.status_label || (state.council?.present ? "ACTIVE" : "NO CURRENT COUNCIL CYCLE"),
        detail: state.council?.strategic_intent || "Five-day directive when present",
        nextReview: "—",
        actionClass: "strategic",
        active: active === "Guardian Council",
      },
      {
        id: "directive",
        name: "Five-Day Directive",
        tone: "magenta",
        status: state.council?.directive_id || "none",
        detail: "Compiled directive for Needle",
        nextReview: "—",
        actionClass: "strategic",
        active: false,
      },
      {
        id: "needle",
        name: "Needle",
        tone: "cyan",
        status: needleStatus(state),
        detail: state.epoch.needle_focus || state.strategy.title || "No Needle focus recorded",
        nextReview: "—",
        actionClass: "operational",
        active: active === "Needle",
      },
      {
        id: "executor",
        name: "ActionExecutor",
        tone: "teal",
        status: state.controller.last_action || "idle",
        detail: "Sole RIMAPI mutation writer",
        nextReview: "—",
        actionClass: "operational",
        active: false,
      },
      {
        id: "reflex",
        name: "Reflex",
        tone: "orange",
        status: state.game.combat_phase || "standing by",
        detail: "Immediate safety override — not a live chain step",
        nextReview: "—",
        actionClass: "emergency",
        active: active === "Reflex",
      },
    ];
  }
  const personality = state.doctrine.personality || state.epoch.personality || "personality unknown";
  return [
    {
      id: "grand",
      name: "Grand Strategist",
      tone: "violet",
      status: state.doctrine.status || state.controller.grand_strategy_phase || "no doctrine",
      detail: state.doctrine.present ? personality : "Doctrine not in the ledger",
      nextReview: state.doctrine.next_review || "—",
      actionClass: "strategic",
      active: active === "Grand Strategist",
    },
    {
      id: "commander",
      name: "Commander",
      tone: "magenta",
      status: state.controller.commander_status || state.epoch.status || state.controller.epoch_phase || "waiting",
      detail: state.epoch.present ? state.epoch.title : "No epoch stored",
      nextReview: state.epoch.next_review || "—",
      actionClass: "strategic",
      active: active === "Commander",
    },
    {
      id: "needle",
      name: "Needle",
      tone: "cyan",
      status: needleStatus(state),
      detail: state.epoch.needle_focus || state.strategy.title || "No Needle focus recorded",
      nextReview: "—",
      actionClass: "operational",
      active: active === "Needle",
    },
    {
      id: "reflex",
      name: "Reflex",
      tone: "orange",
      status: state.game.combat_phase || "standing by",
      detail: state.controller.last_action ? `Last action ${state.controller.last_action}` : "No strategic override recorded",
      nextReview: "—",
      actionClass: "emergency",
      active: active === "Reflex",
    },
  ];
}

export function responseLabel(alert: AlertRow): string {
  if (!alert.response_class || alert.response_class === "not_recorded") return "not recorded";
  return alert.response_class;
}

export function seriesSummary(label: string, values: Array<number | null>, digits = 1): string {
  const points = values.filter((value): value is number => value !== null && !Number.isNaN(value));
  if (points.length === 0) return `${label} not recorded`;
  if (points.length === 1) return `${label} latest reading is ${points[0].toFixed(digits)}. Need more than one point for a trend.`;
  const first = points[0];
  const last = points[points.length - 1];
  const delta = last - first;
  const direction = delta > 0.05 ? "up" : delta < -0.05 ? "down" : "flat";
  return `${label} is ${direction} across ${points.length} samples, from ${first.toFixed(digits)} to ${last.toFixed(digits)}.`;
}

export function observerLine(state: DashState): string {
  if (!state.run.run_id) return "No observer sample. The ledger has no run.";
  if (state.game.snapshot_age_seconds === null) return "Observer freshness is unknown.";
  if (state.game.snapshot_stale) return `Last observer sample is stale (${Math.round(state.game.snapshot_age_seconds)}s).`;
  return `Observer sample is current (${Math.round(state.game.snapshot_age_seconds)}s).`;
}

function joinList(items: string[], empty: string): string {
  if (items.length === 0) return empty;
  if (items.length === 1) return items[0];
  if (items.length === 2) return `${items[0]} and ${items[1]}`;
  return `${items.slice(0, -1).join(", ")}, and ${items[items.length - 1]}`;
}

export function grandStatusLabel(state: DashState): string {
  if (!state.doctrine.present) return "baseline";
  const raw = (state.doctrine.status || state.controller.grand_strategy_phase || "").toUpperCase();
  if (raw.includes("DEGRAD")) return "DEGRADED";
  if (raw.includes("ACTIVE") || raw.includes("OK") || raw.includes("READY")) return "ACTIVE";
  if (raw) return raw.replaceAll("_", " ");
  return "ACTIVE";
}

function isNeedleSource(source: string | null | undefined): boolean {
  const text = (source || "").toLowerCase();
  return text.includes("needle") || text === "planner" || text.startsWith("planner:");
}

function isReflexSource(source: string | null | undefined): boolean {
  const text = (source || "").toLowerCase();
  return text.includes("reflex");
}

function isP0OrP1(priority: number | null | undefined): boolean {
  return priority === 0 || priority === 1;
}

function actionSentence(action: ActionRow): string {
  const label = action.semantic || action.kind;
  const target = action.target ? ` on ${action.target}` : "";
  return `${label}${target} ended ${action.result}.`;
}

function needleChainSentences(state: DashState): string[] {
  const needleActions = state.actions.filter((item) => isNeedleSource(item.source));
  const needle: string[] = [];
  if (state.planner.accepted_summary) {
    needle.push(state.planner.accepted_summary);
  } else if (state.epoch.needle_focus) {
    needle.push(`Needle focus: ${state.epoch.needle_focus}.`);
  } else {
    needle.push("Needle has no chosen semantic tool recorded in the latest planner row.");
  }
  if (state.planner.rejected_summary) {
    needle.push(state.planner.rejected_summary);
  }
  if (needleActions.length === 0) {
    needle.push("No Needle intents reached ActionExecutor for this run window.");
  } else {
    const shown = needleActions.slice(0, 3).map((item) => item.semantic || item.kind);
    needle.push(`Resulting intents: ${joinList(shown, "none")}.`);
    needle.push(`Executor outcome: ${actionSentence(needleActions[0])}`);
  }
  return needle;
}

function reflexChainSentences(state: DashState): string[] {
  const reflexP = state.actions.find((item) => isReflexSource(item.source) && isP0OrP1(item.priority));
  const reflexConcern = state.concerns.find((item) => {
    const band = priorityBand(item.severity);
    return band === "P0" || band === "P1";
  });
  const reflex: string[] = [];
  if (reflexP) {
    const band = reflexP.priority === 0 ? "P0" : "P1";
    reflex.push(`Last ${band} reflex intent was ${reflexP.semantic || reflexP.kind}.`);
    reflex.push(`Executor outcome: ${actionSentence(reflexP)}`);
  } else if (reflexConcern) {
    const band = priorityBand(reflexConcern.severity);
    reflex.push(`Last ${band} concern owned by Reflex is ${reflexConcern.title}.`);
    reflex.push(reflexConcern.controller_response || reflexConcern.summary);
  } else {
    reflex.push("Reflex is an immediate safety override. No P0/P1 reflex intent is recorded.");
  }
  return reflex;
}

export function aiChainFrom(state: DashState): AiChainStep[] {
  if (councilModeActive(state) || !runUsesLegacyHierarchy(state)) {
    const council: string[] = [];
    if (state.council?.present) {
      council.push(`Directive ${state.council.directive_id || "present"}.`);
      if (state.council.strategic_intent) council.push(String(state.council.strategic_intent));
      council.push(`Install ${state.council.install_source || "UNKNOWN"}.`);
    } else {
      council.push("NO CURRENT COUNCIL CYCLE.");
    }
    const directive: string[] = [
      state.council?.directive_id
        ? `Five-day directive ${state.council.directive_id} is the Needle brief.`
        : "Five-day directive not present on this cycle.",
    ];
    return [
      { id: "council", name: "Guardian Council", tone: "violet", sentences: council },
      { id: "directive", name: "Five-Day Directive", tone: "magenta", sentences: directive },
      { id: "needle", name: "Needle", tone: "cyan", sentences: needleChainSentences(state) },
      { id: "executor", name: "ActionExecutor", tone: "teal", sentences: ["Sole writer of allowlisted RIMAPI mutations."] },
      { id: "reflex", name: "Reflex (override)", tone: "orange", sentences: reflexChainSentences(state) },
    ];
  }

  const grand: string[] = [];
  if (!state.doctrine.present) {
    grand.push("LEGACY / HISTORICAL: Grand Strategist has no doctrine in the ledger.");
  } else {
    grand.push(`LEGACY / HISTORICAL · Thesis: ${state.doctrine.title}.`);
    const goals = state.doctrine.objectives.length ? state.doctrine.objectives : state.doctrine.goal ? [state.doctrine.goal] : [];
    grand.push(`Active goals: ${joinList(goals, "none recorded")}.`);
    grand.push(`Status: ${grandStatusLabel(state)}.`);
  }

  const commander: string[] = [];
  if (!state.epoch.present) {
    commander.push("LEGACY / HISTORICAL: Commander has no open epoch in the ledger.");
  } else {
    commander.push(`LEGACY / HISTORICAL · Epoch objective: ${state.epoch.goal || state.epoch.title}.`);
    commander.push(`Why it changed: ${state.epoch.summary}`);
  }

  return [
    { id: "grand", name: "Grand Strategist", tone: "violet", sentences: grand },
    { id: "commander", name: "Commander", tone: "magenta", sentences: commander },
    { id: "needle", name: "Needle", tone: "cyan", sentences: needleChainSentences(state) },
    { id: "reflex", name: "Reflex (override)", tone: "orange", sentences: reflexChainSentences(state) },
  ];
}

export function concernCountBands(state: DashState): { critical: number; warning: number; watch: number } {
  let critical = 0;
  let warning = 0;
  let watch = 0;
  for (const item of state.concerns) {
    const word = severityWord(item.severity);
    if (word === "CRITICAL" || word === "DANGER") critical += 1;
    else if (word === "WARNING") warning += 1;
    else watch += 1;
  }
  const panel = state.alert_panel;
  if (panel && !panel.clear) {
    critical = Math.max(critical, panel.critical_count);
    warning = Math.max(warning, panel.warning_count);
    watch = Math.max(watch, panel.watch_count);
  }
  return { critical, warning, watch };
}
