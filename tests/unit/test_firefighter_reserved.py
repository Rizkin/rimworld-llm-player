"""ADR-V2_1-HIERARCHY-THAW-04: Firefighter is reserved for the P4 fire reflex; strategic planners never write it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from rimplayer.authorization import authorize
from rimplayer.commitments.linkage import (
    EXPLICIT,
    LINKED,
    PATH_MATCH,
    REJECTED,
    CommitmentLinker,
    target_fields,
)
from rimplayer.models import PRIORITY_RANK, WORK_TYPE_DEF_NAMES, Priority, WorkPriorityRequest
from rimplayer.planner.capability_router import route_semantic_proposal
from rimplayer.planner.commitment_slots import bind_slots, expand
from rimplayer.planner.needle import _tool_schema
from rimplayer.planner.semantic_registry import (
    FIREFIGHTER_RESERVED,
    SEMANTIC_REGISTRY,
    STRATEGIC_RESERVED_WORK_TYPES,
    STRATEGIC_WORK_TYPE_DEF_NAMES,
    needle_catalogue_definitions,
    reserved_work_issue,
    to_tool_definition,
    tool_definitions,
)
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS, SEMANTIC_TOOLS
from rimplayer.planner.validators import validate_decision
from rimplayer.reflexes import reflex_intents
from rimplayer.state import ColonyState, compute_derived
from rimplayer.work_policy import DAY0_PRIORITIES, SAFE_FLOOR
from tests.unit.test_needle_commitment_slots import (
    CONS,
    SOURCE,
    _candidates,
    _cid,
    _ledger,
    _resolve,
    _rows,
    _slot,
    _slot_loop,
    _state,
)

FIRE = "workforce.work_type_covered:Firefighter"
WORK_TOOLS = (("rebalance_work", "emphasis"), ("assign_backup_role", "role"), ("set_labour_emphasis", "work"))
SPELLINGS = ("Firefighter", "firefighter", "FIREFIGHTER", " Firefighter ")


def _firefighter_row(ledger: Any) -> Any:
    """Rewrite the one bound commitment to Firefighter (Council candidates never offer it; defence in depth)."""
    row = ledger.all()[0]
    fire = row.model_copy(
        update={"objective_id": FIRE, "completion_args": {"work": "Firefighter", "min_pawns": 1}}
    )
    ledger.store.save(fire)
    return fire


# --- the enum Needle and cloud see ----------------------------------------------------------


def test_reserved_set_is_exactly_firefighter_and_the_dto_set_is_whole() -> None:
    assert STRATEGIC_RESERVED_WORK_TYPES == frozenset({"Firefighter"})
    assert STRATEGIC_WORK_TYPE_DEF_NAMES == WORK_TYPE_DEF_NAMES - {"Firefighter"}
    assert len(STRATEGIC_WORK_TYPE_DEF_NAMES) == 21
    assert "Firefighter" in WORK_TYPE_DEF_NAMES
    assert WorkPriorityRequest(id=1, work="Firefighter", priority=1).work == "Firefighter"


@pytest.mark.parametrize(("tool", "param"), WORK_TOOLS)
def test_work_type_enums_exclude_firefighter(tool: str, param: str) -> None:
    [definition] = tool_definitions([tool])
    prop = _tool_schema(definition)["parameters"]["properties"][param]
    assert "Firefighter" not in prop["enum"]
    assert set(prop["enum"]) == STRATEGIC_WORK_TYPE_DEF_NAMES


@pytest.mark.parametrize("schema_on", [False, True])
def test_no_needle_catalogue_schema_mentions_firefighter(schema_on: bool) -> None:
    catalogue = needle_catalogue_definitions(commitment_schema=schema_on)
    blob = json.dumps([_tool_schema(tool) for tool in catalogue])
    assert "firefighter" not in blob.casefold()
    assert "firefighter" not in json.dumps([_tool_schema(tool) for tool in NEEDLE_CATALOGUE_TOOLS]).casefold()


def test_no_cloud_or_registry_tool_definition_mentions_firefighter() -> None:
    blob = json.dumps([to_tool_definition(spec).model_dump() for spec in SEMANTIC_REGISTRY])
    assert "firefighter" not in blob.casefold()
    assert "firefighter" not in json.dumps([tool.model_dump() for tool in SEMANTIC_TOOLS]).casefold()


# --- validator: a hallucinated Firefighter fails locally with a reason ----------------------


@pytest.mark.parametrize("spelling", SPELLINGS)
@pytest.mark.parametrize(("tool", "param"), WORK_TOOLS)
def test_validator_rejects_firefighter_in_every_work_arg(tool: str, param: str, spelling: str) -> None:
    proposal = SemanticProposal(tool=tool, args={param: spelling})
    assert reserved_work_issue(proposal.args) == FIREFIGHTER_RESERVED
    issues = validate_decision(PlannerDecision(proposals=[proposal]), _state())
    assert FIREFIGHTER_RESERVED in issues


def test_validator_rejects_firefighter_under_fallback_work_key() -> None:
    proposal = SemanticProposal(tool="rebalance_work", args={"work": "Firefighter"})
    issues = validate_decision(PlannerDecision(proposals=[proposal]), _state(), candidate_tools=["rebalance_work"])
    assert issues == [FIREFIGHTER_RESERVED]


@pytest.mark.parametrize("work", sorted(STRATEGIC_WORK_TYPE_DEF_NAMES))
def test_validator_accepts_every_other_work_type(work: str) -> None:
    proposal = SemanticProposal(tool="rebalance_work", args={"emphasis": work})
    assert validate_decision(PlannerDecision(proposals=[proposal]), _state(), candidate_tools=["rebalance_work"]) == []


# --- capability router: last-line deny for every model-chosen work type ---------------------


@pytest.mark.parametrize("spelling", SPELLINGS)
@pytest.mark.parametrize(("tool", "param"), WORK_TOOLS)
def test_router_emits_no_firefighter_write(tool: str, param: str, spelling: str) -> None:
    state = _state()
    for args in ({param: spelling}, {"work": spelling}):
        assert route_semantic_proposal(SemanticProposal(tool=tool, args=args), state, SOURCE) == []


def test_router_still_routes_other_work_types() -> None:
    routed = route_semantic_proposal(
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction"}), _state(), SOURCE
    )
    assert routed and {item.args["body"]["work"] for item in routed} == {"Construction"}


def test_no_needle_tool_can_route_to_a_firefighter_write() -> None:
    """Exhaustive over routed tools × every work-type value on every work-type arg key."""
    state = _state()
    values = sorted(WORK_TYPE_DEF_NAMES) + ["firefighter"]
    for spec in SEMANTIC_REGISTRY:
        for key in ("emphasis", "role", "work"):
            for value in values:
                for item in route_semantic_proposal(SemanticProposal(tool=spec.name, args={key: value}), state, SOURCE):
                    body = item.args.get("body") or {}
                    assert str(body.get("work", "")).casefold() != "firefighter", (spec.name, key, value)


# --- advance_commitment expansion ------------------------------------------------------------


def test_expansion_never_produces_a_firefighter_write() -> None:
    ledger, state = _ledger([CONS])
    fire = _firefighter_row(ledger)
    expanded, reason = expand(fire, state)
    assert expanded is None and reason == FIREFIGHTER_RESERVED


def test_slot_bound_to_firefighter_commitment_is_rejected_with_reason() -> None:
    ledger, state = _ledger([CONS])
    targets = CommitmentLinker(ledger).targets(state)
    binding = bind_slots(targets, 0)
    _firefighter_row(ledger)
    [outcome] = _resolve([_slot("T1")], binding, _rows(ledger), state)
    assert not outcome.accepted and outcome.expanded is None
    assert outcome.reason == FIREFIGHTER_RESERVED


def test_loop_writes_rejected_link_row_for_firefighter_expansion(tmp_path: Path) -> None:
    loop, runtime, state, (targets, binding, ledger) = _slot_loop(tmp_path, [CONS], ledger_store=True)
    _firefighter_row(ledger)
    routed = loop._commitment_routed(
        [_slot("T1")], state, SOURCE, targets, state.game_tick, slot_binding=binding, candidate_names=_candidates()
    )
    assert routed == []
    [row] = runtime.linker.store.all("run")
    assert (row.tool, row.verdict, row.link_method, row.reason, row.via_slot) == (
        "advance_commitment", REJECTED, EXPLICIT, FIREFIGHTER_RESERVED, "T1"
    )
    assert row.commitment_id == _cid(ledger, FIRE) and row.intent_id is None


def test_loop_rejects_path_matched_firefighter_proposal_with_link_row(tmp_path: Path) -> None:
    loop, runtime, state, (_, _, ledger) = _slot_loop(tmp_path, [CONS], ledger_store=True)
    _firefighter_row(ledger)
    targets = runtime.needle_targets(state)
    assert targets and target_fields(targets, state.game_tick)
    proposals = [
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Firefighter"}),
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction"}),
    ]
    routed = loop._commitment_routed(proposals, state, SOURCE, targets, state.game_tick)
    assert routed and {item.args["body"]["work"] for item in routed} == {"Construction"}
    rows = runtime.linker.store.all("run")
    fire_rows = [r for r in rows if r.args.get("emphasis") == "Firefighter"]
    assert [(r.verdict, r.link_method, r.reason, r.intent_id) for r in fire_rows] == [
        (REJECTED, PATH_MATCH, FIREFIGHTER_RESERVED, None)
    ]
    assert fire_rows[0].commitment_id == _cid(ledger, FIRE)
    assert not any(r.verdict == LINKED and r.args.get("emphasis") == "Firefighter" for r in rows)


def test_legacy_batch_path_drops_firefighter_proposals(tmp_path: Path) -> None:
    loop, _, _, _ = _slot_loop(tmp_path, [CONS])
    kept = loop._without_reserved_work(
        [
            SemanticProposal(tool="assign_backup_role", args={"role": "Firefighter"}),
            SemanticProposal(tool="increase_hauling", args={}),
        ]
    )
    assert [item.tool for item in kept] == ["increase_hauling"]


# --- the fire reflex and deterministic policy are unaffected -------------------------------


def _fire_state() -> ColonyState:
    state = ColonyState(
        game_tick=10,
        pawns=[
            {"id": 1, "work_priorities": [{"work_type": "Firefighter", "is_totally_disabled": False}]},
            {"id": 2, "work_priorities": [{"work_type": "Firefighter", "is_totally_disabled": False}]},
        ],
        fires=[{"id": 9}],
    )
    state.derived = compute_derived(state)
    return state


def test_fire_reflex_firefighter_write_path_unchanged() -> None:
    state = _fire_state()
    assert state.derived.fire_emergency
    fire = [item for item in reflex_intents(state) if item.args["body"].get("work") == "Firefighter"]
    p4 = PRIORITY_RANK[Priority.P4_FIRE_STARVE_TEMP]
    assert [(i.source, i.priority, i.kind, i.semantic, i.args, i.idempotency_key) for i in fire] == [
        ("reflexes", p4, "set_work_priority", "set_work_priority",
         {"body": {"id": pid, "work": "Firefighter", "priority": 1}}, f"firefight:{pid}")
        for pid in (1, 2)
    ]
    for item in fire:
        authorize("POST", "/api/v1/colonist/work-priority", semantic=item.semantic, body=item.args["body"])


def test_day0_and_safe_floor_still_set_firefighter() -> None:
    assert DAY0_PRIORITIES["Firefighter"] == 1
    assert SAFE_FLOOR["Firefighter"] == 1
