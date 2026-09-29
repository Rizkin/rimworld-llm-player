from __future__ import annotations

from rimplayer.farm import (
    candidate_from_cells,
    cells_in_window,
    decode_terrain_grid,
    growable_cells,
    largest_rectangle,
)
from rimplayer.food_thaw import (
    GROWING_ZONE_MIN_FREE_CELLS,
    Rect,
    ZonedBoundFn,
    food_thaw_02_enabled,
    growing_rect_admissible,
    rect_cells,
    zone_occupancy,
    zoned_bound_fn,
)
from rimplayer.models import EnvironmentClass
from rimplayer.state import ColonyState, SpatialCandidate
from rimplayer.world_cache import WorldCache


def classify_environment(state: ColonyState, cache: WorldCache) -> list[EnvironmentClass]:
    classes: list[EnvironmentClass] = []
    temp = float((state.weather.get("temperature") or state.weather.get("outdoor_temp") or 21) or 21)
    fertility_values = _fertility_values(cache)
    avg_fert = sum(fertility_values) / len(fertility_values) if fertility_values else 1.0
    wood = _wood_count(state)
    if temp >= 40:
        classes.append(EnvironmentClass.HOT)
    elif temp <= -20:
        classes.append(EnvironmentClass.EXTREME_COLD)
    elif temp <= 0:
        classes.append(EnvironmentClass.COLD)
    else:
        classes.append(EnvironmentClass.TEMPERATE)
    rainfall = (cache.tile or {}).get("rainfall") if isinstance(cache.tile, dict) else None
    if rainfall is not None and float(rainfall) < 800:
        classes.append(EnvironmentClass.ARID)
    if avg_fert < 0.7:
        classes.append(EnvironmentClass.LOW_FERTILITY)
    if avg_fert < 0.4 or temp <= -15:
        classes.append(EnvironmentClass.NO_PRACTICAL_FARMING)
    if wood < 40:
        classes.append(EnvironmentClass.WOOD_SCARCE)
    return classes


def _fertility_values(cache: WorldCache) -> list[float]:
    fertility = cache.fertility
    if isinstance(fertility, list):
        values: list[float] = []
        for item in fertility:
            try:
                values.append(float(item))
            except (TypeError, ValueError):
                continue
        return values
    if isinstance(fertility, dict):
        try:
            return [float(v) for v in fertility.values()]
        except (TypeError, ValueError):
            return []
    return []


def _wood_count(state: ColonyState) -> int:
    stored = state.resources.get("stored") if isinstance(state.resources, dict) else None
    if isinstance(stored, list):
        return sum(
            int(item.get("count") or item.get("stack_count") or 0)
            for item in stored
            if isinstance(item, dict) and "wood" in str(item.get("def_name", "")).lower()
        )
    return int(state.resources.get("wood") or state.resources.get("WoodLog") or 0)


def _score_rect(
    origin: tuple[int, int],
    width: int,
    height: int,
    reasons: list[str],
    valid: bool,
    score: float,
    name: str,
) -> SpatialCandidate:
    cells = [{"x": origin[0] + x, "y": 0, "z": origin[1] + z} for x in range(width) for z in range(height)]
    return SpatialCandidate(name=name, cells=cells, valid=valid, score=score, reasons=reasons)


class MapAnalyst:
    def analyze(self, state: ColonyState, cache: WorldCache) -> list[SpatialCandidate]:
        dims = cache.dimensions or {"width": 250, "height": 250}
        width = max(int(dims.get("width") or 250), 20)
        height = max(int(dims.get("height") or 250), 20)
        cx, cz = width // 2, height // 2
        pawns = state.living()
        if pawns:
            positions = [p.get("position") or {} for p in pawns]
            xs = [int(p.get("x") or cx) for p in positions]
            zs = [int(p.get("z") or cz) for p in positions]
            cx = sum(xs) // len(xs)
            cz = sum(zs) // len(zs)
        env = classify_environment(state, cache)
        farming = EnvironmentClass.NO_PRACTICAL_FARMING not in env
        decoded = decode_terrain_grid(cache.terrain)
        growable: list[tuple[int, int]] | None
        if not farming:
            growable = []
        elif not decoded:
            growable = None
        else:
            growable = growable_cells(cache)
        if food_thaw_02_enabled():
            occupancy = zone_occupancy(state)
            bound = zoned_bound_fn(state)
            farm_a = _zone_free_farm_candidate(
                growable, (cx + 10, cz + 8), 8, "farm_A", 0.8, farming, occupancy, bound, state.zones_read_failed
            )
            farm_b = _zone_free_farm_candidate(
                growable, (cx - 14, cz + 8), 8, "farm_B", 0.55, farming, occupancy, bound, state.zones_read_failed
            )
        else:
            farm_a = _farm_candidate(growable, (cx + 10, cz + 8), 8, "farm_A", 0.8, farming)
            farm_b = _farm_candidate(growable, (cx - 14, cz + 8), 8, "farm_B", 0.55, farming)
        candidates = [
            _score_rect(
                (cx - 6, cz - 6), 11, 11, ["near colonists", "compact starter"], True, 0.9, "starter_shelter_A"
            ),
            _score_rect((cx + 8, cz - 4), 11, 11, ["alternate near colony"], True, 0.7, "starter_shelter_B"),
            _score_rect((cx - 4, cz + 8), 6, 6, ["stockpile adjacent"], True, 0.85, "stockpile_A"),
            farm_a,
            farm_b,
            _score_rect((cx - 2, cz - 10), 5, 5, ["kitchen near stockpile"], True, 0.75, "kitchen_A"),
            _score_rect((cx - 12, cz - 2), 3, 3, ["cover rally"], True, 0.8, "defense_rally_A"),
            _score_rect((cx + 12, cz - 2), 3, 3, ["alternate rally"], True, 0.65, "defense_rally_B"),
        ]
        state.candidates = candidates
        state.environment = env
        return candidates

    def candidate(self, state: ColonyState, name: str) -> SpatialCandidate | None:
        for item in state.candidates:
            if item.name == name:
                return item
        return None

    def rect_points(self, candidate: SpatialCandidate) -> tuple[dict[str, int], dict[str, int]]:
        xs = [c["x"] for c in candidate.cells]
        zs = [c["z"] for c in candidate.cells]
        return {"x": min(xs), "y": 0, "z": min(zs)}, {"x": max(xs), "y": 0, "z": max(zs)}


def _farm_candidate(
    growable: list[tuple[int, int]] | None,
    origin: tuple[int, int],
    size: int,
    name: str,
    score: float,
    farming: bool,
) -> SpatialCandidate:
    if not farming:
        return _score_rect(origin, size, size, ["farming not viable"], False, 0.1, name)
    if growable is None:
        return _score_rect(
            origin,
            size,
            size,
            ["farm rect; terrain grid unavailable"],
            True,
            score,
            name,
        )
    if not growable:
        return candidate_from_cells(
            name,
            [],
            valid=False,
            score=0.1,
            reasons=["no growable zone-compatible cells"],
        )
    window = cells_in_window(growable, origin, size)
    cells = largest_rectangle(window)
    if not cells:
        nearby = cells_in_window(growable, (origin[0] - 4, origin[1] - 4), size + 8)
        cells = largest_rectangle(nearby)
    if not cells:
        return candidate_from_cells(
            name,
            [],
            valid=False,
            score=0.1,
            reasons=["no growable zone-compatible cells"],
        )
    return candidate_from_cells(
        name,
        cells,
        valid=True,
        score=score,
        reasons=["validated fertile non-water cells"],
    )


def _zone_free_farm_candidate(
    growable: list[tuple[int, int]] | None,
    origin: tuple[int, int],
    size: int,
    name: str,
    score: float,
    farming: bool,
    occupancy: tuple[list[Rect], int],
    zoned_bound: ZonedBoundFn | None = None,
    zones_read_failed: bool = False,
) -> SpatialCandidate:
    """FOOD-THAW-02 OQ-1: the farm rectangle avoids known zone footprints and keeps enough worst-case free cells.

    ``zoned_bound`` gives check-zone upper bounds on zoned cells (a second free-cell lower bound); a failed
    zone read admits nothing.
    """
    if not farming or (growable is not None and not growable):
        return _farm_candidate(growable, origin, size, name, score, farming)
    footprints, _unplaced = occupancy
    if growable is None:
        cells = [{"x": origin[0] + x, "y": 0, "z": origin[1] + z} for x in range(size) for z in range(size)]
        reasons = ["farm rect; terrain grid unavailable"]
    else:
        blocked = rect_cells(footprints)
        free = [cell for cell in growable if cell not in blocked]
        cells = largest_rectangle(cells_in_window(free, origin, size), GROWING_ZONE_MIN_FREE_CELLS)
        if not cells:
            nearby = cells_in_window(free, (origin[0] - 4, origin[1] - 4), size + 8)
            cells = largest_rectangle(nearby, GROWING_ZONE_MIN_FREE_CELLS)
        reasons = ["validated fertile non-water cells outside known zone footprints"]
    if not cells:
        return candidate_from_cells(
            name,
            [],
            valid=False,
            score=0.1,
            reasons=[f"no zone-free growable rectangle of {GROWING_ZONE_MIN_FREE_CELLS}+ cells"],
        )
    xs = [c["x"] for c in cells]
    zs = [c["z"] for c in cells]
    rect = (min(xs), min(zs), max(xs), max(zs))
    if zones_read_failed:
        return candidate_from_cells(
            name, cells, valid=False, score=0.1, reasons=[*reasons, "zone read failed: admitting no farm"]
        )
    ok, free_cells, need = growing_rect_admissible(
        rect, occupancy, zoned_bound(rect) if zoned_bound is not None else None
    )
    if not ok:
        return candidate_from_cells(
            name,
            cells,
            valid=False,
            score=0.1,
            reasons=[*reasons, f"zone overlap: free-cell lower bound {free_cells} < {need}"],
        )
    return candidate_from_cells(name, cells, valid=True, score=score, reasons=reasons)
