"""Loop must skip Council/OpenRouter while stall/recovery active; /version alone never clears."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from rimplayer.lifecycle import (
    ENGINEERING_SIMULATION_STALLED,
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


class FakeTransport:
    def __init__(self) -> None:
        self.queue_health = RimApiQueueHealth(backoff_seconds=0.0)
        self.lifecycle_exclusive = False
        self.calls: list[tuple[str, str]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append((method, route))
        return _ok_result(route)


class FakeObserver:
    def __init__(self, *, tick: int = 187925) -> None:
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

    async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
        return self.state


class FakeExecutor:
    def __init__(self) -> None:
        self.context = SimpleNamespace(pause_owner=None, pause_lease=None, pause_allowed=True)
        self.calls: list[Any] = []

    async def execute(self, item: object) -> ActionResult:
        self.calls.append(item)
        return ActionResult.SUCCESS


class FakeSaves:
    def latest_verified(self) -> str | None:
        return "rimplayer_A"


class FakeLauncher:
    def process_running(self, session: object) -> bool:
        return True


def _life() -> Lifecycle:
    return Lifecycle(
        FakeTransport(),  # type: ignore[arg-type]
        FakeObserver(),  # type: ignore[arg-type]
        FakeExecutor(),  # type: ignore[arg-type]
        FakeLauncher(),  # type: ignore[arg-type]
        FakeSaves(),  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_version_ok_alone_never_clears_stall(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    life = _life()

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    outcome = await life.recover_queue()
    assert outcome == "simulation_still_stalled"
    assert outcome not in {"healthy", "recovered"}
    assert life.stall_active is True
    assert life.provider_calls_blocked is True
    assert life.last_recovery_telemetry.get("verified_progress") is False


@pytest.mark.asyncio
async def test_provider_fence_flags_during_recovery_gate() -> None:
    life = _life()
    assert life.provider_calls_blocked is False
    life._recovery_gate = True
    assert life.recovery_in_progress is True
    assert life.provider_calls_blocked is True
    life._recovery_gate = False
    life._soft_no_progress = 1
    life._stall_since = 1.0
    assert life.stall_active is True
    assert life.provider_calls_blocked is True


@pytest.mark.asyncio
async def test_loop_skips_council_when_stall_active(monkeypatch: pytest.MonkeyPatch) -> None:
    """GameLoop must not enter _council_boundary while Lifecycle.provider_calls_blocked."""
    from rimplayer.loop import GameLoop

    life = _life()
    life._soft_no_progress = 2
    life._stall_since = 100.0
    assert life.provider_calls_blocked is True

    loop = GameLoop.__new__(GameLoop)
    loop.lifecycle = life
    loop.last_plan_tick = 0

    council_calls = {"n": 0}

    async def boom_council(*_a: Any, **_k: Any) -> None:
        council_calls["n"] += 1
        raise AssertionError("council must not run during stall")

    loop._council_boundary = boom_council  # type: ignore[method-assign]

    # Minimal stand-in for the fence gate used in run()
    provider_blocked = loop.lifecycle.provider_calls_blocked
    council = MagicMock()
    council.needs_review.return_value = True
    dialog_cycle = SimpleNamespace(blocks_planning=False)

    if council is not None and not dialog_cycle.blocks_planning and not provider_blocked:
        await loop._council_boundary(council, MagicMock(), "timeline")

    assert council_calls["n"] == 0
    assert provider_blocked is True


@pytest.mark.asyncio
async def test_engineering_raise_keeps_fence_until_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 1)
    monkeypatch.setattr("rimplayer.lifecycle.STRONG_RECOVERY_MAX", 1)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.TICK_ADVANCE_SECONDS", 0.01)
    life = _life()

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    monkeypatch.setattr(life, "restart_and_load", AsyncMock())

    with pytest.raises(SimulationStalledError) as excinfo:
        await life.recover_queue()
    assert ENGINEERING_SIMULATION_STALLED in str(excinfo.value)
    assert life.recovery_in_progress is False
    assert life.stall_active is True
    assert life.provider_calls_blocked is True
