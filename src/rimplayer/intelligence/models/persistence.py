"""Persistence / refresh / delta models (WAVE 2 / Agent J — J101–J306).

Intelligence-local DTOs only. Shared ledger wiring is coordinator SCR.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import FieldProvenance, IntelModel


class RefreshCadence(StrEnum):
    """Matrix refresh tags (INFORMATION_CAPABILITY_MATRIX)."""

    STARTUP_ONCE = "STARTUP_ONCE"
    STATIC_PER_MAP = "STATIC_PER_MAP"
    EVENT_DRIVEN = "EVENT_DRIVEN"
    COMMANDER_REFRESH = "COMMANDER_REFRESH"
    GRAND_REFRESH = "GRAND_REFRESH"
    STRATEGIC_POLL = "STRATEGIC_POLL"
    FAST_STATE = "FAST_STATE"


class RefreshClass(StrEnum):
    """Production refresh classes (P50-01 Track B)."""

    FULL_STARTUP = "FULL_STARTUP"
    FAST_DEPENDENCY = "FAST_DEPENDENCY"
    COMMANDER_REFRESH = "COMMANDER_REFRESH"
    GRAND_REFRESH = "GRAND_REFRESH"
    EVENT_REFRESH = "EVENT_REFRESH"


class IntelDomain(StrEnum):
    """Refreshable intelligence slices (not every hunger tick)."""

    WORLD = "WORLD"
    LOCAL_MAP = "LOCAL_MAP"
    MAP_RESOURCES = "MAP_RESOURCES"
    WILDLIFE = "WILDLIFE"
    PAWNS = "PAWNS"
    HUMAN_CAPITAL = "HUMAN_CAPITAL"
    COLONY_SYSTEMS = "COLONY_SYSTEMS"
    ECONOMY = "ECONOMY"
    CONSTRUCTION = "CONSTRUCTION"
    DEFENSE = "DEFENSE"
    DLC = "DLC"
    CAPABILITY = "CAPABILITY"
    SYNTHESIS = "SYNTHESIS"
    QUESTS = "QUESTS"


class RefreshTrigger(StrEnum):
    """Why a refresh was requested (J101–J113 + P50-01 events)."""

    FULL_STARTUP = "FULL_STARTUP"
    NEW_PAWN = "NEW_PAWN"
    PAWN_DEATH = "PAWN_DEATH"
    MAJOR_INJURY = "MAJOR_INJURY"
    EQUIPMENT_CHANGE = "EQUIPMENT_CHANGE"
    RESEARCH_CHANGE = "RESEARCH_CHANGE"
    BUILDING_CHANGE = "BUILDING_CHANGE"
    SHORTAGE = "SHORTAGE"
    FOOD_DANGER = "FOOD_DANGER"
    QUEST_CHANGE = "QUEST_CHANGE"
    MAP_FINGERPRINT_CHANGE = "MAP_FINGERPRINT_CHANGE"
    COMMANDER_BOUNDARY = "COMMANDER_BOUNDARY"
    GRAND_BOUNDARY = "GRAND_BOUNDARY"
    STRATEGIC_POLL = "STRATEGIC_POLL"
    MANUAL = "MANUAL"


class DeltaKind(StrEnum):
    """Meaningful strategic deltas only (J201–J203)."""

    PAWN_JOINED = "PAWN_JOINED"
    PAWN_DIED = "PAWN_DIED"
    MAJOR_INJURY = "MAJOR_INJURY"
    WEALTH_CHANGED = "WEALTH_CHANGED"
    FOOD_BAND_CHANGED = "FOOD_BAND_CHANGED"
    RESEARCH_CHANGED = "RESEARCH_CHANGED"
    BUILDING_COUNT_CHANGED = "BUILDING_COUNT_CHANGED"
    SHORTAGE = "SHORTAGE"
    MAP_CHANGED = "MAP_CHANGED"
    QUEST_CHANGED = "QUEST_CHANGED"
    CAPABILITY_CHANGED = "CAPABILITY_CHANGED"
    OTHER = "OTHER"


class DossierMeta(IntelModel):
    """Identity + provenance for each persisted dossier (J304 / P50-01 Track C)."""

    run_id: str | None = None
    timeline_id: str | None = None
    game_tick: int = 0
    version: str = "1"
    map_fingerprint: str | None = None
    observation_tick: int | None = None
    schema_version: int = 2
    intelligence_snapshot_id: str | None = None
    refresh_reason: str | None = None
    provenance: FieldProvenance = FieldProvenance.DERIVED


class RefreshPlan(IntelModel):
    """Domains that should recompute this cycle (terrain skipped when fingerprint stable)."""

    refresh_class: RefreshClass | None = None
    triggers: list[RefreshTrigger] = Field(default_factory=list)
    domains: list[IntelDomain] = Field(default_factory=list)
    map_fingerprint: str | None = None
    terrain_reread_allowed: bool = False
    coalesced: bool = False
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class IntelligenceDelta(IntelModel):
    """One meaningful change between snapshots — not per-need hunger ticks."""

    delta_id: str
    kind: DeltaKind
    domain: IntelDomain
    severity: str = "MEDIUM"  # LOW|MEDIUM|HIGH|CRITICAL — qualitative
    summary: str
    evidence: list[str] = Field(default_factory=list)
    before: str | None = None
    after: str | None = None
    game_tick: int = 0
    observation_tick: int | None = None
    provenance: FieldProvenance = FieldProvenance.DERIVED


class IntelligenceDeltaBatch(IntelModel):
    """Batch of meaningful deltas for one observation."""

    meta: DossierMeta = Field(default_factory=DossierMeta)
    deltas: list[IntelligenceDelta] = Field(default_factory=list)
    ignored_noise: list[str] = Field(default_factory=list)


class SnapshotSignature(IntelModel):
    """Compact prior-state signature for event / delta detection (no cell grids)."""

    pawn_ids: list[int] = Field(default_factory=list)
    downed_or_bleeding: int = 0
    living_count: int = 0
    building_count: int = 0
    research_fingerprint: str | None = None
    wealth: float | None = None
    food_band: str | None = None
    food_days: float | None = None
    medicine: float | None = None
    steel: float | None = None
    map_fingerprint: str | None = None
    game_tick: int = 0
