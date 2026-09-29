"""ADR-V2_1-FOOD-THAW-02 switch and pure helpers. Never calls RIMAPI.

The only I/O is through an injected ``ZoneFootprintStore`` (the SQLite ledger) for zone footprints.
"""

from __future__ import annotations

import sys
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from rimplayer.intents import ActionIntent
    from rimplayer.state import ColonyState, SpatialCandidate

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
ZONE_STOCKPILE_TYPE = "Zone_Stockpile"
ZONE_TYPE_BY_KIND = {"growing_zone_create": ZONE_GROWING_TYPE, "stockpile_create": ZONE_STOCKPILE_TYPE}
FOOTPRINT_SOURCE_CREATED = "created"
# BuilderService.CheckZone adds ONE Issues.Zones row per Zone_Growing / Zone_Stockpile with a cell inside the
# rectangle (the first such cell, then it leaves the cell loop) and ignores every other zone class
# (VERIFIED_BINARY IL_0432 -> IL_0441; VERIFIED_LIVE: 2 rows for a 64- and a 36-cell zone,
# artifacts/food_flag_blockers/20260929_180154/run2). An empty list proves no such cell in the rectangle;
# a row proves only that its zone overlaps it, never how much.
CHECK_ZONE_ZONE_TYPES = frozenset({ZONE_GROWING_TYPE, ZONE_STOCKPILE_TYPE})
CHECK_ZONE_ISSUE_KEYS = ("terrain", "ores", "buildings", "zones")
CHECK_ZONE_EVIDENCE_MAX = 32
# One in-game hour; older check-zone evidence is ignored even when the zone list is unchanged.
CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS = 2500

# §14 (4a/4b): an expand_crops growing_zone_create needs a fresh, clear check-zone of exactly its rectangle,
# issued by the controller in the same decision cycle; anything else refuses the create before send.
EXPAND_CROPS_KEY_PREFIXES = ("strategy:expand-crops:", "food-expand-crops:")
GROWING_ZONE_CHECK_NOT_CLEAR = "GROWING_ZONE_CHECK_NOT_CLEAR"
GROWING_ZONE_CHECK_FAILED = "GROWING_ZONE_CHECK_FAILED"
GROWING_ZONE_CHECK_STALE = "GROWING_ZONE_CHECK_STALE"
GROWING_ZONE_CHECK_MISSING = "GROWING_ZONE_CHECK_MISSING"
RECT_CHECK_CLEAR = "clear"
RECT_CHECK_NOT_CLEAR = "not_clear"
RECT_CHECK_FAILED = "failed"
RECT_CHECK_MEMORY_MAX = 32
GROWING_ZONE_CHECKS_PER_CYCLE = 2
# Design value (three in-game hours), not a game fact: a save gets at most one checking cycle per window.
GROWING_ZONE_CHECK_COOLDOWN_TICKS = 7500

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


def rect_within(inner: Rect, outer: Rect) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def save_identity(state: ColonyState) -> str | None:
    """Save/colony identity for persisted footprints: ``/api/v1/maps`` seed + player settlement tile.

    Both come from live RIMAPI reads (``Observer.poll_config``); ``world_seed`` is only filled from a save
    config file and is not used. None (either part unknown) disables persistence and reload.
    """
    seed = strict_int(state.map_seed)
    tile = str(state.starting_tile).strip() if state.starting_tile is not None else ""
    if seed is None or not tile:
        return None
    return f"map_seed={seed};tile={tile}"


@dataclass(frozen=True)
class ZoneFootprint:
    """A rectangle that contains every cell of one zone."""

    map_id: int
    zone_id: int
    rect: Rect
    zone_type: str | None = None
    created_tick: int | None = None
    source: str = FOOTPRINT_SOURCE_CREATED


class ZoneFootprintStore(Protocol):
    """Persistence for zone footprints (implemented by ``Ledger``); rows are plain dicts."""

    def load_zone_footprints(self, save_identity: str) -> list[dict[str, Any]]: ...

    def save_zone_footprint(self, save_identity: str, row: dict[str, Any], *, keep: int) -> None: ...

    def delete_zone_footprint(self, save_identity: str, map_id: int, zone_id: int) -> None: ...


def _footprint_row(footprint: ZoneFootprint) -> dict[str, Any]:
    x0, z0, x1, z1 = footprint.rect
    return {
        "map_id": footprint.map_id,
        "zone_id": footprint.zone_id,
        "zone_type": footprint.zone_type,
        "x0": x0,
        "z0": z0,
        "x1": x1,
        "z1": z1,
        "created_tick": footprint.created_tick,
        "source": footprint.source,
    }


def _footprint_from_row(row: dict[str, Any]) -> ZoneFootprint | None:
    values = [strict_int(row.get(key)) for key in ("map_id", "zone_id", "x0", "z0", "x1", "z1")]
    map_id, zone_id, x0, z0, x1, z1 = values
    if map_id is None or zone_id is None or x0 is None or z0 is None or x1 is None or z1 is None:
        return None
    if x0 > x1 or z0 > z1:
        return None
    zone_type = row.get("zone_type")
    return ZoneFootprint(
        map_id=map_id,
        zone_id=zone_id,
        rect=(x0, z0, x1, z1),
        zone_type=zone_type if isinstance(zone_type, str) and zone_type else None,
        created_tick=strict_int(row.get("created_tick")),
        source=str(row.get("source") or FOOTPRINT_SOURCE_CREATED),
    )


def footprint_invalid_reason(footprint: ZoneFootprint, row: dict[str, Any] | None, game_tick: int) -> str | None:
    """Why a footprint no longer bounds the live zone with its id, else None."""
    if row is None:
        return "zone_absent"
    if footprint.created_tick is not None and game_tick < footprint.created_tick:
        return "tick_before_creation"
    if footprint.zone_type is not None and str(row.get("type") or "") != footprint.zone_type:
        return "type_mismatch"
    cells = strict_int(row.get("cells_count"))
    if cells is None or cells > rect_area(footprint.rect):
        return "cells_exceed_rect"
    return None


class ZoneFootprints:
    """Rectangles bounding zones, keyed by (map_id, zone_id), for one save identity at a time.

    Growing and stockpile creation only ever zone cells inside the submitted rectangle (VERIFIED_BINARY),
    so a recorded rectangle bounds that zone's cells. With a store attached, footprints of a known save
    identity are persisted and reloaded, and a footprint is only applied while ``/map/zones`` still lists the
    same id with a compatible type, ``cells_count`` within the rectangle and a game tick not before its
    creation; otherwise it is deleted. Bounded FIFO: an evicted zone becomes "unknown footprint", which only
    makes the occupancy bound more conservative.
    """

    def __init__(self) -> None:
        self._rects: OrderedDict[tuple[int, int], ZoneFootprint] = OrderedDict()
        self._identity: str | None = None
        self._store: ZoneFootprintStore | None = None
        self._loaded = False
        self.last_reload_count = 0
        self.last_dropped: list[dict[str, Any]] = []

    @property
    def identity(self) -> str | None:
        return self._identity

    def attach_store(self, store: ZoneFootprintStore | None) -> None:
        self._store = store
        self._loaded = False

    def sync(self, identity: str | None) -> None:
        """Switch to ``identity``; a different save never sees another save's footprints."""
        if identity != self._identity:
            self._rects.clear()
            self._identity = identity
            self._loaded = False
        if self._loaded or identity is None or self._store is None:
            return
        self._loaded = True
        loaded = 0
        for row in self._store.load_zone_footprints(identity):
            footprint = _footprint_from_row(row)
            if footprint is None:
                continue
            key = (footprint.map_id, footprint.zone_id)
            if key not in self._rects:
                self._rects[key] = footprint
                loaded += 1
        while len(self._rects) > ZONE_FOOTPRINT_MEMORY_MAX:
            self._rects.popitem(last=False)
        self.last_reload_count = loaded

    def record(
        self,
        map_id: int,
        zone_id: int,
        rect: Rect,
        *,
        zone_type: str | None = None,
        created_tick: int | None = None,
        source: str = FOOTPRINT_SOURCE_CREATED,
    ) -> None:
        key = (map_id, zone_id)
        footprint = ZoneFootprint(map_id, zone_id, rect, zone_type, created_tick, source)
        self._rects.pop(key, None)
        self._rects[key] = footprint
        while len(self._rects) > ZONE_FOOTPRINT_MEMORY_MAX:
            self._rects.popitem(last=False)
        if self._store is not None and self._identity is not None:
            self._store.save_zone_footprint(self._identity, _footprint_row(footprint), keep=ZONE_FOOTPRINT_MEMORY_MAX)

    def _drop(self, key: tuple[int, int], reason: str) -> None:
        self._rects.pop(key, None)
        self.last_dropped.append({"map_id": key[0], "zone_id": key[1], "reason": reason})
        del self.last_dropped[:-ZONE_FOOTPRINT_MEMORY_MAX]
        if self._store is not None and self._identity is not None:
            self._store.delete_zone_footprint(self._identity, key[0], key[1])

    def applicable(self, state: ColonyState, map_id: int) -> dict[int, Rect]:
        """Footprints of ``map_id`` still valid against a successful ``/map/zones`` read; drops the rest."""
        self.sync(save_identity(state))
        rows: dict[int, dict[str, Any]] = {}
        for zone in state.zones or []:
            if isinstance(zone, dict):
                zone_id = strict_int(zone.get("id"))
                if zone_id is not None:
                    rows[zone_id] = zone
        out: dict[int, Rect] = {}
        for key, footprint in list(self._rects.items()):
            if key[0] != map_id:
                continue
            reason = footprint_invalid_reason(footprint, rows.get(footprint.zone_id), state.game_tick)
            if reason is not None:
                self._drop(key, reason)
                continue
            out[footprint.zone_id] = footprint.rect
        return out

    def get(self, map_id: int, zone_id: int) -> ZoneFootprint | None:
        return self._rects.get((map_id, zone_id))

    def for_map(self, map_id: int) -> dict[int, Rect]:
        return {zone_id: fp.rect for (owner, zone_id), fp in self._rects.items() if owner == map_id}

    def clear(self) -> None:
        self._rects.clear()
        self._identity = None
        self._store = None
        self._loaded = False
        self.last_reload_count = 0
        self.last_dropped = []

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


def note_zone_footprint(kind: str, body: object, data: object, state: ColonyState | None = None) -> None:
    """Record the submitted rectangle of a created zone; persisted when ``state`` gives a save identity."""
    if kind not in ZONE_FOOTPRINT_KINDS or not isinstance(body, dict):
        return
    map_id = strict_int(body.get("map_id"))
    rect = rect_from_points(body.get("point_a"), body.get("point_b"))
    zone_id = created_zone_id(kind, data)
    if map_id is None or rect is None or zone_id is None:
        return
    if state is None:
        ZONE_FOOTPRINTS.record(map_id, zone_id, rect)
        return
    ZONE_FOOTPRINTS.sync(save_identity(state))
    ZONE_FOOTPRINTS.record(
        map_id, zone_id, rect, zone_type=ZONE_TYPE_BY_KIND[kind], created_tick=state.game_tick
    )


@dataclass(frozen=True)
class CheckZoneResult:
    """Parsed ``POST /builder/check-zone`` data: ``{can_build, issues: {terrain, ores, buildings, zones}}``.

    ``zone_rows`` holds one ``(x, z, def_name, label)`` per ``issues.zones`` row: one per overlapping zone.
    """

    can_build: bool
    issue_counts: dict[str, int]
    zone_rows: tuple[tuple[int, int, str, str], ...]

    @property
    def clear(self) -> bool:
        return self.can_build and not any(self.issue_counts.values())


def check_zone_result(data: object) -> CheckZoneResult | None:
    """Strict parse of the live CheckZoneResultDto shape; anything else is None (never "clear")."""
    if not isinstance(data, dict) or not isinstance(data.get("can_build"), bool):
        return None
    issues = data.get("issues")
    if not isinstance(issues, dict):
        return None
    counts: dict[str, int] = {}
    for key in CHECK_ZONE_ISSUE_KEYS:
        rows = issues.get(key)
        if not isinstance(rows, list):
            return None
        counts[key] = len(rows)
    zone_rows: list[tuple[int, int, str, str]] = []
    for row in issues["zones"]:
        if not isinstance(row, dict):
            return None
        x, z = strict_int(row.get("x")), strict_int(row.get("z"))
        def_name, label = row.get("def_name"), row.get("label")
        if x is None or z is None or not isinstance(def_name, str) or not isinstance(label, str):
            return None
        zone_rows.append((x, z, def_name, label))
    return CheckZoneResult(data["can_build"], counts, tuple(zone_rows))


def check_zone_clear(data: object) -> bool:
    parsed = check_zone_result(data)
    return parsed is not None and parsed.clear


def zone_rows_signature(state: ColonyState) -> dict[int, tuple[str, int]] | None:
    """zone id -> (type, cells_count) when the read succeeded and every row is a check-zone-visible type."""
    if state.zones_read_failed:
        return None
    out: dict[int, tuple[str, int]] = {}
    for zone in state.zones or []:
        if not isinstance(zone, dict):
            return None
        zone_id, cells = strict_int(zone.get("id")), strict_int(zone.get("cells_count"))
        zone_type = zone.get("type")
        if zone_id is None or cells is None or zone_type not in CHECK_ZONE_ZONE_TYPES:
            return None
        out[zone_id] = (str(zone_type), cells)
    return out


@dataclass(frozen=True)
class CheckZoneEvidence:
    map_id: int
    rect: Rect
    overlapping: frozenset[int]
    zones: tuple[tuple[int, str, int], ...]
    tick: int
    identity: str | None


_CHECK_ZONE_EVIDENCE: OrderedDict[tuple[int, Rect], CheckZoneEvidence] = OrderedDict()


def clear_check_zone_evidence() -> None:
    _CHECK_ZONE_EVIDENCE.clear()


def check_zone_evidence_count() -> int:
    return len(_CHECK_ZONE_EVIDENCE)


def note_check_zone(body: object, data: object, state: ColonyState) -> None:
    """Keep which live zones overlap a checked rectangle (every other zone has no cell in it)."""
    if not isinstance(body, dict):
        return
    map_id = strict_int(body.get("map_id"))
    rect = rect_from_points(body.get("point_a"), body.get("point_b"))
    parsed = check_zone_result(data)
    signature = zone_rows_signature(state)
    if map_id is None or rect is None or parsed is None or signature is None:
        return
    ids_by_key: dict[tuple[str, str], set[int]] = {}
    for zone in state.zones or []:
        zone_id = strict_int(zone.get("id")) if isinstance(zone, dict) else None
        if zone_id is not None and isinstance(zone.get("label"), str):
            ids_by_key.setdefault((zone["label"], str(zone.get("type"))), set()).add(zone_id)
    overlapping: set[int] = set()
    for x, z, def_name, label in parsed.zone_rows:
        ids = ids_by_key.get((label, def_name))
        if not ids or not rect_within((x, z, x, z), rect):
            return
        # Duplicate labels: every candidate counts as overlapping.
        overlapping |= ids
    identity = save_identity(state)
    ZONE_FOOTPRINTS.sync(identity)
    evidence = CheckZoneEvidence(
        map_id,
        rect,
        frozenset(overlapping),
        tuple(sorted((zid, ztype, cells) for zid, (ztype, cells) in signature.items())),
        state.game_tick,
        identity,
    )
    _CHECK_ZONE_EVIDENCE.pop((map_id, rect), None)
    _CHECK_ZONE_EVIDENCE[(map_id, rect)] = evidence
    while len(_CHECK_ZONE_EVIDENCE) > CHECK_ZONE_EVIDENCE_MAX:
        _CHECK_ZONE_EVIDENCE.popitem(last=False)


def zoned_cells_upper_bound(state: ColonyState, rect: Rect, map_id: int | None = None) -> int | None:
    """Upper bound on zoned cells of ``rect`` from fresh check-zone evidence of a containing rectangle.

    Zones the evidence did not list have no cell in ``rect``. A listed zone counts its footprint cells in
    ``rect`` when its footprint is known, else its whole ``cells_count``. Evidence applies while every zone
    it saw is unchanged (same type and cells_count; removal only frees cells) and every zone added since has
    a valid footprint, which then counts. None when no evidence applies.
    """
    current = zone_rows_signature(state)
    if current is None:
        return None
    owner = map_id if map_id is not None else (state.map_id or 0)
    identity = save_identity(state)
    known = ZONE_FOOTPRINTS.applicable(state, owner)
    for evidence in reversed(_CHECK_ZONE_EVIDENCE.values()):
        if evidence.map_id != owner or evidence.identity != identity or not rect_within(rect, evidence.rect):
            continue
        age = state.game_tick - evidence.tick
        if age < 0 or age > CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS:
            continue
        seen = {zid: (ztype, cells) for zid, ztype, cells in evidence.zones}
        if any(current.get(zid, sig) != sig for zid, sig in seen.items()):
            continue
        added = {zid for zid in current if zid not in seen}
        if any(zid not in known for zid in added):
            continue
        counted = (evidence.overlapping & current.keys()) | added
        placed = rect_cells([known[zid] for zid in counted if zid in known], clip=rect)
        unplaced = sum(current[zid][1] for zid in counted if zid not in known)
        return min(rect_area(rect), len(placed) + unplaced)
    return None


def zone_occupancy(state: ColonyState, map_id: int | None = None) -> tuple[list[Rect], int]:
    """(own zone footprints, cells of ``/map/zones`` rows whose footprint is unknown).

    A failed zone read fails closed: every rectangle counts as fully occupied.
    """
    owner = map_id if map_id is not None else (state.map_id or 0)
    if state.zones_read_failed:
        return list(ZONE_FOOTPRINTS.for_map(owner).values()), ZONE_CELLS_UNBOUNDED
    known = ZONE_FOOTPRINTS.applicable(state, owner)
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


def growing_rect_admissible(
    rect: Rect, occupancy: tuple[list[Rect], int], zoned_bound: int | None = None
) -> tuple[bool, int, int]:
    """(admissible, free-cell lower bound, required free cells) for a growing-zone rectangle.

    ``zoned_bound`` (check-zone evidence) is a second lower bound; the larger one is used.
    """
    footprints, unplaced = occupancy
    free = free_cells_lower_bound(rect, footprints, unplaced)
    if zoned_bound is not None:
        free = max(free, rect_area(rect) - zoned_bound)
    need = min_free_cells(rect_area(rect))
    return free >= need, free, need


ZonedBoundFn = Callable[[Rect], "int | None"]


def zoned_bound_fn(state: ColonyState, map_id: int | None = None) -> ZonedBoundFn:
    return lambda rect: zoned_cells_upper_bound(state, rect, map_id)


def growing_rect_refusal(state: ColonyState, body: object) -> str | None:
    """Local pre-POST refusal for a growing_zone_create body that could only yield a sliver zone."""
    if not isinstance(body, dict):
        return None
    rect = rect_from_points(body.get("point_a"), body.get("point_b"))
    if rect is None:
        return None
    map_id = strict_int(body.get("map_id"))
    occupancy = zone_occupancy(state, map_id)
    ok, _free, _need = growing_rect_admissible(rect, occupancy, zoned_cells_upper_bound(state, rect, map_id))
    return None if ok else GROWING_ZONE_REFUSAL


# --- §14 (4a/4b): same-cycle check-zone admission for expand_crops ------------------------------


def expand_crops_create(intent: ActionIntent) -> bool:
    """A flag-ON growing_zone_create from an expand_crops emitter (router or production), never day 0."""
    return (
        food_thaw_02_enabled()
        and intent.kind == "growing_zone_create"
        and intent.idempotency_key.startswith(EXPAND_CROPS_KEY_PREFIXES)
    )


def growing_zone_checkable(candidate: SpatialCandidate) -> bool:
    """Valid, or refused only by the worst-case zone bound, which a clear check-zone may lift."""
    return candidate.valid or any(reason.startswith("zone overlap") for reason in candidate.reasons)


def body_rect(body: object) -> tuple[int, Rect] | None:
    if not isinstance(body, dict):
        return None
    map_id = strict_int(body.get("map_id"))
    rect = rect_from_points(body.get("point_a"), body.get("point_b"))
    if map_id is None or rect is None:
        return None
    return map_id, rect


@dataclass(frozen=True)
class RectCheck:
    """One check-zone outcome for an exact rectangle, with the zone list it was taken against."""

    status: str
    tick: int
    identity: str | None
    zones: tuple[tuple[int, str, int], ...] | None


_RECT_CHECKS: OrderedDict[tuple[int, Rect], RectCheck] = OrderedDict()
_CHECK_COOLDOWN_UNTIL: OrderedDict[str | None, int] = OrderedDict()


def clear_rect_checks() -> None:
    _RECT_CHECKS.clear()
    _CHECK_COOLDOWN_UNTIL.clear()


def _zone_signature_rows(state: ColonyState) -> tuple[tuple[int, str, int], ...] | None:
    signature = zone_rows_signature(state)
    if signature is None:
        return None
    return tuple(sorted((zid, ztype, cells) for zid, (ztype, cells) in signature.items()))


def _remember_rect_check(target: tuple[int, Rect], check: RectCheck) -> None:
    _RECT_CHECKS.pop(target, None)
    _RECT_CHECKS[target] = check
    while len(_RECT_CHECKS) > RECT_CHECK_MEMORY_MAX:
        _RECT_CHECKS.popitem(last=False)


def note_rect_check(body: object, data: object, state: ColonyState) -> str | None:
    """Record a check-zone response for its exact rectangle; returns the recorded status.

    Clear needs the strict live shape with ``can_build`` true and every issue list empty, and a zone list
    check-zone can see completely (only growing / stockpile zones, successful read).
    """
    target = body_rect(body)
    if target is None:
        return None
    parsed = check_zone_result(data)
    zones = _zone_signature_rows(state)
    if parsed is None or zones is None:
        status = RECT_CHECK_FAILED
    elif parsed.clear:
        status = RECT_CHECK_CLEAR
    else:
        status = RECT_CHECK_NOT_CLEAR
    _remember_rect_check(target, RectCheck(status, state.game_tick, save_identity(state), zones))
    return status


def note_rect_check_failed(body: object, state: ColonyState) -> None:
    """A check-zone that produced no usable response (transport/API failure, refusal, timeout)."""
    target = body_rect(body)
    if target is not None:
        _remember_rect_check(target, RectCheck(RECT_CHECK_FAILED, state.game_tick, save_identity(state), None))


def rect_check_status(body: object) -> str | None:
    target = body_rect(body)
    check = _RECT_CHECKS.get(target) if target is not None else None
    return check.status if check is not None else None


def rect_check_refusal(state: ColonyState, body: object) -> str | None:
    """Refusal category for an expand_crops create without fresh clear check-zone evidence of its rectangle.

    Fresh: same save identity, ``0 <= age <= CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS``, zone list unchanged and
    readable. Admission consumes the evidence, so every create needs its own check.
    """
    target = body_rect(body)
    check = _RECT_CHECKS.get(target) if target is not None else None
    if target is None or check is None:
        return GROWING_ZONE_CHECK_MISSING
    age = state.game_tick - check.tick
    if check.identity != save_identity(state) or not 0 <= age <= CHECK_ZONE_EVIDENCE_MAX_AGE_TICKS:
        return GROWING_ZONE_CHECK_STALE
    if check.status == RECT_CHECK_FAILED:
        return GROWING_ZONE_CHECK_FAILED
    if check.status != RECT_CHECK_CLEAR:
        return GROWING_ZONE_CHECK_NOT_CLEAR
    if state.zones_read_failed or _zone_signature_rows(state) != check.zones:
        return GROWING_ZONE_CHECK_STALE
    del _RECT_CHECKS[target]
    return None


def check_cooldown_active(identity: str | None, tick: int) -> bool:
    until = _CHECK_COOLDOWN_UNTIL.get(identity)
    return until is not None and until - GROWING_ZONE_CHECK_COOLDOWN_TICKS <= tick < until


def start_check_cooldown(identity: str | None, tick: int) -> None:
    _CHECK_COOLDOWN_UNTIL.pop(identity, None)
    _CHECK_COOLDOWN_UNTIL[identity] = tick + GROWING_ZONE_CHECK_COOLDOWN_TICKS
    while len(_CHECK_COOLDOWN_UNTIL) > RECT_CHECK_MEMORY_MAX:
        _CHECK_COOLDOWN_UNTIL.popitem(last=False)
