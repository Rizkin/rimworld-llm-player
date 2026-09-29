"""ADR-V2_1-HIERARCHY-THAW-05: increase_meal_production offered to Needle behind needle_meal_bill_enabled.

Offline only (mocked Needle runtime and transport). The controller picks the work table and the recipe
(FOOD-THAW-02 §3.4); the model only chooses the semantic tool, which has no parameters.
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import AuthorizationError, authorize
from rimplayer.config import AiMode, Settings
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.food_thaw import set_food_thaw_02_enabled
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult, ApiEnvelope, TransportCategory, TransportResult
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.planner import needle as needle_module
from rimplayer.planner.capability_router import route_semantic_proposal, route_semantic_proposals
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner, _tool_schema
from rimplayer.planner.prompts import NEEDLE_SYSTEM
from rimplayer.planner.router import build_observation, run_route
from rimplayer.planner.semantic_registry import (
    FIREFIGHTER_RESERVED,
    MEAL_BILL_ALREADY_PRESENT,
    MEAL_BILL_INVALID_ARGS,
    MEAL_BILL_NO_TABLE,
    MEAL_BILL_TOOL,
    get_tool,
    is_presented_eligible,
    meal_bill_effective,
    meal_bill_requested,
    meal_bill_tool_exposed,
    needle_catalogue_definitions,
    presented_eligible_count,
    presented_eligible_names,
    set_needle_meal_bill_enabled,
)
from rimplayer.planner.state import PlannerDecision, PlannerObservation, SemanticProposal
from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS
from rimplayer.planner.validators import validate_decision
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.tool_index import catalogue_sha256
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from tests.unit.test_needle_commitment_slots import (
    BASELINE_CATALOGUE_COUNT,
    BASELINE_CATALOGUE_SHA256,
    BASELINE_CONTEXT_SHA256,
    BASELINE_NEEDLE_SYSTEM_SHA256,
    _context_fixture,
)

# ADR-V2_1-HIERARCHY-THAW-05 §5: flag-ON native catalogue (19 tools, meal tool at registry position 3).
MEAL_ON_CATALOGUE_SHA256 = "cb28cb5a0f7acafe1e05671dd56a0443eaf78d0a7e568094df339eddb35dd1d8"
MEAL_AND_SLOTS_CATALOGUE_SHA256 = "f65a3879083fff055729f9af587d0aa510197ee741006a2a3b27740e78bdec9f"
BILL_ROUTE = "/api/v1/buildings/bills/add"
SOURCE = "planner:needle"
TABLES = [
    {"id": 35200, "thing_def": "FueledStove", "label": "fueled stove", "bills_count": 0},
    {"id": 35100, "thing_def": "TableButcher", "label": "butcher table", "bills_count": 0},
]


@pytest.fixture(autouse=True)
def _switches() -> Iterator[None]:
    set_food_thaw_02_enabled(False)
    set_needle_meal_bill_enabled(False)
    yield
    set_food_thaw_02_enabled(False)
    set_needle_meal_bill_enabled(False)


@pytest.fixture
def meal_on() -> None:
    set_food_thaw_02_enabled(True)
    set_needle_meal_bill_enabled(True)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pawn(pid: int) -> dict[str, Any]:
    return {
        "id": pid,
        "name": f"P{pid}",
        "colonist_medical_info": {"is_dead": False, "is_downed": False, "hediffs": []},
        "colonist_work_info": {
            "work_priorities": [{"work_type": "Cooking", "priority": 3, "is_totally_disabled": False}]
        },
    }


def _colony(tables: list[dict[str, Any]] | None = None, bills: list[dict[str, Any]] | None = None) -> ColonyState:
    state = ColonyState(
        game_tick=120000,
        map_id=0,
        pawns=[_pawn(11), _pawn(12)],
        bills=list(bills or []),
        raw_strategic={"/api/v1/map/work-tables": list(TABLES if tables is None else tables)},
    )
    state.derived = compute_derived(state)
    return state


def _obs(**kwargs: object) -> PlannerObservation:
    base: dict[str, object] = {
        "planner_request_id": "t1",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 2,
        "food_days": 1.0,
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def _meal(args: dict[str, Any] | None = None) -> SemanticProposal:
    return SemanticProposal(tool=MEAL_BILL_TOOL, args=dict(args or {}))


def _bills(intents: list[ActionIntent]) -> list[ActionIntent]:
    return [item for item in intents if item.kind == "bill_add"]


class _FakeNeedle:
    last: dict[str, Any] = {}

    def __init__(self, **kwargs: Any) -> None:
        type(self).last = kwargs


def _cactus(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> Any:
    monkeypatch.setitem(sys.modules, "needle", SimpleNamespace(Needle=_FakeNeedle))
    return needle_module.CactusNeedleRuntime(**kwargs)


class _ScriptedNeedle:
    """Stands in for the native runtime: returns fixed function calls, records the prompt."""

    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self.calls = calls
        self.prompts: list[str] = []

    async def generate(self, prompt: str) -> dict[str, Any]:
        self.prompts.append(prompt)
        return needle_module.needle_turn_to_payload({"function_calls": self.calls, "confidence": 0.9})


class _NoCloud:
    async def decide(self, *_args: Any, **_kwargs: Any) -> PlannerDecision:
        raise AssertionError("cloud must not be called in NEEDLE mode")


class _ScriptedCloud:
    def __init__(self, proposals: list[SemanticProposal]) -> None:
        self.proposals = proposals
        self.tools_seen: list[str] = []

    async def decide(self, _observation: Any, tools: list[Any]) -> PlannerDecision:
        self.tools_seen = [tool.name for tool in tools]
        return PlannerDecision(proposals=list(self.proposals), confidence=0.9, source="cloud")


class _ScriptedTransport(Transport):
    def __init__(self, data: object) -> None:
        super().__init__("http://127.0.0.1:8765")
        self.data = data
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, route: str, **kwargs: Any) -> TransportResult:
        self.calls.append({"method": method, "route": route, **kwargs})
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data=self.data, errors=[], warnings=[]),
            is_mutation=True,
        )


def _executor(tmp_path: Path, transport: Transport, states: list[ColonyState]) -> ActionExecutor:
    seq = list(states)

    async def observe() -> ColonyState:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    return ActionExecutor(
        transport, Ledger(tmp_path / "meal.sqlite3"), IntentArbiter(), Verifier(), observe, ExecutorContext(run_id="m")
    )


def _route(state: ColonyState, calls: list[dict[str, Any]], **settings: Any) -> tuple[PlannerDecision, str, Any]:
    runtime = _ScriptedNeedle(calls)
    config = Settings(ai_mode=AiMode.NEEDLE, needle_enabled=True, cloud_enabled=False, **settings)
    decision, route, _needle = asyncio.run(
        run_route(build_observation(state, [], []), state, config, NeedlePlanner(runtime), _NoCloud())  # type: ignore[arg-type]
    )
    return decision, route, runtime


# --- flag wiring ------------------------------------------------------------------------------


def test_flag_default_off() -> None:
    assert Settings.model_fields["needle_meal_bill_enabled"].default is False
    assert meal_bill_effective(Settings()) is False
    assert meal_bill_tool_exposed() is False


@pytest.mark.parametrize(
    ("meal", "food", "effective"),
    [(False, False, False), (True, False, False), (False, True, False), (True, True, True)],
)
def test_flag_effective_only_with_food_thaw_02(meal: bool, food: bool, effective: bool) -> None:
    settings = Settings(needle_meal_bill_enabled=meal, food_thaw_02_enabled=food)
    assert meal_bill_requested(settings) is meal
    assert meal_bill_effective(settings) is effective
    set_food_thaw_02_enabled(food)
    set_needle_meal_bill_enabled(meal)
    assert meal_bill_tool_exposed() is effective
    assert is_presented_eligible(get_tool(MEAL_BILL_TOOL)) is effective  # type: ignore[arg-type]


# --- flag OFF: byte identity --------------------------------------------------------------------


@pytest.mark.parametrize(("meal", "food"), [(False, False), (True, False), (False, True)])
def test_flag_off_catalogue_system_context_and_retrieval_identical(meal: bool, food: bool) -> None:
    set_needle_meal_bill_enabled(meal)
    set_food_thaw_02_enabled(food)
    schemas = [_tool_schema(tool) for tool in NEEDLE_CATALOGUE_TOOLS]
    assert catalogue_sha256(schemas) == BASELINE_CATALOGUE_SHA256
    assert catalogue_sha256([_tool_schema(t) for t in needle_catalogue_definitions()]) == BASELINE_CATALOGUE_SHA256
    assert _sha(NEEDLE_SYSTEM) == BASELINE_NEEDLE_SYSTEM_SHA256
    assert _sha(_context_fixture()) == BASELINE_CONTEXT_SHA256
    assert presented_eligible_count() == BASELINE_CATALOGUE_COUNT
    assert MEAL_BILL_TOOL not in presented_eligible_names()
    retrieval = retrieve_semantic_tools(_obs(), domain="FOOD", colony=_colony())
    assert MEAL_BILL_TOOL not in retrieval.names
    assert f"{MEAL_BILL_TOOL}:unrouted" in retrieval.stripped
    assert route_semantic_proposal(_meal(), _colony(), SOURCE) == []
    issues = validate_decision(PlannerDecision(proposals=[_meal({"recipe": "CookMealFine"})]), _colony())
    assert MEAL_BILL_INVALID_ARGS not in issues


def test_flag_off_runtime_construction_matches_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = _cactus(monkeypatch)
    assert _FakeNeedle.last["system"] == NEEDLE_SYSTEM
    assert catalogue_sha256(_FakeNeedle.last["tools"]) == BASELINE_CATALOGUE_SHA256
    assert "meal_bill_tool_enabled" not in runtime.runtime_metadata()


def test_load_runtime_passes_meal_bill_only_when_effective(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    class _Rt:
        loaded_layers = None

        def __init__(self, **kwargs: Any) -> None:
            seen.append(kwargs)

    monkeypatch.setattr(needle_module, "CactusNeedleRuntime", _Rt)
    monkeypatch.setattr(needle_module, "runtime_status_label", lambda _rt: "X")
    needle_module.load_needle_runtime(Settings(needle_meal_bill_enabled=True))
    needle_module.load_needle_runtime(Settings(food_thaw_02_enabled=True))
    needle_module.load_needle_runtime(Settings(needle_meal_bill_enabled=True, food_thaw_02_enabled=True))
    assert "meal_bill" not in seen[0] and "meal_bill" not in seen[1]
    assert seen[2]["meal_bill"] is True


# --- flag ON: catalogue ---------------------------------------------------------------------------


def test_flag_on_catalogue_adds_the_meal_tool_without_parameters() -> None:
    on = needle_catalogue_definitions(meal_bill=True)
    names = [tool.name for tool in on]
    assert len(on) == BASELINE_CATALOGUE_COUNT + 1
    assert [n for n in names if n != MEAL_BILL_TOOL] == [tool.name for tool in NEEDLE_CATALOGUE_TOOLS]
    assert names.index(MEAL_BILL_TOOL) == 2
    schema = _tool_schema(on[2])
    assert schema["parameters"] == {"type": "object", "properties": {}, "required": []}
    assert catalogue_sha256([_tool_schema(t) for t in on]) == MEAL_ON_CATALOGUE_SHA256
    both = needle_catalogue_definitions(commitment_schema=True, meal_bill=True)
    assert catalogue_sha256([_tool_schema(t) for t in both]) == MEAL_AND_SLOTS_CATALOGUE_SHA256
    assert "prioritize_food_infrastructure" not in names


def test_flag_on_runtime_records_catalogue(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime = _cactus(monkeypatch, meal_bill=True, tool_index_path=str(tmp_path / "tools.idx"))
    assert _FakeNeedle.last["system"] == NEEDLE_SYSTEM
    assert [tool["name"] for tool in _FakeNeedle.last["tools"]][2] == MEAL_BILL_TOOL
    meta = runtime.runtime_metadata()
    assert meta["meal_bill_tool_enabled"] is True
    assert meta["tool_count_catalogue"] == BASELINE_CATALOGUE_COUNT + 1
    assert meta["catalogue_sha256"] == MEAL_ON_CATALOGUE_SHA256
    assert "system_prompt_sha256" not in meta


def test_flag_on_exposes_the_tool_to_retrieval(meal_on: None) -> None:
    retrieval = retrieve_semantic_tools(_obs(), domain="FOOD", colony=_colony())
    assert MEAL_BILL_TOOL in retrieval.names
    assert MEAL_BILL_TOOL in presented_eligible_names()
    assert presented_eligible_count() == BASELINE_CATALOGUE_COUNT + 1


def test_flag_on_retrieval_strips_the_tool_without_table_or_with_a_meal_bill(meal_on: None) -> None:
    no_table = retrieve_semantic_tools(_obs(), domain="FOOD", colony=_colony(tables=[]))
    assert MEAL_BILL_TOOL not in no_table.names
    assert f"{MEAL_BILL_TOOL}:no_meal_work_table" in no_table.stripped
    billed = _colony(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 35200, "load_id": 0}])
    present = retrieve_semantic_tools(_obs(), domain="FOOD", colony=billed)
    assert MEAL_BILL_TOOL not in present.names
    assert f"{MEAL_BILL_TOOL}:meal_bill_present" in present.stripped


def test_legacy_food_infrastructure_tool_stays_hidden(meal_on: None) -> None:
    spec = get_tool("prioritize_food_infrastructure")
    assert spec is not None and not is_presented_eligible(spec)
    assert route_semantic_proposal(SemanticProposal(tool="prioritize_food_infrastructure"), _colony(), SOURCE) == []


# --- flag ON: Needle proposal -> router -> intent -> authorization -> executor ---------------------


def test_needle_proposal_resolves_stove_and_authorizes(meal_on: None, tmp_path: Path) -> None:
    state = _colony()
    decision, route, runtime = _route(
        state, [{"name": MEAL_BILL_TOOL, "arguments": {}}], needle_meal_bill_enabled=True, food_thaw_02_enabled=True
    )
    assert route == "needle"
    assert [p.tool for p in decision.proposals] == [MEAL_BILL_TOOL]
    assert decision.raw["validation"] == []
    assert MEAL_BILL_TOOL in decision.raw["retrieved_tools"]
    prompt = runtime.prompts[0]
    assert "35200" not in prompt and "CookMeal" not in prompt and "/api/" not in prompt
    intents = route_semantic_proposals(decision.proposals, state, SOURCE)
    bills = _bills(intents)
    assert len(bills) == 1
    assert bills[0].args == {
        "body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
        "query": {"building_id": 35200},
    }
    assert bills[0].idempotency_key == "strategy:meal-bill:35200"
    assert bills[0].source == SOURCE
    _allowed, body, query = authorize("POST", BILL_ROUTE, semantic="bill_add", body=bills[0].args["body"],
                                      query=bills[0].args["query"])
    assert body["recipe_def_name"] == "CookMealSimple" and query == {"building_id": 35200}
    after = _colony(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 35200, "load_id": 0}])
    transport = _ScriptedTransport({"load_id": 0, "recipe_def_name": "CookMealSimple"})
    executor = _executor(tmp_path, transport, [state, after])
    assert asyncio.run(executor.execute(bills[0])) == ActionResult.SUCCESS
    assert executor.last_outcome == MutationOutcome.VERIFIED_EFFECT
    assert [(c["route"], c["query"]) for c in transport.calls] == [(BILL_ROUTE, {"building_id": 35200})]


def test_router_prefers_electric_stove_then_lowest_id(meal_on: None) -> None:
    tables = [
        {"id": 900, "thing_def": "Campfire", "bills_count": 0},
        {"id": 700, "thing_def": "FueledStove", "bills_count": 0},
        {"id": 802, "thing_def": "ElectricStove", "bills_count": 0},
        {"id": 801, "thing_def": "ElectricStove", "bills_count": 15},
    ]
    bills = _bills(route_semantic_proposal(_meal(), _colony(tables=tables), SOURCE))
    assert [b.args["query"] for b in bills] == [{"building_id": 802}]


def test_no_table_is_rejected_with_a_reason(meal_on: None) -> None:
    state = _colony(tables=[{"id": 1, "thing_def": "TableButcher", "bills_count": 0}])
    issues = validate_decision(PlannerDecision(proposals=[_meal()]), state)
    assert issues == [MEAL_BILL_NO_TABLE]
    assert route_semantic_proposal(_meal(), state, SOURCE) == []
    full = _colony(tables=[{"id": 5, "thing_def": "FueledStove", "bills_count": 15}])
    assert validate_decision(PlannerDecision(proposals=[_meal()]), full) == [MEAL_BILL_NO_TABLE]


@pytest.mark.parametrize(
    "args",
    [
        {"recipe_def_name": "CookMealFine"},
        {"recipe": "CookMealSimple"},
        {"building_id": 35200},
        {"bill_id": 0},
        {"x": 10, "z": 10},
        {"route": BILL_ROUTE},
        {"count": 2},
    ],
)
def test_any_model_argument_is_rejected_not_stripped(meal_on: None, args: dict[str, Any]) -> None:
    state = _colony()
    assert validate_decision(PlannerDecision(proposals=[_meal(args)]), state) == [MEAL_BILL_INVALID_ARGS]
    assert route_semantic_proposal(_meal(args), state, SOURCE) == []


def test_needle_extra_arguments_fail_validation_and_route_nothing(meal_on: None) -> None:
    state = _colony()
    decision, _route_name, _rt = _route(
        state,
        [{"name": MEAL_BILL_TOOL, "arguments": {"recipe_def_name": "CookMealFine"}}],
        needle_meal_bill_enabled=True,
        food_thaw_02_enabled=True,
    )
    assert decision.escalation_reason == f"validation_failure:{MEAL_BILL_INVALID_ARGS}"
    assert route_semantic_proposals(decision.proposals, state, SOURCE) == []


@pytest.mark.parametrize("recipe", ["CookMealFine", "CookMealLavish", "Make_ComponentIndustrial", "cookmealsimple"])
def test_non_simple_recipe_refused_by_authorization(meal_on: None, recipe: str) -> None:
    with pytest.raises(AuthorizationError):
        authorize("POST", BILL_ROUTE, semantic="bill_add", body={"recipe_def_name": recipe, "repeat_mode": "Forever"},
                  query={"building_id": 35200})


def test_dedup_same_cycle_one_post_then_bill_present_rejects(meal_on: None, tmp_path: Path) -> None:
    state = _colony()
    bills = _bills(route_semantic_proposals([_meal(), _meal()], state, SOURCE))
    assert len(bills) == 2 and len({b.idempotency_key for b in bills}) == 1
    after = _colony(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 35200, "load_id": 0}])
    transport = _ScriptedTransport({"load_id": 0})
    executor = _executor(tmp_path, transport, [state, after])
    assert asyncio.run(executor.execute(bills[0])) == ActionResult.SUCCESS
    assert asyncio.run(executor.execute(bills[1])) == ActionResult.ALREADY_SATISFIED
    assert len(transport.calls) == 1
    assert validate_decision(PlannerDecision(proposals=[_meal()]), after) == [MEAL_BILL_ALREADY_PRESENT]
    assert route_semantic_proposal(_meal(), after, SOURCE) == []


def test_same_key_after_restart_is_already_satisfied_by_readback(meal_on: None, tmp_path: Path) -> None:
    present = _colony(bills=[{"recipe_def_name": "CookMealSimple", "building_id": 35200, "load_id": 0}])
    bill = _bills(route_semantic_proposal(_meal(), _colony(), SOURCE))[0]
    transport = _ScriptedTransport({"load_id": 1})
    executor = _executor(tmp_path, transport, [present])
    assert asyncio.run(executor.execute(bill)) == ActionResult.ALREADY_SATISFIED
    assert transport.calls == []


def test_cloud_escalation_shares_candidates_and_the_same_limits(meal_on: None) -> None:
    state = _colony()
    cloud = _ScriptedCloud([_meal({"building_id": 1})])
    config = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True,
                      needle_meal_bill_enabled=True, food_thaw_02_enabled=True)
    decision, route, _needle = asyncio.run(
        run_route(build_observation(state, [], []), state, config, NeedlePlanner(_ScriptedNeedle([])), cloud)  # type: ignore[arg-type]
    )
    assert route == "cloud" and MEAL_BILL_TOOL in cloud.tools_seen
    assert decision.proposals == []
    clean = validate_decision(PlannerDecision(proposals=[_meal()], source="cloud"), state)
    assert clean == []


# --- heuristic fallback and Firefighter (HIERARCHY-THAW-04) -------------------------------------


def test_heuristic_fallback_never_emits_the_meal_tool(meal_on: None) -> None:
    runtime = HeuristicNeedleRuntime()
    for tools in (MEAL_BILL_TOOL, f"{MEAL_BILL_TOOL}|hold_current_plan", f"{MEAL_BILL_TOOL}|expand_crops"):
        prompt = f"DOMAIN FOOD\nfood_days=0.2\nTOOLS {tools}"
        payload = asyncio.run(runtime.generate(prompt))
        assert all(item["tool"] != MEAL_BILL_TOOL for item in payload["tools"])


def test_firefighter_still_reserved_with_the_meal_flag_on(meal_on: None) -> None:
    for tool in needle_catalogue_definitions(meal_bill=True, commitment_schema=True):
        assert "Firefighter" not in str(tool.parameters)
    state = _colony()
    for name, key in (("rebalance_work", "emphasis"), ("assign_backup_role", "role")):
        proposal = SemanticProposal(tool=name, args={key: "Firefighter"})
        assert FIREFIGHTER_RESERVED in validate_decision(PlannerDecision(proposals=[proposal]), state)
        assert route_semantic_proposal(proposal, state, SOURCE) == []
    routed = route_semantic_proposal(_meal(), state, SOURCE)
    assert all(item.args.get("body", {}).get("work") != "Firefighter" for item in routed)
