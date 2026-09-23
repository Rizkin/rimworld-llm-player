"""Collect MAP_RESOURCES dossier from ColonyState + WorldCache (no RIMAPI I/O)."""

from __future__ import annotations

from collections.abc import Sequence

from rimplayer.farm import growable_cells
from rimplayer.intelligence.analyzers.resources import analyze_resources
from rimplayer.intelligence.analyzers.topology import analyze_topology
from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.local_map import BaseSiteCandidate
from rimplayer.intelligence.models.resources import ResourceDossier
from rimplayer.state import ColonyState
from rimplayer.world_cache import WorldCache


def collect_map_resources(
    state: ColonyState,
    cache: WorldCache,
    *,
    observation_tick: int | None = None,
    local_map_fertile_cells: int | None = None,
) -> ResourceDossier:
    """Build ResourceDossier from observed things/resources/ore/farms."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    origin = _origin(state, cache)

    fertile = local_map_fertile_cells
    if fertile is None and cache.terrain is not None:
        # Reuse growable derivation when terrain is present (no plants poll).
        fertile = len(growable_cells(cache))

    dossier = analyze_resources(
        things=state.things,
        resources=state.resources if isinstance(state.resources, dict) else {},
        ore=cache.ore,
        buildings=state.buildings,
        farms=state.farms if isinstance(state.farms, dict) else None,
        fertile_cell_count=fertile,
        colony_origin=origin,
        map_id=state.map_id if state.map_id is not None else cache.map_id,
        observation_tick=tick,
    )

    # Overlay resource proximity onto topology base candidates when both available.
    if dossier.categories and cache.terrain is not None:
        topo = analyze_topology(
            cache.terrain,
            map_id=state.map_id if state.map_id is not None else cache.map_id,
            defs=cache.defs,
            mountains=cache.mountains,
            water=cache.water,
            fertility=cache.fertility,
            colony_origin=origin,
            observation_tick=tick,
            use_cache=True,
        )
        _annotate_resource_near_candidates(dossier, topo.base_candidates)

    if fertile is not None and dossier.fertile_farmland_provenance == FieldProvenance.UNKNOWN:
        dossier.fertile_farmland_cells = fertile
        dossier.fertile_farmland_provenance = FieldProvenance.DERIVED
    return dossier


def _origin(state: ColonyState, cache: WorldCache) -> tuple[int, int] | None:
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
    dims = cache.dimensions or {}
    w = int(dims.get("width") or 0)
    h = int(dims.get("height") or 0)
    if w > 0 and h > 0:
        return w // 2, h // 2
    return None


def _annotate_resource_near_candidates(
    dossier: ResourceDossier,
    candidates: Sequence[BaseSiteCandidate],
) -> None:
    """Attach a short note when resource clusters sit near known base candidate centroids."""
    if not candidates:
        return
    centroids: list[tuple[str, int, int]] = []
    for cand in candidates:
        if (
            isinstance(cand.candidate_id, str)
            and isinstance(cand.centroid_x, int)
            and isinstance(cand.centroid_z, int)
        ):
            centroids.append((cand.candidate_id, cand.centroid_x, cand.centroid_z))
    if not centroids:
        return
    for summary in dossier.categories.values():
        for cluster in summary.clusters:
            cx = cluster.centroid_x
            cz = cluster.centroid_z
            if cx is None or cz is None:
                continue
            nearest = min(centroids, key=lambda c: abs(c[1] - cx) + abs(c[2] - cz))
            dist = abs(nearest[1] - cx) + abs(nearest[2] - cz)
            if dist <= 24:
                cluster.notes.append(f"near_candidate={nearest[0]} haul≈{dist}")