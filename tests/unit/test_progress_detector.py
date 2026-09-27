"""Offline timing contract for STALL-DETECTOR-BOUND-CLOSE-01."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest

from rimplayer.lifecycle import (
    ENGINEERING_SIMULATION_STALLED,
    Lifecycle,
    SimulationStalledError,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.progress_detector import (
    NO_PROGRESS_DETECTION_BOUND_SECONDS,
    TOTAL_UNRESOLVED_NO_PROGRESS_BOUND_SECONDS,
    ProgressDetector,
    ProgressObservation,
)
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState


def _utc() -> str:
    return datetime.now(UTC).isoformat()


def _obs(
    tick: int,
    mono: float,
    *,
    paused: bool = False,
    pause_owner: str | None = None,
    lifecycle_exclusive: bool = False,
    program_state: str | None = "Playing",
) -> ProgressObservation:
    return ProgressObservation(
        game_tick=tick,
        monotonic=mono,
        utc=_utc(),
        paused=paused,
        pause_owner=pause_owner,
        lifecycle_exclusive=lifecycle_exclusive,
        program_state=program_state,
    )


def test_tick_advance_resets_timer() -> None:
    d = ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0)
    d.observe(_obs(100, 0.0))
    assert d.last_progress_monotonic == 0.0
    mid = d.observe(_obs(100, 30.0))
    assert mid.should_diagnose is False
    adv = d.observe(_obs(110, 40.0))
    assert adv.reason == "tick_advanced"
    assert d.last_progress_monotonic == 40.0
    assert d.first_same_tick_observed_utc is None


def test_freeze_creates_candidate_by_detection_bound() -> None:
    d = ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0)
    d.observe(_obs(200, 0.0))
    early = d.observe(_obs(200, 59.0))
    assert early.should_diagnose is False
    late = d.observe(_obs(200, 60.0))
    assert late.should_diagnose is True
    assert late.last_progress_to_candidate_ms is not None
    assert late.last_progress_to_candidate_ms >= 60_000.0 - 1.0
    assert late.global_deadline_monotonic == 180.0


def test_exclusion_grace_does_not_reset_t0() -> None:
    d = ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0)
    d.observe(_obs(50, 0.0))
    # Enter exclusive grace at t=10; re-enter at t=20 must not move T0.
    g1 = d.observe(_obs(50, 10.0, lifecycle_exclusive=True))
    assert g1.should_diagnose is False
    assert g1.reason == "exclusion_grace"
    t0 = d.last_progress_monotonic
    g2 = d.observe(_obs(50, 20.0, lifecycle_exclusive=True))
    assert d.last_progress_monotonic == t0
    assert g2.should_diagnose is False
    # After grace (45s from first exclusion start at 10 → expires at 55), diagnose.
    after = d.observe(_obs(50, 56.0))
    # age from T0=0 is 56s < 60 detection — still waiting
    assert after.should_diagnose is False
    hit = d.observe(_obs(50, 60.0))
    assert hit.should_diagnose is True
    assert hit.last_progress_monotonic == 0.0


def test_repeated_exclusion_cannot_extend_global_deadline() -> None:
    d = ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0)
    d.observe(_obs(1, 0.0))
    d.observe(_obs(1, 5.0, lifecycle_exclusive=True))
    # Keep re-entering exclusive past detection bound; once grace from first start expires
    # and age >= 60, diagnose. Global deadline stays T0+180.
    for t in (50.0, 70.0, 100.0):
        d.observe(_obs(1, t, lifecycle_exclusive=True))
    final = d.observe(_obs(1, 100.0, lifecycle_exclusive=True))
    # Grace started at 5, expires at 50. At t=100 diagnosis must be on.
    assert final.should_diagnose is True
    assert final.global_deadline_monotonic == pytest.approx(180.0)


def test_unknown_pause_still_diagnoses() -> None:
    d = ProgressDetector(detection_bound_s=60.0, total_bound_s=180.0)
    d.observe(_obs(9, 0.0))
    out = d.observe(_obs(9, 60.0, paused=True, pause_owner=None))
    assert out.should_diagnose is True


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
        self.provider_calls = 0

    async def request(self, method: str, route: str, **kwargs: object) -> TransportResult:
        self.calls.append((method, route))
        return _ok_result(route)


class FakeObserver:
    def __init__(self, *, tick: int = 100) -> None:
        self.state = ColonyState(
            game_tick=tick,
            paused=True,
            speed=0,
            raw_fast={
                "/api/v1/game/state": {
                    "program_state": "Playing",
                    "paused": True,
                    "speed": 0,
                }
            },
            windows=[],
        )
        self.paused = False

    async def poll_fast(self, *, lifecycle: bool = False) -> ColonyState:
        return self.state


class FakeExecutor:
    def __init__(self) -> None:
        self.bypass = 0
        self.context = None

    async def execute(self, *_a: object, **_k: object) -> ActionResult:
        return ActionResult.SUCCESS


class FakeSaves:
    def latest_verified(self) -> None:
        return None


def _life(tick: int = 100, *, clock: Any | None = None) -> Lifecycle:
    transport = FakeTransport()
    observer = FakeObserver(tick=tick)
    executor = FakeExecutor()
    return Lifecycle(
        transport=transport,  # type: ignore[arg-type]
        observer=observer,  # type: ignore[arg-type]
        executor=executor,  # type: ignore[arg-type]
        launcher=object(),  # type: ignore[arg-type]
        saves=FakeSaves(),  # type: ignore[arg-type]
        monotonic_clock=clock,
    )


@pytest.mark.asyncio
async def test_global_deadline_not_fresh_180_from_recover_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recovery at T0+60 must terminate by T0+180, not T0+240."""
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 3)
    monkeypatch.setattr("rimplayer.lifecycle.STRONG_RECOVERY_MAX", 1)
    monkeypatch.setattr("rimplayer.lifecycle.TICK_ADVANCE_SECONDS", 0.01)

    times = {"t": 60.0}

    def clock() -> float:
        return times["t"]

    life = _life(tick=216000, clock=clock)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)
    monkeypatch.setattr(life, "restart_and_load", AsyncMock())

    origin = 0.0
    deadline = 180.0
    # Soft attempts while advancing fake clock toward deadline.
    for _ in range(3):
        try:
            await life.recover(
                progress_origin_monotonic=origin,
                global_deadline_monotonic=deadline,
                detector_timing={"last_tick_advance_utc": "t0"},
                require_verified_save=False,
            )
        except SimulationStalledError:
            break
        times["t"] += 40.0  # 60 → 100 → 140 → 180
    # By T0+180 must have terminated (or on next call at/after deadline).
    times["t"] = 180.0
    with pytest.raises(SimulationStalledError):
        await life.recover(
            progress_origin_monotonic=origin,
            global_deadline_monotonic=deadline,
            require_verified_save=False,
        )
    assert times["t"] <= deadline + 0.01


@pytest.mark.asyncio
async def test_missing_verified_save_still_terminates_at_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_NO_PROGRESS_MAX", 1)
    monkeypatch.setattr("rimplayer.lifecycle.SOFT_TICK_VERIFY_SECONDS", 0.01)
    times = {"t": 60.0}

    def clock() -> float:
        return times["t"]

    life = _life(tick=50, clock=clock)

    async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
        return False, start_tick

    monkeypatch.setattr(life, "_verify_tick_progress", frozen)

    await life.recover(
        progress_origin_monotonic=0.0,
        global_deadline_monotonic=180.0,
        require_verified_save=False,
    )
    times["t"] = 180.0
    with pytest.raises(SimulationStalledError):
        await life.recover(
            progress_origin_monotonic=0.0,
            global_deadline_monotonic=180.0,
            require_verified_save=False,
        )


def test_constants_match_contract() -> None:
    assert NO_PROGRESS_DETECTION_BOUND_SECONDS == 60.0
    assert TOTAL_UNRESOLVED_NO_PROGRESS_BOUND_SECONDS == 180.0
    assert ENGINEERING_SIMULATION_STALLED == "ENGINEERING_SIMULATION_STALLED"
