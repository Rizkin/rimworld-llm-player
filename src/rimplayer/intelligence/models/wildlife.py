"""Wildlife / ecology intelligence models (COLONY-INTELLIGENCE-01 Agent D).

Read-only dossiers. Unknown / unexposed fields stay null or UNKNOWN.
Intelligence never designates hunt/tame areas or emits ActionIntents.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import FieldProvenance, IntelligenceModel


class WildlifeModel(IntelligenceModel):
    """Wildlife dossier base (extra=forbid via IntelligenceModel)."""


class HuntClass(StrEnum):
    SAFE = "SAFE"
    CAUTION = "CAUTION"
    DANGEROUS = "DANGEROUS"
    UNKNOWN = "UNKNOWN"


class OpportunityKind(StrEnum):
    HUNT = "HUNT"
    TAME = "TAME"
    AVOID = "AVOID"
    MONITOR = "MONITOR"


class TamingClass(StrEnum):
    CANDIDATE = "CANDIDATE"
    NOT_CANDIDATE = "NOT_CANDIDATE"
    UNKNOWN = "UNKNOWN"


class LivestockClass(StrEnum):
    OPPORTUNITY = "OPPORTUNITY"
    NOT_OPPORTUNITY = "NOT_OPPORTUNITY"
    UNKNOWN = "UNKNOWN"


class PredatorRiskBand(StrEnum):
    NONE = "NONE"
    PRESENT = "PRESENT"
    NEAR = "NEAR"
    UNKNOWN = "UNKNOWN"


class AnimalKbFact(WildlifeModel):
    """FACT-layer KB enrichment only (entity catalog fields that exist).

    STRATEGY notes (early/mid/late game value, ai_importance) stay on
    ``strategy_notes`` / separate opportunity fields — never mixed into facts.
    """

    entity_id: str | None = None
    canonical_name: str | None = None
    category: str | None = None
    functions: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.UNKNOWN


class WildlifeAnimalRecord(WildlifeModel):
    """One observed map animal (wild or owned)."""

    animal_id: int | None = None
    species: str | None = None
    position_x: int | None = None
    position_z: int | None = None
    faction: str | None = None
    owned_by_player: bool | None = None
    manhunter: bool | None = None
    predator: bool | None = None
    hostile: bool | None = None
    dangerous_flag: bool | None = None
    health: float | None = None
    tamed: bool | None = None
    sex: str | None = None
    age: float | None = None
    training: str | None = None
    pregnancy: bool | None = None
    bond: bool | None = None
    zone: str | None = None
    hunt_class: HuntClass = HuntClass.UNKNOWN
    hunt_class_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    taming_class: TamingClass = TamingClass.UNKNOWN
    livestock_class: LivestockClass = LivestockClass.UNKNOWN
    kb_fact: AnimalKbFact | None = None
    distance_to_colony: int | None = None
    observation_tick: int = 0


class WildlifeOpportunity(WildlifeModel):
    """Strategic classification — not an ActionIntent / designation."""

    animal_id: int | None = None
    species: str | None = None
    kind: OpportunityKind
    hunt_class: HuntClass = HuntClass.UNKNOWN
    reasons: list[str] = Field(default_factory=list)
    knowledge_layer: str = "STRATEGY"
    provenance: FieldProvenance = FieldProvenance.DERIVED


class PredatorProximityRisk(WildlifeModel):
    band: PredatorRiskBand = PredatorRiskBand.UNKNOWN
    predator_or_manhunter_count: int = 0
    nearest_distance: int | None = None
    creatures_enemies_count: int | None = None
    creatures_insectoids_count: int | None = None
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.UNKNOWN


class AnimalEconomyEntry(WildlifeModel):
    """Owned-animal row for economy dossier (null when payload lacks the field)."""

    animal_id: int | None = None
    species: str | None = None
    sex: str | None = None
    age: float | None = None
    training: str | None = None
    pregnancy: bool | None = None
    bond: bool | None = None
    zone: str | None = None
    kb_category: str | None = None
    kb_functions: list[str] = Field(default_factory=list)
    pack_utility: bool | None = None
    combat_utility: bool | None = None
    production_utility: bool | None = None
    provenance: FieldProvenance = FieldProvenance.OBSERVED


class AnimalEconomyDossier(WildlifeModel):
    owned_count: int = 0
    entries: list[AnimalEconomyEntry] = Field(default_factory=list)
    food_burden_band: str | None = None
    animal_food_overload_warning: bool = False
    useful_pack_animal_ids: list[int] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class WildlifeDossier(WildlifeModel):
    """Map wildlife / ecology snapshot for planners (read-only)."""

    observation_tick: int = 0
    animals_route: str = "/api/v1/map/animals"
    creatures_summary_route: str = "/api/v1/map/creatures/summary"
    animals_payload_present: bool = False
    animal_count: int = 0
    wild_count: int = 0
    owned_count: int = 0
    animals: list[WildlifeAnimalRecord] = Field(default_factory=list)
    opportunities: list[WildlifeOpportunity] = Field(default_factory=list)
    safe_hunt_ids: list[int] = Field(default_factory=list)
    dangerous_hunt_ids: list[int] = Field(default_factory=list)
    caution_hunt_ids: list[int] = Field(default_factory=list)
    unknown_hunt_ids: list[int] = Field(default_factory=list)
    predator_risk: PredatorProximityRisk = Field(default_factory=PredatorProximityRisk)
    animal_economy: AnimalEconomyDossier = Field(default_factory=AnimalEconomyDossier)
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)
