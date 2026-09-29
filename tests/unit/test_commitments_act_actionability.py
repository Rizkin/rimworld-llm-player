"""THAW-03 item 1: objective actionability, candidate filtering, BLOCKED-with-reason transitions."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from rimplayer.commitments.actionability import (
    ACTION_PATH_INEFFECTIVE,
    FIXED_WORK_TOOLS,
    NO_VERIFIED_ACTION_PATH,
    WORK_ARG_TOOLS,
    actionability,
    matching_path,
    path_matches,
)
from rimplayer.commitments.candidates import actionable_only, generate_candidates
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.models import CommitmentEventKind, CommitmentStatus
from rimplayer.commitments.monitor import CommitmentMonitor, silent_drop_count
from rimplayer.commitments.predicates import PREDICATES
from rimplayer.commitments.runtime import CommitmentRuntime, packet_candidate_set, path_block
from rimplayer.commitments.store import MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.council.models import CommitmentProposal
from rimplayer.planner.semantic_registry import get_tool, is_presented_eligible
from rimplayer.state import ColonyState, compute_derived

ROOT = Path(__file__).resolve().parents[2]
TREE = {"projects": [{"name": "RecurveBow"}, {"name": "Pemmican"}]}


def _pawn(pid: int, works: dict[str, int] | None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": pid,
        "name": f"P{pid}",
        "colonist_medical_info": {"is_dead": False, "is_downed": False, "hediffs": []},
    }
    if works is not None:
        row["colonist_work_info"] = {
            "work_priorities": [
                {"work_type": name, "priority": value, "is_totally_disabled": False}
                for name, value in works.items()
            ]
        }
    return row


MANUAL = {"Cooking": 1, "Doctor": 2, "Growing": 3, "Hauling": 2, "Research": 4}
SIMPLE = {"Cooking": 3, "Doctor": 3, "Growing": 3, "Hauling": 3, "Research": 3}


def _state(
    *,
    tick: int = 120000,
    works: dict[str, int] | None = None,
    research: dict[str, Any] | None = None,
    things: list[dict[str, Any]] | None = None,
) -> ColonyState:
    works = MANUAL if works is None else works
    state = ColonyState(
        game_tick=tick,
        pawns=[_pawn(1, works), _pawn(2, works)],
        things=things if things is not None else [],
        resources={"critical_resources": {"medicine_total": 7}},
        research=research if research is not None else {"progress": {"name": "none"}, **TREE},
    )
    state.derived = compute_derived(state)
    return state


# --- mapping table ---------------------------------------------------------------------------


def test_every_predicate_has_a_mapping_decision() -> None:
    state = _state()
    for predicate_id in PREDICATES:
        args = {"work": "Construction", "min_pawns": 1} if predicate_id.startswith("workforce") else {}
        if predicate_id == "food.days_at_least":
            args = {"min_days": 3.0}
        if predicate_id == "food.meals_at_least":
            args = {"min_meals": 6}
        if predicate_id == "medical.medicine_at_least":
            args = {"min_units": 2.0}
        result = actionability(predicate_id, args, state)
        assert result.actionable or (result.reason or "").startswith(NO_VERIFIED_ACTION_PATH)


@pytest.mark.parametrize(
    "predicate_id",
    [
        "logistics.no_forbidden_food",
        "food.days_at_least",
        "food.meals_at_least",
        "medical.medicine_at_least",
        "population.none_downed",
    ],
)
def test_non_actionable_predicates_carry_reason(predicate_id: str) -> None:
    result = actionability(predicate_id, {}, _state())
    assert not result.actionable
    assert result.paths == ()
    assert (result.reason or "").startswith(f"{NO_VERIFIED_ACTION_PATH}: ")
    assert result.labels() == []


def test_work_coverage_actionable_only_in_manual_mode() -> None:
    args = {"work": "Construction", "min_pawns": 1}
    manual = actionability("workforce.work_type_covered", args, _state())
    assert manual.actionable
    assert manual.labels()[:2] == ["rebalance_work emphasis=Construction", "assign_backup_role role=Construction"]
    simple = actionability("workforce.work_type_covered", args, _state(works=SIMPLE))
    assert not simple.actionable
    assert "SIMPLE_EQUIVALENT" in (simple.reason or "")


def test_work_coverage_includes_fixed_work_tools_for_that_work() -> None:
    cooking = actionability("workforce.work_type_covered", {"work": "Cooking", "min_pawns": 1}, _state())
    tools = {path.tool for path in cooking.paths}
    assert {"protect_critical_specialist", "reduce_food_consumption_pressure"} <= tools
    assert "increase_hauling" not in tools


def test_research_actionable_needs_allowlist() -> None:
    assert actionability("research.any_target_active", {}, _state()).actionable
    unread = actionability("research.any_target_active", {}, _state(research={"progress": {"name": "none"}}))
    assert not unread.actionable
    assert "allowlist" in (unread.reason or "")


def test_all_path_tools_are_presented_routed_tools() -> None:
    for name in [*WORK_ARG_TOOLS, *FIXED_WORK_TOOLS, "prioritize_survival_tech", "change_research_priority"]:
        spec = get_tool(name)
        assert spec is not None and is_presented_eligible(spec), name


def test_path_matching_binds_arguments() -> None:
    state = _state()
    work = actionability("workforce.work_type_covered", {"work": "Construction", "min_pawns": 1}, state)
    assert matching_path(work, "rebalance_work", {"emphasis": "Construction"}, state) is not None
    assert matching_path(work, "rebalance_work", {"emphasis": "Cleaning"}, state) is None
    assert matching_path(work, "assign_backup_role", {"role": "Construction"}, state) is not None
    assert matching_path(work, "increase_hauling", {}, state) is None
    research = actionability("research.any_target_active", {}, state)
    assert matching_path(research, "prioritize_survival_tech", {}, state) is not None
    assert matching_path(research, "change_research_priority", {"project": "Pemmican"}, state) is not None
    assert matching_path(research, "change_research_priority", {"project": "Hallucinated"}, state) is None
    blocked = actionability("logistics.no_forbidden_food", {}, state)
    assert matching_path(blocked, "protect_food_supply", {}, state) is None
    assert not path_matches(work.paths[0], "rebalance_work", {}, state)


# --- candidates ------------------------------------------------------------------------------


def _gap_state() -> ColonyState:
    forbidden = {"def_name": "MealSimple", "categories": ["FoodMeals"], "stack_count": 3, "is_forbidden": True}
    return _state(works={"Cooking": 1, "Doctor": 2, "Growing": 3, "Research": 4}, things=[forbidden])


GUARDIANS = ["POPULATION_WORKFORCE", "TECHNOLOGY_RESEARCH", "RESOURCES_LOGISTICS"]


def test_candidates_declare_paths_and_filter_records_exclusions() -> None:
    generated = generate_candidates(_gap_state(), active_guardians=GUARDIANS)
    by_id = generated.by_id()
    assert by_id["workforce.work_type_covered:Hauling"].action_paths
    assert by_id["research.any_target_active"].action_paths
    assert by_id["logistics.no_forbidden_food"].action_paths == []
    filtered = actionable_only(generated)
    ids = {row.objective_id for row in filtered.candidates}
    assert "logistics.no_forbidden_food" not in ids
    assert {"workforce.work_type_covered:Hauling", "research.any_target_active"} <= ids
    excluded = {(row.rule, row.reason) for row in filtered.exclusions}
    assert ("logistics.no_forbidden_food", "NO_VERIFIED_ACTION_PATH") in excluded


def test_flag_off_offers_non_actionable_candidates_unchanged() -> None:
    state = _gap_state()
    off = CommitmentRuntime(MemoryCommitmentStore(), "run")
    on = CommitmentRuntime(MemoryCommitmentStore(), "run", actions_enabled=True)
    ctx_off = off.context_factory(state)(GUARDIANS)
    ctx_on = on.context_factory(state)(GUARDIANS)
    assert ctx_off is not None and ctx_on is not None
    ids_off = [row["objective_id"] for row in ctx_off.commitment_candidates]
    ids_on = [row["objective_id"] for row in ctx_on.commitment_candidates]
    assert "logistics.no_forbidden_food" in ids_off
    assert "logistics.no_forbidden_food" not in ids_on
    expected = packet_candidate_set(generate_candidates(state, active_guardians=GUARDIANS))
    assert ids_off == [row.objective_id for row in expected.candidates]
    assert all(set(row) == {"objective_id", "domain", "summary", "horizon_h"} for row in ctx_on.commitment_candidates)


def test_settings_default_commitment_actions_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COMMITMENT_ACTIONS_ENABLED", raising=False)
    assert Settings(_env_file=None).commitment_actions_enabled is False  # type: ignore[call-arg]


@pytest.mark.parametrize("name", [".env.example", ".env.p50", ".env"])
def test_committed_env_files_do_not_enable_commitment_actions(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} absent")
    text = path.read_text(encoding="utf-8", errors="replace")
    pattern = r"^\s*COMMITMENT_ACTIONS_ENABLED\s*=\s*(1|true|yes|on)\s*$"
    assert re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE) is None


# --- BLOCKED-with-reason ----------------------------------------------------------------------


def _materialize(ledger: CommitmentLedger, state: ColonyState, objective_ids: list[str]) -> None:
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
        for index, oid in enumerate(objective_ids)
    ]
    ledger.materialize(directive_id="d1", proposals=proposals, candidates=candidates, tick=state.game_tick)


def test_open_non_actionable_commitment_blocks_with_reason_not_expired() -> None:
    state = _gap_state()
    ledger = CommitmentLedger(MemoryCommitmentStore(), "run")
    _materialize(ledger, state, ["logistics.no_forbidden_food", "workforce.work_type_covered:Hauling"])
    monitor = CommitmentMonitor(ledger, path_check=path_block)
    monitor.run(state, state.game_tick + 10)
    rows = {row.objective_id: row for row in ledger.all()}
    blocked = rows["logistics.no_forbidden_food"]
    assert blocked.status == CommitmentStatus.BLOCKED
    assert (blocked.block_reason or "").startswith(NO_VERIFIED_ACTION_PATH)
    assert rows["workforce.work_type_covered:Hauling"].status == CommitmentStatus.ACTIVE
    events = [e for e in ledger.store.events("run") if e.kind == CommitmentEventKind.BLOCKED]
    assert events and events[0].reason.startswith(NO_VERIFIED_ACTION_PATH)
    # A second pass with the same reason writes no duplicate transition.
    monitor.last_run_tick = None
    monitor.run(state, state.game_tick + 3000)
    again = [e for e in ledger.store.events("run") if e.kind == CommitmentEventKind.BLOCKED]
    assert len(again) == 1
    assert silent_drop_count(ledger, now_tick=state.game_tick + 3000) == 0


def test_mode_change_blocks_then_unblocks_work_commitment() -> None:
    manual = _gap_state()
    ledger = CommitmentLedger(MemoryCommitmentStore(), "run")
    _materialize(ledger, manual, ["workforce.work_type_covered:Hauling"])
    monitor = CommitmentMonitor(ledger, path_check=path_block, cadence_ticks=1)
    simple = _state(works={"Cooking": 3, "Doctor": 3, "Growing": 3, "Research": 3}, tick=manual.game_tick + 5)
    monitor.run(simple, simple.game_tick)
    row = ledger.all()[0]
    assert row.status == CommitmentStatus.BLOCKED
    assert "SIMPLE_EQUIVALENT" in (row.block_reason or "")
    back = _state(works={"Cooking": 1, "Doctor": 2, "Growing": 3, "Research": 4}, tick=manual.game_tick + 10)
    monitor.run(back, back.game_tick)
    row = ledger.all()[0]
    assert row.status == CommitmentStatus.ACTIVE
    assert row.block_reason is None


def test_ineffective_block_is_sticky_until_done_or_expired() -> None:
    state = _gap_state()
    ledger = CommitmentLedger(MemoryCommitmentStore(), "run")
    _materialize(ledger, state, ["workforce.work_type_covered:Hauling"])
    monitor = CommitmentMonitor(ledger, path_check=path_block, cadence_ticks=1)
    monitor.run(state, state.game_tick + 1)
    row = ledger.all()[0]
    reason = f"{ACTION_PATH_INEFFECTIVE}: 3 linked failures, 0 verified"
    ledger.transition(
        row, CommitmentStatus.BLOCKED, CommitmentEventKind.BLOCKED, tick=state.game_tick + 2,
        reason=reason, block_reason=reason,
    )
    monitor.run(state, state.game_tick + 3)
    assert ledger.all()[0].status == CommitmentStatus.BLOCKED
    covered = _state(works={**MANUAL}, tick=state.game_tick + 4)
    monitor.run(covered, covered.game_tick)
    assert ledger.all()[0].status == CommitmentStatus.DONE


def test_flag_off_monitor_keeps_legacy_transitions() -> None:
    state = _gap_state()
    ledger = CommitmentLedger(MemoryCommitmentStore(), "run")
    _materialize(ledger, state, ["logistics.no_forbidden_food"])
    CommitmentMonitor(ledger).run(state, state.game_tick + 10)
    assert ledger.all()[0].status == CommitmentStatus.ACTIVE
