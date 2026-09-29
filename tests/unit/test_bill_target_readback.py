"""bill_update / bill_suspend / bill_delete outcomes from a fresh GET /buildings/bills?building_id read.

Rows are the live shapes captured on v21_base_worktable (FueledStove id 35200, first bill load_id 0):
artifacts/worktable_bill_probe/20260929_171829/EVIDENCE/LIVE_SHAPES.json.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.config import Settings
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
from rimplayer.mutation_outcome import READBACK_SPECS
from rimplayer.observer import BILL_READBACK_SEMANTICS, Observer
from rimplayer.state import BILLS_READ_ROUTE, ColonyState, bills_read_for
from rimplayer.transport import Transport
from rimplayer.verification import BILL_TARGET_KINDS, FRESH_READBACK_SEMANTICS, Verifier
from rimplayer.world_cache import WorldCache

STOVE = 35200
TARGET = {"building_id": STOVE, "bill_id": 0}

# GET /api/v1/buildings/bills?building_id=35200 row after bill_add (live; material lists shortened).
LIVE_ROW_AFTER_ADD: dict[str, Any] = {
    "load_id": 0,
    "recipe_def_name": "CookMealSimple",
    "recipe_label": "cook simple meal",
    "suspended": False,
    "paused": False,
    "repeat_mode": "RepeatCount",
    "repeat_count": 1,
    "target_count": 10,
    "store_mode": "BestStockpile",
    "pause_when_satisfied": False,
    "unpause_when_you_have": 5,
    "include_equipped": False,
    "include_tainted": False,
    "hp_range": {"min": 0.0, "max": 1.0},
    "quality_range": {"min": 0, "max": 6},
    "limit_to_allowed_stuff": False,
    "ingredient_search_radius": 999.0,
    "allowed_skill_range": {"min": 0, "max": 20},
    "player_custom_name": "Not supported",
    "allowed_materials": ["Meat_Bear_Grizzly", "Meat_Cassowary", "Meat_Cougar"],
    "available_materials": ["Meat_Twisted", "Meat_Bear_Grizzly", "Meat_Cassowary"],
}
LIVE_ROW_AFTER_UPDATE = {**LIVE_ROW_AFTER_ADD, "repeat_count": 2}
LIVE_ROW_AFTER_SUSPEND = {**LIVE_ROW_AFTER_UPDATE, "suspended": True}


def _read(rows: list[dict[str, Any]] | None, building_id: int = STOVE) -> ColonyState:
    """State as the observer leaves it after a bills read of one building (rows tagged)."""
    if rows is None:
        return ColonyState()
    tagged = [{**row, "building_id": building_id} for row in rows]
    return ColonyState(bills=tagged, raw_strategic={BILLS_READ_ROUTE: {building_id: tagged}})


def _make(kind: str, body: dict[str, Any] | None = None, query: dict[str, Any] | None = None) -> ActionIntent:
    args: dict[str, Any] = {"query": dict(TARGET) if query is None else query}
    if body is not None:
        args["body"] = body
    return intent(
        source="production",
        priority=Priority.P7_MAINTENANCE,
        kind=kind,
        semantic=kind,
        args=args,
        created_game_tick=10,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"{kind}:{body}:{args['query']}",
        claim_ownership=False,
    )


UPDATE = _make("bill_update", {"repeat_mode": "RepeatCount", "repeat_count": 2})
SUSPEND = _make("bill_suspend", {"suspended": True})
DELETE = _make("bill_delete", {})


# --- Verifier -----------------------------------------------------------------------------


def test_update_effect_from_live_rows() -> None:
    verifier = Verifier()
    assert verifier.effect_observed(UPDATE, _read([LIVE_ROW_AFTER_ADD])) is False
    assert verifier.effect_observed(UPDATE, _read([LIVE_ROW_AFTER_UPDATE])) is True


def test_suspend_effect_from_live_rows() -> None:
    verifier = Verifier()
    assert verifier.effect_observed(SUSPEND, _read([LIVE_ROW_AFTER_UPDATE])) is False
    assert verifier.effect_observed(SUSPEND, _read([LIVE_ROW_AFTER_SUSPEND])) is True


def test_delete_effect_needs_a_read_of_that_building() -> None:
    verifier = Verifier()
    assert verifier.effect_observed(DELETE, _read([LIVE_ROW_AFTER_SUSPEND])) is False
    assert verifier.effect_observed(DELETE, _read([])) is True
    assert verifier.effect_observed(DELETE, ColonyState()) is None
    other_building = _read([], building_id=999)
    assert verifier.effect_observed(DELETE, other_building) is None


def test_load_id_zero_is_an_identity_not_missing() -> None:
    other = {**LIVE_ROW_AFTER_UPDATE, "load_id": 7, "repeat_count": 1}
    state = _read([other, LIVE_ROW_AFTER_UPDATE])
    assert Verifier().effect_observed(UPDATE, state) is True
    assert Verifier().effect_observed(DELETE, state) is False


def test_unknown_cases_are_none_not_false() -> None:
    verifier = Verifier()
    assert verifier.effect_observed(UPDATE, ColonyState()) is None
    assert verifier.effect_observed(UPDATE, _read([])) is None
    missing_fields = _make("bill_update", {"repeat_count": None})
    assert verifier.effect_observed(missing_fields, _read([LIVE_ROW_AFTER_ADD])) is None
    no_bill_id = _make("bill_update", {"repeat_count": 2}, query={"building_id": STOVE})
    assert verifier.effect_observed(no_bill_id, _read([LIVE_ROW_AFTER_UPDATE])) is None
    bool_id = _make("bill_delete", {}, query={"building_id": STOVE, "bill_id": False})
    assert verifier.effect_observed(bool_id, _read([])) is None


def test_bill_target_writes_never_precheck_satisfied() -> None:
    state = _read([LIVE_ROW_AFTER_SUSPEND])
    for item in (UPDATE, SUSPEND):
        assert Verifier().classify_acceptance(item, state, state) != ActionResult.ALREADY_SATISFIED
    assert Verifier().classify_acceptance(DELETE, _read([]), _read([])) != ActionResult.ALREADY_SATISFIED


def test_semantic_sets_and_specs_agree() -> None:
    assert BILL_READBACK_SEMANTICS == BILL_TARGET_KINDS
    assert BILL_TARGET_KINDS <= FRESH_READBACK_SEMANTICS
    for kind in BILL_TARGET_KINDS:
        assert READBACK_SPECS[kind].has_readback


# --- Executor: fresh before and after reads ------------------------------------------------


class PostTransport(Transport):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.posts = 0

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:  # type: ignore[override]
        self.posts += 1
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data=None, errors=[], warnings=[]),
            is_mutation=True,
        )


def _reader(*states: ColonyState | None) -> tuple[Any, list[ActionIntent]]:
    calls: list[ActionIntent] = []

    async def readback(item: ActionIntent) -> ColonyState | None:
        calls.append(item)
        return states[min(len(calls), len(states)) - 1]

    return readback, calls


def _executor(tmp_path: Path, readback: Any) -> tuple[ActionExecutor, PostTransport]:
    transport = PostTransport()

    async def observe() -> ColonyState:
        # Cached state from before the bill existed: must not be used as before-proof.
        return ColonyState(game_tick=10)

    executor = ActionExecutor(
        transport,
        Ledger(tmp_path / "bills.sqlite3"),
        IntentArbiter(),
        Verifier(),
        observe,
        ExecutorContext(run_id="r1"),
        readback=readback,
    )
    executor.readback_retry_delay_s = 0
    return executor, transport


def _row(tmp_path: Path) -> tuple[str, str, str | None]:
    conn = sqlite3.connect(tmp_path / "bills.sqlite3")
    try:
        return conn.execute(
            "SELECT result, outcome_class, category FROM actions WHERE run_id='r1' ORDER BY rowid DESC"
        ).fetchone()
    finally:
        conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("item", "before", "after"),
    [
        (UPDATE, LIVE_ROW_AFTER_ADD, LIVE_ROW_AFTER_UPDATE),
        (SUSPEND, LIVE_ROW_AFTER_UPDATE, LIVE_ROW_AFTER_SUSPEND),
    ],
)
async def test_update_and_suspend_verified_by_fresh_reads(
    tmp_path: Path, item: ActionIntent, before: dict[str, Any], after: dict[str, Any]
) -> None:
    readback, calls = _reader(_read([before]), _read([after]))
    executor, transport = _executor(tmp_path, readback)
    assert await executor.execute(item) == ActionResult.SUCCESS
    assert transport.posts == 1
    assert len(calls) == 2 and all(c.args["query"] == TARGET for c in calls)
    assert _row(tmp_path) == ("SUCCESS", "VERIFIED_EFFECT", "READBACK_FRESH")


@pytest.mark.asyncio
async def test_delete_verified_when_row_disappears(tmp_path: Path) -> None:
    readback, _ = _reader(_read([LIVE_ROW_AFTER_SUSPEND]), _read([]))
    executor, _ = _executor(tmp_path, readback)
    await executor.execute(DELETE)
    assert _row(tmp_path) == ("SUCCESS", "VERIFIED_EFFECT", "READBACK_FRESH")


@pytest.mark.asyncio
async def test_update_ignored_by_game_is_no_effect(tmp_path: Path) -> None:
    readback, calls = _reader(_read([LIVE_ROW_AFTER_ADD]))
    executor, _ = _executor(tmp_path, readback)
    await executor.execute(UPDATE)
    assert len(calls) == 3
    assert _row(tmp_path) == ("SUCCESS", "NO_EFFECT", "READBACK_FRESH")


@pytest.mark.asyncio
async def test_failed_or_missing_reads_stay_unverified(tmp_path: Path) -> None:
    readback, _ = _reader(None)
    executor, transport = _executor(tmp_path, readback)
    await executor.execute(SUSPEND)
    assert transport.posts == 1
    assert _row(tmp_path) == ("SUCCESS", "SUBMITTED_UNVERIFIED", "READBACK_UNAVAILABLE")

    executor, _ = _executor(tmp_path, None)
    await executor.execute(DELETE)
    assert _row(tmp_path) == ("SUCCESS", "SUBMITTED_UNVERIFIED", "READBACK_UNAVAILABLE")

    readback, _ = _reader(None, _read([LIVE_ROW_AFTER_SUSPEND]))
    executor, _ = _executor(tmp_path, readback)
    await executor.execute(SUSPEND)
    assert _row(tmp_path)[1] == "SUBMITTED_UNVERIFIED"


@pytest.mark.asyncio
async def test_row_already_gone_before_delete_is_unchanged(tmp_path: Path) -> None:
    readback, _ = _reader(_read([]), _read([]))
    executor, transport = _executor(tmp_path, readback)
    await executor.execute(DELETE)
    assert transport.posts == 1
    assert _row(tmp_path)[1] == "UNCHANGED"


# --- Observer targeted read ----------------------------------------------------------------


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
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data=self.payloads[route], errors=[], warnings=[]),
            is_mutation=False,
        )


def _observer(payloads: dict[str, object]) -> tuple[Observer, GetTransport]:
    transport = GetTransport(payloads)
    return Observer(transport, WorldCache(transport), Settings()), transport


@pytest.mark.asyncio
async def test_observer_reads_only_the_target_building() -> None:
    observer, transport = _observer({BILLS_READ_ROUTE: [LIVE_ROW_AFTER_UPDATE]})
    kept = {**LIVE_ROW_AFTER_ADD, "load_id": 3, "building_id": 777}
    observer.state.bills = [kept, {**LIVE_ROW_AFTER_ADD, "building_id": STOVE}]
    state = await observer.refresh_readback("bill_update", query=dict(TARGET))
    assert transport.gets == [(BILLS_READ_ROUTE, {"building_id": STOVE})]
    assert state is not None
    assert state.bills == [kept, {**LIVE_ROW_AFTER_UPDATE, "building_id": STOVE}]
    assert bills_read_for(state, STOVE) == [{**LIVE_ROW_AFTER_UPDATE, "building_id": STOVE}]
    assert bills_read_for(state, 777) is None
    assert Verifier().effect_observed(UPDATE, state) is True


@pytest.mark.asyncio
async def test_observer_empty_read_proves_absence_failed_read_does_not() -> None:
    observer, _ = _observer({BILLS_READ_ROUTE: []})
    state = await observer.refresh_readback("bill_delete", query=dict(TARGET))
    assert state is not None and bills_read_for(state, STOVE) == []
    observer, _ = _observer({})
    assert await observer.refresh_readback("bill_delete", query=dict(TARGET)) is None


@pytest.mark.asyncio
async def test_strategic_poll_records_per_building_reads() -> None:
    table = {"id": STOVE, "thing_def": "FueledStove", "label": "fueled stove",
             "position": {"x": 120, "y": 0, "z": 111}, "bills_count": 1}
    observer, _ = _observer({"/api/v1/map/work-tables": [table], BILLS_READ_ROUTE: [LIVE_ROW_AFTER_ADD]})
    state = await observer.poll_strategic(force=True)
    tagged = {**LIVE_ROW_AFTER_ADD, "building_id": STOVE}
    assert state.bills == [tagged]
    assert bills_read_for(state, STOVE) == [tagged]
    assert Verifier().effect_observed(UPDATE, state) is False


@pytest.mark.asyncio
async def test_observer_bill_readback_unavailable_cases() -> None:
    observer, transport = _observer({BILLS_READ_ROUTE: []})
    assert await observer.refresh_readback("bill_suspend") is None
    assert await observer.refresh_readback("bill_suspend", query={"building_id": "35200"}) is None
    assert await observer.refresh_readback("bill_suspend", query={"building_id": True}) is None
    observer.paused = True
    assert await observer.refresh_readback("bill_suspend", query=dict(TARGET)) is None
    assert transport.gets == []
