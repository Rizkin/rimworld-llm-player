"""Focused LOCAL_MAP + MAP_RESOURCES intelligence tests (Agent C)."""

from __future__ import annotations

from rimplayer.intelligence.analyzers.topology import (
    analyze_topology,
    clear_topology_cache,
    map_fingerprint,
    planner_candidate_views,
)
from rimplayer.intelligence.collectors.local_map import collect_local_map
from rimplayer.intelligence.collectors.resources import collect_map_resources
from rimplayer.intelligence.models.common import ResourceAccessClass, ResourceBand
from rimplayer.intelligence.models.local_map import RegionKind
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache


def _rle(names: list[list[str]]) -> dict[str, object]:
    height = len(names)
    width = len(names[0]) if names else 0
    flat = [names[z][x] for z in range(height) for x in range(width)]
    palette: list[str] = []
    index_of: dict[str, int] = {}
    grid: list[int] = []
    run_name: str | None = None
    run_len = 0
    for name in flat:
        if run_name is None:
            run_name = name
            run_len = 1
            continue
        if name == run_name:
            run_len += 1
            continue
        if run_name not in index_of:
            index_of[run_name] = len(palette)
            palette.append(run_name)
        grid.extend([run_len, index_of[run_name]])
        run_name = name
        run_len = 1
    if run_name is not None:
        if run_name not in index_of:
            index_of[run_name] = len(palette)
            palette.append(run_name)
        grid.extend([run_len, index_of[run_name]])
    return {"width": width, "height": height, "palette": palette, "grid": grid}


def _cache(terrain: dict[str, object], *, defs: object = None) -> WorldCache:
    cache = WorldCache(Transport("http://127.0.0.1:8765"))
    cache.terrain = terrain
    cache.dimensions = {
        "width": int(terrain["width"]),  # type: ignore[arg-type]
        "height": int(terrain["height"]),  # type: ignore[arg-type]
    }
    cache.defs = defs or {
        "terrain_defs": [
            {"def_name": "Soil", "fertility": 1.0},
            {"def_name": "SoilRich", "fertility": 1.4},
            {"def_name": "Marsh", "fertility": 0.0},
            {"def_name": "WaterDeep", "fertility": 0.0},
            {"def_name": "RoughHewnRock", "fertility": 0.0},
            {"def_name": "Gravel", "fertility": 0.5},
        ]
    }
    return cache


def test_open_field_produces_walkable_and_base_candidates() -> None:
    clear_topology_cache()
    names = [["Soil"] * 12 for _ in range(12)]
    terrain = _rle(names)
    dossier = analyze_topology(terrain, colony_origin=(6, 6), map_id=0)
    assert dossier.width == 12 and dossier.height == 12
    assert dossier.walkable_cell_count == 144
    assert dossier.water_cell_count == 0
    assert any(r.kind == RegionKind.WALKABLE for r in dossier.regions)
    assert dossier.base_candidates
    assert dossier.base_candidates[0].candidate_id == "base_000"
    views = planner_candidate_views(dossier)
    assert views[0]["candidate_id"] == "base_000"
    assert "cells" not in views[0]


def test_mountain_valley_marks_rock_and_walkable_floor() -> None:
    clear_topology_cache()
    names = [["RoughHewnRock"] * 10 for _ in range(10)]
    for z in range(3, 7):
        for x in range(3, 7):
            names[z][x] = "Soil"
    terrain = _rle(names)
    dossier = analyze_topology(terrain, colony_origin=(5, 5))
    assert dossier.mountain_cell_count and dossier.mountain_cell_count > 0
    assert dossier.walkable_cell_count == 16
    assert any(r.kind == RegionKind.MOUNTAIN for r in dossier.regions)


def test_marsh_split_creates_water_barrier_regions() -> None:
    clear_topology_cache()
    names = [["Soil"] * 10 for _ in range(10)]
    for z in range(10):
        names[z][4] = "Marsh"
        names[z][5] = "WaterDeep"
    terrain = _rle(names)
    dossier = analyze_topology(terrain, colony_origin=(1, 5))
    assert dossier.water_cell_count and dossier.water_cell_count >= 20
    walkables = [r for r in dossier.regions if r.kind == RegionKind.WALKABLE]
    assert len(walkables) >= 2


def test_single_choke_detected_between_chambers() -> None:
    clear_topology_cache()
    # Two chambers linked by a 1-cell corridor; west chamber touches map edge.
    names = [["WaterDeep"] * 11 for _ in range(7)]
    for z in range(1, 6):
        for x in range(0, 4):
            names[z][x] = "Soil"
        for x in range(7, 10):
            names[z][x] = "Soil"
    names[3][4] = "Soil"
    names[3][5] = "Soil"
    names[3][6] = "Soil"
    terrain = _rle(names)
    dossier = analyze_topology(terrain, colony_origin=(2, 3))
    assert dossier.chokepoint_count >= 1
    assert any(r.kind == RegionKind.CHOKE for r in dossier.regions)
    assert "W" in dossier.edge_access_edges
    assert any(r.kind == RegionKind.APPROACH for r in dossier.regions)
    assert any(
        "not_raid" in " ".join(r.notes) or "broad" in " ".join(r.notes) for r in dossier.regions
    )


def test_two_base_candidates_deterministic_order() -> None:
    clear_topology_cache()
    names = [["WaterDeep"] * 20 for _ in range(20)]
    # Pad A (SW) and pad B (NE) — both large enough.
    for z in range(1, 8):
        for x in range(1, 8):
            names[z][x] = "Soil"
    for z in range(12, 19):
        for x in range(12, 19):
            names[z][x] = "SoilRich"
    terrain = _rle(names)
    a = analyze_topology(terrain, colony_origin=(4, 4), map_id=1)
    b = analyze_topology(terrain, colony_origin=(4, 4), map_id=1)
    assert [c.candidate_id for c in a.base_candidates] == [
        c.candidate_id for c in b.base_candidates
    ]
    assert [c.bounds.model_dump() for c in a.base_candidates] == [
        c.bounds.model_dump() for c in b.base_candidates
    ]
    assert len(a.base_candidates) >= 2
    assert a.fingerprint == b.fingerprint == map_fingerprint(terrain, map_id=1)


def test_rich_soil_cluster_fertility_regions() -> None:
    clear_topology_cache()
    names = [["Gravel"] * 10 for _ in range(10)]
    for z in range(2, 6):
        for x in range(2, 6):
            names[z][x] = "SoilRich"
    terrain = _rle(names)
    dossier = analyze_topology(
        terrain,
        colony_origin=(5, 5),
        defs={
            "terrain_defs": [
                {"def_name": "SoilRich", "fertility": 1.4},
                {"def_name": "Gravel", "fertility": 0.5},
            ]
        },
    )
    assert dossier.fertile_cell_count == 16
    fert = [r for r in dossier.regions if r.kind == RegionKind.FERTILITY]
    assert fert
    assert fert[0].bounds.cell_count == 16


def test_resource_forbidden_vs_accessible_bands() -> None:
    state = ColonyState(
        map_id=0,
        game_tick=100,
        pawns=[{"id": 1, "position": {"x": 10, "y": 0, "z": 10}}],
        resources={"steel": 50, "wood": 10, "components": 2},
        things=[
            {
                "def_name": "Steel",
                "categories": ["ResourcesRaw"],
                "stack_count": 50,
                "is_forbidden": True,
                "position": {"x": 12, "z": 10},
            },
            {
                "def_name": "WoodLog",
                "categories": ["ResourcesRaw"],
                "stack_count": 10,
                "is_forbidden": False,
                "position": {"x": 11, "z": 10},
            },
            {
                "def_name": "MealSurvivalPack",
                "categories": ["FoodMeals"],
                "stack_count": 5,
                "is_forbidden": True,
                "position": {"x": 10, "z": 11},
            },
            {
                "def_name": "ChunkGranite",
                "categories": ["StoneChunks"],
                "stack_count": 1,
                "is_forbidden": False,
                "position": {"x": 9, "z": 9},
            },
            {
                "def_name": "WeirdGizmo",
                "categories": ["Artifacts"],
                "stack_count": 1,
                "is_forbidden": False,
                "position": {"x": 8, "z": 8},
            },
        ],
    )
    cache = _cache(_rle([["Soil"] * 20 for _ in range(20)]))
    dossier = collect_map_resources(state, cache)
    assert dossier.plants_polled is False
    assert "steel" in dossier.categories
    steel = dossier.categories["steel"]
    assert steel.forbidden_amount == 50
    assert steel.accessible_amount == 0
    assert steel.band in {ResourceBand.SCARCE, ResourceBand.CRITICAL}
    assert any(c.access == ResourceAccessClass.FORBIDDEN for c in steel.clusters)
    assert "wood" in dossier.categories
    assert dossier.categories["wood"].accessible_amount == 10
    assert "food" in dossier.categories
    assert "WeirdGizmo" in dossier.unknown_thing_def_names
    assert dossier.geothermal_status == "NEEDS_PROBE"
    assert dossier.ore_status == "NEEDS_PROBE"


def test_geothermal_observed_when_steamgeyser_present() -> None:
    state = ColonyState(
        things=[{"def_name": "SteamGeyser", "position": {"x": 5, "z": 5}}],
        buildings=[],
    )
    cache = _cache(_rle([["Soil"] * 8 for _ in range(8)]))
    dossier = collect_map_resources(state, cache)
    assert dossier.geothermal_count == 1
    assert dossier.geothermal_status == "AVAILABLE"


def test_collect_local_map_rooms_and_cache_reuse() -> None:
    clear_topology_cache()
    terrain = _rle([["Soil"] * 10 for _ in range(10)])
    cache = _cache(terrain)
    cache.map_id = 0
    state = ColonyState(
        map_id=0,
        game_tick=42,
        pawns=[{"id": 1, "position": {"x": 5, "y": 0, "z": 5}}],
        rooms=[{"cells_count": 12, "temperature": 21.0, "open_roof_count": 2}],
    )
    a = collect_local_map(state, cache)
    b = collect_local_map(state, cache)
    assert a.fingerprint == b.fingerprint
    assert a.enclosed_rooms and a.enclosed_rooms[0].open_roof_count == 2
    assert a.roof_topology_status == "PARTIAL"
    assert a.colony_origin_x == 5 and a.colony_origin_z == 5


def test_edge_access_labels() -> None:
    clear_topology_cache()
    names = [["Soil"] * 6 for _ in range(6)]
    terrain = _rle(names)
    dossier = analyze_topology(terrain, colony_origin=(3, 3))
    assert set(dossier.edge_access_edges) == {"N", "S", "W", "E"}
