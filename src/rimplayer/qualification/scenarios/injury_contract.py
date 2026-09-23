"""Injury injection contract for SCENARIO-03 medical.

Precedence (no guessing):
1. Installed RIMAPI docs: POST /api/v1/pawn/edit/health
2. Fallback: gated /api/extensions/rimplayer-test/injure (clear-raid pattern)

Documented edit/health only heals (heal_all_injuries / restore_body_parts /
remove_all_diseases). It cannot add a moderate non-lethal bleed, so the chosen
path is the test extension injure route — never ActionExecutor.
"""

from __future__ import annotations

from typing import Any

PAWN_EDIT_HEALTH_METHOD = "POST"
PAWN_EDIT_HEALTH_ROUTE = "/api/v1/pawn/edit/health"

INJURE_METHOD = "POST"
INJURE_ROUTE = "/api/extensions/rimplayer-test/injure"

# Installed RIMAPI PawnEditController.yml + public API docs.
EDIT_HEALTH_DOCUMENTED_FIELDS = (
    "pawn_id",
    "heal_all_injuries",
    "restore_body_parts",
    "remove_all_diseases",
)

EDIT_HEALTH_SOURCES = (
    r"D:\Games\RimWorld\Mods\RIMAPI\docs\_api_macroses\controllers\PawnEditController.yml",
    "https://ilyachichkov.github.io/RIMAPI/api.html",
)

EDIT_HEALTH_EXAMPLE_BODY: dict[str, Any] = {
    "pawn_id": 148,
    "heal_all_injuries": True,
    "restore_body_parts": True,
    "remove_all_diseases": True,
}


def edit_health_can_injure() -> bool:
    """False: documented body is heal-only; no add-hediff / damage fields."""
    return False


def injury_contract_artifact() -> dict[str, Any]:
    sufficient = edit_health_can_injure()
    return {
        "rimapi_edit_health": {
            "route": PAWN_EDIT_HEALTH_ROUTE,
            "method": PAWN_EDIT_HEALTH_METHOD,
            "documented_fields": list(EDIT_HEALTH_DOCUMENTED_FIELDS),
            "bruno_example": EDIT_HEALTH_EXAMPLE_BODY,
            "can_add_bleed": False,
            "reason": (
                "Documented EditHealth only heals injuries / restores parts / removes "
                "diseases. No documented field adds a moderate bleeding cut."
            ),
            "sources": list(EDIT_HEALTH_SOURCES),
        },
        "chosen_path": None if sufficient else "rimplayer-test/injure extension",
        "injure_extension": {
            "route": INJURE_ROUTE,
            "method": INJURE_METHOD,
            "dto": "InjureRequest",
            "fields": {"pawn_id": "int", "map_id": "int (optional, 0=current)"},
            "behavior": (
                "Apply DamageDefOf.Cut (~10) to a non-vital limb of a living undowned "
                "player colonist; require post-hit bleed_rate > 0 and not downed/dead."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
        },
        "capability": "INSUFFICIENT_EDIT_HEALTH" if not sufficient else "SUFFICIENT_EDIT_HEALTH",
        "harness_capability": "SUFFICIENT_INJURE_EXTENSION",
    }
