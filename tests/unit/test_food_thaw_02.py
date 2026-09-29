"""ADR-V2_1-FOOD-THAW-02: growing-zone identity verification and deterministic meal-bill table (B-C10).

Mocked transport only. Wire facts: RIMAPI 1.10.0 CreateGrowingZoneRequestDto has no name and success
returns GrowingZoneDto {zone: {id, cells_count, ...}}; CreateBill reads building_id from the query and
returns BillDto {load_id, ...} (VERIFIED_BINARY, ADR §2).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.config import Settings
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.food_thaw import (
    ZONE_FOOTPRINTS,
    food_thaw_02_enabled,
    growing_zone_identity,
    meal_bill_present,
    select_meal_bill_table,
    set_food_thaw_02_enabled,
)
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, ApiEnvelope, Priority, TransportCategory, TransportResult
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.planner import capability_router
from rimplayer.planner.semantic_registry import get_tool
from rimplayer.planner.state import SemanticProposal
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.production import _expand_crop_intent
from rimplayer.state import ColonyState, SpatialCandidate
from rimplayer.transport import Transport
from rimplayer.verification import IDENTITY_MEMORY_MAX, Verifier
from tests.unit import food_thaw_02_corpus as corpus

GZ_ROUTE = ("POST", "/api/v1/map/zone/growing")
BILL_ROUTE = ("POST", "/api/v1/buildings/bills/add")
RECT = {"map_id": 0, "point_a": {"x": 10, "y": 0, "z": 10}, "point_b": {"x": 17, "y": 0, "z": 17}}
GROW = {"id": 0, "cells_count": 64, "label": "Growing zone 1", "base_label": "Growing zone", "type": "Zone_Growing"}
STOCK = {"id": 1, "cells_count": 36, "label": "stockpile_A", "base_label": "Stockpile zone", "type": "Zone_Stockpile"}
NEW = {"id": 3, "cells_count": 25, "label": "Growing zone 2", "base_label": "Growing zone", "type": "Zone_Growing"}
NEW2 = {"id": 4, "cells_count": 9, "label": "Growing zone 3", "base_label": "Growing zone", "type": "Zone_Growing"}
GROWER = [{"id": 670, "name": "Winnie", "work_priorities": [{"work_type": "Growing", "priority": 3}]}]


@pytest.fixture(autouse=True)
def _flag_reset() -> Iterator[None]:
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    # GROW / STOCK footprints are known and away from RECT, so the OQ-1 sliver guard admits RECT.
    ZONE_FOOTPRINTS.record(0, GROW["id"], (100, 100, 107, 107))
    ZONE_FOOTPRINTS.record(0, STOCK["id"], (120, 100, 125, 105))
    yield
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()


@pytest.fixture
def flag_on() -> None:
    set_food_thaw_02_enabled(True)


def _farm() -> SpatialCandidate:
    return SpatialCandidate(name="farm_A", cells=[{"x": 10, "z": 10}, {"x": 17, "z": 17}], valid=True, score=1.0)


def _state(zones: list[dict[str, Any]] | None = None, **extra: Any) -> ColonyState:
    return ColonyState(game_tick=1000, map_id=0, zones=[dict(z) for z in zones or []], **extra)


# Not an expand_crops key: §14's same-cycle check-zone requirement is covered in test_growing_zone_check_gate.py.
def _gz(key: str = "test:grow:farm_A", plant: str = "Plant_Potato") -> ActionIntent:
    return intent(
        source="production",
        priority=Priority.P5_CRITICAL_INFRA,
        kind="growing_zone_create",
        semantic="growing_zone_create",
        args={"body": {**RECT, "plant_def": plant}},
        created_game_tick=1000,
        action_class=ActionClass.DESIGNATION,
        idempotency_key=key,
        claim_ownership=False,
    )


def _bill(building_id: int = 501, key: str = "strategy:meal-bill:501") -> ActionIntent:
    return intent(
        source="planner:needle",
        priority=Priority.P8_STRATEGIC,
        kind="bill_add",
        semantic="bill_add",
        args={
            "body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
            "query": {"building_id": building_id},
        },
        created_game_tick=1000,
        idempotency_key=key,
    )


def _auth(route: tuple[str, str], semantic: str, body: Any, query: Any = None) -> tuple[Any, Any]:
    _allowed, dumped_body, dumped_query = authorize(route[0], route[1], semantic=semantic, body=body, query=query)
    return dumped_body, dumped_query


class ScriptedTransport(Transport):
    def __init__(self, data: object) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.data = data
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append({"method": method, "route": route, **kwargs})
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data=self.data, errors=[], warnings=[]),
            is_mutation=True,
        )


def _executor(tmp_path: Path, transport: Transport, states: list[ColonyState], verifier: Verifier) -> ActionExecutor:
    seq = list(states)

    async def observe() -> ColonyState:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    return ActionExecutor(
        transport,
        Ledger(tmp_path / "ft2.sqlite3"),
        IntentArbiter(),
        verifier,
        observe,
        ExecutorContext(run_id="ft2"),
    )


def _zone_dto(zone: dict[str, Any], plant: str = "Plant_Potato") -> dict[str, Any]:
    nested = {k: v for k, v in zone.items() if k != "type"}
    return {"zone": nested, "plant_def_name": plant, "plant_count": 0, "is_sowing": False}


# --- flag plumbing / byte identity --------------------------------------------------------


def test_flag_defaults_off() -> None:
    assert Settings.model_fields["food_thaw_02_enabled"].default is False
    assert food_thaw_02_enabled() is False


def test_flag_off_corpus_matches_golden() -> None:
    golden = json.loads(corpus.GOLDEN_PATH.read_text(encoding="utf-8"))
    assert json.loads(corpus.canonical(corpus.build_corpus())) == golden


def test_flag_off_note_response_is_a_no_op_and_any_zone_still_satisfies(tmp_path: Path) -> None:
    verifier = Verifier()
    item = _gz()
    verifier.note_response(item, _zone_dto(NEW))
    assert not verifier._responded and not verifier._identity_by_intent
    transport = ScriptedTransport(_zone_dto(NEW))
    executor = _executor(tmp_path, transport, [_state([GROW])], verifier)
    assert asyncio.run(executor.execute(item)) == ActionResult.ALREADY_SATISFIED
    assert transport.calls == []


# --- growing zone: wire body + authorization ----------------------------------------------


def test_emitters_drop_name_and_use_exact_plant_defs(flag_on: None) -> None:
    produced = _expand_crop_intent(_state(pawns=GROWER, candidates=[_farm()]), 1234)
    assert produced is not None
    assert produced.args["body"] == {**RECT, "plant_def": "Plant_Rice"}
    day0 = CrashlandedDay0(MapAnalyst()).plan(_state(pawns=GROWER, candidates=[_farm()]))
    grow = [i for i in day0 if i.kind == "growing_zone_create"]
    assert grow and all("name" not in i.args["body"] for i in grow)
    routed = capability_router.route_semantic_proposal(
        SemanticProposal(tool="expand_crops", args={"crop_bias": "corn"}),
        _state(pawns=GROWER, candidates=[_farm()]),
        "planner:needle",
    )
    gz = [i for i in routed if i.kind == "growing_zone_create"]
    assert gz and gz[0].args["body"] == {**RECT, "plant_def": "Plant_Corn"}
    for item in [produced, *grow, *gz]:
        body, _ = _auth(GZ_ROUTE, "growing_zone_create", item.args["body"])
        assert "name" not in body


@pytest.mark.parametrize(
    "body",
    [
        {**RECT, "plant_def": "Plant_Potato", "name": "farm_A"},
        {**RECT, "plant_def": "Rice"},
        {**RECT, "plant_def": "Plant_Healroot"},
        {**RECT},
        {**RECT, "plant_def": "Plant_Potato", "cells": []},
        {**RECT, "map_id": "0", "plant_def": "Plant_Potato"},
    ],
)
def test_growing_zone_wire_dto_fails_locally(flag_on: None, body: dict[str, Any]) -> None:
    with pytest.raises(AuthorizationError):
        _auth(GZ_ROUTE, "growing_zone_create", body)


def test_growing_zone_wire_dto_accepts_allowlisted_plants(flag_on: None) -> None:
    for plant in ("Plant_Potato", "Plant_Rice", "Plant_Corn"):
        body, query = _auth(GZ_ROUTE, "growing_zone_create", {**RECT, "plant_def": plant})
        assert body == {**RECT, "plant_def": plant}
        assert query is None


# --- growing zone: identity verification --------------------------------------------------


def test_unrelated_growing_zone_does_not_satisfy_precheck(flag_on: None) -> None:
    verifier = Verifier()
    for zones in ([GROW], [STOCK, GROW], [{**GROW, "label": "farm_A"}]):
        state = _state(zones)
        assert verifier.classify_acceptance(_gz(), state, state) != ActionResult.ALREADY_SATISFIED


def test_response_zone_id_read_back_is_success_and_verified(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    transport = ScriptedTransport(_zone_dto(NEW))
    executor = _executor(tmp_path, transport, [_state([STOCK, GROW]), _state([STOCK, GROW, NEW])], verifier)
    assert asyncio.run(executor.execute(_gz())) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.VERIFIED_EFFECT
    assert len(transport.calls) == 1
    assert transport.calls[0]["json_body"] == {**RECT, "plant_def": "Plant_Potato"}


def test_response_zone_missing_from_readback_is_never_success(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    transport = ScriptedTransport(_zone_dto(NEW))
    executor = _executor(tmp_path, transport, [_state([GROW]), _state([GROW])], verifier)
    result = asyncio.run(executor.execute(_gz()))
    assert result == ActionResult.ACCEPTED_PENDING
    assert executor.last_outcome != MutationOutcome.VERIFIED_EFFECT


def test_preexisting_zone_id_in_response_is_not_proof(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    transport = ScriptedTransport(_zone_dto(GROW))
    executor = _executor(tmp_path, transport, [_state([GROW]), _state([GROW])], verifier)
    item = _gz()
    assert asyncio.run(executor.execute(item)) == ActionResult.ACCEPTED_PENDING
    assert executor.last_outcome == MutationOutcome.SUBMITTED_UNVERIFIED
    state = _state([GROW])
    assert verifier.classify_acceptance(_gz(), state, state) != ActionResult.ALREADY_SATISFIED


def test_unparseable_response_falls_back_to_single_new_zone(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    executor = _executor(tmp_path, ScriptedTransport(None), [_state([GROW]), _state([GROW, NEW])], verifier)
    assert asyncio.run(executor.execute(_gz())) == ActionResult.SUCCESS
    ambiguous = Verifier()
    executor = _executor(
        tmp_path, ScriptedTransport({"id": 3}), [_state([GROW]), _state([GROW, NEW, NEW2])], ambiguous
    )
    assert asyncio.run(executor.execute(_gz(key="other"))) == ActionResult.ACCEPTED_PENDING
    assert executor.last_outcome == MutationOutcome.SUBMITTED_UNVERIFIED


def test_same_key_after_success_is_already_satisfied_only_while_zone_exists(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    transport = ScriptedTransport(_zone_dto(NEW))
    executor = _executor(tmp_path, transport, [_state([GROW]), _state([GROW, NEW])], verifier)
    assert asyncio.run(executor.execute(_gz())) == ActionResult.SUCCESS
    present, gone = _state([GROW, NEW]), _state([GROW])
    assert verifier.classify_acceptance(_gz(), present, present) == ActionResult.ALREADY_SATISFIED
    assert verifier.classify_acceptance(_gz(), gone, gone) != ActionResult.ALREADY_SATISFIED
    assert verifier.classify_acceptance(_gz(key="day0:farm_A"), present, present) != ActionResult.ALREADY_SATISFIED


def test_identity_memory_is_bounded(flag_on: None) -> None:
    verifier = Verifier()
    for n in range(IDENTITY_MEMORY_MAX + 50):
        verifier.note_response(_gz(key=f"k{n}"), _zone_dto({**NEW, "id": n}))
    assert len(verifier._identity_by_intent) == IDENTITY_MEMORY_MAX
    assert len(verifier._identity_by_key) == IDENTITY_MEMORY_MAX
    assert len(verifier._responded) == IDENTITY_MEMORY_MAX


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"zone": {"id": 3, "cells_count": 25}}, (3, 25)),
        ({"zone": {"id": 3}}, (3, None)),
        ({"zone": {"id": True, "cells_count": 25}}, None),
        ({"zone": {"id": "3"}}, None),
        ({"zone": {"id": -1}}, None),
        ({"id": 3, "cells_count": 25}, None),
        (None, None),
        ([], None),
    ],
)
def test_growing_zone_identity_parses_only_the_documented_shape(data: object, expected: object) -> None:
    assert growing_zone_identity(data) == expected


# --- B-C10: deterministic table selection -------------------------------------------------


def _tables(*rows: object) -> ColonyState:
    return _state(raw_strategic={"/api/v1/map/work-tables": list(rows)})


def test_selector_ranks_by_def_then_lowest_id() -> None:
    state = _tables(
        {"id": 5, "thing_def": "Campfire", "bills_count": 0},
        {"id": 9, "thing_def": "FueledStove", "bills_count": 0},
        {"id": 12, "thing_def": "ElectricStove", "bills_count": 0},
        {"id": 11, "thing_def": "ElectricStove", "bills_count": 2},
    )
    assert select_meal_bill_table(state) == 11


def test_selector_skips_full_foreign_and_malformed_rows() -> None:
    state = _tables(
        {"id": 11, "thing_def": "ElectricStove", "bills_count": 15},
        {"id": True, "thing_def": "ElectricStove"},
        {"id": "13", "thing_def": "ElectricStove"},
        {"id": 0, "thing_def": "FueledStove"},
        {"id": 7, "thing_def": "TableButcher", "bills_count": 0},
        {"id": 8, "thing_def": "electricstove"},
        "not-a-row",
        {"id": 20, "thing_def": "Campfire"},
    )
    assert select_meal_bill_table(state) == 20
    assert select_meal_bill_table(_tables()) is None
    assert select_meal_bill_table(_state()) is None
    assert select_meal_bill_table(_state(raw_strategic={"/api/v1/map/work-tables": {"id": 1}})) is None


def test_meal_bill_present_counts_only_allowlisted_tables() -> None:
    tables = [{"id": 501, "thing_def": "FueledStove"}, {"id": 502, "thing_def": "TableButcher"}]
    on_butcher = _state(
        raw_strategic={"/api/v1/map/work-tables": tables},
        bills=[{"recipe_def_name": "CookMealSimple", "building_id": 502}],
    )
    on_stove = on_butcher.model_copy(update={"bills": [{"recipe_def_name": "CookMealSimple", "building_id": 501}]})
    assert meal_bill_present(on_butcher) is False
    assert meal_bill_present(on_stove) is True


def _meal_state(**extra: Any) -> ColonyState:
    base: dict[str, Any] = {
        "pawns": [{"id": 670, "name": "Winnie", "work_priorities": [{"work_type": "Cooking", "priority": 3}]}],
        "buildings": [{"id": 501, "def_name": "FueledStove"}],
        "bills": [],
        "raw_strategic": {
            "/api/v1/map/work-tables": [
                {"id": 501, "thing_def": "FueledStove", "bills_count": 0},
                {"id": 502, "thing_def": "TableButcher", "bills_count": 0},
            ]
        },
    }
    base.update(extra)
    return _state(**base)


def test_router_attaches_controller_selected_building_id(flag_on: None) -> None:
    out = capability_router._increase_meal_production(_meal_state(), "planner:needle")
    bills = [i for i in out if i.kind == "bill_add"]
    assert len(bills) == 1
    assert bills[0].args == {
        "body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
        "query": {"building_id": 501},
    }
    assert bills[0].idempotency_key == "strategy:meal-bill:501"
    body, query = _auth(BILL_ROUTE, "bill_add", bills[0].args["body"], bills[0].args["query"])
    assert query == {"building_id": 501}
    assert any(i.kind == "set_work_priority" for i in out)


def test_router_emits_no_bill_without_table_or_with_existing_meal_bill(flag_on: None) -> None:
    no_table = _meal_state(raw_strategic={})
    assert not [i for i in capability_router._increase_meal_production(no_table, "n") if i.kind == "bill_add"]
    billed = _meal_state(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 501}])
    assert not [i for i in capability_router._increase_meal_production(billed, "n") if i.kind == "bill_add"]


def test_meal_tools_stay_hidden_with_flag_on(flag_on: None) -> None:
    for tool in ("increase_meal_production", "prioritize_food_infrastructure"):
        spec = get_tool(tool)
        assert spec is not None and spec.routed is False
        assert capability_router.route_semantic_proposal(SemanticProposal(tool=tool, args={}), _meal_state(), "n") == []


@pytest.mark.parametrize(
    ("body", "query"),
    [
        ({"recipe_def_name": "Make_ComponentIndustrial"}, {"building_id": 501}),
        ({"recipe_def_name": "CookMealFine"}, {"building_id": 501}),
        ({"recipe_def_name": "CookMealSimple"}, None),
        ({"recipe_def_name": "CookMealSimple"}, {"building_id": True}),
        ({"recipe_def_name": "CookMealSimple"}, {"building_id": "501"}),
    ],
)
def test_bill_add_recipe_allowlist_and_integer_building(
    flag_on: None, body: dict[str, Any], query: dict[str, Any] | None
) -> None:
    with pytest.raises(AuthorizationError):
        _auth(BILL_ROUTE, "bill_add", body, query)


def test_bill_verifier_is_per_building(flag_on: None) -> None:
    verifier = Verifier()
    other = _state(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 777, "load_id": 8}])
    same = _state(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 501, "load_id": 7}])
    assert verifier.classify_acceptance(_bill(), other, other) != ActionResult.ALREADY_SATISFIED
    assert verifier.classify_acceptance(_bill(), same, same) == ActionResult.ALREADY_SATISFIED


def test_bill_load_id_read_back_is_verified(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    after = _state(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 501, "load_id": 42}])
    transport = ScriptedTransport({"load_id": 42, "recipe_def_name": "CookMealSimple"})
    executor = _executor(tmp_path, transport, [_state(bills=[]), after], verifier)
    assert asyncio.run(executor.execute(_bill())) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.VERIFIED_EFFECT
    assert transport.calls[0]["query"] == {"building_id": 501}


def test_bill_stale_strategic_read_is_unverified_not_no_effect(flag_on: None, tmp_path: Path) -> None:
    verifier = Verifier()
    transport = ScriptedTransport({"load_id": 42})
    executor = _executor(tmp_path, transport, [_state(bills=[]), _state(bills=[])], verifier)
    assert asyncio.run(executor.execute(_bill())) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.SUBMITTED_UNVERIFIED
