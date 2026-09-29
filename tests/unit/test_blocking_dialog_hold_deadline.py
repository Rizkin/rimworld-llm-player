"""Gate B 20260927_234603 run_23/35/36: BLOCKING_DIALOG hold overran T0+180 by up to 2.6s.

The hold returned to the GameLoop, which only re-checked the deadline on its next recover()
call one cycle later. The final cycle must now hold in place and terminalize by the deadline.
Virtual clock (asyncio.sleep advances it), fake observer/transport; no network.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.lifecycle import (
    BLOCKING_DIALOG_FINAL_HOLD_SECONDS,
    BLOCKING_DIALOG_HOLD_POLL_SECONDS,
    BLOCKING_DIALOG_WAIT,
    GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
    INCIDENT_BLOCKING_DIALOG,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState
from rimplayer.terminal import ENGINEERING_EXIT_CODE, build_stall_closeout

T0 = 0.0
DEADLINE = 180.0
TICK = 406999
NODE_TREE = [{"window_type": "Dialog_NodeTreeWithFactionInfo", "force_pause": True}]
# run_36 recover() starts (remaining_at_start_s of each QUEUE_VERSION_PROBE), cadence ~17.3s.
RUN36_REMAINING = [107.39, 90.01, 72.64, 55.20, 37.93, 20.73, 3.44]
RUN36_CADENCE_S = 17.3
OLD_MAX_SLIP_S = 2.637


class VirtualClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def vclock(monkeypatch: pytest.MonkeyPatch) -> VirtualClock:
    clock = VirtualClock()
    real_sleep = asyncio.sleep

    async def virtual_sleep(delay: float, result: Any = None) -> Any:
        clock.t += max(0.0, float(delay))
        await real_sleep(0)
        return result

    monkeypatch.setattr(asyncio, "sleep", virtual_sleep)
    return clock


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
    """Paused, dialog open. Each poll costs ``latency`` virtual seconds."""

    def __init__(self, clock: VirtualClock, *, latency: float = 0.05) -> None:
        self.clock = clock
        self.latency = latency
        self.polls = 0
        self.on_poll: Any = None
        self.state = ColonyState(
            game_tick=TICK,
            paused=True,
            speed=0,
            raw_fast={"/api/v1/game/state": {"program_state": "Playing", "paused": True}},
            windows=list(NODE_TREE),
        )

    async def poll_fast(self, **_kw: Any) -> ColonyState:
        self.polls += 1
        self.clock.t += self.latency
        if self.on_poll is not None:
            self.on_poll(self)
        return self.state

    def pause(self) -> None:
        return None

    def resume(self) -> None:
        return None


class FakeExecutor:
    def __init__(self) -> None:
        self.context = SimpleNamespace(pause_owner=None, pause_lease=None, pause_allowed=True)
        self.calls: list[Any] = []

    async def execute(self, item: object) -> ActionResult:
        self.calls.append(item)
        return ActionResult.SUCCESS


def _life(clock: VirtualClock) -> tuple[Lifecycle, FakeObserver, FakeExecutor, AsyncMock]:
    observer = FakeObserver(clock)
    executor = FakeExecutor()
    life = Lifecycle(
        FakeTransport(),  # type: ignore[arg-type]
        observer,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        SimpleNamespace(process_running=lambda _s: True),  # type: ignore[arg-type]
        SimpleNamespace(latest_verified=lambda: "rimplayer_A"),  # type: ignore[arg-type]
        monotonic_clock=clock,
    )
    life.stall_recorder = None
    restart = AsyncMock()
    life.restart_and_load = restart  # type: ignore[method-assign]
    return life, observer, executor, restart


async def _recover(life: Lifecycle) -> None:
    await life.recover(progress_origin_monotonic=T0, global_deadline_monotonic=DEADLINE)


async def _replay_run36_cadence(life: Lifecycle, clock: VirtualClock) -> list[float]:
    """GameLoop calls recover() once per ~17.3s cycle; bounded by the cycle count."""
    starts: list[float] = []
    first = DEADLINE - RUN36_REMAINING[0]
    for cycle in range(len(RUN36_REMAINING) + 2):
        clock.t = max(clock.t, first + cycle * RUN36_CADENCE_S)
        starts.append(clock.t)
        await _recover(life)
    return starts


@pytest.mark.asyncio
async def test_run36_cadence_terminal_at_or_before_deadline(vclock: VirtualClock) -> None:
    life, _observer, executor, restart = _life(vclock)
    with pytest.raises(SimulationStalledError) as err:
        await _replay_run36_cadence(life, vclock)
    terminal = life._terminalized_monotonic
    assert terminal is not None
    assert terminal <= DEADLINE
    assert (terminal - DEADLINE) <= BLOCKING_DIALOG_HOLD_POLL_SECONDS < OLD_MAX_SLIP_S
    assert life._deadline_slip_ms == 0.0
    assert err.value.deadline_stage == BLOCKING_DIALOG_WAIT
    assert err.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert err.value.incident_class == INCIDENT_BLOCKING_DIALOG
    assert executor.calls == [], "hold is read-only: no mutation"
    restart.assert_not_awaited()
    closeout = build_stall_closeout(
        err.value, run_id="r", incident_id=None, telemetry=life.last_recovery_telemetry
    )
    assert closeout["exit_code"] == ENGINEERING_EXIT_CODE
    assert closeout["run_outcome"] == "UNHANDLED_DIALOG"
    assert closeout["telemetry"]["deadline_slip_ms"] == 0.0
    stages = [entry["stage"] for entry in life._recovery_stage_timeline]
    assert stages[-1] == BLOCKING_DIALOG_WAIT


@pytest.mark.asyncio
async def test_last_cycle_under_reserve_terminalizes_without_returning(
    vclock: VirtualClock,
) -> None:
    """run_36 final recover() started with 3.44s left and returned; loop came back 2.6s late."""
    life, _observer, _executor, _restart = _life(vclock)
    vclock.t = DEADLINE - 3.44
    with pytest.raises(SimulationStalledError) as err:
        await _recover(life)
    assert life._terminalized_monotonic is not None
    assert life._terminalized_monotonic <= DEADLINE
    assert life._deadline_slip_ms == 0.0
    assert err.value.deadline_stage == BLOCKING_DIALOG_WAIT


@pytest.mark.asyncio
async def test_hold_outside_final_cycle_returns_immediately(vclock: VirtualClock) -> None:
    life, observer, executor, _restart = _life(vclock)
    vclock.t = DEADLINE - BLOCKING_DIALOG_FINAL_HOLD_SECONDS - 5.0
    started = vclock.t
    await _recover(life)
    assert observer.polls == 1, "no extra polling before the final cycle"
    assert vclock.t - started < 1.0
    assert life.incident_class == INCIDENT_BLOCKING_DIALOG
    assert not life._terminalized
    assert executor.calls == []


@pytest.mark.asyncio
async def test_final_hold_returns_to_loop_when_dialog_set_changes(vclock: VirtualClock) -> None:
    life, observer, _executor, _restart = _life(vclock)
    vclock.t = DEADLINE - 20.0

    def close_dialog(obs: FakeObserver) -> None:
        if obs.polls >= 4:
            obs.state.windows = []

    observer.on_poll = close_dialog
    await _recover(life)
    assert not life._terminalized
    assert vclock.t < DEADLINE
    assert life._global_deadline_monotonic == DEADLINE, "episode stays open; loop re-diagnoses"


@pytest.mark.asyncio
async def test_final_hold_recovers_on_tick_progress(vclock: VirtualClock) -> None:
    life, observer, executor, _restart = _life(vclock)
    vclock.t = DEADLINE - 20.0

    def operator_resumes(obs: FakeObserver) -> None:
        if obs.polls >= 5:
            obs.state.windows = []
            obs.state.paused = False
            obs.state.game_tick = TICK + 60

    observer.on_poll = operator_resumes
    await _recover(life)
    assert not life._terminalized
    assert life._global_deadline_monotonic is None, "stall episode closed on verified progress"
    tele = life.last_recovery_telemetry
    assert tele["recovery_level"] == "blocking_dialog_hold"
    assert tele["verified_progress"] is True
    assert executor.calls == []


@pytest.mark.asyncio
async def test_final_hold_poll_count_is_bounded(vclock: VirtualClock) -> None:
    life, observer, _executor, _restart = _life(vclock)
    vclock.t = DEADLINE - BLOCKING_DIALOG_FINAL_HOLD_SECONDS
    with pytest.raises(SimulationStalledError):
        await _recover(life)
    bound = int(BLOCKING_DIALOG_FINAL_HOLD_SECONDS / BLOCKING_DIALOG_HOLD_POLL_SECONDS) + 3
    assert observer.polls <= bound
