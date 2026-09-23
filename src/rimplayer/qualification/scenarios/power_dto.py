"""Strict DTOs for SCENARIO-08 power outage setup only. Not production AllowedMutation.

Coordinator must register disable/restore helpers on QualificationScenarioTransport
(and optionally promote these DTOs into scenarios/dto.py). Local copies keep the
power module unit-testable without editing shared files.
"""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, StrictBool, StrictInt, StrictStr

from rimplayer.models import StrictDto

# Documented RIMAPI query route (upstream MapController.SetBuildingPower).
BUILDING_POWER_METHOD = "POST"
BUILDING_POWER_ROUTE = "/api/v1/map/building/power"

# Test-extension fixture (never ActionExecutor; on FORBIDDEN_ROUTES).
CREATE_POWER_FIXTURE_METHOD = "POST"
CREATE_POWER_FIXTURE_ROUTE = "/api/extensions/rimplayer-test/create-power-fixture"
DESTROY_POWER_FIXTURE_METHOD = "POST"
DESTROY_POWER_FIXTURE_ROUTE = "/api/extensions/rimplayer-test/destroy-power-fixture"


class DisablePowerSourceRequest(StrictDto):
    """Test-harness body/query for disabling one flickable power source.

    Maps to POST /api/v1/map/building/power?buildingId=&powerOn=false.
    Not an ActionExecutor call — QualificationScenarioTransport only.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    building_id: StrictInt
    power_on: StrictBool = False
    map_id: StrictInt = 0
    def_name: StrictStr | None = None

    def to_rimapi_query(self) -> dict[str, str]:
        # Upstream RequestParser.GetIntParameter / GetBooleanParameter.
        return {
            "buildingId": str(int(self.building_id)),
            "powerOn": "true" if self.power_on else "false",
        }

    def to_rimapi_body(self) -> dict[str, Any]:
        # EmptyJsonBody on the allowlist; query carries the real params.
        return {}


class RestorePowerSourceRequest(StrictDto):
    """Cleanup: re-enable the same flickable source (or rely on baseline reload)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    building_id: StrictInt
    power_on: StrictBool = True
    map_id: StrictInt = 0

    def to_rimapi_query(self) -> dict[str, str]:
        return {
            "buildingId": str(int(self.building_id)),
            "powerOn": "true" if self.power_on else "false",
        }

    def to_rimapi_body(self) -> dict[str, Any]:
        return {}


class CreatePowerFixtureRequest(StrictDto):
    """TEST-ONLY: spawn one tiny generator + powered consumer.

    Maps to POST /api/extensions/rimplayer-test/create-power-fixture.
    Never ActionExecutor.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0

    def to_rimapi_body(self) -> dict[str, Any]:
        return {"map_id": int(self.map_id)}


class DestroyPowerFixtureRequest(StrictDto):
    """TEST-ONLY: despawn create-power-fixture buildings. Baseline reload also clears."""

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    source_building_id: StrictInt | None = None
    consumer_building_id: StrictInt | None = None

    def to_rimapi_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"map_id": int(self.map_id)}
        if self.source_building_id is not None:
            body["source_building_id"] = int(self.source_building_id)
        if self.consumer_building_id is not None:
            body["consumer_building_id"] = int(self.consumer_building_id)
        return body
