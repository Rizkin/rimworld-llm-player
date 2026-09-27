"""Offline recovery: /version alone is never RECOVERED; soft/strong caps; no provider calls."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.lifecycle import (
    ENGINEERING_SIMULATION_STALLED,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState


def _ok_result(route: str = "/api/v1/version", data: object | None = None) -> TransportResult:
    return TransportResult(
        category=TransportCategory.TRANSPORT_SUCCESS,
        method="GET",
        route=route,
        http_status=200,
        envelope=ApiEnvelope(data=data) if data is not None else None,
        is_mutation=False,
    )


def _fail_result(route: str = "/api/v1/version") -> TransportResult:
    return TransportResult(
        category=TransportCategory.NETWORK_FAILURE,
        method="GET",
        route=route,
        error_message="connection refused",
        is_mutation=False,
    )


class FakeTransport:
    def __init__(self, *, version_ok: bool = True) -> None:
        self.queue_health = RimApiQueueHealth(backoff_seconds=0.0)
        self.lifecycle_exclusive = False
        self.version_ok = version_ok
        self.calls: list[tuple[str, str]] = []
        self.provider_calls = 0

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append((method, route))
        if route == "/api/v1/version":
            return _ok_result(route) if self.version_ok else _fail_result(route)
        return _ok_result(route)


class FakeObserver:
    def __init__(self, *, tick: int = 187925, paused: bool = False, speed: int = 1) -> None:
        self.state = ColonyState(
            game_tick=tick,
            paused=paused,
            speed=speed,
            raw_fast={
                "/api/v1/game/state": {
                    "program_state": "Playing",
                    "paused": paused,
                    "speed": speed,
                }
            },
            windows=[],
        )
        self.paused = False
        self.polls = 0

    async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
        self.polls += 1
        return self.state

    def advance(self, delta: int = 10) -> None:
        self.state.game_tick += delta


class FakeExecutor:
    def __init__(self) -> None:
        self.context = SimpleNamespace(pause_owner=None, pause_lease=None, pause_allowed=True)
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


class FakeLauncher:
    def process_running(self, session: object) -> bool:
        return True


def _life(
    *,
    tick: int = 187925,
    paused: bool = False,
    speed: int = 1,
    version_ok: bool = True,
    verified: str | None = "rimplayer_A",
) -> tuple[Lifecycle, FakeTransport, FakeObserver, FakeExecutor]:
    transport = FakeTransport(version_ok=version_ok)
    observer = FakeObserver(tick=tick, paused=paused, speed=speed)
    executor = FakeExecutor()
    life = Lifecycle(
        transport,  # type: ignore[arg-type]
        observer,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        FakeLauncher(),  # type: ignore[arg-type]
        FakeSaves(verified),  # type: ignore[arg-type]
    )
    # Existing recovery proofs stay free of filesystem black-box side effects.
    life.stall_recorder = None
    return life, transport, observer, executor


@pytest.mark.asyncio
async def test_version_ok_and_tick_advancing_is_recovered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.05)
    life, transport, observer, executor = _life(tick=100, paused=False, speed=3)

    async def verify(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        observer.advance(5)
        return True, observer.state.game_tick

    monkeypatch.setattr(life, "_verify_tick_progress", verify)
    outcome = await life.recover_queue()
    assert outcome == "recovered"
    assert transport.calls[0] == ("GET", "/api/v1/version")
    assert life.last_recovery_telemetry.get("verified_progress") is True
    assert executor.bypass == 0
    assert transport.provider_calls == 0


@pytest.mark.asyncio
async def test_version_ok_frozen_no_pause_not_recovered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.05)
    life, _transport, _observer, _executor = _life(tick=187925, paused=False, speed=3)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    outcome = await life.recover_queue()
    assert outcome == "simulation_still_stalled"
    assert outcome != "healthy"
    assert life.last_recovery_telemetry.get("verified_progress") is False
    assert life._soft_no_progress == 1


@pytest.mark.asyncio
async def test_controller_owned_pause_released_then_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.05)
    life, _transport, observer, executor = _life(tick=50, paused=True, speed=0)
    executor.context.pause_owner = "LIFECYCLE"

    async def after_unpause(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        observer.advance(3)
        return True, observer.state.game_tick

    monkeypatch.setattr(life, "_verify_tick_progress", after_unpause)
    outcome = await life.recover_queue()
    assert outcome == "recovered"
    assert any(getattr(c, "semantic", None) == "set_speed" for c in executor.calls)
    assert life.last_recovery_telemetry.get("recovery_level") == "soft_unpause"


@pytest.mark.asyncio
async def test_unknown_pause_not_unpaused(monkeypatch: pytest.MonkeyPatch) -> None:
    life, _transport, _observer, executor = _life(tick=187925, paused=True, speed=0)
    executor.context.pause_owner = None
    outcome = await life.recover_queue()
    assert outcome == "paused_unknown"
    assert executor.calls == []
    assert life._soft_no_progress == 1


@pytest.mark.asyncio
async def test_soft_then_strong_then_engineering(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.TICK_ADVANCE_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 2)
    monkeypatch.setattr("rimplayer.lifecycle.STRONG_RECOVERY_MAX", 1)
    life, _transport, _observer, _executor = _life(tick=187925, paused=False, speed=3)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    restarts = {"n": 0}

    async def fake_restart(save_name: str) -> None:
        restarts["n"] += 1

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    monkeypatch.setattr(life, "restart_and_load", fake_restart)

    assert await life.recover_queue() == "simulation_still_stalled"
    with pytest.raises(SimulationStalledError):
        await life.recover_queue()
    assert restarts["n"] == 1
    assert life.last_recovery_telemetry.get("reason") == ENGINEERING_SIMULATION_STALLED


@pytest.mark.asyncio
async def test_transport_dead_path_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    life, transport, _observer, executor = _life(version_ok=False)
    reloaded = {"n": 0}

    async def fake_reload(save_name: str) -> bool:
        reloaded["n"] += 1
        return True

    async def fake_wait(timeout: float = 30.0) -> None:
        return None

    monkeypatch.setattr(life, "_try_map_reload", fake_reload)
    monkeypatch.setattr(life, "wait_for_api", fake_wait)
    life.session = object()
    outcome = await life.recover_queue()
    assert outcome == "reloaded"
    assert reloaded["n"] == 1
    assert transport.calls[0] == ("GET", "/api/v1/version")
    assert executor.bypass == 0


@pytest.mark.asyncio
async def test_frozen_187925_never_loops_as_recovered(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reproduce Gate9B stall: version 200 + frozen tick must not return recovered/healthy."""
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 3)
    monkeypatch.setattr("rimplayer.lifecycle.TICK_ADVANCE_SECONDS", 0.01)
    life, transport, _observer, executor = _life(tick=187925, paused=True, speed=0)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, 187925

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    monkeypatch.setattr(life, "restart_and_load", AsyncMock())

    outcomes: list[str] = []
    for _ in range(2):
        outcomes.append(await life.recover_queue())
    assert "healthy" not in outcomes
    assert "recovered" not in outcomes
    assert all(o == "paused_unknown" for o in outcomes)
    with pytest.raises(SimulationStalledError):
        await life.recover_queue()
    assert transport.provider_calls == 0
    assert executor.bypass == 0


@pytest.mark.asyncio
async def test_recover_raises_engineering_after_stall(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 2)
    monkeypatch.setattr("rimplayer.lifecycle.STRONG_RECOVERY_MAX", 1)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.TICK_ADVANCE_SECONDS", 0.01)
    life, _t, _o, _e = _life(tick=187925, paused=True, speed=0)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    monkeypatch.setattr(life, "restart_and_load", AsyncMock())
    await life.recover()  # soft 1: paused_unknown
    with pytest.raises(SimulationStalledError):
        await life.recover()  # soft 2 → strong → engineering
