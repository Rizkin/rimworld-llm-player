"""Map Needle semantic tools to ActionIntent. Does not call RIMAPI."""

from __future__ import annotations

from typing import Any

from rimplayer.food_thaw import (
    GROWING_ZONE_CHECKS_PER_CYCLE,
    MEAL_BILL_RECIPE,
    food_thaw_02_enabled,
    growing_zone_body,
    growing_zone_checkable,
    meal_bill_present,
    select_meal_bill_table,
)
from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, EnvironmentClass, Priority
from rimplayer.planner.semantic_registry import (
    MEAL_BILL_TOOL,
    get_tool,
    is_presented_eligible,
    meal_bill_issue,
    meal_bill_tool_exposed,
    reserved_work_issue,
)
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState

META_NOOP = frozenset(
    {
        "hold_current_plan",
        "mark_objective_blocked",
        "request_strategic_review",
        "request_grand_review",
    }
)

_LEGACY_LABOUR = {
    "prioritize_food_infrastructure": "Cooking",
    "prioritize_defenses": "Construction",
    "prioritize_power": "Construction",
    "prioritize_temperature_control": "Construction",
    "prioritize_base_expansion": "Construction",
    "delay_expansion": "Hauling",
    "set_food_buffer_target": "Cooking",
    "set_expansion_posture": "Construction",
    "set_risk_posture": "Hauling",
}

_CROP_BIAS = {
    "fast": "Plant_Potato",
    "food": "Plant_Potato",
    "safe": "Plant_Potato",
    "rice": "Plant_Rice",
    "corn": "Plant_Corn",
}


def route_semantic_proposals(
    proposals: list[SemanticProposal],
    state: ColonyState,
    source: str,
) -> list[ActionIntent]:
    intents: list[ActionIntent] = []
    for proposal in proposals:
        intents.extend(route_semantic_proposal(proposal, state, source))
    return intents


def route_semantic_proposal(
    proposal: SemanticProposal,
    state: ColonyState,
    source: str,
) -> list[ActionIntent]:
    tool = proposal.tool
    if tool in META_NOOP:
        return []
    spec = get_tool(tool)
    if spec is not None and not is_presented_eligible(spec):
        return []

    if tool in {"choose_research_goal", "change_research_priority"}:
        return _research(proposal, state, source)
    if tool == "prioritize_survival_tech":
        return _research(
            SemanticProposal(tool=tool, args={"project": str(proposal.args.get("project") or "RecurveBow")}),
            state,
            source,
        )
    if tool == "expand_crops":
        return _expand_crops(proposal, state, source)
    if tool == "change_crop_mix":
        return _change_crop_mix(proposal, state, source)
    if tool in {"increase_meal_production", "prioritize_food_infrastructure"}:
        if tool == MEAL_BILL_TOOL and meal_bill_tool_exposed() and meal_bill_issue(proposal.args, state):
            # HIERARCHY-THAW-05 last line: NEEDLE-only mode routes proposals even when validation failed.
            return []
        return _increase_meal_production(state, source)
    if tool == "start_hunting":
        return _start_hunting(state, source)
    if tool == "reduce_food_consumption_pressure":
        return _work_family(state, source, "Cooking", priority=3, key="food-pressure")
    if tool == "increase_food_stockpile":
        return _work_family(state, source, "Hauling", priority=1, key="food-stockpile")
    if tool == "protect_food_supply":
        return _work_family(state, source, "Hauling", priority=1, key="protect-food")
    if tool == "rebalance_work":
        work = str(proposal.args.get("emphasis") or proposal.args.get("work") or "Growing")
        if _reserved(work):
            return []
        return _work_family(state, source, work, priority=2, key=f"rebalance:{work}")
    if tool == "protect_critical_specialist":
        return _work_family(state, source, "Cooking", priority=1, key="protect-specialist")
    if tool == "assign_backup_role":
        work = str(proposal.args.get("role") or proposal.args.get("work") or "Growing")
        if _reserved(work):
            return []
        return _work_family(state, source, work, priority=2, key=f"backup:{work}")
    if tool == "reduce_low_value_work":
        return _work_family(state, source, "Cleaning", priority=4, key="reduce-low-value")
    if tool == "increase_hauling":
        return _work_family(state, source, "Hauling", priority=1, key="hauling")
    if tool == "increase_cleaning":
        return _work_family(state, source, "Cleaning", priority=2, key="cleaning")
    if tool == "set_labour_emphasis" or tool in _LEGACY_LABOUR:
        work = str(proposal.args.get("work") or _LEGACY_LABOUR.get(tool) or "Construction")
        if _reserved(work):
            return []
        return _work_family(state, source, work, priority=2, key=f"legacy:{work}")
    return []


def _reserved(work: str) -> bool:
    """HIERARCHY-THAW-04: model-chosen work types never reach a Firefighter write (fire reflex owns it)."""
    return reserved_work_issue({"work": work}) is not None


def _research(proposal: SemanticProposal, state: ColonyState, source: str) -> list[ActionIntent]:
    from rimplayer.state import research_project_allowlist

    project = str(proposal.args.get("project") or "")
    if not project:
        return []
    allowlist = research_project_allowlist(state)
    if not allowlist or project not in allowlist:
        return []
    return [
        intent(
            source=source,
            priority=Priority.P8_STRATEGIC,
            kind="set_research",
            semantic="set_research",
            args={"query": {"name": project}},
            created_game_tick=state.game_tick,
            idempotency_key=f"strategy:research:{project}",
        )
    ]


def _expand_crops(proposal: SemanticProposal, state: ColonyState, source: str) -> list[ActionIntent]:
    intents: list[ActionIntent] = []
    farming = EnvironmentClass.NO_PRACTICAL_FARMING not in state.environment
    plant = _plant_def(proposal.args)
    if food_thaw_02_enabled():
        # FOOD-THAW-02 §14: farm_A, then farm_B as the same-cycle fallback; each needs a clear check-zone.
        farms = [
            c for c in state.candidates if c.name.startswith("farm") and c.cells and growing_zone_checkable(c)
        ][:GROWING_ZONE_CHECKS_PER_CYCLE]
    else:
        first = next((c for c in state.candidates if c.name.startswith("farm") and c.valid and c.cells), None)
        farms = [first] if first is not None else []
    for farm in farms if farming else []:
        point_a, point_b = _rect(farm.cells)
        if point_a is not None and point_b is not None:
            intents.append(
                intent(
                    source=source,
                    priority=Priority.P8_STRATEGIC,
                    kind="growing_zone_create",
                    semantic="growing_zone_create",
                    args={
                        "body": growing_zone_body(
                            map_id=state.map_id or 0,
                            point_a=point_a,
                            point_b=point_b,
                            plant_def=plant,
                            name=farm.name,
                        )
                    },
                    created_game_tick=state.game_tick,
                    action_class=ActionClass.DESIGNATION,
                    idempotency_key=f"strategy:expand-crops:{farm.name}",
                )
            )
    intents.extend(_work_family(state, source, "Growing", priority=1, key="expand-crops"))
    return intents


def _change_crop_mix(proposal: SemanticProposal, state: ColonyState, source: str) -> list[ActionIntent]:
    # DefName choice stays deterministic; without a grow-zone update mutation we raise Growing labour.
    _ = _plant_def(proposal.args)
    return _work_family(state, source, "Growing", priority=1, key="crop-mix")


def _increase_meal_production(state: ColonyState, source: str) -> list[ActionIntent]:
    intents = _work_family(state, source, "Cooking", priority=1, key="meals")
    if food_thaw_02_enabled():
        return intents + _meal_bill_intents(state, source)
    if any(b.get("recipe_def_name") == "CookMealSimple" for b in state.bills):
        return intents
    stove = next((b for b in state.buildings if "stove" in str(b.get("def_name", "")).lower()), None)
    if stove is None:
        return intents
    intents.append(
        intent(
            source=source,
            priority=Priority.P8_STRATEGIC,
            kind="bill_add",
            semantic="bill_add",
            args={"body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"}},
            created_game_tick=state.game_tick,
            idempotency_key="strategy:meal-bill",
        )
    )
    return intents


def _meal_bill_intents(state: ColonyState, source: str) -> list[ActionIntent]:
    """FOOD-THAW-02 §3.4: the controller picks the work table from its own read; the model never does."""
    if meal_bill_present(state):
        return []
    table_id = select_meal_bill_table(state)
    if table_id is None:
        return []
    return [
        intent(
            source=source,
            priority=Priority.P8_STRATEGIC,
            kind="bill_add",
            semantic="bill_add",
            args={
                "body": {"recipe_def_name": MEAL_BILL_RECIPE, "repeat_mode": "Forever"},
                "query": {"building_id": table_id},
            },
            created_game_tick=state.game_tick,
            idempotency_key=f"strategy:meal-bill:{table_id}",
        )
    ]


def _start_hunting(state: ColonyState, source: str) -> list[ActionIntent]:
    intents = _work_family(state, source, "Hunting", priority=1, key="hunt-labour")
    raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
    animals = _animal_rows(raw.get("/api/v1/map/animals"))
    home = _centroid(state)
    if home is None:
        return intents
    hunted = 0
    for animal in animals:
        if hunted >= 2:
            break
        if _dangerous(animal):
            continue
        cell = _pawn_cell(animal)
        if cell is None:
            continue
        if abs(cell[0] - home[0]) + abs(cell[1] - home[1]) > 40:
            continue
        x, z = cell
        intents.append(
            intent(
                source=source,
                priority=Priority.P8_STRATEGIC,
                kind="safe_hunt",
                semantic="safe_hunt",
                args={
                    "body": {
                        "map_id": state.map_id or 0,
                        "type": "hunt",
                        "point_a": {"x": x, "y": 0, "z": z},
                        "point_b": {"x": x, "y": 0, "z": z},
                    }
                },
                created_game_tick=state.game_tick,
                action_class=ActionClass.DESIGNATION,
                idempotency_key=f"strategy:hunt:{animal.get('id') or f'{x}:{z}'}",
            )
        )
        hunted += 1
    return intents


def _work_family(
    state: ColonyState,
    source: str,
    work: str,
    *,
    priority: int,
    key: str,
) -> list[ActionIntent]:
    intents: list[ActionIntent] = []
    for pawn in state.living():
        pawn_id = int(pawn.get("id") or 0)
        if not pawn_id:
            continue
        intents.append(
            intent(
                source=source,
                priority=Priority.P8_STRATEGIC,
                kind="set_work_priority",
                semantic="set_work_priority",
                args={"body": {"id": pawn_id, "work": work, "priority": priority}},
                created_game_tick=state.game_tick,
                target_pawn_ids=[pawn_id],
                idempotency_key=f"strategy:{key}:{pawn_id}:{work}:{priority}",
            )
        )
    return intents


def _plant_def(args: dict[str, Any]) -> str:
    bias = str(args.get("crop_bias") or args.get("priority") or "food").lower()
    return _CROP_BIAS.get(bias, "Plant_Potato")


def _rect(cells: list[dict[str, int]]) -> tuple[dict[str, int] | None, dict[str, int] | None]:
    if not cells:
        return None, None
    xs = [int(cell.get("x") or 0) for cell in cells]
    zs = [int(cell.get("z") or cell.get("y") or 0) for cell in cells]
    return {"x": min(xs), "y": 0, "z": min(zs)}, {"x": max(xs), "y": 0, "z": max(zs)}


def _animal_rows(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        rows = payload.get("animals") or payload.get("items") or []
        if isinstance(rows, list):
            return [item for item in rows if isinstance(item, dict)]
    return []


def _dangerous(animal: dict[str, Any]) -> bool:
    if animal.get("manhunter") is True or animal.get("predator") is True:
        return True
    if animal.get("dangerous") is True or animal.get("hostile") is True:
        return True
    kind = str(animal.get("kind") or animal.get("def_name") or animal.get("label") or "").lower()
    return "boom" in kind


def _pawn_cell(pawn: dict[str, Any]) -> tuple[int, int] | None:
    pos = pawn.get("position")
    if not isinstance(pos, dict):
        return None
    try:
        return int(pos.get("x") or 0), int(pos.get("z") or 0)
    except (TypeError, ValueError):
        return None


def _centroid(state: ColonyState) -> tuple[int, int] | None:
    cells = [_pawn_cell(pawn) for pawn in state.living()]
    present = [cell for cell in cells if cell is not None]
    if not present:
        return None
    return (
        sum(cell[0] for cell in present) // len(present),
        sum(cell[1] for cell in present) // len(present),
    )
