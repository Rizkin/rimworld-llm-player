"""LOCAL_MAP topology derivation from verified terrain payloads.

Never polls /map/plants. Never calls zone_validate. Compact regions only.
Does not claim exact raid-path prediction (C017).
"""

from __future__ import annotations

import hashlib
from collections import deque
from typing import Any

from rimplayer.farm import (
    _blocking_terrain,
    decode_terrain_grid,
    terrain_fertility_lookup,
)
from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.local_map import (
    BaseSiteCandidate,
    LocalMapDossier,
    MapRegionSummary,
    RegionBounds,
    RegionKind,
)

# Cache static analysis by map fingerprint (C023–C024).
_TOPOLOGY_CACHE: dict[str, LocalMapDossier] = {}

_MIN_BASE_CELLS = 16
_MAX_BASE_CANDIDATES = 6
_MAX_REGIONS_PER_KIND = 12
_CHOKE_BRIDGE_MIN = 8


def map_fingerprint(terrain: object, *, map_id: int | None = None) -> str | None:
    """Stable identity for STATIC_PER_MAP invalidation."""
    if not isinstance(terrain, dict):
        return None
    width = int(terrain.get("width") or terrain.get("map_width") or 0)
    height = int(terrain.get("height") or terrain.get("map_height") or 0)
    palette = terrain.get("palette")
    grid = terrain.get("grid")
    if width <= 0 or height <= 0:
        return None
    payload = (
        f"{map_id}|{width}|{height}|"
        f"{palette!r}|{grid!r}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def clear_topology_cache() -> None:
    _TOPOLOGY_CACHE.clear()


def planner_candidate_views(dossier: LocalMapDossier) -> list[dict[str, Any]]:
    """Planner-safe view: candidate IDs + descriptions, no cell dumps (C021)."""
    views: list[dict[str, Any]] = []
    for cand in dossier.base_candidates:
        views.append(
            {
                "candidate_id": cand.candidate_id,
                "bounds": cand.bounds.model_dump(),
                "reasons": list(cand.reasons),
                "risks": list(cand.risks),
                "buildable_score": cand.buildable_score,
                "fertility_score": cand.fertility_score,
                "defense_score": cand.defense_score,
                "haul_score": cand.haul_score,
            }
        )
    return views


def analyze_topology(
    terrain: object,
    *,
    map_id: int | None = None,
    defs: object = None,
    mountains: object = None,
    water: object = None,
    fertility: object = None,
    colony_origin: tuple[int, int] | None = None,
    observation_tick: int | None = None,
    use_cache: bool = True,
) -> LocalMapDossier:
    """Derive compact regions and base-site candidates from terrain."""
    fp = map_fingerprint(terrain, map_id=map_id)
    cache_key = None
    if use_cache and fp is not None and colony_origin is not None:
        cache_key = f"{fp}|{colony_origin[0]}|{colony_origin[1]}|{observation_tick}"
        cached = _TOPOLOGY_CACHE.get(cache_key)
        if cached is not None:
            return cached.model_copy(deep=True)

    dossier = LocalMapDossier(
        map_id=map_id,
        fingerprint=fp,
        observation_tick=observation_tick,
    )
    if not isinstance(terrain, dict):
        dossier.degraded = True
        dossier.notes.append("terrain payload missing — LOCAL_MAP UNKNOWN")
        return dossier

    width = int(terrain.get("width") or terrain.get("map_width") or 0)
    height = int(terrain.get("height") or terrain.get("map_height") or 0)
    if width <= 0 or height <= 0:
        dossier.degraded = True
        dossier.notes.append("terrain dimensions missing")
        return dossier

    dossier.width = width
    dossier.height = height
    dossier.dimensions_provenance = FieldProvenance.OBSERVED
    dossier.terrain_provenance = FieldProvenance.OBSERVED

    grid = decode_terrain_grid(terrain)
    if not grid:
        dossier.degraded = True
        dossier.notes.append("terrain RLE grid could not be decoded")
        return dossier

    fert_lookup = terrain_fertility_lookup(defs)
    mountain_grid = _optional_bool_grid(mountains, width, height)
    water_grid = _optional_bool_grid(water, width, height)
    fertility_grid = _optional_float_grid(fertility, width, height)

    walkable = [[False] * width for _ in range(height)]
    buildable = [[False] * width for _ in range(height)]
    is_water = [[False] * width for _ in range(height)]
    is_mountain = [[False] * width for _ in range(height)]
    is_fertile = [[False] * width for _ in range(height)]
    fert_values: list[list[float | None]] = [[None] * width for _ in range(height)]

    mountain_from_payload = mountain_grid is not None
    water_from_payload = water_grid is not None
    walk_count = water_count = mountain_count = fertile_count = 0

    for z in range(height):
        for x in range(width):
            name = str(grid[z][x] if z < len(grid) and x < len(grid[z]) else "")
            token = name.strip().lower()
            blocked = _blocking_terrain(name)
            water_cell = False
            if water_grid is not None:
                water_cell = bool(water_grid[z][x])
            elif "water" in token or token == "marsh":
                water_cell = True
            mountain_cell = False
            if mountain_grid is not None:
                mountain_cell = bool(mountain_grid[z][x])
            elif _mountain_token(token):
                mountain_cell = True

            is_water[z][x] = water_cell
            is_mountain[z][x] = mountain_cell
            can_walk = (not blocked) and (not mountain_cell) and (not water_cell)
            walkable[z][x] = can_walk
            # Coarse buildable ≈ walkable; roof/support UNKNOWN (matrix PARTIAL).
            buildable[z][x] = can_walk

            fert: float | None = None
            if fertility_grid is not None:
                fert = fertility_grid[z][x]
            elif name and name in fert_lookup:
                fert = fert_lookup[name]
            elif token == "soilrich":
                fert = 1.4
            elif token == "soil":
                fert = 1.0
            fert_values[z][x] = fert
            fertile = fert is not None and fert >= 0.7 and can_walk
            is_fertile[z][x] = fertile

            if can_walk:
                walk_count += 1
            if water_cell:
                water_count += 1
            if mountain_cell:
                mountain_count += 1
            if fertile:
                fertile_count += 1

    dossier.walkable_cell_count = walk_count
    dossier.water_cell_count = water_count
    dossier.mountain_cell_count = mountain_count
    dossier.fertile_cell_count = fertile_count
    dossier.mountain_status = "AVAILABLE" if mountain_from_payload or mountain_count else "PARTIAL"
    if not mountain_from_payload and mountain_count == 0:
        dossier.notes.append("mountain masses UNKNOWN/empty — no rock payload and no rock tokens")
    if not water_from_payload:
        dossier.notes.append("water derived from palette tokens (water/marsh)")

    ox, oz = colony_origin if colony_origin is not None else (width // 2, height // 2)
    ox = max(0, min(width - 1, ox))
    oz = max(0, min(height - 1, oz))
    dossier.colony_origin_x = ox
    dossier.colony_origin_z = oz

    regions: list[MapRegionSummary] = []
    regions.extend(
        _connected_regions(walkable, RegionKind.WALKABLE, "walk", _MAX_REGIONS_PER_KIND)
    )
    regions.extend(
        _connected_regions(buildable, RegionKind.BUILDABLE, "build", _MAX_REGIONS_PER_KIND)
    )
    regions.extend(
        _connected_regions(is_fertile, RegionKind.FERTILITY, "fert", _MAX_REGIONS_PER_KIND)
    )
    regions.extend(
        _connected_regions(is_mountain, RegionKind.MOUNTAIN, "mtn", _MAX_REGIONS_PER_KIND)
    )
    regions.extend(
        _connected_regions(is_water, RegionKind.WATER, "water", _MAX_REGIONS_PER_KIND)
    )

    edge_regions, edge_labels = _edge_access_regions(walkable, width, height)
    regions.extend(edge_regions)
    dossier.edge_access_edges = edge_labels

    choke_mask = _chokepoint_mask(walkable, width, height)
    choke_regions = _connected_regions(choke_mask, RegionKind.CHOKE, "choke", _MAX_REGIONS_PER_KIND)
    regions.extend(choke_regions)
    dossier.chokepoint_count = len(choke_regions)

    approach_regions = _approach_corridors(walkable, width, height, ox, oz, edge_labels)
    regions.extend(approach_regions)
    dossier.approach_count = len(approach_regions)
    dossier.notes.append(
        "Approach corridors are broad edge→colony approximations — not exact raid paths (C017)."
    )

    dossier.regions = regions
    dossier.base_candidates = _base_site_candidates(
        buildable,
        is_fertile,
        fert_values,
        choke_mask,
        width,
        height,
        ox,
        oz,
    )

    if cache_key is not None:
        _TOPOLOGY_CACHE[cache_key] = dossier.model_copy(deep=True)
    return dossier


def _mountain_token(token: str) -> bool:
    if not token or token == "gravel":
        return False
    return "rock" in token or "mountain" in token or token.startswith("rough")


def _optional_bool_grid(payload: object, width: int, height: int) -> list[list[bool]] | None:
    if payload is None:
        return None
    if isinstance(payload, list) and payload and isinstance(payload[0], list):
        out = [[False] * width for _ in range(height)]
        for z in range(min(height, len(payload))):
            row = payload[z]
            if not isinstance(row, list):
                continue
            for x in range(min(width, len(row))):
                out[z][x] = bool(row[x])
        return out
    if isinstance(payload, list) and len(payload) == width * height:
        out = [[False] * width for _ in range(height)]
        for i, val in enumerate(payload):
            out[i // width][i % width] = bool(val)
        return out
    return None


def _optional_float_grid(payload: object, width: int, height: int) -> list[list[float | None]] | None:
    if payload is None:
        return None
    if isinstance(payload, list) and payload and isinstance(payload[0], list):
        out: list[list[float | None]] = [[None] * width for _ in range(height)]
        for z in range(min(height, len(payload))):
            row = payload[z]
            if not isinstance(row, list):
                continue
            for x in range(min(width, len(row))):
                try:
                    out[z][x] = float(row[x])
                except (TypeError, ValueError):
                    out[z][x] = None
        return out
    if isinstance(payload, list) and len(payload) == width * height:
        out = [[None] * width for _ in range(height)]
        for i, val in enumerate(payload):
            try:
                out[i // width][i % width] = float(val)
            except (TypeError, ValueError):
                out[i // width][i % width] = None
        return out
    if isinstance(payload, dict):
        # Sparse or keyed — not a full grid; leave None to use def lookup.
        return None
    return None


def _connected_regions(
    mask: list[list[bool]],
    kind: RegionKind,
    prefix: str,
    limit: int,
) -> list[MapRegionSummary]:
    height = len(mask)
    width = len(mask[0]) if height else 0
    seen = [[False] * width for _ in range(height)]
    components: list[tuple[int, RegionBounds, list[tuple[int, int]]]] = []

    for z in range(height):
        for x in range(width):
            if not mask[z][x] or seen[z][x]:
                continue
            cells: list[tuple[int, int]] = []
            q: deque[tuple[int, int]] = deque([(x, z)])
            seen[z][x] = True
            min_x = max_x = x
            min_z = max_z = z
            while q:
                cx, cz = q.popleft()
                cells.append((cx, cz))
                min_x = min(min_x, cx)
                max_x = max(max_x, cx)
                min_z = min(min_z, cz)
                max_z = max(max_z, cz)
                for nx, nz in ((cx - 1, cz), (cx + 1, cz), (cx, cz - 1), (cx, cz + 1)):
                    if nx < 0 or nz < 0 or nx >= width or nz >= height:
                        continue
                    if seen[nz][nx] or not mask[nz][nx]:
                        continue
                    seen[nz][nx] = True
                    q.append((nx, nz))
            bounds = RegionBounds(
                min_x=min_x,
                min_z=min_z,
                max_x=max_x,
                max_z=max_z,
                cell_count=len(cells),
            )
            components.append((len(cells), bounds, cells))

    components.sort(key=lambda item: (-item[0], item[1].min_z, item[1].min_x))
    out: list[MapRegionSummary] = []
    for idx, (count, bounds, _cells) in enumerate(components[:limit]):
        out.append(
            MapRegionSummary(
                region_id=f"{prefix}_{idx:03d}",
                kind=kind,
                bounds=bounds,
                score=float(count),
                notes=[f"cells={count}"],
                provenance=FieldProvenance.DERIVED,
            )
        )
    return out


def _edge_access_regions(
    walkable: list[list[bool]],
    width: int,
    height: int,
) -> tuple[list[MapRegionSummary], list[str]]:
    edges: dict[str, list[tuple[int, int]]] = {"N": [], "S": [], "W": [], "E": []}
    for x in range(width):
        if walkable[0][x]:
            edges["N"].append((x, 0))
        if walkable[height - 1][x]:
            edges["S"].append((x, height - 1))
    for z in range(height):
        if walkable[z][0]:
            edges["W"].append((0, z))
        if walkable[z][width - 1]:
            edges["E"].append((width - 1, z))

    regions: list[MapRegionSummary] = []
    labels: list[str] = []
    for edge in ("N", "S", "W", "E"):
        cells = edges[edge]
        if not cells:
            continue
        xs = [c[0] for c in cells]
        zs = [c[1] for c in cells]
        labels.append(edge)
        regions.append(
            MapRegionSummary(
                region_id=f"edge_{edge}",
                kind=RegionKind.EDGE_ACCESS,
                bounds=RegionBounds(
                    min_x=min(xs),
                    min_z=min(zs),
                    max_x=max(xs),
                    max_z=max(zs),
                    cell_count=len(cells),
                ),
                score=float(len(cells)),
                notes=[f"edge={edge}", "caravan entry cells not separately exposed"],
                provenance=FieldProvenance.DERIVED,
            )
        )
    return regions, labels


def _chokepoint_mask(
    walkable: list[list[bool]],
    width: int,
    height: int,
) -> list[list[bool]]:
    """Narrow walkable bridges — candidates only, not raid prediction."""
    mask = [[False] * width for _ in range(height)]
    for z in range(height):
        for x in range(width):
            if not walkable[z][x]:
                continue
            neighbors = 0
            for nx, nz in ((x - 1, z), (x + 1, z), (x, z - 1), (x, z + 1)):
                if 0 <= nx < width and 0 <= nz < height and walkable[nz][nx]:
                    neighbors += 1
            if neighbors == 0 or neighbors > 2:
                continue
            # Require that removing this cell would split local connectivity
            # into two sides with enough walkable mass nearby.
            if _is_local_bridge(walkable, width, height, x, z):
                mask[z][x] = True
    return mask


def _is_local_bridge(
    walkable: list[list[bool]],
    width: int,
    height: int,
    x: int,
    z: int,
) -> bool:
    nbrs = [
        (nx, nz)
        for nx, nz in ((x - 1, z), (x + 1, z), (x, z - 1), (x, z + 1))
        if 0 <= nx < width and 0 <= nz < height and walkable[nz][nx]
    ]
    if len(nbrs) < 2:
        return False
    # BFS from first neighbor without using (x,z); see if second is unreachable.
    start = nbrs[0]
    targets = set(nbrs[1:])
    seen = {(x, z), start}
    q: deque[tuple[int, int]] = deque([start])
    reached = 0
    while q and targets:
        cx, cz = q.popleft()
        reached += 1
        if reached > 64:
            break
        for nx, nz in ((cx - 1, cz), (cx + 1, cz), (cx, cz - 1), (cx, cz + 1)):
            if nx < 0 or nz < 0 or nx >= width or nz >= height:
                continue
            if (nx, nz) in seen or not walkable[nz][nx]:
                continue
            if (nx, nz) in targets:
                targets.discard((nx, nz))
            seen.add((nx, nz))
            q.append((nx, nz))
    return bool(targets)


def _approach_corridors(
    walkable: list[list[bool]],
    width: int,
    height: int,
    ox: int,
    oz: int,
    edge_labels: list[str],
) -> list[MapRegionSummary]:
    """Broad approach corridors from each accessible edge toward colony origin."""
    regions: list[MapRegionSummary] = []
    edge_seeds: dict[str, list[tuple[int, int]]] = {
        "N": [(x, 0) for x in range(width) if walkable[0][x]],
        "S": [(x, height - 1) for x in range(width) if walkable[height - 1][x]],
        "W": [(0, z) for z in range(height) if walkable[z][0]],
        "E": [(width - 1, z) for z in range(height) if walkable[z][width - 1]],
    }
    for edge in edge_labels:
        seeds = edge_seeds.get(edge) or []
        if not seeds:
            continue
        # Sample up to 3 evenly spaced edge seeds; flood a bounded band toward origin.
        step = max(len(seeds) // 3, 1)
        sampled = seeds[::step][:3]
        band: set[tuple[int, int]] = set()
        for sx, sz in sampled:
            path = _greedy_toward(walkable, width, height, sx, sz, ox, oz, limit=max(width, height))
            band.update(path)
        if len(band) < _CHOKE_BRIDGE_MIN:
            continue
        xs = [p[0] for p in band]
        zs = [p[1] for p in band]
        regions.append(
            MapRegionSummary(
                region_id=f"approach_{edge}",
                kind=RegionKind.APPROACH,
                bounds=RegionBounds(
                    min_x=min(xs),
                    min_z=min(zs),
                    max_x=max(xs),
                    max_z=max(zs),
                    cell_count=len(band),
                ),
                score=float(len(band)),
                notes=[f"from_edge={edge}", "broad_corridor_not_raid_path"],
                provenance=FieldProvenance.DERIVED,
            )
        )
    regions.sort(key=lambda r: r.region_id)
    return regions


def _greedy_toward(
    walkable: list[list[bool]],
    width: int,
    height: int,
    sx: int,
    sz: int,
    tx: int,
    tz: int,
    *,
    limit: int,
) -> list[tuple[int, int]]:
    path: list[tuple[int, int]] = []
    x, z = sx, sz
    seen: set[tuple[int, int]] = set()
    for _ in range(limit):
        if (x, z) in seen:
            break
        seen.add((x, z))
        path.append((x, z))
        if x == tx and z == tz:
            break
        candidates = [
            (nx, nz)
            for nx, nz in ((x - 1, z), (x + 1, z), (x, z - 1), (x, z + 1))
            if 0 <= nx < width and 0 <= nz < height and walkable[nz][nx]
        ]
        if not candidates:
            break
        candidates.sort(
            key=lambda p: (abs(p[0] - tx) + abs(p[1] - tz), p[1], p[0])
        )
        x, z = candidates[0]
    return path


def _base_site_candidates(
    buildable: list[list[bool]],
    is_fertile: list[list[bool]],
    fert_values: list[list[float | None]],
    choke_mask: list[list[bool]],
    width: int,
    height: int,
    ox: int,
    oz: int,
) -> list[BaseSiteCandidate]:
    height_n = len(buildable)
    width_n = len(buildable[0]) if height_n else 0
    seen = [[False] * width_n for _ in range(height_n)]
    comps: list[tuple[RegionBounds, list[tuple[int, int]]]] = []

    for z in range(height_n):
        for x in range(width_n):
            if not buildable[z][x] or seen[z][x]:
                continue
            cells: list[tuple[int, int]] = []
            q: deque[tuple[int, int]] = deque([(x, z)])
            seen[z][x] = True
            min_x = max_x = x
            min_z = max_z = z
            while q:
                cx, cz = q.popleft()
                cells.append((cx, cz))
                min_x = min(min_x, cx)
                max_x = max(max_x, cx)
                min_z = min(min_z, cz)
                max_z = max(max_z, cz)
                for nx, nz in ((cx - 1, cz), (cx + 1, cz), (cx, cz - 1), (cx, cz + 1)):
                    if nx < 0 or nz < 0 or nx >= width_n or nz >= height_n:
                        continue
                    if seen[nz][nx] or not buildable[nz][nx]:
                        continue
                    seen[nz][nx] = True
                    q.append((nx, nz))
            if len(cells) < _MIN_BASE_CELLS:
                continue
            comps.append(
                (
                    RegionBounds(
                        min_x=min_x,
                        min_z=min_z,
                        max_x=max_x,
                        max_z=max_z,
                        cell_count=len(cells),
                    ),
                    cells,
                )
            )

    scored: list[tuple[tuple[float, int, int], BaseSiteCandidate]] = []
    for bounds, cells in comps:
        fert_n = sum(1 for x, z in cells if is_fertile[z][x])
        fert_known: list[float] = [
            v for x, z in cells if (v := fert_values[z][x]) is not None
        ]
        fert_score = (fert_n / len(cells)) if cells else 0.0
        if fert_known:
            fert_score = max(
                fert_score, min(sum(fert_known) / (len(fert_known) * 1.4), 1.0)
            )
        cx = sum(c[0] for c in cells) // len(cells)
        cz = sum(c[1] for c in cells) // len(cells)
        dist = abs(cx - ox) + abs(cz - oz)
        max_dist = max(width + height, 1)
        haul = 1.0 - (dist / max_dist)
        build_score = min(len(cells) / 100.0, 1.0)
        choke_near = any(
            choke_mask[z][x]
            for x, z in cells
            if 0 <= x < width and 0 <= z < height
        )
        # Defense: near a choke is useful; deep interior also OK.
        defense = 0.7 if choke_near else 0.45
        if dist < max(width, height) // 4:
            defense += 0.15
        expansion = min(bounds.cell_count / 200.0, 1.0)
        reasons = [
            f"buildable_cells={bounds.cell_count}",
            f"fertile_fraction={fert_n / len(cells):.2f}",
            f"haul_chebyshev_approx={dist}",
        ]
        risks: list[str] = []
        if fert_n == 0:
            risks.append("low_fertility_in_region")
        if not choke_near and len(cells) > 80:
            risks.append("open_approach_no_local_choke")
        # Composite for stable sort only — components remain exposed (F017 spirit).
        composite = (
            round(0.35 * build_score + 0.25 * fert_score + 0.2 * defense + 0.2 * haul, 6),
            -cz,
            -cx,
        )
        cand = BaseSiteCandidate(
            candidate_id="",  # filled after sort
            bounds=bounds,
            buildable_score=round(build_score, 4),
            fertility_score=round(fert_score, 4),
            resource_score=None,  # filled by resource overlay later if available
            defense_score=round(min(defense, 1.0), 4),
            expansion_score=round(expansion, 4),
            power_score=None,  # geothermal UNKNOWN until observed
            haul_score=round(haul, 4),
            risks=risks,
            reasons=reasons,
            centroid_x=cx,
            centroid_z=cz,
            provenance=FieldProvenance.DERIVED,
        )
        scored.append((composite, cand))

    scored.sort(key=lambda item: item[0], reverse=True)
    # Diversity pass (P50-02): keep top fertility / defense / power specialists
    # even when composite rank is lower, then dedupe overlapping centroids.
    diversified = _diversify_candidates([c for _k, c in scored], width=width, height=height)
    out: list[BaseSiteCandidate] = []
    for idx, cand in enumerate(diversified[:_MAX_BASE_CANDIDATES]):
        out.append(cand.model_copy(update={"candidate_id": f"base_{idx:03d}"}))
    return out


def _overlap_ratio(a: RegionBounds, b: RegionBounds) -> float:
    ix0 = max(a.min_x, b.min_x)
    iz0 = max(a.min_z, b.min_z)
    ix1 = min(a.max_x, b.max_x)
    iz1 = min(a.max_z, b.max_z)
    if ix1 < ix0 or iz1 < iz0:
        return 0.0
    inter = (ix1 - ix0 + 1) * (iz1 - iz0 + 1)
    union = a.cell_count + b.cell_count - inter
    if union <= 0:
        return 0.0
    return inter / float(union)


def _diversify_candidates(
    ranked: list[BaseSiteCandidate],
    *,
    width: int,
    height: int,
    max_overlap: float = 0.55,
) -> list[BaseSiteCandidate]:
    """Ensure fertility/defense/power specialists survive among top candidates."""
    if not ranked:
        return []
    specialists: list[BaseSiteCandidate] = []
    by_fert = max(ranked, key=lambda c: c.fertility_score or -1.0)
    by_def = max(ranked, key=lambda c: c.defense_score or -1.0)
    by_power = max(
        ranked,
        key=lambda c: (c.power_score if c.power_score is not None else -1.0),
    )
    for cand, tag in (
        (by_fert, "DIVERSITY_FERTILITY"),
        (by_def, "DIVERSITY_DEFENSE"),
        (by_power, "DIVERSITY_POWER"),
    ):
        if cand is by_power and cand.power_score is None:
            continue
        reasons = list(cand.reasons)
        if tag not in reasons:
            reasons.append(tag)
        specialists.append(cand.model_copy(update={"reasons": reasons}))

    # Prefer composite order, inject specialists, then dedupe by overlap/centroid.
    ordered: list[BaseSiteCandidate] = [*ranked]
    for specialist in specialists:
        if specialist not in ordered:
            ordered.append(specialist)

    deduped: list[BaseSiteCandidate] = []
    for cand in ordered:
        too_close = False
        for kept in deduped:
            if _overlap_ratio(cand.bounds, kept.bounds) >= max_overlap:
                too_close = True
                break
            if (
                cand.centroid_x is not None
                and kept.centroid_x is not None
                and cand.centroid_z is not None
                and kept.centroid_z is not None
            ):
                dist = abs(cand.centroid_x - kept.centroid_x) + abs(cand.centroid_z - kept.centroid_z)
                if dist <= max(2, min(width, height) // 10):
                    # Keep the higher fertility or defense specialist when nearly identical.
                    if (cand.fertility_score or 0) <= (kept.fertility_score or 0) and (
                        cand.defense_score or 0
                    ) <= (kept.defense_score or 0):
                        too_close = True
                        break
        if not too_close:
            deduped.append(cand)
        if len(deduped) >= _MAX_BASE_CANDIDATES:
            break
    return deduped


def apply_geothermal_power_scores(
    candidates: list[BaseSiteCandidate],
    *,
    geothermal_centroids: list[tuple[int, int]],
    max_distance: int = 20,
) -> list[BaseSiteCandidate]:
    """Overlay observed geothermal vents onto candidates (synthetic diversity input)."""
    if not geothermal_centroids:
        return candidates
    out: list[BaseSiteCandidate] = []
    for cand in candidates:
        if cand.centroid_x is None or cand.centroid_z is None:
            out.append(cand)
            continue
        best = None
        for gx, gz in geothermal_centroids:
            dist = abs(cand.centroid_x - gx) + abs(cand.centroid_z - gz)
            score = max(0.0, 1.0 - dist / float(max(max_distance, 1)))
            if best is None or score > best:
                best = score
        reasons = list(cand.reasons)
        if best is not None and best > 0:
            reasons.append(f"geothermal_proximity={best:.2f}")
        out.append(
            cand.model_copy(
                update={
                    "power_score": round(best, 4) if best is not None else None,
                    "reasons": reasons,
                }
            )
        )
    return out
