"""Deterministic SceneGraph (ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01 §6). Read-only; no I/O, no RIMAPI.

Built only from live-observed read shapes already in ColonyState:
- /colonists (+ detailed medical_info): colonist position, downed flag
- /map/buildings: id, def, label, position, type (thingClass: Building_Bed, Building_Door, ...)
- /map/rooms: role_label, temperature, touches_map_edge, is_doorway, open_roof_count, contained_beds_ids
  (live: a bed is listed by every room it touches, so bed placement is resolved conservatively)
- /map/zones: label, type, cells_count (no cells)
- /map/creatures/summary: hostile count only (no positions); fire only via alerts (no cells)

Relations that need data RIMAPI does not return today are listed in BLOCKED_RELATIONS and never guessed.
Node ids stay internal; ``relation_lines`` renders roles, categories and small distances only.
"""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from rimplayer.state import ColonyState

SCENE_SCHEMA = "rimplayer.scene_graph.v1"
NEAR_TILES = 6
MAX_KEY_BUILDINGS = 120
MAX_COLONISTS = 30
MAX_SCENE_LINES = 6
MAX_SCENE_LINE_CHARS = 120
FREEZER_MAX_C = 0.0


class NodeKind(StrEnum):
    COLONIST = "colonist"
    HOSTILES = "hostiles"
    ROOM = "room"
    DOOR = "door"
    FREEZER = "freezer"
    BED = "bed"
    PRODUCTION = "production"
    POWER = "power"
    FIRE = "fire"
    STOCKPILE = "stockpile"
    GROWING = "growing"


class EdgeKind(StrEnum):
    NEAR = "NEAR"
    IN_ROOM = "IN_ROOM"
    REACHABLE = "REACHABLE"
    THREATENS = "THREATENS"
    BLOCKS = "BLOCKS"
    SUPPLIES = "SUPPLIES"
    POWER_CONNECTED = "POWER_CONNECTED"


BUILT_RELATIONS: tuple[EdgeKind, ...] = (EdgeKind.NEAR, EdgeKind.IN_ROOM)
BLOCKED_RELATIONS: dict[str, str] = {
    "REACHABLE": "no path/reachability read route; room cell lists are not returned",
    "BLOCKS": "no door open/locked state or path read",
    "SUPPLIES": "zones and rooms return no cell lists; stockpile contents per zone not returned",
    "POWER_CONNECTED": "power/info producer/consumer/store lists were empty live; no power-net id",
    "THREATENS(hostile)": "creatures/summary returns counts only; no hostile positions",
    "THREATENS(fire)": "Fire rows are omitted from /map/things and the Fire! alert returns no cells",
    "IN_ROOM(colonist|building)": "rooms return no cells; only beds are linked (contained_beds_ids)",
}

_POWER_DEFS = frozenset(
    {
        "WoodFiredGenerator",
        "ChemfuelPoweredGenerator",
        "SolarGenerator",
        "WindTurbine",
        "GeothermalGenerator",
        "WatermillGenerator",
        "Battery",
    }
)


_ZONE_KINDS = {"Zone_Stockpile": NodeKind.STOCKPILE, "Zone_Growing": NodeKind.GROWING}


class SceneModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SceneNode(SceneModel):
    key: str  # internal only, never rendered
    kind: NodeKind
    label: str = ""
    x: int | None = None
    z: int | None = None
    attrs: dict[str, Any] = Field(default_factory=dict)


class SceneEdge(SceneModel):
    kind: EdgeKind
    source: str
    target: str
    distance: int | None = None


class SceneGraph(SceneModel):
    schema_id: str = SCENE_SCHEMA
    tick: int
    nodes: list[SceneNode]
    edges: list[SceneEdge]
    blocked: dict[str, str] = Field(default_factory=lambda: dict(BLOCKED_RELATIONS))

    def node(self, key: str) -> SceneNode:
        for row in self.nodes:
            if row.key == key:
                return row
        raise KeyError(key)

    def of_kind(self, kind: NodeKind) -> list[SceneNode]:
        return [n for n in self.nodes if n.kind == kind]

    def edges_of(self, kind: EdgeKind) -> list[SceneEdge]:
        return [e for e in self.edges if e.kind == kind]

    def graph_hash(self) -> str:
        blob = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def relation_lines(self, max_lines: int = MAX_SCENE_LINES) -> list[str]:
        return scene_relation_lines(self, max_lines=max_lines)


def _int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value))
        except ValueError:
            return None
    return None


def _float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def _xz(row: dict[str, Any]) -> tuple[int | None, int | None]:
    pos = row.get("position")
    if isinstance(pos, dict):
        return _int(pos.get("x")), _int(pos.get("z"))
    return _int(row.get("x")), _int(row.get("z"))


def _downed(pawn: dict[str, Any]) -> bool:
    for key in ("medical_info", "colonist_medical_info"):
        holder = pawn.get(key)
        if isinstance(holder, dict) and holder.get("is_downed") is True:
            return True
    return pawn.get("is_downed") is True or pawn.get("downed") is True


def _dead(pawn: dict[str, Any]) -> bool:
    for key in ("medical_info", "colonist_medical_info"):
        holder = pawn.get(key)
        if isinstance(holder, dict) and holder.get("is_dead") is True:
            return True
    return False


def building_kind(row: dict[str, Any]) -> NodeKind | None:
    cls = str(row.get("type") or "")
    def_name = str(row.get("def") or row.get("def_name") or "")
    if cls == "Frame" or def_name.startswith("Frame_") or def_name.startswith("Blueprint_"):
        return None
    if cls == "Building_Bed":
        return NodeKind.BED
    if cls == "Building_Door":
        return NodeKind.DOOR
    if "WorkTable" in cls:
        return NodeKind.PRODUCTION
    if def_name in _POWER_DEFS or "PowerPlant" in cls or cls == "Building_Battery":
        return NodeKind.POWER
    return None


def _room_attrs(room: dict[str, Any]) -> dict[str, Any]:
    open_roof = _int(room.get("open_roof_count"))
    cells = _int(room.get("cells_count"))
    edge = bool(room.get("touches_map_edge"))
    doorway = bool(room.get("is_doorway"))
    return {
        "role": str(room.get("role_label") or "none"),
        "temperature": _float(room.get("temperature")),
        "cells": cells,
        "roofed": open_roof == 0 if open_roof is not None else None,
        "outdoors": edge,
        "doorway": doorway,
        "enclosed": (not edge) and (not doorway) and open_roof == 0,
    }


def build_scene_graph(state: ColonyState) -> SceneGraph:
    nodes: list[SceneNode] = []
    edges: list[SceneEdge] = []

    colonists: list[SceneNode] = []
    for pawn in sorted(state.living(), key=lambda p: _int(p.get("id") or p.get("pawn_id")) or 0)[:MAX_COLONISTS]:
        if _dead(pawn):
            continue
        x, z = _xz(pawn)
        node = SceneNode(
            key=f"colonist:{_int(pawn.get('id') or pawn.get('pawn_id'))}",
            kind=NodeKind.COLONIST,
            label="downed colonist" if _downed(pawn) else "colonist",
            x=x,
            z=z,
            attrs={"downed": _downed(pawn)},
        )
        colonists.append(node)
    nodes.extend(colonists)

    hostile_count = sum(_int(h.get("count")) or 0 for h in state.hostiles if isinstance(h, dict))
    if hostile_count or state.derived.hostile_count:
        nodes.append(
            SceneNode(
                key="hostiles",
                kind=NodeKind.HOSTILES,
                label="hostiles",
                attrs={"count": max(hostile_count, state.derived.hostile_count)},
            )
        )
    if state.derived.fire_emergency or state.fires:
        nodes.append(SceneNode(key="fire", kind=NodeKind.FIRE, label="fire", attrs={}))

    key_buildings: list[SceneNode] = []
    rows = [b for b in state.buildings if isinstance(b, dict)]
    for row in sorted(rows, key=lambda b: _int(b.get("id")) or 0):
        kind = building_kind(row)
        if kind is None:
            continue
        x, z = _xz(row)
        key_buildings.append(
            SceneNode(key=f"b:{_int(row.get('id'))}", kind=kind, label=kind.value, x=x, z=z, attrs={})
        )
        if len(key_buildings) >= MAX_KEY_BUILDINGS:
            break
    nodes.extend(key_buildings)

    rooms: list[SceneNode] = []
    for room in sorted((r for r in state.rooms if isinstance(r, dict)), key=lambda r: _int(r.get("id")) or 0):
        attrs = _room_attrs(room)
        attrs["bed_ids"] = sorted(i for i in (_int(v) for v in room.get("contained_beds_ids") or []) if i is not None)
        room_key = f"room:{_int(room.get('id'))}"
        rooms.append(SceneNode(key=room_key, kind=NodeKind.ROOM, label=attrs["role"], attrs=attrs))
        temp = attrs["temperature"]
        if attrs["enclosed"] and temp is not None and temp <= FREEZER_MAX_C:
            nodes.append(
                SceneNode(key=f"freezer:{_int(room.get('id'))}", kind=NodeKind.FREEZER, label="freezer", attrs=attrs)
            )
    nodes.extend(rooms)

    for zone in sorted((z for z in state.zones if isinstance(z, dict)), key=lambda z: _int(z.get("id")) or 0):
        ztype = str(zone.get("type") or "")
        kind = _ZONE_KINDS.get(ztype)
        if kind is None:
            continue
        nodes.append(
            SceneNode(
                key=f"zone:{_int(zone.get('id'))}",
                kind=kind,
                label=kind.value,
                attrs={"cells": _int(zone.get("cells_count"))},
            )
        )

    # IN_ROOM(bed): a bed listed only by doorway/outdoor rooms is unenclosed; listed by an enclosed room → inside it.
    beds = {n.key: n for n in key_buildings if n.kind == NodeKind.BED}
    for bed_key in sorted(beds):
        bed_id = _int(bed_key.split(":", 1)[1])
        hosts = [r for r in rooms if bed_id in r.attrs["bed_ids"]]
        enclosed = [r for r in hosts if r.attrs["enclosed"]]
        target = enclosed[0] if len(enclosed) == 1 else None
        if target is None:
            non_doorway = [r for r in hosts if not r.attrs["doorway"]]
            target = non_doorway[0] if len(non_doorway) == 1 else None
        if target is not None:
            edges.append(SceneEdge(kind=EdgeKind.IN_ROOM, source=bed_key, target=target.key))

    # NEAR: colonist → key building / other colonist within NEAR_TILES (Chebyshev), nearest first.
    positioned = [n for n in key_buildings if n.x is not None and n.z is not None]
    for colonist in colonists:
        if colonist.x is None or colonist.z is None:
            continue
        for other in [*positioned, *colonists]:
            if other.key == colonist.key or other.x is None or other.z is None:
                continue
            if other.kind == NodeKind.COLONIST and other.key < colonist.key:
                continue
            distance = max(abs(other.x - colonist.x), abs(other.z - colonist.z))
            if distance <= NEAR_TILES:
                edges.append(SceneEdge(kind=EdgeKind.NEAR, source=colonist.key, target=other.key, distance=distance))

    edges.sort(key=lambda e: (e.kind.value, e.source, e.distance if e.distance is not None else -1, e.target))
    return SceneGraph(tick=int(state.game_tick), nodes=nodes, edges=edges)


def _clip(line: str) -> str:
    return line if len(line) <= MAX_SCENE_LINE_CHARS else line[: MAX_SCENE_LINE_CHARS - 1] + "~"


def scene_relation_lines(graph: SceneGraph, *, max_lines: int = MAX_SCENE_LINES) -> list[str]:
    """Semantic relation text, safety-first order. No ids, coordinates or DefNames."""
    lines: list[str] = []
    by_key = {n.key: n for n in graph.nodes}
    rooms = {n.key: n for n in graph.of_kind(NodeKind.ROOM)}

    hostiles = graph.of_kind(NodeKind.HOSTILES)
    if hostiles:
        lines.append(f"SCENE hostiles {hostiles[0].attrs.get('count', 0)} on map (positions not observed)")
    if graph.of_kind(NodeKind.FIRE):
        lines.append("SCENE fire on map (location not observed)")

    near = graph.edges_of(EdgeKind.NEAR)
    for colonist in graph.of_kind(NodeKind.COLONIST):
        if not colonist.attrs.get("downed"):
            continue
        near_beds = [e for e in near if e.source == colonist.key and by_key[e.target].kind == NodeKind.BED]
        if near_beds:
            lines.append(f"SCENE downed colonist NEAR bed ({near_beds[0].distance} tiles)")
        else:
            lines.append(f"SCENE downed colonist, no bed within {NEAR_TILES} tiles")

    beds = graph.of_kind(NodeKind.BED)
    if beds:
        placed = {e.source: rooms[e.target] for e in graph.edges_of(EdgeKind.IN_ROOM)}
        inside = sum(1 for b in beds if b.key in placed and bool(placed[b.key].attrs.get("enclosed")))
        lines.append(f"SCENE beds {len(beds)}: {inside} in enclosed roofed rooms, {len(beds) - inside} not")
    colonists = graph.of_kind(NodeKind.COLONIST)
    if colonists and not beds:
        lines.append("SCENE no beds observed")

    enclosed = [r for r in rooms.values() if r.attrs.get("enclosed")]
    freezers = graph.of_kind(NodeKind.FREEZER)
    if freezers:
        temp = freezers[0].attrs.get("temperature")
        lines.append(f"SCENE freezer present ({len(freezers)} cold enclosed room, {temp:.0f}C)")
    elif rooms:
        lines.append(f"SCENE no freezer; enclosed roofed rooms {len(enclosed)}")

    working = [
        c
        for c in colonists
        if any(e.source == c.key and by_key[e.target].kind == NodeKind.PRODUCTION for e in near)
    ]
    if graph.of_kind(NodeKind.PRODUCTION):
        benches = len(graph.of_kind(NodeKind.PRODUCTION))
        lines.append(f"SCENE production benches {benches}; colonists near one {len(working)}")
    power = graph.of_kind(NodeKind.POWER)
    if power:
        lines.append(f"SCENE power buildings {len(power)} (grid links not observed)")
    stock = graph.of_kind(NodeKind.STOCKPILE)
    if stock:
        cells = sum(int(n.attrs.get("cells") or 0) for n in stock)
        lines.append(f"SCENE stockpiles {len(stock)} ({cells} cells)")
    return [_clip(line) for line in lines[:max_lines]]
