/**
 * Section-8 style deterministic dashboard fixture for Track E Vitest.
 * Mirrors Track D `_seed_rich` projection fields (same run_id / timeline_id / counts).
 * RAG panel is frontend-ready until Track D projects it (see SHARED_CHANGE_REQUESTS).
 */
import { emptyState, normalizeState } from "./model";
import type { DashState, RunItem } from "./types";

export const SECTION8_LIVE_RUN_ID = "section8-live-run-001";
export const SECTION8_ARCHIVED_RUN_ID = "section8-archived-run-002";
export const SECTION8_TIMELINE_ID = "section8-timeline-001";

export const section8Runs: RunItem[] = [
  {
    run_id: SECTION8_LIVE_RUN_ID,
    started_at: "2026-09-23T12:00:00+00:00",
    ai_mode: "hybrid",
    badge: "LIVE",
    game_day: 0,
    population: 1,
    starting_tile: "99",
    outcome: null,
  },
  {
    run_id: SECTION8_ARCHIVED_RUN_ID,
    started_at: "2026-09-22T12:00:00+00:00",
    ai_mode: "none",
    badge: "FINISHED",
    game_day: 2,
    population: 3,
    starting_tile: "12",
    outcome: "SURVIVAL_PASS",
  },
];

export function section8LiveState(overrides: Partial<DashState> = {}): DashState {
  return normalizeState({
    generated_at: "2026-09-23T12:05:00+00:00",
    run: {
      run_id: SECTION8_LIVE_RUN_ID,
      badge: "LIVE",
      ai_mode: "hybrid",
      world_seed: "seed-d",
      starting_tile: "99",
      storyteller: null,
      difficulty: null,
      started_at: "2026-09-23T12:00:00+00:00",
      timeline_id: SECTION8_TIMELINE_ID,
      outcome: null,
    },
    game: {
      day: 0,
      game_tick: 250,
      speed: 3,
      paused: false,
      population: 1,
      food_days: 2.5,
      outside_temperature: 12,
      combat_phase: "NO_THREAT",
      hostile_count: 0,
      snapshot_stale: false,
      snapshot_age_seconds: 2,
      medicine: null,
      accessible_food_stacks: null,
      forbidden_food_stacks: null,
      bed_capacity: null,
    },
    controller: {
      ...emptyState.controller,
      planner_route: "needle",
      needle_runtime: "16L",
      commander_status: "OPEN",
      grand_strategy_phase: "ACTIVE",
      last_verified_save: "Autosave-d",
      live_status: "LIVE",
      note: null,
    },
    doctrine: {
      present: true,
      title: "Survive winter",
      summary: "Food first",
      goal: "Food",
      constraints: [],
      risks: [],
      objectives: ["Food"],
      personality: "Survivalist",
      status: "ACTIVE",
      next_review: "planned end tick 7200000",
    },
    epoch: {
      present: true,
      title: "Epoch day 0–2",
      summary: "Kitchen",
      window: "day 0–2",
      goal: "Cook",
      constraints: [],
      risks: [],
      objectives: ["Cook"],
      personality: "Survivalist",
      status: "OPEN",
      needle_focus: "Cook meals",
      next_review: "planned end day 0–2",
    },
    planner: {
      trigger: "food_low",
      short_rationale: "Food low",
      result: "accepted",
      accepted_summary: "Last chosen tool was cook with no arguments.",
      rejected_summary: "Validator recorded result accepted.",
      planner_route: "needle",
    },
    actions: [
      {
        intent_id: "act-d1",
        kind: "set_draft",
        result: "SUCCESS",
        target: "1",
        game_tick: 100,
        category: null,
        source: "reflex",
        priority: 1,
        semantic: "set_draft",
        created_at: "2026-09-23T12:01:00+00:00",
      },
    ],
    alerts: [
      {
        alert_key: "starvation-1",
        label: "Starvation",
        normalized_kind: "STARVATION",
        priority: "Critical",
        severity: "critical",
        active: true,
        target_pawn_ids: [1],
        opened_tick: 90,
        last_seen_tick: 90,
        cleared_tick: null,
        caused_replan: false,
        caused_pause: false,
        response_summary: null,
        origin: "ledger",
        response_class: "not_recorded",
      },
    ],
    watchdog: {
      reason: null,
      failure_count: 1,
      live_status: "LIVE",
      recent_failures: [
        {
          failure_id: "fail-1",
          component: "observer",
          category: "observer_timeout",
          severity: "warning",
          message: "poll lagged",
          game_tick: 95,
          recoverable: true,
          fallback_used: "last_good_snapshot",
          occurrence_count: 1,
          created_at: "2026-09-23T12:01:30+00:00",
        },
      ],
    },
    lifecycle: {
      last_verified_save: "Autosave-d",
      last_save_tick: 200,
      timeline_id: SECTION8_TIMELINE_ID,
    },
    colonists: [
      {
        pawn_id: 1,
        name: "Ada",
        health: "ok",
        downed: false,
        bleeding: false,
        hunger: 0.7,
        rest: 0.8,
        mood: 0.6,
        current_job: null,
        drafted: false,
        weapon: null,
        traits: [],
        incapabilities: [],
        skills: [],
        stale: false,
        role: { primary_roles: [], secondary_roles: [], explanation: [], suitability: {} },
        ownership: null,
      },
    ],
    timeline: [
      {
        event_id: "act-d1",
        game_tick: 100,
        wall_time: null,
        category: "action",
        severity: "info",
        title: "set_draft",
        summary: "SUCCESS",
        actor: "reflex",
      },
    ],
    dialogs: {
      instrumented: false,
      status: "NOT_INSTRUMENTED",
      dialog_type: null,
      title: null,
      dialog_class: null,
      first_seen_tick: null,
      retries: null,
      last_action: null,
      note: "Blocking Dialog Manager is not instrumented. This card cannot report NONE, DETECTED, or RESOLVING until dialog state is written to the ledger.",
    },
    data_health: {
      status: "OK",
      section_status: {
        actions: "OK",
        alerts: "OK",
        failures: "OK",
        rag_retrievals: "OK",
        blocking_dialog_events: "NO_DATA",
      },
      projection_errors: [],
      note: null,
    },
    rag: {
      grand: "SHADOW",
      commander: "SHADOW",
      needle: "OFF",
      note: "Modes from latest rag_retrievals (Grand/Commander SHADOW, Needle OFF).",
    },
    ...overrides,
  });
}

export function section8ArchivedState(): DashState {
  return section8LiveState({
    run: {
      run_id: SECTION8_ARCHIVED_RUN_ID,
      badge: "FINISHED",
      ai_mode: "none",
      world_seed: "old-seed",
      starting_tile: "12",
      storyteller: null,
      difficulty: null,
      started_at: "2026-09-22T12:00:00+00:00",
      timeline_id: "section8-timeline-archived",
      outcome: "SURVIVAL_PASS",
    },
    game: {
      ...section8LiveState().game,
      day: 2,
      game_tick: 120000,
      population: 3,
      food_days: 4.0,
      snapshot_stale: true,
      snapshot_age_seconds: 999,
    },
    actions: [
      {
        intent_id: "old-a",
        kind: "set_forbidden",
        result: "SUCCESS",
        target: null,
        game_tick: 1,
        category: null,
        source: "day0",
        priority: 4,
        semantic: "set_forbidden",
        created_at: null,
      },
    ],
    alerts: [],
    doctrine: { ...emptyState.doctrine },
    epoch: { ...emptyState.epoch },
    controller: {
      ...emptyState.controller,
      needle_runtime: null,
      planner_route: "none",
    },
    rag: {
      grand: "OFF",
      commander: "OFF",
      needle: "OFF",
      note: "Archived run had no RAG rows.",
    },
  });
}

export function section8DataErrorState(): DashState {
  return section8LiveState({
    alerts: [],
    actions: [],
    data_health: {
      status: "DATA_ERROR",
      section_status: { alerts: "QUERY_FAILED", actions: "QUERY_FAILED" },
      projection_errors: [
        { section: "alerts", status: "QUERY_FAILED", message: "simulated alert failure" },
        { section: "actions", status: "QUERY_FAILED", message: "simulated action failure" },
      ],
      note: "DATA_ERROR: one or more required ledger queries failed.",
    },
    controller: {
      ...section8LiveState().controller,
      note: "DATA_ERROR: one or more required ledger queries failed.",
    },
  });
}

export function section8InstrumentedDialogState(): DashState {
  return section8LiveState({
    dialogs: {
      instrumented: true,
      status: "DETECTED",
      dialog_type: "letter",
      title: "Name colony",
      dialog_class: "Dialog_NamePlayerFactionAndSettlement",
      first_seen_tick: 80,
      retries: 0,
      last_action: null,
      note: "DETECTED letter",
    },
  });
}
