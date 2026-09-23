"""Combat-waves (manhunter ×2) contract for survival-pack combat scenario.

Precedence (no guessing):
1. Live: GET /api/v1/incidents/top lists AnimalInsanitySingle (ThreatSmall).
2. Documented: POST /api/v1/incident/trigger (IncidentDef name + optional
   IncidentParmsDto) — GameEventsController.yml lists Manhunters as threats;
   Bruno example uses RaidEnemy but the `name` field is any IncidentDef.
3. Cleanup: clear-raid skips Faction==null (manhunters) — see SHARED request
   for clear-manhunters. Never ActionExecutor.
"""

from __future__ import annotations

from typing import Any

from rimplayer.qualification.scenarios.contract import (
    INCIDENT_TRIGGER_METHOD,
    INCIDENT_TRIGGER_ROUTE,
)

# Live-observed ThreatSmall incident (artifacts/rimapi_live/events_endpoints_probe.json).
MANHUNTER_INCIDENT_DEF = "AnimalInsanitySingle"
# Small points; IncidentParmsDto.points is documented. Faction often ignored for animals.
DEFAULT_MANHUNTER_POINTS = 50.0
DEFAULT_MAP_ID = "0"

CLEAR_MANHUNTERS_METHOD = "POST"
CLEAR_MANHUNTERS_ROUTE = "/api/extensions/rimplayer-test/clear-manhunters"

CONTRACT_SOURCES = (
    "artifacts/rimapi_live/events_endpoints_probe.json (AnimalInsanitySingle)",
    r"D:\Games\RimWorld\Mods\RIMAPI\docs\_api_macroses\controllers\GameEventsController.yml",
    "src/rimplayer/qualification/scenarios/contract.py (incident/trigger)",
    "mods/RimPlayerBridge clear-raid skips Faction==null (manhunter gap)",
)


def documented_manhunter_body(
    *,
    points: float = DEFAULT_MANHUNTER_POINTS,
    map_id: str = DEFAULT_MAP_ID,
    name: str = MANHUNTER_INCIDENT_DEF,
) -> dict[str, Any]:
    """Minimal trigger body for a small animal-insanity / manhunter-class threat."""
    return {
        "name": name,
        "map_id": map_id,
        "incident_parms": {
            "points": float(points),
            "forced": True,
            "faction": "Pirate",
            "send_letter": True,
        },
    }


def clear_raid_handles_manhunters() -> bool:
    """False: ClearRaidEndpoints skips Faction==null / non-HostileTo player."""
    return False


def combat_waves_contract_artifact() -> dict[str, Any]:
    cleanup_ok = clear_raid_handles_manhunters()
    return {
        "scenario": "combat-waves",
        "scenario_id": "SCENARIO-06",
        "phases": [
            "manhunter_trigger",
            "production_draft",
            "test_cleanup",
            "production_stand_down",
            "second_threat",
            "production_redraft",
            "test_cleanup",
            "production_stand_down",
        ],
        "harness_drafts": False,
        "c11": "failed set_draft(true) must not block undraft (breaker_key on/off)",
        "idempotency": "wave N draft keys use :w{N}; prior-wave keys must not block wave2",
        "trigger": {
            "route": INCIDENT_TRIGGER_ROUTE,
            "method": INCIDENT_TRIGGER_METHOD,
            "incident_def": MANHUNTER_INCIDENT_DEF,
            "default_body": documented_manhunter_body(),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
            "note": (
                "AnimalInsanitySingle observed live on /incidents/top. "
                "enemies_count stays 0 for factionless manhunters; detect via "
                "threat_alerts / fresh wounds / hostile_presence."
            ),
        },
        "cleanup_clear_raid": {
            "handles_manhunters": cleanup_ok,
            "reason": (
                "clear-raid skips pawns with Faction==null or not HostileTo(player). "
                "Manhunter animals are typically factionless."
            ),
        },
        "chosen_cleanup_path": None if cleanup_ok else "rimplayer-test/clear-manhunters (proposed)",
        "clear_manhunters_extension": {
            "route": CLEAR_MANHUNTERS_ROUTE,
            "method": CLEAR_MANHUNTERS_METHOD,
            "dto": "ClearManhuntersRequest",
            "fields": {
                "map_id": "int (optional, 0=current)",
                "pawn_thing_ids": "list[str] optional",
                "pawn_ids": "list[int] optional",
            },
            "behavior": (
                "Destroy non-player pawns in MentalState Manhunter / ManhunterPermanent. "
                "If id lists empty, clear all such pawns on the map (qualification-only). "
                "Never touch player colonists."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_CLEANUP",
        },
        "capability": "SUFFICIENT_TRIGGER",
        "harness_capability": (
            "SUFFICIENT_CLEAR_RAID" if cleanup_ok else "NEEDS_CLEAR_MANHUNTERS_EXTENSION"
        ),
        "sources": list(CONTRACT_SOURCES),
    }
