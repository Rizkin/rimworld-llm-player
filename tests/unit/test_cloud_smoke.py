from __future__ import annotations

from pathlib import Path

import pytest
from tools.validation.cloud_smoke import CloudSmokeRunner

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import Settings
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult, LifecyclePhase
from rimplayer.state import ColonyState, ObservationProvenance, compute_derived


@pytest.mark.asyncio
async def test_cloud_smoke_outage_continues_without_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = ColonyState(
        game_tick=200000,
        map_id=0,
        paused=False,
        world_seed="backgammon",
        starting_tile="100781",
        pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
        resources={"edible_nutrition": 20},
        research={"projects": [{"name": "RecurveBow"}, {"name": "Smithing"}]},
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=200000, fresh=True
        ),
    )
    state.derived = compute_derived(state)

    class FakeTransport:
        route_counts: dict[str, int] = {}
        parser_errors = 0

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
            self.state.game_tick += 30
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

        async def poll_strategic(self, force: bool = False, **_kwargs: object) -> ColonyState:
            return self.state

        def bind_save_config(self, path: Path | None) -> None:
            return None

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

        async def _wait_map_loaded(self, timeout: float = 180.0) -> None:
            return None

    class FakeExecutor:
        mutation_attempts = 0

        def __init__(self) -> None:
            self.arbiter = IntentArbiter()

        async def execute(self, item: ActionIntent | object) -> ActionResult:
            self.mutation_attempts += 1
            return ActionResult.ALREADY_SATISFIED

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

        async def save(self, executor: object, tick: int, name: str | None = None) -> str:
            return name or "saved"

        async def load(self, name: str, executor: object) -> ActionResult:
            return ActionResult.ACCEPTED_PENDING

    monkeypatch.setattr("tools.validation.cloud_smoke.rimworld_pid", lambda: 11)
    ledger = Ledger(tmp_path / "cloud.sqlite3")
    runner = CloudSmokeRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        Settings(ai_mode="cloud", cloud_enabled=True, openrouter_api_key=""),
    )
    report = await runner.run()
    assert report["outage"]["ok"] is True
    assert report["outage"]["escalation_reason"] == "cloud_unavailable"
    assert report["decision"]["reason"] == "missing_openrouter_api_key"
    assert report["ok"] is False
    assert report["sse_connected"] is False
    ledger.close()
