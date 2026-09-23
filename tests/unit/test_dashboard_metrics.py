"""Track F — long-run metric samples (F001–F024)."""

from __future__ import annotations

from pathlib import Path

from rimplayer.dashboard.metric_extract import (
    METRIC_GAP_TICKS,
    estimate_metric_table_mb,
    extract_metric_sample,
    projected_50d_sample_rows,
)
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.dashboard.sampler import record_live_sample
from rimplayer.ledger import Ledger
from rimplayer.models import CombatPhase
from rimplayer.state import ColonyState, DerivedMetrics


def _ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "metrics.sqlite3")


def test_f001_f002_baseline_columns_still_sampled(tmp_path: Path) -> None:
    """F001–F002: existing metric_samples fields remain populated."""
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    record_live_sample(
        ledger,
        ColonyState(
            game_tick=1000,
            weather={"temperature": 12.0},
            derived=DerivedMetrics(living_colonists=3, food_days=2.5),
            combat_phase=CombatPhase.NO_THREAT,
            alerts=[{"label": "Cold", "priority": "High"}],
        ),
        run_id=run_id,
        timeline_id=None,
        extra={},
    )
    rows = list(
        ledger._conn.execute(  # noqa: SLF001
            "SELECT population, food_days, outside_temperature, active_high_alerts, combat_phase "
            "FROM dashboard_metric_samples WHERE run_id = ?",
            (run_id,),
        )
    )
    ledger.close()
    assert len(rows) == 1
    assert rows[0]["population"] == 3
    assert rows[0]["food_days"] == 2.5
    assert rows[0]["outside_temperature"] == 12.0
    assert rows[0]["active_high_alerts"] == 1
    assert rows[0]["combat_phase"] == "NO_THREAT"


def test_f004_power_from_live_keys_not_derived_default() -> None:
    """F004: generation/demand/margin from raw power keys; empty power → None not 0."""
    empty = extract_metric_sample(
        ColonyState(game_tick=1, power={}, derived=DerivedMetrics(power_margin=0.0)),
        include_process_rss=False,
    )
    assert empty.power_generation is None
    assert empty.power_demand is None
    assert empty.power_margin is None
    assert empty.critical_unpowered is None

    live = extract_metric_sample(
        ColonyState(
            game_tick=1,
            power={
                "current_power": 0.0,
                "total_consumption": 400.0,
                "consume_power_buildings": 3,
                "consumption_power_on": 1,
            },
        ),
        include_process_rss=False,
    )
    assert live.power_generation == 0.0
    assert live.power_demand == 400.0
    assert live.power_margin == -400.0
    assert live.critical_unpowered == 2


def test_f005_wealth_only_when_verified_field() -> None:
    missing = extract_metric_sample(ColonyState(game_tick=1, resources={}), include_process_rss=False)
    assert missing.wealth is None
    present = extract_metric_sample(
        ColonyState(game_tick=1, resources={"wealth": 0}),
        include_process_rss=False,
    )
    assert present.wealth == 0.0


def test_f006_f007_research_and_medicine_optional() -> None:
    bare = extract_metric_sample(ColonyState(game_tick=1), include_process_rss=False)
    assert bare.research_project is None
    assert bare.research_progress is None
    assert bare.medicine is None

    filled = extract_metric_sample(
        ColonyState(
            game_tick=1,
            research={"current": "Smithing", "progress": {"name": "Smithing", "percent": 0.0}},
            resources={"medicine": 0},
        ),
        include_process_rss=False,
    )
    assert filled.research_project == "Smithing"
    assert filled.research_progress == 0.0
    assert filled.medicine == 0.0


def test_f008_f009_food_and_population_counts() -> None:
    no_things = extract_metric_sample(
        ColonyState(game_tick=1, things=None, derived=DerivedMetrics(living_colonists=2, food_days=1.0)),
        include_process_rss=False,
    )
    assert no_things.meal_count is None
    assert no_things.raw_food_count is None
    assert no_things.population == 2
    assert no_things.population_downed is None

    with_things = extract_metric_sample(
        ColonyState(
            game_tick=1,
            things=[
                {"def_name": "MealSimple", "stack_count": 2},
                {"def_name": "RawBerries", "stack_count": 5},
            ],
            pawns=[
                {"id": 1, "downed": False},
                {"id": 2, "downed": True},
                {"id": 3},
            ],
            derived=DerivedMetrics(living_colonists=3, food_days=0.0),
        ),
        include_process_rss=False,
    )
    assert with_things.meal_count == 2
    assert with_things.raw_food_count == 5
    assert with_things.food_days == 0.0
    assert with_things.population_downed == 1


def test_f010_f011_threat_and_ai_from_state_extra() -> None:
    sample = extract_metric_sample(
        ColonyState(
            game_tick=1,
            derived=DerivedMetrics(hostile_count=0, under_attack=False),
        ),
        extra={
            "grand_strategy_phase": "IDLE",
            "commander_status": "OPEN",
            "needle_runtime": "local",
            "ai_health": "hybrid",
        },
        include_process_rss=False,
    )
    assert sample.hostile_count == 0
    assert sample.under_attack == 0
    assert sample.grand_status == "IDLE"
    assert sample.commander_status == "OPEN"
    assert sample.needle_runtime == "local"
    assert sample.ai_mode == "hybrid"


def test_f012_f016_latency_rag_loop_and_sizes_optional(tmp_path: Path) -> None:
    db = tmp_path / "ctrl.sqlite3"
    db.write_bytes(b"0123456789")
    sample = extract_metric_sample(
        ColonyState(game_tick=1),
        extra={
            "grand_latency_ms": 12.5,
            "rag_mode": "shadow",
            "rag_latency_ms": 3.0,
            "rag_selected_count": 0,
            "loop_duration_ms": 40.0,
            "observer_poll_latency_ms": 8.0,
            "get_count_per_min": 0.0,
            "mutation_count_per_min": 0.0,
            "dashboard_rss_mb": 55.0,
        },
        sqlite_path=db,
        include_process_rss=False,
    )
    assert sample.grand_latency_ms == 12.5
    assert sample.commander_latency_ms is None
    assert sample.rag_mode == "shadow"
    assert sample.rag_selected_count == 0
    assert sample.loop_duration_ms == 40.0
    assert sample.get_count_per_min == 0.0
    assert sample.dashboard_rss_mb == 55.0
    assert sample.sqlite_size_mb is not None
    assert sample.sqlite_size_mb > 0
    assert sample.log_size_mb is None


def test_f017_f020_bounded_cadence_and_growth(tmp_path: Path) -> None:
    assert METRIC_GAP_TICKS == 500
    assert projected_50d_sample_rows() == 6000
    assert estimate_metric_table_mb() < 5.0

    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="none")
    state = ColonyState(game_tick=100, derived=DerivedMetrics(living_colonists=1, food_days=1.0))
    record_live_sample(ledger, state, run_id=run_id, timeline_id=None, extra={})
    record_live_sample(
        ledger,
        ColonyState(game_tick=400, derived=DerivedMetrics(living_colonists=1, food_days=1.0)),
        run_id=run_id,
        timeline_id=None,
        extra={},
    )
    early = ledger._conn.execute(  # noqa: SLF001
        "SELECT COUNT(*) AS n FROM dashboard_metric_samples WHERE run_id = ?",
        (run_id,),
    ).fetchone()["n"]
    assert early == 1
    record_live_sample(
        ledger,
        ColonyState(game_tick=700, derived=DerivedMetrics(living_colonists=1, food_days=1.1)),
        run_id=run_id,
        timeline_id=None,
        extra={},
    )
    later = ledger._conn.execute(  # noqa: SLF001
        "SELECT COUNT(*) AS n FROM dashboard_metric_samples WHERE run_id = ?",
        (run_id,),
    ).fetchone()["n"]
    ledger.close()
    assert later == 2


def test_f021_f023_projection_preserves_null_and_zero(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    record_live_sample(
        ledger,
        ColonyState(
            game_tick=1000,
            power={"current_power": 0.0, "total_consumption": 0.0},
            resources={"wealth": 0, "medicine": 0},
            derived=DerivedMetrics(living_colonists=1, food_days=0.0, hostile_count=0),
        ),
        run_id=run_id,
        timeline_id=None,
        extra={"ai_health": "hybrid"},
    )
    record_live_sample(
        ledger,
        ColonyState(
            game_tick=2000,
            power={"current_power": 100.0, "total_consumption": 40.0},
            resources={"wealth": 1200, "medicine": 3},
            derived=DerivedMetrics(living_colonists=2, food_days=1.5, hostile_count=0),
        ),
        run_id=run_id,
        timeline_id=None,
        extra={"ai_health": "hybrid"},
    )
    ledger.close()
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert len(state.metrics.samples) >= 2
    first, second = state.metrics.samples[0], state.metrics.samples[-1]
    assert first.power_margin == 0.0
    assert first.wealth == 0.0
    assert first.medicine == 0.0
    assert first.grand_latency_ms is None
    assert second.power_margin == 60.0
    assert second.wealth == 1200.0


def test_f018_single_sampler_path_no_second_loop() -> None:
    """F018: metric history stays on record_live_sample → record_metric_sample_if_due."""
    import rimplayer.dashboard.sampler as sampler_mod

    source = Path(sampler_mod.__file__).read_text(encoding="utf-8")
    assert "extract_metric_sample" in source
    assert "record_metric_sample_if_due" in source
    assert source.count("def record_live_sample") == 1
