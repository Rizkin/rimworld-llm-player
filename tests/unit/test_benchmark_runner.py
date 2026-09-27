from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.benchmark import BenchmarkLock, BenchmarkResult, load_lock, load_progress, write_progress
from rimplayer.benchmark_runner import BenchmarkRunner
from rimplayer.config import Settings
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import (
    ActionResult,
    ApiEnvelope,
    EngineeringFailure,
    GameplayOutcome,
    LifecyclePhase,
    TransportCategory,
    TransportResult,
)
from rimplayer.state import ColonyState, ObservationProvenance, compute_derived


def _grid() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = [
        {
            "id": 10,
            "biome": "TemperateForest",
            "temperature": 16.0,
            "rainfall": 1200.0,
            "hilliness": "Flat",
        },
        {
            "id": 11,
            "biome": "TemperateForest",
            "temperature": 18.0,
            "rainfall": 1100.0,
            "hilliness": "Flat",
        },
        {
            "id": 20,
            "biome": "AridShrubland",
            "temperature": 22.0,
            "rainfall": 250.0,
            "hilliness": "Flat",
        },
        {
            "id": 25,
            "biome": "Desert",
            "temperature": 28.0,
            "rainfall": 120.0,
            "hilliness": "Flat",
        },
        {
            "id": 30,
            "biome": "BorealForest",
            "temperature": -6.0,
            "rainfall": 700.0,
            "hilliness": "SmallHills",
        },
        {
            "id": 40,
            "biome": "ExtremeDesert",
            "temperature": 42.0,
            "rainfall": 80.0,
            "hilliness": "Mountainous",
        },
        {
            "id": 60,
            "biome": "Tundra",
            "temperature": -12.0,
            "rainfall": 90.0,
            "hilliness": "Flat",
        },
        {
            "id": 70,
            "biome": "TropicalRainforest",
            "temperature": 28.0,
            "rainfall": 3000.0,
            "hilliness": "Flat",
        },
        {
            "id": 80,
            "biome": "IceSheet",
            "temperature": -25.0,
            "rainfall": 50.0,
            "hilliness": "Flat",
        },
    ]
    for offset in range(40):
        rows.append(
            {
                "id": 200 + offset,
                "biome": "TemperateForest",
                "temperature": 15.0 + (offset % 5),
                "rainfall": 900.0 + offset * 20,
                "hilliness": "Flat",
            }
        )
    return rows


@pytest.mark.asyncio
async def test_benchmark_runner_locks_and_counts_every_attempt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        world_seed="live-seed",
        starting_tile="10",
        day=15,
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"edible_nutrition": 40},
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=1000, fresh=True
        ),
    )
    state.derived = compute_derived(state)
    started: list[str] = []
    run_ids: list[str] = []

    class FakeTransport:
        route_counts: dict[str, int] = {}
        parser_errors = 0

        async def request(self, method: str, route: str, **_kwargs: object) -> TransportResult:
            data: object = []
            if route == "/api/v1/world/grid":
                data = _grid()
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=data),
            )

        def reset_request_stats(self) -> None:
            return None

    class FakeCache:
        dimensions = {"width": 250, "height": 250}
        tile: dict[str, object] | None = None
        fertility: object = None
        terrain: object = None
        defs: object = None

        async def ensure(self, *_args: object, **_kwargs: object) -> None:
            return None

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self.world_cache = FakeCache()
            self._sse_connected = False
            self.paused = False
            self.run_id = None
            self.timeline_id = None

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, **_kwargs: object) -> ColonyState:
            self.state.observation = ObservationProvenance(
                process_pid=11,
                observed_wall_time=1.0,
                observed_game_tick=self.state.game_tick,
                fresh=True,
            )
            return self.state

        async def poll_config(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_construction(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_strategic(self, **_kwargs: object) -> ColonyState:
            return self.state

        def bind_save_config(self, path: Path | None) -> None:
            return None

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

        async def start_new_colony(self, *, world_seed: str, starting_tile: str) -> ActionResult:
            started.append(starting_tile)
            state.world_seed = world_seed
            state.starting_tile = starting_tile
            state.game_tick = 900_000
            state.day = 15
            state.derived = compute_derived(state)
            return ActionResult.SUCCESS

        async def _wait_map_loaded(self, timeout: float = 180.0) -> None:
            return None

    class FakeContext:
        run_id = None
        timeline_id = None

    class FakeExecutor:
        mutation_attempts = 0
        last_api_error = None

        def __init__(self) -> None:
            self.arbiter = IntentArbiter()
            self.context = FakeContext()

        async def execute(self, item: ActionIntent | object) -> ActionResult:
            return ActionResult.SUCCESS

    class FakeSaves:
        run_id = None
        timeline_id = None

        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

        async def save(self, executor: object, tick: int, name: str | None = None) -> str:
            return name or "saved"

        async def load(self, name: str, executor: object) -> ActionResult:
            return ActionResult.ACCEPTED_PENDING

    class FakeWatchdog:
        pass

    async def fake_prepare(self: object, **kwargs: object) -> dict[str, object]:
        tile = kwargs["tile"]
        assert isinstance(tile, dict)
        tile_id = str(tile["id"])
        started.append(tile_id)
        state.starting_tile = tile_id
        state.game_tick = 1000
        state.day = 0
        state.derived = compute_derived(state)
        return {
            "ok": True,
            "climate": kwargs["climate"],
            "tile_id": tile_id,
            "start_result": ActionResult.SUCCESS.value,
            "start_tick": 1000,
            "start_pid": 11,
            "start_population": 3,
            "day_start": 0,
            "day0_setup_preserved": True,
        }

    async def fake_loop_run(self: object, *, max_days: int | None = None) -> dict[str, object]:
        run_id = f"run-{len(run_ids)}"
        timeline_id = f"tl-{len(run_ids)}"
        run_ids.append(run_id)
        state.game_tick = 900_000
        state.day = int(max_days or 15)
        state.derived = compute_derived(state)
        class _Stats:
            cycles = 1

        class _Council:
            stats = _Stats()

        self._council = _Council()  # type: ignore[attr-defined]
        return {
            "run_id": run_id,
            "timeline_id": timeline_id,
            "day": state.day,
            "start_day": 0,
            "max_days": max_days,
            "population": state.derived.living_colonists,
            "food_days": state.derived.food_days,
            "needle_schedule": {"scheduled_calls": 2},
            "grand_strategy": None,
            "strategic_epochs": None,
        }

    monkeypatch.setattr("rimplayer.benchmark_runner.rimworld_pid", lambda: 11)
    monkeypatch.setattr(
        "rimplayer.day0_start.Day0StartRunner.prepare_climate_colony",
        fake_prepare,
    )
    monkeypatch.setattr("rimplayer.benchmark_runner.GameLoop.run", fake_loop_run)
    artifacts = tmp_path / "artifacts"
    settings = Settings(ai_mode="hybrid", council_enabled=True, artifacts_dir=artifacts)
    ledger = Ledger(tmp_path / "bench.sqlite3")
    runner = BenchmarkRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
        watchdog=FakeWatchdog(),  # type: ignore[arg-type]
    )
    report = await runner.run(runs=4, random_tiles=True, rng_seed=0, days=15)
    assert report["ok"] is True
    assert report["locked"] is True
    assert report["attempts"] == 4
    assert len(report["runs"]) == 4
    assert len(set(started)) == 4
    assert len(set(run_ids)) == 4
    assert report["runtime_ai_mode"] == "hybrid"
    assert report["runtime_strategy_system"] == "GUARDIAN_COUNCIL"
    assert report["uses_production_gameloop"] is True
    assert report["long_running_loop_expected"] is True
    assert report["legacy_lock_architecture_override_ignored"] is True
    assert all(row["outcome"] == GameplayOutcome.HEALTHY_COLONY_PASS.value for row in report["runs"])
    assert all(row.get("run_id") for row in report["runs"])
    assert all(row.get("timeline_id") for row in report["runs"])
    assert load_lock(settings) is not None
    progress = load_progress(settings)
    assert progress is not None
    assert progress["attempts"] == 4
    assert "in_flight" not in progress
    ledger.close()


@pytest.mark.asyncio
async def test_benchmark_refuses_production_ai_mode_none(tmp_path: Path) -> None:
    settings = Settings(ai_mode="none", artifacts_dir=tmp_path / "artifacts")
    ledger = Ledger(tmp_path / "bench_none.sqlite3")
    runner = BenchmarkRunner(
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
    )
    report = await runner.run(runs=12, random_tiles=True, register_only=True)
    assert report["ok"] is False
    assert report["reason"] == "production_ai_mode_is_none"
    ledger.close()


@pytest.mark.asyncio
async def test_benchmark_resumes_legacy_none_lock_without_rewrite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rimplayer.benchmark import write_lock

    artifacts = tmp_path / "artifacts"
    settings = Settings(ai_mode="hybrid", council_enabled=True, artifacts_dir=artifacts)
    assignments = [
        {
            "index": i,
            "climate": climate,
            "tile_id": str(10 + i),
            "biome": "TemperateForest",
            "temperature": 16.0,
            "rainfall": 1000.0,
            "hilliness": "Flat",
            "match": "absolute",
        }
        for i, climate in enumerate(
            [
                "temperate",
                "tropical",
                "arid",
                "desert",
                "boreal",
                "tundra",
                "extreme_hot_resource_poor",
                "extreme_cold_resource_poor",
                "temperate",
                "tropical",
                "arid",
                "desert",
            ]
        )
    ]
    lock = BenchmarkLock(
        code_commit="frozen",
        configuration={
            "ai_mode": "none",
            "days": 15,
            "play_speed": 3,
            "sse": False,
            "god_mode": False,
            "rng_seed": 1855573211,
            "world_seed": "backgammon",
            "random_tiles": True,
            "climates": [],
            "assignments": assignments,
        },
        ai_mode="none",
        needle_version="3",
        needle_weights="heuristic-runtime",
        cloud_model="qwen/qwen3.7-flash",
        storyteller="Randy",
        difficulty="Medium",
        tile_selection_rules="test",
        success_criteria={},
        n=12,
    )
    write_lock(lock, settings, series=4)
    before = (artifacts / "runs" / "series4" / "benchmark_lock.json").read_text(encoding="utf-8")

    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        world_seed="backgammon",
        starting_tile="10",
        day=1,
        pawns=[{"id": 1}],
        resources={"edible_nutrition": 40},
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=1000, fresh=True
        ),
    )
    state.derived = compute_derived(state)

    class FakeTransport:
        route_counts: dict[str, int] = {}
        parser_errors = 0

        async def request(self, method: str, route: str, **_kwargs: object) -> TransportResult:
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=_grid()),
            )

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self._sse_connected = False

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_config(self, **_kwargs: object) -> ColonyState:
            return self.state

        def bind_save_config(self, path: Path | None) -> None:
            return None

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

    monkeypatch.setattr("rimplayer.benchmark_runner.rimworld_pid", lambda: 11)
    ledger = Ledger(tmp_path / "bench_resume.sqlite3")
    runner = BenchmarkRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
        watchdog=object(),  # type: ignore[arg-type]
    )
    report = await runner.run(runs=12, random_tiles=True, register_only=True)
    assert report["ok"] is True
    assert report["lock_resumed"] is True
    assert report["lock_rewritten"] is False
    assert report["lock_ai_mode"] == "none"
    assert report["runtime_ai_mode"] == "hybrid"
    assert report["assignments"][0]["tile_id"] == "10"
    after = (artifacts / "runs" / "series4" / "benchmark_lock.json").read_text(encoding="utf-8")
    assert after == before
    ledger.close()


@pytest.mark.asyncio
async def test_benchmark_register_only_locks_without_attempts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        world_seed="live-seed",
        starting_tile="10",
        day=1,
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"edible_nutrition": 40},
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=1000, fresh=True
        ),
    )
    state.derived = compute_derived(state)
    started: list[str] = []

    class FakeTransport:
        route_counts: dict[str, int] = {}
        parser_errors = 0

        async def request(self, method: str, route: str, **_kwargs: object) -> TransportResult:
            data: object = []
            if route == "/api/v1/world/grid":
                data = _grid()
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=data),
            )

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self._sse_connected = False

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_config(self, **_kwargs: object) -> ColonyState:
            return self.state

        def bind_save_config(self, path: Path | None) -> None:
            return None

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

    async def fake_prepare(self: object, **kwargs: object) -> dict[str, object]:
        started.append("should_not_run")
        return {"ok": False}

    monkeypatch.setattr("rimplayer.benchmark_runner.rimworld_pid", lambda: 11)
    monkeypatch.setattr(
        "rimplayer.day0_start.Day0StartRunner.prepare_climate_colony",
        fake_prepare,
    )
    artifacts = tmp_path / "artifacts"
    settings = Settings(ai_mode="hybrid", council_enabled=True, artifacts_dir=artifacts)
    ledger = Ledger(tmp_path / "bench_register.sqlite3")
    runner = BenchmarkRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
        watchdog=object(),  # type: ignore[arg-type]
    )
    report = await runner.run(runs=12, random_tiles=True, rng_seed=42, register_only=True)
    assert report["ok"] is True
    assert report["locked"] is True
    assert report["register_only"] is True
    assert report["reason"] == "registered_not_started"
    assert report["attempts"] == 0
    assert started == []
    assert len(report["assignments"]) == 12
    lock = load_lock(settings, series=4)
    assert lock is not None
    assert lock["n"] == 12
    assert lock["configuration"]["rng_seed"] == 42
    assert lock["ai_mode"] == "hybrid"
    series_path = artifacts / "runs" / "series4" / "SERIES.json"
    assert series_path.is_file()
    progress = load_progress(settings, series=4)
    assert progress is not None
    assert progress["attempts"] == 0
    ledger.close()


def test_interrupted_attempt_is_counted_not_rerolled(tmp_path: Path) -> None:
    settings = Settings(ai_mode="hybrid", artifacts_dir=tmp_path / "artifacts")
    ledger = Ledger(tmp_path / "bench.sqlite3")
    runner = BenchmarkRunner(
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
    )
    assignments = [
        {"index": 0, "climate": "temperate", "tile_id": "10"},
        {"index": 1, "climate": "tropical", "tile_id": "70"},
        {"index": 2, "climate": "arid", "tile_id": "20"},
    ]
    write_progress(
        {
            "runs": [
                {
                    "index": 0,
                    "tile_id": "10",
                    "outcome": GameplayOutcome.COLONY_WIPE.value,
                    "classified_outcome": GameplayOutcome.COLONY_WIPE.value,
                    "ended": True,
                    "population": 0,
                    "food_days": 0.0,
                }
            ],
            "in_flight": {"index": 1, "climate": "tropical", "tile_id": "70"},
        },
        settings,
    )
    result = BenchmarkResult(lock=_lock())
    restored = runner._restore_progress(result, assignments)
    assert restored == 2
    assert result.attempts == 2
    assert result.runs[1]["tile_id"] == "70"
    assert result.runs[1]["failure"] == EngineeringFailure.OTHER_CLASSIFIED.value
    assert result.runs[1]["unclassified"] is False
    assert result.engineering == 1
    ledger.close()


@pytest.mark.asyncio
async def test_dead_rimworld_is_recovered_then_counted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(ai_mode="hybrid", artifacts_dir=tmp_path / "artifacts")
    ledger = Ledger(tmp_path / "bench.sqlite3")
    cold_starts: list[str] = []
    alive = {"pid": None}

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            cold_starts.append("cold")
            alive["pid"] = 99

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    runner = BenchmarkRunner(
        object(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
    )
    monkeypatch.setattr("rimplayer.benchmark_runner.rimworld_pid", lambda: alive["pid"])
    result = BenchmarkResult(lock=_lock())
    assert await runner._ensure_game_alive(result) is True
    assert cold_starts == ["cold"]
    assert result.restarts == 1
    assert await runner._ensure_game_alive(result) is True
    assert cold_starts == ["cold"]
    ledger.close()


@pytest.mark.asyncio
async def test_unrecoverable_rimworld_stops_instead_of_burning_attempts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(ai_mode="hybrid", artifacts_dir=tmp_path / "artifacts")
    ledger = Ledger(tmp_path / "bench.sqlite3")

    class DeadLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    runner = BenchmarkRunner(
        object(),  # type: ignore[arg-type]
        DeadLife(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        settings,
    )
    monkeypatch.setattr("rimplayer.benchmark_runner.rimworld_pid", lambda: None)
    result = BenchmarkResult(lock=_lock())
    assert await runner._ensure_game_alive(result) is False
    assert result.attempts == 0
    ledger.close()


def _lock() -> BenchmarkLock:
    return BenchmarkLock(
        code_commit="test",
        configuration={},
        ai_mode="none",
        needle_version="3",
        needle_weights="heuristic-runtime",
        cloud_model=None,
        storyteller="Randy",
        difficulty="Medium",
        tile_selection_rules="test",
        success_criteria={},
        n=3,
    )
