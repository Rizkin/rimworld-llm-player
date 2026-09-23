"""SECURITY / DEFENSE intelligence models (H101–H110).

Analysis only — Combat FROZEN. No combat mutations, no forced killbox.
CombatDirector remains the runtime combat authority.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    IntelModel,
    ProvenancedInt,
    SeverityBand,
)


class DefenseProgression(StrEnum):
    """Minimal → advanced posture from observed geometry + buildings."""

    MINIMAL = "MINIMAL"
    BASIC = "BASIC"
    INTERMEDIATE = "INTERMEDIATE"
    ADVANCED = "ADVANCED"
    UNKNOWN = "UNKNOWN"


class DefenseApproach(StrEnum):
    """KB-style alternatives — never force a single doctrine (H101)."""

    CHOKEPOINT_FOCUS = "CHOKEPOINT_FOCUS"
    PERIMETER = "PERIMETER"
    MOUNTAIN_BACKED = "MOUNTAIN_BACKED"
    OPEN_FIELD_DELAY = "OPEN_FIELD_DELAY"
    UNKNOWN = "UNKNOWN"


class CombatRosterEntry(IntelModel):
    """Capable fighter pointer — equipment often UNKNOWN (matrix #105 PARTIAL)."""

    pawn_id: int | None = None
    combat_capable: bool = False
    violence_incapable: bool | None = None
    downed: bool | None = None
    equipment_status: str = "UNKNOWN"
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class CriticalAsset(IntelModel):
    """Matrix #110 — protect-list from observed buildings / power / research."""

    asset_id: str
    kind: str
    label: str
    building_def: str | None = None
    building_id: int | None = None
    protection_note: str | None = None
    provenance: FieldProvenance = FieldProvenance.DERIVED


class DefenseGeometrySlice(IntelModel):
    """Topology-backed defense geometry (matrix #104). Not raid-path prediction."""

    chokepoint_region_ids: list[str] = Field(default_factory=list)
    approach_region_ids: list[str] = Field(default_factory=list)
    chokepoint_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    approach_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    wall_like_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    barricade_like_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    turret_like_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    preferred_approaches: list[DefenseApproach] = Field(default_factory=list)
    killbox_forced: bool = False
    killbox_note: str = (
        "No forced killbox. Prefer chokepoint, perimeter, or mountain-backed options when evidence exists."
    )
    raid_path_claim: str = "NOT_CLAIMED"
    notes: list[str] = Field(default_factory=list)


class SafeZoneSlice(IntelModel):
    """Matrix #106–#107 / #109 — deferred until zone semantics are richer."""

    status: str = "DEFERRED"
    safe_zone_ids: list[str] = Field(default_factory=list)
    civilian_retreat_candidate_ids: list[str] = Field(default_factory=list)
    raid_fallback_candidate_ids: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DEFERRED
    notes: list[str] = Field(
        default_factory=lambda: [
            "Safe/retreat/fallback zones deferred — no invented zone geometry."
        ]
    )


class FireSafetySlice(IntelModel):
    """Matrix #108 PARTIAL — alerts + fires; full fire-spread map NOT_EXPOSED."""

    fire_emergency: bool | None = None
    fire_emergency_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    fire_alert_observed: bool | None = None
    fire_spread_map_status: str = "NOT_EXPOSED"
    severity: SeverityBand = SeverityBand.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class DefenseDossier(IntelModel):
    """Colony defense intelligence (STATIC_PER_MAP geometry + STRATEGIC_POLL roster)."""

    observation_tick: int = 0
    progression: DefenseProgression = DefenseProgression.UNKNOWN
    progression_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    geometry: DefenseGeometrySlice = Field(default_factory=DefenseGeometrySlice)
    combat_capable_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    hostile_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    roster: list[CombatRosterEntry] = Field(default_factory=list)
    critical_assets: list[CriticalAsset] = Field(default_factory=list)
    safe_zones: SafeZoneSlice = Field(default_factory=SafeZoneSlice)
    fire_safety: FireSafetySlice = Field(default_factory=FireSafetySlice)
    combat_runtime_note: str = (
        "CombatDirector owns runtime combat. Intelligence does not draft, draft-cancel, or fight."
    )
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)
