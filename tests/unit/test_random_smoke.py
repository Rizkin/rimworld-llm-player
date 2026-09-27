from __future__ import annotations

from pathlib import Path

import pytest
from tools.validation.random_smoke import RandomSmokeRunner

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import Settings
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult, ApiEnvelope, LifecyclePhase, TransportCategory, TransportResult
from rimplayer.state import ColonyState, ObservationProvenance, compute_derived
from rimplayer.tile_select import RANDOM_CLIMATES


@pytest.mark.asyncio
async def test_random_smoke_starts_each_climate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        world_seed="live-seed",
        starting_tile="10",
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"edible_nutrition": 20},
        research={"projects": [{"name": "RecurveBow"}, {"name": "Smithing"}]},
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
                data = [
                    {
                        "id": 10,
                        "biome": "TemperateForest",
                        "temperature": 16.0,
                        "rainfall": 1200.0,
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
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data=data),
            )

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
            return ActionResult.SUCCESS

        async def _wait_map_loaded(self, timeout: float = 180.0) -> None:
            return None

    class FakeExecutor:
        mutation_attempts = 0
        last_api_error = None

        def __init__(self) -> None:
            self.arbiter = IntentArbiter()

        async def execute(self, item: ActionIntent | object) -> ActionResult:
            return ActionResult.SUCCESS

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

        async def save(self, executor: object, tick: int, name: str | None = None) -> str:
            return name or "saved"

        async def load(self, name: str, executor: object) -> ActionResult:
            return ActionResult.ACCEPTED_PENDING

    monkeypatch.setattr("tools.validation.random_smoke.rimworld_pid", lambda: 11)
    ledger = Ledger(tmp_path / "random.sqlite3")
    runner = RandomSmokeRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        Settings(ai_mode="none"),
    )
    report = await runner.run(rng_seed=0)
    assert report["ok"] is True
    assert report["world_seed"] == "live-seed"
    assert set(report["climates"]) == set(RANDOM_CLIMATES)
    assert all(row["ok"] is True for row in report["climates"].values())
    assert len(started) == 8
    assert len(set(started)) == 8
    ledger.close()
