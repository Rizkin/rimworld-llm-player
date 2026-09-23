"""WORLD-domain intelligence models (Agent B / B001–B028, B101–B105, B201–B208, B301–B306).

Unknown / unprobed fields stay None with FieldProvenance NEEDS_PROBE or UNKNOWN.
Never invent goodwill, travel costs, quest rewards, roads, or rivers.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    IntelligenceModel,
    PressureBand,
    ProvenanceMap,
)


class FactionPosture(StrEnum):
    """Strategic posture summary only — never a goodwill mutation command (B101–B105)."""

    ALLIED = "ALLIED"
    FRIENDLY = "FRIENDLY"
    NEUTRAL = "NEUTRAL"
    HOSTILE = "HOSTILE"
    UNKNOWN = "UNKNOWN"
    NEEDS_PROBE = "NEEDS_PROBE"


class QuestOpportunityBand(StrEnum):
    """Quest evaluator bands (B201–B208). Never auto-accept."""

    ATTRACTIVE = "ATTRACTIVE"
    CONDITIONAL = "CONDITIONAL"
    LOW_PRIORITY = "LOW_PRIORITY"
    NOT_FEASIBLE = "NOT_FEASIBLE"
    UNKNOWN = "UNKNOWN"


class CaravanReadinessStatus(StrEnum):
    """Caravan readiness without guessed travel math (B301–B306, B013)."""

    READY = "READY"
    NOT_READY = "NOT_READY"
    UNKNOWN = "UNKNOWN"
    NEEDS_PROBE = "NEEDS_PROBE"


class GameContext(IntelligenceModel):
    """B001 game/scenario context — only where available."""

    rimworld_version: str | None = None
    rimapi_version: str | None = None
    api_version: str | None = None
    dlc_package_ids: list[str] = Field(default_factory=list)
    mod_package_ids: list[str] = Field(default_factory=list)
    scenario: str | None = None
    storyteller: str | None = None
    difficulty: str | None = None
    difficulty_source: str | None = None
    current_day: int | None = None
    season: str | None = None
    world_seed: str | None = None
    world_seed_source: str | None = None
    current_tile_id: str | None = None
    map_id: int | None = None
    observation_tick: int = 0
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class WorldTileSummary(IntelligenceModel):
    """Compact observed world-hex fields (tile_select live grid contract)."""

    tile_id: str | None = None
    biome: str | None = None
    temperature: float | None = None
    rainfall: float | None = None
    hilliness: str | None = None
    environment_classes: list[str] = Field(default_factory=list)
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class WorldGeographySummary(IntelligenceModel):
    """B002–B004 / B010–B014 geography without dumping the full grid."""

    tile_count: int | None = None
    land_tile_count: int | None = None
    current_tile: WorldTileSummary | None = None
    roads_rivers_status: AvailabilityStatus = AvailabilityStatus.NOT_EXPOSED
    sites_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    expansion_candidates_status: AvailabilityStatus = AvailabilityStatus.DEFERRED
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class SettlementRef(IntelligenceModel):
    """Settlement pointer. Travel/trade flags only when observed."""

    settlement_id: str | None = None
    name: str | None = None
    tile_id: str | None = None
    faction_id: str | None = None
    faction_name: str | None = None
    is_player: bool | None = None
    tradeable: bool | None = None
    relation: str | None = None
    goodwill: int | None = None
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class FactionDossier(IntelligenceModel):
    """B020 faction dossier. Goodwill/relation null until GET probe proves schema."""

    faction_id: str | None = None
    name: str | None = None
    faction_type: str | None = None
    relation: str | None = None
    goodwill: int | None = None
    settlements: list[SettlementRef] = Field(default_factory=list)
    trade_relevant: bool | None = None
    quest_relevant: bool | None = None
    posture: FactionPosture = FactionPosture.NEEDS_PROBE
    strategic_notes: list[str] = Field(default_factory=list)
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class QuestDossier(IntelligenceModel):
    """B021 quest row. Rewards/requirements never invented (B022)."""

    quest_id: str | None = None
    title: str | None = None
    status: str | None = None
    expiry: str | None = None
    rewards_observed: list[str] = Field(default_factory=list)
    requirements_observed: list[str] = Field(default_factory=list)
    travel_notes: str | None = None
    faction_id: str | None = None
    faction_name: str | None = None
    historical: bool = False
    risk_inputs: list[str] = Field(default_factory=list)
    commitments: list[str] = Field(default_factory=list)
    # Compact label for Commander; Needle must not receive full quest text (B027).
    compact_label: str | None = None
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class QuestEvaluation(IntelligenceModel):
    """B023 / B201–B208 qualitative evaluation — never an accept command (B024)."""

    quest_id: str | None = None
    band: QuestOpportunityBand = QuestOpportunityBand.UNKNOWN
    strategic_fit: PressureBand = PressureBand.UNKNOWN
    resource_pressure: PressureBand = PressureBand.UNKNOWN
    labor_pressure: PressureBand = PressureBand.UNKNOWN
    combat_pressure: PressureBand = PressureBand.UNKNOWN
    travel_pressure: PressureBand = PressureBand.UNKNOWN
    timing_pressure: PressureBand = PressureBand.UNKNOWN
    reasons: list[str] = Field(default_factory=list)
    auto_accept_forbidden: bool = True


class NearbySettlementSummary(IntelligenceModel):
    """B015–B019 nearby settlement pointers. Ranking requires exposed travel cost."""

    nearby: list[SettlementRef] = Field(default_factory=list)
    nearest_friendly: SettlementRef | None = None
    nearest_hostile: SettlementRef | None = None
    nearest_trade: SettlementRef | None = None
    travel_accessibility_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    ranking_basis: str = "unavailable_without_travel_cost"
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class TradeDestination(IntelligenceModel):
    """Trade destination candidate — tradeability only when observed (B010/B301)."""

    settlement_id: str | None = None
    tile_id: str | None = None
    faction_id: str | None = None
    name: str | None = None
    accessibility: AvailabilityStatus = AvailabilityStatus.UNKNOWN
    travel_cost: float | None = None
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class TradeSummary(IntelligenceModel):
    """Trade destinations + needs (B301–B306). No survival-reserve fire sales."""

    destinations: list[TradeDestination] = Field(default_factory=list)
    traders_defs_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    trade_needs: list[str] = Field(default_factory=list)
    export_candidates: list[str] = Field(default_factory=list)
    survival_reserves_protected: bool = True
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class CaravanReadiness(IntelligenceModel):
    """B012 / B301–B306 caravan readiness. No guessed path costs (B013)."""

    status: CaravanReadinessStatus = CaravanReadinessStatus.NEEDS_PROBE
    blockers: list[str] = Field(default_factory=list)
    travel_cost_exposed: bool = False
    caravans_observed: int | None = None
    notes: list[str] = Field(default_factory=list)
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class WorldDossier(IntelligenceModel):
    """Aggregated WORLD intelligence for Grand/Commander consumers."""

    game: GameContext = Field(default_factory=GameContext)
    geography: WorldGeographySummary = Field(default_factory=WorldGeographySummary)
    climate_classes: list[str] = Field(default_factory=list)
    factions: list[FactionDossier] = Field(default_factory=list)
    factions_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    diplomacy_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    settlements: list[SettlementRef] = Field(default_factory=list)
    settlements_status: AvailabilityStatus = AvailabilityStatus.NEEDS_PROBE
    quests_active: list[QuestDossier] = Field(default_factory=list)
    quests_historical: list[QuestDossier] = Field(default_factory=list)
    quests_status: AvailabilityStatus = AvailabilityStatus.PARTIAL
    quest_evaluations: list[QuestEvaluation] = Field(default_factory=list)
    quest_posture_for_grand: str = "UNKNOWN"
    active_opportunity_labels: list[str] = Field(default_factory=list)
    nearby: NearbySettlementSummary = Field(default_factory=NearbySettlementSummary)
    trade: TradeSummary = Field(default_factory=TradeSummary)
    caravan: CaravanReadiness = Field(default_factory=CaravanReadiness)
    data_gaps: list[str] = Field(default_factory=list)
    degraded_flags: list[str] = Field(default_factory=list)
    observation_tick: int = 0
    field_provenance: dict[str, FieldProvenance] = Field(default_factory=dict)
