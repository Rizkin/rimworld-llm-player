"""ADR-V2_1-HIERARCHY-THAW-06: commitment-slot expansion writes only to pawns that can take the work type."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rimplayer.commitments.candidates import generate_candidates
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.linkage import (
    EXPLICIT,
    LINKED,
    PATH_MATCH,
    REJECTED,
    LedgerLinkStore,
    target_fields,
)
from rimplayer.commitments.models import Commitment, CommitmentEventKind, CommitmentStatus
from rimplayer.commitments.runtime import CommitmentRuntime, path_block
from rimplayer.commitments.store import MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.council.models import CommitmentProposal
from rimplayer.observer import flatten_colonist_rows
from rimplayer.planner.capability_router import route_semantic_proposals
from rimplayer.planner.commitment_slots import (
    NO_CAPABLE_PAWN,
    WORK_TYPE_SKILLS,
    capability_block,
    capable_intents,
    capable_pawn_ids,
    expand,
    pawn_cannot_do,
)
from rimplayer.planner.needle import _tool_schema
from rimplayer.planner.prompts import NEEDLE_SYSTEM
from rimplayer.planner.semantic_registry import (
    ADVANCE_COMMITMENT_TOOL,
    needle_catalogue_definitions,
    reserved_work_issue,
)
from rimplayer.planner.state import SemanticProposal
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.tool_index import catalogue_sha256
from rimplayer.work_policy import work_type_blocked

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "rimplayer"
RERUN2 = ROOT / "artifacts" / "night_run" / "20260929_220650" / "step1_commitments"
GAME_WORK_TYPES = [
    Path(r"D:\Games\RimWorld\Data\Core\Defs\WorkTypeDefs\WorkTypes.xml"),
    Path(r"D:\Games\RimWorld\Data\Biotech\Defs\WorkTypeDefs\WorkTypes.xml"),
    Path(r"D:\Games\RimWorld\Data\Anomaly\Defs\WorkTypeDefs\WorkTypes.xml"),
]

# Pinned by ADR-V2_1-NEEDLE-SCHEMA-01 / HIERARCHY-THAW-04 / -05; THAW-06 must not move them.
CATALOGUE_OFF_SHA256 = "964182b4e6cf731ba34a5d292c50b5b538b2537b02bcfda44d8c82850d131ca2"
NEEDLE_SYSTEM_SHA256 = "a195405a67594b5f9198dfda01f7a29a58719c8a8f56ce3cfbde750be5c46a7f"

DOCTOR = "workforce.work_type_covered:Doctor"
CONS = "workforce.work_type_covered:Construction"
GUARDIANS = ["POPULATION_WORKFORCE", "TECHNOLOGY_RESEARCH", "RESOURCES_LOGISTICS"]
TREE = {"projects": [{"name": "RecurveBow"}, {"name": "Pemmican"}]}
SOURCE = "planner:needle"
WINNIE = 670


def _skill(name: str, *, disabled: bool = False) -> dict[str, Any]:
    return {"name": name, "level": 0 if disabled else 4, "totally_disabled": disabled,
            "permanently_disabled": disabled, "disabled_work_tags": 0}


SKILL_NAMES = ("Shooting", "Melee", "Construction", "Mining", "Cooking", "Plants", "Animals", "Crafting",
               "Artistic", "Medicine", "Social", "Intellectual")


def _live_row(pid: int, name: str, works: dict[str, int], disabled_skills: set[str]) -> dict[str, Any]:
    """Wrapped ``GET /api/v2/colonists/detailed`` row shape (trimmed from the live capture)."""
    return {
        "colonist": {"id": pid, "name": name},
        "colonist_medical_info": {"is_dead": False, "is_downed": False, "hediffs": []},
        "colonist_work_info": {
            "skills": [_skill(skill, disabled=skill in disabled_skills) for skill in SKILL_NAMES],
            "traits": [],
            "work_priorities": [
                {"work_type": work, "priority": value, "is_totally_disabled": False} for work, value in works.items()
            ],
        },
    }


# Winnie (670) and Speedy (25414) on v21_base_manualprio, trimmed from the live capture
# artifacts/manualprio_prep/20260928_202324/COLONISTS_DETAILED_PRE.json: work rows verbatim, skill
# disabled flags verbatim (levels / xp dropped). Doctor is absent from Winnie's rows (RIMAPI lists only
# priority > 0) and her Medicine skill is totally + permanently disabled.
WINNIE_WORKS = {"Firefighter": 1, "Patient": 1, "PatientBedRest": 1, "Hunting": 1, "Growing": 1, "Cooking": 2,
                "Hauling": 2, "BasicWorker": 3, "Warden": 3, "Handling": 3, "Smithing": 3, "Tailoring": 3,
                "Art": 3, "Crafting": 3, "Cleaning": 3, "Mining": 4}
SPEEDY_WORKS = {"Firefighter": 3, "Patient": 3, "Doctor": 3, "PatientBedRest": 3, "BasicWorker": 3, "Warden": 3,
                "Handling": 3, "Hunting": 3, "Hauling": 3, "Cleaning": 3, "Research": 3, "Childcare": 3,
                "DarkStudy": 3}
WINNIE_LIVE = _live_row(WINNIE, "Winnie", WINNIE_WORKS, {"Medicine"})
SPEEDY_LIVE = _live_row(25414, "Speedy", SPEEDY_WORKS, {"Construction", "Mining", "Cooking", "Plants", "Crafting"})


def _rows(*raw: dict[str, Any]) -> list[dict[str, Any]]:
    return flatten_colonist_rows(copy.deepcopy(list(raw)))


def _capable_doctor(pid: int = 12) -> dict[str, Any]:
    return _rows(_live_row(pid, f"P{pid}", {"Cooking": 1, "Growing": 2, "Hauling": 4}, set()))[0]


def _state(pawns: list[dict[str, Any]], tick: int = 684159) -> ColonyState:
    state = ColonyState(game_tick=tick, pawns=pawns, research={"progress": {"name": "none"}, **TREE})
    state.derived = compute_derived(state)
    return state


def _ledger(objectives: list[str], state: ColonyState) -> CommitmentLedger:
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
    return ledger


def _row(ledger: CommitmentLedger, objective_id: str) -> Commitment:
    return next(row for row in ledger.all() if row.objective_id == objective_id)


def _slot(target: str = "T1") -> SemanticProposal:
    return SemanticProposal(tool=ADVANCE_COMMITMENT_TOOL, args={"target": target})


def _names() -> list[str]:
    return [ADVANCE_COMMITMENT_TOOL, "rebalance_work", "assign_backup_role", "prioritize_survival_tech",
            "change_research_priority", "hold_current_plan"]


def _strip(rows: list[Any]) -> list[tuple[Any, ...]]:
    return [(i.kind, i.args, i.idempotency_key, i.priority, i.source) for i in rows]


def _loop(tmp_path: Path) -> Any:
    from unittest.mock import MagicMock

    from rimplayer.ledger import Ledger
    from rimplayer.loop import GameLoop

    return GameLoop(
        observer=MagicMock(),
        executor=MagicMock(),
        lifecycle=MagicMock(),
        saves=MagicMock(),
        ledger=Ledger(tmp_path / "thaw06.sqlite3", settings=Settings()),
        watchdog=MagicMock(),
        analyst=MagicMock(),
        settings=Settings(),
    )


def _slot_loop(tmp_path: Path, objectives: list[str], state: ColonyState) -> tuple[Any, CommitmentRuntime, Any]:
    loop = _loop(tmp_path)
    ledger = _ledger(objectives, state)
    runtime = CommitmentRuntime(
        ledger.store, "run", actions_enabled=True, link_store=LedgerLinkStore(loop.ledger),
        capability_check=capability_block,
    )
    loop._commitments = runtime
    loop._slot_schema = True
    loop.planner_route = "needle"
    return loop, runtime, ledger


def _route_slot(loop: Any, runtime: CommitmentRuntime, state: ColonyState, target: str = "T1") -> list[Any]:
    targets = runtime.needle_targets(state)
    binding = loop._bind_commitment_slots(targets, target_fields(targets, state.game_tick))
    assert binding is not None and binding.presented
    routed: list[Any] = loop._commitment_routed(
        [_slot(target)], state, SOURCE, targets, state.game_tick, slot_binding=binding, candidate_names=_names()
    )
    return routed


def _blocked_events(ledger: CommitmentLedger) -> list[Any]:
    return [e for e in ledger.store.events("run") if e.kind == CommitmentEventKind.BLOCKED]


# --- the reused check and the skill evidence ------------------------------------------------


def test_reflex_check_is_the_one_reused() -> None:
    from rimplayer import reflexes

    [winnie] = _rows(WINNIE_LIVE)
    for work in ("Doctor", "Construction", "Hauling", "Firefighter"):
        assert reflexes._work_blocked(winnie, work) is work_type_blocked(winnie, work)
    blocked = {**winnie, "disabled_work_types": ["Construction"]}
    assert work_type_blocked(blocked, "Construction") and pawn_cannot_do(blocked, "Construction")
    incap = {**winnie, "incapabilities": ["Dumb labor"]}
    assert work_type_blocked(incap, "Hauling") and pawn_cannot_do(incap, "Hauling")


def test_reflex_check_alone_misses_winnie_doctor_on_the_live_row() -> None:
    [winnie, speedy] = _rows(WINNIE_LIVE, SPEEDY_LIVE)
    assert winnie["skills"]["Medicine"]["totally_disabled"] is True
    assert "doctor" not in {r["work_type"].lower() for r in winnie["colonist_work_info"]["work_priorities"]}
    assert work_type_blocked(winnie, "Doctor") is False
    assert pawn_cannot_do(winnie, "Doctor") is True
    assert pawn_cannot_do(speedy, "Doctor") is False
    for work in ("Construction", "Mining", "Cooking", "Growing", "PlantCutting", "Smithing", "Tailoring", "Crafting"):
        assert pawn_cannot_do(speedy, work) is True, work
        assert pawn_cannot_do(winnie, work) is False, work


def test_skill_flags_agree_with_the_live_work_lists() -> None:
    """Every work type whose only relevant skill is disabled is missing from that pawn's live rows."""
    for raw in (WINNIE_LIVE, SPEEDY_LIVE):
        [pawn] = _rows(raw)
        listed = {r["work_type"] for r in pawn["colonist_work_info"]["work_priorities"]}
        for work in WORK_TYPE_SKILLS:
            if pawn_cannot_do(pawn, work):
                assert work not in listed, (pawn["name"], work)


def test_skill_less_work_types_use_the_reflex_check_only() -> None:
    no_skill = {"id": 5, "skills": {name: _skill(name, disabled=True) for name in SKILL_NAMES}}
    for work in ("Firefighter", "Patient", "PatientBedRest", "BasicWorker", "Hauling", "Cleaning", "Unknown"):
        assert work not in WORK_TYPE_SKILLS
        assert pawn_cannot_do(no_skill, work) is work_type_blocked(no_skill, work)


def test_skill_rows_as_list_are_read_too() -> None:
    pawn = {"id": 7, "skills": [_skill("Medicine", disabled=True), _skill("Social")]}
    assert pawn_cannot_do(pawn, "Doctor") and not pawn_cannot_do(pawn, "Warden")
    assert not pawn_cannot_do({"id": 7}, "Doctor")


def test_work_type_skills_table_is_the_game_relevant_skills() -> None:
    missing = [p for p in GAME_WORK_TYPES if not p.exists()]
    if missing:
        pytest.skip(f"game data not installed: {missing[0]}")
    table: dict[str, tuple[str, ...]] = {}
    for path in GAME_WORK_TYPES:
        text = path.read_text(encoding="utf-8")
        for block in re.split(r"<WorkTypeDef\b", text)[1:]:
            name = re.search(r"<defName>(\w+)</defName>", block)
            skills = re.search(r"<relevantSkills>(.*?)</relevantSkills>", block, re.S)
            if name and skills:
                table[name.group(1)] = tuple(re.findall(r"<li>(\w+)</li>", skills.group(1)))
    assert table == WORK_TYPE_SKILLS


# --- routing: skip the incapable pawn, keep the capable one ---------------------------------


def test_incapable_pawn_skipped_and_capable_pawn_chosen(tmp_path: Path) -> None:
    [winnie] = _rows(WINNIE_LIVE)
    other = _capable_doctor(12)
    state = _state([winnie, other])
    loop, runtime, ledger = _slot_loop(tmp_path, [DOCTOR], state)
    routed = _route_slot(loop, runtime, state)
    assert [item.args["body"]["id"] for item in routed] == [12]
    router_own = route_semantic_proposals(
        [SemanticProposal(tool="rebalance_work", args={"emphasis": "Doctor"})], state, SOURCE
    )
    assert {item.args["body"]["id"] for item in router_own} == {WINNIE, 12}
    assert _strip(routed) == [row for row in _strip(router_own) if row[1]["body"]["id"] == 12]
    rows = runtime.linker.store.all("run")
    assert [(r.verdict, r.link_method, r.via_slot, r.args) for r in rows] == [
        (LINKED, EXPLICIT, "T1", {"emphasis": "Doctor"})
    ]
    assert rows[0].intent_id == routed[0].intent_id
    assert _row(ledger, DOCTOR).status != CommitmentStatus.BLOCKED


def test_capable_intents_keeps_other_kinds_untouched() -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie, _capable_doctor(12)])
    doctor = route_semantic_proposals([SemanticProposal(tool="rebalance_work", args={"emphasis": "Doctor"})],
                                      state, SOURCE)
    research = route_semantic_proposals([SemanticProposal(tool="prioritize_survival_tech")], state, SOURCE)
    assert research and all(item.kind != "set_work_priority" for item in research)
    kept = capable_intents([*doctor, *research], state)
    assert [item.intent_id for item in kept] == [
        *(i.intent_id for i in doctor if i.args["body"]["id"] == 12), *(i.intent_id for i in research)
    ]


# --- no capable pawn: REJECTED with a reason, commitment BLOCKED ----------------------------


def test_no_capable_pawn_rejects_slot_and_blocks_commitment(tmp_path: Path) -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie])
    loop, runtime, ledger = _slot_loop(tmp_path, [DOCTOR, CONS], state)
    routed = _route_slot(loop, runtime, state, "T1")
    assert routed == []
    reason = f"{NO_CAPABLE_PAWN}: no living colonist can do Doctor"
    [row] = runtime.linker.store.all("run")
    assert (row.tool, row.verdict, row.link_method, row.via_slot, row.reason) == (
        ADVANCE_COMMITMENT_TOOL, REJECTED, EXPLICIT, "T1", reason
    )
    assert row.commitment_id == _row(ledger, DOCTOR).commitment_id and row.intent_id is None
    blocked = _row(ledger, DOCTOR)
    assert (blocked.status, blocked.block_reason) == (CommitmentStatus.BLOCKED, reason)
    [event] = _blocked_events(ledger)
    assert (event.reason, event.to_status) == (reason, CommitmentStatus.BLOCKED)
    assert event.evidence == {"work": "Doctor", "living": 1, "capable": 0}
    assert _row(ledger, CONS).status != CommitmentStatus.BLOCKED

    # Next cycle: the blocked commitment is no longer a target; T1 is Construction and writes to Winnie.
    targets = runtime.needle_targets(state)
    assert [t.commitment.objective_id for t in targets] == [CONS]
    routed = _route_slot(loop, runtime, state, "T1")
    assert [(i.args["body"]["id"], i.args["body"]["work"]) for i in routed] == [(WINNIE, "Construction")]
    assert len(_blocked_events(ledger)) == 1


def test_repeat_block_for_same_reason_adds_no_event() -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie])
    ledger = _ledger([DOCTOR], state)
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True, capability_check=capability_block)
    row = _row(ledger, DOCTOR)
    reason = capability_block(row, state)
    assert reason is not None
    assert runtime.block_for_capability(row.commitment_id, reason, 1, {"work": "Doctor"}) is not None
    assert runtime.block_for_capability(row.commitment_id, reason, 2, {"work": "Doctor"}) is None
    assert len(_blocked_events(ledger)) == 1


def test_monitor_blocks_before_binding_and_unblocks_when_a_capable_pawn_appears() -> None:
    [winnie] = _rows(WINNIE_LIVE)
    alone = _state([winnie])
    ledger = _ledger([DOCTOR], alone)
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True, capability_check=capability_block)
    runtime.monitor.run(alone, alone.game_tick + 10)
    row = _row(ledger, DOCTOR)
    assert (row.status, row.block_reason) == (CommitmentStatus.BLOCKED, capability_block(row, alone))
    assert runtime.needle_targets(alone) == []
    runtime.monitor.run(alone, alone.game_tick + 3000)
    assert len(_blocked_events(ledger)) == 1
    joined = _state([winnie, _capable_doctor(12)], tick=alone.game_tick + 6000)
    runtime.monitor.run(joined, joined.game_tick)
    row = _row(ledger, DOCTOR)
    assert (row.status, row.block_reason) == (CommitmentStatus.ACTIVE, None)
    assert [e.kind for e in ledger.store.events("run")].count(CommitmentEventKind.UNBLOCKED) == 1


# --- dead or absent pawns are never targeted ------------------------------------------------


def test_dead_or_absent_pawn_is_never_targeted(tmp_path: Path) -> None:
    [winnie] = _rows(WINNIE_LIVE)
    dead = {**_capable_doctor(21), "dead": True}
    gone = {**_capable_doctor(22), "is_dead": True}
    state = _state([dead, winnie, gone])
    assert capable_pawn_ids(state, "Construction") == [WINNIE]
    assert capable_pawn_ids(state, "Doctor") == []
    loop, runtime, _ = _slot_loop(tmp_path, [CONS], state)
    routed = _route_slot(loop, runtime, state)
    assert {item.args["body"]["id"] for item in routed} == {WINNIE}

    with_ghost = _state([winnie, _capable_doctor(99)])
    ghost_intents = route_semantic_proposals(
        [SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction"})], with_ghost, SOURCE
    )
    assert {i.args["body"]["id"] for i in capable_intents(ghost_intents, state)} == {WINNIE}


def test_empty_colonist_read_has_no_capable_pawn() -> None:
    [winnie] = _rows(WINNIE_LIVE)
    ledger = _ledger([CONS], _state([winnie]))
    empty = _state([])
    row = _row(ledger, CONS)
    assert capable_pawn_ids(empty, "Construction") == []
    assert capability_block(row, empty) == f"{NO_CAPABLE_PAWN}: no living colonist can do Construction"
    expanded, why = expand(row, empty)
    assert expanded is None and why is not None and not why.startswith(NO_CAPABLE_PAWN)


# --- rerun-2 replay (artifacts/night_run/20260929_220650) -----------------------------------


def _rerun2_slot_rows() -> list[dict[str, Any]]:
    rows = json.loads((RERUN2 / "LINK_ROWS.json").read_text(encoding="utf-8"))
    return [r for r in rows if r.get("via_slot")]


def test_rerun2_evidence_is_the_winnie_doctor_case() -> None:
    rows = _rerun2_slot_rows()
    assert [(r["tick"], r["objective_id"], json.loads(r["args_json"]), r["outcome_class"]) for r in rows] == [
        (685018, DOCTOR, {"emphasis": "Doctor"}, "GAME_REJECTED"),
        (1019588, DOCTOR, {"emphasis": "Doctor"}, "GAME_REJECTED"),
    ]


def test_rerun2_replay_rejects_doctor_slot_and_writes_nothing_to_winnie(tmp_path: Path) -> None:
    [first, _] = _rerun2_slot_rows()
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie], tick=int(first["tick"]))
    # The Council candidate generator shares the CTRL-001 blind spot (§9 Q1): Doctor is offered.
    assert DOCTOR in generate_candidates(state, active_guardians=GUARDIANS).by_id()
    loop, runtime, ledger = _slot_loop(tmp_path, [first["objective_id"]], state)
    routed = _route_slot(loop, runtime, state, str(first["via_slot"]))
    assert not [i for i in routed if i.kind == "set_work_priority" and i.args["body"]["id"] == WINNIE]
    assert routed == []
    [row] = runtime.linker.store.all("run")
    assert row.verdict == REJECTED and row.reason.startswith(NO_CAPABLE_PAWN)
    assert _row(ledger, DOCTOR).status == CommitmentStatus.BLOCKED


def test_rerun2_replay_construction_still_writes_to_winnie(tmp_path: Path) -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie], tick=1000427)
    loop, runtime, ledger = _slot_loop(tmp_path, [CONS], state)
    routed = _route_slot(loop, runtime, state)
    assert [(i.args["body"]["id"], i.args["body"]["work"], i.args["body"]["priority"]) for i in routed] == [
        (WINNIE, "Construction", 2)
    ]
    assert [r.verdict for r in runtime.linker.store.all("run")] == [LINKED]
    assert _blocked_events(ledger) == []


# --- flag OFF identical ---------------------------------------------------------------------


def test_flag_off_runtime_monitor_uses_plain_path_block() -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie])
    ledger = _ledger([DOCTOR], state)
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True)
    assert runtime.monitor.path_check is path_block
    runtime.monitor.run(state, state.game_tick + 10)
    assert _row(ledger, DOCTOR).status == CommitmentStatus.ACTIVE
    assert _blocked_events(ledger) == []
    assert CommitmentRuntime(ledger.store, "run", capability_check=capability_block).monitor.path_check is None


def test_flag_off_path_match_routing_unchanged(tmp_path: Path) -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie, _capable_doctor(12)])
    loop = _loop(tmp_path)
    ledger = _ledger([DOCTOR], state)
    runtime = CommitmentRuntime(ledger.store, "run", actions_enabled=True)
    loop._commitments = runtime
    loop.planner_route = "needle"
    targets = runtime.needle_targets(state)
    assert loop._bind_commitment_slots(targets, target_fields(targets, state.game_tick)) is None
    proposal = SemanticProposal(tool="rebalance_work", args={"emphasis": "Doctor"})
    routed = loop._commitment_routed([proposal], state, SOURCE, targets, state.game_tick)
    assert _strip(routed) == _strip(route_semantic_proposals([proposal], state, SOURCE))
    assert {item.args["body"]["id"] for item in routed} == {WINNIE, 12}
    [row] = {(r.verdict, r.link_method) for r in runtime.linker.store.all("run")}
    assert row == (LINKED, PATH_MATCH)


def test_flag_off_hashes_unchanged() -> None:
    schemas = [_tool_schema(tool) for tool in NEEDLE_CATALOGUE_TOOLS]
    assert catalogue_sha256(schemas) == CATALOGUE_OFF_SHA256
    assert needle_catalogue_definitions() == NEEDLE_CATALOGUE_TOOLS
    assert hashlib.sha256(NEEDLE_SYSTEM.encode("utf-8")).hexdigest() == NEEDLE_SYSTEM_SHA256


def test_loop_passes_capability_check_only_when_flag_effective() -> None:
    text = (SRC / "loop.py").read_text(encoding="utf-8")
    assert text.count("capability_check=") == 1
    assert "capability_check=capability_block if self._slot_schema else None" in text
    assert text.index("self._slot_schema = schema_effective(settings)") < text.index("capability_check=")


def test_router_and_reflex_check_files_untouched_by_thaw() -> None:
    router = (SRC / "planner" / "capability_router.py").read_text(encoding="utf-8")
    policy = (SRC / "work_policy.py").read_text(encoding="utf-8")
    assert "capable" not in router and "WORK_TYPE_SKILLS" not in router
    assert "permanently_disabled" not in policy and "WORK_TYPE_SKILLS" not in policy


# --- Firefighter stays reserved -------------------------------------------------------------


def _as_firefighter(row: Commitment) -> Commitment:
    return row.model_copy(update={
        "objective_id": "workforce.work_type_covered:Firefighter",
        "completion_args": {"work": "Firefighter", "min_pawns": 1},
    })


def test_firefighter_reserved_wins_over_no_capable_pawn() -> None:
    [winnie] = _rows(WINNIE_LIVE)
    ledger = _ledger([CONS], _state([winnie]))
    fire = _as_firefighter(_row(ledger, CONS))
    reserved = reserved_work_issue({"emphasis": "Firefighter"})
    assert reserved is not None
    for pawn in (winnie, {**winnie, "disabled_work_types": ["Firefighter"]}):
        expanded, why = expand(fire, _state([pawn]))
        assert expanded is None and why == reserved


def test_firefighter_slot_rejected_as_reserved_without_block_or_write(tmp_path: Path) -> None:
    [winnie] = _rows(WINNIE_LIVE)
    state = _state([winnie])
    loop, runtime, ledger = _slot_loop(tmp_path, [CONS], state)
    ledger.store.save(_as_firefighter(_row(ledger, CONS)))
    routed = _route_slot(loop, runtime, state)
    assert routed == []
    [row] = runtime.linker.store.all("run")
    assert row.verdict == REJECTED and row.reason == reserved_work_issue({"emphasis": "Firefighter"})
    assert not row.reason.startswith(NO_CAPABLE_PAWN)
    assert _blocked_events(ledger) == []
