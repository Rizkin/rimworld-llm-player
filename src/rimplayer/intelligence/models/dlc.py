"""DLC intelligence surfaces (WAVE 1 / Agent I — I001–I012, I101–I105).

Matrix rows 64–69, 111–121, 134: Ideology / Royalty / Biotech / Anomaly detail
fields are NOT_EXPOSED (or NEEDS_PROBE for incidental mechanitor/anomaly hediffs).
DLC *install* presence may be OBSERVED from GET /api/v1/mods/list.
P50-02: insectoid_count is NOT an Anomaly engagement proxy — wildlife owns map
insectoids. Unknown stays null; never invent memes, titles, genes, or rituals.
No auto DLC progression (I105).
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


class DlcId(StrEnum):
    ROYALTY = "Royalty"
    IDEOLOGY = "Ideology"
    BIOTECH = "Biotech"
    ANOMALY = "Anomaly"


class ProgressionPosture(StrEnum):
    """Grand DLC progression posture (I104). Default DEFER when data missing."""

    DEFER = "DEFER"
    OPPORTUNISTIC = "OPPORTUNISTIC"
    FOCUSED = "FOCUSED"


class DlcInstallStatus(IntelligenceModel):
    """Whether a DLC package appears on mods/list (matrix #1 PARTIAL / mods observed)."""

    dlc: DlcId
    package_id: str
    installed: bool | None = None
    provenance: FieldProvenance = FieldProvenance.UNKNOWN
    availability: AvailabilityStatus = AvailabilityStatus.UNKNOWN


class IdeologyConstraint(IntelligenceModel):
    """IdeologyConstraint (I006). Empty until ideology GET exists."""

    constraint_id: str
    category: str | None = None
    description: str | None = None
    provenance: FieldProvenance = FieldProvenance.NOT_EXPOSED


class RoleAssignmentOpportunity(IntelligenceModel):
    """RoleAssignmentOpportunity (I007). Plan-only; no role mutation."""

    role_def: str | None = None
    role_label: str | None = None
    reason: str | None = None
    availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    provenance: FieldProvenance = FieldProvenance.NOT_EXPOSED


class RitualOpportunity(IntelligenceModel):
    """RitualOpportunity (I008). Cooldown only if observable (I009 — currently not)."""

    ritual_def: str | None = None
    ritual_label: str | None = None
    cooldown_ticks: int | None = None
    deadline_tick: int | None = None
    availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    provenance: FieldProvenance = FieldProvenance.NOT_EXPOSED


class IdeologyDossier(IntelligenceModel):
    """IdeologyDossier (I002–I003). Detail fields NOT_EXPOSED per matrix #111–113."""

    dlc_installed: bool | None = None
    ideoligion: str | None = None
    memes: list[str] | None = None
    precepts: list[str] | None = None
    roles: list[str] | None = None
    rituals: list[str] | None = None
    certainty: float | None = None
    preferred_xenotype: str | None = None
    requirements: list[str] | None = None
    constraints: list[IdeologyConstraint] = Field(default_factory=list)
    role_opportunities: list[RoleAssignmentOpportunity] = Field(default_factory=list)
    ritual_opportunities: list[RitualOpportunity] = Field(default_factory=list)
    ritual_cooldown_ticks: int | None = None
    progression_posture: ProgressionPosture = ProgressionPosture.DEFER
    availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)
    notes: list[str] = Field(default_factory=list)
    observation_tick: int | None = None


class RoyaltyDossier(IntelligenceModel):
    """RoyaltyDossier (I101). Titles/honor/psycasts NOT_EXPOSED (matrix #114–115)."""

    dlc_installed: bool | None = None
    titles: list[str] | None = None
    honor: float | None = None
    permits: list[str] | None = None
    psylinks: list[str] | None = None
    psycasts: list[str] | None = None
    empire_relation: str | None = None
    throne_requirements: list[str] | None = None
    progression_posture: ProgressionPosture = ProgressionPosture.DEFER
    availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)
    notes: list[str] = Field(default_factory=list)
    observation_tick: int | None = None


class BiotechDossier(IntelligenceModel):
    """BiotechDossier (I102). Genes/pollution NOT_EXPOSED; mechanitor NEEDS_PROBE."""

    dlc_installed: bool | None = None
    mechanitor: bool | None = None
    mechs: list[str] | None = None
    bandwidth: float | None = None
    genes: list[str] | None = None
    xenotypes: list[str] | None = None
    children_count: int | None = None
    pollution: float | None = None
    waste: float | None = None
    progression_posture: ProgressionPosture = ProgressionPosture.DEFER
    availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    mechanitor_availability: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)
    notes: list[str] = Field(default_factory=list)
    observation_tick: int | None = None


class AnomalyDossier(IntelligenceModel):
    """AnomalyDossier (I103). Monolith/containment NOT_EXPOSED.

    P50-02: insectoid_count is retained for schema compatibility but must not be
    treated as Anomaly engagement or progression (wildlife/map channel only).
    """

    dlc_installed: bool | None = None
    monolith_progression: str | None = None
    entities: list[str] | None = None
    containment: str | None = None
    research: list[str] | None = None
    rituals: list[str] | None = None
    escape_risk: str | None = None
    # Deprecated Anomaly proxy — collectors leave null; wildlife owns insectoids.
    insectoid_count: int | None = None
    anomaly_hediff_def_names: list[str] | None = None
    progression_posture: ProgressionPosture = ProgressionPosture.DEFER
    availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    insectoid_availability: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    hediff_probe_availability: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)
    notes: list[str] = Field(default_factory=list)
    observation_tick: int | None = None


class DlcSurfaces(IntelligenceModel):
    """Agent I bundle: installs + per-DLC dossiers. Read-only; I105 no auto-progress."""

    installs: list[DlcInstallStatus] = Field(default_factory=list)
    ideology: IdeologyDossier = Field(default_factory=IdeologyDossier)
    royalty: RoyaltyDossier = Field(default_factory=RoyaltyDossier)
    biotech: BiotechDossier = Field(default_factory=BiotechDossier)
    anomaly: AnomalyDossier = Field(default_factory=AnomalyDossier)
    # I105: intelligence never emits progression commands.
    auto_progress_disabled: bool = True
    observation_tick: int | None = None
    notes: list[str] = Field(default_factory=list)
