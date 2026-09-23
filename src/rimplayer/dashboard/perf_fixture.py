"""Synthetic 50-day dashboard DB fixtures for offline perf (no RimWorld)."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rimplayer.dashboard.metric_extract import METRIC_GAP_TICKS, projected_50d_sample_rows
from rimplayer.dashboard.sampler import record_live_sample
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState, DerivedMetrics


@dataclass(frozen=True)
class PerfFixtureResult:
    db_path: Path
    run_id: str
    timeline_id: str
    sample_rows: int
    projected_50d_rows: int
    seed_wall_ms: float


def seed_rich_contract_run(ledger: Ledger) -> tuple[str, str]:
    """Seed one rich run covering ledger sections used by command-center truth tests."""
    import json

    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="p50-04", starting_tile="42")
    ledger.record_action(
        intent_id="p50-act-1",
        run_id=run_id,
        timeline_id=timeline,
        game_tick=100,
        map_id=0,
        world_seed="p50-04",
        starting_tile="42",
        source="reflex",
        kind="set_draft",
        semantic="set_draft",
        priority=1,
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        result="SUCCESS",
    )
    ledger.open_alert(
        run_id=run_id,
        timeline_id=timeline,
        label="Starvation",
        priority="Critical",
        explanation=None,
        targets=[1],
        game_tick=90,
        day=0,
        kind="STARVATION",
    )
    ledger.record_failure(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=95,
        category="observer_timeout",
        message="poll lagged",
        recoverable=True,
        fallback_used="last_good_snapshot",
    )
    ledger.record_planner_decision(
        run_id=run_id,
        timeline_id=timeline,
        game_tick=110,
        route="needle",
        proposal={"accepted": [{"tool": "cook", "args": {}}]},
        confidence=0.7,
        result="accepted",
        trigger="food_low",
        strategy_title="Cook",
        short_rationale="Food low",
    )
    ledger.save_grand_cycle(
        grand_strategy_id="gs-p50",
        run_id=run_id,
        timeline_id=timeline,
        start_tick=0,
        planned_end_tick=7_200_000,
        personality="Survivalist",
        model="test",
        provider="test",
        dossier_hash="hash",
        strategic_thesis="Survive winter",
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
        epoch_id="ep-p50",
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
    ledger.record_checkpoint(
        run_id=run_id,
        timeline_id=timeline,
        save_name="Autosave-p50",
        game_tick=200,
        verified=True,
    )
    record_live_sample(
        ledger,
        ColonyState(
            game_tick=250,
            day=0,
            speed=3,
            pawns=[{"id": 1, "name": "Ada"}],
            derived=DerivedMetrics(living_colonists=1, food_days=2.5),
            power={"current_power": 100.0, "total_consumption": 40.0},
            resources={"wealth": 500, "medicine": 2},
        ),
        run_id=run_id,
        timeline_id=timeline,
        extra={
            "ai_mode": "hybrid",
            "needle_runtime": "16L",
            "loop_duration_ms": 42.0,
            "controller_loop_ms": 42.0,
            "intelligence_refresh_ms": 18.5,
        },
    )
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    return run_id, timeline


def seed_synthetic_50d_metrics(
    db_path: Path,
    *,
    rows: int | None = None,
    gap_ticks: int = METRIC_GAP_TICKS,
) -> PerfFixtureResult:
    """Insert synthetic metric history approximating a 50-day soak cadence."""
    target = projected_50d_sample_rows(gap_ticks=gap_ticks) if rows is None else max(1, int(rows))
    started = time.perf_counter()
    ledger = Ledger(db_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    timeline = ledger.start_timeline(run_id, world_seed="perf-50d", starting_tile="1")
    # Bulk insert for speed — still same table the projection reads.
    now = datetime.now(UTC)
    conn = ledger._conn  # noqa: SLF001
    conn.execute("PRAGMA journal_mode=WAL")
    batch: list[tuple[object, ...]] = []
    for index in range(target):
        tick = (index + 1) * gap_ticks
        created = (now + timedelta(seconds=index)).isoformat()
        batch.append(
            (
                run_id,
                timeline,
                tick,
                3 + (index % 2),
                1.0 + (index % 10) * 0.1,
                12.0,
                index % 3,
                0,
                "NO_THREAT",
                100.0 if index % 7 else None,
                40.0 if index % 7 else None,
                60.0 if index % 7 else None,
                None if index % 7 else None,
                1000.0 + index if index % 11 else None,
                None,
                None,
                2.0,
                None,
                None,
                0,
                0,
                0,
                "ACTIVE",
                "OPEN",
                "16L",
                "hybrid",
                12.0,
                8.0,
                4.0,
                "shadow",
                3.0,
                1,
                40.0 + (index % 5),
                8.0,
                10.0,
                1.0,
                120.0,
                55.0,
                2.0,
                1.0,
                created,
            )
        )
        if len(batch) >= 500:
            conn.executemany(
                """
                INSERT INTO dashboard_metric_samples(
                    run_id, timeline_id, game_tick, population, food_days, outside_temperature,
                    active_critical_alerts, active_high_alerts, combat_phase,
                    power_generation, power_demand, power_margin, critical_unpowered,
                    wealth, research_project, research_progress, medicine,
                    meal_count, raw_food_count, population_downed, hostile_count, under_attack,
                    grand_status, commander_status, needle_runtime, ai_mode,
                    grand_latency_ms, commander_latency_ms, needle_latency_ms,
                    rag_mode, rag_latency_ms, rag_selected_count,
                    loop_duration_ms, observer_poll_latency_ms,
                    get_count_per_min, mutation_count_per_min,
                    controller_rss_mb, dashboard_rss_mb, sqlite_size_mb, log_size_mb,
                    created_at
                ) VALUES (
                    ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
                )
                """,
                batch,
            )
            batch.clear()
    if batch:
        conn.executemany(
            """
            INSERT INTO dashboard_metric_samples(
                run_id, timeline_id, game_tick, population, food_days, outside_temperature,
                active_critical_alerts, active_high_alerts, combat_phase,
                power_generation, power_demand, power_margin, critical_unpowered,
                wealth, research_project, research_progress, medicine,
                meal_count, raw_food_count, population_downed, hostile_count, under_attack,
                grand_status, commander_status, needle_runtime, ai_mode,
                grand_latency_ms, commander_latency_ms, needle_latency_ms,
                rag_mode, rag_latency_ms, rag_selected_count,
                loop_duration_ms, observer_poll_latency_ms,
                get_count_per_min, mutation_count_per_min,
                controller_rss_mb, dashboard_rss_mb, sqlite_size_mb, log_size_mb,
                created_at
            ) VALUES (
                ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
            )
            """,
            batch,
        )
    conn.commit()
    ledger.touch_controller_heartbeat(run_id, state_hint="LIVE")
    ledger.close()
    wall_ms = (time.perf_counter() - started) * 1000.0
    return PerfFixtureResult(
        db_path=db_path,
        run_id=run_id,
        timeline_id=timeline,
        sample_rows=target,
        projected_50d_rows=projected_50d_sample_rows(gap_ticks=gap_ticks),
        seed_wall_ms=wall_ms,
    )


def p95_ms(samples: list[float]) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1)))))
    return ordered[index]


def assert_wal_reader_not_blocked(db_path: Path, *, hold_ms: float = 50.0) -> float:
    """Writer holds a transaction briefly; reader latency must stay bounded."""
    writer = sqlite3.connect(db_path)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("BEGIN IMMEDIATE")
    writer.execute(
        "UPDATE controller_heartbeats SET state_hint = state_hint WHERE run_id IN (SELECT run_id FROM runs LIMIT 1)"
    )
    started = time.perf_counter()
    reader = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    reader.execute("SELECT COUNT(*) FROM dashboard_metric_samples").fetchone()
    reader_ms = (time.perf_counter() - started) * 1000.0
    time.sleep(hold_ms / 1000.0)
    writer.commit()
    writer.close()
    reader.close()
    return reader_ms
