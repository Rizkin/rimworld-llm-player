from __future__ import annotations

from typing import Any

from rimplayer.models import EnvironmentClass

GATE4_CLIMATES = ("temperate", "arid", "cold", "resource_constrained")
RANDOM_CLIMATES = (
    "temperate",
    "tropical",
    "arid",
    "desert",
    "boreal",
    "tundra",
    "extreme_hot_resource_poor",
    "extreme_cold_resource_poor",
)

# Live GET /api/v1/world/grid fields. Skip non-land tiles.
WATER_BIOMES = frozenset({"ocean", "lake", "seaice"})
IMPASSABLE = "impassable"

# Same temperature/rainfall thresholds as classify_environment (not biome labels).
TEMPERATE_RAIN_MIN = 800.0
ARID_RAIN_MAX = 800.0
ARID_WARM_MIN = 15.0
COLD_TEMP_MAX = 0.0
COLD_STRONG_MAX = -5.0
EXTREME_COLD_TEMP = -20.0
HOT_TEMP = 40.0
RESOURCE_RAIN_MAX = 400.0
NO_FARMING_TEMP = -15.0
TROPICAL_TEMP_MIN = 20.0
TROPICAL_RAIN_MIN = 1800.0
DESERT_RAIN_MAX = 200.0
DESERT_TEMP_MIN = 20.0
BOREAL_TEMP_MIN = -15.0
BOREAL_TEMP_MAX = 0.0
BOREAL_RAIN_MIN = 400.0
TUNDRA_TEMP_MAX = -5.0
TUNDRA_RAIN_MAX = 400.0


def tile_temperature(tile: dict[str, Any]) -> float:
    raw = tile.get("temperature")
    if raw is None:
        return 21.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 21.0


def tile_rainfall(tile: dict[str, Any]) -> float:
    raw = tile.get("rainfall")
    if raw is None:
        return 1000.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 1000.0


def is_land_tile(tile: dict[str, Any]) -> bool:
    biome = str(tile.get("biome") or "").strip().lower()
    if biome in WATER_BIOMES:
        return False
    hilliness = str(tile.get("hilliness") or "").strip().lower()
    if hilliness == IMPASSABLE:
        return False
    if tile.get("id") is None:
        return False
    return True


def tile_classes(tile: dict[str, Any]) -> list[EnvironmentClass]:
    """Classify a world hex from temperature/rainfall, not biome label alone."""
    classes: list[EnvironmentClass] = []
    temp = tile_temperature(tile)
    rain = tile_rainfall(tile)
    if temp >= HOT_TEMP:
        classes.append(EnvironmentClass.HOT)
    elif temp <= EXTREME_COLD_TEMP:
        classes.append(EnvironmentClass.EXTREME_COLD)
    elif temp <= COLD_TEMP_MAX:
        classes.append(EnvironmentClass.COLD)
    else:
        classes.append(EnvironmentClass.TEMPERATE)
    if rain < ARID_RAIN_MAX:
        classes.append(EnvironmentClass.ARID)
    if temp <= NO_FARMING_TEMP:
        classes.append(EnvironmentClass.NO_PRACTICAL_FARMING)
    return classes


def _score_hilliness(tile: dict[str, Any]) -> float:
    hill = str(tile.get("hilliness") or "").lower()
    if hill == "flat":
        return 1.0
    if hill == "smallhills":
        return 0.8
    if hill == "largehills":
        return 0.4
    if hill == "mountainous":
        return 0.2
    return 0.5


def _temperate_biome_score(tile: dict[str, Any]) -> float:
    biome = str(tile.get("biome") or "").strip().lower()
    if biome == "temperateforest":
        return 3.0
    if biome == "temperateswamp":
        return 2.0
    if "tropical" in biome:
        return 0.0
    return 1.0


def _best(tiles: list[dict[str, Any]], score_fn: Any) -> dict[str, Any] | None:
    if not tiles:
        return None
    return max(tiles, key=score_fn)


def grid_tile(grid: object, tile_id: str) -> dict[str, Any] | None:
    """The live world grid row for one tile id, or None when the loaded world lacks it."""
    rows = grid
    if isinstance(grid, dict):
        rows = grid.get("tiles") or grid.get("data") or []
    if not isinstance(rows, list):
        return None
    for tile in rows:
        if isinstance(tile, dict) and str(tile.get("id")) == str(tile_id):
            return tile
    return None


def pick_start_tiles(grid: object) -> dict[str, dict[str, Any]]:
    """Pick one land hex per Gate 4 climate from a live world grid list."""
    rows = grid
    if isinstance(grid, dict):
        rows = grid.get("tiles") or grid.get("data") or []
    if not isinstance(rows, list):
        return {}
    land = [tile for tile in rows if isinstance(tile, dict) and is_land_tile(tile)]
    temperate_pool = [
        tile
        for tile in land
        if EnvironmentClass.TEMPERATE in tile_classes(tile)
        and EnvironmentClass.ARID not in tile_classes(tile)
        and EnvironmentClass.COLD not in tile_classes(tile)
        and EnvironmentClass.HOT not in tile_classes(tile)
        and tile_rainfall(tile) >= TEMPERATE_RAIN_MIN
        and 5.0 <= tile_temperature(tile) <= 30.0
    ]
    arid_pool = [
        tile
        for tile in land
        if EnvironmentClass.ARID in tile_classes(tile)
        and tile_temperature(tile) >= ARID_WARM_MIN
        and tile_temperature(tile) < HOT_TEMP
        and EnvironmentClass.COLD not in tile_classes(tile)
        and EnvironmentClass.EXTREME_COLD not in tile_classes(tile)
    ]
    cold_pool = [
        tile
        for tile in land
        if tile_temperature(tile) <= COLD_STRONG_MAX
        and EnvironmentClass.EXTREME_COLD not in tile_classes(tile)
    ]
    resource_pool = [
        tile
        for tile in land
        if EnvironmentClass.COLD not in tile_classes(tile)
        and EnvironmentClass.EXTREME_COLD not in tile_classes(tile)
        and (
            str(tile.get("hilliness") or "").lower() == "mountainous"
            or EnvironmentClass.HOT in tile_classes(tile)
            or (
                tile_rainfall(tile) < RESOURCE_RAIN_MAX
                and tile_temperature(tile) >= ARID_WARM_MIN
            )
        )
    ]
    picked: dict[str, dict[str, Any]] = {}
    used: set[int] = set()

    def take(name: str, pool: list[dict[str, Any]], score_fn: Any) -> None:
        available = [tile for tile in pool if int(tile["id"]) not in used]
        chosen = _best(available, score_fn)
        if chosen is None:
            return
        picked[name] = chosen
        used.add(int(chosen["id"]))

    take(
        "temperate",
        temperate_pool,
        lambda t: (
            _temperate_biome_score(t),
            _score_hilliness(t),
            -abs(tile_temperature(t) - 16.0),
            -abs(tile_rainfall(t) - 1200.0),
        ),
    )
    take(
        "arid",
        arid_pool,
        lambda t: (-tile_rainfall(t), tile_temperature(t), _score_hilliness(t)),
    )
    take(
        "cold",
        cold_pool,
        lambda t: (-tile_temperature(t), _score_hilliness(t)),
    )
    take(
        "resource_constrained",
        resource_pool,
        lambda t: (
            1.0 if str(t.get("hilliness") or "").lower() == "mountainous" else 0.0,
            1.0 if EnvironmentClass.HOT in tile_classes(t) else 0.0,
            -tile_rainfall(t),
            tile_temperature(t),
        ),
    )
    return picked


def _land_tiles(grid: object) -> list[dict[str, Any]]:
    rows = grid
    if isinstance(grid, dict):
        rows = grid.get("tiles") or grid.get("data") or []
    if not isinstance(rows, list):
        return []
    return [tile for tile in rows if isinstance(tile, dict) and is_land_tile(tile)]


def climate_matches(tile: dict[str, Any], climate: str) -> bool:
    """Match Gate 9A profiles from temperature/rainfall/hilliness, not biome labels."""
    temp = tile_temperature(tile)
    rain = tile_rainfall(tile)
    classes = tile_classes(tile)
    hill = str(tile.get("hilliness") or "").lower()
    if climate == "temperate":
        return (
            EnvironmentClass.TEMPERATE in classes
            and EnvironmentClass.ARID not in classes
            and EnvironmentClass.COLD not in classes
            and EnvironmentClass.HOT not in classes
            and rain >= TEMPERATE_RAIN_MIN
            and rain < TROPICAL_RAIN_MIN
            and 5.0 <= temp <= 30.0
        )
    if climate == "tropical":
        return temp >= TROPICAL_TEMP_MIN and rain >= TROPICAL_RAIN_MIN
    if climate == "arid":
        return (
            EnvironmentClass.ARID in classes
            and rain >= DESERT_RAIN_MAX
            and temp >= ARID_WARM_MIN
            and temp < HOT_TEMP
            and EnvironmentClass.COLD not in classes
            and EnvironmentClass.EXTREME_COLD not in classes
        )
    if climate == "desert":
        return (
            rain < DESERT_RAIN_MAX
            and temp >= DESERT_TEMP_MIN
            and temp < HOT_TEMP
            and EnvironmentClass.EXTREME_COLD not in classes
        )
    if climate == "boreal":
        return BOREAL_TEMP_MIN < temp <= BOREAL_TEMP_MAX and rain >= BOREAL_RAIN_MIN
    if climate == "tundra":
        return (
            temp <= TUNDRA_TEMP_MAX
            and rain < TUNDRA_RAIN_MAX
            and EnvironmentClass.EXTREME_COLD not in classes
        )
    if climate == "extreme_hot_resource_poor":
        return EnvironmentClass.HOT in classes or (
            temp >= 30.0 and rain < RESOURCE_RAIN_MAX and hill == "mountainous"
        )
    if climate == "extreme_cold_resource_poor":
        return EnvironmentClass.EXTREME_COLD in classes or (
            temp <= NO_FARMING_TEMP and rain < RESOURCE_RAIN_MAX
        )
    return False


def _relative_pool(
    climate: str, land: list[dict[str, Any]], used: set[int]
) -> list[dict[str, Any]]:
    """Fill desert/hot pools this planet lacks at Earth-like cutoffs.

    Uses live temperature/rainfall/hilliness ranks only. No seed or tile ids.
    """
    available = [tile for tile in land if int(tile["id"]) not in used]
    if climate == "desert":
        warm_dry = [
            tile
            for tile in available
            if EnvironmentClass.ARID in tile_classes(tile)
            and tile_temperature(tile) >= ARID_WARM_MIN
            and tile_temperature(tile) < HOT_TEMP
            and EnvironmentClass.COLD not in tile_classes(tile)
        ]
        if len(warm_dry) < 2:
            return []
        rains = sorted(tile_rainfall(tile) for tile in warm_dry)
        cutoff = rains[len(rains) // 4]
        return [tile for tile in warm_dry if tile_rainfall(tile) <= cutoff]
    if climate == "extreme_hot_resource_poor":
        hot = [tile for tile in available if EnvironmentClass.HOT in tile_classes(tile)]
        if hot:
            return hot
        return [
            tile
            for tile in available
            if str(tile.get("hilliness") or "").lower() == "mountainous"
            and EnvironmentClass.COLD not in tile_classes(tile)
            and EnvironmentClass.EXTREME_COLD not in tile_classes(tile)
            and (
                EnvironmentClass.ARID in tile_classes(tile)
                or tile_rainfall(tile) < RESOURCE_RAIN_MAX
            )
        ]
    return []


def pick_random_tiles(
    grid: object,
    rng: Any,
    climates: tuple[str, ...] = RANDOM_CLIMATES,
) -> dict[str, dict[str, Any]]:
    """Pick one settleable land hex per random-smoke climate. No hardcoded tile ids."""
    land = _land_tiles(grid)
    picked: dict[str, dict[str, Any]] = {}
    used: set[int] = set()
    for name in climates:
        pool = [
            tile
            for tile in land
            if climate_matches(tile, name) and int(tile["id"]) not in used
        ]
        if not pool:
            continue
        chosen = rng.choice(pool)
        picked[name] = chosen
        used.add(int(chosen["id"]))
    for name in climates:
        if name in picked:
            continue
        pool = _relative_pool(name, land, used)
        if not pool:
            continue
        chosen = rng.choice(pool)
        picked[name] = chosen
        used.add(int(chosen["id"]))
    return picked


def pick_benchmark_assignments(
    grid: object,
    rng: Any,
    n: int,
    climates: tuple[str, ...] = RANDOM_CLIMATES,
) -> list[dict[str, Any]]:
    """Pre-register N unique land hexes, cycling climate profiles. No hardcoded ids."""
    land = _land_tiles(grid)
    used: set[int] = set()
    assignments: list[dict[str, Any]] = []
    names = climates or RANDOM_CLIMATES
    for index in range(max(0, n)):
        climate = names[index % len(names)]
        pool = [
            tile
            for tile in land
            if climate_matches(tile, climate) and int(tile["id"]) not in used
        ]
        if not pool:
            pool = _relative_pool(climate, land, used)
        if not pool:
            pool = [tile for tile in land if int(tile["id"]) not in used]
        if not pool:
            break
        chosen = rng.choice(pool)
        used.add(int(chosen["id"]))
        match = "absolute" if climate_matches(chosen, climate) else "relative"
        assignments.append(
            {
                "index": index,
                "climate": climate,
                "tile_id": str(chosen["id"]),
                "biome": chosen.get("biome"),
                "temperature": chosen.get("temperature"),
                "rainfall": chosen.get("rainfall"),
                "hilliness": chosen.get("hilliness"),
                "match": match,
            }
        )
    return assignments
