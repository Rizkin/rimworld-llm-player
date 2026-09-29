"""Pure helpers for SCENARIO-04 fire — safe cell, detection, effect verification."""

from __future__ import annotations

from typing import Any

from rimplayer.alerts.models import AlertKind
from rimplayer.farm import _blocking_terrain, decode_terrain_grid
from rimplayer.reflexes import _work_blocked
from rimplayer.state import alert_kinds_present
from rimplayer.work_policy import pawn_work_rows

# Thing def markers that must not be adjacent to an ignited cell.
_HAZARD_MARKERS = (
    "chemfuel",
    "explosive",
    "shell_",
    "ied",
    "mortarshell",
    "antimatter",
    "weapon_grenade",
    "molotov",
)

_STOCKPILE_MARKERS = ("stockpile", "storage")


def _cell_from_pos(row: dict[str, Any]) -> tuple[int, int] | None:
    pos = row.get("position") or row.get("pos") or row.get("cell")
    if isinstance(pos, dict):
        try:
            raw_x = pos.get("x")
            raw_z = pos.get("z") if pos.get("z") is not None else pos.get("y")
            if raw_x is None or raw_z is None:
                return None
            return int(raw_x), int(raw_z)
        except (TypeError, ValueError):
            return None
    try:
        if row.get("x") is not None and (row.get("z") is not None or row.get("y") is not None):
            raw_z = row.get("z") if row.get("z") is not None else row.get("y")
            if raw_z is None:
                return None
            return int(row["x"]), int(raw_z)
    except (TypeError, ValueError, KeyError):
        return None
    return None


def _thing_def(row: dict[str, Any]) -> str:
    return str(row.get("def_name") or row.get("defName") or row.get("name") or "")


def is_fire_thing(row: dict[str, Any]) -> bool:
    return _thing_def(row).lower() == "fire"


def fires_from_things(things: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in things or []:
        if isinstance(row, dict) and is_fire_thing(row):
            out.append(row)
    return out


_FIRE_KINDS = frozenset({AlertKind.FIRE_ACTIVE.value, AlertKind.FIRE.value})


def fire_alerts(alerts: list[Any] | None) -> list[dict[str, Any]]:
    # Labels/kinds only: explanation text such as "Build a stove, campfire, ..." must not trip fire.
    # Plain strings carry no label, so they never count (same as state.compute_derived).
    out: list[dict[str, Any]] = []
    for alert in alerts or []:
        if not isinstance(alert, dict):
            continue
        kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
        if kind in _FIRE_KINDS or AlertKind.FIRE_ACTIVE in alert_kinds_present([alert]):
            out.append(alert)
    return out


def fire_size_of(row: dict[str, Any]) -> float:
    for key in ("fire_size", "fireSize", "size", "hit_points", "hitPoints", "health"):
        try:
            value = row.get(key)
            if value is not None:
                return float(value)
        except (TypeError, ValueError):
            continue
    return 1.0


def current_job_label(pawn: dict[str, Any]) -> str | None:
    for key in ("current_job", "cur_job", "job"):
        value = pawn.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            label = value.get("def_name") or value.get("name") or value.get("job_def")
            if isinstance(label, str) and label.strip():
                return label.strip()
    return None


def firefighter_priority(pawn: dict[str, Any]) -> int | None:
    for row in pawn_work_rows(pawn):
        name = str(row.get("work_type") or row.get("work") or row.get("def_name") or "")
        if name.lower() != "firefighter":
            continue
        try:
            raw = row.get("priority")
            if raw is None:
                raw = row.get("value")
            if raw is None:
                return 0
            return int(raw)
        except (TypeError, ValueError):
            return None
    return None


def list_firefighter_capable(pawns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    capable: list[dict[str, Any]] = []
    for pawn in pawns:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0 or pawn.get("downed") is True:
            continue
        if _work_blocked(pawn, "Firefighter"):
            continue
        cell = _cell_from_pos(pawn)
        capable.append(
            {
                "id": pid,
                "priority": firefighter_priority(pawn),
                "drafted": bool(pawn.get("is_drafted") or pawn.get("drafted")),
                "position": {"x": cell[0], "z": cell[1]} if cell else None,
                "job": current_job_label(pawn),
            }
        )
    return capable


def fire_snapshot(state: Any) -> dict[str, Any]:
    things = getattr(state, "things", None) or []
    fires = list(getattr(state, "fires", None) or [])
    if not fires:
        fires = fires_from_things(things if isinstance(things, list) else [])
    alerts = fire_alerts(list(getattr(state, "alerts", None) or []))
    sizes = [fire_size_of(f) for f in fires if isinstance(f, dict)]
    cells: list[dict[str, int]] = []
    for row in fires:
        if not isinstance(row, dict):
            continue
        cell = _cell_from_pos(row)
        if cell:
            cells.append({"x": cell[0], "z": cell[1]})
    return {
        "fire_count": len(fires),
        "fire_size_sum": round(sum(sizes), 3) if sizes else 0.0,
        "fire_cells": cells,
        "fire_alert": bool(alerts),
        "fire_alerts": alerts[:10],
        "fire_emergency": bool(getattr(getattr(state, "derived", None), "fire_emergency", False)),
        "game_tick": int(getattr(state, "game_tick", 0) or 0),
        "job_exposure": "unknown",
    }


def fire_detected(snap: dict[str, Any]) -> bool:
    return bool(
        int(snap.get("fire_count") or 0) > 0
        or snap.get("fire_alert")
        or snap.get("fire_emergency")
    )


def _dist(a: tuple[int, int], b: tuple[int, int]) -> float:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _pawn_moved_toward_fire(
    before_pawns: list[dict[str, Any]],
    after_pawns: list[dict[str, Any]],
    fire_cell: tuple[int, int] | None,
) -> bool:
    if fire_cell is None:
        return False
    before_pos = {
        int(p.get("id") or 0): _cell_from_pos(p)
        for p in before_pawns
        if isinstance(p, dict) and int(p.get("id") or 0) > 0
    }
    for pawn in after_pawns:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0 or _work_blocked(pawn, "Firefighter"):
            continue
        after_cell = _cell_from_pos(pawn)
        prev = before_pos.get(pid)
        if after_cell is None or prev is None:
            continue
        if _dist(after_cell, fire_cell) + 0.5 < _dist(prev, fire_cell):
            return True
    return False


def fire_effect_observed(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    fire_cell: tuple[int, int] | None,
    pawns_before: list[dict[str, Any]],
    pawns_after: list[dict[str, Any]],
) -> dict[str, Any]:
    """Priority SUCCESS alone is not enough — need a real observed effect."""
    reasons: list[str] = []
    job_labels: list[str] = []
    job_exposed = False
    for pawn in pawns_after:
        if not isinstance(pawn, dict):
            continue
        label = current_job_label(pawn)
        if label:
            job_exposed = True
            job_labels.append(label)
            low = label.lower()
            if any(tok in low for tok in ("extinguish", "firefighter", "beat_fire", "beatfire", "firefight")):
                reasons.append("firefighting_job")
                break

    before_count = int(before.get("fire_count") or 0)
    after_count = int(after.get("fire_count") or 0)
    if before_count > 0 and after_count < before_count:
        reasons.append("fire_count_down")
    if before_count > 0 and after_count == 0:
        reasons.append("fire_gone")
    before_size = float(before.get("fire_size_sum") or 0)
    after_size = float(after.get("fire_size_sum") or 0)
    if before_size > 0 and after_size < before_size * 0.85:
        reasons.append("fire_size_down")
    if before.get("fire_alert") and not after.get("fire_alert") and before_count > 0:
        reasons.append("fire_alert_cleared")
    if _pawn_moved_toward_fire(pawns_before, pawns_after, fire_cell):
        reasons.append("capable_pawn_moved_to_fire")

    not_exposed: list[str] = []
    if not job_exposed:
        not_exposed.append("current_job")
    # If jobs are not exposed, fire-count / position change is required.
    if not job_exposed and not any(
        r in reasons
        for r in (
            "fire_count_down",
            "fire_gone",
            "fire_size_down",
            "capable_pawn_moved_to_fire",
            "fire_alert_cleared",
        )
    ):
        return {
            "ok": False,
            "reasons": reasons,
            "NOT_EXPOSED": not_exposed,
            "job_labels_seen": job_labels[:8],
            "note": "job state NOT_EXPOSED; require fire-count or position change",
        }
    return {
        "ok": bool(reasons),
        "reasons": reasons,
        "NOT_EXPOSED": not_exposed,
        "job_labels_seen": job_labels[:8],
    }


def _zone_cells(zones: list[Any] | None) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for zone in zones or []:
        if not isinstance(zone, dict):
            continue
        label = str(zone.get("label") or zone.get("name") or zone.get("def_name") or "").lower()
        ztype = str(zone.get("zone_type") or zone.get("type") or "").lower()
        if not any(m in label or m in ztype for m in _STOCKPILE_MARKERS):
            continue
        raw_cells = zone.get("cells") or zone.get("positions") or []
        if isinstance(raw_cells, list):
            for item in raw_cells:
                if isinstance(item, dict):
                    cell = _cell_from_pos(item)
                    if cell:
                        cells.add(cell)
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    try:
                        cells.add((int(item[0]), int(item[1])))
                    except (TypeError, ValueError):
                        continue
    return cells


def _hazard_cells(things: list[dict[str, Any]] | None) -> set[tuple[int, int]]:
    hazards: set[tuple[int, int]] = set()
    for row in things or []:
        if not isinstance(row, dict):
            continue
        name = _thing_def(row).lower()
        if not any(marker in name for marker in _HAZARD_MARKERS):
            continue
        cell = _cell_from_pos(row)
        if cell:
            hazards.add(cell)
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    hazards.add((cell[0] + dx, cell[1] + dz))
    return hazards


def _pawn_cells(pawns: list[dict[str, Any]] | None) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for pawn in pawns or []:
        if not isinstance(pawn, dict):
            continue
        cell = _cell_from_pos(pawn)
        if cell:
            cells.add(cell)
    return cells


def _building_cells(buildings: list[Any] | None) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for row in buildings or []:
        if not isinstance(row, dict):
            continue
        cell = _cell_from_pos(row)
        if cell:
            cells.add(cell)
    return cells


def _colony_centroid(pawns: list[dict[str, Any]] | None) -> tuple[int, int] | None:
    pts = [c for c in (_cell_from_pos(p) for p in (pawns or []) if isinstance(p, dict)) if c]
    if not pts:
        return None
    return int(sum(p[0] for p in pts) / len(pts)), int(sum(p[1] for p in pts) / len(pts))


def pick_safe_fire_cell(
    *,
    terrain: dict[str, Any] | None,
    pawns: list[dict[str, Any]] | None,
    things: list[dict[str, Any]] | None,
    zones: list[Any] | None,
    buildings: list[Any] | None,
    map_width: int | None = None,
    map_height: int | None = None,
) -> dict[str, Any]:
    """Choose a walkable cell near colonists; never hardcode coordinates."""
    center = _colony_centroid(pawns)
    if center is None:
        return {"ok": False, "reason": "BLOCKED_SAFE_LOCATION", "detail": "no_colonist_positions"}

    grid = decode_terrain_grid(terrain) if terrain else []
    width = map_width or (len(grid[0]) if grid else 0)
    height = map_height or len(grid)
    if width <= 0 or height <= 0:
        # Without terrain, still search a small window around colonists using occupancy only.
        width = max(center[0] + 20, 40)
        height = max(center[1] + 20, 40)

    occupied = _pawn_cells(pawns) | _building_cells(buildings)
    stockpile = _zone_cells(zones)
    hazards = _hazard_cells(things)

    candidates: list[tuple[int, int, list[str]]] = []
    # Prefer cells a few tiles from the colony center (near but not underfoot).
    for radius in range(2, 16):
        for dx in range(-radius, radius + 1):
            for dz in range(-radius, radius + 1):
                if max(abs(dx), abs(dz)) != radius:
                    continue
                x, z = center[0] + dx, center[1] + dz
                if x < 1 or z < 1 or x >= width - 1 or z >= height - 1:
                    continue
                reasons: list[str] = [f"near_colonists_r{radius}"]
                if grid and 0 <= z < len(grid) and 0 <= x < len(grid[z]):
                    terrain_name = str(grid[z][x] or "")
                    if _blocking_terrain(terrain_name):
                        continue
                    reasons.append(f"terrain:{terrain_name or 'unknown'}")
                else:
                    reasons.append("terrain_grid_unavailable_occupancy_only")
                if (x, z) in occupied:
                    continue
                if (x, z) in stockpile:
                    continue
                if (x, z) in hazards:
                    continue
                # Prefer not immediately adjacent to a pawn (dx,dz already >=2 at min radius).
                reasons.append("not_on_pawn")
                reasons.append("not_critical_stockpile")
                reasons.append("not_adjacent_chemfuel_explosives")
                candidates.append((x, z, reasons))
        if candidates:
            break

    if not candidates:
        return {
            "ok": False,
            "reason": "BLOCKED_SAFE_LOCATION",
            "detail": "no_safe_cell_near_colonists",
            "center": {"x": center[0], "z": center[1]},
            "candidates": [],
        }

    # Closest to center among collected rings.
    candidates.sort(key=lambda row: (abs(row[0] - center[0]) + abs(row[1] - center[1]), row[0], row[1]))
    ranked = [
        {"x": x, "z": z, "reasons": reasons}
        for x, z, reasons in candidates[:24]
    ]
    best = ranked[0]
    return {
        "ok": True,
        "x": best["x"],
        "z": best["z"],
        "reasons": best["reasons"],
        "center": {"x": center[0], "z": center[1]},
        "candidates_considered": len(candidates),
        "candidates": ranked,
    }


def cell_in_bounds(x: int, z: int, *, width: int, height: int) -> bool:
    return 0 <= x < width and 0 <= z < height


def cell_is_unsafe(
    x: int,
    z: int,
    *,
    pawns: list[dict[str, Any]] | None,
    things: list[dict[str, Any]] | None,
    zones: list[Any] | None,
    buildings: list[Any] | None,
) -> str | None:
    if (x, z) in _pawn_cells(pawns):
        return "on_pawn"
    if (x, z) in _building_cells(buildings):
        return "on_building"
    if (x, z) in _zone_cells(zones):
        return "critical_stockpile"
    if (x, z) in _hazard_cells(things):
        return "near_chemfuel_or_explosive"
    return None
