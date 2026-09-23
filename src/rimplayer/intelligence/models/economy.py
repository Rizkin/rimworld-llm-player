"""Economy / wealth intelligence models (G001–G019, G101–G109)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.intelligence.models.common import (
    BottleneckKind,
    FieldProvenance,
    ProvenancedFloat,
    ProvenancedInt,
    ProvenancedStr,
    ReserveBand,
    SeverityBand,
    WealthDefensePosture,
)
from rimplayer.models import FoodBand


class FoodSystemSlice(BaseModel):
    """COLONY_SYSTEMS Food — matrix #80 AVAILABLE."""

    model_config = ConfigDict(extra="forbid")

    food_days: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    edible_nutrition: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    food_band: FoodBand | None = None
    food_band_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    accessible_food_stacks: ProvenancedInt = Field(default_factory=ProvenancedInt)
    forbidden_food_stacks: ProvenancedInt = Field(default_factory=ProvenancedInt)
    starving_colonists: ProvenancedInt = Field(default_factory=ProvenancedInt)
    crop_food_projection: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    reserve_band: ReserveBand = ReserveBand.UNKNOWN
    food_alert_pressure: bool | None = None
    notes: list[str] = Field(default_factory=list)


class MedicalSystemSlice(BaseModel):
    """COLONY_SYSTEMS Medicine — matrix #81 AVAILABLE."""

    model_config = ConfigDict(extra="forbid")

    medicine: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    bleeding_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    doctor_candidates: ProvenancedInt = Field(default_factory=ProvenancedInt)
    reserve_band: ReserveBand = ReserveBand.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class PowerSystemSlice(BaseModel):
    """COLONY_SYSTEMS Power — matrix #85 AVAILABLE."""

    model_config = ConfigDict(extra="forbid")

    margin: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    generation: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    consumption: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    produce_building_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    consume_building_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class ProductionBillRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    building_id: int | None = None
    recipe_def_name: str | None = None
    suspended: bool | None = None


class ProductionChainState(BaseModel):
    """G010–G016 production chain snapshot from work-tables + bills only."""

    model_config = ConfigDict(extra="forbid")

    chain_id: str
    label: str
    recipe_def_names: list[str] = Field(default_factory=list)
    work_table_count: int = 0
    active_bill_count: int = 0
    suspended_bill_count: int = 0
    status: str = "UNKNOWN"  # ACTIVE | IDLE | NO_BILLS | NO_TABLES | UNKNOWN
    provenance: FieldProvenance = FieldProvenance.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class ProductionSystemSlice(BaseModel):
    """COLONY_SYSTEMS Production — matrix #87 PARTIAL."""

    model_config = ConfigDict(extra="forbid")

    work_table_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    bill_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    bills: list[ProductionBillRow] = Field(default_factory=list)
    chains: list[ProductionChainState] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class StorageSlice(BaseModel):
    """COLONY_SYSTEMS Storage — matrix #88 PARTIAL."""

    model_config = ConfigDict(extra="forbid")

    stored_present: bool = False
    stored_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    stockpile_zone_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    capacity_summary: ProvenancedStr = Field(
        default_factory=lambda: ProvenancedStr(
            value=None,
            provenance=FieldProvenance.UNKNOWN,
            source_path="resources/storages/summary (not polled)",
        )
    )
    notes: list[str] = Field(default_factory=list)


class LogisticsSlice(BaseModel):
    """COLONY_SYSTEMS Logistics — matrix #89 DEFERRED (no full pathing)."""

    model_config = ConfigDict(extra="forbid")

    approx_haul_distance: ProvenancedFloat = Field(
        default_factory=lambda: ProvenancedFloat(
            value=None,
            provenance=FieldProvenance.UNKNOWN,
            source_path="DEFERRED G008/G009",
        )
    )
    status: str = "DEFERRED"
    notes: list[str] = Field(
        default_factory=lambda: [
            "Logistics approximations deferred; no expensive full pathing every tick."
        ]
    )


class Bottleneck(BaseModel):
    """G017–G018 stable-id bottleneck for planner anti-spam (G019)."""

    model_config = ConfigDict(extra="forbid")

    bottleneck_id: str
    kind: BottleneckKind
    severity: SeverityBand
    title: str
    evidence: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED
    affected_systems: list[str] = Field(default_factory=list)
    observation_tick: int = 0
    anti_spam_key: str = ""  # stable key for food/etc. anti-spam consumers


class ResourceReserveLine(BaseModel):
    """ECONOMY Resource / strategic reserves — matrix #125–#126."""

    model_config = ConfigDict(extra="forbid")

    name: str
    amount: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    reserve_band: ReserveBand = ReserveBand.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class WealthDossier(BaseModel):
    """ECONOMY wealth — matrix #122–#124 (G101–G109)."""

    model_config = ConfigDict(extra="forbid")

    current: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    previous: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    delta: ProvenancedFloat = Field(
        default_factory=lambda: ProvenancedFloat(
            value=None,
            provenance=FieldProvenance.UNKNOWN,
            source_path="requires WAVE 2 snapshot history",
        )
    )
    category_breakdown: dict[str, float] | None = None
    category_breakdown_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    allocation_band: ReserveBand = ReserveBand.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class WealthDefenseBalance(BaseModel):
    """Qualitative wealth vs combat roster — no invented raid-point math."""

    model_config = ConfigDict(extra="forbid")

    posture: WealthDefensePosture = WealthDefensePosture.UNKNOWN
    wealth: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    combat_capable: ProvenancedInt = Field(default_factory=ProvenancedInt)
    living_colonists: ProvenancedInt = Field(default_factory=ProvenancedInt)
    evidence: list[str] = Field(default_factory=list)
    notes: list[str] = Field(
        default_factory=lambda: [
            "Raid-point / storyteller threat math is not computed; qualitative only."
        ]
    )


class EconomyDossier(BaseModel):
    """G001–G019 economy + wealth package for COLONY_SYSTEMS / ECONOMY domains."""

    model_config = ConfigDict(extra="forbid")

    observation_tick: int = 0
    food: FoodSystemSlice = Field(default_factory=FoodSystemSlice)
    medical: MedicalSystemSlice = Field(default_factory=MedicalSystemSlice)
    power: PowerSystemSlice = Field(default_factory=PowerSystemSlice)
    production: ProductionSystemSlice = Field(default_factory=ProductionSystemSlice)
    storage: StorageSlice = Field(default_factory=StorageSlice)
    logistics: LogisticsSlice = Field(default_factory=LogisticsSlice)
    reserves: list[ResourceReserveLine] = Field(default_factory=list)
    bottlenecks: list[Bottleneck] = Field(default_factory=list)
    wealth: WealthDossier = Field(default_factory=WealthDossier)
    wealth_defense: WealthDefenseBalance = Field(default_factory=WealthDefenseBalance)
    silver: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    degraded: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
