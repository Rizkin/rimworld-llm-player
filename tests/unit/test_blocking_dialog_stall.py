"""RP2-019: force-pause/naming window is BLOCKING_DIALOG, not a restartable simulation stall."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.lifecycle import (
    BLOCKING_DIALOG_WAIT,
    GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
    INCIDENT_BLOCKING_DIALOG,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.progress_detector import ExclusionType, ProgressDetector, ProgressObservation
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState

NAMING = [{"window_type": "Dialog_NamePlayerFactionAndSettlement", "force_pause": True}]


class Clock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeTransport:
    def __init__(self) -> None:
        self.queue_health = RimApiQueueHealth(backoff_seconds=0.0)
        self.lifecycle_exclusive = False
        self.calls: list[tuple[str, str]] = []

    async def request(self, method: str, route: str, **_kw: Any) -> TransportResult:
        self.calls.append((method, route))
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(data={}),
            is_mutation=False,
        )


class FakeObserver:
    def __init__(self, windows: list[dict[str, Any]]) -> None:
        self.state = ColonyState(
            game_tick=258200,
            paused=True,
            speed=0,
            raw_fast={"/api/v1/game/state": {"program_state": "Playing", "paused": True}},
            windows=windows,
        )

    async def poll_fast(self, **_kw: Any) -> ColonyState:
        return self.state


class FakeExecutor:
    def __init__(self, owner: str | None = None) -> None:
        self.context = SimpleNamespace(pause_owner=owner, pause_lease=None, pause_allowed=True)
        self.calls: list[Any] = []

    async def execute(self, item: object) -> ActionResult:
        self.calls.append(item)
        return ActionResult.SUCCESS


def _life(
    windows: list[dict[str, Any]], *, owner: str | None = None, clock: Clock | None = None
) -> tuple[Lifecycle, FakeExecutor]:
    executor = FakeExecutor(owner)
    life = Lifecycle(
        FakeTransport(),  # type: ignore[arg-type]
        FakeObserver(windows),  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        SimpleNamespace(process_running=lambda _s: True),  # type: ignore[arg-type]
        SimpleNamespace(latest_verified=lambda: "rimplayer_A"),  # type: ignore[arg-type]
        monotonic_clock=clock,
    )
    life.stall_recorder = None
    return life, executor


@pytest.mark.asyncio
async def test_blocking_dialog_no_mutation_no_soft_no_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    life, executor = _life(NAMING)
    restart = AsyncMock()
    monkeypatch.setattr(life, "restart_and_load", restart)
    for _ in range(5):
        assert await life.recover_queue() == "blocking_dialog"
    assert executor.calls == []
    assert life._soft_no_progress == 0
    assert life._strong_attempts == 0
    restart.assert_not_awaited()
    assert life.incident_class == INCIDENT_BLOCKING_DIALOG
    tele = life.last_recovery_telemetry
    assert tele["recovery_level"] == "blocking_dialog"
    assert tele["blocking_dialog_types"] == ["Dialog_NamePlayerFactionAndSettlement"]


@pytest.mark.asyncio
async def test_blocking_dialog_even_with_controller_lease_not_unpaused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    life, executor = _life(NAMING, owner="BLOCKING_DIALOG")
    monkeypatch.setattr(life, "restart_and_load", AsyncMock())
    assert await life.recover_queue() == "blocking_dialog"
    assert executor.calls == []


@pytest.mark.asyncio
async def test_recover_returns_without_restart_until_deadline() -> None:
    clock = Clock(10.0)
    life, executor = _life(NAMING, clock=clock)
    restart = AsyncMock()
    life.restart_and_load = restart  # type: ignore[method-assign]
    for _ in range(3):
        await life.recover(progress_origin_monotonic=0.0, global_deadline_monotonic=180.0)
        clock.now += 30.0
    restart.assert_not_awaited()
    assert executor.calls == []
    clock.now = 180.0
    with pytest.raises(SimulationStalledError) as err:
        await life.recover(progress_origin_monotonic=0.0, global_deadline_monotonic=180.0)
    assert err.value.incident_class == INCIDENT_BLOCKING_DIALOG
    assert err.value.deadline_stage == BLOCKING_DIALOG_WAIT
    assert err.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert life.last_recovery_telemetry["incident_class"] == INCIDENT_BLOCKING_DIALOG
    restart.assert_not_awaited()


@pytest.mark.asyncio
async def test_paused_without_blocking_window_still_paused_unknown() -> None:
    life, executor = _life([{"window_type": "Window_Info", "force_pause": False}])
    assert await life.recover_queue() == "paused_unknown"
    assert executor.calls == []
    assert life.incident_class is None


@pytest.mark.asyncio
async def test_operator_lease_never_auto_resumed(monkeypatch: pytest.MonkeyPatch) -> None:
    life, executor = _life([], owner="OPERATOR")
    restart = AsyncMock()
    monkeypatch.setattr(life, "restart_and_load", restart)
    for _ in range(4):
        assert await life.recover_queue() == "operator_pause"
    assert executor.calls == []
    restart.assert_not_awaited()


def test_external_progress_releases_stale_deadline() -> None:
    life, _executor = _life(NAMING)
    life.bind_progress_deadline(progress_origin_monotonic=0.0, global_deadline_monotonic=180.0)
    life._incident_class = INCIDENT_BLOCKING_DIALOG
    assert life.stall_active
    life.note_external_progress(258300)
    assert not life.stall_active
    assert life.incident_class is None
    life.bind_progress_deadline(progress_origin_monotonic=500.0, global_deadline_monotonic=680.0)
    assert life._global_deadline_monotonic == 680.0


def test_external_progress_ignored_after_terminal() -> None:
    life, _executor = _life(NAMING)
    life.bind_progress_deadline(progress_origin_monotonic=0.0, global_deadline_monotonic=180.0)
    life._terminalized = True
    life.note_external_progress(1)
    assert life._global_deadline_monotonic == 180.0


def test_detector_force_pause_is_blocking_dialog_exclusion_not_controller_pause() -> None:
    det = ProgressDetector()
    det.observe(ProgressObservation(game_tick=1, monotonic=0.0, utc="t0"))
    diag = det.observe(
        ProgressObservation(
            game_tick=1, monotonic=5.0, utc="t1", paused=True, force_pause_dialog=True
        )
    )
    assert diag.exclusion_type == ExclusionType.BLOCKING_DIALOG.value
    assert diag.should_diagnose is False
    late = det.observe(
        ProgressObservation(
            game_tick=1, monotonic=61.0, utc="t2", paused=True, force_pause_dialog=True
        )
    )
    assert late.should_diagnose is True
    assert late.global_deadline_monotonic == 180.0
