"""Deterministic corpus for the ADR-V2_1-FOOD-THAW-02 flag-OFF byte-identity test.

The golden file ``tests/fixtures/food_thaw_02_flag_off_golden.json`` was generated from the pre-thaw
code (a detached worktree at ``3976ca6``) with ``python tests/unit/food_thaw_02_corpus.py --write``. With
the flag OFF the thawed code must reproduce it exactly.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.intents import ActionIntent, intent
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, Priority
from rimplayer.planner import capability_router
from rimplayer.planner.state import SemanticProposal
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.production import _expand_crop_intent
from rimplayer.state import ColonyState, SpatialCandidate
from rimplayer.verification import Verifier

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "food_thaw_02_flag_off_golden.json"

_GROW = {"id": 0, "cells_count": 64, "label": "Growing zone 1", "base_label": "Growing zone", "type": "Zone_Growing"}
_STOCK = {"id": 1, "cells_count": 36, "label": "stockpile_A", "base_label": "Stockpile zone", "type": "Zone_Stockpile"}
_NAMED = {"id": 2, "cells_count": 25, "label": "farm_A", "base_label": "Growing zone", "type": "Zone_Growing"}
_NEW = {"id": 3, "cells_count": 25, "label": "Growing zone 2", "base_label": "Growing zone", "type": "Zone_Growing"}
_PAWNS = [
    {"id": 670, "name": "Winnie", "work_priorities": [{"work_type": "Cooking", "priority": 3}]},
    {"id": 25414, "name": "Speedy", "work_priorities": [{"work_type": "Growing", "priority": 3}]},
]
_TABLES = [
    {"id": 501, "thing_def": "FueledStove", "label": "fueled stove", "position": {"x": 1, "y": 0, "z": 1},
     "bills_count": 0},
    {"id": 502, "thing_def": "TableButcher", "label": "butcher table", "position": {"x": 2, "y": 0, "z": 2},
     "bills_count": 0},
]


def _farm() -> SpatialCandidate:
    return SpatialCandidate(
        name="farm_A", cells=[{"x": 10, "z": 10}, {"x": 14, "z": 14}], valid=True, score=1.0
    )


def _state(zones: list[dict[str, Any]], **extra: Any) -> ColonyState:
    return ColonyState(game_tick=1000, map_id=0, zones=[dict(z) for z in zones], **extra)


def _dump(item: ActionIntent) -> dict[str, Any]:
    data = item.model_dump(mode="json")
    data.pop("intent_id", None)
    return data


def _gz_intent(body: dict[str, Any], key: str) -> ActionIntent:
    return intent(
        source="production",
        priority=Priority.P5_CRITICAL_INFRA,
        kind="growing_zone_create",
        semantic="growing_zone_create",
        args={"body": body},
        created_game_tick=1000,
        action_class=ActionClass.DESIGNATION,
        idempotency_key=key,
    )


def _bill_intent(args: dict[str, Any], key: str) -> ActionIntent:
    return intent(
        source="planner:needle",
        priority=Priority.P8_STRATEGIC,
        kind="bill_add",
        semantic="bill_add",
        args=args,
        created_game_tick=1000,
        idempotency_key=key,
    )


def _verifier_rows() -> list[dict[str, Any]]:
    verifier = Verifier()
    body = {"map_id": 0, "point_a": {"x": 10, "y": 0, "z": 10}, "point_b": {"x": 14, "y": 0, "z": 14}}
    intents = {
        "gz_named": _gz_intent({**body, "plant_def": "Plant_Potato", "name": "farm_A"}, "k1"),
        "gz_rice_named": _gz_intent({**body, "plant_def": "Rice", "name": "farm_B"}, "k2"),
        "gz_unnamed": _gz_intent({**body, "plant_def": "Plant_Corn"}, "k3"),
        "bill_query": _bill_intent(
            {"body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
             "query": {"building_id": 501}}, "b1"),
        "bill_noquery": _bill_intent(
            {"body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"}}, "b2"),
    }
    states = {
        "empty": _state([]),
        "stock_only": _state([_STOCK]),
        "other_grow": _state([_STOCK, _GROW]),
        "named": _state([_NAMED]),
        "other_plus_new": _state([_STOCK, _GROW, _NEW]),
        "bill_same": _state([], bills=[{"recipe_def_name": "CookMealSimple", "building_id": 501, "load_id": 7}]),
        "bill_other": _state([], bills=[{"recipe_def_name": "CookMealSimple", "building_id": 777, "load_id": 8}]),
        "bill_none": _state([], bills=[]),
    }
    rows: list[dict[str, Any]] = []
    for iname, item in intents.items():
        for bname, before in states.items():
            row: dict[str, Any] = {
                "intent": iname,
                "state": bname,
                "precheck": verifier.classify_acceptance(item, before, before).value,
                "precheck_reason": verifier.precheck_reason(item, before),
                "effect": verifier.effect_observed(item, before),
            }
            for aname, after in states.items():
                row[f"after:{aname}"] = verifier.classify_acceptance(item, before, after).value
            rows.append(row)
    return rows


def _auth(method: str, route: str, semantic: str, body: Any, query: Any) -> dict[str, Any]:
    try:
        _allowed, dumped_body, dumped_query = authorize(method, route, semantic=semantic, body=body, query=query)
    except AuthorizationError:
        return {"ok": False}
    return {"ok": True, "body": dumped_body, "query": dumped_query}


def _authorization_rows() -> list[dict[str, Any]]:
    rect = {"map_id": 0, "point_a": {"x": 1, "y": 0, "z": 1}, "point_b": {"x": 3, "y": 0, "z": 3}}
    gz = ("POST", "/api/v1/map/zone/growing", "growing_zone_create")
    bill = ("POST", "/api/v1/buildings/bills/add", "bill_add")
    cases: list[tuple[str, tuple[str, str, str], Any, Any]] = [
        ("gz_named_potato", gz, {**rect, "plant_def": "Plant_Potato", "name": "farm_A"}, None),
        ("gz_rice_label", gz, {**rect, "plant_def": "Rice", "name": "farm_B"}, None),
        ("gz_no_name", gz, {**rect, "plant_def": "Plant_Corn"}, None),
        ("gz_no_plant", gz, {**rect}, None),
        ("gz_other_plant", gz, {**rect, "plant_def": "Plant_Healroot"}, None),
        ("gz_extra", gz, {**rect, "plant_def": "Plant_Potato", "cells": []}, None),
        ("gz_str_map", gz, {**rect, "map_id": "0", "plant_def": "Plant_Potato"}, None),
        ("bill_with_query", bill, {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
         {"building_id": 501}),
        ("bill_no_query", bill, {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"}, None),
        ("bill_bool_query", bill, {"recipe_def_name": "CookMealSimple"}, {"building_id": True}),
    ]
    return [{"case": name, **_auth(*spec, body, query)} for name, spec, body, query in cases]


def _router_rows() -> list[dict[str, Any]]:
    state = _state(
        [],
        pawns=[dict(p) for p in _PAWNS],
        candidates=[_farm()],
        buildings=[{"id": 501, "def_name": "FueledStove"}, {"id": 20103, "def_name": "Campfire"}],
        bills=[],
        raw_strategic={"/api/v1/map/work-tables": [dict(t) for t in _TABLES]},
    )
    rows: list[dict[str, Any]] = []
    for tool, args in (
        ("expand_crops", {"crop_bias": "rice"}),
        ("expand_crops", {}),
        ("change_crop_mix", {"crop_bias": "corn"}),
        ("increase_meal_production", {}),
        ("prioritize_food_infrastructure", {}),
    ):
        out = capability_router.route_semantic_proposal(
            SemanticProposal(tool=tool, args=args), state, "planner:needle"
        )
        rows.append({"tool": tool, "args": args, "intents": [_dump(i) for i in out]})
    direct = capability_router._increase_meal_production(state, "planner:needle")
    rows.append({"tool": "_increase_meal_production(direct)", "intents": [_dump(i) for i in direct]})
    no_stove = state.model_copy(update={"buildings": [], "raw_strategic": {}})
    direct = capability_router._increase_meal_production(no_stove, "planner:needle")
    rows.append({"tool": "_increase_meal_production(no_stove)", "intents": [_dump(i) for i in direct]})
    return rows


def _emitter_rows() -> list[dict[str, Any]]:
    grower = [{"id": 670, "name": "Winnie", "work_priorities": [{"work_type": "Growing", "priority": 3}]}]
    state = _state([], pawns=grower, candidates=[_farm()])
    rows: list[dict[str, Any]] = []
    produced = _expand_crop_intent(state, 1234)
    rows.append({"emitter": "production._expand_crop_intent", "intent": _dump(produced) if produced else None})
    day0_state = _state(
        [_STOCK],
        pawns=grower,
        candidates=[_farm(), SpatialCandidate(name="stockpile_A", cells=[{"x": 1, "z": 1}], valid=True)],
        buildings=[{"id": 501, "def_name": "FueledStove"}],
        bills=[],
    )
    planned = CrashlandedDay0(MapAnalyst()).plan(day0_state)
    rows.append(
        {
            "emitter": "day0.plan",
            "intents": [_dump(i) for i in planned if i.kind in {"growing_zone_create", "bill_add"}],
        }
    )
    return rows


def build_corpus() -> dict[str, Any]:
    return {
        "verifier": _verifier_rows(),
        "authorization": _authorization_rows(),
        "router": _router_rows(),
        "emitters": _emitter_rows(),
    }


def canonical(data: object) -> str:
    return json.dumps(data, indent=1, sort_keys=True, default=str) + "\n"


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN_PATH.write_text(canonical(build_corpus()), encoding="utf-8", newline="\n")
        print(f"wrote {GOLDEN_PATH}")
    else:
        sys.stdout.write(canonical(build_corpus()))
