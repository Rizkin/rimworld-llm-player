"""Collect LOCAL_MAP dossier from WorldCache + ColonyState (no RIMAPI I/O)."""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.analyzers.topology import analyze_topology
from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.local_map import EnclosedRoomSummary, LocalMapDossier
from rimplayer.state import ColonyState
from rimplayer.world_cache import WorldCache


def collect_local_map(
    state: ColonyState,
    cache: WorldCache,
    *,
    observation_tick: int | None = None,
    use_cache: bool = True,
) -> LocalMapDossier:
    """Build LocalMapDossier from already-fetched static/strategic reads."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    origin = _colony_origin(state, cache)
    dossier = analyze_topology(
        cache.terrain,
        map_id=state.map_id if state.map_id is not None else cache.map_id,
        defs=cache.defs,
        mountains=cache.mountains,
        water=cache.water,
        fertility=cache.fertility,
        colony_origin=origin,
        observation_tick=tick,
        use_cache=use_cache,
    )
    dossier.enclosed_rooms = _rooms_from_state(state.rooms)
    if dossier.enclosed_rooms:
        dossier.notes.append(f"enclosed_rooms_observed={len(dossier.enclosed_rooms)}")
    else:
        dossier.notes.append("enclosed_rooms empty or not polled")
    # Roof: only open_roof_count on rooms — never invent per-cell roof.
    if any(r.open_roof_count is not None for r in dossier.enclosed_rooms):
        dossier.roof_topology_status = "PARTIAL"
        dossier.roof_topology_note = (
            "rooms[].open_roof_count observed; per-cell roof / fog-grid UNKNOWN"
        )
    return dossier


def _colony_origin(state: ColonyState, cache: WorldCache) -> tuple[int, int] | None:
    dims = cache.dimensions or {}
    width = int(dims.get("width") or 0)
    height = int(dims.get("height") or 0)
    pawns = state.living() if hasattr(state, "living") else []
    xs: list[int] = []
    zs: list[int] = []
    for pawn in pawns:
        if not isinstance(pawn, dict):
            continue
        pos = pawn.get("position") or {}
        if not isinstance(pos, dict):
            continue
        try:
            xs.append(int(pos["x"]))
            zs.append(int(pos["z"]))
        except (KeyError, TypeError, ValueError):
            continue
    if xs and zs:
        return sum(xs) // len(xs), sum(zs) // len(zs)
    if width > 0 and height > 0:
        return width // 2, height // 2
    return None


def _rooms_from_state(rooms: list[dict[str, Any]] | Any) -> list[EnclosedRoomSummary]:
    if not isinstance(rooms, list):
        return []
    out: list[EnclosedRoomSummary] = []
    for idx, row in enumerate(rooms):
        if not isinstance(row, dict):
            continue
        cells = row.get("cells_count")
        temp = row.get("temperature")
        open_roof = row.get("open_roof_count")
        try:
            cells_i = int(cells) if cells is not None else None
        except (TypeError, ValueError):
            cells_i = None
        try:
            temp_f = float(temp) if temp is not None else None
        except (TypeError, ValueError):
            temp_f = None
        try:
            roof_i = int(open_roof) if open_roof is not None else None
        except (TypeError, ValueError):
            roof_i = None
        out.append(
            EnclosedRoomSummary(
                room_index=idx,
                cells_count=cells_i,
                temperature=temp_f,
                open_roof_count=roof_i,
                provenance=FieldProvenance.OBSERVED,
            )
        )
    return out
