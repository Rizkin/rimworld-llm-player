from __future__ import annotations

from rimplayer.farm import cell_growable, decode_terrain_grid, largest_rectangle
from rimplayer.map_analyst import MapAnalyst, classify_environment
from rimplayer.models import EnvironmentClass
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache


def test_environment_not_biome_label_alone() -> None:
    transport = Transport("http://127.0.0.1:8765")
    cache = WorldCache(transport)
    cache.fertility = [0.2, 0.2, 0.1]
    cache.tile = {"rainfall": 200, "biome": "TemperateForest"}
    state = ColonyState(weather={"temperature": -22}, resources={"WoodLog": 2})
    classes = classify_environment(state, cache)
    assert EnvironmentClass.EXTREME_COLD in classes
    assert EnvironmentClass.NO_PRACTICAL_FARMING in classes
    assert EnvironmentClass.WOOD_SCARCE in classes
    analyst = MapAnalyst()
    cands = analyst.analyze(state, cache)
    names = {c.name for c in cands}
    assert "starter_shelter_A" in names
    assert "farm_A" in names
    farm = next(c for c in cands if c.name == "farm_A")
    assert farm.valid is False


def test_farm_cells_skip_water_and_keep_soil() -> None:
    terrain = {
        "width": 4,
        "height": 4,
        "palette": ["Soil", "WaterDeep", "SoilRich"],
        "grid": [6, 0, 4, 1, 6, 2],
    }
    grid = decode_terrain_grid(terrain)
    assert grid[0][0] == "Soil"
    assert "WaterDeep" in {name for row in grid for name in row}
    growable = [
        (x, z)
        for z, row in enumerate(grid)
        for x, name in enumerate(row)
        if cell_growable(name)
    ]
    assert (0, 0) in growable
    assert all(grid[z][x] != "WaterDeep" for x, z in growable)
    cells = largest_rectangle(growable, min_cells=4)
    assert cells
    names = {grid[c["z"]][c["x"]] for c in cells}
    assert "WaterDeep" not in names
