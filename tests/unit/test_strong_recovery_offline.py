"""Strong recovery driven end-to-end offline (Gate B exercised it 0/60 times).

A frozen-tick stall at GameLoop cadence must escalate into one strong restart/load that
starts with the 70s reserve intact, never runs past T0+180, and ends in verified progress
or the structured engineering terminal. Virtual clock (asyncio.sleep advances it); the
restart stages are stubs with live-observed costs. No network, no RimWorld.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.lifecycle import (
    DEADLINE_RESERVE_SECONDS,
    GLOBAL_RECOVERY_DEADLINE_EXCEEDED,
    SOFT_CYCLE_COST_SECONDS,
    STRONG_RECOVERY_RESERVE_SECONDS,
    VERIFY_TICK,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState
from rimplayer.terminal import ENGINEERING_EXIT_CODE, build_stall_closeout

T0 = 0.0
DEADLINE = 180.0
CANDIDATE_AT = 63.0
LOOP_CADENCE_S = 25.6
TICK = 243471
DETECTOR_TICK_S = 1.0
# Live 20260927_155205 / 20260926_225321 stage costs (stop, launch+API, load, map).
STOP_S, COLD_START_S, LOAD_S, MAP_S = 7.0, 20.0, 5.0, 15.0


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
    """Unpaused, speed 1, tick frozen until ``advancing`` is set (post-restart)."""

    def __init__(self) -> None:
        self.advancing = False
        self.state = ColonyState(
            game_tick=TICK,
            paused=False,
            speed=1,
            raw_fast={"/api/v1/game/state": {"program_state": "Playing", "paused": False}},
            windows=[],
        )

    async def poll_fast(self, **_kw: Any) -> ColonyState:
        if self.advancing:
            self.state.game_tick += 60
        return self.state

    def pause(self) -> None:
        return None

    def resume(self) -> None:
        return None

    def invalidate(self) -> None:
        return None

    def bind_save_config(self, _path: object) -> None:
        return None


class FakeExecutor:
    def __init__(self) -> None:
        self.context = SimpleNamespace(pause_owner=None, pause_lease=None, pause_allowed=True)
        self.calls: list[Any] = []

    async def execute(self, item: object) -> ActionResult:
        self.calls.append(item)
        return ActionResult.SUCCESS


class FakeSaves:
    def __init__(self) -> None:
        self.loads: list[str] = []

    def latest_verified(self) -> str:
        return "rimplayer_A"

    async def load(self, save_name: str, _executor: object) -> None:
        self.loads.append(save_name)
        await asyncio.sleep(LOAD_S)

    def existing_save_path(self, _save_name: str) -> Path | None:
        return None


class Harness:
    def __init__(self, clock: VirtualClock, monkeypatch: pytest.MonkeyPatch) -> None:
        self.clock = clock
        self.observer = FakeObserver()
        self.executor = FakeExecutor()
        self.saves = FakeSaves()
        self.life = Lifecycle(
            FakeTransport(),  # type: ignore[arg-type]
            self.observer,  # type: ignore[arg-type]
            self.executor,  # type: ignore[arg-type]
            SimpleNamespace(process_running=lambda _s: True),  # type: ignore[arg-type]
            self.saves,  # type: ignore[arg-type]
            monotonic_clock=clock,
        )
        self.life.stall_recorder = None
        self.life.session = SimpleNamespace(provenance="BOT_DISPOSABLE_TEST", pid=1)
        self.strong_started_at: float | None = None
        self.cold_start_hangs = False
        self.tick_resumes_after_restart = True

        async def stop() -> None:
            self.strong_started_at = clock.t
            await asyncio.sleep(STOP_S)

        async def cold_start(*_a: object, **_k: object) -> Any:
            if self.cold_start_hangs:
                for _ in range(100_000):
                    await asyncio.sleep(0.25)
            await asyncio.sleep(COLD_START_S)
            return self.life.session

        async def wait_map(timeout: float = 180.0) -> None:
            await asyncio.sleep(min(MAP_S, timeout))
            self.observer.advancing = self.tick_resumes_after_restart

        monkeypatch.setattr(self.life, "_stop_rimworld", stop)
        monkeypatch.setattr(self.life, "cold_start", cold_start)
        monkeypatch.setattr(self.life, "_wait_map_loaded", wait_map)

    async def run_loop_cadence(self) -> int:
        """GameLoop: one recover() per cycle from the candidate; bounded cycle count."""
        cycles = 0
        for cycle in range(int((DEADLINE - CANDIDATE_AT) / LOOP_CADENCE_S) + 2):
            self.clock.t = max(self.clock.t, CANDIDATE_AT + cycle * LOOP_CADENCE_S)
            cycles += 1
            await self.life.recover(
                progress_origin_monotonic=T0, global_deadline_monotonic=DEADLINE
            )
            if self.life._global_deadline_monotonic is None:
                break
        return cycles

    def assert_strong_started_inside_reserve_window(self) -> None:
        started = self.strong_started_at
        assert started is not None, "strong recovery never started"
        remaining = DEADLINE - started
        reserve = STRONG_RECOVERY_RESERVE_SECONDS + DEADLINE_RESERVE_SECONDS
        assert remaining >= reserve, "soft recovery consumed the strong reserve"
        assert remaining < reserve + SOFT_CYCLE_COST_SECONDS, "escalated later than needed"


@pytest.mark.asyncio
async def test_strong_recovery_restores_progress_before_deadline(
    vclock: VirtualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Harness(vclock, monkeypatch)
    await h.run_loop_cadence()
    h.assert_strong_started_inside_reserve_window()
    assert h.saves.loads == ["rimplayer_A"]
    assert not h.life._terminalized
    assert h.life._global_deadline_monotonic is None, "episode closed on verified progress"
    assert vclock.t <= DEADLINE
    tele = h.life.last_recovery_telemetry
    assert tele["recovery_level"] == "strong"
    assert tele["verified_progress"] is True
    assert tele["restart_attempted"] is True
    assert int(tele["tick_after"]) > TICK  # type: ignore[call-overload]


@pytest.mark.asyncio
async def test_strong_recovery_hang_terminalizes_at_hard_deadline(
    vclock: VirtualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Harness(vclock, monkeypatch)
    h.cold_start_hangs = True
    with pytest.raises(SimulationStalledError) as err:
        await h.run_loop_cadence()
    h.assert_strong_started_inside_reserve_window()
    terminal = h.life._terminalized_monotonic
    assert terminal is not None
    assert terminal - DEADLINE <= DETECTOR_TICK_S
    assert (h.life._deadline_slip_ms or 0.0) <= DETECTOR_TICK_S * 1000.0
    assert err.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert h.life._stages_started_after_terminal == 0
    assert h.saves.loads == [], "no stage after the hung one"
    closeout = build_stall_closeout(
        err.value, run_id="r", incident_id=None, telemetry=h.life.last_recovery_telemetry
    )
    assert closeout["exit_code"] == ENGINEERING_EXIT_CODE
    assert closeout["run_outcome"] == "ENGINEERING_SIMULATION_STALLED"
    assert closeout["telemetry"]["restart_attempted"] is True


@pytest.mark.asyncio
async def test_strong_recovery_without_progress_ends_in_structured_terminal(
    vclock: VirtualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Harness(vclock, monkeypatch)
    h.tick_resumes_after_restart = False
    with pytest.raises(SimulationStalledError) as err:
        await h.run_loop_cadence()
    h.assert_strong_started_inside_reserve_window()
    assert h.saves.loads == ["rimplayer_A"]
    terminal = h.life._terminalized_monotonic
    assert terminal is not None
    assert terminal <= DEADLINE
    assert h.life._deadline_slip_ms == 0.0
    assert err.value.subreason == GLOBAL_RECOVERY_DEADLINE_EXCEEDED
    assert err.value.deadline_stage == VERIFY_TICK
    assert h.life._strong_attempts == 1
    closeout = build_stall_closeout(
        err.value, run_id="r", incident_id=None, telemetry=h.life.last_recovery_telemetry
    )
    assert closeout["exit_code"] == ENGINEERING_EXIT_CODE
    assert closeout["run_outcome"] == "ENGINEERING_SIMULATION_STALLED"
