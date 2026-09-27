"""RP2-006: map-progression actions are never POSTed into an unowned pause."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import (
    ActionClass,
    ActionResult,
    ApiEnvelope,
    Priority,
    TransportCategory,
    TransportResult,
)
from rimplayer.pause_coordinator import LeaseOwner
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier


class CountingTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.posts: list[str] = []

    async def request(self, method: str, route: str, **kwargs: object) -> TransportResult:  # type: ignore[override]
        self.posts.append(route)
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
            is_mutation=True,
        )


def _harvest(tick: int = 10, action_class: ActionClass = ActionClass.DESIGNATION) -> ActionIntent:
    return intent(
        source="production",
        priority=Priority.P7_MAINTENANCE,
        kind="tree_harvest",
        semantic="tree_harvest",
        args={
            "body": {
                "map_id": 0,
                "type": "harvest",
                "point_a": {"x": 5, "y": 0, "z": 5},
                "point_b": {"x": 5, "y": 0, "z": 5},
            }
        },
        created_game_tick=tick,
        action_class=action_class,
        idempotency_key=f"harvest:{tick}:{action_class.value}",
    )


def _speed(tick: int = 10) -> ActionIntent:
    return intent(
        source="lifecycle",
        priority=Priority.P0_LIFECYCLE,
        kind="set_speed",
        semantic="set_speed",
        args={"query": {"speed": 1}},
        created_game_tick=tick,
        action_class=ActionClass.LIFECYCLE,
        idempotency_key=f"speed:{tick}",
    )


def _executor(
    tmp_path: Path, *, paused: bool, speed: int
) -> tuple[ActionExecutor, CountingTransport, Ledger]:
    transport = CountingTransport()
    ledger = Ledger(tmp_path / "gate.sqlite3")
    state = ColonyState(game_tick=10, paused=paused, speed=speed, pawns=[{"id": 1}])

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(
        transport, ledger, IntentArbiter(), Verifier(), observe, ExecutorContext(run_id="r1")
    )
    return executor, transport, ledger


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action_class", [ActionClass.DESIGNATION, ActionClass.JOB, ActionClass.LONG_RUNNING]
)
async def test_map_progression_not_posted_under_unknown_pause(
    tmp_path: Path, action_class: ActionClass
) -> None:
    executor, transport, ledger = _executor(tmp_path, paused=True, speed=0)
    for tick in range(10, 15):
        result = await executor.execute(_harvest(tick, action_class))
        assert result == ActionResult.DEFERRED_PAUSED_UNKNOWN
    assert transport.posts == []
    ledger.close()
    rows = sqlite3.connect(tmp_path / "gate.sqlite3").execute(
        "SELECT result FROM actions WHERE run_id='r1'"
    ).fetchall()
    assert rows and {row[0] for row in rows} == {"DEFERRED_PAUSED_UNKNOWN"}
    await transport.aclose()


@pytest.mark.asyncio
async def test_speed_zero_without_paused_flag_also_gates(tmp_path: Path) -> None:
    executor, transport, ledger = _executor(tmp_path, paused=False, speed=0)
    assert await executor.execute(_harvest()) == ActionResult.DEFERRED_PAUSED_UNKNOWN
    assert transport.posts == []
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_lifecycle_time_control_allowed_under_unknown_pause(tmp_path: Path) -> None:
    executor, transport, ledger = _executor(tmp_path, paused=True, speed=0)
    result = await executor.execute(_speed())
    assert result != ActionResult.DEFERRED_PAUSED_UNKNOWN
    assert transport.posts == ["/api/v1/game/speed"]
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_immediate_class_not_gated(tmp_path: Path) -> None:
    executor, transport, ledger = _executor(tmp_path, paused=True, speed=0)
    result = await executor.execute(_harvest(action_class=ActionClass.IMMEDIATE))
    assert result != ActionResult.DEFERRED_PAUSED_UNKNOWN
    assert len(transport.posts) == 1
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_known_lease_owner_not_gated(tmp_path: Path) -> None:
    executor, transport, ledger = _executor(tmp_path, paused=True, speed=0)
    executor.context.pause_coordinator.acquire(LeaseOwner.COMMANDER_REVIEW, "pause", tick=10)
    result = await executor.execute(_harvest())
    assert result != ActionResult.DEFERRED_PAUSED_UNKNOWN
    assert len(transport.posts) == 1
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_unpaused_not_gated(tmp_path: Path) -> None:
    executor, transport, ledger = _executor(tmp_path, paused=False, speed=1)
    result = await executor.execute(_harvest())
    assert result != ActionResult.DEFERRED_PAUSED_UNKNOWN
    assert len(transport.posts) == 1
    ledger.close()
    await transport.aclose()
