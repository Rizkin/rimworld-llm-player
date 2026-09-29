"""THAW-03 item 2: Needle consumes commitments as targets; proposal validation and attribution."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from rimplayer.commitments.actionability import ACTION_PATH_INEFFECTIVE
from rimplayer.commitments.candidates import generate_candidates
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.linkage import (
    EXPLICIT,
    INEFFECTIVE_FAILURES,
    LINKED,
    NO_ACTION_CYCLES,
    PATH_MATCH,
    REJECTED,
    UNLINKED,
    CommitmentLinker,
    target_fields,
)
from rimplayer.commitments.models import CommitmentEventKind, CommitmentStatus
from rimplayer.commitments.runtime import CommitmentRuntime
from rimplayer.commitments.store import MemoryCommitmentStore
from rimplayer.council.models import CommitmentProposal
from rimplayer.planner.capability_router import route_semantic_proposal, route_semantic_proposals
from rimplayer.planner.router import with_priority_tools
from rimplayer.planner.state import PlannerObservation, SemanticProposal
from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.needle_context import (
    MAX_TARGET_LINE_CHARS,
    MAX_TARGET_LINES,
    NeedleContextBuilder,
    request_from_observation,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "rimplayer"
TREE = {"projects": [{"name": "RecurveBow"}, {"name": "Pemmican"}]}
GUARDIANS = ["POPULATION_WORKFORCE", "TECHNOLOGY_RESEARCH", "RESOURCES_LOGISTICS"]
WORKS = {"Cooking": 1, "Doctor": 2, "Growing": 3, "Research": 4}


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


def _state(tick: int = 120000, works: dict[str, int] | None = None) -> ColonyState:
    forbidden = {"def_name": "MealSimple", "categories": ["FoodMeals"], "stack_count": 3, "is_forbidden": True}
    state = ColonyState(
        game_tick=tick,
        pawns=[_pawn(11, works or WORKS), _pawn(12, works or WORKS)],
        things=[forbidden],
        resources={"critical_resources": {"medicine_total": 7}},
        research={"progress": {"name": "none"}, **TREE},
    )
    state.derived = compute_derived(state)
    return state


def _ledger(objectives: list[str]) -> tuple[CommitmentLedger, ColonyState]:
    state = _state()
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


HAUL = "workforce.work_type_covered:Hauling"
CONS = "workforce.work_type_covered:Construction"
RESEARCH = "research.any_target_active"
FORBID = "logistics.no_forbidden_food"


def _cid(ledger: CommitmentLedger, objective_id: str) -> str:
    return next(row.commitment_id for row in ledger.all() if row.objective_id == objective_id)


# --- targets ---------------------------------------------------------------------------------


def test_targets_are_open_actionable_priority_ordered_and_bounded() -> None:
    ledger, state = _ledger([FORBID, HAUL, RESEARCH])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    assert [t.commitment.objective_id for t in targets] == [HAUL, RESEARCH]
    assert [t.ref for t in targets] == ["c1", "c2"]
    lines = linker.target_lines(targets, state.game_tick)
    assert lines[0].startswith(f"TARGET c1 {HAUL}: rebalance_work emphasis=Hauling")
    assert all(len(line) <= 96 for line in lines)
    fields = target_fields(targets, state.game_tick)
    assert fields["commitment_tools"][:2] == ["rebalance_work", "assign_backup_role"]
    assert "prioritize_survival_tech" in fields["commitment_tools"]


def test_blocked_commitment_is_not_a_target() -> None:
    ledger, state = _ledger([HAUL])
    row = ledger.all()[0]
    ledger.transition(row, CommitmentStatus.BLOCKED, CommitmentEventKind.BLOCKED, tick=1, reason="x")
    assert CommitmentLinker(ledger).targets(state) == []


# --- validation ------------------------------------------------------------------------------


def test_unreferenced_matching_proposal_is_path_matched_to_highest_priority() -> None:
    ledger, state = _ledger([HAUL, RESEARCH])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    proposals = [
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Hauling"}),
        SemanticProposal(tool="increase_hauling"),
        SemanticProposal(tool="prioritize_survival_tech"),
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Cleaning"}),
    ]
    verdicts = linker.validate(proposals, state, targets)
    assert [(v.verdict, v.link_method, v.objective_id) for v in verdicts] == [
        (LINKED, PATH_MATCH, HAUL),
        (LINKED, PATH_MATCH, HAUL),
        (LINKED, PATH_MATCH, RESEARCH),
        (UNLINKED, "", None),
    ]
    assert all(v.routable for v in verdicts)


def test_explicit_reference_by_id_or_short_ref_is_validated_and_stripped() -> None:
    ledger, state = _ledger([HAUL, RESEARCH])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    haul = _cid(ledger, HAUL)
    verdicts = linker.validate(
        [
            SemanticProposal(tool="assign_backup_role", args={"role": "Hauling", "owning_commitment_id": haul}),
            SemanticProposal(tool="prioritize_survival_tech", args={"commitment": "c2"}),
        ],
        state,
        targets,
    )
    assert [(v.verdict, v.link_method, v.objective_id) for v in verdicts] == [
        (LINKED, EXPLICIT, HAUL),
        (LINKED, EXPLICIT, RESEARCH),
    ]
    assert verdicts[0].proposal.args == {"role": "Hauling"}
    assert verdicts[1].proposal.args == {}


def test_unknown_inactive_and_out_of_path_references_are_rejected_with_reason() -> None:
    ledger, state = _ledger([HAUL, RESEARCH, FORBID])
    haul = _cid(ledger, HAUL)
    done_row = next(row for row in ledger.all() if row.objective_id == RESEARCH)
    ledger.transition(done_row, CommitmentStatus.DONE, CommitmentEventKind.DONE, tick=2)
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    verdicts = linker.validate(
        [
            SemanticProposal(tool="rebalance_work", args={"emphasis": "Hauling", "commitment_id": "cmt-nope"}),
            SemanticProposal(tool="prioritize_survival_tech", args={"commitment_id": done_row.commitment_id}),
            SemanticProposal(tool="rebalance_work", args={"emphasis": "Cleaning", "commitment_id": haul}),
            SemanticProposal(tool="protect_food_supply", args={"commitment_id": _cid(ledger, FORBID)}),
            SemanticProposal(tool="rebalance_work", args={"emphasis": "Hauling", "commitment": "c9"}),
        ],
        state,
        targets,
    )
    assert all(v.verdict == REJECTED and not v.routable for v in verdicts)
    reasons = [v.reason for v in verdicts]
    assert reasons[0] == "COMMITMENT_UNKNOWN"
    assert reasons[1] == "COMMITMENT_NOT_ACTIVE: DONE"
    assert reasons[2] == "INTENT_OUT_OF_PATH"
    assert reasons[3].startswith("COMMITMENT_NOT_ACTIVE") or reasons[3].startswith("NO_VERIFIED_ACTION_PATH")
    assert reasons[4] == "COMMITMENT_UNKNOWN"


def test_research_path_requires_allowlisted_project() -> None:
    ledger, state = _ledger([RESEARCH])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    [bad, good] = linker.validate(
        [
            SemanticProposal(tool="change_research_priority", args={"project": "Hallucinated", "commitment": "c1"}),
            SemanticProposal(tool="change_research_priority", args={"project": "Pemmican"}),
        ],
        state,
        targets,
    )
    assert bad.verdict == REJECTED and bad.reason == "INTENT_OUT_OF_PATH"
    assert good.verdict == LINKED and good.link_method == PATH_MATCH


# --- routing unchanged / records -------------------------------------------------------------


def test_per_proposal_routing_equals_batch_routing() -> None:
    state = _state()
    proposals = [
        SemanticProposal(tool="rebalance_work", args={"emphasis": "Hauling"}),
        SemanticProposal(tool="prioritize_survival_tech"),
        SemanticProposal(tool="increase_cleaning"),
    ]
    batch = route_semantic_proposals(proposals, state, "planner:needle")
    single = [i for p in proposals for i in route_semantic_proposal(p, state, "planner:needle")]
    strip = lambda rows: [(i.kind, i.args, i.idempotency_key, i.priority, i.source) for i in rows]  # noqa: E731
    assert strip(batch) == strip(single)


def _intents(n: int) -> list[Any]:
    return [SimpleNamespace(intent_id=f"i{k}", kind="set_work_priority") for k in range(n)]


def test_records_link_each_routed_intent_and_rejections() -> None:
    ledger, state = _ledger([HAUL])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    [linked, rejected] = linker.validate(
        [
            SemanticProposal(tool="rebalance_work", args={"emphasis": "Hauling"}),
            SemanticProposal(tool="rebalance_work", args={"emphasis": "Hauling", "commitment": "cmt-x"}),
        ],
        state,
        targets,
    )
    rows = linker.record(linked, 100, _intents(2), route="needle")
    rows += linker.record(rejected, 100, [], route="needle")
    assert [(r.intent_id, r.verdict, r.commitment_id) for r in rows] == [
        ("i0", LINKED, _cid(ledger, HAUL)),
        ("i1", LINKED, _cid(ledger, HAUL)),
        (None, REJECTED, None),
    ]
    assert rows[2].reason == "COMMITMENT_UNKNOWN"
    assert linker.owner("i0") == _cid(ledger, HAUL) and linker.tracks("i1")
    linker.note_outcome("i0", "SUCCESS", "VERIFIED_EFFECT", 110)
    assert linker.store.all("run")[0].outcome_class == "VERIFIED_EFFECT"


# --- NEEDLE_NO_ACTION / ineffective ----------------------------------------------------------


def _no_action_events(ledger: CommitmentLedger) -> list[Any]:
    return [e for e in ledger.store.events("run") if e.kind == CommitmentEventKind.NEEDLE_NO_ACTION]


def test_needle_no_action_after_n_idle_cycles_and_bounded() -> None:
    ledger, state = _ledger([HAUL])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    other = linker.validate([SemanticProposal(tool="increase_cleaning")], state, targets)
    for cycle in range(NO_ACTION_CYCLES - 1):
        assert linker.end_cycle(targets, other, 1000 + cycle) == []
    assert linker.end_cycle(targets, other, 2000) == [_cid(ledger, HAUL)]
    events = _no_action_events(ledger)
    assert len(events) == 1
    assert events[0].evidence["cycles"] == NO_ACTION_CYCLES
    assert "increase_cleaning" in str(events[0].evidence["proposed"])
    for cycle in range(NO_ACTION_CYCLES - 1):
        linker.end_cycle(targets, other, 3000 + cycle)
    assert len(_no_action_events(ledger)) == 1


def test_linked_intent_resets_no_action_counter() -> None:
    ledger, state = _ledger([HAUL])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    for cycle in range(NO_ACTION_CYCLES * 2):
        verdicts = linker.validate([SemanticProposal(tool="increase_hauling")], state, targets)
        linker.record(verdicts[0], cycle, _intents(1))
        linker.end_cycle(targets, verdicts, cycle)
    assert _no_action_events(ledger) == []


def test_linked_proposal_without_routed_intent_counts_as_no_action() -> None:
    ledger, state = _ledger([HAUL])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    for cycle in range(NO_ACTION_CYCLES):
        verdicts = linker.validate([SemanticProposal(tool="increase_hauling")], state, targets)
        linker.record(verdicts[0], cycle, [])
        linker.end_cycle(targets, verdicts, cycle)
    assert len(_no_action_events(ledger)) == 1


def test_repeated_failures_block_commitment_ineffective() -> None:
    ledger, state = _ledger([HAUL])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    [verdict] = linker.validate([SemanticProposal(tool="increase_hauling")], state, targets)
    linker.record(verdict, 10, _intents(INEFFECTIVE_FAILURES))
    for k in range(INEFFECTIVE_FAILURES):
        linker.note_outcome(f"i{k}", "REJECTED", "GAME_REJECTED", 20 + k)
    row = ledger.all()[0]
    assert row.status == CommitmentStatus.BLOCKED
    assert (row.block_reason or "").startswith(ACTION_PATH_INEFFECTIVE)


def test_one_verified_effect_prevents_ineffective_block() -> None:
    ledger, state = _ledger([HAUL])
    linker = CommitmentLinker(ledger)
    targets = linker.targets(state)
    [verdict] = linker.validate([SemanticProposal(tool="increase_hauling")], state, targets)
    linker.record(verdict, 10, _intents(INEFFECTIVE_FAILURES + 1))
    linker.note_outcome("i0", "SUCCESS", "VERIFIED_EFFECT", 11)
    for k in range(1, INEFFECTIVE_FAILURES + 1):
        linker.note_outcome(f"i{k}", "REJECTED", "GAME_REJECTED", 20 + k)
    assert ledger.all()[0].status != CommitmentStatus.BLOCKED


# --- Needle packet / retrieval ---------------------------------------------------------------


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


def test_target_section_is_mandatory_bounded_and_absent_when_empty() -> None:
    plain = NeedleContextBuilder().build(request_from_observation(_obs()))
    empty = NeedleContextBuilder().build(
        request_from_observation(_obs().model_copy(update={"commitment_targets": [], "commitment_tools": []}))
    )
    assert plain.text == empty.text and "targets" not in plain.section_chars
    line = "workforce.work_type_covered:Hauling: rebalance_work emphasis=Hauling " + "x" * 80
    rows = [f"TARGET c{i} {line}" for i in range(6)]
    obs = _obs().model_copy(update={"commitment_targets": rows})
    built = NeedleContextBuilder().build(request_from_observation(obs))
    lines = [line for line in built.text.splitlines() if line.startswith("TARGET ")]
    assert len(lines) == MAX_TARGET_LINES
    assert all(len(line) <= MAX_TARGET_LINE_CHARS for line in lines)
    assert built.call_needle and not built.oversize


def test_target_fields_excluded_from_dumps() -> None:
    obs = _obs().model_copy(update={"commitment_targets": ["TARGET c1 x"], "commitment_tools": ["rebalance_work"]})
    assert obs.model_dump_json() == _obs().model_dump_json()


def test_priority_tools_lead_retrieval_without_growing_it() -> None:
    obs = _obs()
    base = retrieve_semantic_tools(obs)
    merged = with_priority_tools(base, ["rebalance_work", "assign_backup_role", "not_a_tool"])
    assert merged.names[:2] == ["rebalance_work", "assign_backup_role"]
    assert len(merged.names) == len(base.names)
    assert len(set(merged.names)) == len(merged.names)
    assert "hold_current_plan" in merged.names
    assert with_priority_tools(base, []).names == base.names


# --- loop wiring -----------------------------------------------------------------------------


def _loop(tmp_path: Path) -> Any:
    from unittest.mock import MagicMock

    from rimplayer.config import Settings
    from rimplayer.ledger import Ledger
    from rimplayer.loop import GameLoop

    ledger = Ledger(tmp_path / "ca.sqlite3", settings=Settings())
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


def test_loop_routes_legacy_batch_when_actions_off(tmp_path: Path) -> None:
    loop = _loop(tmp_path)
    proposals = [SemanticProposal(tool="increase_hauling")]
    assert loop._commitment_routed(proposals, _state(), "planner:needle", [], 1) is None
    loop._commitments = CommitmentRuntime(MemoryCommitmentStore(), "run")
    assert loop._commitment_routed(proposals, _state(), "planner:needle", [], 1) is None


def test_loop_drops_rejected_and_links_routed_intents(tmp_path: Path) -> None:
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
    routed = loop._commitment_routed(proposals, state, "planner:needle", targets, state.game_tick)
    expected = route_semantic_proposals(
        [proposals[0], proposals[2]], state, "planner:needle"
    )
    assert [(i.kind, i.args, i.source, i.priority) for i in routed] == [
        (i.kind, i.args, i.source, i.priority) for i in expected
    ]
    assert runtime.linker is not None
    rows = runtime.linker.store.all("run")
    linked = [r for r in rows if r.verdict == LINKED]
    assert len(linked) == 2 and {r.commitment_id for r in linked} == {_cid(ledger, HAUL)}
    assert [r.reason for r in rows if r.verdict == REJECTED] == ["INTENT_OUT_OF_PATH"]
    assert all(r.route == "needle" for r in rows)


# --- runtime facade / invariants -------------------------------------------------------------


def test_runtime_flag_off_has_no_linker_and_no_targets() -> None:
    runtime = CommitmentRuntime(MemoryCommitmentStore(), "run")
    assert runtime.linker is None
    assert runtime.needle_targets(_state()) == []
    assert runtime.validate_proposals([SemanticProposal(tool="increase_hauling")], _state(), []) is None


FORBIDDEN = (
    "rimplayer.intents",
    "rimplayer.arbiter",
    "rimplayer.planner.capability_router",
    "rimplayer.planner.router",
    "rimplayer.executor",
    "rimplayer.transport",
)


def test_commitment_package_never_builds_or_routes_intents() -> None:
    for path in sorted((SRC / "commitments").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(FORBIDDEN), f"{path.name} imports {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(FORBIDDEN), f"{path.name} imports {alias.name}"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"intent", "ActionIntent"}, path.name
