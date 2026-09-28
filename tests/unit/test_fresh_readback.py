"""SS-FIX-02: work priority / forbid / research outcomes come from a fresh targeted readback."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import Settings
from rimplayer.executor import READBACK_MAX_READS, ActionExecutor, ExecutorContext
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
from rimplayer.mutation_outcome import READBACK_SPECS
from rimplayer.observer import Observer
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.world_cache import WorldCache


def _ok(data: object = None, route: str = "/x", method: str = "POST") -> TransportResult:
    return TransportResult(
        category=TransportCategory.TRANSPORT_SUCCESS,
        method=method,
        route=route,
        http_status=200,
        envelope=ApiEnvelope(success=True, data=data if data is not None else {}, errors=[], warnings=[]),
        is_mutation=method != "GET",
    )


def _pawn(pawn_id: int, rows: dict[str, int]) -> dict[str, Any]:
    return {
        "id": pawn_id,
        "skills": {"Shooting": 3},
        "work_info": {
            "work_priorities": [{"work_type": k, "priority": v} for k, v in rows.items()]
        },
    }


def _thing(thing_id: int, forbidden: bool | None) -> dict[str, Any]:
    row: dict[str, Any] = {"thing_id": thing_id, "def_name": "Leather_Pig", "categories": ["Leathers"]}
    if forbidden is not None:
        row["is_forbidden"] = forbidden
    return row


def _make(semantic: str, body: dict[str, Any] | None = None, query: dict[str, Any] | None = None) -> ActionIntent:
    args: dict[str, Any] = {}
    if body is not None:
        args["body"] = body
    if query is not None:
        args["query"] = query
    return intent(
        source="production",
        priority=Priority.P7_MAINTENANCE,
        kind=semantic,
        semantic=semantic,
        args=args,
        created_game_tick=10,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"{semantic}:{body}:{query}",
        claim_ownership=False,
    )


def _forbid(ids: list[int], forbidden: bool) -> ActionIntent:
    return _make("set_forbidden", body={"thing_ids": ids, "map_id": 0, "forbidden": forbidden})


def _research(name: str) -> ActionIntent:
    return _make("set_research", query={"name": name})


def _work(pawn_id: int, work: str, priority: int) -> ActionIntent:
    return _make("set_work_priority", body={"id": pawn_id, "work": work, "priority": priority})


class PostTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.posts = 0

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        self.posts += 1
        return _ok(route=route, method=method)


def _executor(
    tmp_path: Path, before: ColonyState, readback: Any
) -> tuple[ActionExecutor, PostTransport]:
    transport = PostTransport()

    async def observe() -> ColonyState:
        return before

    executor = ActionExecutor(
        transport,
        Ledger(tmp_path / "rb.sqlite3"),
        IntentArbiter(),
        Verifier(),
        observe,
        ExecutorContext(run_id="r1"),
        readback=readback,
    )
    executor.readback_retry_delay_s = 0
    return executor, transport


def _row(tmp_path: Path) -> tuple[str, str, str | None]:
    conn = sqlite3.connect(tmp_path / "rb.sqlite3")
    try:
        return conn.execute(
            "SELECT result, outcome_class, category FROM actions WHERE run_id='r1' ORDER BY rowid DESC"
        ).fetchone()
    finally:
        conn.close()


def _reader(*states: ColonyState | None) -> tuple[Any, list[int]]:
    calls: list[int] = []

    async def readback(item: ActionIntent) -> ColonyState | None:
        calls.append(1)
        return states[min(len(calls), len(states)) - 1]

    return readback, calls


# --- Verifier readbacks -------------------------------------------------------------------


def test_forbid_readback_all_none_mixed_missing() -> None:
    verifier = Verifier()
    state = ColonyState(things=[_thing(1, False), _thing(2, False), _thing(3, True), _thing(4, None)])
    assert verifier.effect_observed(_forbid([1, 2], False), state) is True
    assert verifier.effect_observed(_forbid([1, 2], True), state) is False
    assert verifier.effect_observed(_forbid([1, 3], False), state) is None
    assert verifier.effect_observed(_forbid([1, 99], False), state) is None
    assert verifier.effect_observed(_forbid([4], False), state) is None


def test_research_readback_uses_progress_defname() -> None:
    verifier = Verifier()
    assert verifier.effect_observed(
        _research("RecurveBow"), ColonyState(research={"progress": {"name": "RecurveBow"}})
    ) is True
    assert verifier.effect_observed(
        _research("RecurveBow"), ColonyState(research={"progress": {"name": "none"}})
    ) is False
    assert verifier.effect_observed(_research("RecurveBow"), ColonyState(research={})) is None
    assert verifier.effect_observed(
        _research("RecurveBow"), ColonyState(research={"progress": {"label": "recurve bow"}})
    ) is None


def test_work_priority_readback_mode_aware() -> None:
    verifier = Verifier()
    simple = ColonyState(pawns=[_pawn(1, {"Hunting": 3, "Growing": 3})])
    manual = ColonyState(pawns=[_pawn(1, {"Hunting": 1, "Growing": 3})])
    assert verifier.effect_observed(_work(1, "Growing", 1), simple) is True
    assert verifier.effect_observed(_work(1, "Cooking", 1), simple) is False
    assert verifier.effect_observed(_work(1, "Growing", 0), simple) is False
    assert verifier.effect_observed(_work(1, "Cooking", 0), simple) is True
    assert verifier.effect_observed(_work(1, "Hunting", 1), manual) is True
    assert verifier.effect_observed(_work(1, "Growing", 1), manual) is False
    assert verifier.effect_observed(_work(1, "Growing", 1), ColonyState(pawns=[{"id": 1}])) is None


def test_readback_specs_declare_sources() -> None:
    for semantic in ("set_work_priority", "set_forbidden", "set_research"):
        assert READBACK_SPECS[semantic].has_readback


# --- Executor fresh readback ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_unforbid_verified_by_fresh_readback(tmp_path: Path) -> None:
    before = ColonyState(things=[_thing(5, True)])
    readback, calls = _reader(ColonyState(things=[_thing(5, False)]))
    executor, transport = _executor(tmp_path, before, readback)
    assert await executor.execute(_forbid([5], False)) == ActionResult.SUCCESS
    assert transport.posts == 1
    assert calls == [1]
    assert _row(tmp_path) == ("SUCCESS", "VERIFIED_EFFECT", "READBACK_FRESH")


@pytest.mark.asyncio
async def test_no_effect_after_bounded_reads(tmp_path: Path) -> None:
    before = ColonyState(things=[_thing(5, True)])
    readback, calls = _reader(ColonyState(things=[_thing(5, True)]))
    executor, _ = _executor(tmp_path, before, readback)
    assert await executor.execute(_forbid([5], False)) == ActionResult.SUCCESS
    assert len(calls) == READBACK_MAX_READS == 2
    assert _row(tmp_path) == ("SUCCESS", "NO_EFFECT", "READBACK_FRESH")
    assert executor.last_outcome is not None and executor.last_outcome.value == "NO_EFFECT"


@pytest.mark.asyncio
async def test_second_read_can_verify(tmp_path: Path) -> None:
    before = ColonyState(research={"progress": {"name": "none"}})
    readback, calls = _reader(
        ColonyState(research={"progress": {"name": "none"}}),
        ColonyState(research={"progress": {"name": "RecurveBow"}}),
    )
    executor, _ = _executor(tmp_path, before, readback)
    await executor.execute(_research("RecurveBow"))
    assert len(calls) == 2
    assert _row(tmp_path)[1] == "VERIFIED_EFFECT"


@pytest.mark.asyncio
async def test_stale_after_state_never_used(tmp_path: Path) -> None:
    before = ColonyState(things=[_thing(5, True)])
    executor, _ = _executor(tmp_path, before, None)
    await executor.execute(_forbid([5], False))
    assert _row(tmp_path) == ("SUCCESS", "SUBMITTED_UNVERIFIED", "READBACK_UNAVAILABLE")


@pytest.mark.asyncio
async def test_readback_none_timeout_and_exception_are_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = ColonyState(things=[_thing(5, True)])
    readback, _ = _reader(None)
    executor, _ = _executor(tmp_path, before, readback)
    await executor.execute(_forbid([5], False))
    assert _row(tmp_path) == ("SUCCESS", "SUBMITTED_UNVERIFIED", "READBACK_UNAVAILABLE")

    monkeypatch.setattr("rimplayer.executor.READBACK_TIMEOUT_S", 0.01)

    async def slow(item: ActionIntent) -> ColonyState | None:
        await asyncio.sleep(1)
        return None

    executor, _ = _executor(tmp_path, before, slow)
    await executor.execute(_forbid([5], True))
    assert _row(tmp_path) == ("SUCCESS", "SUBMITTED_UNVERIFIED", "READBACK_TIMEOUT")

    async def broken(item: ActionIntent) -> ColonyState | None:
        raise RuntimeError("boom")

    executor, _ = _executor(tmp_path, ColonyState(things=[_thing(6, True)]), broken)
    await executor.execute(_forbid([6], False))
    assert _row(tmp_path) == ("SUCCESS", "SUBMITTED_UNVERIFIED", "READBACK_FAILED")


@pytest.mark.asyncio
async def test_work_priority_enable_verified(tmp_path: Path) -> None:
    before = ColonyState(pawns=[_pawn(1, {"Hunting": 3})])
    readback, _ = _reader(ColonyState(pawns=[_pawn(1, {"Hunting": 3, "Growing": 3})]))
    executor, _ = _executor(tmp_path, before, readback)
    await executor.execute(_work(1, "Growing", 1))
    assert _row(tmp_path) == ("SUCCESS", "VERIFIED_EFFECT", "READBACK_FRESH")


@pytest.mark.asyncio
async def test_readback_not_called_for_other_semantics(tmp_path: Path) -> None:
    readback, calls = _reader(ColonyState())
    executor, _ = _executor(tmp_path, ColonyState(), readback)
    await executor.execute(_make("close_window", body={"window_type": "Dialog_MessageBox"}))
    assert calls == []


# --- Observer targeted re-read -------------------------------------------------------------


class GetTransport(Transport):
    def __init__(self, payloads: dict[str, object]) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.payloads = payloads
        self.gets: list[tuple[str, object]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        self.gets.append((route, kwargs.get("query")))
        if route not in self.payloads:
            return TransportResult(
                category=TransportCategory.API_FAILURE, method=method, route=route, is_mutation=False
            )
        return _ok(self.payloads[route], route=route, method=method)


def _observer(payloads: dict[str, object]) -> tuple[Observer, GetTransport]:
    transport = GetTransport(payloads)
    return Observer(transport, WorldCache(transport), Settings()), transport


@pytest.mark.asyncio
async def test_observer_refreshes_only_the_proving_route() -> None:
    observer, transport = _observer({"/api/v1/map/things": [_thing(5, False)]})
    observer.state.map_id = 0
    state = await observer.refresh_readback("set_forbidden")
    assert state is not None and state.things == [_thing(5, False)]
    assert transport.gets == [("/api/v1/map/things", {"map_id": 0})]


@pytest.mark.asyncio
async def test_observer_research_progress_merges_into_research() -> None:
    observer, transport = _observer({"/api/v1/research/progress": {"name": "RecurveBow"}})
    observer.state.research = {"projects": [{"name": "RecurveBow"}]}
    state = await observer.refresh_readback("set_research")
    assert state is not None
    assert state.research == {"projects": [{"name": "RecurveBow"}], "progress": {"name": "RecurveBow"}}
    assert [route for route, _ in transport.gets] == ["/api/v1/research/progress"]


@pytest.mark.asyncio
async def test_observer_detailed_falls_back_to_v1() -> None:
    v1 = [
        {
            "colonist": {"id": 1, "name": "A"},
            "colonist_work_info": {
                "skills": [{"name": "Shooting", "level": 3}],
                "work_priorities": [{"work_type": "Growing", "priority": 3}],
            },
        }
    ]
    observer, transport = _observer({"/api/v1/colonists/detailed": v1})
    state = await observer.refresh_readback("set_work_priority")
    assert [route for route, _ in transport.gets] == [
        "/api/v2/colonists/detailed",
        "/api/v1/colonists/detailed",
    ]
    assert state is not None
    assert Verifier().effect_observed(_work(1, "Growing", 1), state) is True


@pytest.mark.asyncio
async def test_observer_readback_unavailable_cases() -> None:
    observer, transport = _observer({})
    assert await observer.refresh_readback("set_forbidden") is None
    assert await observer.refresh_readback("close_window") is None
    observer.paused = True
    before = len(transport.gets)
    assert await observer.refresh_readback("set_research") is None
    assert len(transport.gets) == before
