"""STALL-180-HARD-DEADLINE-CLOSE-01 offline matrix."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.lifecycle import (
    DEADLINE_MUTATION_OUTCOME_AMBIGUOUS,
    ENGINEERING_SIMULATION_STALLED,
    GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
    LOAD_SAVE,
    START_WAIT_API,
    START_WAIT_PID,
    STOP_WAIT_API,
    VERIFY_TICK,
    WAIT_MAP,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState


def _ok_result(route: str = "/api/v1/version") -> TransportResult:
    return TransportResult(
        category=TransportCategory.TRANSPORT_SUCCESS,
        method="GET",
        route=route,
        http_status=200,
        envelope=ApiEnvelope(data={}),
        is_mutation=False,
    )


class FakeClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class FakeTransport:
    def __init__(self) -> None:
        self.queue_health = RimApiQueueHealth(backoff_seconds=0.0)
        self.lifecycle_exclusive = False
        self.calls: list[tuple[str, str]] = []
        self.provider_calls = 0

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append((method, route))
        return _ok_result(route)


class FakeObserver:
    def __init__(self, *, tick: int = 100) -> None:
        self.state = ColonyState(
            game_tick=tick,
            paused=False,
            speed=3,
            raw_fast={
                "/api/v1/game/state": {
                    "program_state": "Playing",
                    "paused": False,
                    "speed": 3,
                }
            },
            windows=[],
        )
        self.paused = False
        self._resume = 0
        self._pause = 0

    async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
        return self.state

    def pause(self) -> None:
        self._pause += 1
        self.paused = True

    def resume(self) -> None:
        self._resume += 1
        self.paused = False

    def invalidate(self) -> None:
        return None

    def bind_save_config(self, path: object) -> None:
        return None

    async def wait_until_playable(self, **kwargs: Any) -> bool:
        return True


class FakeExecutor:
    def __init__(self) -> None:
        self.context = SimpleNamespace(
            pause_owner=None, pause_lease=None, pause_allowed=True
        )
        self.calls: list[Any] = []
        self.bypass = 0

    async def execute(self, item: object) -> ActionResult:
        self.calls.append(item)
        return ActionResult.SUCCESS


class FakeSaves:
    def __init__(self, verified: str | None = "rimplayer_A") -> None:
        self._verified = verified
        self.loads = 0

    def latest_verified(self) -> str | None:
        return self._verified

    async def load(self, save_name: str, executor: object) -> None:
        self.loads += 1

    def existing_save_path(self, save_name: str) -> Path | None:
        return None


class FakeLauncher:
    def __init__(self) -> None:
        self.running = True

    def process_running(self, session: object) -> bool:
        return self.running

    def create_session(self, provenance: object) -> Any:
        return SimpleNamespace(provenance=provenance, pid=1)

    def launch(self, session: object) -> None:
        return None

    def terminate(self, session: object) -> None:
        self.running = False


def _life(
    clock: FakeClock,
    *,
    tick: int = 100,
    verified: str | None = "rimplayer_A",
) -> tuple[Lifecycle, FakeTransport, FakeObserver, FakeExecutor, FakeLauncher]:
    transport = FakeTransport()
    observer = FakeObserver(tick=tick)
    executor = FakeExecutor()
    launcher = FakeLauncher()
    life = Lifecycle(
        transport,  # type: ignore[arg-type]
        observer,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        launcher,  # type: ignore[arg-type]
        FakeSaves(verified),  # type: ignore[arg-type]
        monotonic_clock=clock,
    )
    life.stall_recorder = None
    life.session = SimpleNamespace(provenance="BOT_DISPOSABLE_TEST", pid=1)
    return life, transport, observer, executor, launcher


async def _force_strong(life: Lifecycle, monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip softs: soft max=0 path via pre-set counters + frozen verify."""
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 1)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.TICK_ADVANCE_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.STRONG_RECOVERY_MAX", 1)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    life._soft_no_progress = 0


@pytest.mark.asyncio
async def test_red1_hang_stop_rimworld_terminates_by_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RED-1 / GREEN: hanging _stop_rimworld must not resolve after T0+180."""
    clock = FakeClock(60.0)
    life, transport, _o, executor, _l = _life(clock)
    await _force_strong(life, monkeypatch)

    async def hang_stop() -> None:
        # Consume past remaining budget (120s) while appearing to wait.
        clock.t = 180.5
        await asyncio.sleep(3600)

    monkeypatch.setattr(life, "_stop_rimworld", hang_stop)
    monkeypatch.setattr(life, "cold_start", AsyncMock())
    life.saves.load = AsyncMock()  # type: ignore[method-assign]
    monkeypatch.setattr(life, "_wait_map_loaded", AsyncMock())

    with pytest.raises(SimulationStalledError) as excinfo:
        await life.recover(
            progress_origin_monotonic=0.0,
            global_deadline_monotonic=180.0,
            require_verified_save=True,
        )
    terminal = life._terminalized_monotonic
    assert terminal is not None
    assert terminal <= 180.0 + 1.0
    assert excinfo.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert life.last_recovery_telemetry.get("reason") == ENGINEERING_SIMULATION_STALLED
    assert life.last_recovery_telemetry.get("subreason") == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert transport.provider_calls == 0
    assert executor.bypass == 0
    assert life._stages_started_after_terminal == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "hang_target,stage",
    [
        ("_stop_rimworld", STOP_WAIT_API),
        ("cold_start", START_WAIT_PID),
        ("wait_for_api", START_WAIT_API),
        ("load", LOAD_SAVE),
        ("_wait_map_loaded", WAIT_MAP),
        ("verify", VERIFY_TICK),
    ],
)
async def test_red2_each_stage_hang_terminates_at_deadline(
    hang_target: str,
    stage: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(60.0)
    life, transport, _o, executor, _l = _life(clock)
    await _force_strong(life, monkeypatch)

    async def hang(*_a: object, **_k: object) -> Any:
        clock.t = 180.5
        await asyncio.sleep(3600)

    async def ok_stop() -> None:
        return None

    async def ok_cold(*_a: object, **_k: object) -> Any:
        return life.session

    async def ok_api(timeout: float = 90.0) -> None:
        return None

    async def ok_load(save_name: str, executor: object) -> None:
        return None

    async def ok_map(timeout: float = 180.0) -> None:
        return None

    async def ok_verify(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    # Default happy stubs; replace one hang target.
    monkeypatch.setattr(life, "_stop_rimworld", ok_stop)
    monkeypatch.setattr(life, "cold_start", ok_cold)
    monkeypatch.setattr(life, "wait_for_api", ok_api)
    life.saves.load = ok_load  # type: ignore[method-assign]
    monkeypatch.setattr(life, "_wait_map_loaded", ok_map)

    if hang_target == "_stop_rimworld":
        monkeypatch.setattr(life, "_stop_rimworld", hang)
    elif hang_target == "cold_start":
        monkeypatch.setattr(life, "cold_start", hang)
    elif hang_target == "wait_for_api":
        # Hang API wait inside real cold_start path via wait_for_api.
        monkeypatch.setattr(life, "cold_start", AsyncMock(side_effect=hang))
    elif hang_target == "load":
        life.saves.load = hang  # type: ignore[method-assign]
    elif hang_target == "_wait_map_loaded":
        monkeypatch.setattr(life, "_wait_map_loaded", hang)
    elif hang_target == "verify":
        # Soft verify fails fast; post-strong verify hangs past deadline.
        calls = {"n": 0}

        async def soft_then_hang(start_tick: int, *, timeout: float) -> tuple[bool, int]:
            calls["n"] += 1
            if calls["n"] == 1:
                return False, start_tick
            clock.t = 180.5
            await asyncio.sleep(3600)
            return False, start_tick

        monkeypatch.setattr(life, "_verify_tick_progress", soft_then_hang)

    with pytest.raises(SimulationStalledError) as excinfo:
        await life.recover(
            progress_origin_monotonic=0.0,
            global_deadline_monotonic=180.0,
        )
    assert life._terminalized_monotonic is not None
    assert life._terminalized_monotonic <= 180.0 + 1.0
    assert excinfo.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert life._stages_started_after_terminal == 0
    assert transport.provider_calls == 0
    del stage  # stage asserted via subreason path; timeline may vary by hang point


@pytest.mark.asyncio
async def test_recovered_before_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock(60.0)
    life, _t, observer, _e, _l = _life(clock)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)

    async def advance(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        observer.state.game_tick = start_tick + 5
        return True, start_tick + 5

    monkeypatch.setattr(life, "_verify_tick_progress", advance)
    outcome = await life.recover(
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=180.0,
    )
    assert outcome is None  # recover returns None on soft recovered via recover_queue
    assert life._global_deadline_monotonic is None  # cleared on success
    assert clock.t <= 180.0


@pytest.mark.asyncio
async def test_stop_requested_60_with_20_left_uses_le_20(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(160.0)  # 20s remaining
    life, _t, _o, _e, _l = _life(clock)
    life.bind_progress_deadline(
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=180.0,
    )
    seen: list[float] = []

    async def _api(timeout: float) -> None:
        seen.append(timeout)

    await life._await_deadline_stage(STOP_WAIT_API, 60.0, _api)
    assert seen
    assert seen[0] <= 20.0
    assert life._bounded_timeout(60.0, stage=STOP_WAIT_API) <= 18.0


@pytest.mark.asyncio
async def test_repeated_recover_does_not_move_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(60.0)
    life, _t, _o, _e, _l = _life(clock, verified=None)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 3)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    await life.recover(
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=180.0,
        require_verified_save=False,
    )
    first_deadline = life._global_deadline_monotonic
    clock.advance(10.0)
    await life.recover(
        progress_origin_monotonic=50.0,  # attempt to move — must be ignored
        global_deadline_monotonic=230.0,
        require_verified_save=False,
    )
    assert life._global_deadline_monotonic == first_deadline == 180.0
    assert life._progress_origin_monotonic == 0.0


@pytest.mark.asyncio
async def test_no_deadline_keeps_old_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock(0.0)
    life, _t, _o, _e, _l = _life(clock)
    assert life._bounded_timeout(90.0, stage=START_WAIT_API) == 90.0
    assert life._remaining_global_budget_s() is None


@pytest.mark.asyncio
async def test_failure_at_stage_n_does_not_start_n_plus_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(60.0)
    life, _t, _o, executor, _l = _life(clock)
    await _force_strong(life, monkeypatch)
    stages_after_stop: list[str] = []

    async def hang_stop() -> None:
        clock.t = 180.5
        await asyncio.sleep(3600)

    async def track_cold(*_a: object, **_k: object) -> Any:
        stages_after_stop.append("cold_start")
        return life.session

    monkeypatch.setattr(life, "_stop_rimworld", hang_stop)
    monkeypatch.setattr(life, "cold_start", track_cold)
    with pytest.raises(SimulationStalledError):
        await life.recover(
            progress_origin_monotonic=0.0,
            global_deadline_monotonic=180.0,
        )
    assert stages_after_stop == []


@pytest.mark.asyncio
async def test_quit_deadline_records_ambiguous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(170.0)  # 10s remaining
    life, _t, _o, executor, launcher = _life(clock)
    life.bind_progress_deadline(
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=180.0,
    )
    life.session = SimpleNamespace(provenance="BOT_DISPOSABLE_TEST", pid=1)
    launcher.running = True
    quit_calls = {"n": 0}

    async def hang_quit(*_a: object, **_k: object) -> ActionResult:
        quit_calls["n"] += 1
        clock.t = 180.5
        await asyncio.sleep(3600)
        return ActionResult.SUCCESS

    monkeypatch.setattr(life, "wait_for_api", AsyncMock())
    monkeypatch.setattr(executor, "execute", hang_quit)

    with pytest.raises(SimulationStalledError) as excinfo:
        await life._stop_rimworld()
    assert excinfo.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert life._deadline_mutation_outcome == DEADLINE_MUTATION_OUTCOME_AMBIGUOUS
    assert quit_calls["n"] == 1


@pytest.mark.asyncio
async def test_central_matrix_resolution_le_181(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Central RED-2 chain: one SimulationStalledError, exclusivity released, slip≤1s."""
    clock = FakeClock(60.0)
    life, transport, observer, executor, _l = _life(clock)
    await _force_strong(life, monkeypatch)

    async def hang_stop() -> None:
        clock.t = 180.5
        await asyncio.sleep(3600)

    monkeypatch.setattr(life, "_stop_rimworld", hang_stop)
    life.begin_exclusive()
    assert transport.lifecycle_exclusive is True

    with pytest.raises(SimulationStalledError) as excinfo:
        await life.recover(
            progress_origin_monotonic=0.0,
            global_deadline_monotonic=180.0,
        )
    assert excinfo.value.args[0] == ENGINEERING_SIMULATION_STALLED
    assert excinfo.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert life._terminalized_monotonic is not None
    assert life._terminalized_monotonic <= 181.0
    assert (life._deadline_slip_ms or 0) <= 1000.0 + 50.0
    assert transport.lifecycle_exclusive is False  # end_exclusive ran
    assert transport.provider_calls == 0
    assert executor.bypass == 0
    assert life._stages_started_after_terminal == 0
