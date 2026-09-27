"""RP2-003: soft recovery never consumes the strong-recovery reserve inside T0+180."""

from __future__ import annotations

from typing import Any

import pytest

from rimplayer.lifecycle import (
    DEADLINE_RESERVE_SECONDS,
    SOFT_CYCLE_COST_SECONDS,
    STRONG_RECOVERY_MAX,
    STRONG_RECOVERY_RESERVE_SECONDS,
    Lifecycle,
)
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.queue_health import RimApiQueueHealth
from rimplayer.state import ColonyState

T0 = 0.0
DEADLINE = 180.0


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeTransport:
    def __init__(self) -> None:
        self.queue_health = RimApiQueueHealth(backoff_seconds=0.0)
        self.lifecycle_exclusive = False

    async def request(self, method: str, route: str, **_kw: Any) -> TransportResult:
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(data={}),
            is_mutation=False,
        )


class FakeObserver:
    def __init__(self, *, paused: bool = False, windows: list[dict[str, Any]] | None = None) -> None:
        self.state = ColonyState(
            game_tick=243471,
            paused=paused,
            speed=0 if paused else 1,
            raw_fast={"/api/v1/game/state": {"program_state": "Playing", "paused": paused}},
            windows=windows or [],
        )

    async def poll_fast(self, **_kw: Any) -> ColonyState:
        return self.state


class FakeExecutor:
    def __init__(self) -> None:
        self.context = None

    async def execute(self, *_a: object, **_k: object) -> ActionResult:
        return ActionResult.SUCCESS


class FakeSaves:
    def __init__(self, verified: str | None) -> None:
        self.verified = verified

    def latest_verified(self) -> str | None:
        return self.verified


class Harness:
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        now: float,
        verified: str | None = "rimplayer_A",
        observer: FakeObserver | None = None,
    ) -> None:
        self.clock = Clock(now)
        self.life = Lifecycle(
            FakeTransport(),  # type: ignore[arg-type]
            observer or FakeObserver(),  # type: ignore[arg-type]
            FakeExecutor(),  # type: ignore[arg-type]
            object(),  # type: ignore[arg-type]
            FakeSaves(verified),  # type: ignore[arg-type]
            monotonic_clock=self.clock,
        )
        self.life.stall_recorder = None
        self.life.bind_progress_deadline(
            progress_origin_monotonic=T0, global_deadline_monotonic=DEADLINE
        )
        self.verify_timeouts: list[float] = []
        self.escalations: list[float] = []

        async def frozen(start_tick: int, *, timeout: float) -> tuple[bool, int]:
            self.verify_timeouts.append(timeout)
            return False, start_tick

        async def escalate(tick: int) -> str:
            del tick
            self.escalations.append(DEADLINE - self.clock.now)
            return "strong_started"

        monkeypatch.setattr(self.life, "_verify_tick_progress", frozen)
        monkeypatch.setattr(self.life, "_escalate_strong_or_engineering", escalate)

    async def cycle(self, at: float) -> str:
        self.clock.now = at
        return await self.life._handle_version_ok_simulation()


@pytest.mark.asyncio
async def test_soft_cycle_allowed_when_it_fits_before_reserve(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch, now=60.0)
    assert await h.cycle(60.0) == "simulation_still_stalled"
    assert h.escalations == []
    assert h.verify_timeouts and h.verify_timeouts[-1] > 0


@pytest.mark.asyncio
async def test_escalates_instead_of_soft_cycle_that_would_consume_reserve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    h = Harness(monkeypatch, now=86.0)
    assert await h.cycle(86.0) == "strong_started"
    assert h.verify_timeouts == [], "no soft cycle may start once it would consume the reserve"
    assert h.escalations == [pytest.approx(94.0)]
    assert h.escalations[0] >= STRONG_RECOVERY_RESERVE_SECONDS + DEADLINE_RESERVE_SECONDS


@pytest.mark.asyncio
async def test_replay_155205_cadence_strong_keeps_reserve(monkeypatch: pytest.MonkeyPatch) -> None:
    """Live soft-cycle spacing 25.6s from a <=63s candidate: strong must start with the reserve."""
    h = Harness(monkeypatch, now=63.0)
    at = 63.0
    outcomes = []
    while not h.escalations and at < DEADLINE:
        outcomes.append(await h.cycle(at))
        at += 25.6
    assert h.escalations, outcomes
    assert h.escalations[0] >= STRONG_RECOVERY_RESERVE_SECONDS + DEADLINE_RESERVE_SECONDS
    assert h.life._global_deadline_monotonic == DEADLINE


@pytest.mark.asyncio
async def test_no_reserve_without_verified_save(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch, now=100.0, verified=None)
    assert h.life._soft_budget_s() is None
    await h.cycle(100.0)
    assert h.escalations == []
    assert h.verify_timeouts[-1] > 0


@pytest.mark.asyncio
async def test_no_reserve_after_strong_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch, now=100.0)
    h.life._strong_attempts = STRONG_RECOVERY_MAX
    assert h.life._soft_budget_s() is None


@pytest.mark.asyncio
async def test_hold_incident_never_escalates(monkeypatch: pytest.MonkeyPatch) -> None:
    naming = [{"window_type": "Dialog_NamePlayerFactionAndSettlement", "force_pause": True}]
    h = Harness(monkeypatch, now=120.0, observer=FakeObserver(paused=True, windows=naming))
    assert await h.cycle(120.0) == "blocking_dialog"
    assert h.escalations == []


def test_soft_timeout_clipped_to_soft_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch, now=80.0)
    budget = DEADLINE - 80.0 - DEADLINE_RESERVE_SECONDS - STRONG_RECOVERY_RESERVE_SECONDS
    assert h.life._soft_timeout(40.0) == pytest.approx(budget)
    assert h.life._soft_timeout(5.0) == 5.0
    h.clock.now = 150.0
    assert h.life._soft_timeout(12.0) == 0.0


def test_reserve_constants_fit_inside_contract() -> None:
    post_candidate = DEADLINE - 63.0
    assert STRONG_RECOVERY_RESERVE_SECONDS + DEADLINE_RESERVE_SECONDS + SOFT_CYCLE_COST_SECONDS <= post_candidate
    assert STRONG_RECOVERY_RESERVE_SECONDS >= 7.0 + 27.6 + 15.0
