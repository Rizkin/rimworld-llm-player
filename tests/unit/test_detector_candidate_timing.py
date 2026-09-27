"""RP2-002: stall candidate is created when due, independent of GameLoop cadence."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer import loop as loop_mod
from rimplayer.loop import GameLoop
from rimplayer.progress_detector import (
    CANDIDATE_SCHEDULING_TOLERANCE_SECONDS,
    EXCLUSION_GRACE_SECONDS,
    ProgressDetector,
    ProgressObservation,
)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _obs(tick: int, mono: float, **kw: Any) -> ProgressObservation:
    return ProgressObservation(
        game_tick=tick,
        monotonic=mono,
        utc=datetime.now(UTC).isoformat(),
        program_state="Playing",
        **kw,
    )


def _detector(clock: Clock) -> ProgressDetector:
    return ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0, monotonic_clock=clock)


def _run_timer(d: ProgressDetector, clock: Clock, until: float, step: float = 1.0) -> None:
    while clock.now < until:
        clock.now = round(clock.now + step, 6)
        d.check_timer()


def test_candidate_within_tolerance_without_loop_observations() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(500, 0.0))
    _run_timer(d, clock, until=59.0)
    assert d.stall_candidate_monotonic is None
    _run_timer(d, clock, until=61.0)
    assert d.stall_candidate_monotonic is not None
    assert d.stall_candidate_monotonic <= 60.0 + CANDIDATE_SCHEDULING_TOLERANCE_SECONDS
    timing = d.timing_fields(now=clock.now)
    assert timing["CANDIDATE_BOUND_VIOLATED"] is False
    assert timing["TOTAL_DEADLINE_BOUND_VIOLATED"] is False
    assert d.first_same_tick_observed_utc is None, "timer must not fabricate observation evidence"


def test_slow_strategic_iteration_does_not_delay_candidate() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(500, 0.0))
    d.observe(_obs(500, 30.0))
    # GameLoop blocked in a 40s strategic call from t=30 to t=70; timer keeps running.
    _run_timer(d, clock, until=70.0)
    late_loop = d.observe(_obs(500, 70.0))
    assert late_loop.should_diagnose is True
    assert late_loop.last_progress_to_candidate_ms is not None
    assert late_loop.last_progress_to_candidate_ms <= (60.0 + CANDIDATE_SCHEDULING_TOLERANCE_SECONDS) * 1000.0


def test_loop_only_candidate_flags_violation() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(500, 0.0))
    d.observe(_obs(500, 66.1))
    timing = d.timing_fields(now=66.2)
    assert timing["candidate_over_due_ms"] == pytest.approx(6100.0)
    assert timing["CANDIDATE_BOUND_VIOLATED"] is True
    assert timing["TOTAL_DEADLINE_BOUND_VIOLATED"] is False
    assert timing["DETECTOR_BOUND_VIOLATED"] is False


def test_exclusion_grace_delays_candidate_to_grace_end_without_resetting_t0() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(7, 0.0))
    grace = EXCLUSION_GRACE_SECONDS["LIFECYCLE_EXCLUSIVE"]
    d.observe(_obs(7, 50.0, lifecycle_exclusive=True))
    clock.now = 50.0
    _run_timer(d, clock, until=50.0 + grace - 1.0)
    assert d.stall_candidate_monotonic is None
    assert d.last_progress_monotonic == 0.0
    _run_timer(d, clock, until=50.0 + grace + 1.0)
    assert d.stall_candidate_monotonic is not None
    assert d.stall_candidate_monotonic <= 50.0 + grace + CANDIDATE_SCHEDULING_TOLERANCE_SECONDS
    assert d.candidate_due_monotonic() == pytest.approx(50.0 + grace)
    assert d.global_deadline_monotonic() == pytest.approx(180.0)
    assert d.timing_fields(now=clock.now)["CANDIDATE_BOUND_VIOLATED"] is False


def test_timer_does_not_start_exclusion_or_move_deadline() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(7, 0.0))
    _run_timer(d, clock, until=200.0, step=5.0)
    assert d._exclusion_type is None
    assert d.global_deadline_monotonic() == pytest.approx(180.0)
    assert d.timing_fields(now=200.0)["TOTAL_DEADLINE_BOUND_VIOLATED"] is True


def test_candidate_due_capped_at_total_deadline() -> None:
    d = ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0)
    d.observe(_obs(1, 0.0))
    d.observe(_obs(1, 170.0, lifecycle_exclusive=True))
    assert d.candidate_due_monotonic() == pytest.approx(180.0)


def test_observer_tick_listener_moves_t0_and_reports_advance_once() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(100, 0.0))
    assert d.note_tick(160, now=20.0) is True
    assert d.last_progress_monotonic == 20.0
    assert d.note_tick(160, now=25.0) is False
    reported = d.observe(_obs(160, 30.0))
    assert reported.reason == "tick_advanced"
    assert d.last_progress_monotonic == 20.0
    repeat = d.observe(_obs(160, 35.0))
    assert repeat.reason == "waiting_detection_bound"
    assert d.first_same_tick_observed_utc is not None


def test_listener_ignores_regressing_tick_and_uninitialized_detector() -> None:
    d = ProgressDetector()
    assert d.note_tick(100, now=0.0) is False
    d.observe(_obs(100, 0.0))
    assert d.note_tick(90, now=1.0) is False
    assert d.last_progress_monotonic == 0.0


def test_detector_and_recovery_share_t0() -> None:
    clock = Clock()
    d = _detector(clock)
    d.observe(_obs(3, 10.0))
    _run_timer(d, clock, until=71.0)
    diag = d.observe(_obs(3, 72.0))
    assert diag.should_diagnose is True
    assert diag.last_progress_monotonic == 10.0
    assert diag.global_deadline_monotonic == pytest.approx(190.0)


@pytest.mark.asyncio
async def test_game_loop_timer_task_runs_while_loop_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop_mod, "DETECTOR_TIMER_PERIOD_SECONDS", 0.01)
    calls: list[int] = []
    game = GameLoop.__new__(GameLoop)
    game.run_id = "r1"
    game._progress_detector = SimpleNamespace(check_timer=lambda: calls.append(1))  # type: ignore[assignment]
    task = asyncio.create_task(game._detector_timer_loop())
    await asyncio.sleep(0.2)  # a "slow strategic iteration"
    game.run_id = None
    await asyncio.wait_for(task, timeout=1.0)
    assert len(calls) >= 5
