"""Strict DTOs for SCENARIO-05 temperature setup only. Not production AllowedMutation.

Coordinator must also register these in shared dto.py / transport once the
rimplayer-test set-temperature extension lands. Local copies keep the
temperature module unit-testable without editing shared files.
"""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, StrictFloat, StrictInt, StrictStr

from rimplayer.models import StrictDto

# Non-lethal heat: above derived emergency threshold (>=50) but not instant-kill.
HEAT_EMERGENCY_C = 55.0
# Optional cold subcase: below derived emergency threshold (<= -10).
COLD_EMERGENCY_C = -15.0
# Restore ambient after clear (or rely on baseline reload).
CLEAR_AMBIENT_C = 21.0


class SetTemperatureRequest(StrictDto):
    """Test-only body for /api/extensions/rimplayer-test/set-temperature.

    Forces outdoor/ambient map temperature for qualification. Not an
    ActionExecutor / production allowlist mutation. Never god-mode health edit.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    temperature_c: StrictFloat
    mode: StrictStr = Field(default="heat")

    def to_rimapi_body(self) -> dict[str, Any]:
        return {
            "map_id": int(self.map_id),
            "temperature_c": float(self.temperature_c),
            "mode": str(self.mode),
        }


class ClearTemperatureRequest(StrictDto):
    """Test-only clear/restore ambient for cleanup (optional; baseline reload OK)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    temperature_c: StrictFloat = CLEAR_AMBIENT_C

    def to_rimapi_body(self) -> dict[str, Any]:
        return {
            "map_id": int(self.map_id),
            "temperature_c": float(self.temperature_c),
            "mode": "clear",
        }


# Test-extension shelter fixture (never ActionExecutor; on FORBIDDEN_ROUTES).
CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD = "POST"
CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE = (
    "/api/extensions/rimplayer-test/create-temperature-shelter-fixture"
)
DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD = "POST"
DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE = (
    "/api/extensions/rimplayer-test/destroy-temperature-shelter-fixture"
)


class CreateTemperatureShelterFixtureRequest(StrictDto):
    """TEST-ONLY: spawn one reachable bed/sleeping spot as a known safer cell.

    Maps to POST .../create-temperature-shelter-fixture.
    Production only observes the resulting buildings; never ActionExecutor.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0

    def to_rimapi_body(self) -> dict[str, Any]:
        return {"map_id": int(self.map_id)}


class DestroyTemperatureShelterFixtureRequest(StrictDto):
    """TEST-ONLY: despawn shelter-fixture buildings. Baseline reload also clears."""

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    bed_building_id: StrictInt | None = None

    def to_rimapi_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"map_id": int(self.map_id)}
        if self.bed_building_id is not None:
            body["bed_building_id"] = int(self.bed_building_id)
        return body
