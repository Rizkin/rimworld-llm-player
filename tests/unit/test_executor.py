from __future__ import annotations

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult, Priority, TransportCategory
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier


class DummyTransport(Transport):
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
            envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
            is_mutation=True,
        )


@pytest.mark.asyncio
async def test_priority_and_ownership(tmp_path: object) -> None:
    from pathlib import Path

    transport = DummyTransport()
    ledger = Ledger(Path(str(tmp_path)) / "x.sqlite3")
    arbiter = IntentArbiter()
    state = ColonyState(game_tick=10, pawns=[{"id": 17, "is_drafted": True}])

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)
    arbiter.own(17, "combat", 2)
    research = intent(
        source="planner",
        priority=Priority.P8_STRATEGIC,
        kind="set_research",
        semantic="set_research",
        args={"query": {"name": "Electricity"}},
        created_game_tick=10,
        target_pawn_ids=[17],
    )
    result = await executor.execute(research)
    assert result == ActionResult.DEFERRED
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_idempotency_and_no_duplicate_write(tmp_path: object) -> None:
    from pathlib import Path

    transport = DummyTransport()
    ledger = Ledger(Path(str(tmp_path)) / "y.sqlite3")
    arbiter = IntentArbiter()
    state = ColonyState(game_tick=10, pawns=[{"id": 1, "is_drafted": False}])

    async def observe() -> ColonyState:
        return state

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)
    item = intent(
        source="combat",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=10,
        target_pawn_ids=[1],
        idempotency_key="draft:1:on",
    )
    first = await executor.execute(item)
    second = await executor.execute(item)
    assert first in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING, ActionResult.FAILED_VERIFIED}
    assert second == ActionResult.ALREADY_SATISFIED
    assert transport.calls == 1
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_expiry_and_circuit(tmp_path: object) -> None:
    from pathlib import Path

    arbiter = IntentArbiter()
    item = intent(
        source="x",
        priority=Priority.P7_MAINTENANCE,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=1,
        expires_game_tick=5,
        target_pawn_ids=[1],
    )
    assert arbiter.decide(item, 10) == ActionResult.REJECTED
    for _ in range(5):
        arbiter.mark_failure("set_draft:on")
    item2 = intent(
        source="x",
        priority=Priority.P7_MAINTENANCE,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 1, "is_drafted": True}},
        created_game_tick=1,
        target_pawn_ids=[1],
        idempotency_key="other",
    )
    assert arbiter.decide(item2, 1) == ActionResult.CIRCUIT_OPEN
    ledger = Ledger(Path(str(tmp_path)) / "z.sqlite3")
    ledger.close()


@pytest.mark.asyncio
async def test_run_in_background_sends_json_true(tmp_path: object) -> None:
    from pathlib import Path

    class CaptureTransport(DummyTransport):
        def __init__(self) -> None:
            super().__init__()
            self.json_bodies: list[object] = []

        async def request(self, method: str, route: str, **kwargs: object) -> object:  # type: ignore[override]
            self.json_bodies.append(kwargs.get("json_body"))
            return await super().request(method, route, **kwargs)

    transport = CaptureTransport()
    ledger = Ledger(Path(str(tmp_path)) / "bg.sqlite3")
    arbiter = IntentArbiter()

    async def observe() -> ColonyState:
        return ColonyState(game_tick=1)

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)
    result = await executor.execute(
        intent(
            source="probe",
            priority=Priority.P0_LIFECYCLE,
            kind="run_in_background",
            semantic="run_in_background",
            args={"body": True},
            created_game_tick=1,
            idempotency_key="probe:run-in-background",
        )
    )
    assert result == ActionResult.SUCCESS
    assert transport.json_bodies == [True]
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_cache_disable_rejected_outside_probe(tmp_path: object) -> None:
    from pathlib import Path

    transport = DummyTransport()
    ledger = Ledger(Path(str(tmp_path)) / "cache.sqlite3")
    arbiter = IntentArbiter()

    async def observe() -> ColonyState:
        return ColonyState(game_tick=1)

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)
    result = await executor.execute(
        intent(
            source="probe",
            priority=Priority.P0_LIFECYCLE,
            kind="cache_disable",
            semantic="cache_disable",
            args={},
            created_game_tick=1,
            idempotency_key="probe:cache_disable",
        )
    )
    assert result == ActionResult.REJECTED
    assert transport.calls == 0
    ledger.close()
    await transport.aclose()


@pytest.mark.asyncio
async def test_cache_disable_allowed_in_probe(tmp_path: object) -> None:
    from pathlib import Path

    from rimplayer.executor import ExecutorContext

    transport = DummyTransport()
    ledger = Ledger(Path(str(tmp_path)) / "cache-ok.sqlite3")
    arbiter = IntentArbiter()

    async def observe() -> ColonyState:
        return ColonyState(game_tick=1)

    executor = ActionExecutor(
        transport,
        ledger,
        arbiter,
        Verifier(),
        observe,
        ExecutorContext(diagnostic_probe=True),
    )
    result = await executor.execute(
        intent(
            source="probe",
            priority=Priority.P0_LIFECYCLE,
            kind="cache_disable",
            semantic="cache_disable",
            args={},
            created_game_tick=1,
            idempotency_key="probe:cache_disable",
        )
    )
    assert result == ActionResult.SUCCESS
    assert transport.calls == 1
    ledger.close()
    await transport.aclose()
