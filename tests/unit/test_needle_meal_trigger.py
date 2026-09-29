"""ADR-V2_1-HIERARCHY-THAW-05 §3.10 (Q2): meal-bill retrieval trigger.

With needle_meal_bill_enabled effective, increase_meal_production joins the per-cycle candidates on top of
whatever primary domain retrieval picked, when food_days < needle_meal_bill_trigger_food_days (3.0) OR a
selectable work table exists without a meal bill. No table or an existing meal bill still hides it.
Offline only (mocked Needle runtime).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.config import AiMode, Settings
from rimplayer.food_thaw import set_food_thaw_02_enabled
from rimplayer.ledger import Ledger
from rimplayer.loop import GameLoop
from rimplayer.planner.capability_router import route_semantic_proposal
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner, _tool_schema
from rimplayer.planner.prompts import NEEDLE_SYSTEM
from rimplayer.planner.router import build_observation, run_route, with_priority_tools
from rimplayer.planner.semantic_registry import (
    FIREFIGHTER_RESERVED,
    MEAL_BILL_TOOL,
    MEAL_TOOL_HIDDEN_NO_COLONY,
    MEAL_TOOL_HIDDEN_NO_SLOT,
    MEAL_TOOL_SHOWN_DOMAIN,
    MEAL_TOOL_SHOWN_FOOD_LOW,
    MEAL_TOOL_SHOWN_TABLE,
    MEAL_TRIGGER_FOOD_DAYS_DEFAULT,
    meal_bill_trigger_food_days,
    needle_catalogue_definitions,
    set_meal_bill_trigger_food_days,
    set_needle_meal_bill_enabled,
)
from rimplayer.planner.state import GraphState, PlannerDecision, SemanticProposal
from rimplayer.planner.tool_retrieval import COMPLEX_MAX, NORMAL_MAX, retrieve_semantic_tools
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS
from rimplayer.planner.validators import validate_decision
from rimplayer.strategy.tool_index import catalogue_sha256
from tests.unit.test_needle_commitment_slots import (
    BASELINE_CATALOGUE_SHA256,
    BASELINE_CONTEXT_SHA256,
    BASELINE_NEEDLE_SYSTEM_SHA256,
    _context_fixture,
)
from tests.unit.test_needle_meal_bill import (
    MEAL_ON_CATALOGUE_SHA256,
    SOURCE,
    _colony,
    _NoCloud,
    _obs,
    _ScriptedNeedle,
)

BILLED = [{"recipe_def_name": "CookMealSimple", "building_id": 35200, "load_id": 0}]
NON_FOOD_DOMAINS = ("MOOD", "RESEARCH", "DEFENSE", "MEDICAL", "SHELTER", "POWER")
META = {"hold_current_plan", "mark_objective_blocked", "request_strategic_review"}


@pytest.fixture(autouse=True)
def _switches() -> Iterator[None]:
    set_food_thaw_02_enabled(False)
    set_needle_meal_bill_enabled(False)
    set_meal_bill_trigger_food_days(MEAL_TRIGGER_FOOD_DAYS_DEFAULT)
    yield
    set_food_thaw_02_enabled(False)
    set_needle_meal_bill_enabled(False)
    set_meal_bill_trigger_food_days(MEAL_TRIGGER_FOOD_DAYS_DEFAULT)


def _on() -> None:
    set_food_thaw_02_enabled(True)
    set_needle_meal_bill_enabled(True)


def _off_names(domain: str, food_days: float, **colony: Any) -> list[str]:
    set_food_thaw_02_enabled(False)
    set_needle_meal_bill_enabled(False)
    names = retrieve_semantic_tools(_obs(food_days=food_days), domain=domain, colony=_colony(**colony)).names
    _on()
    return names


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _route(
    obs_food: float,
    bills: list[dict[str, Any]] | None = None,
    runtime: Any = None,
    **update: Any,
) -> tuple[Any, Any]:
    state = _colony(bills=bills)
    obs = build_observation(state, [], []).model_copy(update={"food_days": obs_food, **update})
    needle = runtime if runtime is not None else _ScriptedNeedle([])
    config = Settings(ai_mode=AiMode.NEEDLE, needle_enabled=True, cloud_enabled=False,
                      needle_meal_bill_enabled=True, food_thaw_02_enabled=True)
    decision, _route_name, _needle = asyncio.run(
        run_route(obs, state, config, NeedlePlanner(needle), _NoCloud())  # type: ignore[arg-type]
    )
    return decision, needle


# --- config ------------------------------------------------------------------------------------


def test_threshold_default_is_three_days_in_config_and_module() -> None:
    assert Settings.model_fields["needle_meal_bill_trigger_food_days"].default == 3.0
    assert MEAL_TRIGGER_FOOD_DAYS_DEFAULT == 3.0
    assert meal_bill_trigger_food_days() == 3.0


def test_threshold_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEEDLE_MEAL_BILL_TRIGGER_FOOD_DAYS", "1.5")
    assert Settings().needle_meal_bill_trigger_food_days == 1.5
    _on()
    set_meal_bill_trigger_food_days(0.5)
    result = retrieve_semantic_tools(_obs(food_days=1.0), domain="MOOD", colony=_colony())
    assert result.meal_tool_reason == MEAL_TOOL_SHOWN_TABLE
    set_meal_bill_trigger_food_days(6.0)
    result = retrieve_semantic_tools(_obs(food_days=5.0), domain="MOOD", colony=_colony())
    assert result.meal_tool_reason == MEAL_TOOL_SHOWN_FOOD_LOW


# --- trigger true: shown -----------------------------------------------------------------------


@pytest.mark.parametrize("domain", NON_FOOD_DOMAINS)
def test_low_food_shows_the_tool_outside_the_food_domain(domain: str) -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=1.0), domain=domain, colony=_colony())
    assert MEAL_BILL_TOOL in result.names
    assert result.meal_tool_reason == MEAL_TOOL_SHOWN_FOOD_LOW
    assert result.domain == domain


@pytest.mark.parametrize("domain", NON_FOOD_DOMAINS)
def test_table_without_meal_bill_shows_the_tool_with_comfortable_food(domain: str) -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=5.0), domain=domain, colony=_colony())
    assert MEAL_BILL_TOOL in result.names
    assert result.meal_tool_reason == MEAL_TOOL_SHOWN_TABLE
    assert result.domain == domain


def test_food_domain_selection_is_recorded_as_domain() -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=1.0), domain="FOOD", colony=_colony())
    assert MEAL_BILL_TOOL in result.names
    assert result.meal_tool_reason == MEAL_TOOL_SHOWN_DOMAIN


@pytest.mark.parametrize("domain", NON_FOOD_DOMAINS)
def test_trigger_adds_alongside_the_domain_and_keeps_the_bound(domain: str) -> None:
    off = _off_names(domain, 5.0)
    on = retrieve_semantic_tools(_obs(food_days=5.0), domain=domain, colony=_colony())
    assert len(on.names) == len(off) <= NORMAL_MAX
    assert META <= set(on.names)
    rest = [name for name in on.names if name != MEAL_BILL_TOOL]
    assert set(rest) <= set(off)
    assert len(set(off) - set(rest)) <= 1
    if len(off) == NORMAL_MAX:
        dropped = (set(off) - set(rest)).pop()
        non_meta = [name for name in off if name not in META]
        assert dropped == non_meta[-1]


@pytest.mark.parametrize("max_tools", [4, NORMAL_MAX, COMPLEX_MAX])
def test_trigger_respects_every_retrieval_limit(max_tools: int) -> None:
    set_food_thaw_02_enabled(False)
    off = retrieve_semantic_tools(_obs(food_days=5.0), domain="RESEARCH", colony=_colony(), max_tools=max_tools)
    _on()
    on = retrieve_semantic_tools(_obs(food_days=5.0), domain="RESEARCH", colony=_colony(), max_tools=max_tools)
    assert MEAL_BILL_TOOL in on.names
    expected = len(off.names) + 1 if len(off.names) < max_tools else len(off.names)
    assert len(on.names) == expected <= max_tools
    assert META <= set(on.names)


@pytest.mark.parametrize(
    ("update", "domain"),
    [({"mood_risks": ["Mental break risk"]}, "MOOD"), ({"research": {"current": "Electricity"}}, "RESEARCH")],
)
def test_run_route_offers_the_tool_in_the_live_run_domains_and_records_the_reason(
    caplog: pytest.LogCaptureFixture, update: dict[str, Any], domain: str
) -> None:
    _on()
    with caplog.at_level(logging.INFO, logger="rimplayer.planner.router"):
        decision, runtime = _route(5.0, **update)
    assert decision.raw["retrieval_domain"] == domain
    assert MEAL_BILL_TOOL in decision.raw["retrieved_tools"]
    assert decision.raw["meal_tool"] == MEAL_TOOL_SHOWN_TABLE
    assert f"domain={domain} food_days=5.00 presented=True reason={MEAL_TOOL_SHOWN_TABLE}" in caplog.text
    prompt = runtime.prompts[0]
    assert MEAL_BILL_TOOL in prompt
    assert "35200" not in prompt and "CookMeal" not in prompt and "/api/" not in prompt
    assert "FueledStove" not in prompt


# --- trigger false / gates: not shown -----------------------------------------------------------


@pytest.mark.parametrize(("domain", "food"), [("MOOD", 1.0), ("RESEARCH", 5.0), ("FOOD", 1.0)])
def test_existing_meal_bill_hides_the_tool(domain: str, food: float) -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=food), domain=domain, colony=_colony(bills=BILLED))
    assert MEAL_BILL_TOOL not in result.names
    assert result.meal_tool_reason == "hidden:meal_bill_present"


@pytest.mark.parametrize(
    "tables",
    [[], [{"id": 1, "thing_def": "TableButcher", "bills_count": 0}], [{"id": 5, "thing_def": "FueledStove",
                                                                      "bills_count": 15}]],
)
@pytest.mark.parametrize("food", [0.5, 5.0])
def test_no_selectable_table_hides_the_tool_even_with_low_food(tables: list[dict[str, Any]], food: float) -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=food), domain="MOOD", colony=_colony(tables=tables))
    assert MEAL_BILL_TOOL not in result.names
    assert result.meal_tool_reason == "hidden:no_meal_work_table"


@pytest.mark.parametrize("domain", NON_FOOD_DOMAINS)
def test_flag_on_trigger_false_keeps_the_current_selection(domain: str) -> None:
    off = _off_names(domain, 5.0, bills=BILLED)
    on = retrieve_semantic_tools(_obs(food_days=5.0), domain=domain, colony=_colony(bills=BILLED))
    assert on.names == off


def test_without_colony_state_the_trigger_cannot_fire() -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=1.0), domain="MOOD")
    assert MEAL_BILL_TOOL not in result.names
    assert result.meal_tool_reason == MEAL_TOOL_HIDDEN_NO_COLONY


def test_run_route_records_hidden_reason(caplog: pytest.LogCaptureFixture) -> None:
    _on()
    with caplog.at_level(logging.INFO, logger="rimplayer.planner.router"):
        decision, _runtime = _route(1.0, bills=BILLED)
    assert MEAL_BILL_TOOL not in decision.raw["retrieved_tools"]
    assert decision.raw["meal_tool"] == "hidden:meal_bill_present"
    assert "presented=False reason=hidden:meal_bill_present" in caplog.text


def test_reason_code_lands_in_the_planner_decision_ledger_row(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "trig.sqlite3")
    fake = SimpleNamespace(
        run_id="run-t", strategy="s", ledger=ledger, planner_route="needle", needle_confidence=0.9,
        _last_needle_rag={},
    )
    raw = {"meal_tool": MEAL_TOOL_SHOWN_TABLE}
    graph = GraphState(
        snapshot_id="x", observation_tick=1, observation=_obs(),
        needle_proposal=PlannerDecision(proposals=[SemanticProposal(tool=MEAL_BILL_TOOL)], source="needle", raw=raw),
        final_proposals=[SemanticProposal(tool=MEAL_BILL_TOOL)],
    )
    GameLoop._record_strategy(fake, "tl", 100, [], graph)  # type: ignore[arg-type]
    plain = graph.model_copy(update={"needle_proposal": PlannerDecision(source="needle", raw={})})
    GameLoop._record_strategy(fake, "tl", 200, [], plain)  # type: ignore[arg-type]
    rows = ledger._conn.execute("SELECT game_tick, proposal_json FROM planner_decisions ORDER BY game_tick").fetchall()
    assert json.loads(rows[0][1])["meal_tool"] == MEAL_TOOL_SHOWN_TABLE
    assert "meal_tool" not in json.loads(rows[1][1])


# --- flag OFF: byte identity --------------------------------------------------------------------


@pytest.mark.parametrize(("meal", "food"), [(False, False), (True, False), (False, True)])
def test_flag_off_retrieval_catalogue_prompt_and_context_identical(meal: bool, food: bool) -> None:
    set_needle_meal_bill_enabled(meal)
    set_food_thaw_02_enabled(food)
    set_meal_bill_trigger_food_days(99.0)
    for domain in ("MOOD", "RESEARCH", "FOOD"):
        for food_days in (0.5, 5.0):
            result = retrieve_semantic_tools(_obs(food_days=food_days), domain=domain, colony=_colony())
            assert result.meal_tool_reason is None
            assert MEAL_BILL_TOOL not in result.names
            assert "meal_tool_reason" not in result.model_dump(exclude_defaults=True)
    assert catalogue_sha256([_tool_schema(t) for t in NEEDLE_CATALOGUE_TOOLS]) == BASELINE_CATALOGUE_SHA256
    assert catalogue_sha256([_tool_schema(t) for t in needle_catalogue_definitions()]) == BASELINE_CATALOGUE_SHA256
    assert _sha(NEEDLE_SYSTEM) == BASELINE_NEEDLE_SYSTEM_SHA256
    assert _sha(_context_fixture()) == BASELINE_CONTEXT_SHA256


def test_flag_off_run_route_has_no_meal_key() -> None:
    state = _colony()
    obs = build_observation(state, [], []).model_copy(update={"food_days": 5.0})
    config = Settings(ai_mode=AiMode.NEEDLE, needle_enabled=True, cloud_enabled=False)
    decision, _r, _n = asyncio.run(
        run_route(obs, state, config, NeedlePlanner(_ScriptedNeedle([])), _NoCloud())  # type: ignore[arg-type]
    )
    assert "meal_tool" not in decision.raw
    assert MEAL_BILL_TOOL not in decision.raw["retrieved_tools"]


def test_flag_on_catalogue_hash_unchanged_by_the_trigger() -> None:
    _on()
    on = needle_catalogue_definitions(meal_bill=True)
    assert catalogue_sha256([_tool_schema(t) for t in on]) == MEAL_ON_CATALOGUE_SHA256
    assert _sha(NEEDLE_SYSTEM) == BASELINE_NEEDLE_SYSTEM_SHA256


# --- commitment priority, Firefighter, heuristic -------------------------------------------------


def test_commitment_priority_tools_do_not_push_out_the_triggered_tool() -> None:
    _on()
    base = retrieve_semantic_tools(_obs(food_days=5.0), domain="MOOD", colony=_colony())
    merged = with_priority_tools(base, ["rebalance_work", "assign_backup_role", "change_research_priority"])
    assert MEAL_BILL_TOOL in merged.names
    assert merged.meal_tool_reason == MEAL_TOOL_SHOWN_TABLE
    assert len(merged.names) == len(base.names)
    assert merged.names[:3] == ["rebalance_work", "assign_backup_role", "change_research_priority"]


def test_with_priority_tools_marks_no_slot_if_the_tool_must_go() -> None:
    _on()
    base = retrieve_semantic_tools(_obs(food_days=5.0), domain="MOOD", colony=_colony(), max_tools=4)
    front = ["rebalance_work", "assign_backup_role", "change_research_priority", "increase_cleaning"]
    merged = with_priority_tools(base, front)
    assert MEAL_BILL_TOOL not in merged.names
    assert merged.meal_tool_reason == MEAL_TOOL_HIDDEN_NO_SLOT


def test_firefighter_still_reserved_when_the_trigger_fires() -> None:
    _on()
    result = retrieve_semantic_tools(_obs(food_days=1.0), domain="MOOD", colony=_colony())
    assert MEAL_BILL_TOOL in result.names
    for tool in result.as_tool_definitions():
        assert "Firefighter" not in str(tool.parameters)
    state = _colony()
    for name, key in (("rebalance_work", "emphasis"), ("assign_backup_role", "role")):
        proposal = SemanticProposal(tool=name, args={key: "Firefighter"})
        assert FIREFIGHTER_RESERVED in validate_decision(PlannerDecision(proposals=[proposal]), state)
        assert route_semantic_proposal(proposal, state, SOURCE) == []


def test_heuristic_fallback_never_emits_the_triggered_tool() -> None:
    _on()
    for food in (0.2, 1.0, 5.0):
        decision, _runtime = _route(food, runtime=HeuristicNeedleRuntime())
        assert MEAL_BILL_TOOL in decision.raw["retrieved_tools"]
        assert all(item.tool != MEAL_BILL_TOOL for item in decision.proposals)
