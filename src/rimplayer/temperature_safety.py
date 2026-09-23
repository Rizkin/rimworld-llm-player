"""Immediate temperature safety — ActionIntent only, no RIMAPI writes.

Prefer moving exposed pawns to an already-known safer indoor cell (Goto).
Construction priority is a fallback only when unfinished blueprints exist.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, Priority
from rimplayer.state import ColonyState
from rimplayer.work_policy import work_type_blocked

TEMP_SAFETY_SEMANTIC = "seek_temperature_safety"
TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION = "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION"
GOTO_REPOST_TICKS = 600
# Match compute_derived / temperature_helpers emergency thresholds.
HEAT_EMERGENCY_MIN_C = 50.0
COLD_EMERGENCY_MAX_C = -10.0
# Soft comfort bands used only when room °C is present (not guessed climate math).
HEAT_SAFE_MAX_C = 32.0
COLD_SAFE_MIN_C = 5.0


def _outdoor_temperature_c(state: ColonyState) -> float | None:
    weather = state.weather if isinstance(state.weather, dict) else {}
    for key in ("temperature", "outdoor_temp", "outdoor_temperature", "outdoorTemp"):
        raw = weather.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            continue
    return None


def _temperature_mode(temp_c: float | None) -> str | None:
    if temp_c is None:
        return None
    if temp_c >= HEAT_EMERGENCY_MIN_C:
        return "heat"
    if temp_c <= COLD_EMERGENCY_MAX_C:
        return "cold"
    return None


def _xy(row: dict[str, Any] | None) -> tuple[int, int] | None:
    if not isinstance(row, dict):
        return None
    pos = row.get("position") or row.get("pos") or row.get("cell") or row
    if isinstance(pos, (list, tuple)) and len(pos) >= 3:
        try:
            return (int(pos[0]), int(pos[2]))
        except (TypeError, ValueError):
            return None
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        try:
            return (int(pos[0]), int(pos[1]))
        except (TypeError, ValueError):
            return None
    if not isinstance(pos, dict):
        return None
    raw_x = pos.get("x")
    raw_z = pos.get("z") if pos.get("z") is not None else pos.get("y")
    if raw_x is None or raw_z is None:
        return None
    try:
        return (int(raw_x), int(raw_z))
    except (TypeError, ValueError):
        return None


def _room_temperature_c(room: dict[str, Any]) -> float | None:
    for key in ("temperature", "temp", "ambient_temperature", "room_temperature"):
        raw = room.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            continue
    return None


def _rooms_list(state: ColonyState) -> list[dict[str, Any]]:
    """Normalize rooms payload: list, or live ``{\"rooms\": [...]}`` wrapper."""
    raw = getattr(state, "rooms", None)
    if isinstance(raw, dict):
        rows = raw.get("rooms")
        raw = rows if isinstance(rows, list) else []
    if not isinstance(raw, list):
        return []
    return [row for row in raw if isinstance(row, dict)]


def _buildings_by_id(buildings: list[Any]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for building in buildings:
        if not isinstance(building, dict):
            continue
        try:
            bid = int(building.get("id") or building.get("thing_id") or 0)
        except (TypeError, ValueError):
            continue
        if bid > 0:
            out[bid] = building
    return out


def _shelter_rows(state: ColonyState) -> list[dict[str, Any]]:
    """Buildings plus live /map/things rows that match shelter defs (beds lag in buildings)."""
    rows: list[dict[str, Any]] = []
    for building in list(getattr(state, "buildings", None) or []):
        if isinstance(building, dict):
            rows.append(building)
    seen: set[int] = set()
    for row in rows:
        try:
            seen.add(int(row.get("id") or row.get("thing_id") or 0))
        except (TypeError, ValueError):
            continue
    for thing in list(getattr(state, "things", None) or []):
        if not isinstance(thing, dict) or not _shelter_building_match(thing):
            continue
        try:
            tid = int(thing.get("thing_id") or thing.get("id") or 0)
        except (TypeError, ValueError):
            tid = 0
        if tid > 0 and tid in seen:
            continue
        rows.append(thing)
        if tid > 0:
            seen.add(tid)
    return rows


def _room_is_indoors(room: dict[str, Any]) -> bool:
    # Legacy / test shapes.
    if room.get("is_outdoors") is False or room.get("outdoors") is False:
        return True
    if room.get("is_indoor") is True or room.get("indoor") is True:
        return True
    # Live GET /api/v1/map/rooms DTO (RIMAPI docs): no is_outdoors; use cells_count.
    if room.get("is_doorway") is True:
        return False
    try:
        cells_count = int(room.get("cells_count") or 0)
    except (TypeError, ValueError):
        cells_count = 0
    if cells_count <= 0:
        return False
    return True


def _room_cell(
    room: dict[str, Any],
    *,
    buildings_by_id: dict[int, dict[str, Any]] | None = None,
) -> tuple[int, int] | None:
    for key in ("cells", "border_cells", "positions", "cell_list"):
        cells = room.get(key)
        if isinstance(cells, list) and cells:
            for cell in cells:
                if isinstance(cell, dict):
                    xy = _xy(cell)
                    if xy is not None:
                        return xy
                if isinstance(cell, (list, tuple)) and len(cell) >= 2:
                    try:
                        return (int(cell[0]), int(cell[1]))
                    except (TypeError, ValueError):
                        continue
    for key in ("center", "position", "pos", "cell"):
        raw = room.get(key)
        if isinstance(raw, dict):
            xy = _xy(raw)
            if xy is not None:
                return xy
    try:
        if room.get("x") is not None and (room.get("z") is not None or room.get("y") is not None):
            return (
                int(room["x"]),
                int(room["z"] if room.get("z") is not None else room["y"]),
            )
    except (TypeError, ValueError, KeyError):
        pass
    # Live rooms expose contained_beds_ids, not cell lists — resolve via buildings.
    if buildings_by_id:
        bed_ids = room.get("contained_beds_ids")
        if bed_ids is None:
            bed_ids = room.get("ContainedBedsIds") or room.get("containedBedsIds") or []
        for raw_id in bed_ids or []:
            try:
                bed_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            building = buildings_by_id.get(bed_id)
            if building is None:
                continue
            xy = _xy(building)
            if xy is not None:
                return xy
    return None


_SHELTER_BUILDING_TOKENS = (
    "bed",
    "sleepingspot",
    "bedroll",
    "cooler",
    "heater",
    "campfire",
    "passivecooler",
)

_SHELTER_LABEL_TOKENS = (
    "bed",
    "sleeping spot",
    "bedroll",
    "cooler",
    "heater",
    "campfire",
    "passive cooler",
)


def _shelter_building_match(building: dict[str, Any]) -> bool:
    """True for beds / sleeping spots / climate buildings (live uses ``def``, not only def_name)."""
    name = str(
        building.get("def_name")
        or building.get("def")
        or building.get("thing_def")
        or ""
    ).lower()
    if any(tok in name for tok in _SHELTER_BUILDING_TOKENS):
        return True
    btype = str(building.get("type") or "").lower()
    if "building_bed" in btype or btype.endswith("_bed"):
        return True
    label = str(building.get("label") or "").lower()
    return any(tok in label for tok in _SHELTER_LABEL_TOKENS)


def _explicit_reachable(row: dict[str, Any]) -> bool:
    """Honor explicit reachability flags; unknown defaults to reachable.

    Production never invents pathfinding. Qualification fixtures may mark
    ``reachable: false`` (or ``pathable: false``) so an otherwise cooler cell
    is rejected.
    """
    for key in ("reachable", "pathable", "is_reachable", "is_pathable"):
        if key not in row:
            continue
        raw = row.get(key)
        if raw is False or raw == 0 or (isinstance(raw, str) and raw.strip().lower() in {"false", "0", "no"}):
            return False
        if raw is True or raw == 1 or (isinstance(raw, str) and raw.strip().lower() in {"true", "1", "yes"}):
            return True
    return True


def _score_safe_cell(
    *,
    mode: str,
    outdoor_c: float | None,
    room_c: float | None,
    indoors: bool,
) -> float:
    if not indoors:
        return 0.0
    if mode == "heat":
        if room_c is not None and outdoor_c is not None:
            # Same-temperature or worse than outdoor: not a safety target.
            if room_c >= outdoor_c - 0.5:
                return 0.0
            return float(outdoor_c - room_c) + 10.0
        if room_c is not None and room_c <= HEAT_SAFE_MAX_C:
            return float(HEAT_SAFE_MAX_C - room_c) + 5.0
        if room_c is not None:
            # Known hot indoor reading above comfort — reject.
            return 0.0
        # Indoors without °C still beats staying outdoors in a heat emergency.
        return 2.0
    if mode == "cold":
        if room_c is not None and outdoor_c is not None:
            if room_c <= outdoor_c + 0.5:
                return 0.0
            return float(room_c - outdoor_c) + 10.0
        if room_c is not None and room_c >= COLD_SAFE_MIN_C:
            return float(room_c - COLD_SAFE_MIN_C) + 5.0
        if room_c is not None:
            return 0.0
        return 2.0
    return 0.0


def _reference_pawn_xy(state: ColonyState) -> tuple[int, int] | None:
    """Prefer a heatstroke/hypothermia target; else first living pawn position."""
    priority_ids = _heatstroke_targets(state)
    living_fn = getattr(state, "living", None)
    if callable(living_fn):
        living = list(living_fn())
    else:
        living = [
            p
            for p in (getattr(state, "pawns", None) or [])
            if isinstance(p, dict) and p.get("downed") is not True
        ]
    living.sort(
        key=lambda p: (
            int(p.get("id") or 0) not in priority_ids,
            int(p.get("id") or 0),
        )
    )
    for pawn in living:
        if not isinstance(pawn, dict):
            continue
        xy = _xy(pawn)
        if xy is not None:
            return xy
    return None


def _rank_temperature_safe_cells(
    state: ColonyState,
) -> tuple[str | None, list[tuple[float, int, int, int, str]], int]:
    """Return ``(mode, ranked cells, unresolvable_indoor_rooms)``.

    Ranked rows are ``(score, distance, x, z, source)`` — higher score first,
    then closer to the reference exposed pawn, then stable (x, z).
    """
    outdoor_c = _outdoor_temperature_c(state)
    mode = _temperature_mode(outdoor_c)
    derived = getattr(state, "derived", None)
    if mode is None and bool(getattr(derived, "temperature_emergency", False)):
        # Derived flag without outdoor reading — treat as heat (scenario default).
        mode = "heat"
    if mode is None:
        return None, [], 0

    shelter_rows = _shelter_rows(state)
    by_id = _buildings_by_id(shelter_rows)
    ref = _reference_pawn_xy(state)
    ranked: list[tuple[float, int, int, int, str]] = []
    unresolvable_indoor = 0
    for room in _rooms_list(state):
        if not _room_is_indoors(room):
            continue
        if not _explicit_reachable(room):
            continue
        cell = _room_cell(room, buildings_by_id=by_id)
        if cell is None:
            # Live DTO: cells_count>0 but no cell list / beds → cannot invent XY.
            unresolvable_indoor += 1
            continue
        # Prefer roofed rooms when open_roof_count is present (live DTO).
        try:
            cells_count = int(room.get("cells_count") or 0)
            open_roof = int(room.get("open_roof_count") or 0)
        except (TypeError, ValueError):
            cells_count = 0
            open_roof = 0
        room_c = _room_temperature_c(room)
        score = _score_safe_cell(
            mode=mode,
            outdoor_c=outdoor_c,
            room_c=room_c,
            indoors=True,
        )
        if cells_count > 0 and open_roof >= cells_count and room_c is None:
            # Fully unroofed with no °C reading — weak shelter only.
            score = min(score, 0.5)
        if score > 0:
            dist = abs(cell[0] - ref[0]) + abs(cell[1] - ref[1]) if ref else 0
            ranked.append((score, dist, cell[0], cell[1], "room"))

    for building in shelter_rows:
        if not isinstance(building, dict):
            continue
        if building.get("is_blueprint") or building.get("unfinished"):
            continue
        if not _shelter_building_match(building):
            continue
        if not _explicit_reachable(building):
            continue
        xy = _xy(building)
        if xy is None:
            continue
        try:
            bid = int(
                building.get("id")
                or building.get("thing_id")
                or building.get("thingIDNumber")
                or 0
            )
        except (TypeError, ValueError):
            bid = 0
        room_c_for_bed: float | None = None
        for room in _rooms_list(state):
            bed_ids = room.get("contained_beds_ids")
            if bed_ids is None:
                bed_ids = room.get("ContainedBedsIds") or room.get("containedBedsIds") or []
            matched = False
            for raw_id in bed_ids or []:
                try:
                    if int(raw_id) == bid and bid > 0:
                        matched = True
                        break
                except (TypeError, ValueError):
                    continue
            if matched:
                room_c_for_bed = _room_temperature_c(room)
                break
        if room_c_for_bed is not None:
            score = _score_safe_cell(
                mode=mode,
                outdoor_c=outdoor_c,
                room_c=room_c_for_bed,
                indoors=True,
            )
        else:
            # Neutral score — indoor room temps beat bare building anchors when available.
            # Outdoor beds that share OutdoorTemp after set-temperature score 0 via room match.
            score = 1.0
        if score <= 0:
            continue
        dist = abs(xy[0] - ref[0]) + abs(xy[1] - ref[1]) if ref else 0
        ranked.append((score, dist, xy[0], xy[1], "bed"))

    ranked.sort(key=lambda row: (-row[0], row[1], row[2], row[3]))
    return mode, ranked, unresolvable_indoor


def find_temperature_safe_cell(state: ColonyState) -> dict[str, Any] | None:
    """Return ``{x,z,score,source}`` for a safer indoor cell, or None."""
    mode, ranked, _unresolvable = _rank_temperature_safe_cells(state)
    if mode is None or not ranked:
        return None
    best = ranked[0]
    return {
        "x": best[2],
        "z": best[3],
        "score": best[0],
        "distance": best[1],
        "source": best[4],
        "mode": mode,
    }


def temperature_safety_diagnosis(state: ColonyState) -> dict[str, Any]:
    """Offline/live diagnostic: candidate count, dropped indoor rooms, blocked reason."""
    derived = getattr(state, "derived", None)
    emergency = bool(getattr(derived, "temperature_emergency", False)) if derived else False
    unfinished = int(getattr(derived, "unfinished_critical_construction", 0) or 0) if derived else 0
    mode, ranked, unresolvable = _rank_temperature_safe_cells(state)
    safe = None
    if ranked and mode is not None:
        best = ranked[0]
        safe = {
            "x": best[2],
            "z": best[3],
            "score": best[0],
            "distance": best[1],
            "source": best[4],
            "mode": mode,
        }
    blocked: str | None = None
    if emergency and safe is None and unfinished <= 0:
        blocked = TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
    return {
        "mode": mode,
        "candidate_count": len(ranked),
        "unresolvable_indoor_rooms": unresolvable,
        "safe_cell": safe,
        "unfinished_critical_construction": unfinished,
        "blocked_reason": blocked,
    }


def temperature_safety_blocked_reason(state: ColonyState) -> str | None:
    """Explicit blocked result when no immediate safety path exists."""
    return temperature_safety_diagnosis(state).get("blocked_reason")


def _heatstroke_targets(state: ColonyState) -> set[int]:
    ids: set[int] = set()
    for alert in state.alerts or []:
        if not isinstance(alert, dict):
            continue
        label = str(alert.get("label") or "").lower()
        kind = str(alert.get("kind") or alert.get("normalized_kind") or "").lower()
        if "heatstroke" not in label and "hypotherm" not in label:
            if "heat" not in kind and "cold" not in kind and "lethal" not in kind:
                continue
        for raw in alert.get("targets") or []:
            try:
                pid = int(raw)
            except (TypeError, ValueError):
                continue
            if pid > 0:
                ids.add(pid)
    return ids


def _pawn_near(pawn: dict[str, Any], cell: dict[str, Any], *, radius: int = 1) -> bool:
    xy = _xy(pawn)
    if xy is None:
        return False
    try:
        return abs(xy[0] - int(cell["x"])) <= radius and abs(xy[1] - int(cell["z"])) <= radius
    except (TypeError, ValueError, KeyError):
        return False


def temperature_safety_intents(state: ColonyState) -> list[ActionIntent]:
    """Goto safer indoor cell when possible; Construction only if blueprints exist.

    When emergency is active, no resolvable safer cell exists, and there is no
    unfinished construction, intents stay empty — callers must read
    ``temperature_safety_blocked_reason`` / ``temperature_safety_diagnosis`` for
    the explicit ``TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION`` result (do not invent Goto).
    """
    if not state.derived.temperature_emergency:
        return []

    tick = state.game_tick
    safe = find_temperature_safe_cell(state)
    intents: list[ActionIntent] = []

    if safe is not None:
        priority_ids = _heatstroke_targets(state)
        living = list(state.living())
        living.sort(
            key=lambda p: (
                int(p.get("id") or 0) not in priority_ids,
                int(p.get("id") or 0),
            )
        )
        for pawn in living:
            pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
            if not pawn_id or pawn.get("downed") is True:
                continue
            if _pawn_near(pawn, safe):
                continue
            intents.append(
                intent(
                    source="reflexes",
                    priority=Priority.P4_FIRE_STARVE_TEMP,
                    kind="goto",
                    semantic=TEMP_SAFETY_SEMANTIC,
                    args={
                        "body": {
                            "pawn_id": pawn_id,
                            "job_def": "Goto",
                            "target_position": {"x": int(safe["x"]), "y": 0, "z": int(safe["z"])},
                        }
                    },
                    created_game_tick=tick,
                    target_pawn_ids=[pawn_id],
                    action_class=ActionClass.JOB,
                    method="POST",
                    route="/api/v1/pawn/job",
                    idempotency_key=(
                        f"temp-safety-goto:{pawn_id}:{safe['x']}:{safe['z']}:"
                        f"{tick // GOTO_REPOST_TICKS}"
                    ),
                    claim_ownership=False,
                )
            )
        return intents

    # No safer cell: Construction only with unfinished work; else blocked (no Goto invent).
    unfinished = int(state.derived.unfinished_critical_construction or 0)
    if unfinished <= 0:
        return intents

    for pawn in state.living():
        pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if not pawn_id or work_type_blocked(pawn, "Construction"):
            continue
        intents.append(
            intent(
                source="reflexes",
                priority=Priority.P4_FIRE_STARVE_TEMP,
                kind="set_work_priority",
                semantic="set_work_priority",
                args={"body": {"id": pawn_id, "work": "Construction", "priority": 1}},
                created_game_tick=tick,
                target_pawn_ids=[pawn_id],
                idempotency_key=f"temp-construction-boost:{pawn_id}",
                claim_ownership=False,
            )
        )
        break
    return intents
