from __future__ import annotations

import random
from pathlib import Path

from rimplayer.models import EnvironmentClass
from rimplayer.tile_select import (
    RANDOM_CLIMATES,
    climate_matches,
    is_land_tile,
    pick_benchmark_assignments,
    pick_random_tiles,
    pick_start_tiles,
    tile_classes,
)


def test_tile_classes_use_temp_and_rain_not_biome() -> None:
    temperate = {"id": 1, "biome": "Desert", "temperature": 16.0, "rainfall": 1100.0, "hilliness": "Flat"}
    arid = {"id": 2, "biome": "TemperateForest", "temperature": 18.0, "rainfall": 200.0, "hilliness": "Flat"}
    cold = {"id": 3, "biome": "TropicalRainforest", "temperature": -8.0, "rainfall": 900.0, "hilliness": "Flat"}
    assert EnvironmentClass.TEMPERATE in tile_classes(temperate)
    assert EnvironmentClass.ARID not in tile_classes(temperate)
    assert EnvironmentClass.ARID in tile_classes(arid)
    assert EnvironmentClass.COLD in tile_classes(cold)


def test_ocean_is_not_land() -> None:
    assert is_land_tile({"id": 9, "biome": "Ocean", "temperature": 10.0, "rainfall": 500.0}) is False
    assert is_land_tile({"id": 8, "biome": "SeaIce", "temperature": -30.0, "rainfall": 80.0}) is False
    assert is_land_tile({"id": 10, "biome": "TemperateForest", "hilliness": "Impassable"}) is False
    assert is_land_tile({"id": 11, "biome": "TemperateForest", "hilliness": "Flat"}) is True


def test_pick_start_tiles_four_climates() -> None:
    grid = [
        {"id": 0, "biome": "Ocean", "temperature": 12.0, "rainfall": 1000.0, "hilliness": "Flat"},
        {
            "id": 10,
            "biome": "TemperateForest",
            "temperature": 16.0,
            "rainfall": 1200.0,
            "hilliness": "Flat",
        },
        {"id": 20, "biome": "AridShrubland", "temperature": 22.0, "rainfall": 250.0, "hilliness": "Flat"},
        {"id": 30, "biome": "BorealForest", "temperature": -6.0, "rainfall": 700.0, "hilliness": "SmallHills"},
        {
            "id": 40,
            "biome": "ExtremeDesert",
            "temperature": 42.0,
            "rainfall": 80.0,
            "hilliness": "Mountainous",
        },
        {
            "id": 50,
            "biome": "Desert",
            "temperature": 0.1,
            "rainfall": 107.0,
            "hilliness": "Flat",
        },
        {
            "id": 60,
            "biome": "Tundra",
            "temperature": -12.0,
            "rainfall": 90.0,
            "hilliness": "Flat",
        },
        {
            "id": 70,
            "biome": "TropicalRainforest",
            "temperature": 16.0,
            "rainfall": 5000.0,
            "hilliness": "Flat",
        },
    ]
    picked = pick_start_tiles(grid)
    assert set(picked) == {"temperate", "arid", "cold", "resource_constrained"}
    assert picked["temperate"]["id"] == 10
    assert picked["arid"]["id"] == 20
    assert picked["cold"]["id"] == 60
    assert picked["resource_constrained"]["id"] == 40
    assert picked["arid"]["temperature"] >= 15.0
    assert picked["cold"]["temperature"] <= -5.0
    assert picked["resource_constrained"]["id"] != 60
    assert len({int(tile["id"]) for tile in picked.values()}) == 4


_RANDOM_GRID = [
    {"id": 0, "biome": "Ocean", "temperature": 12.0, "rainfall": 1000.0, "hilliness": "Flat"},
    {
        "id": 10,
        "biome": "TemperateForest",
        "temperature": 16.0,
        "rainfall": 1200.0,
        "hilliness": "Flat",
    },
    {
        "id": 11,
        "biome": "TemperateForest",
        "temperature": 18.0,
        "rainfall": 1100.0,
        "hilliness": "Flat",
    },
    {"id": 20, "biome": "AridShrubland", "temperature": 22.0, "rainfall": 250.0, "hilliness": "Flat"},
    {"id": 25, "biome": "Desert", "temperature": 28.0, "rainfall": 120.0, "hilliness": "Flat"},
    {"id": 30, "biome": "BorealForest", "temperature": -6.0, "rainfall": 700.0, "hilliness": "SmallHills"},
    {
        "id": 40,
        "biome": "ExtremeDesert",
        "temperature": 42.0,
        "rainfall": 80.0,
        "hilliness": "Mountainous",
    },
    {
        "id": 60,
        "biome": "Tundra",
        "temperature": -12.0,
        "rainfall": 90.0,
        "hilliness": "Flat",
    },
    {
        "id": 70,
        "biome": "TropicalRainforest",
        "temperature": 28.0,
        "rainfall": 3000.0,
        "hilliness": "Flat",
    },
    {
        "id": 80,
        "biome": "IceSheet",
        "temperature": -25.0,
        "rainfall": 50.0,
        "hilliness": "Flat",
    },
]


def test_pick_random_tiles_covers_gate9a_profiles() -> None:
    picked = pick_random_tiles(_RANDOM_GRID, random.Random(0))
    assert set(picked) == set(RANDOM_CLIMATES)
    assert len({int(tile["id"]) for tile in picked.values()}) == 8
    assert climate_matches(picked["tropical"], "tropical")
    assert climate_matches(picked["desert"], "desert")
    assert climate_matches(picked["boreal"], "boreal")
    assert climate_matches(picked["tundra"], "tundra")
    assert climate_matches(picked["extreme_hot_resource_poor"], "extreme_hot_resource_poor")
    assert climate_matches(picked["extreme_cold_resource_poor"], "extreme_cold_resource_poor")
    assert EnvironmentClass.HOT in tile_classes(picked["extreme_hot_resource_poor"]) or picked[
        "extreme_hot_resource_poor"
    ]["temperature"] >= 30.0
    assert climate_matches(picked["temperate"], "tropical") is False
    assert climate_matches(picked["tropical"], "temperate") is False
    assert climate_matches(picked["arid"], "desert") is False
    assert climate_matches(picked["desert"], "arid") is False


def test_pick_random_tiles_is_rng_dependent_not_hardcoded() -> None:
    ids = {
        int(pick_random_tiles(_RANDOM_GRID, random.Random(i))["temperate"]["id"])
        for i in range(40)
    }
    assert ids == {10, 11}


def test_pick_random_tiles_relative_fill_without_hot_or_hyperarid() -> None:
    grid = [
        {
            "id": 10,
            "biome": "TemperateForest",
            "temperature": 16.0,
            "rainfall": 1200.0,
            "hilliness": "Flat",
        },
        {
            "id": 20,
            "biome": "TemperateForest",
            "temperature": 17.0,
            "rainfall": 720.0,
            "hilliness": "Flat",
        },
        {
            "id": 21,
            "biome": "Desert",
            "temperature": 19.9,
            "rainfall": 565.0,
            "hilliness": "Flat",
        },
        {
            "id": 22,
            "biome": "TemperateForest",
            "temperature": 16.5,
            "rainfall": 680.0,
            "hilliness": "Flat",
        },
        {
            "id": 30,
            "biome": "BorealForest",
            "temperature": -6.0,
            "rainfall": 700.0,
            "hilliness": "SmallHills",
        },
        {
            "id": 40,
            "biome": "Desert",
            "temperature": 16.0,
            "rainfall": 584.0,
            "hilliness": "Mountainous",
        },
        {
            "id": 60,
            "biome": "Tundra",
            "temperature": -12.0,
            "rainfall": 90.0,
            "hilliness": "Flat",
        },
        {
            "id": 70,
            "biome": "TropicalRainforest",
            "temperature": 21.0,
            "rainfall": 3000.0,
            "hilliness": "Flat",
        },
        {
            "id": 80,
            "biome": "IceSheet",
            "temperature": -25.0,
            "rainfall": 50.0,
            "hilliness": "Flat",
        },
    ]
    picked = pick_random_tiles(grid, random.Random(0))
    assert set(picked) == set(RANDOM_CLIMATES)
    assert climate_matches(picked["desert"], "desert") is False
    assert climate_matches(picked["extreme_hot_resource_poor"], "extreme_hot_resource_poor") is False
    assert picked["desert"]["rainfall"] <= 680.0
    assert str(picked["extreme_hot_resource_poor"].get("hilliness") or "").lower() == "mountainous"
    assert len({int(tile["id"]) for tile in picked.values()}) == 8


def test_pick_benchmark_assignments_pre_registers_unique_tiles() -> None:
    grid = list(_RANDOM_GRID)
    for offset in range(20):
        grid.append(
            {
                "id": 100 + offset,
                "biome": "TemperateForest",
                "temperature": 16.0 + (offset % 3),
                "rainfall": 1000.0 + offset * 10,
                "hilliness": "Flat",
            }
        )
    assignments = pick_benchmark_assignments(grid, random.Random(1), 12)
    assert len(assignments) == 12
    assert len({item["tile_id"] for item in assignments}) == 12
    assert [item["climate"] for item in assignments[:8]] == list(RANDOM_CLIMATES)
    assert assignments[8]["climate"] == "temperate"
    assert all(item["index"] == i for i, item in enumerate(assignments))


def test_production_has_no_hardcoded_seed_or_tile_ids() -> None:
    root = Path("src/rimplayer")
    forbidden = ("backgammon", "99924", "89802", "5407", "11285", "51792", "100781")
    hits: list[str] = []
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                hits.append(f"{path}:{token}")
    assert hits == []
