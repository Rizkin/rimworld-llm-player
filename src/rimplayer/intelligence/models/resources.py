"""MAP_RESOURCES dossiers — observed DefNames/categories only."""

from __future__ import annotations

from pydantic import Field

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    IntelModel,
    ResourceAccessClass,
    ResourceBand,
)


class ResourceCluster(IntelModel):
    cluster_id: str
    category: str
    def_names: list[str] = Field(default_factory=list)
    stack_count: int = Field(ge=0, default=0)
    amount: float | None = None
    access: ResourceAccessClass = ResourceAccessClass.TOTAL
    centroid_x: int | None = None
    centroid_z: int | None = None
    approx_haul_distance: float | None = None
    provenance: FieldProvenance = FieldProvenance.OBSERVED
    notes: list[str] = Field(default_factory=list)


class ResourceCategorySummary(IntelModel):
    category: str
    band: ResourceBand = ResourceBand.UNKNOWN
    total_amount: float | None = None
    accessible_amount: float | None = None
    forbidden_amount: float | None = None
    distant_amount: float | None = None
    dangerous_amount: float | None = None
    stack_total: int = 0
    stack_accessible: int = 0
    stack_forbidden: int = 0
    clusters: list[ResourceCluster] = Field(default_factory=list)
    observed_def_names: list[str] = Field(default_factory=list)
    summary_amount: float | None = None
    provenance: FieldProvenance = FieldProvenance.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class ResourceDossier(IntelModel):
    """Map resource intelligence (STRATEGIC_POLL + static fertility/ore)."""

    map_id: int | None = None
    observation_tick: int | None = None
    categories: dict[str, ResourceCategorySummary] = Field(default_factory=dict)
    fertile_farmland_cells: int | None = None
    fertile_farmland_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    geothermal_count: int | None = None
    geothermal_status: str = "UNKNOWN"
    geothermal_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    ore_labels: list[str] = Field(default_factory=list)
    ore_status: str = "NEEDS_PROBE"
    ore_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    unknown_thing_def_names: list[str] = Field(default_factory=list)
    plants_polled: bool = False
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)
