"""Food pressure contract for SCENARIO-05 (survival-pack food).

Precedence (no guessing):
1. Installed / exported RIMAPI: no documented player-safe meal-deplete or
   non-lethal hunger route. Needs editing and item destroy are god-mode /
   FORBIDDEN for ActionExecutor.
2. Fallback: gated POST /api/extensions/rimplayer-test/food-deplete
   (injure / fire pattern) — never ActionExecutor.

Cleanup: baseline checkpoint reload only (no admin meal restore).
"""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, StrictBool, StrictFloat, StrictInt

from rimplayer.models import StrictDto

FOOD_DEPLETE_METHOD = "POST"
FOOD_DEPLETE_ROUTE = "/api/extensions/rimplayer-test/food-deplete"

# Non-lethal hunger band for Need_Food.CurLevel (1.0 full → 0.0 empty).
DEFAULT_HUNGER_LEVEL = 0.35
MIN_HUNGER_LEVEL = 0.25
MAX_HUNGER_LEVEL = 0.45

RIMAPI_FOOD_SOURCES = (
    "artifacts/rimapi_live/endpoints.json",
    "src/rimplayer/authorization.py FORBIDDEN_STATUS_FIELDS (needs)",
    "src/rimplayer/authorization.py FORBIDDEN_ROUTES (item destroy / spawn)",
)

# Food effect phase is longer than shared WAITING_FOR_RECOVERY (plan: 90s / 15000).
FOOD_EFFECT_WALL_S = 90.0
FOOD_EFFECT_TICKS = 15000

FOOD_RESPONSE_WORK = frozenset({"Cooking", "Growing", "Hunting"})
# Hauling refusals stay CTRL-001 catalogue; not food progress alone.
FOOD_CTRL001_WORK = frozenset({"Hauling"})


class FoodDepleteRequest(StrictDto):
    """Test-only body for /api/extensions/rimplayer-test/food-deplete.

    Removes cooked meals, keeps raw food, optionally nudges colonist food need
    into a non-lethal hungry band. Not an ActionExecutor mutation.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: StrictInt = 0
    remove_meals: StrictBool = True
    keep_raw: StrictBool = True
    hunger_level: StrictFloat = Field(default=DEFAULT_HUNGER_LEVEL)

    def to_rimapi_body(self) -> dict[str, Any]:
        level = float(self.hunger_level)
        if level < MIN_HUNGER_LEVEL:
            level = MIN_HUNGER_LEVEL
        if level > MAX_HUNGER_LEVEL:
            level = MAX_HUNGER_LEVEL
        return {
            "map_id": int(self.map_id),
            "remove_meals": bool(self.remove_meals),
            "keep_raw": bool(self.keep_raw),
            "hunger_level": level,
        }


def rimapi_has_documented_food_deplete() -> bool:
    """False: no documented player-safe meal-deplete / hunger-nudge route."""
    return False


def food_contract_artifact() -> dict[str, Any]:
    sufficient = rimapi_has_documented_food_deplete()
    return {
        "rimapi_food_deplete": {
            "documented": False,
            "can_deplete_meals": False,
            "can_set_hunger": False,
            "reason": (
                "Live endpoints have no meal-deplete route. Needs editing and "
                "arbitrary item destroy are FORBIDDEN god-mode for ActionExecutor. "
                "Qualification uses rimplayer-test/food-deplete only."
            ),
            "sources": list(RIMAPI_FOOD_SOURCES),
        },
        "observation": {
            "food_days": "state.derived.food_days (accessible nutrition / daily need)",
            "food_band": "CRITICAL when food_days < 0.5 or starvation alert present",
            "starvation_alert": 'GET /ui/alerts label "Starvation"',
            "hunger": "colonist hunger / food need 0..1 when exposed",
            "things": "GET /map/things Food* categories (meals vs raw)",
        },
        "chosen_path": None if sufficient else "rimplayer-test/food-deplete extension",
        "food_deplete_extension": {
            "route": FOOD_DEPLETE_ROUTE,
            "method": FOOD_DEPLETE_METHOD,
            "dto": "FoodDepleteRequest",
            "fields": {
                "map_id": "int (optional, 0=current)",
                "remove_meals": "bool — destroy/reduce Meal* stacks",
                "keep_raw": "bool — leave Raw* / non-meal food",
                "hunger_level": (
                    f"float in [{MIN_HUNGER_LEVEL}, {MAX_HUNGER_LEVEL}] — "
                    "non-lethal Need_Food.CurLevel"
                ),
            },
            "behavior": (
                "Leave raw food available; remove cooked meals so food_days / meal "
                "count drops; nudge hunger into a hungry-but-alive band. Never lethal."
            ),
            "action_executor": False,
            "log_tag": "TEST_SCENARIO_SETUP",
        },
        "cleanup": {
            "method": "baseline_reload",
            "note": "No admin meal restore; reset is checkpoint reload.",
        },
        "phase_bounds": {
            "detection": {"wall_s": 30.0, "ticks": 5000},
            "response": {"wall_s": 60.0, "ticks": 10000},
            "effect": {"wall_s": FOOD_EFFECT_WALL_S, "ticks": FOOD_EFFECT_TICKS},
        },
        "bill_add": {
            "note": (
                "bill_add allowlist has no query model for building_id — production "
                "must not select it. Use hunt/harvest designations. If somehow emitted, "
                "catalogue FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE and continue."
            ),
            "hidden_tool": "increase_meal_production routed=False until bill_add works",
            "production_path": "tree_harvest / safe_hunt (not bill_add)",
        },
        "capability": (
            "INSUFFICIENT_RIMAPI_FOOD_DEPLETE" if not sufficient else "SUFFICIENT_RIMAPI_FOOD_DEPLETE"
        ),
        "harness_capability": "SUFFICIENT_FOOD_DEPLETE_EXTENSION",
    }
