"""LOCAL_MAP dossiers — compact topology, never one object per cell."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import FieldProvenance, IntelModel


class RegionKind(StrEnum):
    WALKABLE = "WALKABLE"
    BUILDABLE = "BUILDABLE"
    FERTILITY = "FERTILITY"
    MOUNTAIN = "MOUNTAIN"
    WATER = "WATER"
    EDGE_ACCESS = "EDGE_ACCESS"
    CHOKE = "CHOKE"
    APPROACH = "APPROACH"


class RegionBounds(IntelModel):
    min_x: int
    min_z: int
    max_x: int
    max_z: int
    cell_count: int = Field(ge=0)


class MapRegionSummary(IntelModel):
    region_id: str
    kind: RegionKind
    bounds: RegionBounds
    score: float | None = None
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class BaseSiteCandidate(IntelModel):
    """Named base-site region. Planners receive candidate_id + reasons, not cell dumps."""

    candidate_id: str
    bounds: RegionBounds
    buildable_score: float | None = None
    fertility_score: float | None = None
    resource_score: float | None = None
    defense_score: float | None = None
    expansion_score: float | None = None
    power_score: float | None = None
    haul_score: float | None = None
    risks: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    # Internal only — never hand raw cells to LLM planners.
    centroid_x: int | None = None
    centroid_z: int | None = None
    provenance: FieldProvenance = FieldProvenance.DERIVED


class EnclosedRoomSummary(IntelModel):
    """Observed room rows from GET /map/rooms — only fields present on the row."""

    room_index: int
    cells_count: int | None = None
    temperature: float | None = None
    open_roof_count: int | None = None
    provenance: FieldProvenance = FieldProvenance.OBSERVED


class LocalMapDossier(IntelModel):
    """Full local-map intelligence slice (STATIC_PER_MAP + rooms refresh)."""

    map_id: int | None = None
    width: int | None = None
    height: int | None = None
    fingerprint: str | None = None
    observation_tick: int | None = None
    colony_origin_x: int | None = None
    colony_origin_z: int | None = None
    dimensions_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    terrain_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    walkability_note: str = (
        "Approx from non-water/marsh/ice (+ mountain when tokenized); not full pathfinding."
    )
    buildability_note: str = (
        "Coarse terrain approx only; roof/support rules UNKNOWN — no zone_validate polls."
    )
    roof_topology_status: str = "PARTIAL"
    roof_topology_note: str = (
        "Per-cell roof grid not observed; rooms open_roof_count only when present."
    )
    regions: list[MapRegionSummary] = Field(default_factory=list)
    base_candidates: list[BaseSiteCandidate] = Field(default_factory=list)
    enclosed_rooms: list[EnclosedRoomSummary] = Field(default_factory=list)
    edge_access_edges: list[str] = Field(default_factory=list)
    chokepoint_count: int = 0
    approach_count: int = 0
    fertile_cell_count: int | None = None
    walkable_cell_count: int | None = None
    water_cell_count: int | None = None
    mountain_cell_count: int | None = None
    mountain_status: str = "PARTIAL"
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)
