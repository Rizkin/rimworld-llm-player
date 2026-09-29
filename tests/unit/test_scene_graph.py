from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.observer import flatten_colonist_rows, hostiles_from_creatures
from rimplayer.scene import (
    BLOCKED_RELATIONS,
    BUILT_RELATIONS,
    EdgeKind,
    NodeKind,
    build_scene_graph,
)
from rimplayer.scene.graph import MAX_SCENE_LINE_CHARS, MAX_SCENE_LINES, building_kind
from rimplayer.state import ColonyState

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "scene_probe_v1.json"


def _probe() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data


def _state(data: dict[str, Any] | None = None) -> ColonyState:
    data = data or _probe()
    state = ColonyState(game_tick=int(data["game_state"]["game_tick"]))
    state.pawns = flatten_colonist_rows(data["colonists"])
    state.buildings = list(data["buildings"])
    state.rooms = list(data["rooms"]["rooms"])
    state.zones = list(data["zones"]["zones"])
    state.hostiles = hostiles_from_creatures(data["creatures"])
    state.power = dict(data["power"])
    return state


def test_live_fixture_nodes_from_observed_shapes() -> None:
    graph = build_scene_graph(_state())
    kinds = {kind: len(graph.of_kind(kind)) for kind in NodeKind}
    assert kinds[NodeKind.COLONIST] == 2
    assert kinds[NodeKind.BED] == 3
    assert kinds[NodeKind.DOOR] == 1
    assert kinds[NodeKind.ROOM] == len(_probe()["rooms"]["rooms"])
    assert kinds[NodeKind.STOCKPILE] == 1
    assert kinds[NodeKind.GROWING] == 1
    # Live probe: no hostiles, no power buildings, no work tables, no cold enclosed room.
    assert kinds[NodeKind.HOSTILES] == 0
    assert kinds[NodeKind.POWER] == 0
    assert kinds[NodeKind.PRODUCTION] == 0
    assert kinds[NodeKind.FREEZER] == 0


def test_live_fixture_beds_are_not_enclosed() -> None:
    graph = build_scene_graph(_state())
    rooms = {n.key: n for n in graph.of_kind(NodeKind.ROOM)}
    placed = {e.source: rooms[e.target] for e in graph.edges_of(EdgeKind.IN_ROOM)}
    assert all(not room.attrs["enclosed"] for room in placed.values())
    lines = graph.relation_lines()
    assert "SCENE beds 3: 0 in enclosed roofed rooms, 3 not" in lines
    assert any(line.startswith("SCENE no freezer; enclosed roofed rooms 1") for line in lines)


def test_near_edges_use_positions_and_are_bounded() -> None:
    graph = build_scene_graph(_state())
    for edge in graph.edges_of(EdgeKind.NEAR):
        assert edge.distance is not None and 0 <= edge.distance <= 6
        assert graph.node(edge.source).kind == NodeKind.COLONIST


def test_only_built_relations_emitted_rest_blocked() -> None:
    graph = build_scene_graph(_state())
    assert {e.kind for e in graph.edges} <= set(BUILT_RELATIONS)
    for name in ("REACHABLE", "BLOCKS", "SUPPLIES", "POWER_CONNECTED", "THREATENS(hostile)", "THREATENS(fire)"):
        assert name in graph.blocked and graph.blocked[name] == BLOCKED_RELATIONS[name]


def test_deterministic_under_input_order() -> None:
    base = build_scene_graph(_state())
    for seed in range(5):
        data = _probe()
        rng = random.Random(seed)
        rng.shuffle(data["buildings"])
        rng.shuffle(data["rooms"]["rooms"])
        rng.shuffle(data["colonists"])
        other = build_scene_graph(_state(data))
        assert other.graph_hash() == base.graph_hash()
        assert other.relation_lines() == base.relation_lines()


def test_relation_lines_are_semantic_and_bounded() -> None:
    data = _probe()
    data["creatures"]["enemies_count"] = 4
    state = _state(data)
    state.derived.fire_emergency = True
    downed = state.pawns[0]
    downed["medical_info"] = {"is_downed": True}
    bed = next(b for b in state.buildings if b.get("type") == "Building_Bed")
    downed["position"] = {"x": bed["position"]["x"] + 1, "y": 0, "z": bed["position"]["z"]}
    lines = build_scene_graph(state).relation_lines()
    assert lines[0] == "SCENE hostiles 4 on map (positions not observed)"
    assert lines[1] == "SCENE fire on map (location not observed)"
    assert lines[2].startswith("SCENE downed colonist NEAR bed (")
    assert len(lines) <= MAX_SCENE_LINES
    names = {str(p.get("name")) for p in state.pawns}
    defs = {str(b.get("def")) for b in state.buildings}
    for line in lines:
        assert len(line) <= MAX_SCENE_LINE_CHARS
        assert not re.search(r"\d{3,}", line), line
        assert "/api/" not in line
        assert not any(name and name in line for name in names)
        assert not any(d and d in line for d in defs if len(d) > 3)


def test_freezer_power_production_classification() -> None:
    state = _state()
    state.rooms.append(
        {
            "id": 99,
            "role_label": "room",
            "temperature": -6.0,
            "cells_count": 30,
            "touches_map_edge": False,
            "is_doorway": False,
            "open_roof_count": 0,
            "contained_beds_ids": [],
        }
    )
    pos = state.pawns[1]["position"]
    state.buildings.extend(
        [
            {"id": 9001, "def": "WoodFiredGenerator", "type": "Building", "position": pos},
            {"id": 9002, "def": "TableButcher", "type": "Building_WorkTable", "position": pos},
        ]
    )
    graph = build_scene_graph(state)
    assert len(graph.of_kind(NodeKind.FREEZER)) == 1
    assert len(graph.of_kind(NodeKind.POWER)) == 1
    assert len(graph.of_kind(NodeKind.PRODUCTION)) == 1
    lines = graph.relation_lines(max_lines=12)
    assert "SCENE freezer present (1 cold enclosed room, -6C)" in lines
    assert any(line.startswith("SCENE production benches 1; colonists near one ") for line in lines)
    assert "SCENE power buildings 1 (grid links not observed)" in lines


def test_building_kind_ignores_frames_and_walls() -> None:
    assert building_kind({"type": "Frame", "def": "Frame_Wall"}) is None
    assert building_kind({"type": "Building", "def": "Wall"}) is None
    assert building_kind({"type": "Building_Bed", "def": "Bed"}) == NodeKind.BED


def test_empty_state_is_empty() -> None:
    graph = build_scene_graph(ColonyState())
    assert graph.nodes == [] and graph.edges == []
    assert graph.relation_lines() == []


def test_scene_flag_default_off() -> None:
    assert Settings().scene_graph_enabled is False
