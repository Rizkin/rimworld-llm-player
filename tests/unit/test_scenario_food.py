"""SCENARIO-05 offline tests: food pressure helpers + contract (no live RimWorld)."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from rimplayer.qualification.scenarios.food_contract import (
    DEFAULT_HUNGER_LEVEL,
    FOOD_DEPLETE_ROUTE,
    FOOD_EFFECT_TICKS,
    FOOD_EFFECT_WALL_S,
    FOOD_RESPONSE_WORK,
    FoodDepleteRequest,
    food_contract_artifact,
    rimapi_has_documented_food_deplete,
)
from rimplayer.qualification.scenarios.food_helpers import (
    food_effect_observed,
    food_pressure_detected,
    food_response_observed,
    food_snapshot,
    list_food_capable,
    meal_stack_count,
    raw_food_stack_count,
)
from rimplayer.qualification.scenarios.phases import (
    PHASE_BOUNDS,
    ScenarioPhase,
    is_ctrl001_refusal,
)

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer"

PRODUCTION_FIREWALL_TARGETS = (
    ROOT / "loop.py",
    ROOT / "planner",
    ROOT / "grand_strategy",
    ROOT / "strategy",
    ROOT / "combat.py",
    ROOT / "medical.py",
    ROOT / "reflexes.py",
    ROOT / "executor.py",
    ROOT / "authorization.py",
    ROOT / "dashboard",
)


def _imports_scenario_package(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "rimplayer.qualification.scenarios" or alias.name.startswith(
                    "rimplayer.qualification.scenarios."
                ):
                    return True
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "rimplayer.qualification.scenarios" or node.module.startswith(
                "rimplayer.qualification.scenarios."
            ):
                return True
            if node.module == "rimplayer.qualification" and any(
                alias.name == "scenarios" for alias in node.names
            ):
                return True
    return False


def test_01_contract_prefers_test_extension_not_rimapi() -> None:
    assert rimapi_has_documented_food_deplete() is False
    artifact = food_contract_artifact()
    assert artifact["rimapi_food_deplete"]["can_deplete_meals"] is False
    assert artifact["rimapi_food_deplete"]["can_set_hunger"] is False
    assert artifact["chosen_path"] == "rimplayer-test/food-deplete extension"
    assert artifact["food_deplete_extension"]["action_executor"] is False
    assert artifact["food_deplete_extension"]["route"] == FOOD_DEPLETE_ROUTE
    assert artifact["cleanup"]["method"] == "baseline_reload"
    assert artifact["phase_bounds"]["effect"]["wall_s"] == FOOD_EFFECT_WALL_S
    assert artifact["phase_bounds"]["effect"]["ticks"] == FOOD_EFFECT_TICKS


def test_02_strict_food_deplete_dto() -> None:
    with pytest.raises(ValidationError):
        FoodDepleteRequest.model_validate(
            {"map_id": 0, "remove_meals": True, "keep_raw": True, "extra": True}
        )
    with pytest.raises(ValidationError):
        FoodDepleteRequest.model_validate({"map_id": "0"})
    ok = FoodDepleteRequest.model_validate(
        {
            "map_id": 3,
            "remove_meals": True,
            "keep_raw": True,
            "hunger_level": DEFAULT_HUNGER_LEVEL,
        }
    )
    body = ok.to_rimapi_body()
    assert body["map_id"] == 3
    assert body["remove_meals"] is True
    assert body["keep_raw"] is True
    assert body["hunger_level"] == DEFAULT_HUNGER_LEVEL
    # Clamp non-lethal band
    low = FoodDepleteRequest.model_validate({"hunger_level": 0.01})
    assert low.to_rimapi_body()["hunger_level"] == 0.25
    high = FoodDepleteRequest.model_validate({"hunger_level": 0.99})
    assert high.to_rimapi_body()["hunger_level"] == 0.45


def test_03_detection_and_response_deadlines_match_pack() -> None:
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_DETECTION]
    assert wall == 30.0
    assert ticks == 5000
    wall, ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RESPONSE]
    assert wall == 60.0
    assert ticks == 10000
    # Food effect is longer than shared WAITING_FOR_RECOVERY default — coordinator must override.
    shared_wall, shared_ticks = PHASE_BOUNDS[ScenarioPhase.WAITING_FOR_RECOVERY]
    assert shared_wall == 60.0
    assert shared_ticks == 10000
    assert FOOD_EFFECT_WALL_S == 90.0
    assert FOOD_EFFECT_TICKS == 15000
    assert (FOOD_EFFECT_WALL_S, FOOD_EFFECT_TICKS) != (shared_wall, shared_ticks)


def test_04_meal_vs_raw_and_snapshot() -> None:
    things = [
        {"def_name": "MealSimple", "stack_count": 5},
        {"def_name": "RawRice", "stack_count": 20},
        {"def_name": "MealFine", "stack_count": 2, "is_forbidden": True},
    ]
    assert meal_stack_count(things) == 5
    assert raw_food_stack_count(things) == 20
    derived = SimpleNamespace(
        food_days=0.4,
        food_band=SimpleNamespace(value="CRITICAL"),
        starving_colonists=1,
        accessible_food_stacks=20,
    )
    state = SimpleNamespace(
        things=things,
        alerts=[{"label": "Starvation", "kind": "STARVATION"}],
        derived=derived,
        pawns=[{"id": 1, "hunger": 0.3}],
        game_tick=9000,
    )
    snap = food_snapshot(state)
    assert snap["food_days"] == 0.4
    assert snap["food_band"] == "CRITICAL"
    assert snap["meal_stacks"] == 5
    assert snap["raw_food_stacks"] == 20
    assert snap["food_alert"] is True
    assert snap["hunger_min"] == 0.3
    assert food_pressure_detected(snap) is True


def test_05_pressure_from_baseline_drop() -> None:
    baseline = {"meal_stacks": 10, "food_days": 3.0}
    after = {
        "food_band": "OK",
        "food_days": 1.0,
        "food_alert": False,
        "starving_colonists": 0,
        "meal_stacks": 2,
        "hunger_min": 0.8,
    }
    assert food_pressure_detected(after, baseline=baseline) is True
    healthy = {
        "food_band": "OK",
        "food_days": 4.0,
        "food_alert": False,
        "starving_colonists": 0,
        "meal_stacks": 10,
        "hunger_min": 0.9,
    }
    assert food_pressure_detected(healthy, baseline=baseline) is False


def test_06_action_result_alone_is_not_pass() -> None:
    before = {
        "food_days": 0.3,
        "meal_stacks": 0,
        "hunger_min": 0.3,
        "hunger_exposed": True,
        "starving_colonists": 1,
        "food_alert": True,
    }
    after_same = dict(before)
    effect = food_effect_observed(
        before,
        after_same,
        pawns_before=[{"id": 1, "hunger": 0.3}],
        pawns_after=[{"id": 1, "hunger": 0.3}],
    )
    assert effect["ok"] is False
    accepted_alone = {"set_work_priority_accepted": True, "effect": effect["ok"]}
    assert accepted_alone["set_work_priority_accepted"] is True
    assert accepted_alone["effect"] is False


def test_07_effect_requires_observation() -> None:
    before = {
        "food_days": 0.2,
        "meal_stacks": 0,
        "hunger_min": 0.25,
        "hunger_exposed": True,
        "starving_colonists": 1,
        "food_alert": True,
    }
    after = {
        "food_days": 1.2,
        "meal_stacks": 3,
        "hunger_min": 0.55,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": False,
    }
    effect = food_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1, "hunger": 0.25}],
        pawns_after=[{"id": 1, "hunger": 0.55, "current_job": "CookMealSimple"}],
    )
    assert effect["ok"] is True
    assert any(
        r in effect["reasons"]
        for r in ("food_days_up", "meal_appeared", "hunger_improved", "food_job", "starvation_cleared")
    )


def test_08_response_observes_work_priority_and_catalogues_bill_add() -> None:
    before = [
        {
            "id": 11,
            "work_info": {
                "work_priorities": [
                    {"work_type": "Cooking", "priority": 3},
                    {"work_type": "Growing", "priority": 3},
                    {"work_type": "Hunting", "priority": 3},
                ]
            },
        }
    ]
    after = [
        {
            "id": 11,
            "work_info": {
                "work_priorities": [
                    {"work_type": "Cooking", "priority": 1},
                    {"work_type": "Growing", "priority": 3},
                    {"work_type": "Hunting", "priority": 3},
                ]
            },
        }
    ]
    resp = food_response_observed(pawns_before=before, pawns_after=after, executor_results=[])
    assert resp["ok"] is True
    assert "priority_cooking_to_1" in resp["reasons"]

    bill_fail = food_response_observed(
        pawns_before=before,
        pawns_after=before,
        executor_results=[
            {
                "kind": "bill_add",
                "result": "CAPABILITY_MISSING",
                "source": "production",
            }
        ],
    )
    assert bill_fail["food_production_capability_unavailable"] is True
    assert bill_fail["catalogue"][0]["defect"] == "FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE"
    # bill_add missing alone is not a hang and not success
    assert bill_fail["ok"] is False

    # Firefighter set_work_priority must not count as food response (FOOD_NO_EFFECT false positive).
    fire_only = food_response_observed(
        pawns_before=before,
        pawns_after=before,
        executor_results=[
            {"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes"},
            {
                "kind": "set_work_priority",
                "result": "SUCCESS",
                "source": "reflexes",
                "work": "Firefighter",
            },
        ],
    )
    assert fire_only["ok"] is False

    hunt_ok = food_response_observed(
        pawns_before=before,
        pawns_after=before,
        executor_results=[
            {"kind": "safe_hunt", "result": "SUCCESS", "source": "production"},
        ],
    )
    assert hunt_ok["ok"] is True
    assert "production_safe_hunt" in hunt_ok["reasons"]


def test_09_incapable_pawn_not_food_capable() -> None:
    pawns = [
        {
            "id": 9,
            "downed": False,
            "disabled_work_types": list(FOOD_RESPONSE_WORK),
            "work_info": {"work_priorities": []},
        }
    ]
    assert list_food_capable(pawns) == []


def test_10_production_modules_do_not_import_scenario_layer() -> None:
    offenders: list[str] = []
    for target in PRODUCTION_FIREWALL_TARGETS:
        paths = [target] if target.is_file() else sorted(target.rglob("*.py"))
        for path in paths:
            if not path.is_file() or path.name.startswith("test_"):
                continue
            if _imports_scenario_package(path):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"production modules import scenario package: {offenders}"


def test_11_ctrl001_hauling_not_food_progress() -> None:
    assert is_ctrl001_refusal("set_work_priority", "Hauling", "CAPABILITY_MISSING") is True
    assert is_ctrl001_refusal("set_work_priority", "Cooking", "SUCCESS") is False


def test_12_reset_failure_blocks_suite_continue() -> None:
    from rimplayer.qualification.scenarios.phases import RunnerVerdict

    report = {
        "verdict": "PASS",
        "runner_verdict": RunnerVerdict.RESET_FAIL.value,
        "reset": {"ok": False},
        "suite_continue": False,
    }
    suite_continue = (
        report["runner_verdict"] != RunnerVerdict.RESET_FAIL.value
        and report["reset"].get("ok") is True
    )
    assert suite_continue is False
    assert report["runner_verdict"] == RunnerVerdict.RESET_FAIL.value


def test_13_food_module_helpers_and_contract_present() -> None:
    """Owned food surface for this track: contract + helpers (flow awaits shared transport)."""
    scenarios = ROOT / "qualification" / "scenarios"
    assert (scenarios / "food_contract.py").is_file()
    assert (scenarios / "food_helpers.py").is_file()
    assert FOOD_RESPONSE_WORK == frozenset({"Cooking", "Growing", "Hunting"})


def test_14_alert_pressure_triggers_hunt_not_bill_add() -> None:
    """SURVIVAL-PACK food: Low food alert + STABLE band must still emit executable fallback."""
    from rimplayer.production import food_pressure_active, production_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=258200,
        map_id=0,
        pawns=[{"id": 44493, "position": {"x": 20, "z": 20}}],
        resources={"edible_nutrition": 26.0},  # looks STABLE (~5.4 food_days)
        things=[],
        alerts=[
            {"label": "Low food", "priority": "High"},
            {"label": "Need meal source", "priority": "Medium"},
        ],
        buildings=[],  # no stove
        raw_strategic={
            "/api/v1/map/plants": [
                {"def_name": "Plant_TreeOak", "position": {"x": 22, "y": 0, "z": 21}},
            ],
            "/api/v1/map/animals": [
                {"id": 99, "def_name": "Hare", "position": {"x": 24, "y": 0, "z": 22}},
            ],
        },
    )
    state.derived = compute_derived(state)
    assert state.derived.food_band.value == "STABLE"
    assert food_pressure_active(state) is True
    intents = production_intents(state)
    assert not any(i.kind == "bill_add" for i in intents)
    kinds = {i.kind for i in intents}
    assert "tree_harvest" in kinds or "safe_hunt" in kinds


def test_15_catalogue_is_list_not_legend_dict() -> None:
    """Descriptive catalogue dict keys were wrongly ingested as defects (reset_ok=true)."""
    src = (ROOT / "qualification" / "scenarios" / "food_flow.py").read_text(encoding="utf-8")
    assert '"catalogue": []' in src or '"catalogue":[],' in src.replace(" ", "")
    assert "catalogue_legend" in src


def test_16_firefighter_success_not_food_response_with_held_priority() -> None:
    """Priorities already at 1 + Firefighter SUCCESS must not count as food response."""
    pawns = [
        {
            "id": 1,
            "work_info": {
                "work_priorities": [
                    {"work_type": "Cooking", "priority": 1},
                    {"work_type": "Hunting", "priority": 3},
                ]
            },
        }
    ]
    resp = food_response_observed(
        pawns_before=pawns,
        pawns_after=pawns,
        executor_results=[
            {"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes"},
        ],
    )
    assert resp["ok"] is False


def test_17_captured_no_meal_source_skips_cooking_and_weaponless_hunt() -> None:
    """Freeze 20260923T095438Z food: Need meal source + hunter weapon alert.

    Live had 41 admin Cooking/Hunting/Growing priorities, 0 tree_harvest/safe_hunt,
    and FOOD_NO_EFFECT. Cooking without a stove must not be selected. Weapon alert
    is per-target: unlisted pawns may still take Hunting; listed pawns fall to Growing.
    """
    from rimplayer.production import food_priority_work_types, food_priority_works_for_pawn
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=378718,
        map_id=0,
        pawns=[
            {"id": 44493, "position": {"x": 20, "z": 20}},
            {"id": 44500, "position": {"x": 21, "z": 20}},
            {"id": 44503, "position": {"x": 22, "z": 20}},
        ],
        resources={"edible_nutrition": 26.0},
        things=[],
        buildings=[],
        alerts=[
            {"label": "Low food", "priority": "High"},
            {"label": "Need meal source", "priority": "Medium"},
            {
                "label": "Hunter lacks suitable weapon",
                "priority": "High",
                "targets": [44500, 44503],
            },
            {
                "label": "Starvation",
                "priority": "High",
                "targets": [44493, 44500, 44503],
            },
        ],
    )
    state.derived = compute_derived(state)
    # Colony still has one weapon-capable hunter (44493) → Hunting chain.
    assert food_priority_work_types(state) == ["Hunting"]
    assert food_priority_works_for_pawn(state, state.pawns[0]) == ["Hunting"]
    assert food_priority_works_for_pawn(state, state.pawns[1]) == ["Growing"]
    assert food_priority_works_for_pawn(state, state.pawns[2]) == ["Growing"]
    works = [
        str((item.args or {}).get("body", {}).get("work") or "")
        for item in reflex_intents(state)
        if item.kind == "set_work_priority"
    ]
    assert "Cooking" not in works
    assert "Hauling" not in works
    assert "Hunting" in works
    assert "Growing" in works


def test_18_food_fallback_cook_to_hunt_to_grow_to_none() -> None:
    """Cooking unavailable → Hunting; hunting unavailable → Growing; all blocked → no loop."""
    from rimplayer.production import food_priority_work_types, food_priority_works_for_pawn
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived
    from rimplayer.work_policy import work_type_blocked

    # Growing incap alias (PlantWork) must block Growing priority emission.
    assert work_type_blocked({"id": 1, "incapabilities": ["PlantWork"]}, "Growing")
    assert work_type_blocked({"id": 2, "incapabilities": ["Plants"]}, "Growing")

    # No stove evidence (and Need meal source) → never prefer Cooking.
    no_stove = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        resources={"edible_nutrition": 0.1},
        buildings=[],
        alerts=[{"label": "Low food"}, {"label": "Need meal source"}],
    )
    no_stove.derived = compute_derived(no_stove)
    assert food_priority_work_types(no_stove) == ["Hunting"]
    assert food_priority_works_for_pawn(no_stove, no_stove.pawns[0]) == ["Hunting"]

    # Empty buildings without meal-source alert also skip Cooking (need observed stove).
    no_stove_silent = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        resources={"edible_nutrition": 0.1},
        buildings=[],
        alerts=[{"label": "Low food"}],
    )
    no_stove_silent.derived = compute_derived(no_stove_silent)
    assert food_priority_work_types(no_stove_silent) == ["Hunting"]

    no_hunt = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        resources={"edible_nutrition": 0.1},
        buildings=[],
        alerts=[
            {"label": "Low food"},
            {"label": "Need meal source"},
            {"label": "Hunter lacks suitable weapon"},
        ],
    )
    no_hunt.derived = compute_derived(no_hunt)
    assert food_priority_work_types(no_hunt) == ["Growing"]
    assert food_priority_works_for_pawn(no_hunt, no_hunt.pawns[0]) == ["Growing"]

    none_pawn = {
        "id": 9,
        "incapabilities": ["Cooking", "Dumb Labor", "Violence", "PlantWork"],
        "position": {"x": 1, "z": 1},
    }
    none_state = ColonyState(
        game_tick=10,
        pawns=[none_pawn],
        resources={"edible_nutrition": 0.1},
        buildings=[],
        alerts=[
            {"label": "Low food"},
            {"label": "Need meal source"},
            {"label": "Hunter lacks suitable weapon"},
        ],
    )
    none_state.derived = compute_derived(none_state)
    assert food_priority_works_for_pawn(none_state, none_pawn) == []
    food_prios = [
        item
        for item in reflex_intents(none_state)
        if item.kind == "set_work_priority"
        and str((item.args or {}).get("body", {}).get("work") or "")
        in {"Cooking", "Hauling", "Hunting", "Growing"}
    ]
    assert food_prios == []


def test_19_disabled_food_works_emit_no_priority() -> None:
    """Cooking/Hunting/Growing/Hauling disabled → no food set_work_priority."""
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=10,
        pawns=[
            {
                "id": 1,
                "disabled_work_types": ["Cooking", "Hunting", "Growing", "Hauling"],
                "position": {"x": 1, "z": 1},
            }
        ],
        resources={"edible_nutrition": 0.1},
        buildings=[{"id": 50, "def_name": "FueledStove"}],
        alerts=[{"label": "Low food"}],
    )
    state.derived = compute_derived(state)
    works = [
        str((item.args or {}).get("body", {}).get("work") or "")
        for item in reflex_intents(state)
        if item.kind == "set_work_priority"
    ]
    assert "Cooking" not in works
    assert "Hunting" not in works
    assert "Growing" not in works
    assert "Hauling" not in works


def test_20_priority_success_without_food_job_not_effect_pass() -> None:
    """Administrative priority SUCCESS alone is not a functional food effect PASS."""
    before = {
        "food_days": 5.416,
        "meal_stacks": 0,
        "hunger_min": 0.22,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": True,
    }
    after = {
        "food_days": 5.416,
        "meal_stacks": 0,
        "hunger_min": 0.09,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": True,
    }
    pawns = [{"id": 44493, "hunger": 0.09}]  # no current_job exposed
    effect = food_effect_observed(before, after, pawns_before=pawns, pawns_after=pawns)
    assert effect["ok"] is False
    assert "food_job" not in effect["reasons"]


def test_25_spam_priorities_without_job_stay_food_no_effect() -> None:
    """Freeze 20260923T111509Z: 32 food priorities, 0 harvest/hunt/job → spam class."""
    from rimplayer.qualification.scenarios.food_helpers import (
        FOOD_ACTION_SPAM_NO_JOB,
        classify_food_effect_miss,
        food_productive_progress,
    )

    before = {
        "food_days": 0.0,
        "meal_stacks": 0,
        "raw_food_stacks": 0,
        "hunger_min": 0.2988,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": True,
    }
    after = {
        "food_days": 0.0,
        "meal_stacks": 0,
        "raw_food_stacks": 0,
        "hunger_min": 0.1484,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": True,
    }
    pawns = [{"id": 65, "hunger": 0.15}, {"id": 39615, "hunger": 0.83}]
    # 32 food priorities + firefighter noise (work omitted on live rows).
    exec_rows = (
        [{"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes", "work": "Hunting"}]
        * 4
        + [
            {
                "kind": "set_work_priority",
                "result": "ALREADY_SATISFIED",
                "source": "reflexes",
                "work": "Hunting",
            }
        ]
        * 28
        + [{"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes"}] * 32
    )
    effect = food_effect_observed(
        before,
        after,
        pawns_before=pawns,
        pawns_after=pawns,
        executor_results=exec_rows,
    )
    assert effect["ok"] is False
    assert food_productive_progress(effect=effect, executor_results=exec_rows)["ok"] is False
    miss = classify_food_effect_miss(
        effect=effect,
        executor_results=exec_rows,
        food_action_count=32,
    )
    assert miss["classification"] == FOOD_ACTION_SPAM_NO_JOB
    assert miss["functional"] == "FOOD_NO_EFFECT"
    assert miss["priority_actions"] == 32


def test_26_one_real_job_or_harvest_sets_effect_progress() -> None:
    """A single food job or accepted tree_harvest is productive effect progress."""
    from rimplayer.qualification.scenarios.food_helpers import (
        FOOD_ACTION_SPAM_NO_JOB,
        classify_food_effect_miss,
        food_productive_progress,
    )

    before = {
        "food_days": 0.0,
        "meal_stacks": 0,
        "hunger_min": 0.2,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": True,
    }
    after = dict(before)
    job_effect = food_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1, "hunger": 0.2}],
        pawns_after=[{"id": 1, "hunger": 0.2, "current_job": "Harvest"}],
    )
    assert job_effect["ok"] is True
    assert "food_job" in job_effect["reasons"]
    assert food_productive_progress(effect=job_effect)["ok"] is True

    harvest_effect = food_effect_observed(
        before,
        after,
        pawns_before=[{"id": 1, "hunger": 0.2}],
        pawns_after=[{"id": 1, "hunger": 0.2}],
        executor_results=[
            {"kind": "tree_harvest", "result": "SUCCESS", "source": "production"},
        ],
    )
    assert harvest_effect["ok"] is True
    assert "production_tree_harvest_progress" in harvest_effect["reasons"]
    miss = classify_food_effect_miss(
        effect=harvest_effect,
        executor_results=[
            {"kind": "tree_harvest", "result": "SUCCESS", "source": "production"},
        ],
        food_action_count=1,
    )
    assert miss["classification"] != FOOD_ACTION_SPAM_NO_JOB


def test_27_third_free_pawn_food_while_patient_owned() -> None:
    """Patient may stay medically owned; a free third pawn still gets food priorities."""
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.intents import intent
    from rimplayer.medical import medical_intents
    from rimplayer.models import Priority
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    tick = 30_000
    state = ColonyState(
        game_tick=tick,
        pawns=[
            {"id": 1, "downed": True, "needs_tending": True, "position": {"x": 1, "z": 1}},
            {"id": 2, "skills": {"Medicine": {"level": 6}}, "position": {"x": 2, "z": 1}},
            {
                "id": 3,
                "position": {"x": 3, "z": 1},
                "work_priorities": {"Hunting": 3, "Growing": 3},
            },
        ],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[
            {"label": "Low food", "priority": "High"},
            {"label": "Need meal source", "priority": "Medium"},
        ],
    )
    state.derived = compute_derived(state)
    tend = next(i for i in medical_intents(state) if i.kind == "medical_tend")
    arbiter = IntentArbiter()
    arbiter.mark_submitted(tend, tick)
    assert arbiter.owner_of(1) == "medical"
    assert arbiter.owner_of(2) is None
    assert arbiter.owner_of(3) is None

    food_on_free = [
        i
        for i in reflex_intents(state)
        if i.kind == "set_work_priority"
        and (i.args.get("body") or {}).get("id") == 3
        and str((i.args.get("body") or {}).get("work") or "") in {"Hunting", "Growing", "Cooking"}
    ]
    assert food_on_free
    for item in food_on_free:
        assert arbiter.decide(item, tick) is None

    food_on_patient = intent(
        source="reflexes",
        priority=Priority.P4_FIRE_STARVE_TEMP,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": "Growing", "priority": 1}},
        created_game_tick=tick,
        target_pawn_ids=[1],
        idempotency_key="foodcrit:1:Growing",
    )
    from rimplayer.models import ActionResult

    assert arbiter.decide(food_on_patient, tick) is ActionResult.DEFERRED


def test_21_medical_tend_claims_patient_only_doctor_food_proceeds() -> None:
    """A009: after tend accepted, doctor stays free for P4 food (20260923T104651Z food)."""
    from rimplayer.arbiter import DEFAULT_OWNERSHIP_TTL_TICKS, IntentArbiter
    from rimplayer.intents import intent
    from rimplayer.medical import medical_intents
    from rimplayer.models import Priority
    from rimplayer.state import ColonyState, compute_derived

    tick = 260_000
    patient = {"id": 65, "downed": True, "needs_tending": True, "position": {"x": 1, "z": 1}}
    doctor = {
        "id": 39615,
        "skills": {"Medicine": {"level": 8}},
        "position": {"x": 2, "z": 1},
        "work_priorities": {"Hunting": 3},
    }
    state = ColonyState(
        game_tick=tick,
        pawns=[patient, doctor],
        alerts=[
            {"label": "Colonist needs rescue", "priority": "Critical", "targets": [65]},
            {"label": "Medical treatment needed", "priority": "High", "targets": [39615]},
            {"label": "Low food", "priority": "High"},
        ],
        resources={"edible_nutrition": 0.0},
    )
    state.derived = compute_derived(state)
    med = medical_intents(state)
    tend = next(i for i in med if i.kind == "medical_tend")
    doctor_prio = [
        i
        for i in med
        if i.kind == "set_work_priority" and (i.args.get("body") or {}).get("work") == "Doctor"
    ]
    assert tend.target_pawn_ids == [65]
    assert tend.claim_ownership is True
    assert doctor_prio and doctor_prio[0].claim_ownership is False
    assert doctor_prio[0].target_pawn_ids == [39615]

    arbiter = IntentArbiter()
    assert arbiter.decide(tend, tick) is None
    arbiter.mark_submitted(tend, tick)
    for item in doctor_prio:
        assert arbiter.decide(item, tick) is None
        arbiter.mark_submitted(item, tick)
    assert arbiter.owner_of(65) == "medical"
    assert arbiter.owner_of(39615) is None

    food = intent(
        source="reflexes",
        priority=Priority.P4_FIRE_STARVE_TEMP,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 39615, "work": "Hunting", "priority": 1}},
        created_game_tick=tick,
        target_pawn_ids=[39615],
        idempotency_key="foodcrit:39615:Hunting",
    )
    assert arbiter.decide(food, tick) is None
    assert DEFAULT_OWNERSHIP_TTL_TICKS == 2500


def test_22_urgent_patient_keeps_food_deferred() -> None:
    """A010: food on the still-urgent patient stays DEFERRED under P3 medical ownership."""
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.intents import intent
    from rimplayer.medical import medical_intents
    from rimplayer.models import ActionResult, Priority
    from rimplayer.state import ColonyState, compute_derived

    tick = 10_000
    state = ColonyState(
        game_tick=tick,
        pawns=[
            {"id": 1, "bleeding": True, "needs_tending": True, "position": {"x": 1, "z": 1}},
            {"id": 2, "skills": {"Medicine": {"level": 5}}, "position": {"x": 2, "z": 1}},
        ],
    )
    state.derived = compute_derived(state)
    tend = next(i for i in medical_intents(state) if i.kind == "medical_tend")
    arbiter = IntentArbiter()
    arbiter.mark_submitted(tend, tick)
    food_on_patient = intent(
        source="reflexes",
        priority=Priority.P4_FIRE_STARVE_TEMP,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": "Growing", "priority": 1}},
        created_game_tick=tick,
        target_pawn_ids=[1],
        idempotency_key="foodcrit:1:Growing",
    )
    assert arbiter.decide(food_on_patient, tick) is ActionResult.DEFERRED
    assert food_on_patient.priority == 4
    assert tend.priority == 3


def test_23_sticky_letter_alone_releases_within_ownership_ttl() -> None:
    """A004/A011: after flags clear, sticky letter must not renew ownership; food within TTL."""
    from rimplayer.arbiter import DEFAULT_OWNERSHIP_TTL_TICKS, IntentArbiter
    from rimplayer.intents import intent
    from rimplayer.medical import medical_intents
    from rimplayer.models import Priority
    from rimplayer.state import ColonyState, compute_derived

    tick = 20_000
    urgent = ColonyState(
        game_tick=tick,
        pawns=[
            {"id": 1, "needs_tending": True, "position": {"x": 1, "z": 1}},
            {"id": 2, "skills": {"Medicine": {"level": 6}}, "position": {"x": 2, "z": 1}},
        ],
        alerts=[{"label": "Medical treatment needed", "priority": "High", "targets": [1]}],
    )
    urgent.derived = compute_derived(urgent)
    tend = next(i for i in medical_intents(urgent) if i.kind == "medical_tend")
    arbiter = IntentArbiter()
    arbiter.mark_submitted(tend, tick)
    assert arbiter.owner_of(1) == "medical"

    cleared = ColonyState(
        game_tick=tick + 100,
        pawns=[
            {"id": 1, "needs_tending": False, "bleeding": False, "downed": False, "position": {"x": 1, "z": 1}},
            {"id": 2, "skills": {"Medicine": {"level": 6}}, "position": {"x": 2, "z": 1}},
        ],
        alerts=[{"label": "Medical treatment needed", "priority": "High", "targets": [1]}],
    )
    cleared.derived = compute_derived(cleared)
    assert medical_intents(cleared) == []

    food = intent(
        source="reflexes",
        priority=Priority.P4_FIRE_STARVE_TEMP,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": "Growing", "priority": 1}},
        created_game_tick=tick + 100,
        target_pawn_ids=[1],
        idempotency_key="foodcrit:1:Growing",
    )
    # Still owned until TTL; after one ownership window food proceeds.
    from rimplayer.models import ActionResult

    assert arbiter.decide(food, tick + 100) is ActionResult.DEFERRED
    assert arbiter.decide(food, tick + DEFAULT_OWNERSHIP_TTL_TICKS + 1) is None


def test_24_p3_medical_still_outranks_p4_food() -> None:
    """Non-lethal stable medical + critical food does not invent a new priority band."""
    from rimplayer.medical import medical_intents
    from rimplayer.models import PRIORITY_RANK, Priority
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=50,
        pawns=[
            {"id": 1, "needs_tending": True, "position": {"x": 1, "z": 1}},
            {"id": 2, "skills": {"Medicine": {"level": 4}, "Cooking": {"level": 5}}, "position": {"x": 2, "z": 1}},
        ],
        resources={"edible_nutrition": 0.05},
        buildings=[{"id": 50, "def_name": "FueledStove"}],
        alerts=[{"label": "Low food", "priority": "High"}],
    )
    state.derived = compute_derived(state)
    med = medical_intents(state)
    food = [
        i
        for i in reflex_intents(state)
        if i.kind == "set_work_priority"
        and str((i.args or {}).get("body", {}).get("work") or "") in {"Cooking", "Hunting", "Growing", "Hauling"}
    ]
    assert med and all(i.priority == PRIORITY_RANK[Priority.P3_MEDICAL] for i in med)
    assert food and all(i.priority == PRIORITY_RANK[Priority.P4_FIRE_STARVE_TEMP] for i in food)
    assert PRIORITY_RANK[Priority.P3_MEDICAL] < PRIORITY_RANK[Priority.P4_FIRE_STARVE_TEMP]


def test_28_pre50_spam_priorities_zero_productive_is_red() -> None:
    """B011: many priority successes, zero productive effect → FOOD_ACTION_SPAM_NO_JOB."""
    from rimplayer.qualification.scenarios.food_helpers import (
        FOOD_ACTION_SPAM_NO_JOB,
        FOOD_EFFECT,
        FOOD_PRODUCTIVE_PROGRESS,
        FOOD_RESPONSE,
        classify_food_effect_miss,
        classify_food_layers,
        food_effect_observed,
        food_productive_progress,
        food_response_observed,
    )

    before = {
        "food_days": 1.083,
        "meal_stacks": 0,
        "raw_food_stacks": 0,
        "hunger_min": 0.306,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": False,
    }
    after = {
        "food_days": 1.083,
        "meal_stacks": 0,
        "raw_food_stacks": 0,
        "hunger_min": 0.198,
        "hunger_exposed": True,
        "starving_colonists": 0,
        "food_alert": False,
    }
    pawns_before = [
        {
            "id": 211,
            "work_info": {
                "work_priorities": [
                    {"work_type": "Cooking", "priority": 3},
                    {"work_type": "Hunting", "priority": 3},
                    {"work_type": "Growing", "priority": 3},
                ]
            },
        }
    ]
    pawns_after = [
        {
            "id": 211,
            "hunger": 0.198,
            "work_info": {
                "work_priorities": [
                    {"work_type": "Cooking", "priority": 1},
                    {"work_type": "Hunting", "priority": 1},
                    {"work_type": "Growing", "priority": 1},
                ]
            },
        }
    ]
    exec_rows = [
        {"kind": "set_work_priority", "result": "SUCCESS", "source": "reflexes", "work": "Hunting"}
    ] * 6 + [
        {
            "kind": "set_work_priority",
            "result": "ALREADY_SATISFIED",
            "source": "reflexes",
            "work": "Hunting",
        }
    ] * 33
    response = food_response_observed(
        pawns_before=pawns_before, pawns_after=pawns_after, executor_results=exec_rows
    )
    effect = food_effect_observed(
        before, after, pawns_before=pawns_before, pawns_after=pawns_after, executor_results=exec_rows
    )
    layers = classify_food_layers(response=response, effect=effect, executor_results=exec_rows)
    assert layers[FOOD_RESPONSE] is True
    assert layers[FOOD_PRODUCTIVE_PROGRESS] is False
    assert layers[FOOD_EFFECT] is False
    assert food_productive_progress(effect=effect, executor_results=exec_rows)["ok"] is False
    miss = classify_food_effect_miss(
        effect=effect, executor_results=exec_rows, food_action_count=39
    )
    assert miss["classification"] == FOOD_ACTION_SPAM_NO_JOB
    assert miss["functional"] == "FOOD_NO_EFFECT"


def test_29_skip_already_desired_food_priority() -> None:
    """B024/B025: already-at-1 food work is not rewritten; may fall through once."""
    from rimplayer.production import food_priority_works_for_pawn
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    pawn = {
        "id": 211,
        "position": {"x": 10, "z": 10},
        "work_info": {
            "work_priorities": [
                {"work_type": "Hunting", "priority": 1},
                {"work_type": "Cooking", "priority": 3},
                {"work_type": "Growing", "priority": 3},
            ]
        },
    }
    state = ColonyState(
        game_tick=100,
        pawns=[pawn],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[{"label": "Low food"}, {"label": "Need meal source"}],
    )
    state.derived = compute_derived(state)
    # Hunting already desired → skip rewrite; next feasible labour is Growing.
    assert food_priority_works_for_pawn(state, pawn) == ["Growing"]
    works = [
        str((item.args or {}).get("body", {}).get("work") or "")
        for item in reflex_intents(state)
        if item.kind == "set_work_priority"
        and (item.args.get("body") or {}).get("id") == 211
    ]
    assert "Hunting" not in works
    assert "Growing" in works

    # When Growing is also already 1, emit nothing (no priority spam).
    pawn2 = {
        "id": 212,
        "position": {"x": 11, "z": 10},
        "work_info": {
            "work_priorities": [
                {"work_type": "Hunting", "priority": 1},
                {"work_type": "Growing", "priority": 1},
            ]
        },
    }
    state2 = ColonyState(
        game_tick=100,
        pawns=[pawn2],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[{"label": "Low food"}, {"label": "Need meal source"}],
    )
    state2.derived = compute_derived(state2)
    assert food_priority_works_for_pawn(state2, pawn2) == []


def test_30_per_pawn_weapon_alert_still_hunts_others() -> None:
    """B029: weapon alert targets one pawn; other capable hunters + animals → safe_hunt."""
    from rimplayer.production import (
        food_priority_works_for_pawn,
        hunting_labour_available,
        production_intents,
    )
    from rimplayer.state import ColonyState, compute_derived

    blocked = {
        "id": 217,
        "position": {"x": 20, "z": 20},
        "work_info": {"work_priorities": [{"work_type": "Hunting", "priority": 3}]},
    }
    free = {
        "id": 211,
        "position": {"x": 21, "z": 20},
        "work_info": {"work_priorities": [{"work_type": "Hunting", "priority": 3}]},
    }
    state = ColonyState(
        game_tick=11142,
        map_id=0,
        pawns=[blocked, free],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[
            {"label": "Low food", "priority": "High"},
            {
                "label": "Hunter lacks suitable weapon",
                "priority": "High",
                "targets": [217],
            },
        ],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 99, "def_name": "Hare", "position": {"x": 24, "y": 0, "z": 22}},
            ],
        },
    )
    state.derived = compute_derived(state)
    assert hunting_labour_available(state, blocked) is False
    assert hunting_labour_available(state, free) is True
    assert food_priority_works_for_pawn(state, blocked) == ["Growing"]
    # ADR-V2_1-FOOD-THAW-01: every row reads 3 (simple-equivalent), so the enabled Hunting row
    # is already effective and the chain falls through; with Hunting absent it is enabled.
    assert food_priority_works_for_pawn(state, free) == ["Growing"]
    free_absent = {**free, "work_info": {"work_priorities": []}}
    assert food_priority_works_for_pawn(state, free_absent) == ["Hunting"]
    kinds = {i.kind for i in production_intents(state)}
    assert "safe_hunt" in kinds


def test_31_cook_path_requires_stove_and_raw() -> None:
    """B027: cook feasibility needs stove + raw + capable cook; bill_add stays unused."""
    from rimplayer.production import cooking_infrastructure_available, food_candidate_feasibility
    from rimplayer.state import ColonyState, compute_derived

    bare = ColonyState(
        game_tick=1,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        buildings=[],
        things=[{"def_name": "RawRice", "stack_count": 20}],
        alerts=[{"label": "Low food"}],
        resources={"edible_nutrition": 0.1},
    )
    bare.derived = compute_derived(bare)
    assert cooking_infrastructure_available(bare) is False
    assert food_candidate_feasibility(bare)["feasible"]["cook_available_raw"] is False

    ready = ColonyState(
        game_tick=1,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        buildings=[{"id": 50, "def_name": "FueledStove"}],
        things=[{"def_name": "RawRice", "stack_count": 20}],
        alerts=[{"label": "Low food"}],
        resources={"edible_nutrition": 0.1},
    )
    ready.derived = compute_derived(ready)
    assert cooking_infrastructure_available(ready) is True
    feas = food_candidate_feasibility(ready)
    assert feas["feasible"]["cook_available_raw"] is True
    assert "cook_available_raw" in feas["ordered"]


def test_32_fallback_order_and_blocked_when_nothing_feasible() -> None:
    """B022/B031/B032: ordered candidates; nothing feasible → FOOD_BLOCKED_NO_FEASIBLE_SOURCE."""
    from rimplayer.models import EnvironmentClass
    from rimplayer.production import (
        FOOD_BLOCKED_NO_FEASIBLE_SOURCE,
        food_candidate_feasibility,
        production_intents,
    )
    from rimplayer.qualification.scenarios.food_helpers import classify_food_effect_miss
    from rimplayer.state import ColonyState, SpatialCandidate, compute_derived

    with_plants = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 10, "z": 10}}],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[{"label": "Low food"}, {"label": "Need meal source"}],
        raw_strategic={
            "/api/v1/map/plants": [
                {"def_name": "Plant_TreeOak", "position": {"x": 12, "y": 0, "z": 11}},
            ],
            "/api/v1/map/animals": [
                {"id": 5, "def_name": "Hare", "position": {"x": 14, "y": 0, "z": 12}},
            ],
        },
    )
    with_plants.derived = compute_derived(with_plants)
    ordered = food_candidate_feasibility(with_plants)["ordered"]
    assert ordered[0] == "harvest_edible_plant"
    assert "hunt_safe_animal" in ordered
    kinds = [i.kind for i in production_intents(with_plants)]
    assert kinds[0] == "tree_harvest"
    assert "safe_hunt" in kinds

    blocked_state = ColonyState(
        game_tick=10,
        pawns=[
            {
                "id": 1,
                "incapabilities": ["Cooking", "Dumb Labor", "Violence", "PlantWork"],
                "position": {"x": 1, "z": 1},
            }
        ],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        environment=[EnvironmentClass.NO_PRACTICAL_FARMING],
        alerts=[
            {"label": "Low food"},
            {"label": "Need meal source"},
            {"label": "Hunter lacks suitable weapon"},
        ],
    )
    blocked_state.derived = compute_derived(blocked_state)
    feas = food_candidate_feasibility(blocked_state)
    assert feas["blocked"] is True
    assert feas["blocker"] == FOOD_BLOCKED_NO_FEASIBLE_SOURCE
    assert production_intents(blocked_state) == []
    miss = classify_food_effect_miss(
        effect={"ok": False, "reasons": []},
        executor_results=[],
        food_action_count=0,
        feasibility=feas,
    )
    assert miss["classification"] == FOOD_BLOCKED_NO_FEASIBLE_SOURCE

    # Expand crops only when a validated farm candidate exists (no invented coords).
    farm = SpatialCandidate(
        name="farm0",
        valid=True,
        cells=[{"x": 5, "z": 5}, {"x": 8, "z": 8}],
    )
    expand = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        zones=[],
        candidates=[farm],
        alerts=[{"label": "Low food"}, {"label": "Need meal source"}, {"label": "Hunter lacks suitable weapon"}],
    )
    expand.derived = compute_derived(expand)
    assert food_candidate_feasibility(expand)["feasible"]["expand_crops"] is True
    assert any(i.kind == "growing_zone_create" for i in production_intents(expand))


def test_33_no_growable_season_emits_no_growing() -> None:
    """B021: NO_PRACTICAL_FARMING → no Growing assignment."""
    from rimplayer.models import EnvironmentClass
    from rimplayer.production import food_priority_works_for_pawn, growing_labour_available
    from rimplayer.reflexes import reflex_intents
    from rimplayer.state import ColonyState, compute_derived

    state = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 1, "z": 1}}],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        environment=[EnvironmentClass.NO_PRACTICAL_FARMING],
        alerts=[
            {"label": "Low food"},
            {"label": "Need meal source"},
            {"label": "Hunter lacks suitable weapon"},
        ],
    )
    state.derived = compute_derived(state)
    assert growing_labour_available(state) is False
    assert food_priority_works_for_pawn(state, state.pawns[0]) == []
    works = [
        str((item.args or {}).get("body", {}).get("work") or "")
        for item in reflex_intents(state)
        if item.kind == "set_work_priority"
    ]
    assert "Growing" not in works


def test_40_live_animal_position_y_axis_and_hunt_intent() -> None:
    """Live /map/animals use y as map axis; must not collapse hunt targets to z=0."""
    from rimplayer.production import _huntable_animals, _pawn_cell, production_intents
    from rimplayer.state import ColonyState, compute_derived

    animal = {"id": 8547, "def": "Hare", "position": {"x": 50, "y": 40, "z": 0}}
    assert _pawn_cell(animal) == (50, 40)
    building_style = {"id": 1, "position": {"x": 10, "y": 0, "z": 12}}
    assert _pawn_cell(building_style) == (10, 12)

    home = (48, 38)
    targets = _huntable_animals(
        [
            animal,
            {
                "id": 2,
                "def": "Yak",
                "faction": "PlayerColony",
                "position": {"x": 49, "y": 39, "z": 0},
            },
        ],
        home,
    )
    assert len(targets) == 1
    assert targets[0][1] == (50, 40)

    state = ColonyState(
        game_tick=100,
        pawns=[
            {
                "id": 1,
                "position": {"x": 48, "y": 0, "z": 38},
                "work": [{"work_type": "Hunting", "priority": 1}],
            }
        ],
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=[{"label": "Low food"}],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 8547, "def": "Hare", "position": {"x": 50, "y": 40, "z": 0}}
            ]
        },
    )
    state.derived = compute_derived(state)
    hunts = [i for i in production_intents(state) if i.semantic == "safe_hunt"]
    assert hunts, "expected safe_hunt from live-shaped animal position"
    body = (hunts[0].args or {}).get("body") or {}
    assert body.get("point_a") == {"x": 50, "y": 0, "z": 40}
