from __future__ import annotations

from pathlib import Path

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionClass, ActionResult, Priority, TransportCategory
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier


class CountingTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.calls = 0

    async def request(self, method: str, route: str, **kwargs: object) -> object:  # type: ignore[override]
        from rimplayer.models import ApiEnvelope, TransportResult

        self.calls += 1
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data={"zone_id": 1}, errors=[], warnings=[]),
            is_mutation=True,
        )


@pytest.mark.asyncio
async def test_replay_does_not_duplicate_zone(tmp_path: Path) -> None:
    transport = CountingTransport()
    ledger = Ledger(tmp_path / "db.sqlite3")
    arbiter = IntentArbiter()
    state = ColonyState(game_tick=10, zones=[{"name": "stockpile_A"}])

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)
    item = intent(
        source="day0",
        priority=Priority.P6_DAY0,
        kind="stockpile_create",
        semantic="stockpile_create",
        args={
            "body": {
                "map_id": 0,
                "point_a": {"x": 1, "y": 0, "z": 1},
                "point_b": {"x": 4, "y": 0, "z": 4},
                "name": "stockpile_A",
            }
        },
        created_game_tick=10,
        action_class=ActionClass.DESIGNATION,
        idempotency_key="day0:stockpile_A",
    )
    first = await executor.execute(item)
    second = await executor.execute(item)
    assert first == ActionResult.ALREADY_SATISFIED
    assert second == ActionResult.ALREADY_SATISFIED
    assert transport.calls == 0
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_equivalent_intent_new_key_does_not_write(tmp_path: Path) -> None:
    zones: list[dict[str, object]] = []

    class RecordingTransport(CountingTransport):
        async def request(self, method: str, route: str, **kwargs: object) -> object:  # type: ignore[override]
            zones.append({"label": "stockpile_A"})
            return await super().request(method, route, **kwargs)

    transport = RecordingTransport()
    ledger = Ledger(tmp_path / "equiv.sqlite3")
    arbiter = IntentArbiter()

    async def observe() -> ColonyState:
        return ColonyState(game_tick=10, zones=list(zones))

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)
    body = {
        "map_id": 0,
        "point_a": {"x": 1, "y": 0, "z": 1},
        "point_b": {"x": 4, "y": 0, "z": 4},
        "name": "stockpile_A",
    }
    first = await executor.execute(
        intent(
            source="gate3",
            priority=Priority.P7_MAINTENANCE,
            kind="stockpile_create",
            semantic="stockpile_create",
            args={"body": body},
            created_game_tick=10,
            action_class=ActionClass.DESIGNATION,
            idempotency_key="gate3:stockpile:create",
        )
    )
    equivalent = await executor.execute(
        intent(
            source="gate3",
            priority=Priority.P7_MAINTENANCE,
            kind="stockpile_create",
            semantic="stockpile_create",
            args={"body": body},
            created_game_tick=10,
            action_class=ActionClass.DESIGNATION,
            idempotency_key="gate3:stockpile:equiv",
        )
    )
    assert first == ActionResult.ACCEPTED_PENDING
    assert equivalent == ActionResult.ALREADY_SATISFIED
    assert transport.calls == 1
    assert len(zones) == 1
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_first_create_snapshots_before_state(tmp_path: Path) -> None:
    shared = ColonyState(game_tick=10, zones=[])

    class RecordingTransport(CountingTransport):
        async def request(self, method: str, route: str, **kwargs: object) -> object:  # type: ignore[override]
            shared.zones.append({"label": "stockpile_A"})
            return await super().request(method, route, **kwargs)

    transport = RecordingTransport()
    ledger = Ledger(tmp_path / "snapshot.sqlite3")

    async def observe() -> ColonyState:
        return shared

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe)
    first = await executor.execute(
        intent(
            source="gate3",
            priority=Priority.P7_MAINTENANCE,
            kind="stockpile_create",
            semantic="stockpile_create",
            args={
                "body": {
                    "map_id": 0,
                    "name": "stockpile_A",
                    "point_a": {"x": 1, "y": 0, "z": 1},
                    "point_b": {"x": 2, "y": 0, "z": 2},
                }
            },
            created_game_tick=10,
            action_class=ActionClass.DESIGNATION,
            idempotency_key="gate3:stockpile:snapshot",
        )
    )
    assert first == ActionResult.ACCEPTED_PENDING
    assert transport.calls == 1
    ledger.close()
    await transport.aclose()
