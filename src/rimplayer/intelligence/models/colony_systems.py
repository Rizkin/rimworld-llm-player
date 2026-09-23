"""Colony systems intelligence models (non-economy slices of COLONY_SYSTEMS)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    ProvenancedFloat,
    ProvenancedInt,
    ProvenancedStr,
)


class MoodSlice(BaseModel):
    """COLONY_SYSTEMS Mood — matrix #82 PARTIAL (aggregate only)."""

    model_config = ConfigDict(extra="forbid")

    average_mood: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    mood_sample_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    break_risk_alert_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class HousingSlice(BaseModel):
    """COLONY_SYSTEMS Housing — matrix #83 PARTIAL."""

    model_config = ConfigDict(extra="forbid")

    bed_capacity: ProvenancedInt = Field(default_factory=ProvenancedInt)
    shelter_capacity: ProvenancedInt = Field(default_factory=ProvenancedInt)
    living_colonists: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class TemperatureSlice(BaseModel):
    """COLONY_SYSTEMS Temperature — matrix #84 AVAILABLE."""

    model_config = ConfigDict(extra="forbid")

    outdoor_temperature: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    temperature_emergency: bool | None = None
    temperature_emergency_provenance: FieldProvenance = FieldProvenance.UNKNOWN
    notes: list[str] = Field(default_factory=list)


class ResearchSlice(BaseModel):
    """COLONY_SYSTEMS Research — matrix #86 AVAILABLE."""

    model_config = ConfigDict(extra="forbid")

    current_project: ProvenancedStr = Field(default_factory=ProvenancedStr)
    progress: ProvenancedFloat = Field(default_factory=ProvenancedFloat)
    finished_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class RoomsSlice(BaseModel):
    """COLONY_SYSTEMS Rooms — matrix #95 AVAILABLE."""

    model_config = ConfigDict(extra="forbid")

    room_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    indoor_room_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class PolicyIdsSlice(BaseModel):
    """COLONY_SYSTEMS Policies — matrix #93 PARTIAL (IDs only)."""

    model_config = ConfigDict(extra="forbid")

    food_policy_ids: list[int] = Field(default_factory=list)
    medical_policy_ids: list[int] = Field(default_factory=list)
    hostility_responses: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.UNKNOWN
    notes: list[str] = Field(
        default_factory=lambda: [
            "Policy IDs observed on detailed colonists; full policy contents not exposed."
        ]
    )


class AnimalsSystemSlice(BaseModel):
    """COLONY_SYSTEMS Animals — matrix #90 PARTIAL (count only; economy in Agent D)."""

    model_config = ConfigDict(extra="forbid")

    owned_animal_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    total_animal_rows: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class ApparelStoresSlice(BaseModel):
    """COLONY_SYSTEMS Apparel — matrix #91 PARTIAL."""

    model_config = ConfigDict(extra="forbid")

    apparel_thing_count: ProvenancedInt = Field(default_factory=ProvenancedInt)
    notes: list[str] = Field(default_factory=list)


class DrugsSlice(BaseModel):
    """COLONY_SYSTEMS Drugs — matrix #92 NEEDS_PROBE."""

    model_config = ConfigDict(extra="forbid")

    stock_status: str = "UNKNOWN"
    provenance: FieldProvenance = FieldProvenance.UNKNOWN
    notes: list[str] = Field(
        default_factory=lambda: [
            "Colony drug stocks not artifacted; NEEDS_LIVE_PROBE per matrix #92."
        ]
    )


class SchedulesSlice(BaseModel):
    """COLONY_SYSTEMS Schedules — matrix #94 NEEDS_PROBE (Agent H SchedulePlan)."""

    model_config = ConfigDict(extra="forbid")

    status: str = "NEEDS_PROBE"
    provenance: FieldProvenance = FieldProvenance.NEEDS_PROBE
    notes: list[str] = Field(
        default_factory=lambda: [
            "GET /api/v1/time-assignments unprobed; see intelligence.models.calendar.SchedulePlan / analyze_schedules."
        ]
    )


class ColonySystemsDossier(BaseModel):
    """COLONY_SYSTEMS slices not nested under EconomyDossier."""

    model_config = ConfigDict(extra="forbid")

    observation_tick: int = 0
    mood: MoodSlice = Field(default_factory=MoodSlice)
    housing: HousingSlice = Field(default_factory=HousingSlice)
    temperature: TemperatureSlice = Field(default_factory=TemperatureSlice)
    research: ResearchSlice = Field(default_factory=ResearchSlice)
    rooms: RoomsSlice = Field(default_factory=RoomsSlice)
    policies: PolicyIdsSlice = Field(default_factory=PolicyIdsSlice)
    animals: AnimalsSystemSlice = Field(default_factory=AnimalsSystemSlice)
    apparel: ApparelStoresSlice = Field(default_factory=ApparelStoresSlice)
    drugs: DrugsSlice = Field(default_factory=DrugsSlice)
    schedules: SchedulesSlice = Field(default_factory=SchedulesSlice)
    degraded: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
