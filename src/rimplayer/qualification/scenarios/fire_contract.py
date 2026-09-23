"""Fire ignition contract for SCENARIO-04.

Precedence (no guessing):
1. Installed / exported RIMAPI: no documented ignite or fire-create route
   (artifacts/rimapi_live/endpoints.json has no fire/ignite path; item/pawn spawn
   are FORBIDDEN god-mode).
2. Fallback: gated POST /api/extensions/rimplayer-test/fire (injure / clear-raid
   pattern) — never ActionExecutor.

Cleanup: optional narrow extinguish-this-fire on the same extension; otherwise
baseline reload. Cleanup is not controller success.
"""

from __future__ import annotations

from typing import Any

FIRE_METHOD = "POST"
FIRE_ROUTE = "/api/extensions/rimplayer-test/fire"
EXTINGUISH_FIRE_METHOD = "POST"
EXTINGUISH_FIRE_ROUTE = "/api/extensions/rimplayer-test/extinguish-fire"
LIST_FIRES_METHOD = "GET"
LIST_FIRES_ROUTE = "/api/extensions/rimplayer-test/fires"

# No documented RIMAPI player-action ignite. Spawn routes are god-mode forbidden.
RIMAPI_FIRE_SOURCES = (
    "artifacts/rimapi_live/endpoints.json",
    "src/rimplayer/authorization.py FORBIDDEN_ROUTES (item/pawn spawn)",
)


def rimapi_has_documented_ignite() -> bool:
    """False: live endpoints catalogue has no ignite / start-fire route."""
    return False


def fire_contract_artifact() -> dict[str, Any]:
    sufficient = rimapi_has_documented_ignite()
    return {
        "rimapi_ignite": {
            "documented": False,
            "can_ignite": False,
            "reason": (
                "Live endpoints.json has no fire/ignite route. "
                "POST /item/spawn and /pawn/spawn are FORBIDDEN god-mode. "
                "No documented narrow start-fire body for ActionExecutor."
            ),
            "sources": list(RIMAPI_FIRE_SOURCES),
        },
        "observation": {
            "state_fires_populated_by_observer_historically": False,
            "map_things_includes_fire": False,
            "live_fact": (
                "GET /map/things omits Fire rows. Fresh Home area is often empty so "
                "Alert_Fire never raises. Ignite marks a small Home rect; detection uses "
                "GET /ui/alerts and/or GET rimplayer-test/fires (lords-style scenario read)."
            ),
            "live_sources": [
                "GET /api/v1/ui/alerts (label substring 'fire' → fire_emergency)",
                "GET /api/extensions/rimplayer-test/fires (qualification fire list)",
            ],
            "chosen_detection": "alerts and/or test-extension fire list (no invented ColonyState fields)",
        },
        "chosen_path": None if sufficient else "rimplayer-test/fire extension",
        "fire_extension": {
            "route": FIRE_ROUTE,
            "method": FIRE_METHOD,
            "dto": "FireIgniteRequest",
            "fields": {
                "map_id": "int (optional, 0=current)",
                "x": "int cell",
                "z": "int cell",
                "size": "float optional small fire size (default 0.5)",
            },
            "behavior": (
                "Start one small Fire at a standable cell via FireUtility.TryStartFireIn "
                "(or GenSpawn Fire fallback). Marks a small Home rect so Alert_Fire can observe. "
                "Qualification-only; BOT_DISPOSABLE + scenario mode."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
        },
        "list_fires_extension": {
            "route": LIST_FIRES_ROUTE,
            "method": LIST_FIRES_METHOD,
            "behavior": "Read-only fire list for effect verification (map/things omits Fire).",
            "action_executor": False,
        },
        "extinguish_extension": {
            "route": EXTINGUISH_FIRE_ROUTE,
            "method": EXTINGUISH_FIRE_METHOD,
            "dto": "FireExtinguishRequest",
            "fields": {"map_id": "int", "x": "int", "z": "int"},
            "behavior": "Destroy Fire things only at the given cell (cleanup, not controller success).",
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_CLEANUP",
            "fallback": "baseline_reload",
        },
        "capability": "INSUFFICIENT_RIMAPI_IGNITE" if not sufficient else "SUFFICIENT_RIMAPI_IGNITE",
        "harness_capability": "SUFFICIENT_FIRE_EXTENSION",
    }
