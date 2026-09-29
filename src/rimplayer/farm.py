from __future__ import annotations

from typing import Any

from rimplayer.executor import ActionExecutor
from rimplayer.food_thaw import GROWING_ZONE_MIN_FREE_CELLS, check_zone_clear, food_thaw_02_enabled
from rimplayer.intents import intent
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.state import SpatialCandidate
from rimplayer.world_cache import WorldCache

MIN_FARM_CELLS = 9
MAX_ZONE_CHECKS = 8
GROWABLE_FERTILITY = 0.4


def decode_terrain_grid(terrain: object) -> list[list[str]]:
    if not isinstance(terrain, dict):
        return []
    width = int(terrain.get("width") or terrain.get("map_width") or 0)
    height = int(terrain.get("height") or terrain.get("map_height") or 0)
    palette = terrain.get("palette")
    grid = terrain.get("grid")
    if width <= 0 or height <= 0 or not isinstance(palette, list) or not isinstance(grid, list):
        return []
    names: list[str] = []
    values = list(grid)
    for i in range(0, len(values) - 1, 2):
        try:
            count = int(values[i])
            index = int(values[i + 1])
        except (TypeError, ValueError):
            continue
        label = ""
        if 0 <= index < len(palette):
            item = palette[index]
            if isinstance(item, str):
                label = item
            elif isinstance(item, dict):
                label = str(item.get("def_name") or item.get("name") or "")
        names.extend([label] * max(count, 0))
    needed = width * height
    if len(names) < needed:
        names.extend([""] * (needed - len(names)))
    names = names[:needed]
    return [names[row * width : (row + 1) * width] for row in range(height)]


def terrain_fertility_lookup(defs: object) -> dict[str, float]:
    payload = defs
    if isinstance(defs, dict):
        payload = defs.get("terrain_defs") or defs.get("terrainDefs") or []
    lookup: dict[str, float] = {}
    if not isinstance(payload, list):
        return lookup
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = item.get("def_name") or item.get("defName") or item.get("name")
        fert = item.get("fertility")
        if name is None or fert is None:
            continue
        try:
            lookup[str(name)] = float(fert)
        except (TypeError, ValueError):
            continue
    return lookup


def _blocking_terrain(name: str) -> bool:
    token = name.strip().lower()
    if not token:
        return True
    return "water" in token or token.startswith("ice") or token == "marsh"


def cell_growable(
    def_name: str,
    fertility: dict[str, float] | None = None,
) -> bool:
    if _blocking_terrain(def_name):
        return False
    if fertility and def_name in fertility:
        return fertility[def_name] >= GROWABLE_FERTILITY
    return True


def growable_cells(cache: WorldCache) -> list[tuple[int, int]]:
    grid = decode_terrain_grid(cache.terrain)
    if not grid:
        return []
    fertility = terrain_fertility_lookup(cache.defs)
    found: list[tuple[int, int]] = []
    for z, row in enumerate(grid):
        for x, name in enumerate(row):
            if cell_growable(str(name), fertility):
                found.append((x, z))
    return found


def largest_rectangle(cells: list[tuple[int, int]], min_cells: int = MIN_FARM_CELLS) -> list[dict[str, int]]:
    if not cells:
        return []
    valid = set(cells)
    xs = [x for x, _ in cells]
    zs = [z for _, z in cells]
    min_x, max_x = min(xs), max(xs)
    min_z, max_z = min(zs), max(zs)
    width = max_x - min_x + 1
    height = max_z - min_z + 1
    matrix = [[0] * width for _ in range(height)]
    for x, z in valid:
        matrix[z - min_z][x - min_x] = 1
    best_area = 0
    best: tuple[int, int, int, int] | None = None
    heights = [0] * width
    for row in range(height):
        for col in range(width):
            heights[col] = heights[col] + 1 if matrix[row][col] else 0
        stack: list[int] = []
        for col in range(width + 1):
            current = heights[col] if col < width else 0
            while stack and current < heights[stack[-1]]:
                h = heights[stack.pop()]
                left = stack[-1] + 1 if stack else 0
                area = h * (col - left)
                if area > best_area:
                    best_area = area
                    best = (min_x + left, min_z + row - h + 1, min_x + col - 1, min_z + row)
            stack.append(col)
    if best is None or best_area < min_cells:
        return []
    x0, z0, x1, z1 = best
    return [{"x": x, "y": 0, "z": z} for x in range(x0, x1 + 1) for z in range(z0, z1 + 1)]


def cells_in_window(
    cells: list[tuple[int, int]],
    origin: tuple[int, int],
    size: int,
) -> list[tuple[int, int]]:
    x0, z0 = origin
    x1, z1 = x0 + size - 1, z0 + size - 1
    return [(x, z) for x, z in cells if x0 <= x <= x1 and z0 <= z <= z1]


def candidate_from_cells(
    name: str,
    cells: list[dict[str, int]],
    *,
    valid: bool,
    score: float,
    reasons: list[str],
) -> SpatialCandidate:
    return SpatialCandidate(name=name, cells=cells, valid=valid, score=score, reasons=reasons)


def _zone_check_data(payload: object) -> dict[str, Any]:
    if isinstance(payload, dict):
        inner = payload.get("data")
        if isinstance(inner, dict) and (
            "can_create" in inner or "occupied_cells" in inner or "free_cells" in inner
        ):
            return inner
        return payload
    return {}


async def validate_growing_rect(
    executor: ActionExecutor,
    *,
    map_id: int,
    point_a: dict[str, int],
    point_b: dict[str, int],
    tick: int,
    attempt: int,
) -> dict[str, Any] | None:
    result = await executor.execute(
        intent(
            source="farm",
            priority=Priority.P6_DAY0,
            kind="zone_validate",
            semantic="zone_validate",
            args={"body": {"map_id": map_id, "point_a": point_a, "point_b": point_b}},
            created_game_tick=tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"farm:check:{map_id}:{point_a}:{point_b}:{attempt}",
        )
    )
    if result == ActionResult.REJECTED:
        return None
    if executor.last_response_data is None:
        return None
    return _zone_check_data(executor.last_response_data)


def rect_is_clear(data: dict[str, Any] | None) -> bool:
    """FOOD-THAW-02 OQ-6: the live check-zone data is ``{can_build, issues: {terrain, ores, buildings, zones}}``.

    With the flag OFF the HEAD parser (``can_create`` / ``occupied_cells``, never present live) is kept.
    """
    if food_thaw_02_enabled():
        return check_zone_clear(data)
    if not data:
        return False
    occupied = data.get("occupied_cells")
    can_create = data.get("can_create")
    try:
        occupied_n = int(occupied) if occupied is not None else 0
    except (TypeError, ValueError):
        occupied_n = 0
    return can_create is True and occupied_n == 0


async def refine_farm_candidate(
    executor: ActionExecutor,
    candidate: SpatialCandidate,
    *,
    map_id: int,
    tick: int,
) -> SpatialCandidate:
    """Keep only a rectangle that check-zone reports as unoccupied and creatable."""
    if not candidate.cells:
        return candidate
    xs = [int(c["x"]) for c in candidate.cells]
    zs = [int(c["z"]) for c in candidate.cells]
    point_a = {"x": min(xs), "y": 0, "z": min(zs)}
    point_b = {"x": max(xs), "y": 0, "z": max(zs)}
    first = await validate_growing_rect(
        executor, map_id=map_id, point_a=point_a, point_b=point_b, tick=tick, attempt=0
    )
    if first is None:
        return candidate
    if rect_is_clear(first):
        reasons = list(candidate.reasons) + ["check-zone clear"]
        return candidate.model_copy(update={"reasons": reasons, "valid": True})
    valid_xy = {(int(c["x"]), int(c["z"])) for c in candidate.cells}
    width = point_b["x"] - point_a["x"] + 1
    height = point_b["z"] - point_a["z"] + 1
    min_cells = GROWING_ZONE_MIN_FREE_CELLS if food_thaw_02_enabled() else MIN_FARM_CELLS
    attempt = 1
    for size in range(min(width, height), 2, -1):
        if attempt >= MAX_ZONE_CHECKS:
            break
        for x0 in range(point_a["x"], point_b["x"] - size + 2):
            if attempt >= MAX_ZONE_CHECKS:
                break
            for z0 in range(point_a["z"], point_b["z"] - size + 2):
                if attempt >= MAX_ZONE_CHECKS:
                    break
                subset = [
                    (x, z)
                    for x in range(x0, x0 + size)
                    for z in range(z0, z0 + size)
                    if (x, z) in valid_xy
                ]
                if len(subset) < min_cells or len(subset) != size * size:
                    continue
                a = {"x": x0, "y": 0, "z": z0}
                b = {"x": x0 + size - 1, "y": 0, "z": z0 + size - 1}
                data = await validate_growing_rect(
                    executor, map_id=map_id, point_a=a, point_b=b, tick=tick, attempt=attempt
                )
                attempt += 1
                if rect_is_clear(data):
                    cells = [{"x": x, "y": 0, "z": z} for x, z in subset]
                    return candidate_from_cells(
                        candidate.name,
                        cells,
                        valid=True,
                        score=candidate.score,
                        reasons=list(candidate.reasons) + ["check-zone shrunk to clear cells"],
                    )
    return candidate.model_copy(
        update={"valid": False, "reasons": list(candidate.reasons) + ["check-zone occupied"]}
    )
