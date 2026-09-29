"""FOOD-THAW-02 default-ON blockers: persisted zone footprints, fail-closed zone reads, check-zone shape.

ADR-V2_1-FOOD-THAW-02 §13. Live check-zone shape: tests/fixtures/check_zone_live_response.json (captured
in artifacts/food_flag_blockers/20260929_180154/) and the clear-rectangle shape in
artifacts/worktable_bill_probe/20260929_171829/EVIDENCE/LIVE_SHAPES.json.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rimplayer import food_thaw
from rimplayer.arbiter import IntentArbiter
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.farm import rect_is_clear, refine_farm_candidate
from rimplayer.food_thaw import (
    CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS,
    GROWING_ZONE_REFUSAL,
    ZONE_CELLS_UNBOUNDED,
    ZONE_FOOTPRINT_MEMORY_MAX,
    ZONE_FOOTPRINTS,
    check_zone_result,
    clear_check_zone_evidence,
    growing_rect_refusal,
    save_identity,
    set_food_thaw_02_enabled,
    zone_occupancy,
    zoned_cells_upper_bound,
)
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, ApiEnvelope, Priority, TransportCategory, TransportResult
from rimplayer.observer import Observer
from rimplayer.state import ColonyState, SpatialCandidate
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.world_cache import WorldCache

REPO = Path(__file__).resolve().parents[2]
LIVE_SHAPES = REPO / "artifacts" / "worktable_bill_probe" / "20260929_171829" / "EVIDENCE" / "LIVE_SHAPES.json"
LIVE_CLEAR = json.loads(LIVE_SHAPES.read_text(encoding="utf-8"))["POST /api/v1/builder/check-zone response"]
LIVE_CAPTURE = json.loads((REPO / "tests" / "fixtures" / "check_zone_live_response.json").read_text(encoding="utf-8"))
LIVE_ZONED: dict[str, Any] = LIVE_CAPTURE["zone_rows"]
LIVE_EMPTY: dict[str, Any] = LIVE_CAPTURE["no_zone_rows"]
LIVE_REFINE: dict[str, Any] = LIVE_CAPTURE["refine_last"]
IDENTITY_FIELDS = {"map_seed": 16622162, "starting_tile": "1234"}
GROW = {"id": 0, "cells_count": 64, "label": "Growing zone 1", "base_label": "Growing zone", "type": "Zone_Growing"}
STOCK = {"id": 1, "cells_count": 36, "label": "stockpile_A", "base_label": "Stockpile zone", "type": "Zone_Stockpile"}
FARM_RECT = (10, 10, 17, 17)
PAWNS = [{"id": 1, "name": "A", "position": {"x": 114, "y": 0, "z": 113}},
         {"id": 2, "name": "B", "position": {"x": 116, "y": 0, "z": 115}}]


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


def _state(zones: list[dict[str, Any]], *, tick: int = 5000, **extra: Any) -> ColonyState:
    fields: dict[str, Any] = {**IDENTITY_FIELDS, **extra}
    return ColonyState(game_tick=tick, map_id=0, zones=[dict(z) for z in zones], pawns=[dict(p) for p in PAWNS],
                       **fields)


def _body(rect: tuple[int, int, int, int]) -> dict[str, Any]:
    return {"map_id": 0, "point_a": {"x": rect[0], "y": 0, "z": rect[1]},
            "point_b": {"x": rect[2], "y": 0, "z": rect[3]}, "plant_def": "Plant_Rice"}


# Not an expand_crops key: §14's same-cycle check-zone requirement is covered in test_growing_zone_check_gate.py.
def _gz(rect: tuple[int, int, int, int], key: str = "test:grow:farm_A") -> ActionIntent:
    return intent(source="planner:needle", priority=Priority.P8_STRATEGIC, kind="growing_zone_create",
                  semantic="growing_zone_create", args={"body": _body(rect)}, created_game_tick=5000,
                  action_class=ActionClass.DESIGNATION, idempotency_key=key)


def _check(rect: tuple[int, int, int, int]) -> ActionIntent:
    body = {"map_id": 0, "point_a": {"x": rect[0], "y": 0, "z": rect[1]},
            "point_b": {"x": rect[2], "y": 0, "z": rect[3]}}
    return intent(source="farm", priority=Priority.P6_DAY0, kind="zone_validate", semantic="zone_validate",
                  args={"body": body}, created_game_tick=5000, action_class=ActionClass.IMMEDIATE,
                  idempotency_key=f"farm:check:{rect}")


def _clear_data() -> dict[str, Any]:
    return {"can_build": True, "issues": {"terrain": [], "ores": [], "buildings": [], "zones": []}}


def _zone_row(label: str, def_name: str, x: int, z: int) -> dict[str, Any]:
    kind = "Growing" if def_name == "Zone_Growing" else "Stockpile"
    return {"x": x, "z": z, "def_name": def_name, "label": label, "zone_type": kind}


def _zoned_data(*rows: dict[str, Any]) -> dict[str, Any]:
    return {"can_build": False, "issues": {"terrain": [], "ores": [], "buildings": [], "zones": list(rows)}}


def _rect(values: list[int]) -> tuple[int, int, int, int]:
    return values[0], values[1], values[2], values[3]


def _created_response(zone_id: int, cells: int) -> dict[str, Any]:
    return {"zone": {"id": zone_id, "cells_count": cells, "label": f"Growing zone {zone_id}",
                     "base_label": "Growing zone"}, "plant_def_name": "Plant_Rice"}


def _created_row(zone_id: int, cells: int) -> dict[str, Any]:
    return {"id": zone_id, "cells_count": cells, "label": f"Growing zone {zone_id}", "base_label": "Growing zone",
            "type": "Zone_Growing"}


def _restart(ledger: Ledger) -> None:
    """A new controller process: empty memory, same SQLite ledger."""
    ZONE_FOOTPRINTS.clear()
    clear_check_zone_evidence()
    ZONE_FOOTPRINTS.attach_store(ledger)


class ScriptedTransport(Transport):
    def __init__(self, data: object) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.data = data
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append({"method": method, "route": route, **kwargs})
        return TransportResult(category=TransportCategory.TRANSPORT_SUCCESS, method=method, route=route,
                               http_status=200,
                               envelope=ApiEnvelope(success=True, data=self.data, errors=[], warnings=[]),
                               is_mutation=True)


def _executor(ledger: Ledger, transport: Transport, states: list[ColonyState]) -> ActionExecutor:
    seq = list(states)

    async def observe() -> ColonyState:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    return ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe, ExecutorContext(run_id="ffb"))


# --- save identity -------------------------------------------------------------------------


def test_save_identity_needs_map_seed_and_tile() -> None:
    assert save_identity(_state([])) == "map_seed=16622162;tile=1234"
    assert save_identity(_state([], map_seed=None)) is None
    assert save_identity(_state([], starting_tile=None)) is None
    assert save_identity(_state([], starting_tile="  ")) is None


# --- persistence and reload ----------------------------------------------------------------


def test_created_footprint_is_persisted_and_reloaded_after_restart(flag_on: None, tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    transport = ScriptedTransport(_created_response(7, 64))
    executor = _executor(ledger, transport, [_state([]), _state([_created_row(7, 64)])])
    assert asyncio.run(executor.execute(_gz(FARM_RECT))) == ActionResult.SUCCESS
    rows = ledger.load_zone_footprints("map_seed=16622162;tile=1234")
    assert rows == [{"map_id": 0, "zone_id": 7, "zone_type": "Zone_Growing", "x0": 10, "z0": 10, "x1": 17,
                     "z1": 17, "created_tick": 5000, "source": "created"}]

    _restart(ledger)
    after = _state([_created_row(7, 64)], tick=6000)
    assert zone_occupancy(after) == ([FARM_RECT], 0)
    assert ZONE_FOOTPRINTS.last_reload_count == 1
    assert growing_rect_refusal(after, _body(FARM_RECT)) == GROWING_ZONE_REFUSAL


def test_reloaded_footprints_decide_the_second_admission(flag_on: None, tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    ZONE_FOOTPRINTS.attach_store(ledger)
    zones = [GROW, STOCK, _created_row(7, 64)]
    state = _state(zones)
    ZONE_FOOTPRINTS.sync(save_identity(state))
    ZONE_FOOTPRINTS.record(0, 0, (100, 100, 107, 107), zone_type="Zone_Growing", created_tick=10)
    ZONE_FOOTPRINTS.record(0, 1, (120, 100, 125, 105), zone_type="Zone_Stockpile", created_tick=10)
    ZONE_FOOTPRINTS.record(0, 7, FARM_RECT, zone_type="Zone_Growing", created_tick=10)
    disjoint = (30, 30, 37, 37)

    _restart(ledger)
    assert growing_rect_refusal(_state(zones), _body(disjoint)) is None
    assert growing_rect_refusal(_state(zones), _body(FARM_RECT)) == GROWING_ZONE_REFUSAL

    ZONE_FOOTPRINTS.clear()
    assert zone_occupancy(_state(zones)) == ([], 164)
    assert growing_rect_refusal(_state(zones), _body(disjoint)) == GROWING_ZONE_REFUSAL


def test_unknown_identity_keeps_footprints_in_memory_only(flag_on: None, tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    ZONE_FOOTPRINTS.attach_store(ledger)
    state = _state([GROW], map_seed=None)
    item = _gz(FARM_RECT)
    Verifier().note_response(item, _created_response(0, 64), state)
    assert ZONE_FOOTPRINTS.for_map(0) == {0: FARM_RECT}
    assert ledger.load_zone_footprints("map_seed=16622162;tile=1234") == []
    # Identity becomes known: footprints recorded under an unknown identity are not carried over.
    assert zone_occupancy(_state([GROW])) == ([], 64)


def test_persisted_rows_are_bounded_per_save(flag_on: None, tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    ZONE_FOOTPRINTS.attach_store(ledger)
    ZONE_FOOTPRINTS.sync("map_seed=1;tile=1")
    for n in range(ZONE_FOOTPRINT_MEMORY_MAX + 10):
        ZONE_FOOTPRINTS.record(0, n, (n, 0, n, 0), zone_type="Zone_Growing", created_tick=1)
    rows = ledger.load_zone_footprints("map_seed=1;tile=1")
    assert len(rows) == ZONE_FOOTPRINT_MEMORY_MAX
    assert rows[0]["zone_id"] == 10
    assert len(ZONE_FOOTPRINTS) == ZONE_FOOTPRINT_MEMORY_MAX


# --- reconciliation ------------------------------------------------------------------------


def _persist_farm(tmp_path: Path) -> Ledger:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    ZONE_FOOTPRINTS.attach_store(ledger)
    ZONE_FOOTPRINTS.sync(save_identity(_state([])))
    ZONE_FOOTPRINTS.record(0, 7, FARM_RECT, zone_type="Zone_Growing", created_tick=5000)
    _restart(ledger)
    return ledger


def test_deleted_zone_drops_the_footprint_from_memory_and_sqlite(flag_on: None, tmp_path: Path) -> None:
    ledger = _persist_farm(tmp_path)
    assert zone_occupancy(_state([GROW])) == ([], 64)
    assert ZONE_FOOTPRINTS.last_dropped == [{"map_id": 0, "zone_id": 7, "reason": "zone_absent"}]
    assert ledger.load_zone_footprints("map_seed=16622162;tile=1234") == []


@pytest.mark.parametrize(
    ("row", "tick", "reason"),
    [
        ({**_created_row(7, 36), "type": "Zone_Stockpile"}, 6000, "type_mismatch"),
        (_created_row(7, 65), 6000, "cells_exceed_rect"),
        ({**_created_row(7, 64), "cells_count": None}, 6000, "cells_exceed_rect"),
        (_created_row(7, 64), 4999, "tick_before_creation"),
    ],
)
def test_incompatible_live_zone_invalidates_the_footprint(
    flag_on: None, tmp_path: Path, row: dict[str, Any], tick: int, reason: str
) -> None:
    ledger = _persist_farm(tmp_path)
    state = _state([row], tick=tick)
    assert ZONE_FOOTPRINTS.applicable(state, 0) == {}
    assert ZONE_FOOTPRINTS.last_dropped[-1]["reason"] == reason
    assert ledger.load_zone_footprints("map_seed=16622162;tile=1234") == []


def test_compatible_live_zone_keeps_the_footprint(flag_on: None, tmp_path: Path) -> None:
    _persist_farm(tmp_path)
    # A growing zone may lose cells (buildings, player shrink); it never gains cells outside the rectangle.
    assert ZONE_FOOTPRINTS.applicable(_state([_created_row(7, 40)], tick=9000), 0) == {7: FARM_RECT}


def test_save_swap_never_applies_another_saves_footprints(flag_on: None, tmp_path: Path) -> None:
    ledger = _persist_farm(tmp_path)
    same_ids = [_created_row(7, 64)]
    assert zone_occupancy(_state(same_ids, starting_tile="999")) == ([], 64)
    assert zone_occupancy(_state(same_ids, map_seed=1)) == ([], 64)
    assert ledger.load_zone_footprints("map_seed=16622162;tile=1234") != []
    assert zone_occupancy(_state(same_ids)) == ([FARM_RECT], 0)


# --- fail closed on a failed zone read -----------------------------------------------------


def _observer() -> Observer:
    transport = Transport("http://127.0.0.1:8765")
    return Observer(transport, WorldCache(transport))


@pytest.mark.parametrize("payload", [None, {"zones": None}, {"areas": []}, "oops"])
def test_failed_zone_read_is_distinguishable_from_no_zones(flag_on: None, payload: object) -> None:
    observer = _observer()
    observer._apply_zones(payload)
    assert observer.state.zones == [] and observer.state.zones_read_failed
    observer._apply_zones({"zones": [], "areas": []})
    assert observer.state.zones == [] and not observer.state.zones_read_failed


def test_flag_off_observer_keeps_head_zone_handling() -> None:
    observer = _observer()
    observer._apply_zones(None)
    assert observer.state.zones == [] and not observer.state.zones_read_failed


def test_failed_zone_read_admits_no_farm(flag_on: None) -> None:
    ZONE_FOOTPRINTS.record(0, 7, FARM_RECT)
    failed = _state([], zones_read_failed=True)
    assert zone_occupancy(failed)[1] == ZONE_CELLS_UNBOUNDED
    assert growing_rect_refusal(failed, _body((30, 30, 37, 37))) == GROWING_ZONE_REFUSAL
    assert ZONE_FOOTPRINTS.for_map(0) == {7: FARM_RECT}
    cache = WorldCache(Transport("http://127.0.0.1:8765"))
    cache.terrain = {"width": 250, "height": 250, "palette": ["Soil"], "grid": [250 * 250, 0]}
    cache.dimensions = {"width": 250, "height": 250}
    MapAnalyst().analyze(failed, cache)
    farms = [c for c in failed.candidates if c.name.startswith("farm")]
    assert farms and not any(c.valid for c in farms)
    assert all("zone read failed: admitting no farm" in c.reasons for c in farms)


def test_failed_zone_read_refuses_the_write_before_send(flag_on: None, tmp_path: Path) -> None:
    transport = ScriptedTransport(_created_response(7, 64))
    executor = _executor(Ledger(tmp_path / "ffb.sqlite3"), transport, [_state([], zones_read_failed=True)])
    assert asyncio.run(executor.execute(_gz((30, 30, 37, 37)))) == ActionResult.REJECTED
    assert executor.last_category == GROWING_ZONE_REFUSAL
    assert transport.calls == []


# --- check-zone shape (OQ-6) ---------------------------------------------------------------


def test_parser_reads_the_live_clear_shape(flag_on: None) -> None:
    parsed = check_zone_result(LIVE_CLEAR)
    assert parsed is not None and parsed.clear and parsed.zone_rows == ()
    assert rect_is_clear(LIVE_CLEAR)


def test_parser_reads_live_zone_rows_one_per_zone(flag_on: None) -> None:
    data = LIVE_ZONED["response_data"]
    parsed = check_zone_result(data)
    assert parsed is not None and not parsed.can_build and not parsed.clear
    # 64 + 36 zoned cells in the window, but one row per overlapping zone.
    assert sorted(label for _x, _z, _def, label in parsed.zone_rows) == ["Growing zone 1", "stockpile_A"]
    assert {def_name for _x, _z, def_name, _label in parsed.zone_rows} == {"Zone_Growing", "Zone_Stockpile"}
    assert set(data["issues"]["zones"][0]) == {"x", "z", "def_name", "label", "zone_type"}
    assert not rect_is_clear(data)


def test_parser_reads_a_live_window_with_buildings_but_no_zone(flag_on: None) -> None:
    parsed = check_zone_result(LIVE_EMPTY["response_data"])
    assert parsed is not None and parsed.zone_rows == () and parsed.issue_counts["buildings"] > 0
    assert not parsed.clear and not rect_is_clear(LIVE_EMPTY["response_data"])


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"can_create": True, "occupied_cells": 0},
        {"can_build": "true", "issues": {"terrain": [], "ores": [], "buildings": [], "zones": []}},
        {"can_build": True, "issues": {"terrain": [], "ores": [], "buildings": []}},
        {"can_build": True, "issues": {"terrain": [], "ores": [], "buildings": [], "zones": [{"x": "1", "z": 2}]}},
    ],
)
def test_parser_never_reads_other_shapes_as_clear(flag_on: None, data: object) -> None:
    assert check_zone_result(data) is None
    assert not rect_is_clear(data)  # type: ignore[arg-type]


def test_flag_off_keeps_the_head_parser() -> None:
    assert not rect_is_clear(LIVE_CLEAR)
    assert rect_is_clear({"can_create": True, "occupied_cells": 0})


# --- check-zone evidence tightens admission ------------------------------------------------


def test_live_window_without_zone_rows_admits_the_farm_that_was_created_full_size(flag_on: None) -> None:
    """run1: window without zone rows; farm_A inside it became a 64-cell zone live."""
    state = _state(LIVE_EMPTY["zones"])
    farm = _rect(LIVE_EMPTY["created_full_size_rect"])
    assert growing_rect_refusal(state, _body(farm)) == GROWING_ZONE_REFUSAL
    Verifier().note_response(_check(_rect(LIVE_EMPTY["request_rect"])), LIVE_EMPTY["response_data"], state)
    assert zoned_cells_upper_bound(state, farm) == 0
    assert growing_rect_refusal(state, _body(farm)) is None
    assert ZONE_FOOTPRINTS.for_map(0) == {}


def test_live_zone_rows_keep_every_listed_zone_in_the_bound(flag_on: None) -> None:
    """run2: the old per-cell reading admitted farm_A (x124..131 z119..126), which overlaps zone 0."""
    state = _state(LIVE_ZONED["zones"])
    Verifier().note_response(_check(_rect(LIVE_ZONED["request_rect"])), LIVE_ZONED["response_data"], state)
    assert food_thaw.check_zone_evidence_count() == 1
    for farm in LIVE_ZONED["farms_after_check"]:
        rect = _rect(farm["rect"])
        assert zoned_cells_upper_bound(state, rect) == min(100, food_thaw.rect_area(rect))
        assert growing_rect_refusal(state, _body(rect)) == GROWING_ZONE_REFUSAL
    assert ZONE_FOOTPRINTS.for_map(0) == {}


def test_live_refine_row_refuses_its_rectangle(flag_on: None) -> None:
    state = _state(LIVE_REFINE["zones"])
    rect = _rect(LIVE_REFINE["request_rect"])
    Verifier().note_response(_check(rect), LIVE_REFINE["response_data"], state)
    assert zoned_cells_upper_bound(state, rect) == 36
    assert growing_rect_refusal(state, _body(rect)) == GROWING_ZONE_REFUSAL


def test_clear_check_zone_admits_a_rect_the_worst_case_refuses(flag_on: None) -> None:
    state = _state([GROW, STOCK])
    assert growing_rect_refusal(state, _body(FARM_RECT)) == GROWING_ZONE_REFUSAL
    Verifier().note_response(_check(FARM_RECT), _clear_data(), state)
    assert zoned_cells_upper_bound(state, FARM_RECT) == 0
    assert growing_rect_refusal(state, _body(FARM_RECT)) is None
    assert growing_rect_refusal(state, _body((11, 11, 16, 16))) is None
    assert zoned_cells_upper_bound(state, (9, 9, 17, 17)) is None


def test_one_row_counts_the_whole_unknown_zone(flag_on: None) -> None:
    state = _state([GROW, STOCK])
    big = (0, 0, 39, 39)
    Verifier().note_response(_check(big), _zoned_data(_zone_row("stockpile_A", "Zone_Stockpile", 30, 30)), state)
    # Only the stockpile overlaps: the 64-cell growing zone drops out of the bound.
    assert zoned_cells_upper_bound(state, FARM_RECT) == 36
    assert zone_occupancy(state)[1] == 100
    assert growing_rect_refusal(state, _body(FARM_RECT)) == GROWING_ZONE_REFUSAL
    assert growing_rect_refusal(state, _body((0, 0, 19, 19))) is None


def test_listed_zone_with_a_footprint_counts_only_its_cells(flag_on: None) -> None:
    state = _state([GROW, STOCK])
    ZONE_FOOTPRINTS.sync(save_identity(state))
    ZONE_FOOTPRINTS.record(0, 0, (30, 30, 37, 37), zone_type="Zone_Growing", created_tick=10)
    Verifier().note_response(_check((0, 0, 39, 39)), _zoned_data(_zone_row("Growing zone 1", "Zone_Growing", 30, 30)),
                             state)
    assert zoned_cells_upper_bound(state, FARM_RECT) == 0
    assert zoned_cells_upper_bound(state, (26, 26, 33, 33)) == 16


@pytest.mark.parametrize(
    "row",
    [
        _zone_row("Growing zone 9", "Zone_Growing", 12, 12),  # no live zone with that label
        _zone_row("Growing zone 1", "Zone_Stockpile", 12, 12),  # def_name != live type
        _zone_row("Growing zone 1", "Zone_Growing", 40, 40),  # outside the checked rectangle
    ],
)
def test_unmatched_zone_row_keeps_no_evidence(flag_on: None, row: dict[str, Any]) -> None:
    state = _state([GROW, STOCK])
    Verifier().note_response(_check(FARM_RECT), _zoned_data(row), state)
    assert food_thaw.check_zone_evidence_count() == 0
    assert zoned_cells_upper_bound(state, FARM_RECT) is None


def test_duplicate_labels_count_every_candidate(flag_on: None) -> None:
    state = _state([GROW, {**GROW, "id": 4, "cells_count": 10}, STOCK])
    Verifier().note_response(_check((0, 0, 39, 39)), _zoned_data(_zone_row("Growing zone 1", "Zone_Growing", 1, 1)),
                             state)
    assert zoned_cells_upper_bound(state, FARM_RECT) == 64


def test_evidence_goes_stale(flag_on: None) -> None:
    state = _state([GROW, STOCK])
    Verifier().note_response(_check(FARM_RECT), _clear_data(), state)
    assert zoned_cells_upper_bound(_state([{**GROW, "cells_count": 65}, STOCK]), FARM_RECT) is None
    late = 5000 + CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS + 1
    assert zoned_cells_upper_bound(_state([GROW, STOCK], tick=late), FARM_RECT) is None
    assert zoned_cells_upper_bound(_state([GROW, STOCK], tick=4999), FARM_RECT) is None
    assert zoned_cells_upper_bound(_state([GROW, STOCK], starting_tile="9"), FARM_RECT) is None
    fishing = {**STOCK, "id": 5, "type": "Zone_Fishing"}
    assert zoned_cells_upper_bound(_state([GROW, STOCK, fishing]), FARM_RECT) is None
    assert zoned_cells_upper_bound(_state([GROW, STOCK], zones_read_failed=True), FARM_RECT) is None
    # A removed zone only frees cells.
    assert zoned_cells_upper_bound(_state([GROW]), FARM_RECT) == 0


def test_zone_added_after_evidence_counts_through_its_footprint(flag_on: None) -> None:
    state = _state([GROW, STOCK])
    Verifier().note_response(_check(FARM_RECT), _clear_data(), state)
    added = _state([GROW, STOCK, {**STOCK, "id": 9, "cells_count": 4, "label": "stockpile_B"}])
    assert zoned_cells_upper_bound(added, FARM_RECT) is None
    ZONE_FOOTPRINTS.record(0, 9, (10, 10, 11, 11), zone_type="Zone_Stockpile", created_tick=5000)
    assert zoned_cells_upper_bound(added, FARM_RECT) == 4


def test_executor_check_zone_then_create_uses_the_evidence(flag_on: None, tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    before = _state([GROW, STOCK])
    check = ScriptedTransport(_clear_data())
    asyncio.run(_executor(ledger, check, [before]).execute(_check(FARM_RECT)))
    assert food_thaw.check_zone_evidence_count() == 1
    create = ScriptedTransport(_created_response(7, 64))
    executor = _executor(ledger, create, [before, _state([GROW, STOCK, _created_row(7, 64)])])
    assert asyncio.run(executor.execute(_gz(FARM_RECT, "strategy:expand-crops:farm_A"))) == ActionResult.SUCCESS
    assert len(create.calls) == 1
    assert ledger.load_zone_footprints("map_seed=16622162;tile=1234")[0]["zone_id"] == 7


def test_refine_uses_the_live_shape_and_keeps_36_cells(flag_on: None, tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    candidate = SpatialCandidate(name="farm_A", valid=False, score=0.1,
                                 cells=[{"x": x, "y": 0, "z": z} for x in range(10, 18) for z in range(10, 18)],
                                 reasons=["zone overlap: free-cell lower bound 0 < 58"])
    clear = _executor(ledger, ScriptedTransport(_clear_data()), [_state([GROW, STOCK])])
    refined = asyncio.run(refine_farm_candidate(clear, candidate, map_id=0, tick=5000))
    assert refined.valid and "check-zone clear" in refined.reasons
    transport = ScriptedTransport(_zoned_data(_zone_row("stockpile_A", "Zone_Stockpile", 12, 12)))
    occupied = _executor(ledger, transport, [_state([GROW, STOCK])])
    refined = asyncio.run(refine_farm_candidate(occupied, candidate, map_id=0, tick=5000))
    assert not refined.valid
    sizes = [
        (c["json_body"]["point_b"]["x"] - c["json_body"]["point_a"]["x"] + 1) for c in transport.calls
    ]
    assert min(sizes) >= 6


def test_flag_off_note_response_ignores_check_zone(tmp_path: Path) -> None:
    Verifier().note_response(_check(FARM_RECT), _clear_data(), _state([GROW]))
    assert food_thaw.check_zone_evidence_count() == 0
    ledger = Ledger(tmp_path / "ffb.sqlite3")
    _executor(ledger, ScriptedTransport(None), [_state([])])
    assert ZONE_FOOTPRINTS._store is None
