"""RP2-019: one pause owner, explicit release, expiry incident, no spoof, native pause unowned."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.executor import ExecutorContext
from rimplayer.loop import GameLoop
from rimplayer.models import ActionResult
from rimplayer.pause_coordinator import (
    LeaseOwner,
    PauseCause,
    PauseCoordinator,
    classify_pause_cause,
    owner_for_pause_label,
    owner_for_resume_label,
)
from rimplayer.state import ColonyState

SRC = Path(__file__).resolve().parents[2] / "src" / "rimplayer"


class Clock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_competing_lease_rejected() -> None:
    coord = PauseCoordinator(clock=Clock())
    first = coord.acquire(LeaseOwner.COMMANDER_REVIEW, "pause", tick=10)
    assert first is not None
    assert coord.acquire(LeaseOwner.BLOCKING_DIALOG, "blocking-dialog", tick=11) is None
    assert coord.owner == "COMMANDER_REVIEW"
    assert coord.rejections[-1]["held_by"] == "COMMANDER_REVIEW"


def test_same_owner_reacquire_is_idempotent() -> None:
    coord = PauseCoordinator(clock=Clock())
    first = coord.acquire(LeaseOwner.BLOCKING_DIALOG, "blocking-dialog", tick=10)
    again = coord.acquire(LeaseOwner.BLOCKING_DIALOG, "blocking-dialog", tick=12)
    assert first is again


def test_release_idempotent_and_no_owner_spoof() -> None:
    coord = PauseCoordinator(clock=Clock())
    lease = coord.acquire(LeaseOwner.GRAND_STRATEGY_REVIEW, "grand-pause", tick=1)
    assert lease is not None
    assert coord.release(lease.lease_id, LeaseOwner.COMMANDER_REVIEW) is False
    assert coord.release_owner(LeaseOwner.BLOCKING_DIALOG) is False
    assert coord.owner == "GRAND_STRATEGY_REVIEW"
    assert coord.release(lease.lease_id, LeaseOwner.GRAND_STRATEGY_REVIEW) is True
    assert coord.release(lease.lease_id, LeaseOwner.GRAND_STRATEGY_REVIEW) is False
    assert coord.owner is None


def test_lifecycle_transition_after_release() -> None:
    coord = PauseCoordinator(clock=Clock())
    lease = coord.acquire(LeaseOwner.COMMANDER_REVIEW, "pause", tick=1)
    assert lease is not None
    coord.release(lease.lease_id, LeaseOwner.COMMANDER_REVIEW)
    nxt = coord.acquire(LeaseOwner.LIFECYCLE, "restart", tick=2)
    assert nxt is not None and nxt.lease_id != lease.lease_id
    assert coord.owner == "LIFECYCLE"


def test_lease_expiry_is_incident_once() -> None:
    clock = Clock()
    coord = PauseCoordinator(clock=clock)
    lease = coord.acquire(LeaseOwner.BLOCKING_DIALOG, "blocking-dialog", tick=5, ttl_seconds=30)
    assert lease is not None
    clock.now += 29.9
    assert coord.check_expiry() is None
    clock.now += 0.2
    incident = coord.check_expiry()
    assert incident is not None
    assert incident["incident"] == "PAUSE_LEASE_EXPIRED"
    assert incident["owner"] == "BLOCKING_DIALOG"
    assert coord.owner is None
    assert coord.check_expiry() is None
    assert len(coord.incidents) == 1
    assert coord.release(lease.lease_id, LeaseOwner.BLOCKING_DIALOG) is False


def test_operator_lease_never_auto_dropped_or_resumed() -> None:
    clock = Clock()
    coord = PauseCoordinator(clock=clock)
    coord.acquire(LeaseOwner.OPERATOR, "operator", tick=1, ttl_seconds=1)
    assert coord.may_auto_resume() is False
    clock.now += 5
    assert coord.check_expiry() is not None
    assert coord.check_expiry() is None
    assert coord.owner == "OPERATOR"
    assert coord.may_auto_resume() is False


def test_unknown_native_pause_never_gets_owner() -> None:
    coord = PauseCoordinator(clock=Clock())
    assert (
        classify_pause_cause(paused=True, lease_owner=coord.owner, windows=[])
        == PauseCause.UNOWNED_NATIVE
    )
    assert coord.owner is None
    ctx = ExecutorContext()
    assert ctx.pause_owner is None and ctx.pause_lease is None


def test_force_pause_window_classified_blocking_dialog() -> None:
    windows = [{"window_type": "Dialog_NamePlayerFactionAndSettlement", "force_pause": True}]
    assert (
        classify_pause_cause(paused=True, lease_owner=None, windows=windows)
        == PauseCause.BLOCKING_DIALOG
    )
    assert classify_pause_cause(paused=False, lease_owner=None, windows=windows) == (
        PauseCause.NOT_PAUSED
    )


def test_executor_context_exposes_real_owner() -> None:
    ctx = ExecutorContext()
    ctx.pause_coordinator.acquire(LeaseOwner.COMMANDER_REVIEW, "pause", tick=3)
    assert ctx.pause_owner == "COMMANDER_REVIEW"
    assert ctx.pause_lease is not None


def test_label_owner_maps_cover_existing_pause_sites() -> None:
    assert owner_for_pause_label("blocking-dialog") == LeaseOwner.BLOCKING_DIALOG
    assert owner_for_pause_label("pause") == LeaseOwner.COMMANDER_REVIEW
    assert owner_for_pause_label("council-pause") == LeaseOwner.GRAND_STRATEGY_REVIEW
    assert owner_for_pause_label("grand-pause") == LeaseOwner.GRAND_STRATEGY_REVIEW
    assert owner_for_resume_label("dialog-resume") == LeaseOwner.BLOCKING_DIALOG
    assert owner_for_resume_label("keep-3") is None
    loop_src = (SRC / "loop.py").read_text(encoding="utf-8")
    pause_labels = set(re.findall(r'_game_speed\(0, [^,]+, "([^"]+)"\)', loop_src))
    assert pause_labels
    assert all(owner_for_pause_label(label) is not None for label in pause_labels)


_PRODUCTION_NO_SPEED = (
    "brain.py",
    "reflexes.py",
    "combat.py",
    "medical.py",
    "production.py",
    "map_analyst.py",
    "watchdog.py",
    "observer.py",
    "planner",
    "grand_strategy",
    "playbooks",
    "council",
    "strategy",
)


def test_no_direct_speed_mutation_outside_approved_path() -> None:
    pattern = re.compile(r'semantic\s*=\s*"(pause|set_speed)"|"semantic"\s*:\s*"(pause|set_speed)"')
    offenders: list[str] = []
    for name in _PRODUCTION_NO_SPEED:
        target = SRC / name
        files = [target] if target.is_file() else sorted(target.rglob("*.py"))
        for path in files:
            if path.exists() and pattern.search(path.read_text(encoding="utf-8")):
                offenders.append(str(path.relative_to(SRC)))
    assert offenders == []
    loop_src = (SRC / "loop.py").read_text(encoding="utf-8")
    assert loop_src.count("semantic=kind") == 1
    body = loop_src.split("async def _post_game_speed", 1)[1].split("\n    def ", 1)[0]
    assert "semantic=kind" in body


class _SpeedExecutor:
    def __init__(self) -> None:
        self.context = ExecutorContext()
        self.speeds: list[int] = []

    async def execute(self, item: Any) -> ActionResult:
        self.speeds.append(int(item.args["query"]["speed"]))
        return ActionResult.SUCCESS


class _SpeedObserver:
    def __init__(self) -> None:
        self.state = ColonyState(game_tick=10, paused=False, speed=1, windows=[])

    async def poll_fast(self, **_kw: Any) -> ColonyState:
        speed = self._last
        self.state = ColonyState(game_tick=10, paused=speed == 0, speed=speed, windows=[])
        return self.state

    _last = 1


def _loop() -> tuple[GameLoop, _SpeedExecutor, _SpeedObserver]:
    loop = GameLoop.__new__(GameLoop)
    executor = _SpeedExecutor()
    observer = _SpeedObserver()

    async def execute(item: Any) -> ActionResult:
        observer._last = int(item.args["query"]["speed"])
        return await _SpeedExecutor.execute(executor, item)

    executor.execute = execute  # type: ignore[method-assign]
    loop.executor = executor  # type: ignore[assignment]
    loop.observer = observer  # type: ignore[assignment]
    loop.settings = SimpleNamespace(fast_poll_seconds=0.0)  # type: ignore[assignment]
    loop.ledger = None  # type: ignore[assignment]
    loop.run_id = None
    return loop, executor, observer


@pytest.mark.asyncio
async def test_game_speed_leases_pause_and_releases_on_resume() -> None:
    loop, executor, _obs = _loop()
    coord = executor.context.pause_coordinator
    assert await loop._game_speed(0, 10, "pause") is True
    assert coord.owner == "COMMANDER_REVIEW"
    assert await loop._game_speed(1, 10, "resume") is True
    assert coord.owner is None
    assert executor.speeds == [0, 1]


@pytest.mark.asyncio
async def test_game_speed_competing_pause_not_posted() -> None:
    loop, executor, _obs = _loop()
    assert await loop._game_speed(0, 10, "blocking-dialog") is True
    assert await loop._game_speed(0, 10, "grand-pause") is False
    assert executor.speeds == [0]
    assert executor.context.pause_owner == "BLOCKING_DIALOG"


@pytest.mark.asyncio
async def test_game_speed_other_owner_resume_refused() -> None:
    loop, executor, _obs = _loop()
    assert await loop._game_speed(0, 10, "blocking-dialog") is True
    assert await loop._game_speed(1, 10, "grand-resume") is False
    assert await loop._game_speed(1, 10, "keep-1") is False
    assert executor.speeds == [0]
    assert await loop._game_speed(1, 10, "dialog-resume") is True
    assert executor.context.pause_owner is None


@pytest.mark.asyncio
async def test_game_speed_unleased_pause_label_refused() -> None:
    loop, executor, _obs = _loop()
    assert await loop._game_speed(0, 10, "mystery") is False
    assert executor.speeds == []


@pytest.mark.asyncio
async def test_keep_speed_allowed_without_lease() -> None:
    loop, executor, _obs = _loop()
    assert await loop._game_speed(1, 10, "keep-1") is True
    assert executor.speeds == [1]
    assert executor.context.pause_owner is None
