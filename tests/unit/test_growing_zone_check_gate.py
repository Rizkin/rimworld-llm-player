"""FOOD-THAW-02 §14 (4a/4b): same-cycle check-zone admission for expand_crops growing zones.

Before an expand_crops growing_zone_create executes, the controller (``farm.GrowingZoneCheckGate``, wired in the
game loop) runs a ``zone_validate`` (POST /builder/check-zone, allowlisted, executor-only) of exactly its
rectangle. The executor refuses the create unless that check was clear and is still fresh. Live shapes:
tests/fixtures/check_zone_live_response.json (artifacts/food_flag_blockers/20260929_180154) and
artifacts/worktable_bill_probe/20260929_171829/EVIDENCE/LIVE_SHAPES.json.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rimplayer import food_thaw
from rimplayer.arbiter import IntentArbiter, sort_intents
from rimplayer.authorization import mutation_for_semantic
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.farm import GrowingZoneCheckGate
from rimplayer.food_thaw import (
    CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS,
    GROWING_ZONE_CHECK_COOLDOWN_TICKS,
    GROWING_ZONE_CHECK_FAILED,
    GROWING_ZONE_CHECK_MISSING,
    GROWING_ZONE_CHECK_NOT_CLEAR,
    GROWING_ZONE_CHECK_STALE,
    ZONE_FOOTPRINTS,
    Rect,
    clear_check_zone_evidence,
    set_food_thaw_02_enabled,
)
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionClass, ActionResult, ApiEnvelope, Priority, TransportCategory, TransportResult
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.planner import capability_router
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState, SpatialCandidate
from rimplayer.transport import READ_METHODS, Transport
from rimplayer.verification import Verifier

REPO = Path(__file__).resolve().parents[2]
LIVE_SHAPES = REPO / "artifacts" / "worktable_bill_probe" / "20260929_171829" / "EVIDENCE" / "LIVE_SHAPES.json"
LIVE_CLEAR: dict[str, Any] = json.loads(LIVE_SHAPES.read_text(encoding="utf-8"))[
    "POST /api/v1/builder/check-zone response"
]
LIVE_CAPTURE = json.loads((REPO / "tests" / "fixtures" / "check_zone_live_response.json").read_text(encoding="utf-8"))
LIVE_BUILDINGS: dict[str, Any] = LIVE_CAPTURE["no_zone_rows"]["response_data"]
LIVE_REFINE: dict[str, Any] = LIVE_CAPTURE["refine_last"]
LIVE_RUN2_FARM_A: Rect = tuple(LIVE_CAPTURE["zone_rows"]["farms_after_check"][0]["rect"])  # type: ignore[assignment]
CHECK_ROUTE = "/api/v1/builder/check-zone"
GROW_ROUTE = "/api/v1/map/zone/growing"
IDENTITY_FIELDS = {"map_seed": 16622162, "starting_tile": "1234"}
GROW = {"id": 0, "cells_count": 64, "label": "Growing zone 1", "base_label": "Growing zone", "type": "Zone_Growing"}
STOCK = {"id": 1, "cells_count": 36, "label": "stockpile_A", "base_label": "Stockpile zone", "type": "Zone_Stockpile"}
FARM_A: Rect = (10, 10, 17, 17)
FARM_B: Rect = (30, 10, 37, 17)
OVERLAP = "zone overlap: free-cell lower bound 0 < 58"
KEY_A = "strategy:expand-crops:farm_A"
KEY_B = "strategy:expand-crops:farm_B"


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    clear_check_zone_evidence()
    food_thaw.clear_rect_checks()
    yield
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    clear_check_zone_evidence()
    food_thaw.clear_rect_checks()


@pytest.fixture
def flag_on() -> None:
    set_food_thaw_02_enabled(True)


def _state(zones: list[dict[str, Any]] | None = None, *, tick: int = 5000, **extra: Any) -> ColonyState:
    fields: dict[str, Any] = {**IDENTITY_FIELDS, **extra}
    rows = [GROW, STOCK] if zones is None else zones
    return ColonyState(game_tick=tick, map_id=0, zones=[dict(z) for z in rows], **fields)


def _cells(rect: Rect) -> list[dict[str, int]]:
    return [{"x": x, "y": 0, "z": z} for x in range(rect[0], rect[2] + 1) for z in range(rect[1], rect[3] + 1)]


def _farm(name: str, rect: Rect, *, valid: bool = False, reason: str = OVERLAP) -> SpatialCandidate:
    return SpatialCandidate(name=name, cells=_cells(rect), valid=valid, score=0.8, reasons=[reason])


def _body(rect: Rect) -> dict[str, Any]:
    return {"map_id": 0, "point_a": {"x": rect[0], "y": 0, "z": rect[1]},
            "point_b": {"x": rect[2], "y": 0, "z": rect[3]}, "plant_def": "Plant_Rice"}


def _gz(rect: Rect, key: str = KEY_A) -> ActionIntent:
    return intent(source="planner:needle", priority=Priority.P8_STRATEGIC, kind="growing_zone_create",
                  semantic="growing_zone_create", args={"body": _body(rect)}, created_game_tick=5000,
                  action_class=ActionClass.DESIGNATION, idempotency_key=key)


def _rect_of(body: dict[str, Any]) -> Rect:
    a, b = body["point_a"], body["point_b"]
    return a["x"], a["z"], b["x"], b["z"]


def _issue(key: str, row: dict[str, Any]) -> dict[str, Any]:
    issues: dict[str, list[dict[str, Any]]] = {"terrain": [], "ores": [], "buildings": [], "zones": []}
    issues[key] = [row]
    return {"can_build": False, "issues": issues}


def _ok(method: str, route: str, data: object) -> TransportResult:
    return TransportResult(category=TransportCategory.TRANSPORT_SUCCESS, method=method, route=route,
                           http_status=200, envelope=ApiEnvelope(success=True, data=data, errors=[], warnings=[]),
                           is_mutation=True)


CheckReply = Callable[[Rect], TransportResult]


class World:
    """Scripted RIMAPI: check-zone answers per rectangle; a growing-zone POST adds a full zone."""

    def __init__(self, state: ColonyState, check: CheckReply) -> None:
        self.state = state
        self.check = check
        self.calls: list[tuple[str, Rect]] = []
        self.next_zone_id = 7

    def transport(self) -> Transport:
        world = self

        class _Transport(Transport):
            def __init__(self) -> None:
                super().__init__("http://127.0.0.1:8765")

            async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
                rect = _rect_of(kwargs["json_body"])
                world.calls.append((route, rect))
                if route == CHECK_ROUTE:
                    return world.check(rect)
                zone_id = world.next_zone_id
                world.next_zone_id += 1
                cells = food_thaw.rect_area(rect)
                row = {"id": zone_id, "cells_count": cells, "label": f"Growing zone {zone_id}",
                       "base_label": "Growing zone", "type": "Zone_Growing"}
                world.state = world.state.model_copy(update={"zones": [*world.state.zones, row]})
                data = {"zone": {k: v for k, v in row.items() if k != "type"}, "plant_def_name": "Plant_Rice"}
                return _ok(method, route, data)

        return _Transport()

    def executor(self, tmp_path: Path) -> ActionExecutor:
        async def observe() -> ColonyState:
            return self.state

        return ActionExecutor(self.transport(), Ledger(tmp_path / "czg.sqlite3"), IntentArbiter(), Verifier(),
                              observe, ExecutorContext(run_id="czg"))

    def routes(self, route: str) -> list[Rect]:
        return [rect for called, rect in self.calls if called == route]


def _always(data: object) -> CheckReply:
    return lambda _rect: _ok("POST", CHECK_ROUTE, data)


async def _cycle(
    executor: ActionExecutor, state: ColonyState, items: list[ActionIntent]
) -> tuple[GrowingZoneCheckGate, list[tuple[str, ActionResult | None, str | None]]]:
    """The loop's execution pass (loop.py), restricted to the given intents."""
    gate = GrowingZoneCheckGate(state)
    rows: list[tuple[str, ActionResult | None, str | None]] = []
    for item in sort_intents(items):
        if not await gate.prepare(executor, item):
            rows.append((item.idempotency_key, None, None))
            continue
        result = await executor.execute(item)
        gate.note_result(item, result)
        rows.append((item.idempotency_key, result, executor.last_category))
    return gate, rows


def _routed(state: ColonyState) -> list[ActionIntent]:
    routed = capability_router.route_semantic_proposal(
        SemanticProposal(tool="expand_crops", args={"crop_bias": "rice"}), state, "planner:needle"
    )
    return [i for i in routed if i.kind == "growing_zone_create"]


def _planned_state(**extra: Any) -> ColonyState:
    state = _state(**extra)
    state.candidates = [_farm("farm_A", FARM_A), _farm("farm_B", FARM_B)]
    return state


# --- classification --------------------------------------------------------------------------


def test_check_zone_is_an_allowlisted_post_executed_only_by_the_executor() -> None:
    allowed = mutation_for_semantic("zone_validate")
    assert allowed is not None and allowed.method == "POST" and allowed.route == CHECK_ROUTE
    # Transport classifies by method: POST is a single-attempt write, never a retried read.
    assert "POST" not in READ_METHODS


def test_loop_wires_the_gate_only_with_the_flag() -> None:
    text = (REPO / "src" / "rimplayer" / "loop.py").read_text(encoding="utf-8")
    assert "zone_gate = GrowingZoneCheckGate(state) if food_thaw_02_enabled() else None" in text
    assert "if zone_gate is not None and not await zone_gate.prepare(self.executor, item):" in text


# --- admission -------------------------------------------------------------------------------


def test_clear_live_check_admits_farm_a_and_skips_the_fallback(flag_on: None, tmp_path: Path) -> None:
    state = _planned_state()
    assert food_thaw.growing_rect_refusal(state, _body(FARM_A)) == food_thaw.GROWING_ZONE_REFUSAL
    routed = _routed(state)
    assert [i.idempotency_key for i in routed] == [KEY_A, KEY_B]
    world = World(state, _always(LIVE_CLEAR))
    gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, routed))
    assert rows == [(KEY_A, ActionResult.SUCCESS, None), (KEY_B, None, None)]
    assert world.calls == [(CHECK_ROUTE, FARM_A), (GROW_ROUTE, FARM_A)]
    assert gate.decisions == [("checked:clear", KEY_A), ("skipped_farm_created_this_cycle", KEY_B)]
    assert ZONE_FOOTPRINTS.for_map(0) == {7: FARM_A}


def test_farm_b_is_the_same_cycle_fallback(flag_on: None, tmp_path: Path) -> None:
    state = _planned_state()
    zoned = _issue("zones", {"x": 12, "z": 12, "def_name": "Zone_Growing", "label": "Growing zone 1",
                             "zone_type": "Growing"})
    world = World(state, lambda rect: _ok("POST", CHECK_ROUTE, zoned if rect == FARM_A else LIVE_CLEAR))
    _gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, _routed(state)))
    assert rows == [(KEY_A, ActionResult.REJECTED, GROWING_ZONE_CHECK_NOT_CLEAR), (KEY_B, ActionResult.SUCCESS, None)]
    assert world.routes(GROW_ROUTE) == [FARM_B]


# --- fail closed -----------------------------------------------------------------------------


def test_zones_issue_refuses_every_candidate(flag_on: None, tmp_path: Path) -> None:
    state = _planned_state()
    zoned = _issue("zones", {"x": 12, "z": 12, "def_name": "Zone_Stockpile", "label": "stockpile_A",
                             "zone_type": "Stockpile"})
    world = World(state, _always(zoned))
    executor = world.executor(tmp_path)
    _gate, rows = asyncio.run(_cycle(executor, state, _routed(state)))
    assert rows == [(KEY_A, ActionResult.REJECTED, GROWING_ZONE_CHECK_NOT_CLEAR),
                    (KEY_B, ActionResult.REJECTED, GROWING_ZONE_CHECK_NOT_CLEAR)]
    assert world.routes(GROW_ROUTE) == []
    assert executor.last_outcome == MutationOutcome.REJECTED_PRECONDITION


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(LIVE_BUILDINGS, id="buildings-live"),
        pytest.param(_issue("ores", {"x": 12, "z": 12, "def_name": "Limestone", "label": "limestone"}), id="ores"),
        pytest.param(_issue("terrain", {"x": 12, "z": 12, "def_name": "Marsh", "label": "marsh"}), id="terrain"),
        pytest.param({"can_build": False, "issues": {"terrain": [], "ores": [], "buildings": [], "zones": []}},
                     id="can-build-false"),
    ],
)
def test_building_ore_or_terrain_issue_refuses(flag_on: None, tmp_path: Path, data: dict[str, Any]) -> None:
    state = _planned_state()
    world = World(state, _always(data))
    _gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, _routed(state)))
    assert [row[2] for row in rows] == [GROWING_ZONE_CHECK_NOT_CLEAR, GROWING_ZONE_CHECK_NOT_CLEAR]
    assert world.routes(GROW_ROUTE) == []


def _failure(category: TransportCategory) -> CheckReply:
    return lambda _rect: TransportResult(category=category, method="POST", route=CHECK_ROUTE,
                                         error_message="scripted", is_mutation=True)


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(_failure(TransportCategory.API_FAILURE), id="api-failure"),
        pytest.param(_failure(TransportCategory.NETWORK_FAILURE), id="timeout"),
        pytest.param(_failure(TransportCategory.UNPARSEABLE_RESPONSE), id="unparseable-envelope"),
        pytest.param(_always({"can_create": True, "occupied_cells": 0}), id="head-shape"),
        pytest.param(_always({"can_build": True, "issues": {"terrain": [], "ores": [], "buildings": []}}),
                     id="missing-issue-list"),
        pytest.param(_always(None), id="null-data"),
    ],
)
def test_check_failure_refuses(flag_on: None, tmp_path: Path, reply: CheckReply) -> None:
    state = _planned_state()
    world = World(state, reply)
    _gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, _routed(state)))
    assert [row[2] for row in rows] == [GROWING_ZONE_CHECK_FAILED, GROWING_ZONE_CHECK_FAILED]
    assert world.routes(GROW_ROUTE) == []


def test_check_is_unusable_when_a_zone_class_it_cannot_see_exists(flag_on: None, tmp_path: Path) -> None:
    fishing = {**STOCK, "id": 5, "type": "Zone_Fishing"}
    state = _planned_state(zones=[GROW, STOCK, fishing])
    world = World(state, _always(LIVE_CLEAR))
    _gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, _routed(state)))
    assert [row[2] for row in rows] == [GROWING_ZONE_CHECK_FAILED, GROWING_ZONE_CHECK_FAILED]


@pytest.mark.parametrize(
    "later",
    [
        pytest.param({"tick": 5000 + CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS + 1}, id="older-than-ttl"),
        pytest.param({"tick": 4999}, id="tick-went-back"),
        pytest.param({"zones": [GROW, STOCK, {**STOCK, "id": 9, "label": "stockpile_B"}]}, id="zone-added"),
        pytest.param({"zones": [{**GROW, "cells_count": 65}, STOCK]}, id="zone-changed"),
        pytest.param({"starting_tile": "999"}, id="other-save"),
        pytest.param({"zones_read_failed": True}, id="zone-read-failed"),
    ],
)
def test_stale_clear_check_refuses(flag_on: None, tmp_path: Path, later: dict[str, Any]) -> None:
    state = _planned_state()
    world = World(state, _always(LIVE_CLEAR))
    executor = world.executor(tmp_path)
    gate = GrowingZoneCheckGate(state)
    item = _gz(FARM_A)
    assert asyncio.run(gate.prepare(executor, item))
    world.state = _state(**later)
    assert asyncio.run(executor.execute(item)) == ActionResult.REJECTED
    assert executor.last_category == GROWING_ZONE_CHECK_STALE
    assert world.routes(GROW_ROUTE) == []


def test_create_without_a_check_is_refused_by_the_executor(flag_on: None, tmp_path: Path) -> None:
    state = _state()
    world = World(state, _always(LIVE_CLEAR))
    executor = world.executor(tmp_path)
    assert asyncio.run(executor.execute(_gz(FARM_A))) == ActionResult.REJECTED
    assert executor.last_category == GROWING_ZONE_CHECK_MISSING
    assert world.calls == []
    # Also on an empty map, where the worst-case bound alone would admit the rectangle.
    world.state = _state([])
    assert asyncio.run(executor.execute(_gz(FARM_A, "food-expand-crops:farm_A"))) == ActionResult.REJECTED
    assert executor.last_category == GROWING_ZONE_CHECK_MISSING


def test_clear_evidence_is_consumed_by_one_create(flag_on: None, tmp_path: Path) -> None:
    state = _state()
    world = World(state, _always(LIVE_CLEAR))
    executor = world.executor(tmp_path)
    assert asyncio.run(GrowingZoneCheckGate(state).prepare(executor, _gz(FARM_A)))
    assert food_thaw.rect_check_refusal(state, _body(FARM_A)) is None
    assert food_thaw.rect_check_refusal(state, _body(FARM_A)) == GROWING_ZONE_CHECK_MISSING


# --- bounds ----------------------------------------------------------------------------------


def test_at_most_two_checks_per_cycle(flag_on: None, tmp_path: Path) -> None:
    farm_c: Rect = (50, 10, 57, 17)
    state = _planned_state()
    state.candidates = [*state.candidates, _farm("farm_C", farm_c)]
    assert [i.idempotency_key for i in _routed(state)] == [KEY_A, KEY_B]
    world = World(state, _always(LIVE_BUILDINGS))
    items = [_gz(FARM_A, KEY_A), _gz(FARM_B, KEY_B), _gz(farm_c, "strategy:expand-crops:farm_C")]
    gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, items))
    assert world.routes(CHECK_ROUTE) == [FARM_A, FARM_B]
    assert [row[2] for row in rows] == [GROWING_ZONE_CHECK_NOT_CLEAR, GROWING_ZONE_CHECK_NOT_CLEAR,
                                        GROWING_ZONE_CHECK_MISSING]
    assert gate.decisions[-1] == ("check_budget_exhausted", "strategy:expand-crops:farm_C")


def test_per_save_cooldown(flag_on: None, tmp_path: Path) -> None:
    state = _planned_state()
    world = World(state, _always(LIVE_BUILDINGS))
    executor = world.executor(tmp_path)
    asyncio.run(_cycle(executor, state, _routed(state)))
    assert len(world.routes(CHECK_ROUTE)) == 2

    soon = _planned_state(tick=5000 + GROWING_ZONE_CHECK_COOLDOWN_TICKS - 1)
    world.state = soon
    gate, rows = asyncio.run(_cycle(executor, soon, _routed(soon)))
    assert len(world.routes(CHECK_ROUTE)) == 2
    assert gate.decisions == [("check_cooldown", KEY_A), ("check_cooldown", KEY_B)]
    # The last checks of these rectangles are older than the evidence lifetime.
    assert [row[2] for row in rows] == [GROWING_ZONE_CHECK_STALE, GROWING_ZONE_CHECK_STALE]

    # Another save is not held back by this save's cooldown.
    other = _planned_state(tick=soon.game_tick, starting_tile="999")
    world.state = other
    asyncio.run(_cycle(executor, other, _routed(other)))
    assert len(world.routes(CHECK_ROUTE)) == 4

    later = _planned_state(tick=5000 + GROWING_ZONE_CHECK_COOLDOWN_TICKS)
    world.state = later
    world.check = _always(LIVE_CLEAR)
    _gate, rows = asyncio.run(_cycle(executor, later, _routed(later)))
    assert len(world.routes(CHECK_ROUTE)) == 5
    assert rows[0] == (KEY_A, ActionResult.SUCCESS, None)


# --- day 0 and flag OFF ----------------------------------------------------------------------


def test_day0_create_needs_no_expand_crops_check(flag_on: None, tmp_path: Path) -> None:
    state = _state([])
    world = World(state, _always(LIVE_BUILDINGS))
    day0 = intent(source="day0", priority=Priority.P6_DAY0, kind="growing_zone_create",
                  semantic="growing_zone_create", args={"body": {**_body(FARM_A), "plant_def": "Plant_Potato"}},
                  created_game_tick=5000, action_class=ActionClass.DESIGNATION, idempotency_key="day0:farm_A")
    gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, [day0]))
    assert rows == [("day0:farm_A", ActionResult.SUCCESS, None)]
    assert gate.decisions == [] and world.calls == [(GROW_ROUTE, FARM_A)]
    assert not food_thaw.expand_crops_create(day0)


def test_flag_off_gate_and_router_are_inert(tmp_path: Path) -> None:
    state = _planned_state()
    state.candidates = [_farm("farm_A", FARM_A, valid=True, reason="ok"), _farm("farm_B", FARM_B, valid=True,
                                                                                 reason="ok")]
    routed = _routed(state)
    assert [i.idempotency_key for i in routed] == [KEY_A]
    assert not food_thaw.expand_crops_create(routed[0])
    assert Verifier().local_refusal(routed[0], state) is None
    world = World(state, _always(LIVE_CLEAR))
    gate = GrowingZoneCheckGate(state)
    assert asyncio.run(gate.prepare(world.executor(tmp_path), routed[0]))
    assert gate.decisions == [] and world.calls == []


# --- replay of the live run-2 rectangle ------------------------------------------------------


def test_replay_run2_rectangle_overlapping_zone_1_is_refused(flag_on: None, tmp_path: Path) -> None:
    """run2: farm_A x124..131 z119..126 overlaps growing zone 1 (x127..134 z123..130)."""
    zones = LIVE_REFINE["zones"]
    live_row = LIVE_REFINE["response_data"]["issues"]["zones"][0]
    assert food_thaw.rect_within((live_row["x"], live_row["z"], live_row["x"], live_row["z"]), LIVE_RUN2_FARM_A)
    state = _state(zones)
    state.candidates = [_farm("farm_A", LIVE_RUN2_FARM_A)]
    world = World(state, _always(LIVE_REFINE["response_data"]))
    _gate, rows = asyncio.run(_cycle(world.executor(tmp_path), state, _routed(state)))
    assert rows == [(KEY_A, ActionResult.REJECTED, GROWING_ZONE_CHECK_NOT_CLEAR)]
    assert world.calls == [(CHECK_ROUTE, LIVE_RUN2_FARM_A)]

    # The refine rectangle with its own captured response, replayed exactly.
    refine: Rect = tuple(LIVE_REFINE["request_rect"])  # type: ignore[assignment]
    food_thaw.note_rect_check(_body(refine), LIVE_REFINE["response_data"], state)
    assert Verifier().local_refusal(_gz(refine), state) == GROWING_ZONE_CHECK_NOT_CLEAR
