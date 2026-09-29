"""SS-FIX-09 / SS-FIX-06 (stockpile part): bill and stockpile mutation DTOs match RIMAPI 1.10.0.

Wire facts (VERIFIED_BINARY, RIMAPI.dll sha256 daa5163c...; bundled docs BillController.yml):
bill/update, bill/suspend and bill/remove read ``building_id`` and ``bill_id`` with
``RequestParser.GetIntParameter`` from the query string; ``bill_id`` matches ``Bill.loadID``.
LP-03 showed the old ``load_id`` shape fail with "Required parameter 'building_id' ...".
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import AuthorizationError, authorize, mutation_for_semantic
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import (
    ActionClass,
    ActionResult,
    ApiEnvelope,
    BillTargetQuery,
    Priority,
    TransportCategory,
    TransportResult,
)
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier

UPDATE = ("PUT", "/api/v1/buildings/bill/update")
SUSPEND = ("PUT", "/api/v1/buildings/bill/suspend")
REMOVE = ("DELETE", "/api/v1/buildings/bill/remove")
TARGET = {"building_id": 14502, "bill_id": 402}


def _auth(
    route: tuple[str, str], semantic: str, body: Any = None, query: Any = None
) -> tuple[Any, dict[str, Any] | None]:
    _allowed, dumped_body, dumped_query = authorize(
        route[0], route[1], semantic=semantic, body=body, query=query
    )
    return dumped_body, dumped_query


# --- bill_update -------------------------------------------------------------------------


def test_bill_update_sends_building_and_bill_id_in_query() -> None:
    body, query = _auth(
        UPDATE, "bill_update", body={"repeat_mode": "TargetCount", "target_count": 10}, query=TARGET
    )
    assert query == {"building_id": 14502, "bill_id": 402}
    assert body == {"repeat_mode": "TargetCount", "target_count": 10}


def test_bill_update_accepts_each_documented_field() -> None:
    body, _ = _auth(
        UPDATE,
        "bill_update",
        body={"repeat_mode": "RepeatCount", "repeat_count": 5, "suspended": False},
        query=TARGET,
    )
    assert body == {"repeat_mode": "RepeatCount", "repeat_count": 5, "suspended": False}


@pytest.mark.parametrize(
    "body",
    [
        {"load_id": 402, "repeat_count": 5},
        {"allowed_ingredient_defs": ["Steel"]},
        {"allowed_materials": ["Steel"]},
        {"store_mode": "BestStockpile"},
    ],
)
def test_bill_update_rejects_fields_outside_the_typed_subset(body: dict[str, Any]) -> None:
    with pytest.raises(AuthorizationError):
        _auth(UPDATE, "bill_update", body=body, query=TARGET)


@pytest.mark.parametrize(
    "query",
    [
        None,
        {},
        {"load_id": 402},
        {"building_id": 14502},
        {"bill_id": 402},
        {"building_id": "14502", "bill_id": 402},
        {"building_id": 14502, "bill_id": 402, "map_id": 0},
    ],
)
def test_bill_update_requires_exact_integer_target_query(query: dict[str, Any] | None) -> None:
    with pytest.raises(AuthorizationError):
        _auth(UPDATE, "bill_update", body={"repeat_count": 1}, query=query)


@pytest.mark.parametrize(
    "body",
    [
        {"repeat_mode": "DoForever"},
        {"repeat_mode": "forever"},
        {"repeat_count": -1},
        {"target_count": -5},
        {"repeat_count": "5"},
    ],
)
def test_bill_update_rejects_invalid_values(body: dict[str, Any]) -> None:
    with pytest.raises(AuthorizationError):
        _auth(UPDATE, "bill_update", body=body, query=TARGET)


# --- bill_suspend / bill_delete ----------------------------------------------------------


def test_bill_suspend_body_is_only_suspended_and_target_in_query() -> None:
    body, query = _auth(SUSPEND, "bill_suspend", body={"suspended": True}, query=TARGET)
    assert body == {"suspended": True}
    assert query == TARGET


def test_bill_suspend_rejects_old_load_id_body_and_missing_query() -> None:
    with pytest.raises(AuthorizationError):
        _auth(SUSPEND, "bill_suspend", body={"load_id": 402, "suspended": True}, query=TARGET)
    with pytest.raises(AuthorizationError):
        _auth(SUSPEND, "bill_suspend", body={"suspended": True})
    with pytest.raises(AuthorizationError):
        _auth(SUSPEND, "bill_suspend", body={}, query=TARGET)


def test_bill_delete_uses_target_query_and_empty_body() -> None:
    body, query = _auth(REMOVE, "bill_delete", query=TARGET)
    assert body == {}
    assert query == TARGET


def test_bill_delete_rejects_old_load_id_query() -> None:
    with pytest.raises(AuthorizationError):
        _auth(REMOVE, "bill_delete", query={"load_id": 402})
    with pytest.raises(AuthorizationError):
        _auth(REMOVE, "bill_delete", body={"bill_id": 402}, query=TARGET)


def test_bill_routes_share_the_target_query_model() -> None:
    for semantic in ("bill_update", "bill_suspend", "bill_delete"):
        mutation = mutation_for_semantic(semantic)
        assert mutation is not None
        assert mutation.query_model is BillTargetQuery
        assert mutation.request_model.model_config.get("extra") == "forbid"
    assert BillTargetQuery.model_config.get("extra") == "forbid"
    assert BillTargetQuery.model_config.get("strict") is True


# --- bill_add repeat mode ----------------------------------------------------------------


def test_bill_add_repeat_mode_limited_to_bill_repeat_mode_defs() -> None:
    route = ("POST", "/api/v1/buildings/bills/add")
    body, _ = _auth(
        route,
        "bill_add",
        body={"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
        query={"building_id": 9},
    )
    assert body["repeat_mode"] == "Forever"
    with pytest.raises(AuthorizationError):
        _auth(
            route,
            "bill_add",
            body={"recipe_def_name": "CookMealSimple", "repeat_mode": "DoForever"},
            query={"building_id": 9},
        )


# --- stockpile_update --------------------------------------------------------------------


def test_stockpile_update_name_and_priority_pass() -> None:
    body, _ = _auth(
        ("POST", "/api/v1/map/zone/stockpile/update"),
        "stockpile_update",
        body={"zone_id": 7, "name": "food", "priority": 3},
    )
    assert body == {"zone_id": 7, "name": "food", "priority": 3}


@pytest.mark.parametrize(
    "field",
    [
        "allowed_item_defs",
        "allowed_item_categories",
        "add_item_defs",
        "add_item_categories",
        "remove_item_defs",
        "remove_item_categories",
    ],
)
def test_stockpile_update_filter_fields_fail_locally(field: str) -> None:
    with pytest.raises(AuthorizationError):
        _auth(
            ("POST", "/api/v1/map/zone/stockpile/update"),
            "stockpile_update",
            body={"zone_id": 7, field: ["MealSimple"]},
        )


# --- executor wiring (mocked transport, no network) --------------------------------------


class RecordingTransport(Transport):
    def __init__(self, result: TransportResult) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append({"method": method, "route": route, **kwargs})
        return self.result


def _ok(method: str, route: str) -> TransportResult:
    return TransportResult(
        category=TransportCategory.TRANSPORT_SUCCESS,
        method=method,
        route=route,
        http_status=200,
        envelope=ApiEnvelope(success=True, data=None, errors=[], warnings=[]),
        is_mutation=True,
    )


def _bill_intent(semantic: str, body: dict[str, Any] | None) -> ActionIntent:
    args: dict[str, Any] = {"query": dict(TARGET)}
    if body is not None:
        args["body"] = body
    return intent(
        source="steward",
        priority=Priority.P9_OPTIONAL,
        kind=semantic,
        semantic=semantic,
        args=args,
        created_game_tick=10,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"test:{semantic}",
        claim_ownership=False,
    )


def _executor(tmp_path: Path, transport: Transport) -> ActionExecutor:
    async def observe() -> ColonyState:
        return ColonyState(game_tick=10)

    return ActionExecutor(
        transport,
        Ledger(tmp_path / "bill.sqlite3"),
        IntentArbiter(),
        Verifier(),
        observe,
        ExecutorContext(run_id="r1"),
    )


@pytest.mark.parametrize(
    ("semantic", "route", "body", "wire_body"),
    [
        ("bill_update", UPDATE, {"repeat_count": 3}, {"repeat_count": 3}),
        ("bill_suspend", SUSPEND, {"suspended": True}, {"suspended": True}),
        ("bill_delete", REMOVE, None, {}),
    ],
)
def test_executor_sends_target_in_query_and_labels_unverified(
    tmp_path: Path,
    semantic: str,
    route: tuple[str, str],
    body: dict[str, Any] | None,
    wire_body: dict[str, Any],
) -> None:
    transport = RecordingTransport(_ok(*route))
    executor = _executor(tmp_path, transport)
    result = asyncio.run(executor.execute(_bill_intent(semantic, body)))
    assert result == ActionResult.SUCCESS
    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert (call["method"], call["route"]) == route
    assert call["query"] == TARGET
    assert call["json_body"] == wire_body
    # Without a readback callback there is no fresh bills read, so a 2xx is never VERIFIED_EFFECT.
    assert executor.last_outcome == MutationOutcome.SUBMITTED_UNVERIFIED


def test_executor_old_load_id_shape_never_reaches_rimapi(tmp_path: Path) -> None:
    transport = RecordingTransport(_ok(*SUSPEND))
    executor = _executor(tmp_path, transport)
    stale = intent(
        source="steward",
        priority=Priority.P9_OPTIONAL,
        kind="bill_suspend",
        semantic="bill_suspend",
        args={"body": {"load_id": 402, "suspended": True}},
        created_game_tick=10,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="test:stale",
        claim_ownership=False,
    )
    assert asyncio.run(executor.execute(stale)) == ActionResult.REJECTED
    assert transport.calls == []


def test_executor_game_rejection_stays_game_rejected(tmp_path: Path) -> None:
    refused = TransportResult(
        category=TransportCategory.API_FAILURE,
        method="PUT",
        route=SUSPEND[1],
        http_status=500,
        error_message="Bill 402 not found on building 14502",
        is_mutation=True,
    )
    transport = RecordingTransport(refused)
    executor = _executor(tmp_path, transport)
    result = asyncio.run(executor.execute(_bill_intent("bill_suspend", {"suspended": False})))
    assert result == ActionResult.REJECTED
    assert executor.last_outcome == MutationOutcome.GAME_REJECTED
