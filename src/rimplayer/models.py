from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictBool, StrictInt, StrictStr, field_validator


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StrictDto(BaseModel):
    """Mutation request DTO. Unknown fields fail locally. IDs stay integers."""

    model_config = ConfigDict(extra="forbid", strict=True)


class TransportCategory(StrEnum):
    TRANSPORT_SUCCESS = "TRANSPORT_SUCCESS"
    API_FAILURE = "API_FAILURE"
    PARTIAL_ACCEPTANCE = "PARTIAL_ACCEPTANCE"
    NETWORK_FAILURE = "NETWORK_FAILURE"
    UNPARSEABLE_RESPONSE = "UNPARSEABLE_RESPONSE"
    UNKNOWN_RESULT = "UNKNOWN_RESULT"


class ActionClass(StrEnum):
    IMMEDIATE = "IMMEDIATE"
    DESIGNATION = "DESIGNATION"
    JOB = "JOB"
    LONG_RUNNING = "LONG_RUNNING"
    LIFECYCLE = "LIFECYCLE"


class ActionResult(StrEnum):
    SUCCESS = "SUCCESS"
    ACCEPTED_PENDING = "ACCEPTED_PENDING"
    ALREADY_SATISFIED = "ALREADY_SATISFIED"
    PARTIAL_ACCEPTANCE = "PARTIAL_ACCEPTANCE"
    DEFERRED = "DEFERRED"
    REJECTED = "REJECTED"
    FAILED_VERIFIED = "FAILED_VERIFIED"
    TIMED_OUT = "TIMED_OUT"
    UNKNOWN_RESULT = "UNKNOWN_RESULT"
    CAPABILITY_MISSING = "CAPABILITY_MISSING"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    INVALIDATED_BY_ROLLBACK = "INVALIDATED_BY_ROLLBACK"
    # Precondition: game paused with no known owner; map-progression action not posted.
    DEFERRED_PAUSED_UNKNOWN = "DEFERRED_PAUSED_UNKNOWN"


class Priority(StrEnum):
    P0_LIFECYCLE = "P0"
    P1_LETHAL = "P1"
    P2_COMBAT = "P2"
    P3_MEDICAL = "P3"
    P4_FIRE_STARVE_TEMP = "P4"
    P5_CRITICAL_INFRA = "P5"
    P6_DAY0 = "P6"
    P7_MAINTENANCE = "P7"
    P8_STRATEGIC = "P8"
    P9_OPTIONAL = "P9"


PRIORITY_RANK: dict[Priority, int] = {
    Priority.P0_LIFECYCLE: 0,
    Priority.P1_LETHAL: 1,
    Priority.P2_COMBAT: 2,
    Priority.P3_MEDICAL: 3,
    Priority.P4_FIRE_STARVE_TEMP: 4,
    Priority.P5_CRITICAL_INFRA: 5,
    Priority.P6_DAY0: 6,
    Priority.P7_MAINTENANCE: 7,
    Priority.P8_STRATEGIC: 8,
    Priority.P9_OPTIONAL: 9,
}


class EngineeringFailure(StrEnum):
    CONTROLLER_CRASH = "CONTROLLER_CRASH"
    RIMAPI_FAILURE = "RIMAPI_FAILURE"
    RIMWORLD_CRASH = "RIMWORLD_CRASH"
    MOD_CONFIGURATION_FAILURE = "MOD_CONFIGURATION_FAILURE"
    LIFECYCLE_BLOCK = "LIFECYCLE_BLOCK"
    UNHANDLED_DIALOG = "UNHANDLED_DIALOG"
    SAVE_FAILURE = "SAVE_FAILURE"
    SAVE_RECOVERY_FAILURE = "SAVE_RECOVERY_FAILURE"
    COMBAT_FAILURE = "COMBAT_FAILURE"
    STARVATION = "STARVATION"
    TEMPERATURE = "TEMPERATURE"
    MEDICAL = "MEDICAL"
    MENTAL_BREAK_CASCADE = "MENTAL_BREAK_CASCADE"
    RESOURCE_DEADLOCK = "RESOURCE_DEADLOCK"
    BAD_SPATIAL_PLAN = "BAD_SPATIAL_PLAN"
    BAD_WORK_POLICY = "BAD_WORK_POLICY"
    NEEDLE_BAD_STRATEGY = "NEEDLE_BAD_STRATEGY"
    NEEDLE_UNAVAILABLE = "NEEDLE_UNAVAILABLE"
    CLOUD_BAD_STRATEGY = "CLOUD_BAD_STRATEGY"
    CLOUD_UNAVAILABLE = "CLOUD_UNAVAILABLE"
    PLANNER_ROUTING_FAILURE = "PLANNER_ROUTING_FAILURE"
    COLONY_WIPE = "COLONY_WIPE"
    ENGINEERING_SIMULATION_STALLED = "ENGINEERING_SIMULATION_STALLED"
    OTHER_CLASSIFIED = "OTHER_CLASSIFIED"


class GameplayOutcome(StrEnum):
    HEALTHY_COLONY_PASS = "HEALTHY_COLONY_PASS"
    SURVIVAL_PASS = "SURVIVAL_PASS"
    COLONY_WIPE = "COLONY_WIPE"


class RunStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    GAMEPLAY = "GAMEPLAY"
    ENGINEERING = "ENGINEERING"


class EnvironmentClass(StrEnum):
    TEMPERATE = "TEMPERATE"
    HOT = "HOT"
    ARID = "ARID"
    COLD = "COLD"
    EXTREME_COLD = "EXTREME_COLD"
    LOW_FERTILITY = "LOW_FERTILITY"
    NO_PRACTICAL_FARMING = "NO_PRACTICAL_FARMING"
    WOOD_SCARCE = "WOOD_SCARCE"


class FoodBand(StrEnum):
    CRITICAL = "CRITICAL"
    LOW = "LOW"
    BUILD_BUFFER = "BUILD_BUFFER"
    STABLE = "STABLE"


class CombatPhase(StrEnum):
    NO_THREAT = "NO_THREAT"
    THREAT_DETECTED = "THREAT_DETECTED"
    PREPARE = "PREPARE"
    DRAFT = "DRAFT"
    RALLY = "RALLY"
    ENGAGE = "ENGAGE"
    THREAT_CLEAR = "THREAT_CLEAR"
    RECOVERY = "RECOVERY"


class LifecyclePhase(StrEnum):
    PROCESS_ABSENT = "PROCESS_ABSENT"
    PROCESS_PRESENT_API_ABSENT = "PROCESS_PRESENT_API_ABSENT"
    MAIN_MENU = "MAIN_MENU"
    WORLD_GENERATION = "WORLD_GENERATION"
    MAP_LOADED = "MAP_LOADED"
    API_HUNG = "API_HUNG"


class SessionProvenance(StrEnum):
    BOT_DISPOSABLE_TEST = "BOT_DISPOSABLE_TEST"
    PRODUCTION_RUN = "PRODUCTION_RUN"


class ApiEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")

    success: bool | None = None
    data: Any = None
    errors: list[Any] = Field(default_factory=list)
    warnings: list[Any] = Field(default_factory=list)
    timestamp: str | None = None


class TransportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: TransportCategory
    method: str
    route: str
    http_status: int | None = None
    envelope: ApiEnvelope | None = None
    raw_text: str | None = None
    error_message: str | None = None
    retried: bool = False
    is_mutation: bool = False
    # False only when the request provably never reached RIMAPI; None means unknown.
    request_delivered: bool | None = None

    @property
    def ok(self) -> bool:
        return self.category in {
            TransportCategory.TRANSPORT_SUCCESS,
            TransportCategory.PARTIAL_ACCEPTANCE,
        }

    @property
    def api_refused(self) -> bool:
        return self.category == TransportCategory.API_FAILURE


class IntVec3(StrictDto):
    x: StrictInt
    y: StrictInt = 0
    z: StrictInt


class DraftStatusRequest(StrictDto):
    pawn_id: StrictInt
    is_drafted: StrictBool


# WorkTypeDef defNames of the isolated profile (Core, Biotech, Anomaly Defs/WorkTypeDefs XML;
# Royalty and Ideology add none). Exact case: RIMAPI resolves the name as a defName.
WORK_TYPE_DEF_NAMES: frozenset[str] = frozenset(
    {
        "Firefighter",
        "Patient",
        "Doctor",
        "PatientBedRest",
        "Childcare",
        "BasicWorker",
        "Warden",
        "Handling",
        "Cooking",
        "Hunting",
        "Construction",
        "Growing",
        "Mining",
        "PlantCutting",
        "Smithing",
        "Tailoring",
        "Art",
        "Crafting",
        "Hauling",
        "Cleaning",
        "Research",
        "DarkStudy",
    }
)
WORK_PRIORITY_MIN = 0
WORK_PRIORITY_MAX = 4


class WorkPriorityRequest(StrictDto):
    id: StrictInt
    work: StrictStr
    priority: StrictInt = Field(ge=WORK_PRIORITY_MIN, le=WORK_PRIORITY_MAX)

    @field_validator("work")
    @classmethod
    def _work_type_def(cls, value: str) -> str:
        if value not in WORK_TYPE_DEF_NAMES:
            raise ValueError(f"work {value!r} is not a WorkTypeDef defName")
        return value


class EquipJobQuery(StrictDto):
    map_id: StrictInt
    pawn_id: StrictInt
    item_id: StrictInt


class PawnJobRequest(StrictDto):
    pawn_id: StrictInt
    job_def: Literal["Goto", "Equip", "AttackMelee", "AttackStatic", "Wait_Combat"]
    target_thing_id: StrictInt | None = None
    target_position: IntVec3 | None = None


class MedicalTendRequest(StrictDto):
    patient_pawn_id: StrictInt
    doctor_pawn_id: StrictInt | None = None


class BedRestRequest(StrictDto):
    patient_pawn_id: StrictInt
    bed_building_id: StrictInt | None = None


class StockpileCreateRequest(StrictDto):
    map_id: StrictInt
    point_a: IntVec3
    point_b: IntVec3
    name: StrictStr | None = None
    priority: StrictInt | None = None
    allowed_item_defs: list[StrictStr] | None = None
    allowed_item_categories: list[StrictStr] | None = None


class StockpileUpdateRequest(StrictDto):
    """RIMAPI UpdateStockpileRequestDto has no allowed_item_* fields; filter edits use
    add_/remove_item_* with unrestricted DefNames, so they stay unexposed."""

    zone_id: StrictInt
    name: StrictStr | None = None
    priority: StrictInt | None = None


class StockpileDeleteQuery(StrictDto):
    zone_id: StrictInt


class GrowingZoneCreateRequest(StrictDto):
    map_id: StrictInt
    point_a: IntVec3
    point_b: IntVec3
    plant_def: StrictStr | None = None
    name: StrictStr | None = None


class GrowingZoneCreateWireRequest(StrictDto):
    """ADR-V2_1-FOOD-THAW-02: RIMAPI CreateGrowingZoneRequestDto has no name; plant is an exact Core defName."""

    map_id: StrictInt
    point_a: IntVec3
    point_b: IntVec3
    plant_def: Literal["Plant_Potato", "Plant_Rice", "Plant_Corn"]


class BlueprintCell(StrictDto):
    def_name: StrictStr
    rel_x: StrictInt
    rel_z: StrictInt
    stuff_def_name: StrictStr | None = None
    rotation: StrictInt | None = None


class BlueprintPayload(StrictDto):
    width: StrictInt
    height: StrictInt
    floors: list[BlueprintCell] = Field(default_factory=list)
    buildings: list[BlueprintCell] = Field(default_factory=list)


class BlueprintPlaceRequest(StrictDto):
    map_id: StrictInt = 0
    position: IntVec3
    blueprint: BlueprintPayload


class ZoneCheckRequest(StrictDto):
    """Live POST /api/v1/builder/check-zone body uses a rectangle, not a cell list."""

    map_id: StrictInt = 0
    point_a: IntVec3
    point_b: IntVec3


class DesignateAreaRequest(StrictDto):
    map_id: StrictInt
    type: Literal["harvest", "hunt", "mine", "deconstruct"]
    point_a: IntVec3
    point_b: IntVec3


# BillRepeatModeDef defNames (Core Defs/Misc/BillDefs; no DLC adds any). RIMAPI resolves the
# name with DefDatabase.GetNamed(errorOnFail: false) and silently keeps the old mode on a miss.
BillRepeatMode = Literal["RepeatCount", "TargetCount", "Forever"]


class BillAddRequest(StrictDto):
    recipe_def_name: StrictStr
    repeat_mode: BillRepeatMode | None = None
    repeat_count: StrictInt | None = None
    suspended: StrictBool | None = None


class BillAddMealRequest(BillAddRequest):
    """ADR-V2_1-FOOD-THAW-02: RIMAPI does not check recipe-vs-table, so the recipe is allowlisted locally."""

    recipe_def_name: Literal["CookMealSimple"]


class BillAddQuery(StrictDto):
    """Query for POST /api/v1/buildings/bills/add (Bruno/playbook: building_id)."""

    building_id: StrictInt


class BillTargetQuery(StrictDto):
    """Query for PUT bill/update, PUT bill/suspend and DELETE bill/remove.

    RIMAPI reads both with RequestParser.GetIntParameter from the query string only;
    bill_id is the bill's loadID (the ``load_id`` of GET /api/v1/buildings/bills rows).
    """

    building_id: StrictInt
    bill_id: StrictInt


class BillUpdateRequest(StrictDto):
    """Subset of RIMAPI UpdateBillRequest; every field is optional there and on the wire."""

    repeat_mode: BillRepeatMode | None = None
    repeat_count: StrictInt | None = Field(default=None, ge=0)
    target_count: StrictInt | None = Field(default=None, ge=0)
    suspended: StrictBool | None = None


class BillSuspendRequest(StrictDto):
    suspended: StrictBool


class GameSpeedQuery(StrictDto):
    speed: Literal[0, 1, 2, 3]


class GameSaveRequest(StrictDto):
    """RIMAPI GameSaveRequestDto.FileName via SnakeCaseContractResolver."""

    file_name: StrictStr


class GameLoadRequest(StrictDto):
    """RIMAPI GameLoadRequestDto.FileName via SnakeCaseContractResolver."""

    file_name: StrictStr
    check_version: StrictBool = False
    skip_mod_mismatch: StrictBool = False


class GameStartRequest(StrictDto):
    storyteller_name: StrictStr
    difficulty_name: StrictStr
    map_size: StrictInt
    permadeath: StrictBool = False
    planet_coverage: float = 0.3
    world_seed: StrictStr | None = None
    starting_tile: StrictStr | None = None
    starting_season: StrictStr | None = None
    overall_rainfall: StrictInt | None = None
    overall_temperature: StrictInt | None = None
    overall_population: StrictInt | None = None
    landmark_density: StrictInt | None = None

    @field_validator("difficulty_name")
    @classmethod
    def _difficulty_name_is_def_name(cls, value: str) -> str:
        text = value.strip()
        if not text or " " in text:
            raise ValueError(
                "difficulty_name must be a DifficultyDef defName (e.g. Medium), not a display label"
            )
        return text


class WindowCloseRequest(StrictDto):
    window_types: list[StrictStr] | None = None
    force_pause_only: StrictBool = True


FACTION_INFO_DIALOG_TYPE = "Dialog_NodeTreeWithFactionInfo"


class FactionInfoDialogCloseRequest(StrictDto):
    """ADR-V2_1-DIALOGS-THAW-01: close only the native faction-info NodeTree dialog.

    RIMAPI matches window_types by case-insensitive substring and closes every force-pause
    window when the list is empty, so the full type name is the only legal entry.
    """

    window_types: list[Literal["Dialog_NodeTreeWithFactionInfo"]] = Field(min_length=1, max_length=1)
    force_pause_only: Literal[True] = True


class NameFactionRequest(StrictDto):
    name: StrictStr


class NameSettlementRequest(StrictDto):
    name: StrictStr
    settlement_id: StrictInt | None = None
    tile_id: StrictInt | None = None


class NameFactionAndSettlementRequest(StrictDto):
    faction_name: StrictStr
    settlement_name: StrictStr
    settlement_id: StrictInt | None = None
    tile_id: StrictInt | None = None


class ResearchTargetQuery(StrictDto):
    name: StrictStr


class BuildingPowerQuery(StrictDto):
    buildingId: StrictStr
    powerOn: StrictStr


class ForbiddenToggleRequest(StrictDto):
    """Upstream SetForbiddenRequestDto {ThingIds, MapId, Forbidden}; Bruno Things/Set Forbidden."""

    thing_ids: list[StrictInt]
    map_id: StrictInt
    forbidden: StrictBool


class JsonBoolBody(RootModel[StrictBool]):
    """RIMAPI JSON-root boolean body, e.g. POST run-in-background `--data true`."""


class EmptyJsonBody(StrictDto):
    pass


class VersionInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rimworld_version: str | None = None
    rimapi_version: str | None = None
    api_version: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class CacheEndpointReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: str
    cached: bool | None = None
    ttl: float | None = None
    immediate_verification_safe: bool | None = None
    realtime_alternative: str | None = None
