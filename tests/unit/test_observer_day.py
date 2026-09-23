from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.config import Settings
from rimplayer.observer import game_is_playable
from rimplayer.observer_day import ObserverDayRunner, cadenced_fast_routes
from rimplayer.state import ColonyState, DerivedMetrics, ObservationProvenance


def test_game_is_playable_rejects_map_initializing() -> None:
    assert game_is_playable({"program_state": "MapInitializing", "map_count": 1}) is False
    assert (
        game_is_playable(
            {
                "program_state": "Playing",
                "current_view": "Map",
                "map_count": 1,
                "colonist_count": 3,
            }
        )
        is True
    )
    assert game_is_playable({"program_state": "Entry"}) is False


def test_cadenced_fast_routes_are_a_subset() -> None:
    first = cadenced_fast_routes(1)
    fourth = cadenced_fast_routes(4)
    eighth = cadenced_fast_routes(8)
    assert [item[1] for item in first] == [
        "/api/v1/game/state",
        "/api/v1/datetime",
        "/api/v1/colonists/positions",
    ]
    assert "/api/v1/colonists" in [item[1] for item in fourth]
    assert "/api/v1/map/weather" in [item[1] for item in eighth]


@pytest.mark.asyncio
async def test_observer_day_requires_zero_mutations(monkeypatch: pytest.MonkeyPatch) -> None:
    from rimplayer.models import LifecyclePhase

    tick = {"n": 1000}

    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        derived=DerivedMetrics(living_colonists=3),
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=99, observed_wall_time=1.0, observed_game_tick=1000, fresh=True
        ),
    )

    class FakeTransport:
        block_mutations = False
        route_counts: dict[str, int] = {}
        mutation_requests = 0
        parser_errors = 0
        max_concurrent_reads = 1

        def reset_request_stats(self) -> None:
            self.route_counts = {"/api/v1/game/state": 0}
            self.mutation_requests = 0
            self.parser_errors = 0
            self.max_concurrent_reads = 1

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self._sse_connected = False
            self.paused = False

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, *, lifecycle: bool = False, routes: object = None) -> ColonyState:
            tick["n"] += 50
            self.state.game_tick = tick["n"]
            self.state.observation = ObservationProvenance(
                process_pid=99,
                observed_wall_time=1.0,
                observed_game_tick=tick["n"],
                fresh=True,
            )
            self.state.derived = DerivedMetrics(living_colonists=3)
            self.transport.route_counts["/api/v1/game/state"] = (
                self.transport.route_counts.get("/api/v1/game/state", 0) + 1
            )
            return self.state

        async def poll_config(self, *, lifecycle: bool = False) -> ColonyState:
            return self.state

        def bind_save_config(self, path: Path | None) -> None:
            return None

    class FakeLife:
        async def attach_or_cold_start(self, provenance: object | None = None) -> None:
            return None

        async def wait_for_api(self, timeout: float = 90.0) -> None:
            return None

    class FakeExecutor:
        mutation_attempts = 0

        async def execute(self, intent: object) -> None:
            self.mutation_attempts += 1

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

    monkeypatch.setattr("rimplayer.observer_day.rimworld_pid", lambda: 99)
    runner = ObserverDayRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        Settings(),
    )
    report = await runner.run(days=1, poll_seconds=0.0, ticks_per_day=200)
    assert report["ok"] is True
    assert report["mutations"] == 0
    assert report["ticks_observed"] >= 200
    assert report["sse_required"] is False
    assert report["pid_bound"] is True
    assert "/api/v1/game/state" in report["route_counts"]


@pytest.mark.asyncio
async def test_observer_day_fails_if_executor_mutates(monkeypatch: pytest.MonkeyPatch) -> None:
    from rimplayer.models import LifecyclePhase

    state = ColonyState(
        game_tick=10,
        map_id=0,
        paused=False,
        derived=DerivedMetrics(living_colonists=3),
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=7, observed_wall_time=1.0, observed_game_tick=10, fresh=True
        ),
    )

    class FakeTransport:
        block_mutations = False
        route_counts: dict[str, int] = {}
        mutation_requests = 0
        parser_errors = 0
        max_concurrent_reads = 0

        def reset_request_stats(self) -> None:
            self.route_counts = {}
            self.mutation_requests = 0
            self.parser_errors = 0

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self._sse_connected = False

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, **_kwargs: object) -> ColonyState:
            self.state.game_tick += 500
            self.state.observation = ObservationProvenance(
                process_pid=7,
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

    class FakeExecutor:
        mutation_attempts = 1

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

    monkeypatch.setattr("rimplayer.observer_day.rimworld_pid", lambda: 7)
    runner = ObserverDayRunner(
        FakeObserver(),  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        Settings(),
    )
    report = await runner.run(days=1, poll_seconds=0.0, ticks_per_day=100)
    assert report["ok"] is False
    assert report["mutations"] == 1
