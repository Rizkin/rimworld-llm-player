from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.config import Settings
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult, LifecyclePhase
from rimplayer.replay import ReplayRunner, colonist_xz, named_zones, offset_rect
from rimplayer.state import ColonyState, DerivedMetrics, ObservationProvenance
from rimplayer.verification import zone_matches_name


def test_named_zones_match_label() -> None:
    zones = [{"id": 6, "label": "gate3_replay"}, {"id": 0, "label": "Home"}]
    assert [z["id"] for z in named_zones(zones, "gate3_replay")] == [6]
    assert zone_matches_name({"name": "gate3_replay"}, "gate3_replay") is True
    assert zone_matches_name({"label": "Home"}, "gate3_replay") is False


def test_colonist_xz_from_position() -> None:
    state = ColonyState(pawns=[{"id": 790, "position": {"x": 96, "y": 0, "z": 119}}])
    assert colonist_xz(state) == (96, 119)
    a, b = offset_rect(96, 119, 4, 1, 2)
    assert a == {"x": 100, "y": 0, "z": 120}
    assert b == {"x": 102, "y": 0, "z": 122}


@pytest.mark.asyncio
async def test_replay_runner_skips_second_write(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        pawns=[{"id": 790, "position": {"x": 96, "y": 0, "z": 119}}],
        derived=DerivedMetrics(living_colonists=1),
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
            self.route_counts = {}
            self.mutation_requests = 0
            self.parser_errors = 0

    class FakeObserver:
        def __init__(self) -> None:
            self.state = state
            self.transport = FakeTransport()
            self._sse_connected = False
            self.paused = False

        async def wait_until_playable(self, **_kwargs: object) -> bool:
            return True

        async def poll_fast(self, **_kwargs: object) -> ColonyState:
            self.state.observation = ObservationProvenance(
                process_pid=99,
                observed_wall_time=1.0,
                observed_game_tick=self.state.game_tick,
                fresh=True,
            )
            return self.state

        async def poll_config(self, **_kwargs: object) -> ColonyState:
            return self.state

        async def poll_construction(self, **_kwargs: object) -> ColonyState:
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
        last_api_error = None

        def __init__(self, observer: FakeObserver) -> None:
            self.observer = observer

        async def execute(self, item: object) -> ActionResult:
            self.mutation_attempts += 1
            body = getattr(item, "args", {}).get("body") or {}
            name = str(body.get("name") or "")
            if named_zones(self.observer.state.zones, name):
                return ActionResult.ALREADY_SATISFIED
            route = "/api/v1/map/zone/stockpile"
            self.observer.transport.route_counts[route] = (
                self.observer.transport.route_counts.get(route, 0) + 1
            )
            self.observer.state.zones = [{"id": 6, "label": name}]
            return ActionResult.ACCEPTED_PENDING

    class FakeSaves:
        def latest_verified(self) -> None:
            return None

        def existing_save_path(self, name: str) -> None:
            return None

    monkeypatch.setattr("rimplayer.replay.rimworld_pid", lambda: 99)
    observer = FakeObserver()
    ledger = Ledger(tmp_path / "replay.sqlite3")
    runner = ReplayRunner(
        observer,  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(observer),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        Settings(),
    )
    report = await runner.run(zone_appear_wait_s=0.0)
    assert report["ok"] is True
    assert report["same_key_result"] == "ALREADY_SATISFIED"
    assert report["equivalent_key_result"] == "ALREADY_SATISFIED"
    assert report["named_zone_count"] == 1
    assert report["stockpile_posts"] == 1
    assert report["rollback"]["pending_after"] == 0
    assert report["sse_required"] is False
    ledger.close()
