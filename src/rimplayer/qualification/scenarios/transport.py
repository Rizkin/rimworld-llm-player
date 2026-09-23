"""Qualification-only transport for scenario setup/cleanup. Not ActionExecutor."""

from __future__ import annotations

from typing import Any

from rimplayer.logging import get_logger
from rimplayer.models import TransportCategory, TransportResult
from rimplayer.qualification.scenarios.combat_waves_contract import (
    CLEAR_MANHUNTERS_METHOD,
    CLEAR_MANHUNTERS_ROUTE,
)
from rimplayer.qualification.scenarios.contract import INCIDENT_TRIGGER_METHOD, INCIDENT_TRIGGER_ROUTE
from rimplayer.qualification.scenarios.dto import (
    ClearManhuntersRequest,
    ClearRaidRequest,
    ClearTemperatureRequest,
    CreatePowerFixtureRequest,
    CreateTemperatureShelterFixtureRequest,
    DestroyPowerFixtureRequest,
    DestroyTemperatureShelterFixtureRequest,
    DisablePowerSourceRequest,
    FireExtinguishRequest,
    FireIgniteRequest,
    FoodDepleteRequest,
    InjureRequest,
    RestorePowerSourceRequest,
    SetTemperatureRequest,
    TriggerIncidentRequest,
)
from rimplayer.qualification.scenarios.fire_contract import (
    EXTINGUISH_FIRE_METHOD,
    EXTINGUISH_FIRE_ROUTE,
    FIRE_METHOD,
    FIRE_ROUTE,
    LIST_FIRES_ROUTE,
)
from rimplayer.qualification.scenarios.food_contract import (
    FOOD_DEPLETE_METHOD,
    FOOD_DEPLETE_ROUTE,
)
from rimplayer.qualification.scenarios.guards import ScenarioGuardError, assert_scenario_allowed
from rimplayer.qualification.scenarios.injury_contract import INJURE_METHOD, INJURE_ROUTE
from rimplayer.qualification.scenarios.power_contract import POWER_INFO_ROUTE
from rimplayer.qualification.scenarios.power_dto import (
    BUILDING_POWER_METHOD,
    BUILDING_POWER_ROUTE,
    CREATE_POWER_FIXTURE_METHOD,
    CREATE_POWER_FIXTURE_ROUTE,
    DESTROY_POWER_FIXTURE_METHOD,
    DESTROY_POWER_FIXTURE_ROUTE,
)
from rimplayer.qualification.scenarios.temperature_contract import (
    CLEAR_TEMPERATURE_METHOD,
    CLEAR_TEMPERATURE_ROUTE,
    SET_TEMPERATURE_METHOD,
    SET_TEMPERATURE_ROUTE,
)
from rimplayer.qualification.scenarios.temperature_dto import (
    CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD,
    CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
    DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD,
    DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
)
from rimplayer.transport import Transport

log = get_logger(__name__)

SETUP_LOG_TAG = "TEST_SCENARIO_SETUP"
CLEANUP_LOG_TAG = "TEST_SCENARIO_CLEANUP"
# Never emit PLAYER_ACTION from this transport.

CLEAR_RAID_METHOD = "POST"
CLEAR_RAID_ROUTE = "/api/extensions/rimplayer-test/clear-raid"
TEST_EXT_HEALTH_ROUTE = "/api/extensions/rimplayer-test/health"
LORDS_ROUTE = "/api/v1/lords"


class QualificationScenarioTransport:
    """Narrow typed API: trigger_raid + clear_raid + injure + fire. No generic request()."""

    def __init__(self, transport: Transport, settings: Any) -> None:
        self._transport = transport
        self._settings = settings
        self.setup_calls: list[dict[str, Any]] = []
        self.cleanup_calls: list[dict[str, Any]] = []
        self.last_result: TransportResult | None = None

    async def trigger_raid(self, request: TriggerIncidentRequest) -> TransportResult:
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s name=%s map_id=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            INCIDENT_TRIGGER_METHOD,
            INCIDENT_TRIGGER_ROUTE,
            body.get("name"),
            body.get("map_id"),
        )
        result = await self._transport.request(
            INCIDENT_TRIGGER_METHOD,
            INCIDENT_TRIGGER_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": INCIDENT_TRIGGER_METHOD,
                "route": INCIDENT_TRIGGER_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"incident trigger failed: {result.category}",
            )
        return result

    async def probe_cleanup_capability(self) -> dict[str, Any]:
        """GET test-extension health. Missing route → BLOCKED_CLEANUP_CAPABILITY."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request("GET", TEST_EXT_HEALTH_ROUTE)
        data = result.envelope.data if result.envelope else None
        return {
            "ok": result.ok,
            "http_status": result.http_status,
            "route": TEST_EXT_HEALTH_ROUTE,
            "error_message": result.error_message,
            "body": data if isinstance(data, dict) else None,
        }

    async def fetch_raid_lords(self, *, map_id: int = 0) -> list[dict[str, Any]]:
        """Read-only GET /lords for tracking hostiles created by this trigger."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request(
            "GET",
            LORDS_ROUTE,
            query={"map_id": map_id},
        )
        data = result.envelope.data if result.envelope else None
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            lords = data.get("lords") or data.get("data") or []
            if isinstance(lords, list):
                return [item for item in lords if isinstance(item, dict)]
        return []

    async def clear_raid(self, request: ClearRaidRequest) -> TransportResult:
        """TEST-ONLY: despawn tracked hostiles. Logged TEST_SCENARIO_CLEANUP, not PLAYER_ACTION."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        if not body["pawn_thing_ids"] and not body["pawn_ids"] and not body["lord_load_ids"]:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                "clear_raid requires tracked pawn_thing_ids, pawn_ids, or lord_load_ids",
            )
        log.info(
            "%s method=%s route=%s pawns=%s lords=%s (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            CLEAR_RAID_METHOD,
            CLEAR_RAID_ROUTE,
            len(body["pawn_thing_ids"]) + len(body["pawn_ids"]),
            len(body["lord_load_ids"]),
        )
        result = await self._transport.request(
            CLEAR_RAID_METHOD,
            CLEAR_RAID_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": CLEAR_RAID_METHOD,
                "route": CLEAR_RAID_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message or f"clear_raid failed: {result.category}",
            )
        return result

    async def probe_injure_capability(self) -> dict[str, Any]:
        """GET test-extension health; require injure in capability list."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request("GET", TEST_EXT_HEALTH_ROUTE)
        data = result.envelope.data if result.envelope else None
        body = data if isinstance(data, dict) else None
        caps: list[str] = []
        if isinstance(body, dict):
            raw_list = body.get("capabilities")
            if isinstance(raw_list, list):
                caps = [str(item) for item in raw_list]
            cap = str(body.get("capability") or "")
            if cap:
                caps.extend(part.strip() for part in cap.split(",") if part.strip())
        has_injure = "injure" in {c.lower() for c in caps}
        return {
            "ok": bool(result.ok and has_injure),
            "http_status": result.http_status,
            "route": TEST_EXT_HEALTH_ROUTE,
            "error_message": result.error_message,
            "body": body,
            "has_injure": has_injure,
        }

    async def injure_colonist(self, request: InjureRequest) -> TransportResult:
        """TEST-ONLY: add one moderate bleed. Logged TEST_SCENARIO_SETUP, not PLAYER_ACTION."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s pawn_id=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            INJURE_METHOD,
            INJURE_ROUTE,
            body.get("pawn_id"),
        )
        result = await self._transport.request(
            INJURE_METHOD,
            INJURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": INJURE_METHOD,
                "route": INJURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"injure failed: {result.category}",
            )
        return result

    async def probe_fire_capability(self) -> dict[str, Any]:
        """GET test-extension health; require fire in capability list."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request("GET", TEST_EXT_HEALTH_ROUTE)
        data = result.envelope.data if result.envelope else None
        body = data if isinstance(data, dict) else None
        caps: list[str] = []
        if isinstance(body, dict):
            raw_list = body.get("capabilities")
            if isinstance(raw_list, list):
                caps = [str(item) for item in raw_list]
            cap = str(body.get("capability") or "")
            if cap:
                caps.extend(part.strip() for part in cap.split(",") if part.strip())
        lowered = {c.lower() for c in caps}
        has_fire = "fire" in lowered
        has_extinguish = "extinguish-fire" in lowered
        return {
            "ok": bool(result.ok and has_fire),
            "http_status": result.http_status,
            "route": TEST_EXT_HEALTH_ROUTE,
            "error_message": result.error_message,
            "body": body,
            "has_fire": has_fire,
            "has_extinguish": has_extinguish,
        }

    async def fetch_fires(self, *, map_id: int = 0) -> list[dict[str, Any]]:
        """Read-only GET test-extension fires (map/things omits Fire)."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request(
            "GET",
            LIST_FIRES_ROUTE,
            query={"map_id": map_id},
        )
        data = result.envelope.data if result.envelope else None
        if isinstance(data, dict):
            rows = data.get("fires") or []
            if isinstance(rows, list):
                return [item for item in rows if isinstance(item, dict)]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        return []

    async def ignite_fire(self, request: FireIgniteRequest) -> TransportResult:
        """TEST-ONLY: start one small fire. Logged TEST_SCENARIO_SETUP, not PLAYER_ACTION."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s cell=(%s,%s) (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            FIRE_METHOD,
            FIRE_ROUTE,
            body.get("x"),
            body.get("z"),
        )
        result = await self._transport.request(
            FIRE_METHOD,
            FIRE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": FIRE_METHOD,
                "route": FIRE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"fire ignite failed: {result.category}",
            )
        return result

    async def extinguish_fire(self, request: FireExtinguishRequest) -> TransportResult:
        """TEST-ONLY: extinguish fire at one cell. Logged TEST_SCENARIO_CLEANUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s cell=(%s,%s) (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            EXTINGUISH_FIRE_METHOD,
            EXTINGUISH_FIRE_ROUTE,
            body.get("x"),
            body.get("z"),
        )
        result = await self._transport.request(
            EXTINGUISH_FIRE_METHOD,
            EXTINGUISH_FIRE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": EXTINGUISH_FIRE_METHOD,
                "route": EXTINGUISH_FIRE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message or f"extinguish-fire failed: {result.category}",
            )
        return result

    def _capability_tokens(self, body: dict[str, Any] | None) -> set[str]:
        caps: list[str] = []
        if isinstance(body, dict):
            raw_list = body.get("capabilities")
            if isinstance(raw_list, list):
                caps = [str(item) for item in raw_list]
            cap = str(body.get("capability") or "")
            if cap:
                caps.extend(part.strip() for part in cap.split(",") if part.strip())
        return {c.lower() for c in caps}

    async def probe_food_capability(self) -> dict[str, Any]:
        """GET test-extension health; require food-deplete in capability list."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request("GET", TEST_EXT_HEALTH_ROUTE)
        data = result.envelope.data if result.envelope else None
        body = data if isinstance(data, dict) else None
        lowered = self._capability_tokens(body)
        has_food = "food-deplete" in lowered
        return {
            "ok": bool(result.ok and has_food),
            "http_status": result.http_status,
            "route": TEST_EXT_HEALTH_ROUTE,
            "error_message": result.error_message,
            "body": body,
            "has_food_deplete": has_food,
        }

    async def deplete_food(self, request: FoodDepleteRequest) -> TransportResult:
        """TEST-ONLY: remove cooked meals + non-lethal hunger nudge. Not PLAYER_ACTION."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s map_id=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            FOOD_DEPLETE_METHOD,
            FOOD_DEPLETE_ROUTE,
            body.get("map_id"),
        )
        result = await self._transport.request(
            FOOD_DEPLETE_METHOD,
            FOOD_DEPLETE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": FOOD_DEPLETE_METHOD,
                "route": FOOD_DEPLETE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"food-deplete failed: {result.category}",
            )
        return result

    async def clear_manhunters(self, request: ClearManhuntersRequest) -> TransportResult:
        """TEST-ONLY: despawn manhunter-state pawns. Logged TEST_SCENARIO_CLEANUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s pawns=%s (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            CLEAR_MANHUNTERS_METHOD,
            CLEAR_MANHUNTERS_ROUTE,
            len(body["pawn_thing_ids"]) + len(body["pawn_ids"]),
        )
        result = await self._transport.request(
            CLEAR_MANHUNTERS_METHOD,
            CLEAR_MANHUNTERS_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": CLEAR_MANHUNTERS_METHOD,
                "route": CLEAR_MANHUNTERS_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message or f"clear_manhunters failed: {result.category}",
            )
        return result

    async def probe_temperature_capability(self) -> dict[str, Any]:
        """GET test-extension health; require set-temperature."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request("GET", TEST_EXT_HEALTH_ROUTE)
        data = result.envelope.data if result.envelope else None
        body = data if isinstance(data, dict) else None
        lowered = self._capability_tokens(body)
        has_set = "set-temperature" in lowered
        has_clear = "clear-temperature" in lowered
        has_shelter = "create-temperature-shelter-fixture" in lowered
        return {
            "ok": bool(result.ok and has_set),
            "http_status": result.http_status,
            "route": TEST_EXT_HEALTH_ROUTE,
            "error_message": result.error_message,
            "body": body,
            "has_set_temperature": has_set,
            "has_clear_temperature": has_clear,
            "has_temperature_shelter_fixture": has_shelter,
        }

    async def set_temperature(self, request: SetTemperatureRequest) -> TransportResult:
        """TEST-ONLY: force outdoor/ambient map °C. Logged TEST_SCENARIO_SETUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s temp=%s mode=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            SET_TEMPERATURE_METHOD,
            SET_TEMPERATURE_ROUTE,
            body.get("temperature_c"),
            body.get("mode"),
        )
        result = await self._transport.request(
            SET_TEMPERATURE_METHOD,
            SET_TEMPERATURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": SET_TEMPERATURE_METHOD,
                "route": SET_TEMPERATURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"set-temperature failed: {result.category}",
            )
        return result

    async def clear_temperature(self, request: ClearTemperatureRequest) -> TransportResult:
        """TEST-ONLY: restore ambient temperature. Logged TEST_SCENARIO_CLEANUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s temp=%s (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            CLEAR_TEMPERATURE_METHOD,
            CLEAR_TEMPERATURE_ROUTE,
            body.get("temperature_c"),
        )
        result = await self._transport.request(
            CLEAR_TEMPERATURE_METHOD,
            CLEAR_TEMPERATURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": CLEAR_TEMPERATURE_METHOD,
                "route": CLEAR_TEMPERATURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message or f"clear-temperature failed: {result.category}",
            )
        return result

    async def create_temperature_shelter_fixture(
        self, request: CreateTemperatureShelterFixtureRequest
    ) -> TransportResult:
        """TEST-ONLY: spawn reachable bed for safe Goto path. Logged TEST_SCENARIO_SETUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s map_id=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD,
            CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
            body.get("map_id"),
        )
        result = await self._transport.request(
            CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD,
            CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": CREATE_TEMPERATURE_SHELTER_FIXTURE_METHOD,
                "route": CREATE_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message
                or f"create-temperature-shelter-fixture failed: {result.category}",
            )
        return result

    async def destroy_temperature_shelter_fixture(
        self, request: DestroyTemperatureShelterFixtureRequest
    ) -> TransportResult:
        """TEST-ONLY: despawn shelter fixture. Logged TEST_SCENARIO_CLEANUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s bed=%s (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD,
            DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
            body.get("bed_building_id"),
        )
        result = await self._transport.request(
            DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD,
            DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": DESTROY_TEMPERATURE_SHELTER_FIXTURE_METHOD,
                "route": DESTROY_TEMPERATURE_SHELTER_FIXTURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message
                or f"destroy-temperature-shelter-fixture failed: {result.category}",
            )
        return result

    async def create_power_fixture(self, request: CreatePowerFixtureRequest) -> TransportResult:
        """TEST-ONLY: spawn tiny source+consumer. Logged TEST_SCENARIO_SETUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s map_id=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            CREATE_POWER_FIXTURE_METHOD,
            CREATE_POWER_FIXTURE_ROUTE,
            body.get("map_id"),
        )
        result = await self._transport.request(
            CREATE_POWER_FIXTURE_METHOD,
            CREATE_POWER_FIXTURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": CREATE_POWER_FIXTURE_METHOD,
                "route": CREATE_POWER_FIXTURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"create-power-fixture failed: {result.category}",
            )
        return result

    async def destroy_power_fixture(self, request: DestroyPowerFixtureRequest) -> TransportResult:
        """TEST-ONLY: despawn fixture buildings. Logged TEST_SCENARIO_CLEANUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s source=%s consumer=%s (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            DESTROY_POWER_FIXTURE_METHOD,
            DESTROY_POWER_FIXTURE_ROUTE,
            body.get("source_building_id"),
            body.get("consumer_building_id"),
        )
        result = await self._transport.request(
            DESTROY_POWER_FIXTURE_METHOD,
            DESTROY_POWER_FIXTURE_ROUTE,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": DESTROY_POWER_FIXTURE_METHOD,
                "route": DESTROY_POWER_FIXTURE_ROUTE,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message or f"destroy-power-fixture failed: {result.category}",
            )
        return result

    async def disable_power_source(self, request: DisablePowerSourceRequest) -> TransportResult:
        """TEST-ONLY setup: POST building/power powerOn=false. Not ActionExecutor."""
        assert_scenario_allowed(self._settings, require_cli=True)
        query = request.to_rimapi_query()
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s buildingId=%s powerOn=%s (not PLAYER_ACTION)",
            SETUP_LOG_TAG,
            BUILDING_POWER_METHOD,
            BUILDING_POWER_ROUTE,
            query.get("buildingId"),
            query.get("powerOn"),
        )
        result = await self._transport.request(
            BUILDING_POWER_METHOD,
            BUILDING_POWER_ROUTE,
            query=query,
            json_body=body,
        )
        self.last_result = result
        self.setup_calls.append(
            {
                "tag": SETUP_LOG_TAG,
                "method": BUILDING_POWER_METHOD,
                "route": BUILDING_POWER_ROUTE,
                "query": query,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_TRIGGER_REJECTED",
                result.error_message or f"disable_power_source failed: {result.category}",
            )
        return result

    async def restore_power_source(self, request: RestorePowerSourceRequest) -> TransportResult:
        """TEST-ONLY cleanup: re-enable flickable source. Logged TEST_SCENARIO_CLEANUP."""
        assert_scenario_allowed(self._settings, require_cli=True)
        query = request.to_rimapi_query()
        body = request.to_rimapi_body()
        log.info(
            "%s method=%s route=%s buildingId=%s powerOn=%s (not PLAYER_ACTION)",
            CLEANUP_LOG_TAG,
            BUILDING_POWER_METHOD,
            BUILDING_POWER_ROUTE,
            query.get("buildingId"),
            query.get("powerOn"),
        )
        result = await self._transport.request(
            BUILDING_POWER_METHOD,
            BUILDING_POWER_ROUTE,
            query=query,
            json_body=body,
        )
        self.last_result = result
        self.cleanup_calls.append(
            {
                "tag": CLEANUP_LOG_TAG,
                "method": BUILDING_POWER_METHOD,
                "route": BUILDING_POWER_ROUTE,
                "query": query,
                "body": body,
                "category": (
                    result.category.value
                    if isinstance(result.category, TransportCategory)
                    else str(result.category)
                ),
                "http_status": result.http_status,
                "ok": result.ok,
                "error_message": result.error_message,
            }
        )
        if not result.ok:
            raise ScenarioGuardError(
                "SCENARIO_CLEANUP_REJECTED",
                result.error_message or f"restore_power_source failed: {result.category}",
            )
        return result

    async def fetch_power_info(self, *, map_id: int = 0) -> dict[str, Any] | None:
        """Read-only GET /map/power/info for setup verification overlays."""
        assert_scenario_allowed(self._settings, require_cli=True)
        result = await self._transport.request(
            "GET",
            POWER_INFO_ROUTE,
            query={"map_id": map_id},
        )
        data = result.envelope.data if result.envelope else None
        return data if isinstance(data, dict) else None

    # Intentionally no request() / post() / generic JSON helpers.
    # Never: medical_tend, bed_rest, set_draft undraft, pawn/edit/health, firefighting jobs.
