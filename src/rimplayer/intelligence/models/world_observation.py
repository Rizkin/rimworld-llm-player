"""WorldObservation contract surface (P50-01 Track A).

STATIC / SLOW / EVENT slices with per-slice provenance. Missing payloads →
UNKNOWN (never invented). Explicitly unsupported: /faction/relations,
/world/caravan/path (404 / not used).
Attach to ColonyState.world is integrator SCR only.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    IntelligenceModel,
    ProvenanceMap,
)
from rimplayer.intelligence.models.world import (
    FactionDossier,
    QuestDossier,
    SettlementRef,
    WorldDossier,
    WorldGeographySummary,
)

# Contract: never auto-poll these; mark unsupported even if injected.
UNSUPPORTED_WORLD_ROUTES: tuple[str, ...] = (
    "/api/v1/faction/relations",
    "/api/v1/world/caravan/path",
)


class WorldSliceKind(StrEnum):
    """Refresh tier for world observation bags."""

    STATIC = "STATIC"  # grid / settlements (topology-fingerprint cached)
    SLOW = "SLOW"  # factions / sites
    EVENT = "EVENT"  # quests / caravans / traders


class WorldSliceProvenance(IntelligenceModel):
    """Per-slice provenance + cache / failure metadata."""

    kind: WorldSliceKind
    status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    routes: list[str] = Field(default_factory=list)
    cached: bool = False
    topology_fingerprint: str | None = None
    error_code: str | None = None
    notes: list[str] = Field(default_factory=list)
    field_provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class WorldStaticSlice(IntelligenceModel):
    """STATIC: geography + settlements."""

    geography: WorldGeographySummary = Field(default_factory=WorldGeographySummary)
    settlements: list[SettlementRef] = Field(default_factory=list)
    settlements_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    topology_fingerprint: str | None = None


class WorldSlowSlice(IntelligenceModel):
    """SLOW: factions + sites."""

    factions: list[FactionDossier] = Field(default_factory=list)
    factions_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    sites_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    sites_count: int | None = None


class WorldEventSlice(IntelligenceModel):
    """EVENT: quests / caravans / traders."""

    quests_active: list[QuestDossier] = Field(default_factory=list)
    quests_historical: list[QuestDossier] = Field(default_factory=list)
    quests_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    caravans_observed: int | None = None
    caravans_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    traders_status: AvailabilityStatus = AvailabilityStatus.UNKNOWN


class WorldObservation(IntelligenceModel):
    """Frozen P50 WorldObservation shape intent — attach via SCR only."""

    tick: int = 0
    observation_tick: int = 0
    topology_fingerprint: str | None = None
    static: WorldStaticSlice = Field(default_factory=WorldStaticSlice)
    slow: WorldSlowSlice = Field(default_factory=WorldSlowSlice)
    event: WorldEventSlice = Field(default_factory=WorldEventSlice)
    slice_provenance: dict[str, WorldSliceProvenance] = Field(default_factory=dict)
    unsupported_routes: list[str] = Field(
        default_factory=lambda: list(UNSUPPORTED_WORLD_ROUTES)
    )
    dossier: WorldDossier | None = None
    degraded_flags: list[str] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    refresh_failed: bool = False
    failure_code: str | None = None
    overall_provenance: FieldProvenance = FieldProvenance.UNKNOWN
