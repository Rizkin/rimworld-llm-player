"""Documented POST /api/v1/incident/trigger contract from installed RIMAPI.

Sources (precedence: installed mod docs + Bruno + upstream C# DTO):
1. D:\\Games\\RimWorld\\Mods\\RIMAPI\\docs\\_api_macroses\\controllers\\GameEventsController.yml
2. Upstream Bruno: tests/bruno_api_collection/GameEvents/Trigger.yml
3. Upstream C#: TriggerIncidentRequestDto / IncidentParmsDto in GameEventsDto.cs

Live TriggerIncident uses Find.CurrentMap as the incident target (MapId is on the
request DTO and documented in Bruno, but the installed service path targets CurrentMap).
A playing colony's CurrentMap is the home map — sufficient for a hostile home-map raid.
"""

from __future__ import annotations

from typing import Any

INCIDENT_TRIGGER_ROUTE = "/api/v1/incident/trigger"
INCIDENT_TRIGGER_METHOD = "POST"

# Exact DefName from Bruno + docs yaml for a hostile raid.
RAID_ENEMY_DEF = "RaidEnemy"

# Documented request body fields (snake_case as in Bruno JSON).
# map_id is a string in TriggerIncidentRequestDto (C#), not an int.
CONTRACT_SOURCE_PATHS = (
    r"D:\Games\RimWorld\Mods\RIMAPI\docs\_api_macroses\controllers\GameEventsController.yml",
    "https://github.com/IlyaChichkov/RIMAPI/blob/master/tests/bruno_api_collection/GameEvents/Trigger.yml",
    "https://github.com/IlyaChichkov/RIMAPI/blob/master/Source/RIMAPI/RimworldRestApi/Models/Game/GameEventsDto.cs",
)

# Smallest documented hostile raid: Bruno example uses points=300; we keep the same
# field set with a lower points value still within the documented IncidentParmsDto.
DEFAULT_RAID_POINTS = 100.0
DEFAULT_RAID_FACTION = "Pirate"
DEFAULT_MAP_ID = "0"

BRUNO_EXAMPLE_BODY: dict[str, Any] = {
    "name": "RaidEnemy",
    "map_id": "0",
    "incident_parms": {
        "points": 300.0,
        "forced": True,
        "faction": "Pirate",
        "send_letter": True,
        "custom_letter_label": "API Raid Test",
        "custom_letter_text": "Test raid triggered via API",
    },
}


def documented_raid_body(
    *,
    points: float = DEFAULT_RAID_POINTS,
    map_id: str = DEFAULT_MAP_ID,
    faction: str = DEFAULT_RAID_FACTION,
) -> dict[str, Any]:
    """Minimal documented hostile home-map raid body (subset of Bruno fields)."""
    return {
        "name": RAID_ENEMY_DEF,
        "map_id": map_id,
        "incident_parms": {
            "points": float(points),
            "forced": True,
            "faction": faction,
            "send_letter": True,
        },
    }


def contract_artifact() -> dict[str, Any]:
    return {
        "route": INCIDENT_TRIGGER_ROUTE,
        "method": INCIDENT_TRIGGER_METHOD,
        "dto": "TriggerIncidentRequestDto",
        "fields": {
            "name": "string (IncidentDef defName)",
            "map_id": "string (C# MapId; Bruno uses \"0\")",
            "incident_parms": "IncidentParmsDto (optional)",
        },
        "incident_parms_documented": [
            "points",
            "forced",
            "faction",
            "send_letter",
            "custom_letter_label",
            "custom_letter_text",
            "raid_strategy",
            "raid_arrival_mode",
        ],
        "hostile_raid_def": RAID_ENEMY_DEF,
        "home_map_note": (
            "Bruno includes map_id=\"0\"; TriggerIncident service uses Find.CurrentMap "
            "as the incident target. Playing colony CurrentMap is the home map."
        ),
        "sources": list(CONTRACT_SOURCE_PATHS),
        "bruno_example": BRUNO_EXAMPLE_BODY,
        "default_raid_body": documented_raid_body(),
        "capability": "SUFFICIENT",
    }
