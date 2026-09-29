"""ADR-V2_1-NEEDLE-SCHEMA-01 §8.1: typed commitment slots in the Needle output schema (offline)."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import random
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.commitments.actionability import (
    ACTION_PATH_INEFFECTIVE,
    NO_VERIFIED_ACTION_PATH,
    actionability,
    matching_path,
)
from rimplayer.commitments.candidates import generate_candidates
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.linkage import (
    EXPLICIT,
    LINKED,
    PATH_MATCH,
    REJECTED,
    UNLINKED,
    CommitmentLinker,
    LedgerLinkStore,
    target_fields,
)
from rimplayer.commitments.models import Commitment, CommitmentEventKind, CommitmentStatus
from rimplayer.commitments.runtime import CommitmentRuntime
from rimplayer.commitments.store import MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.council.models import CommitmentProposal
from rimplayer.models import PRIORITY_RANK, WORK_TYPE_DEF_NAMES, Priority
from rimplayer.planner import needle as needle_module
from rimplayer.planner.capability_router import route_semantic_proposal, route_semantic_proposals
from rimplayer.planner.commitment_slots import (
    COMMITMENT_NOT_ACTIVE,
    COMMITMENT_UNKNOWN,
    DUPLICATE_SLOT,
    ILLEGAL_TOOL,
    INVALID_ARGS,
    OUT_OF_CANDIDATES,
    OWNER_KEY,
    CycleBinding,
    bind_slots,
    expand,
    resolve_slot_proposals,
    schema_effective,
    schema_requested,
    slot_arg_issue,
)
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner, _tool_schema
from rimplayer.planner.prompts import NEEDLE_SYSTEM, NEEDLE_SYSTEM_COMMITMENT_SLOTS
from rimplayer.planner.router import with_priority_tools
from rimplayer.planner.semantic_registry import (
    ADVANCE_COMMITMENT_TOOL,
    COMMITMENT_SLOT_TOKENS,
    SEMANTIC_REGISTRY,
    needle_catalogue_definitions,
    presented_eligible_count,
    registry_size,
)
from rimplayer.planner.state import PlannerDecision, PlannerObservation, SemanticProposal
from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS
from rimplayer.planner.validators import validate_decision
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.needle_context import NeedleContextBuilder, request_from_observation
from rimplayer.strategy.tool_index import catalogue_sha256

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "rimplayer"
COMMITMENTS_ACT_CLOSEOUT = ROOT / "artifacts" / "v2_commitments_act" / "20260929_105845" / "CLOSEOUT.json"

# Flag-OFF baseline captured at 29bc748 with the fixture in _context_fixture(). The catalogue digest was
# re-pinned by ADR-V2_1-HIERARCHY-THAW-04 (Firefighter removed from the work-type enum); it was
# 614fff525b457f0e684de62d1f40dcb36736ac6fb35a229d8b5843f2eaeeb715 before. System and context unchanged.
BASELINE_CATALOGUE_SHA256 = "964182b4e6cf731ba34a5d292c50b5b538b2537b02bcfda44d8c82850d131ca2"
BASELINE_CATALOGUE_COUNT = 18
BASELINE_NEEDLE_SYSTEM_SHA256 = "a195405a67594b5f9198dfda01f7a29a58719c8a8f56ce3cfbde750be5c46a7f"
BASELINE_CONTEXT_SHA256 = "0d136f4ef1476554317575beb1f198705d6b5eea4a117fc66f5c479858f5ae78"

TREE = {"projects": [{"name": "RecurveBow"}, {"name": "Pemmican"}]}
TREE_NO_BOW = {"projects": [{"name": "Pemmican"}, {"name": "Beer"}]}
GUARDIANS = ["POPULATION_WORKFORCE", "TECHNOLOGY_RESEARCH", "RESOURCES_LOGISTICS"]
MANUAL = {"Cooking": 1, "Doctor": 2, "Growing": 3, "Research": 4}
SIMPLE = {"Cooking": 3, "Doctor": 3, "Growing": 3, "Research": 3}
HAUL = "workforce.work_type_covered:Hauling"
CONS = "workforce.work_type_covered:Construction"
RESEARCH = "research.any_target_active"
FORBID = "logistics.no_forbidden_food"
SOURCE = "planner:needle"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pawn(pid: int, works: dict[str, int]) -> dict[str, Any]:
    return {
        "id": pid,
        "name": f"P{pid}",
        "colonist_medical_info": {"is_dead": False, "is_downed": False, "hediffs": []},
        "colonist_work_info": {
            "work_priorities": [
                {"work_type": name, "priority": value, "is_totally_disabled": False}
                for name, value in works.items()
            ]
        },
    }


def _state(works: dict[str, int] | None = None, tree: dict[str, Any] | None = None) -> ColonyState:
    forbidden = {"def_name": "MealSimple", "categories": ["FoodMeals"], "stack_count": 3, "is_forbidden": True}
    state = ColonyState(
        game_tick=120000,
        pawns=[_pawn(11, works or MANUAL), _pawn(12, works or MANUAL)],
        things=[forbidden],
        resources={"critical_resources": {"medicine_total": 7}},
        research={"progress": {"name": "none"}, **(tree or TREE)},
    )
    state.derived = compute_derived(state)
    return state


def _ledger(objectives: list[str], state: ColonyState | None = None) -> tuple[CommitmentLedger, ColonyState]:
    state = state or _state()
    ledger = CommitmentLedger(MemoryCommitmentStore(), "run")
    candidates = generate_candidates(state, active_guardians=GUARDIANS)
    proposals = [
        CommitmentProposal(
            objective_id=oid,
            domain=candidates.by_id()[oid].domain,
            priority_order=index + 1,
            phase="NEAR",
            strategic_reason="close the gap",
            due_in_game_hours=candidates.by_id()[oid].allowed_horizon_hours[1],
            review_in_game_hours=2.0,
        )
        for index, oid in enumerate(objectives)
    ]
    ledger.materialize(directive_id="d1", proposals=proposals, candidates=candidates, tick=state.game_tick)
    return ledger, state


def _cid(ledger: CommitmentLedger, objective_id: str) -> str:
    return next(row.commitment_id for row in ledger.all() if row.objective_id == objective_id)


def _rows(ledger: CommitmentLedger) -> dict[str, Commitment]:
    return {row.commitment_id: row for row in ledger.all()}


def _slot(target: object = "T1", **extra: object) -> SemanticProposal:
    return SemanticProposal(tool=ADVANCE_COMMITMENT_TOOL, args={"target": target, **extra})


def _candidates(*extra: str) -> list[str]:
    return [ADVANCE_COMMITMENT_TOOL, "rebalance_work", "assign_backup_role", "prioritize_survival_tech",
            "change_research_priority", "hold_current_plan", *extra]


def _validator(state: ColonyState, names: list[str] | None) -> Any:
    def _run(expanded: SemanticProposal) -> list[str]:
        return validate_decision(PlannerDecision(proposals=[expanded]), state, candidate_tools=names)

    return _run


def _resolve(
    proposals: list[SemanticProposal],
    binding: CycleBinding,
    rows: dict[str, Commitment],
    state: ColonyState,
    *,
    needle_route: bool = True,
    names: list[str] | None = None,
) -> list[Any]:
    names = _candidates() if names is None else names
    return resolve_slot_proposals(
        proposals, binding, rows, state, needle_route=needle_route, candidate_names=names,
        validate=_validator(state, names),
    )


def _strip(rows: list[Any]) -> list[tuple[Any, ...]]:
    return [(i.kind, i.args, i.idempotency_key, i.priority, i.source) for i in rows]


# --- flag wiring -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("commitments", "actions", "schema", "effective"),
    [
        (False, False, False, False),
        (True, True, False, False),
        (False, True, True, False),
        (True, False, True, False),
        (True, True, True, True),
    ],
)
def test_flag_effective_only_with_both_commitment_flags(
    commitments: bool, actions: bool, schema: bool, effective: bool
) -> None:
    settings = Settings(
        commitments_enabled=commitments,
        commitment_actions_enabled=actions,
        needle_commitment_schema_enabled=schema,
    )
    assert schema_requested(settings) is schema
    assert schema_effective(settings) is effective


def test_flag_default_off() -> None:
    assert Settings().needle_commitment_schema_enabled is False
    assert schema_effective(Settings()) is False


# --- flag-OFF invariance ---------------------------------------------------------------------


def _context_fixture(candidate_extra: list[str] | None = None) -> str:
    ledger, state = _ledger([HAUL, RESEARCH])
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True)
    targets = runtime.needle_targets(state)
    obs = _obs().model_copy(update=target_fields(targets, 1000))
    retrieval = with_priority_tools(retrieve_semantic_tools(obs), [*(candidate_extra or []), *obs.commitment_tools])
    return NeedleContextBuilder().build(request_from_observation(obs, candidate_tools=retrieval.names)).text


def test_flag_off_catalogue_system_and_context_are_byte_identical_to_baseline() -> None:
    schemas = [_tool_schema(tool) for tool in NEEDLE_CATALOGUE_TOOLS]
    assert len(schemas) == BASELINE_CATALOGUE_COUNT
    assert catalogue_sha256(schemas) == BASELINE_CATALOGUE_SHA256
    assert needle_catalogue_definitions() == NEEDLE_CATALOGUE_TOOLS
    assert ADVANCE_COMMITMENT_TOOL not in {tool.name for tool in NEEDLE_CATALOGUE_TOOLS}
    assert _sha(NEEDLE_SYSTEM) == BASELINE_NEEDLE_SYSTEM_SHA256
    assert _sha(_context_fixture()) == BASELINE_CONTEXT_SHA256
    assert ADVANCE_COMMITMENT_TOOL not in {spec.name for spec in SEMANTIC_REGISTRY}
    assert registry_size() == len(SEMANTIC_REGISTRY)
    assert presented_eligible_count() == BASELINE_CATALOGUE_COUNT


def test_flag_on_catalogue_adds_one_static_tool_and_system_sentence() -> None:
    on = needle_catalogue_definitions(commitment_schema=True)
    assert [tool.name for tool in on[:-1]] == [tool.name for tool in NEEDLE_CATALOGUE_TOOLS]
    assert len(on) == BASELINE_CATALOGUE_COUNT + 1
    schema = _tool_schema(on[-1])
    assert schema["name"] == ADVANCE_COMMITMENT_TOOL
    assert schema["parameters"] == {
        "type": "object",
        "properties": {"target": {"type": "string", "enum": ["T1", "T2", "T3"]}},
        "required": ["target"],
    }
    assert catalogue_sha256([_tool_schema(t) for t in on]) != BASELINE_CATALOGUE_SHA256
    assert NEEDLE_SYSTEM_COMMITMENT_SLOTS.startswith(NEEDLE_SYSTEM)
    assert "mutate work priorities" in NEEDLE_SYSTEM_COMMITMENT_SLOTS
    assert "advance_commitment(target)" in NEEDLE_SYSTEM_COMMITMENT_SLOTS


class _FakeNeedle:
    last: dict[str, Any] = {}

    def __init__(self, **kwargs: Any) -> None:
        type(self).last = kwargs


def _cactus(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> Any:
    monkeypatch.setitem(sys.modules, "needle", SimpleNamespace(Needle=_FakeNeedle))
    return needle_module.CactusNeedleRuntime(**kwargs)


def test_runtime_construction_flag_off_matches_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = _cactus(monkeypatch)
    assert _FakeNeedle.last["system"] == NEEDLE_SYSTEM
    assert catalogue_sha256(_FakeNeedle.last["tools"]) == BASELINE_CATALOGUE_SHA256
    meta = runtime.runtime_metadata()
    assert "system_prompt_sha256" not in meta and "commitment_schema_enabled" not in meta
    assert meta["tool_count_catalogue"] == BASELINE_CATALOGUE_COUNT


def test_runtime_construction_flag_on_records_prompt_hash(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runtime = _cactus(monkeypatch, commitment_schema=True, tool_index_path=str(tmp_path / "tools.idx"))
    assert _FakeNeedle.last["system"] == NEEDLE_SYSTEM_COMMITMENT_SLOTS
    assert [tool["name"] for tool in _FakeNeedle.last["tools"]][-1] == ADVANCE_COMMITMENT_TOOL
    meta = runtime.runtime_metadata()
    assert meta["commitment_schema_enabled"] is True
    assert meta["system_prompt_sha256"] == _sha(NEEDLE_SYSTEM_COMMITMENT_SLOTS)
    assert meta["tool_count_catalogue"] == BASELINE_CATALOGUE_COUNT + 1
    assert meta["catalogue_sha256"] == catalogue_sha256(_FakeNeedle.last["tools"]) != BASELINE_CATALOGUE_SHA256


def test_load_runtime_passes_schema_only_when_effective(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    class _Rt:
        loaded_layers = None

        def __init__(self, **kwargs: Any) -> None:
            seen.append(kwargs)

    monkeypatch.setattr(needle_module, "CactusNeedleRuntime", _Rt)
    monkeypatch.setattr(needle_module, "runtime_status_label", lambda _rt: "X")
    needle_module.load_needle_runtime(Settings(needle_commitment_schema_enabled=True))
    needle_module.load_needle_runtime(
        Settings(commitments_enabled=True, commitment_actions_enabled=True, needle_commitment_schema_enabled=True)
    )
    assert "commitment_schema" not in seen[0]
    assert seen[1]["commitment_schema"] is True


def test_flag_off_routing_and_link_rows_unchanged(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    ledger, state = _ledger([HAUL])
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True)
    loop._commitments = runtime
    loop.planner_route = "needle"
    targets = runtime.needle_targets(state)
    proposals = [
        SemanticProposal(tool="increase_hauling"),
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Cleaning", "commitment": "c1"}),
        SemanticProposal(tool="increase_cleaning"),
    ]
    assert loop._bind_commitment_slots(targets, target_fields(targets, state.game_tick)) is None
    assert loop._slot_route_kwargs(None, None) == {}
    routed = loop._commitment_routed(proposals, state, SOURCE, targets, state.game_tick)
    assert _strip(routed) == _strip(route_semantic_proposals([proposals[0], proposals[2]], state, SOURCE))
    assert runtime.linker is not None
    rows = runtime.linker.store.all("run")
    summary = [(r.tool, r.verdict, r.link_method, r.reason, r.via_slot) for r in rows]
    assert list(dict.fromkeys(summary)) == [
        ("increase_hauling", LINKED, PATH_MATCH, "", None),
        ("rebalance_work", REJECTED, EXPLICIT, "INTENT_OUT_OF_PATH", None),
        ("increase_cleaning", UNLINKED, "", "", None),
    ]


# --- binding ---------------------------------------------------------------------------------


@pytest.mark.parametrize("count", [0, 1, 2, 3])
def test_binding_follows_thaw03_target_order(count: int) -> None:
    objectives = [HAUL, RESEARCH, CONS][:count]
    ledger, state = _ledger(objectives)
    targets = CommitmentLinker(ledger).targets(state)
    binding = bind_slots(targets, cycle=7)
    assert [item.slot for item in binding.slots] == list(COMMITMENT_SLOT_TOKENS[:count])
    assert [item.objective_id for item in binding.slots] == objectives
    assert [item.commitment_id for item in binding.slots] == [t.commitment.commitment_id for t in targets]
    assert binding.presented is (count > 0)
    assert binding.cycle == 7
    assert binding.as_dict()["slots"].keys() == set(COMMITMENT_SLOT_TOKENS[:count])


def test_binding_never_exceeds_three_slots() -> None:
    ledger, state = _ledger([HAUL, RESEARCH, CONS])
    targets = CommitmentLinker(ledger).targets(state)
    binding = bind_slots([*targets, *targets], cycle=0)
    assert [item.slot for item in binding.slots] == ["T1", "T2", "T3"]


def _obs(**kwargs: object) -> PlannerObservation:
    base: dict[str, object] = {
        "planner_request_id": "t1",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 4.0,
        "commander_brief": "Commander policy Moderate. Objectives: Keep food above four days",
        "hard_constraints": ["No recruitment until the food buffer is stable."],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def test_context_prefixes_slot_tokens_and_presents_tool_when_bound() -> None:
    text = _context_fixture([ADVANCE_COMMITMENT_TOOL])
    lines = text.splitlines()
    slot_lines = [line for line in lines if re.match(r"^T[123] ", line)]
    assert [line.split(" ", 1)[0] for line in slot_lines] == ["T1", "T2"]
    assert slot_lines[0].startswith(f"T1 {HAUL}: rebalance_work emphasis=Hauling")
    assert not any(line.startswith("TARGET ") for line in lines)
    assert all(len(line) <= 96 for line in slot_lines)
    tools_line = next(line for line in lines if line.startswith("TOOLS "))
    assert tools_line.startswith(f"TOOLS {ADVANCE_COMMITMENT_TOOL}|")
    for forbidden in ("cmt-", "11", "12", "RecurveBow"):
        assert forbidden not in "\n".join(slot_lines)


def _oversize_obs(targets: list[str]) -> PlannerObservation:
    return _obs(
        hard_constraints=[f"hard constraint number {i} " + "x" * 120 for i in range(12)],
        commitment_targets=targets,
    )


def test_oversize_context_drops_targets_binds_nothing_and_hides_tool() -> None:
    targets = [f"TARGET c1 {HAUL}: rebalance_work emphasis=Hauling due 5h"]
    names = [ADVANCE_COMMITMENT_TOOL, "rebalance_work", "hold_current_plan"]
    built = NeedleContextBuilder().build(
        request_from_observation(_oversize_obs(targets), candidate_tools=names, max_chars=2000, target_chars=1750)
    )
    assert "targets" in built.dropped_sections
    assert ADVANCE_COMMITMENT_TOOL not in built.text
    assert not re.search(r"^T1 ", built.text, flags=re.MULTILINE)


class _ScriptedRuntime:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.prompts: list[str] = []

    async def generate(self, prompt: str) -> dict[str, Any]:
        self.prompts.append(prompt)
        return self.payload


def test_needle_planner_presents_slot_and_keeps_slot_proposal() -> None:
    runtime = _ScriptedRuntime({"tools": [{"tool": ADVANCE_COMMITMENT_TOOL, "args": {"target": "T1"}}]})
    obs = _obs(commitment_targets=[f"TARGET c1 {HAUL}: rebalance_work emphasis=Hauling due 5h"])
    names = [ADVANCE_COMMITMENT_TOOL, "rebalance_work", "hold_current_plan"]
    decision = asyncio.run(NeedlePlanner(runtime).decide(obs, [], candidate_names=names))
    assert [p.tool for p in decision.proposals] == [ADVANCE_COMMITMENT_TOOL]
    assert decision.raw["commitment_slots"] == "presented"
    assert "\nT1 " in runtime.prompts[0]


def test_needle_planner_filters_slot_proposal_when_targets_dropped() -> None:
    runtime = _ScriptedRuntime(
        {"tools": [{"tool": ADVANCE_COMMITMENT_TOOL, "args": {"target": "T1"}}, {"tool": "hold_current_plan"}]}
    )
    obs = _oversize_obs([f"TARGET c1 {HAUL}: rebalance_work emphasis=Hauling due 5h"])
    names = [ADVANCE_COMMITMENT_TOOL, "rebalance_work", "hold_current_plan"]
    decision = asyncio.run(NeedlePlanner(runtime).decide(obs, [], candidate_names=names))
    assert [p.tool for p in decision.proposals] == ["hold_current_plan"]
    assert decision.raw["commitment_slots"] == "dropped"
    assert ADVANCE_COMMITMENT_TOOL not in decision.raw["retrieved_tools"]


def test_needle_planner_raw_unchanged_without_slot_candidate() -> None:
    runtime = _ScriptedRuntime({"tools": [{"tool": "hold_current_plan"}]})
    decision = asyncio.run(NeedlePlanner(runtime).decide(_obs(), [], candidate_names=["hold_current_plan"]))
    assert "commitment_slots" not in decision.raw


def test_loop_clears_binding_when_needle_reports_targets_dropped(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    binding = CycleBinding(cycle=3, slots=bind_slots(_targets([HAUL])[0], 3).slots)
    kept = loop._slot_route_kwargs(binding, SimpleNamespace(raw={"commitment_slots": "presented",
                                                                 "retrieved_tools": ["a"]}))
    cleared = loop._slot_route_kwargs(binding, SimpleNamespace(raw={"commitment_slots": "dropped"}))
    assert kept["slot_binding"].presented and kept["candidate_names"] == ["a"]
    assert not cleared["slot_binding"].presented and cleared["candidate_names"] is None


def _targets(
    objectives: list[str], state: ColonyState | None = None
) -> tuple[list[Any], CommitmentLedger, ColonyState]:
    ledger, state = _ledger(objectives, state)
    return CommitmentLinker(ledger).targets(state), ledger, state


# --- expansion -------------------------------------------------------------------------------


def test_work_commitment_expands_to_rebalance_work_in_manual_mode() -> None:
    _, ledger, state = _targets([CONS])
    expanded, reason = expand(ledger.all()[0], state)
    assert reason is None
    assert expanded == SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction"})


def test_work_commitment_has_no_path_in_simple_mode() -> None:
    _, ledger, _ = _targets([CONS])
    expanded, reason = expand(ledger.all()[0], _state(SIMPLE))
    assert expanded is None and reason is not None and reason.startswith(NO_VERIFIED_ACTION_PATH)


def test_research_commitment_expands_to_survival_tech_when_recurve_bow_allowlisted() -> None:
    _, ledger, state = _targets([RESEARCH])
    expanded, reason = expand(ledger.all()[0], state)
    assert reason is None and expanded == SemanticProposal(tool="prioritize_survival_tech", args={})


def test_research_commitment_uses_first_allowlisted_project_without_recurve_bow() -> None:
    _, ledger, _ = _targets([RESEARCH])
    expanded, reason = expand(ledger.all()[0], _state(tree=TREE_NO_BOW))
    assert reason is None
    assert expanded == SemanticProposal(tool="change_research_priority", args={"project": "Beer"})


def test_research_commitment_without_allowlist_has_no_path() -> None:
    _, ledger, _ = _targets([RESEARCH])
    expanded, reason = expand(ledger.all()[0], _state(tree={"projects": []}))
    assert expanded is None and reason is not None and reason.startswith(NO_VERIFIED_ACTION_PATH)


def test_unbindable_predicate_has_no_path() -> None:
    _, ledger, state = _targets([FORBID])
    expanded, reason = expand(ledger.all()[0], state)
    assert expanded is None and reason is not None and reason.startswith(NO_VERIFIED_ACTION_PATH)


def test_expansion_never_widens_property() -> None:
    base_ledger, base_state = _ledger([CONS, RESEARCH])
    work_row = next(r for r in base_ledger.all() if r.objective_id == CONS)
    research_row = next(r for r in base_ledger.all() if r.objective_id == RESEARCH)
    rng = random.Random(20260929)
    names = sorted(WORK_TYPE_DEF_NAMES)
    projects = ["RecurveBow", "Pemmican", "Beer", "Smithing", "Electricity"]
    checked = 0
    for _ in range(300):
        works = MANUAL if rng.random() < 0.7 else SIMPLE
        tree = {"projects": [{"name": p} for p in rng.sample(projects, rng.randint(0, len(projects)))]}
        state = _state(works, tree)
        if rng.random() < 0.5:
            row = work_row.model_copy(update={"completion_args": {"work": rng.choice(names), "min_pawns": 1}})
        else:
            row = research_row
        expanded, reason = expand(row, state)
        result = actionability(row.completion_predicate_id, row.completion_args, state)
        if expanded is None:
            assert reason is not None
            continue
        assert result.actionable
        assert matching_path(result, expanded.tool, expanded.args, state) is not None
        assert expanded.tool in {p.tool for p in result.paths}
        checked += 1
    assert checked > 50
    assert base_state is not None


# --- deny-by-default validation (V1–V9) ------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        {"target": "T1", "pawn": 1},
        {"target": "T1", "owning_commitment_id": "cmt-x"},
        {},
        {"slot": "T1"},
        {"target": "t1"},
        {"target": "T4"},
        {"target": 1},
        {"target": None},
        {"target": ["T1"]},
    ],
)
def test_invalid_slot_args_rejected_not_stripped(args: dict[str, Any]) -> None:
    assert slot_arg_issue(args) == INVALID_ARGS
    targets, ledger, state = _targets([CONS])
    [outcome] = _resolve([SemanticProposal(tool=ADVANCE_COMMITMENT_TOOL, args=args)], bind_slots(targets, 0),
                         _rows(ledger), state)
    assert outcome.reason == INVALID_ARGS and not outcome.accepted
    assert outcome.proposal.args == args
    issues = validate_decision(
        PlannerDecision(proposals=[SemanticProposal(tool=ADVANCE_COMMITMENT_TOOL, args=args)]),
        state,
        candidate_tools=_candidates(),
    )
    assert issues == [INVALID_ARGS]


@pytest.mark.parametrize("token", ["T1", "T2", "T3"])
def test_valid_slot_args_accepted_by_validator(token: str) -> None:
    assert slot_arg_issue({"target": token}) is None
    issues = validate_decision(PlannerDecision(proposals=[_slot(token)]), _state(), candidate_tools=_candidates())
    assert issues == []


def test_v1_validator_rejects_slot_tool_when_not_presented() -> None:
    state = _state()
    for names in (None, ["hold_current_plan", "rebalance_work"]):
        issues = validate_decision(PlannerDecision(proposals=[_slot()]), state, candidate_tools=names)
        assert issues == [ILLEGAL_TOOL]


def test_v1_route_and_presentation() -> None:
    targets, ledger, state = _targets([CONS])
    binding = bind_slots(targets, 0)
    [cloud] = _resolve([_slot()], binding, _rows(ledger), state, needle_route=False)
    [hidden] = _resolve([_slot()], binding.cleared(), _rows(ledger), state)
    [not_offered] = _resolve([_slot()], binding, _rows(ledger), state, names=["rebalance_work"])
    assert cloud.reason == ILLEGAL_TOOL
    assert hidden.reason == OUT_OF_CANDIDATES
    assert not_offered.reason == OUT_OF_CANDIDATES


def test_v4_unbound_slot_is_unknown() -> None:
    targets, ledger, state = _targets([CONS])
    [outcome] = _resolve([_slot("T2")], bind_slots(targets, 0), _rows(ledger), state)
    assert outcome.reason == COMMITMENT_UNKNOWN and outcome.binding is None


def test_v4_binding_is_per_cycle_only() -> None:
    targets, ledger, state = _targets([CONS])
    [outcome] = _resolve([_slot("T1")], CycleBinding(cycle=1), _rows(ledger), state)
    assert outcome.reason == OUT_OF_CANDIDATES


def test_v5_commitment_closed_after_binding() -> None:
    targets, ledger, state = _targets([CONS])
    binding = bind_slots(targets, 0)
    row = ledger.all()[0]
    ledger.transition(row, CommitmentStatus.DONE, CommitmentEventKind.DONE, tick=2)
    [outcome] = _resolve([_slot()], binding, _rows(ledger), state)
    assert outcome.reason == f"{COMMITMENT_NOT_ACTIVE}: DONE"
    [missing] = _resolve([_slot()], binding, {}, state)
    assert missing.reason == COMMITMENT_UNKNOWN


def test_v6_no_verified_path_now() -> None:
    targets, ledger, _ = _targets([CONS])
    [outcome] = _resolve([_slot()], bind_slots(targets, 0), _rows(ledger), _state(SIMPLE))
    assert outcome.reason is not None and outcome.reason.startswith(NO_VERIFIED_ACTION_PATH)


def test_v7_expanded_proposal_must_pass_validate_decision() -> None:
    targets, ledger, state = _targets([CONS])
    names = [ADVANCE_COMMITMENT_TOOL, "hold_current_plan"]
    [outcome] = _resolve([_slot()], bind_slots(targets, 0), _rows(ledger), state, names=names)
    assert outcome.reason == "out_of_candidates:rebalance_work"


def test_v8_duplicate_slot_dropped() -> None:
    targets, ledger, state = _targets([CONS, RESEARCH])
    outcomes = _resolve([_slot("T1"), _slot("T2"), _slot("T1")], bind_slots(targets, 0), _rows(ledger), state)
    assert [o.accepted for o in outcomes] == [True, True, False]
    assert outcomes[2].reason == DUPLICATE_SLOT


def test_v9_ineffective_path_refused() -> None:
    targets, ledger, state = _targets([CONS])
    row = ledger.all()[0]
    rows = {row.commitment_id: row.model_copy(update={"block_reason": f"{ACTION_PATH_INEFFECTIVE}: 3 failures"})}
    [outcome] = _resolve([_slot()], bind_slots(targets, 0), rows, state)
    assert outcome.reason == ACTION_PATH_INEFFECTIVE


def test_accepted_slot_carries_controller_side_owner_only() -> None:
    targets, ledger, state = _targets([CONS])
    [outcome] = _resolve([_slot()], bind_slots(targets, 0), _rows(ledger), state)
    assert outcome.accepted and outcome.expanded is not None
    assert outcome.expanded.tool == "rebalance_work"
    assert outcome.expanded.args == {"emphasis": "Construction", OWNER_KEY: _cid(ledger, CONS)}


# --- loop: expansion, link rows, routing -----------------------------------------------------


def _loop(tmp_path: Path) -> Any:
    from unittest.mock import MagicMock

    from rimplayer.ledger import Ledger
    from rimplayer.loop import GameLoop

    ledger = Ledger(tmp_path / "slots.sqlite3", settings=Settings())
    return GameLoop(
        observer=MagicMock(),
        executor=MagicMock(),
        lifecycle=MagicMock(),
        saves=MagicMock(),
        ledger=ledger,
        watchdog=MagicMock(),
        analyst=MagicMock(),
        settings=Settings(),
    )


def _slot_loop(tmp_path: Path, objectives: list[str], *, ledger_store: bool = False) -> tuple[Any, Any, Any, Any]:
    loop = _loop(tmp_path)
    ledger, state = _ledger(objectives)
    store = LedgerLinkStore(loop.ledger) if ledger_store else None
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True, link_store=store)
    loop._commitments = runtime
    loop._slot_schema = True
    loop.planner_route = "needle"
    targets = runtime.needle_targets(state)
    fields = target_fields(targets, state.game_tick)
    binding = loop._bind_commitment_slots(targets, fields)
    assert binding is not None and fields["commitment_tools"][0] == ADVANCE_COMMITMENT_TOOL
    return loop, runtime, state, (targets, binding, ledger)


def test_loop_expands_slot_to_existing_route_and_records_explicit_via_slot(tmp_path: Path) -> None:
    loop, runtime, state, (targets, binding, ledger) = _slot_loop(tmp_path, [CONS], ledger_store=True)
    routed = loop._commitment_routed(
        [_slot("T1")], state, SOURCE, targets, state.game_tick, slot_binding=binding, candidate_names=_candidates()
    )
    expected = route_semantic_proposals(
        [SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction"})], state, SOURCE
    )
    assert routed and _strip(routed) == _strip(expected)
    p8 = PRIORITY_RANK[Priority.P8_STRATEGIC]
    assert all(item.kind == "set_work_priority" and item.priority == p8 for item in routed)
    rows = runtime.linker.store.all("run")
    assert {(r.tool, r.verdict, r.link_method, r.via_slot, r.reason) for r in rows} == {
        ("rebalance_work", LINKED, EXPLICIT, "T1", "via_slot=T1")
    }
    assert all(r.commitment_id == _cid(ledger, CONS) and OWNER_KEY not in r.args for r in rows)
    assert {r.intent_id for r in rows} == {item.intent_id for item in routed}


def test_loop_rejects_invalid_slots_with_rejected_link_rows(tmp_path: Path) -> None:
    loop, runtime, state, (targets, binding, ledger) = _slot_loop(tmp_path, [CONS], ledger_store=True)
    proposals = [
        _slot("T1", pawn=1),
        _slot("t1"),
        _slot("T3"),
        _slot("T1"),
        _slot("T1"),
    ]
    routed = loop._commitment_routed(
        proposals, state, SOURCE, targets, state.game_tick, slot_binding=binding, candidate_names=_candidates()
    )
    assert routed and all(item.args["body"]["work"] == "Construction" for item in routed)
    rows = runtime.linker.store.all("run")
    rejected = [r for r in rows if r.verdict == REJECTED]
    assert [(r.tool, r.reason, r.via_slot) for r in rejected] == [
        (ADVANCE_COMMITMENT_TOOL, INVALID_ARGS, None),
        (ADVANCE_COMMITMENT_TOOL, INVALID_ARGS, None),
        (ADVANCE_COMMITMENT_TOOL, COMMITMENT_UNKNOWN, "T3"),
        (ADVANCE_COMMITMENT_TOOL, DUPLICATE_SLOT, "T1"),
    ]
    assert rejected[0].args == {"target": "T1", "pawn": 1}
    assert rejected[3].commitment_id == _cid(ledger, CONS)
    assert all(r.intent_id is None for r in rejected)


def test_loop_rejects_slot_from_cloud_route(tmp_path: Path) -> None:
    loop, runtime, state, (targets, binding, _) = _slot_loop(tmp_path, [CONS])
    loop.planner_route = "cloud"
    routed = loop._commitment_routed(
        [_slot("T1")], state, "planner:cloud", targets, state.game_tick, slot_binding=binding,
        candidate_names=_candidates(),
    )
    assert routed == []
    [row] = runtime.linker.store.all("run")
    assert (row.verdict, row.reason) == (REJECTED, ILLEGAL_TOOL)


def test_loop_other_tools_keep_path_match_and_unlinked_with_slots(tmp_path: Path) -> None:
    loop, runtime, state, (targets, binding, _) = _slot_loop(tmp_path, [CONS])
    proposals = [
        SemanticProposal(tool="assign_backup_role", args={"role": "Construction"}),
        SemanticProposal(tool="increase_cleaning"),
        _slot("T1"),
    ]
    loop._commitment_routed(
        proposals, state, SOURCE, targets, state.game_tick, slot_binding=binding, candidate_names=_candidates()
    )
    rows = runtime.linker.store.all("run")
    summary = [(r.tool, r.verdict, r.link_method, r.via_slot) for r in rows]
    assert ("assign_backup_role", LINKED, PATH_MATCH, None) in summary
    assert ("increase_cleaning", UNLINKED, "", None) in summary
    assert ("rebalance_work", LINKED, EXPLICIT, "T1") in summary


def test_slot_rejects_count_as_non_actions(tmp_path: Path) -> None:
    from rimplayer.commitments.linkage import NO_ACTION_CYCLES

    loop, runtime, state, (targets, binding, ledger) = _slot_loop(tmp_path, [CONS])
    for cycle in range(NO_ACTION_CYCLES):
        loop._commitment_routed(
            [_slot("T3")], state, SOURCE, targets, state.game_tick + cycle, slot_binding=binding,
            candidate_names=_candidates(),
        )
    events = [e for e in ledger.store.events("run") if e.kind == CommitmentEventKind.NEEDLE_NO_ACTION]
    assert len(events) == 1
    assert ledger.all()[0].status != CommitmentStatus.BLOCKED


def test_legacy_batch_path_never_routes_slot_tool() -> None:
    state = _state()
    assert route_semantic_proposal(_slot("T1"), state, SOURCE) == []


# --- router invariants / static --------------------------------------------------------------


def test_capability_router_ignores_controller_side_owner_key() -> None:
    state = _state()
    for tool, args in [
        ("rebalance_work", {"emphasis": "Construction"}),
        ("assign_backup_role", {"role": "Hauling"}),
        ("prioritize_survival_tech", {}),
        ("change_research_priority", {"project": "Pemmican"}),
    ]:
        plain = route_semantic_proposal(SemanticProposal(tool=tool, args=args), state, SOURCE)
        owned = route_semantic_proposal(
            SemanticProposal(tool=tool, args={**args, OWNER_KEY: "cmt-0123456789abcdef"}), state, SOURCE
        )
        assert plain and _strip(plain) == _strip(owned)


def test_capability_router_has_no_slot_branch() -> None:
    text = (SRC / "planner" / "capability_router.py").read_text(encoding="utf-8")
    assert ADVANCE_COMMITMENT_TOOL not in text
    assert "ADVANCE_COMMITMENT" not in text


FORBIDDEN_IMPORTS = (
    "rimplayer.transport",
    "rimplayer.executor",
    "rimplayer.rimapi",
    "rimplayer.authorization",
    "rimplayer.intents",
    "rimplayer.arbiter",
    "rimplayer.planner.capability_router",
    "rimplayer.planner.router",
    "httpx",
    "requests",
)


def test_commitment_slots_module_is_pure() -> None:
    path = SRC / "planner" / "commitment_slots.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(FORBIDDEN_IMPORTS), node.module
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(FORBIDDEN_IMPORTS), alias.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"intent", "ActionIntent", "open"}, node.func.id


def test_no_new_allowlist_route_or_dto() -> None:
    from rimplayer import authorization

    text = (SRC / "authorization.py").read_text(encoding="utf-8")
    assert ADVANCE_COMMITMENT_TOOL not in text
    assert "commitment" not in " ".join(dir(authorization)).lower()


# --- heuristic fallback ----------------------------------------------------------------------


def test_heuristic_runtime_never_emits_slot_tool() -> None:
    runtime = HeuristicNeedleRuntime()
    tool_lines = [
        f"TOOLS {ADVANCE_COMMITMENT_TOOL}",
        f"TOOLS {ADVANCE_COMMITMENT_TOOL}|rebalance_work|hold_current_plan",
        f"TOOLS {ADVANCE_COMMITMENT_TOOL}|expand_crops",
    ]
    states = [
        "STATE day=3 food_days=0.20 pop=3",
        "STATE day=3 food_days=4.00 pop=3 bleed=1",
        "STATE day=3 food_days=4.00 pop=3 backlog=5",
        "STATE day=3 food_days=4.00 pop=3",
    ]
    for tools in tool_lines:
        for state in states:
            payload = asyncio.run(runtime.generate(f"DOMAIN GENERAL\nT1 {CONS}: x\n{tools}\n{state}"))
            assert all(item["tool"] != ADVANCE_COMMITMENT_TOOL for item in payload["tools"])


# --- replay of the recorded commitments-act cycles -------------------------------------------


def _recorded_proposals() -> list[SemanticProposal]:
    closeout = json.loads(COMMITMENTS_ACT_CLOSEOUT.read_text(encoding="utf-8"))
    [entry] = closeout["per_commitment"]
    assert entry["objective"] == CONS
    proposals: list[SemanticProposal] = []
    for text in entry["needle_proposals"]:
        head = text.split(" (cycle", 1)[0].split()
        args = dict(token.split("=", 1) for token in head[1:])
        proposals.append(SemanticProposal(tool=head[0], args=args))
    return proposals


def test_replay_recorded_commitments_act_cycles_flag_on_matches_flag_off(tmp_path: Path) -> None:
    recorded = _recorded_proposals()
    assert [p.tool for p in recorded] == ["rebalance_work", "prioritize_survival_tech", "prioritize_survival_tech"]

    def _run(slots: bool) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        sub = tmp_path / ("on" if slots else "off")
        sub.mkdir()
        loop = _loop(sub)
        ledger, state = _ledger([CONS])
        runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True)
        loop._commitments = runtime
        loop._slot_schema = slots
        loop.planner_route = "needle"
        targets = runtime.needle_targets(state)
        binding = loop._bind_commitment_slots(targets, target_fields(targets, state.game_tick))
        routed: list[Any] = []
        for proposal in recorded:
            kwargs = {} if binding is None else {"slot_binding": binding, "candidate_names": _candidates()}
            routed += loop._commitment_routed([proposal], state, SOURCE, targets, state.game_tick, **kwargs) or []
        rows = [(r.tool, r.verdict, r.link_method, r.reason) for r in runtime.linker.store.all("run")]
        return _strip(routed), rows

    off_routed, off_rows = _run(False)
    on_routed, on_rows = _run(True)
    assert on_routed == off_routed
    assert on_rows == off_rows
    assert all(verdict == UNLINKED for _, verdict, _, _ in on_rows)
    assert not any(method == EXPLICIT for _, _, method, _ in on_rows)
