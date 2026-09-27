from __future__ import annotations

from pathlib import Path

import pytest
from tools.validation.combat_smoke import CombatSmokeRunner

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import Settings
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult, LifecyclePhase
from rimplayer.state import ColonyState, DerivedMetrics, ObservationProvenance


@pytest.mark.asyncio
async def test_combat_smoke_drill(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        world_seed="backgammon",
        starting_tile="89802",
        pawns=[{
            "id": 1,
            "position": {"x": 40, "z": 40},
            "is_drafted": False,
        }],
        derived=DerivedMetrics(living_colonists=3),
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=1000, fresh=True
        ),
    )

    class FakeTransport:
        route_counts: dict[str, int] = {}
        mutation_requests = 0
        parser_errors = 0

        def reset_request_stats(self) -> None:
            self.route_counts = {}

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
            self.state.game_tick += 40
            self.state.observation = ObservationProvenance(
                process_pid=11,
                observed_wall_time=1.0,
                observed_game_tick=self.state.game_tick,
                fresh=True,
            )
            self.state.derived = DerivedMetrics(living_colonists=3)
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

    observer = FakeObserver()

    class FakeExecutor:
        mutation_attempts = 0
        last_api_error = None
        last_response_data = None

        def __init__(self) -> None:
            self.arbiter = IntentArbiter()

        async def execute(self, item: ActionIntent | object) -> ActionResult:
            self.mutation_attempts += 1
            if not isinstance(item, ActionIntent):
                return ActionResult.ALREADY_SATISFIED
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft":
                pawn = observer.state.pawn(int(body.get("pawn_id") or 0))
                if pawn is not None:
                    pawn["is_drafted"] = bool(body.get("is_drafted"))
                self.arbiter.mark_submitted(item, observer.state.game_tick)
                return ActionResult.SUCCESS
            if item.kind == "goto":
                self.arbiter.mark_submitted(item, observer.state.game_tick)
                return ActionResult.ACCEPTED_PENDING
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

    monkeypatch.setattr("tools.validation.combat_smoke.rimworld_pid", lambda: 11)
    ledger = Ledger(tmp_path / "combat.sqlite3")
    runner = CombatSmokeRunner(
        observer,  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        Settings(),
    )
    report = await runner.run(poll_seconds=0.0, play_speed=3)
    assert report["ok"] is True
    assert report["suite"] == "combat"
    assert report["ai_mode"] == "none"
    assert report["planner_invoked"] is False
    assert report["god_mode"] is False
    assert report["demonstrated"]["draft"] is True
    assert report["demonstrated"]["movement"] is True
    assert report["demonstrated"]["ownership"] is True
    assert report["demonstrated"]["threat_clear"] is True
    assert report["demonstrated"]["undraft"] is True
    assert report["demonstrated"]["medical"] is True
    assert report["demonstrated"]["weapon_assignment"] is True
    assert report["hostiles_seen"] is False
    assert report["result_log"]["threat_clear"] == "no_hostiles_safe_window"
    ledger.close()


@pytest.mark.asyncio
async def test_combat_smoke_drill_without_live_draft_field(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = ColonyState(
        game_tick=1000,
        map_id=0,
        paused=False,
        world_seed="backgammon",
        starting_tile="89802",
        pawns=[{"id": 1, "name": "Freddy", "position": {"x": 40, "z": 40}}],
        derived=DerivedMetrics(living_colonists=1),
        lifecycle_phase=LifecyclePhase.MAP_LOADED,
        observation=ObservationProvenance(
            process_pid=11, observed_wall_time=1.0, observed_game_tick=1000, fresh=True
        ),
    )

    class FakeTransport:
        route_counts: dict[str, int] = {}
        mutation_requests = 0
        parser_errors = 0

        def reset_request_stats(self) -> None:
            self.route_counts = {}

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
            self.state.game_tick += 40
            self.state.observation = ObservationProvenance(
                process_pid=11,
                observed_wall_time=1.0,
                observed_game_tick=self.state.game_tick,
                fresh=True,
            )
            self.state.derived = DerivedMetrics(living_colonists=1)
            self.state.pawns = [{"id": 1, "name": "Freddy", "position": {"x": 40, "z": 40}}]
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

    observer = FakeObserver()

    class FakeExecutor:
        mutation_attempts = 0
        last_api_error = None
        last_response_data = None

        def __init__(self) -> None:
            self.arbiter = IntentArbiter()

        async def execute(self, item: ActionIntent | object) -> ActionResult:
            self.mutation_attempts += 1
            if not isinstance(item, ActionIntent):
                return ActionResult.ALREADY_SATISFIED
            if item.kind == "set_draft":
                self.arbiter.mark_submitted(item, observer.state.game_tick)
                return ActionResult.SUCCESS
            if item.kind == "goto":
                self.arbiter.mark_submitted(item, observer.state.game_tick)
                return ActionResult.ACCEPTED_PENDING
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

    monkeypatch.setattr("tools.validation.combat_smoke.rimworld_pid", lambda: 11)
    ledger = Ledger(tmp_path / "combat_omit.sqlite3")
    runner = CombatSmokeRunner(
        observer,  # type: ignore[arg-type]
        FakeLife(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
        ledger,
        MapAnalyst(),
        Settings(),
    )
    report = await runner.run(poll_seconds=0.0, play_speed=3)
    assert report["ok"] is True
    assert report["demonstrated"]["draft"] is True
    assert report["demonstrated"]["movement"] is True
    assert report["demonstrated"]["undraft"] is True
    assert report["result_log"]["undraft"] == "SUCCESS"
    ledger.close()
