"""Deterministic strategic map summary. Observations only. This module does not call RIMAPI."""

from __future__ import annotations

from rimplayer.grand_strategy.models import GrandModel
from rimplayer.state import ColonyState


class ObservedMapAnnex(GrandModel):
    """Compact facts the loop already observed. The grand package does not fetch them."""

    width: int | None = None
    height: int | None = None
    biome: str | None = None
    temperature: float | None = None
    rainfall: float | None = None
    fertility_mean: float | None = None
    ore_labels: list[str] = []
    geothermal_count: int = 0
    water_present: bool = False
    mountains_present: bool = False


class MapRegion(GrandModel):
    name: str
    kind: str
    summary: str


class BoundingBox(GrandModel):
    name: str
    min_x: int
    min_z: int
    max_x: int
    max_z: int


class StrategicMapAnalysis(GrandModel):
    expansion_zones: list[str]
    agricultural_zones: list[str]
    defensive_zones: list[str]
    weak_approaches: list[str]
    fallback_position: str
    resource_clusters: list[str]
    geothermal: list[str]
    defense_opportunities: list[str]
    congestion: list[str]
    travel: list[str]
    hospital_candidates: list[str]
    industry_candidates: list[str]


class StrategicMapDossier(GrandModel):
    width: int | None = None
    height: int | None = None
    biome: str
    temperature: str
    growing_season: str
    regions: list[MapRegion]
    clusters: list[str]
    bounding_boxes: list[BoundingBox]
    points_of_interest: list[str]
    deposits: list[str]
    fertility_zones: list[str]
    defensive_lanes: list[str]
    distance_summaries: list[str]
    analysis: StrategicMapAnalysis


def _int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _position(row: dict[str, object]) -> tuple[int, int] | None:
    raw = row.get("position") or row.get("pos")
    if isinstance(raw, dict):
        x = _int(raw.get("x"))
        z = _int(raw.get("z"))
        if x is not None and z is not None:
            return x, z
    x = _int(row.get("x"))
    z = _int(row.get("z"))
    if x is None:
        x = _int(row.get("tile_x"))
    if z is None:
        z = _int(row.get("tile_z"))
    if x is None or z is None:
        return None
    return x, z


def _label(row: dict[str, object], fallback: str) -> str:
    for key in ("def_name", "name", "label", "kind"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return fallback


def analyze_map(state: ColonyState, annex: ObservedMapAnnex | None = None) -> StrategicMapDossier:
    """Regions, clusters, and observations. Not a tile dump and not a doctrine."""
    facts = annex or ObservedMapAnnex()
    boxes: list[BoundingBox] = []
    clusters: list[str] = []
    grouped: dict[str, list[tuple[int, int]]] = {}
    for building in state.buildings[:400]:
        if not isinstance(building, dict):
            continue
        spot = _position(building)
        if spot is None:
            continue
        grouped.setdefault(_label(building, "building"), []).append(spot)
    for name, spots in list(grouped.items())[:12]:
        xs = [item[0] for item in spots]
        zs = [item[1] for item in spots]
        boxes.append(BoundingBox(name=name, min_x=min(xs), min_z=min(zs), max_x=max(xs), max_z=max(zs)))
        clusters.append(f"{name}: {len(spots)} structure(s)")
    regions = [
        MapRegion(name=item.name, kind="structure", summary=f"{item.max_x - item.min_x} by {item.max_z - item.min_z}")
        for item in boxes[:8]
    ]
    zones = []
    for zone in state.zones[:20]:
        if isinstance(zone, dict):
            zones.append(_label(zone, "zone"))
    points = [candidate.name for candidate in state.candidates[:8]]
    deposits = list(facts.ore_labels[:12])
    biome = facts.biome or ", ".join(item.value for item in state.environment) or "unobserved"
    if facts.temperature is None:
        temperature = "unobserved"
        growing = "growing season unknown from the observed snapshot"
    elif facts.temperature <= 0:
        temperature = f"{facts.temperature:.1f} C"
        growing = "cold season; outdoor growing is unreliable"
    else:
        temperature = f"{facts.temperature:.1f} C"
        growing = "outdoor growing is plausible at the observed temperature"
    fertility = []
    if facts.fertility_mean is not None:
        fertility.append(f"mean fertility {facts.fertility_mean:.2f}")
    if zones:
        fertility.append("zones: " + ", ".join(zones[:6]))
    if not fertility:
        fertility.append("no fertility grid in the observed snapshot")
    geothermal = (
        [f"{facts.geothermal_count} geothermal vent(s) observed"]
        if facts.geothermal_count
        else ["no geothermal vent in the observed snapshot"]
    )
    weak = ["map edges are open approaches until a wall line is observed"]
    if facts.mountains_present:
        weak.append("mountain mass can block one approach")
    fallback = "existing structure cluster" if boxes else "no built fallback position observed"
    congestion = (
        ["structures are spread across several clusters"]
        if len(boxes) > 4
        else ["base footprint is still small"]
    )
    travel = ["travel cost is unmeasured without a full path grid"]
    rooms = []
    for room in state.rooms[:20]:
        if isinstance(room, dict):
            rooms.append(_label(room, "room").lower())
    hospital = (
        ["hospital room observed"]
        if any("hospital" in name or "medical" in name for name in rooms)
        else ["no hospital room observed"]
    )
    industry = (
        ["production buildings observed"] if clusters else ["no industry cluster observed"]
    )
    if facts.mountains_present or facts.water_present:
        lanes = ["use terrain chokepoints if mountains or water are present"]
    else:
        lanes = ["no natural defensive lane in the observed snapshot"]
    analysis = StrategicMapAnalysis(
        expansion_zones=points or ["no scored expansion candidate in the observed snapshot"],
        agricultural_zones=fertility,
        defensive_zones=lanes,
        weak_approaches=weak,
        fallback_position=fallback,
        resource_clusters=deposits or ["no ore cluster in the observed snapshot"],
        geothermal=geothermal,
        defense_opportunities=lanes,
        congestion=congestion,
        travel=travel,
        hospital_candidates=hospital,
        industry_candidates=industry,
    )
    return StrategicMapDossier(
        width=facts.width,
        height=facts.height,
        biome=biome,
        temperature=temperature,
        growing_season=growing,
        regions=regions
        or [
            MapRegion(
                name="colony",
                kind="summary",
                summary="no positioned structures in the snapshot",
            )
        ],
        clusters=clusters or ["no structure cluster"],
        bounding_boxes=boxes,
        points_of_interest=points or ["no point of interest"],
        deposits=deposits or ["no deposit list"],
        fertility_zones=fertility,
        defensive_lanes=lanes,
        distance_summaries=travel,
        analysis=analysis,
    )
