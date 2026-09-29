"""ADR-V2_1-FOOD-THAW-02 switch and pure helpers. Never calls RIMAPI."""

from __future__ import annotations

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
