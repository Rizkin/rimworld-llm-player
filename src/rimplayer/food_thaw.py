"""ADR-V2_1-FOOD-THAW-02 switch and pure helpers. Never calls RIMAPI."""

from __future__ import annotations

import sys
from collections import OrderedDict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rimplayer.state import ColonyState

_state = {"enabled": False}

# Core Plants_Cultivated_Farm.xml defNames (VERIFIED_XML); RIMAPI ResolvePlantDef accepts exact defNames.
GROWING_ZONE_PLANT_DEFS: tuple[str, ...] = ("Plant_Potato", "Plant_Rice", "Plant_Corn")
MEAL_BILL_RECIPE = "CookMealSimple"
# Core work tables offering CookMealSimple, in selection preference order (VERIFIED_XML).
MEAL_BILL_TABLE_DEFS: tuple[str, ...] = ("ElectricStove", "FueledStove", "Campfire")
# RIMAPI BillService.CreateBill refuses a 16th bill (VERIFIED_BINARY).
BILL_STACK_MAX = 15
WORK_TABLES_ROUTE = "/api/v1/map/work-tables"
ZONE_GROWING_TYPE = "Zone_Growing"

# OQ-1 (sliver zones). RIMAPI ZoneDto is {id, cells_count, label, base_label, type} with no cell list
# (VERIFIED_BINARY), so zone occupancy of a rectangle is only bounded: cells inside the controller's own
# zone footprints are occupied, and every zone whose footprint is unknown is assumed to lie inside it.
GROWING_ZONE_MIN_FREE_CELLS = 36
GROWING_ZONE_MIN_FREE_PERCENT = 90
GROWING_ZONE_REFUSAL = "GROWING_ZONE_FREE_AREA_BELOW_MIN"
ZONE_FOOTPRINT_MEMORY_MAX = 256
ZONE_FOOTPRINT_KINDS = frozenset({"growing_zone_create", "stockpile_create"})
# A zone row without an integer cells_count may cover the whole rectangle.
ZONE_CELLS_UNBOUNDED = sys.maxsize

Rect = tuple[int, int, int, int]


def food_thaw_02_enabled() -> bool:
    return _state["enabled"]


def set_food_thaw_02_enabled(enabled: bool) -> None:
    _state["enabled"] = bool(enabled)


def growing_zone_body(
    *,
    map_id: int,
    point_a: dict[str, Any],
    point_b: dict[str, Any],
    plant_def: str,
    name: str,
) -> dict[str, Any]:
    """RIMAPI drops ``name`` for growing zones; with the flag ON it is not sent at all."""
    body: dict[str, Any] = {"map_id": map_id, "point_a": point_a, "point_b": point_b, "plant_def": plant_def}
    if not food_thaw_02_enabled():
        body["name"] = name
    return body


def strict_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def growing_zone_identity(data: object) -> tuple[int, int | None] | None:
    """(zone_id, cells_count) from the GrowingZoneDto success shape ``{zone: {id, cells_count}, ...}``."""
    if not isinstance(data, dict):
        return None
    zone = data.get("zone")
    if not isinstance(zone, dict):
        return None
    zone_id = strict_int(zone.get("id"))
    if zone_id is None or zone_id < 0:
        return None
    return zone_id, strict_int(zone.get("cells_count"))


def bill_load_id(data: object) -> int | None:
    """``load_id`` from the BillDto success shape."""
    if not isinstance(data, dict):
        return None
    return strict_int(data.get("load_id"))


def growing_zone_ids(state: ColonyState) -> dict[int, int]:
    """zone id -> cells_count for every ``Zone_Growing`` row with cells in ``/map/zones``."""
    out: dict[int, int] = {}
    for zone in state.zones or []:
        if not isinstance(zone, dict) or str(zone.get("type") or "") != ZONE_GROWING_TYPE:
            continue
        zone_id = strict_int(zone.get("id"))
        cells = strict_int(zone.get("cells_count"))
        if zone_id is None or cells is None or cells <= 0:
            continue
        out[zone_id] = cells
    return out


def _meal_tables(state: ColonyState) -> list[tuple[int, int]]:
    raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
    rows = raw.get(WORK_TABLES_ROUTE)
    ranked: list[tuple[int, int]] = []
    if not isinstance(rows, list):
        return ranked
    for row in rows:
        if not isinstance(row, dict):
            continue
        thing_def = row.get("thing_def")
        if thing_def not in MEAL_BILL_TABLE_DEFS:
            continue
        table_id = strict_int(row.get("id"))
        if table_id is None or table_id <= 0:
            continue
        ranked.append((MEAL_BILL_TABLE_DEFS.index(str(thing_def)), table_id))
    return ranked


def meal_bill_present(state: ColonyState) -> bool:
    table_ids = {table_id for _rank, table_id in _meal_tables(state)}
    return any(
        isinstance(bill, dict)
        and bill.get("recipe_def_name") == MEAL_BILL_RECIPE
        and strict_int(bill.get("building_id")) in table_ids
        for bill in state.bills or []
    )


def select_meal_bill_table(state: ColonyState) -> int | None:
    """Deterministic work-table id for a CookMealSimple bill, chosen by the controller from its own read."""
    raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
    rows = raw.get(WORK_TABLES_ROUTE)
    full: set[int] = set()
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            table_id = strict_int(row.get("id"))
            count = strict_int(row.get("bills_count"))
            if table_id is not None and count is not None and count >= BILL_STACK_MAX:
                full.add(table_id)
    candidates = sorted(item for item in _meal_tables(state) if item[1] not in full)
    return candidates[0][1] if candidates else None


def rect_from_points(point_a: object, point_b: object) -> Rect | None:
    """Inclusive ``(x0, z0, x1, z1)``; RIMAPI zones the ``min..max`` rectangle of the two points."""
    if not isinstance(point_a, dict) or not isinstance(point_b, dict):
        return None
    ax, az = strict_int(point_a.get("x")), strict_int(point_a.get("z"))
    bx, bz = strict_int(point_b.get("x")), strict_int(point_b.get("z"))
    if ax is None or az is None or bx is None or bz is None:
        return None
    return min(ax, bx), min(az, bz), max(ax, bx), max(az, bz)


def rect_area(rect: Rect) -> int:
    return (rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1)


def rect_cells(rects: Iterable[Rect], clip: Rect | None = None) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for x0, z0, x1, z1 in rects:
        if clip is not None:
            x0, z0, x1, z1 = max(x0, clip[0]), max(z0, clip[1]), min(x1, clip[2]), min(z1, clip[3])
        cells.update((x, z) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1))
    return cells


class ZoneFootprints:
    """Rectangles the controller submitted for zones RIMAPI reported created, keyed by (map_id, zone_id).

    Growing and stockpile creation only ever zone cells inside the submitted rectangle (VERIFIED_BINARY),
    so a recorded rectangle bounds that zone's cells. Bounded FIFO: an evicted zone becomes "unknown
    footprint", which only makes the occupancy bound more conservative.
    """

    def __init__(self) -> None:
        self._rects: OrderedDict[tuple[int, int], Rect] = OrderedDict()

    def record(self, map_id: int, zone_id: int, rect: Rect) -> None:
        key = (map_id, zone_id)
        self._rects.pop(key, None)
        self._rects[key] = rect
        while len(self._rects) > ZONE_FOOTPRINT_MEMORY_MAX:
            self._rects.popitem(last=False)

    def for_map(self, map_id: int) -> dict[int, Rect]:
        return {zone_id: rect for (owner, zone_id), rect in self._rects.items() if owner == map_id}

    def clear(self) -> None:
        self._rects.clear()

    def __len__(self) -> int:
        return len(self._rects)


ZONE_FOOTPRINTS = ZoneFootprints()


def created_zone_id(kind: str, data: object) -> int | None:
    """Zone id from a zone-create success response.

    Growing: GrowingZoneDto ``zone.id`` (VERIFIED_LIVE). Stockpile: StockpileResponseDto ``ZoneId``
    (VERIFIED_BINARY property, snake_case like every live RIMAPI DTO); an absent key stays unknown.
    """
    if kind == "growing_zone_create":
        parsed = growing_zone_identity(data)
        return parsed[0] if parsed is not None else None
    if kind == "stockpile_create" and isinstance(data, dict):
        zone_id = strict_int(data.get("zone_id"))
        return zone_id if zone_id is not None and zone_id >= 0 else None
    return None


def note_zone_footprint(kind: str, body: object, data: object) -> None:
    if kind not in ZONE_FOOTPRINT_KINDS or not isinstance(body, dict):
        return
    map_id = strict_int(body.get("map_id"))
    rect = rect_from_points(body.get("point_a"), body.get("point_b"))
    zone_id = created_zone_id(kind, data)
    if map_id is None or rect is None or zone_id is None:
        return
    ZONE_FOOTPRINTS.record(map_id, zone_id, rect)


def zone_occupancy(state: ColonyState, map_id: int | None = None) -> tuple[list[Rect], int]:
    """(own zone footprints, cells of ``/map/zones`` rows whose footprint is unknown)."""
    known = ZONE_FOOTPRINTS.for_map(map_id if map_id is not None else (state.map_id or 0))
    unplaced = 0
    for zone in state.zones or []:
        if not isinstance(zone, dict):
            continue
        zone_id = strict_int(zone.get("id"))
        if zone_id is not None and zone_id in known:
            continue
        cells = strict_int(zone.get("cells_count"))
        if cells is None:
            return list(known.values()), ZONE_CELLS_UNBOUNDED
        unplaced += max(cells, 0)
    return list(known.values()), unplaced


def free_cells_lower_bound(rect: Rect, footprints: Iterable[Rect], unplaced: int) -> int:
    remaining = rect_area(rect) - len(rect_cells(footprints, clip=rect))
    return remaining - min(remaining, unplaced)


def min_free_cells(area: int) -> int:
    return max(GROWING_ZONE_MIN_FREE_CELLS, (area * GROWING_ZONE_MIN_FREE_PERCENT + 99) // 100)


def growing_rect_admissible(rect: Rect, occupancy: tuple[list[Rect], int]) -> tuple[bool, int, int]:
    """(admissible, free-cell lower bound, required free cells) for a growing-zone rectangle."""
    footprints, unplaced = occupancy
    free = free_cells_lower_bound(rect, footprints, unplaced)
    need = min_free_cells(rect_area(rect))
    return free >= need, free, need


def growing_rect_refusal(state: ColonyState, body: object) -> str | None:
    """Local pre-POST refusal for a growing_zone_create body that could only yield a sliver zone."""
    if not isinstance(body, dict):
        return None
    rect = rect_from_points(body.get("point_a"), body.get("point_b"))
    if rect is None:
        return None
    ok, _free, _need = growing_rect_admissible(rect, zone_occupancy(state, strict_int(body.get("map_id"))))
    return None if ok else GROWING_ZONE_REFUSAL
