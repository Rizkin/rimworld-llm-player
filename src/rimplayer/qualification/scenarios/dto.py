"""Strict DTOs for qualification scenario setup only. Not production AllowedMutation."""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr

from rimplayer.models import StrictDto
from rimplayer.qualification.scenarios.contract import (
    DEFAULT_MAP_ID,
    DEFAULT_RAID_FACTION,
    DEFAULT_RAID_POINTS,
    RAID_ENEMY_DEF,
)


class ScenarioIncidentParms(StrictDto):
    """Documented IncidentParmsDto subset used for a hostile raid trigger."""

    model_config = ConfigDict(extra="forbid", strict=True)

    points: StrictFloat = Field(default=DEFAULT_RAID_POINTS)
    forced: StrictBool = True
    faction: StrictStr = DEFAULT_RAID_FACTION
    send_letter: StrictBool = True
    custom_letter_label: StrictStr | None = None
    custom_letter_text: StrictStr | None = None
    raid_strategy: StrictStr | None = None
    raid_arrival_mode: StrictStr | None = None


class TriggerIncidentRequest(StrictDto):
    """Matches TriggerIncidentRequestDto JSON (snake_case as in Bruno).

    map_id is a string in the upstream C# DTO — do not coerce to int here.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    name: StrictStr = RAID_ENEMY_DEF
    map_id: StrictStr = DEFAULT_MAP_ID
    incident_parms: ScenarioIncidentParms = Field(default_factory=ScenarioIncidentParms)

    def to_rimapi_body(self) -> dict[str, Any]:
        parms = self.incident_parms.model_dump(exclude_none=True)
        return {"name": self.name, "map_id": self.map_id, "incident_parms": parms}


class ClearRaidRequest(StrictDto):
    """Test-only clear-raid body for /api/extensions/rimplayer-test/clear-raid.

    Removes only tracked hostile pawns from this scenario trigger. Not an
    ActionExecutor / production allowlist mutation.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    pawn_thing_ids: list[StrictStr] = Field(default_factory=list)
    pawn_ids: list[StrictInt] = Field(default_factory=list)
    lord_load_ids: list[StrictInt] = Field(default_factory=list)

    def to_rimapi_body(self) -> dict[str, Any]:
        return {
            "map_id": self.map_id,
            "pawn_thing_ids": list(self.pawn_thing_ids),
            "pawn_ids": list(self.pawn_ids),
            "lord_load_ids": list(self.lord_load_ids),
        }


class InjureRequest(StrictDto):
    """Test-only injure body for /api/extensions/rimplayer-test/injure.

    Creates one moderate non-lethal bleed on a colonist. Not an ActionExecutor
    / production allowlist mutation.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    pawn_id: StrictInt
    map_id: StrictInt = 0

    def to_rimapi_body(self) -> dict[str, Any]:
        return {"pawn_id": int(self.pawn_id), "map_id": int(self.map_id)}


class FireIgniteRequest(StrictDto):
    """Test-only ignite body for /api/extensions/rimplayer-test/fire."""

    model_config = ConfigDict(extra="forbid", strict=True)

    x: StrictInt
    z: StrictInt
    map_id: StrictInt = 0
    size: StrictFloat = 0.5

    def to_rimapi_body(self) -> dict[str, Any]:
        return {
            "map_id": int(self.map_id),
            "x": int(self.x),
            "z": int(self.z),
            "size": float(self.size),
        }


class FireExtinguishRequest(StrictDto):
    """Test-only extinguish-this-fire body (cleanup only)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    x: StrictInt
    z: StrictInt
    map_id: StrictInt = 0

    def to_rimapi_body(self) -> dict[str, Any]:
        return {"map_id": int(self.map_id), "x": int(self.x), "z": int(self.z)}


# --- Survival-pack DTOs (re-export / promote from scenario modules) ---

from rimplayer.qualification.scenarios.combat_waves_dto import (  # noqa: E402
    ClearManhuntersRequest,
)
from rimplayer.qualification.scenarios.food_contract import (  # noqa: E402
    FoodDepleteRequest,
)
from rimplayer.qualification.scenarios.power_dto import (  # noqa: E402
    CreatePowerFixtureRequest,
    DestroyPowerFixtureRequest,
    DisablePowerSourceRequest,
    RestorePowerSourceRequest,
)
from rimplayer.qualification.scenarios.temperature_dto import (  # noqa: E402
    CLEAR_AMBIENT_C,
    COLD_EMERGENCY_C,
    HEAT_EMERGENCY_C,
    ClearTemperatureRequest,
    CreateTemperatureShelterFixtureRequest,
    DestroyTemperatureShelterFixtureRequest,
    SetTemperatureRequest,
)

__all__ = [
    "ScenarioIncidentParms",
    "TriggerIncidentRequest",
    "ClearRaidRequest",
    "InjureRequest",
    "FireIgniteRequest",
    "FireExtinguishRequest",
    "FoodDepleteRequest",
    "ClearManhuntersRequest",
    "SetTemperatureRequest",
    "ClearTemperatureRequest",
    "CreateTemperatureShelterFixtureRequest",
    "DestroyTemperatureShelterFixtureRequest",
    "HEAT_EMERGENCY_C",
    "COLD_EMERGENCY_C",
    "CLEAR_AMBIENT_C",
    "DisablePowerSourceRequest",
    "RestorePowerSourceRequest",
    "CreatePowerFixtureRequest",
    "DestroyPowerFixtureRequest",
]
