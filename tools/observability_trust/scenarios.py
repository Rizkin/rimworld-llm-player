"""Scenario seeds and applicability matrix for OBSERVABILITY-TRUST-01."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rimplayer.dashboard.sampler import record_live_sample
from rimplayer.ledger import Ledger
from rimplayer.models import CombatPhase
from rimplayer.state import ColonyState, DerivedMetrics

# Fresh window is 20s in projection; use large margins (not boundary tests).
FRESH_AGE_SECONDS = 2.0
STALE_AGE_SECONDS = 120.0

ScenarioSeed = Callable[["SeedContext"], dict[str, Any]]


class SeedContext:
    def __init__(self, db_path: Path, *, now: datetime) -> None:
        self.db_path = db_path
        self.now = now
        self.ledger = Ledger(db_path)
        self.meta: dict[str, Any] = {}

    def close(self) -> None:
        self.ledger.close()


def _colony(
    *,
    tick: int,
    day: int = 0,
    speed: int = 3,
    paused: bool = False,
    population: int = 3,
    food_days: float | None = 4.5,
    combat: CombatPhase = CombatPhase.NO_THREAT,
    hostile: int = 0,
    pawns: list[dict[str, Any]] | None = None,
) -> ColonyState:
    people = pawns or [{"id": i + 1, "name": f"Pawn{i + 1}"} for i in range(max(0, population))]
    derived = DerivedMetrics(
        living_colonists=population,
        food_days=0.0 if food_days is None else float(food_days),
        hostile_count=hostile,
        hostile_presence=hostile > 0,
    )
    return ColonyState(
        game_tick=tick,
        day=day,
        speed=speed,
        paused=paused,
        pawns=people,
        combat_phase=combat,
        derived=derived,
    )


def _backdate_snapshot(db_path: Path, run_id: str, *, age_seconds: float, now: datetime) -> None:
    stamp = (now - timedelta(seconds=age_seconds)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE dashboard_snapshots SET updated_at = ? WHERE run_id = ?",
            (stamp, run_id),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_base_run(
    ctx: SeedContext,
    *,
    ai_mode: str = "hybrid",
    tick: int = 2500,
    day: int = 1,
    food_days: float | None = 4.5,
    population: int = 3,
    combat: CombatPhase = CombatPhase.NO_THREAT,
    hostile: int = 0,
    paused: bool = False,
    with_alerts: bool = False,
    with_hierarchy: bool = False,
    with_dialog: bool = False,
    with_failure: bool = False,
    needle_runtime: str | None = "16L",
    heartbeat: bool = True,
    snapshot_age: float | None = FRESH_AGE_SECONDS,
    food_null: bool = False,
) -> tuple[str, str]:
    ledger = ctx.ledger
    run_id = ledger.start_run(ai_mode=ai_mode)
    timeline = ledger.start_timeline(run_id, world_seed="ot-seed", starting_tile="1")
    if with_alerts:
        ledger.open_alert(
            run_id=run_id,
            timeline_id=timeline,
            label="Starvation",
            priority="Critical",
            explanation=None,
            targets=[1],
            game_tick=tick - 10,
            day=day,
            kind="STARVATION",
        )
    if with_failure:
        ledger.record_failure(
            run_id=run_id,
            timeline_id=timeline,
            game_tick=tick - 5,
            category="observer_timeout",
            message="poll lagged",
            recoverable=True,
            fallback_used="last_good_snapshot",
        )
    if with_hierarchy:
        ledger.save_grand_cycle(
            grand_strategy_id=f"gs-{run_id[:8]}",
            run_id=run_id,
            timeline_id=timeline,
            start_tick=0,
            planned_end_tick=7_200_000,
            personality="Survivalist",
            model="test",
            provider="test",
            dossier_hash="hash",
            strategic_thesis="Survive",
            doctrine_json=json.dumps(
                {
                    "commander_brief": "Food first",
                    "primary_goals": [{"title": "Food"}],
                    "hard_constraints": [],
                    "strategic_risks": [],
                }
            ),
            risk_register_json="[]",
            phase_guidance_json="[]",
            analysis_summary="secret",
            status="ACTIVE",
        )
        ledger.create_epoch(
            epoch_id=f"ep-{run_id[:8]}",
            run_id=run_id,
            timeline_id=timeline,
            start_tick=0,
            start_day=0,
            planned_end_day=2,
            personality_name="Survivalist",
            policy_vector_json="{}",
            commander_model="test",
            short_rationale="Kitchen",
            plan_json=json.dumps({"objectives": [{"title": "Cook"}]}),
        )
        ledger.record_planner_decision(
            run_id=run_id,
            timeline_id=timeline,
            game_tick=tick - 20,
            route="needle",
            proposal={"accepted": [{"tool": "cook", "args": {}}]},
            confidence=0.7,
            result="accepted",
            trigger="food_low",
            strategy_title="Cook",
            short_rationale="Food low",
        )
        ledger.record_checkpoint(
            run_id=run_id,
            timeline_id=timeline,
            save_name="Autosave-ot",
            game_tick=tick - 50,
            verified=True,
        )
    if with_dialog:
        ledger.upsert_dialog_event(
            {
                "event_id": f"dlg-{run_id[:8]}",
                "run_id": run_id,
                "timeline_id": timeline,
                "game_tick": tick - 30,
                "day": day,
                "fingerprint": "fp-ot",
                "category": "INFO",
                "severity": "info",
                "title": "OT letter",
                "body_hash": "hash-ot",
                "body_summary": "fixture",
                "status": "DETECTED",
                "action": None,
                "window_type": "Dialog_MessageBox",
                "first_seen_tick": tick - 40,
                "attempt_count": 0,
                "escalated": 0,
            }
        )
    # When food_null, DerivedMetrics still needs a float; sampler payload uses derived.food_days.
    # Force null into payload after write by patching JSON when required.
    state = _colony(
        tick=tick,
        day=day,
        paused=paused,
        population=population,
        food_days=0.0 if food_null else (food_days if food_days is not None else 0.0),
        combat=combat,
        hostile=hostile,
    )
    extra: dict[str, Any] = {
        "ai_mode": ai_mode,
        "planner_route": "needle" if with_hierarchy else "deterministic",
        "needle_runtime": needle_runtime,
        "grand_strategy_phase": "ACTIVE" if with_hierarchy else None,
        "commander_status": "ACTIVE" if with_hierarchy else None,
        "epoch_phase": "RUNNING" if with_hierarchy else None,
    }
    record_live_sample(ledger, state, run_id=run_id, timeline_id=timeline, extra=extra)
    if food_null:
        conn = sqlite3.connect(str(ctx.db_path))
        try:
            row = conn.execute(
                "SELECT payload_json FROM dashboard_snapshots WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if row:
                payload = json.loads(row[0])
                payload["food_days"] = None
                conn.execute(
                    "UPDATE dashboard_snapshots SET payload_json = ? WHERE run_id = ?",
                    (json.dumps(payload), run_id),
                )
                conn.commit()
        finally:
            conn.close()
    if heartbeat:
        ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    if snapshot_age is not None and snapshot_age > FRESH_AGE_SECONDS + 1:
        _backdate_snapshot(ctx.db_path, run_id, age_seconds=snapshot_age, now=ctx.now)
    elif snapshot_age is not None and snapshot_age <= FRESH_AGE_SECONDS:
        # Keep near-now (record_live_sample already wrote now); optional mild backdate.
        if snapshot_age > 0:
            _backdate_snapshot(ctx.db_path, run_id, age_seconds=snapshot_age, now=ctx.now)
    ctx.meta["run_id"] = run_id
    ctx.meta["timeline_id"] = timeline
    return run_id, timeline


def seed_clean_idle(ctx: SeedContext) -> dict[str, Any]:
    """Empty ledger — NO_RUN."""
    return {"label": "CLEAN_IDLE"}


def seed_rich_live(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, with_hierarchy=True, with_alerts=True, with_failure=True)
    return {"label": "RICH_LIVE", "run_id": run_id, "timeline_id": timeline}


def seed_fresh_snapshot(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, snapshot_age=FRESH_AGE_SECONDS)
    return {"label": "FRESH_SNAPSHOT", "run_id": run_id, "timeline_id": timeline, "expect_stale": False}


def seed_stale_snapshot(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, snapshot_age=STALE_AGE_SECONDS)
    return {"label": "STALE_SNAPSHOT", "run_id": run_id, "timeline_id": timeline, "expect_stale": True}


def seed_null_food(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, food_null=True)
    return {"label": "NULL_FOOD", "run_id": run_id, "timeline_id": timeline, "expect_food_dom": "NOT_RECORDED"}


def seed_zero_food(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, food_days=0.0)
    return {"label": "ZERO_FOOD", "run_id": run_id, "timeline_id": timeline, "expect_food_dom": "0.0"}


def seed_alerts_critical(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, with_alerts=True)
    return {"label": "ALERTS_CRITICAL", "run_id": run_id, "timeline_id": timeline}


def seed_alerts_clear(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, with_alerts=False)
    return {"label": "ALERTS_CLEAR", "run_id": run_id, "timeline_id": timeline}


def seed_threat_active(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(
        ctx,
        combat=CombatPhase.ENGAGE,
        hostile=4,
        population=3,
    )
    return {"label": "THREAT_ACTIVE", "run_id": run_id, "timeline_id": timeline}


def seed_paused(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, paused=True)
    return {"label": "PAUSED_MODE", "run_id": run_id, "timeline_id": timeline}


def seed_hierarchy(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, with_hierarchy=True, needle_runtime="16L")
    return {"label": "HIERARCHY_COMBINED", "run_id": run_id, "timeline_id": timeline}


def seed_dialog(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, with_dialog=True)
    return {"label": "DIALOG_DETECTED", "run_id": run_id, "timeline_id": timeline}


def seed_multi_run(ctx: SeedContext) -> dict[str, Any]:
    older, _ = _seed_base_run(ctx, tick=1000, day=0, population=1, food_days=1.0)
    newer, timeline = _seed_base_run(ctx, tick=9000, day=5, population=5, food_days=9.0)
    return {
        "label": "MULTI_RUN_ARCHIVED",
        "run_id": older,
        "archived_run_id": older,
        "live_run_id": newer,
        "timeline_id": timeline,
        "route": f"/run/{older}",
    }


def seed_websocket_update(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, tick=1000, population=2, food_days=2.0)
    return {
        "label": "WEBSOCKET_UPDATE",
        "run_id": run_id,
        "timeline_id": timeline,
        "state_a_tick": 1000,
        "state_b_tick": 7777,
        "ws_trigger": "record_live_sample via Ledger.upsert_dashboard_snapshot (production sampler path)",
    }


def seed_system_page(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, with_hierarchy=True, with_failure=True)
    return {"label": "SYSTEM_PAGE", "run_id": run_id, "timeline_id": timeline, "route": "/system"}


def seed_colonists_page(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, population=4)
    return {"label": "COLONISTS_PAGE", "run_id": run_id, "timeline_id": timeline, "route": "/colonists"}


def seed_controller_stale_hb(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, heartbeat=True, snapshot_age=FRESH_AGE_SECONDS)
    # Backdate heartbeat well past 15s controller threshold (large margin).
    stamp = (ctx.now - timedelta(seconds=90)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")
    conn = sqlite3.connect(str(ctx.db_path))
    try:
        conn.execute(
            "UPDATE controller_heartbeats SET updated_at = ? WHERE run_id = ?",
            (stamp, run_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"label": "CONTROLLER_HEARTBEAT_STALE", "run_id": run_id, "timeline_id": timeline}


def seed_no_heartbeat(ctx: SeedContext) -> dict[str, Any]:
    run_id, timeline = _seed_base_run(ctx, heartbeat=False)
    return {"label": "NO_HEARTBEAT", "run_id": run_id, "timeline_id": timeline}


SCENARIO_DEFS: list[dict[str, Any]] = [
    {
        "id": "S01_CLEAN_IDLE",
        "name": "CLEAN_IDLE",
        "route": "/",
        "seed": "clean_idle",
        "description": "Empty ledger; NO_RUN; nulls not shown as healthy zeros",
    },
    {
        "id": "S02_RICH_LIVE",
        "name": "RICH_LIVE",
        "route": "/",
        "seed": "rich_live",
        "description": "Full hierarchy + alerts + failure seeded live run",
    },
    {
        "id": "S03_FRESH_SNAPSHOT",
        "name": "FRESH_SNAPSHOT",
        "route": "/",
        "seed": "fresh_snapshot",
        "description": "Snapshot age well inside fresh window (<<20s)",
    },
    {
        "id": "S04_STALE_SNAPSHOT",
        "name": "STALE_SNAPSHOT",
        "route": "/",
        "seed": "stale_snapshot",
        "description": "Snapshot age well past stale threshold (>>20s)",
    },
    {
        "id": "S05_NULL_FOOD",
        "name": "NULL_FOOD",
        "route": "/",
        "seed": "null_food",
        "description": "food_days null → DOM NOT_RECORDED (never 0)",
    },
    {
        "id": "S06_ZERO_FOOD",
        "name": "ZERO_FOOD",
        "route": "/",
        "seed": "zero_food",
        "description": "food_days 0.0 → DOM 0.0",
    },
    {
        "id": "S07_ALERTS_CRITICAL",
        "name": "ALERTS_CRITICAL",
        "route": "/",
        "seed": "alerts_critical",
        "description": "Critical alert counts visible",
    },
    {
        "id": "S08_ALERTS_CLEAR",
        "name": "ALERTS_CLEAR",
        "route": "/",
        "seed": "alerts_clear",
        "description": "ALERTS CLEAR when no active alerts",
    },
    {
        "id": "S09_THREAT_ACTIVE",
        "name": "THREAT_ACTIVE",
        "route": "/",
        "seed": "threat_active",
        "description": "ENGAGE combat phase + hostile count",
    },
    {
        "id": "S10_PAUSED_MODE",
        "name": "PAUSED_MODE",
        "route": "/",
        "seed": "paused",
        "description": "Paused game → mode paused",
    },
    {
        "id": "S11_HIERARCHY_COMBINED",
        "name": "HIERARCHY_COMBINED",
        "route": "/system",
        "seed": "hierarchy",
        "description": "Grand/Commander/Needle fields on system page",
    },
    {
        "id": "S12_DIALOG_DETECTED",
        "name": "DIALOG_DETECTED",
        "route": "/",
        "seed": "dialog",
        "description": "Dialog status DETECTED visible",
    },
    {
        "id": "S13_MULTI_RUN_ARCHIVED",
        "name": "MULTI_RUN_ARCHIVED",
        "route": "dynamic",
        "seed": "multi_run",
        "description": "Archived /run/:id shows selected run, not live latest",
    },
    {
        "id": "S14_WEBSOCKET_UPDATE",
        "name": "WEBSOCKET_UPDATE",
        "route": "/",
        "seed": "websocket_update",
        "description": "STATE_A→STATE_B via production sampler; DOM updates without reload",
    },
    {
        "id": "S15_SYSTEM_PAGE",
        "name": "SYSTEM_PAGE",
        "route": "/system",
        "seed": "system_page",
        "description": "System health strip contracts",
    },
    {
        "id": "S16_COLONISTS_PAGE",
        "name": "COLONISTS_PAGE",
        "route": "/colonists",
        "seed": "colonists_page",
        "description": "Colonists page roster summary",
    },
    {
        "id": "S17_CONTROLLER_HEARTBEAT_STALE",
        "name": "CONTROLLER_HEARTBEAT_STALE",
        "route": "/",
        "seed": "controller_stale_hb",
        "description": "Heartbeat age >>15s surfaces disconnected/stale badge",
    },
    {
        "id": "S18_NO_HEARTBEAT",
        "name": "NO_HEARTBEAT",
        "route": "/",
        "seed": "no_heartbeat",
        "description": "Missing heartbeat row",
    },
]

SEEDERS: dict[str, ScenarioSeed] = {
    "clean_idle": seed_clean_idle,
    "rich_live": seed_rich_live,
    "fresh_snapshot": seed_fresh_snapshot,
    "stale_snapshot": seed_stale_snapshot,
    "null_food": seed_null_food,
    "zero_food": seed_zero_food,
    "alerts_critical": seed_alerts_critical,
    "alerts_clear": seed_alerts_clear,
    "threat_active": seed_threat_active,
    "paused": seed_paused,
    "hierarchy": seed_hierarchy,
    "dialog": seed_dialog,
    "multi_run": seed_multi_run,
    "websocket_update": seed_websocket_update,
    "system_page": seed_system_page,
    "colonists_page": seed_colonists_page,
    "controller_stale_hb": seed_controller_stale_hb,
    "no_heartbeat": seed_no_heartbeat,
}


def assert_scenario_budget() -> None:
    n = len(SCENARIO_DEFS)
    if n > 20:
        raise RuntimeError(f"scenario hard max 20 exceeded: {n}")
    if n < 15:
        raise RuntimeError(f"need at least 15 scenarios, got {n}")


def apply_state_b(db_path: Path, *, run_id: str, timeline_id: str, tick: int = 7777) -> None:
    """Production-compatible WS trigger: record_live_sample → upsert_dashboard_snapshot."""
    ledger = Ledger(db_path)
    try:
        state = _colony(tick=tick, day=2, population=5, food_days=8.5, combat=CombatPhase.NO_THREAT)
        record_live_sample(
            ledger,
            state,
            run_id=run_id,
            timeline_id=timeline_id,
            extra={"ai_mode": "hybrid", "needle_runtime": "16L", "planner_route": "needle"},
        )
        ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    finally:
        ledger.close()


# Contracts that need a live run / system page / etc.
_LIVE_HEADER = [
    "C_RUN_ID",
    "C_RUN_BADGE",
    "C_GAME_TICK",
    "C_GAME_DAY",
    "C_FOOD_DAYS",
    "C_POPULATION",
    "C_THREAT",
    "C_SNAPSHOT_STALE",
    "C_MODE",
    "C_ACTIVE_LAYER",
    "C_INTEL_FRESHNESS",
    "C_ALERT_COUNTS",
    "C_DIALOG_STATUS",
    "C_SPEED",
    "C_PERSONALITY",
    "C_AI_MODE",
    "C_HOSTILE_COUNT",
    "C_PAUSED_FLAG",
    "C_PLANNER_ROUTE",
]

_SYSTEM = [
    "C_NEEDLE_RUNTIME",
    "C_COMMANDER_LAYER",
    "C_GRAND_LAYER",
    "C_SAVE_STATE",
    "C_SYSTEM_RUN_ID",
    "C_CONTROLLER_LOOP_MS",
    "C_INTEL_REFRESH_MS",
    "C_RUN_ID",
]

_ALL_CONTRACT_IDS = [
    "C_RUN_ID",
    "C_RUN_BADGE",
    "C_GAME_TICK",
    "C_GAME_DAY",
    "C_FOOD_DAYS",
    "C_POPULATION",
    "C_THREAT",
    "C_SNAPSHOT_STALE",
    "C_MODE",
    "C_ACTIVE_LAYER",
    "C_INTEL_FRESHNESS",
    "C_ALERT_COUNTS",
    "C_DIALOG_STATUS",
    "C_SPEED",
    "C_PERSONALITY",
    "C_NEEDLE_RUNTIME",
    "C_COMMANDER_LAYER",
    "C_GRAND_LAYER",
    "C_SAVE_STATE",
    "C_SYSTEM_RUN_ID",
    "C_CONTROLLER_LOOP_MS",
    "C_INTEL_REFRESH_MS",
    "C_AI_MODE",
    "C_HOSTILE_COUNT",
    "C_DATA_HEALTH",
    "C_COLONIST_COUNT",
    "C_ARCHIVED_BANNER",
    "C_PLANNER_ROUTE",
    "C_PAUSED_FLAG",
    "C_WS_TICK_VISIBLE",
]


def build_applicability_matrix() -> dict[str, dict[str, dict[str, str]]]:
    """Freeze REQUIRED vs NOT_APPLICABLE before qualification. No post-hoc edits."""
    matrix: dict[str, dict[str, dict[str, str]]] = {}

    def row(required: set[str], reasons: dict[str, str] | None = None) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        reasons = reasons or {}
        for cid in _ALL_CONTRACT_IDS:
            if cid in required:
                out[cid] = {"status": "REQUIRED", "reason": reasons.get(cid, "UI exposes this fact on scenario route")}
            else:
                out[cid] = {
                    "status": "NOT_APPLICABLE",
                    "reason": reasons.get(cid, "Contract page/route not in this scenario"),
                }
        return out

    idle_req = {
        "C_RUN_BADGE",
        "C_FOOD_DAYS",
        "C_POPULATION",
        "C_SNAPSHOT_STALE",
        "C_MODE",
        "C_ACTIVE_LAYER",
        "C_INTEL_FRESHNESS",
        "C_ALERT_COUNTS",
        "C_DIALOG_STATUS",
    }
    matrix["S01_CLEAN_IDLE"] = row(
        idle_req,
        {
            "C_RUN_ID": "No run_id when ledger empty",
            "C_GAME_TICK": "No snapshot tick",
            "C_GAME_DAY": "No snapshot day",
            "C_WS_TICK_VISIBLE": "WS update scenario only",
            "C_ARCHIVED_BANNER": "Not archived route",
            "C_DATA_HEALTH": "Banner only when degraded",
        },
    )

    live_full = set(_LIVE_HEADER) | {"C_DATA_HEALTH"}
    # DATA_HEALTH optional — only REQUIRED when banner expected; mark N/A for normal OK.
    live_full.discard("C_DATA_HEALTH")

    for sid in (
        "S02_RICH_LIVE",
        "S03_FRESH_SNAPSHOT",
        "S04_STALE_SNAPSHOT",
        "S05_NULL_FOOD",
        "S06_ZERO_FOOD",
        "S07_ALERTS_CRITICAL",
        "S08_ALERTS_CLEAR",
        "S09_THREAT_ACTIVE",
        "S10_PAUSED_MODE",
        "S12_DIALOG_DETECTED",
        "S17_CONTROLLER_HEARTBEAT_STALE",
        "S18_NO_HEARTBEAT",
    ):
        matrix[sid] = row(
            live_full,
            {
                "C_WS_TICK_VISIBLE": "WS update scenario only",
                "C_ARCHIVED_BANNER": "Not archived route",
                "C_DATA_HEALTH": "Healthy OK — banner absent by design",
                **{c: "System page only" for c in _SYSTEM if c not in live_full},
                "C_COLONIST_COUNT": "Colonists page / deck summary not asserted here",
            },
        )

    matrix["S11_HIERARCHY_COMBINED"] = row(
        set(_SYSTEM) | {"C_RUN_ID", "C_RUN_BADGE"},
        {
            "C_WS_TICK_VISIBLE": "WS update scenario only",
            "C_ARCHIVED_BANNER": "Not archived route",
            "C_COLONIST_COUNT": "Not colonists page",
            "C_DATA_HEALTH": "Healthy OK — banner absent",
        },
    )
    matrix["S15_SYSTEM_PAGE"] = matrix["S11_HIERARCHY_COMBINED"]

    matrix["S13_MULTI_RUN_ARCHIVED"] = row(
        {
            "C_RUN_ID",
            "C_RUN_BADGE",
            "C_GAME_TICK",
            "C_FOOD_DAYS",
            "C_POPULATION",
            "C_ARCHIVED_BANNER",
            "C_SNAPSHOT_STALE",
        },
        {
            "C_WS_TICK_VISIBLE": "Archived views do not open live WS",
            "C_NEEDLE_RUNTIME": "Not on archived live header assertion set",
            "C_DATA_HEALTH": "Healthy OK — banner absent",
        },
    )

    matrix["S14_WEBSOCKET_UPDATE"] = row(
        set(_LIVE_HEADER) | {"C_WS_TICK_VISIBLE"},
        {
            "C_ARCHIVED_BANNER": "Not archived route",
            "C_DATA_HEALTH": "Healthy OK — banner absent",
            "C_COLONIST_COUNT": "Not colonists page",
            **{
                c: "System page only"
                for c in (
                    "C_NEEDLE_RUNTIME",
                    "C_COMMANDER_LAYER",
                    "C_GRAND_LAYER",
                    "C_SAVE_STATE",
                    "C_SYSTEM_RUN_ID",
                    "C_CONTROLLER_LOOP_MS",
                    "C_INTEL_REFRESH_MS",
                )
            },
        },
    )

    matrix["S16_COLONISTS_PAGE"] = row(
        {"C_RUN_ID", "C_COLONIST_COUNT", "C_POPULATION", "C_RUN_BADGE"},
        {
            "C_WS_TICK_VISIBLE": "WS update scenario only",
            "C_ARCHIVED_BANNER": "Not archived route",
            "C_DATA_HEALTH": "Healthy OK — banner absent",
        },
    )

    return matrix
