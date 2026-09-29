"""ADR-V2_1-FOOD-THAW-02 OQ-1: no sliver growing zones.

Live evidence (artifacts/food_thaw_02/20260929_150226/zone_probe.json): MapAnalyst marked farm_A
(x125..132, z122..129) valid although 42 of its 64 cells were already zoned, and the thawed
growing_zone_create produced a 22-cell zone. RIMAPI ZoneDto has no cell list (VERIFIED_BINARY), so
occupancy is bounded from the controller's own zone footprints plus unknown zones assumed inside.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.food_thaw import (
    GROWING_ZONE_CHECK_MISSING,
    GROWING_ZONE_REFUSAL,
    ZONE_CELLS_UNBOUNDED,
    ZONE_FOOTPRINT_MEMORY_MAX,
    ZONE_FOOTPRINTS,
    Rect,
    clear_rect_checks,
    free_cells_lower_bound,
    growing_rect_refusal,
    min_free_cells,
    note_rect_check,
    rect_area,
    rect_cells,
    set_food_thaw_02_enabled,
    zone_occupancy,
)
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, ApiEnvelope, Priority, TransportCategory, TransportResult
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.planner import capability_router
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState, SpatialCandidate
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.world_cache import WorldCache

REPO = Path(__file__).resolve().parents[2]
PROBE = REPO / "artifacts" / "food_thaw_02" / "20260929_150226" / "zone_probe.json"
RECORDED = json.loads(PROBE.read_text(encoding="utf-8"))
ZONES_BEFORE: list[dict[str, Any]] = RECORDED["zones_before"]
WIRE_BODY: dict[str, Any] = RECORDED["wire_body"]
FARM_A_RECT: Rect = (125, 122, 132, 129)
# An 8x8 day0 farm laid out from an earlier colonist centroid: 42 cells inside today's farm_A window.
OLD_FARM_RECT: Rect = (124, 120, 131, 127)
STOCKPILE_RECT: Rect = (111, 122, 116, 127)
# Colonist centroid (115, 114) puts the analyst's farm_A window at the recorded rectangle.
PAWNS = [
    {"id": 1, "name": "A", "position": {"x": 114, "y": 0, "z": 113}},
    {"id": 2, "name": "B", "position": {"x": 116, "y": 0, "z": 115}},
]
CLEAR_CHECK = {"can_build": True, "issues": {"terrain": [], "ores": [], "buildings": [], "zones": []}}


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    clear_rect_checks()
    yield
    set_food_thaw_02_enabled(False)
    ZONE_FOOTPRINTS.clear()
    clear_rect_checks()


@pytest.fixture
def flag_on() -> None:
    set_food_thaw_02_enabled(True)


def _cache() -> WorldCache:
    cache = WorldCache(Transport("http://127.0.0.1:8765"))
    cache.map_id = 0
    cache.terrain = {"width": 250, "height": 250, "palette": ["Soil"], "grid": [250 * 250, 0]}
    cache.dimensions = {"width": 250, "height": 250}
    return cache


def _state(zones: list[dict[str, Any]] | None = None) -> ColonyState:
    return ColonyState(
        game_tick=361957,
        map_id=0,
        pawns=[dict(p) for p in PAWNS],
        zones=[dict(z) for z in (ZONES_BEFORE if zones is None else zones)],
    )


def _rect_of(candidate: SpatialCandidate) -> Rect:
    xs = [int(c["x"]) for c in candidate.cells]
    zs = [int(c["z"]) for c in candidate.cells]
    return min(xs), min(zs), max(xs), max(zs)


def _farms(state: ColonyState) -> dict[str, SpatialCandidate]:
    MapAnalyst().analyze(state, _cache())
    return {c.name: c for c in state.candidates if c.name.startswith("farm")}


def _routed_growing(state: ColonyState) -> list[ActionIntent]:
    routed = capability_router.route_semantic_proposal(
        SemanticProposal(tool="expand_crops", args={"crop_bias": "rice"}), state, "planner:needle"
    )
    return [i for i in routed if i.kind == "growing_zone_create"]


# Not an expand_crops key: §14's same-cycle check-zone requirement is covered in test_growing_zone_check_gate.py.
def _gz(body: dict[str, Any], key: str = "test:grow:farm_A") -> ActionIntent:
    return intent(
        source="planner:needle",
        priority=Priority.P8_STRATEGIC,
        kind="growing_zone_create",
        semantic="growing_zone_create",
        args={"body": dict(body)},
        created_game_tick=361957,
        action_class=ActionClass.DESIGNATION,
        idempotency_key=key,
    )


def _body(rect: Rect) -> dict[str, Any]:
    return {
        "map_id": 0,
        "point_a": {"x": rect[0], "y": 0, "z": rect[1]},
        "point_b": {"x": rect[2], "y": 0, "z": rect[3]},
        "plant_def": "Plant_Rice",
    }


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


def _executor(tmp_path: Path, transport: Transport, states: list[ColonyState]) -> ActionExecutor:
    seq = list(states)

    async def observe() -> ColonyState:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    return ActionExecutor(
        transport, Ledger(tmp_path / "sliver.sqlite3"), IntentArbiter(), Verifier(), observe,
        ExecutorContext(run_id="sliver"),
    )


# --- threshold arithmetic ------------------------------------------------------------------


@pytest.mark.parametrize(("area", "need"), [(9, 36), (25, 36), (36, 36), (40, 36), (64, 58), (96, 87), (100, 90)])
def test_min_free_cells_is_36_or_90_percent(area: int, need: int) -> None:
    assert min_free_cells(area) == need


def test_free_cells_lower_bound_counts_footprints_then_unknown_zones() -> None:
    assert rect_area(FARM_A_RECT) == 64
    assert len(rect_cells([OLD_FARM_RECT], clip=FARM_A_RECT)) == 42
    assert free_cells_lower_bound(FARM_A_RECT, [OLD_FARM_RECT], 0) == 22
    assert free_cells_lower_bound(FARM_A_RECT, [], 6) == 58
    assert free_cells_lower_bound(FARM_A_RECT, [], 7) == 57
    assert free_cells_lower_bound(FARM_A_RECT, [OLD_FARM_RECT], 100) == 0
    assert free_cells_lower_bound(FARM_A_RECT, [], ZONE_CELLS_UNBOUNDED) == 0


def test_occupancy_skips_known_footprints_and_unbounds_malformed_rows() -> None:
    state = _state()
    assert zone_occupancy(state) == ([], 100)
    ZONE_FOOTPRINTS.record(0, 0, OLD_FARM_RECT)
    assert zone_occupancy(state) == ([OLD_FARM_RECT], 36)
    ZONE_FOOTPRINTS.record(1, 1, STOCKPILE_RECT)
    assert zone_occupancy(state) == ([OLD_FARM_RECT], 36)
    malformed = _state([*ZONES_BEFORE, {"id": 9, "cells_count": True, "type": "Zone_Stockpile"}])
    assert zone_occupancy(malformed)[1] == ZONE_CELLS_UNBOUNDED


# --- replay of the recorded farm_A state ---------------------------------------------------


def test_replay_flag_off_reproduces_the_recorded_candidate() -> None:
    farms = _farms(_state())
    assert farms["farm_A"].valid and _rect_of(farms["farm_A"]) == FARM_A_RECT
    assert WIRE_BODY["point_a"] == {"x": 125, "y": 0, "z": 122}
    assert WIRE_BODY["point_b"] == {"x": 132, "y": 0, "z": 129}


def test_replay_unknown_footprints_reject_every_farm_candidate(flag_on: None) -> None:
    state = _state()
    farms = _farms(state)
    assert _rect_of(farms["farm_A"]) == FARM_A_RECT
    assert not farms["farm_A"].valid
    assert any("free-cell lower bound 0 < 58" in r for r in farms["farm_A"].reasons)
    assert not farms["farm_B"].valid
    # §14: the router offers both rectangles for a same-cycle check-zone; without a clear one the executor
    # refuses each before send.
    routed = _routed_growing(state)
    assert [i.idempotency_key for i in routed] == ["strategy:expand-crops:farm_A", "strategy:expand-crops:farm_B"]
    assert all(Verifier().local_refusal(i, state) == GROWING_ZONE_CHECK_MISSING for i in routed)


def test_replay_known_footprints_move_farm_a_off_the_existing_zone(flag_on: None) -> None:
    ZONE_FOOTPRINTS.record(0, 0, OLD_FARM_RECT)
    ZONE_FOOTPRINTS.record(0, 1, STOCKPILE_RECT)
    state = _state()
    farm = _farms(state)["farm_A"]
    assert farm.valid
    rect = _rect_of(farm)
    assert rect != FARM_A_RECT
    assert not rect_cells([rect]) & rect_cells([OLD_FARM_RECT, STOCKPILE_RECT])
    assert rect_area(rect) >= min_free_cells(rect_area(rect))
    routed = _routed_growing(state)
    assert routed[0].idempotency_key == "strategy:expand-crops:farm_A"
    assert routed[0].args["body"]["point_a"] == {"x": rect[0], "y": 0, "z": rect[1]}
    assert Verifier().local_refusal(routed[0], state) == GROWING_ZONE_CHECK_MISSING
    note_rect_check(routed[0].args["body"], CLEAR_CHECK, state)
    assert Verifier().local_refusal(routed[0], state) is None


def test_next_valid_candidate_is_chosen_when_farm_a_is_blocked(flag_on: None) -> None:
    # Footprint covering farm_A's window and its nearby fallback window (x121..136, z118..133).
    ZONE_FOOTPRINTS.record(0, 0, (121, 118, 136, 133))
    ZONE_FOOTPRINTS.record(0, 1, STOCKPILE_RECT)
    state = _state()
    farms = _farms(state)
    assert not farms["farm_A"].valid and farms["farm_A"].cells == []
    assert farms["farm_B"].valid
    routed = _routed_growing(state)
    assert len(routed) == 1
    assert (routed[0].args["body"]["point_a"]["x"], routed[0].args["body"]["point_a"]["z"]) == (101, 122)


def test_terrain_unavailable_window_is_still_checked(flag_on: None) -> None:
    cache = _cache()
    cache.terrain = None
    state = _state([])
    MapAnalyst().analyze(state, cache)
    assert next(c for c in state.candidates if c.name == "farm_A").valid
    state = _state()
    MapAnalyst().analyze(state, cache)
    assert not next(c for c in state.candidates if c.name == "farm_A").valid


# --- creation path guard (executor) --------------------------------------------------------


def test_recorded_rectangle_is_refused_before_send(flag_on: None, tmp_path: Path) -> None:
    transport = ScriptedTransport({"zone": {"id": 2, "cells_count": 22}})
    executor = _executor(tmp_path, transport, [_state()])
    assert asyncio.run(executor.execute(_gz(WIRE_BODY))) == ActionResult.REJECTED
    assert transport.calls == []
    assert executor.last_category == GROWING_ZONE_REFUSAL
    assert executor.last_outcome == MutationOutcome.REJECTED_PRECONDITION


def test_recorded_rectangle_is_refused_even_with_known_footprints(flag_on: None) -> None:
    ZONE_FOOTPRINTS.record(0, 0, OLD_FARM_RECT)
    ZONE_FOOTPRINTS.record(0, 1, STOCKPILE_RECT)
    assert growing_rect_refusal(_state(), WIRE_BODY) == GROWING_ZONE_REFUSAL


def test_small_rectangle_is_refused_on_an_empty_map(flag_on: None) -> None:
    assert growing_rect_refusal(_state([]), _body((10, 10, 14, 14))) == GROWING_ZONE_REFUSAL
    assert growing_rect_refusal(_state([]), _body((10, 10, 17, 17))) is None
    six = [{"id": 5, "cells_count": 6, "type": "Zone_Stockpile"}]
    seven = [{"id": 5, "cells_count": 7, "type": "Zone_Stockpile"}]
    assert growing_rect_refusal(_state(six), _body((10, 10, 17, 17))) is None
    assert growing_rect_refusal(_state(seven), _body((10, 10, 17, 17))) == GROWING_ZONE_REFUSAL


def test_admitted_rectangle_is_sent_and_its_footprint_recorded(flag_on: None, tmp_path: Path) -> None:
    rect = (10, 10, 17, 17)
    created = {
        "id": 7, "cells_count": 64, "label": "Growing zone 2", "base_label": "Growing zone", "type": "Zone_Growing",
    }
    response = {"zone": {k: v for k, v in created.items() if k != "type"}, "plant_def_name": "Plant_Rice"}
    transport = ScriptedTransport(response)
    executor = _executor(tmp_path, transport, [_state([]), _state([created])])
    assert asyncio.run(executor.execute(_gz(_body(rect)))) == ActionResult.SUCCESS
    assert len(transport.calls) == 1
    assert ZONE_FOOTPRINTS.for_map(0) == {7: rect}
    assert zone_occupancy(_state([created])) == ([rect], 0)
    assert growing_rect_refusal(_state([created]), _body(rect)) == GROWING_ZONE_REFUSAL


def test_flag_off_keeps_head_behaviour(tmp_path: Path) -> None:
    assert Verifier().local_refusal(_gz(WIRE_BODY), _state()) is None
    transport = ScriptedTransport(None)
    executor = _executor(tmp_path, transport, [_state()])
    assert asyncio.run(executor.execute(_gz(WIRE_BODY))) == ActionResult.ALREADY_SATISFIED
    assert transport.calls == []
    Verifier().note_response(_gz(WIRE_BODY), {"zone": {"id": 2, "cells_count": 22}})
    assert len(ZONE_FOOTPRINTS) == 0


# --- footprint memory ----------------------------------------------------------------------


def test_stockpile_footprint_needs_the_response_zone_id(flag_on: None) -> None:
    body = {"map_id": 0, "point_a": {"x": 111, "y": 0, "z": 122}, "point_b": {"x": 116, "y": 0, "z": 127},
            "name": "stockpile_A"}
    item = intent(
        source="day0", priority=Priority.P6_DAY0, kind="stockpile_create", semantic="stockpile_create",
        args={"body": body}, created_game_tick=1, action_class=ActionClass.DESIGNATION,
        idempotency_key="day0:stockpile_A",
    )
    verifier = Verifier()
    verifier.note_response(item, {"success": True, "message": "created"})
    verifier.note_response(item, {"success": True, "zone_id": True})
    assert len(ZONE_FOOTPRINTS) == 0
    verifier.note_response(item, {"success": True, "zone_id": 1, "cells_count": 36})
    assert ZONE_FOOTPRINTS.for_map(0) == {1: STOCKPILE_RECT}


def test_footprint_memory_is_bounded() -> None:
    for n in range(ZONE_FOOTPRINT_MEMORY_MAX + 40):
        ZONE_FOOTPRINTS.record(0, n, (n, 0, n, 0))
    assert len(ZONE_FOOTPRINTS) == ZONE_FOOTPRINT_MEMORY_MAX
    assert 0 not in ZONE_FOOTPRINTS.for_map(0)
