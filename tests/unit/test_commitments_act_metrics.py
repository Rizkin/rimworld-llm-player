"""THAW-03 item 3: ledger linkage of Needle intents to commitments and derived metrics."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.linkage import LINKED, CommitmentLinker, LedgerLinkStore, LinkRecord
from rimplayer.commitments.metrics import commitment_metrics, link_metrics
from rimplayer.commitments.models import (
    Commitment,
    CommitmentEventKind,
    CommitmentStatus,
    predicate_fingerprint,
)
from rimplayer.commitments.store import LedgerCommitmentStore
from rimplayer.config import Settings
from rimplayer.ledger import Ledger
from rimplayer.planner.state import SemanticProposal
from rimplayer.state import ColonyState, compute_derived

WORKS = {"Cooking": 1, "Doctor": 2, "Growing": 3, "Research": 4}


def _state(tick: int = 1000) -> ColonyState:
    pawns = [
        {
            "id": pid,
            "name": f"P{pid}",
            "colonist_medical_info": {"is_dead": False, "is_downed": False, "hediffs": []},
            "colonist_work_info": {
                "work_priorities": [
                    {"work_type": k, "priority": v, "is_totally_disabled": False} for k, v in WORKS.items()
                ]
            },
        }
        for pid in (11, 12)
    ]
    state = ColonyState(game_tick=tick, pawns=pawns, research={"progress": {"name": "none"}})
    state.derived = compute_derived(state)
    return state


def _commitment(cid: str, objective: str, args: dict[str, Any], *, created: int = 0) -> Commitment:
    predicate = objective.split(":", 1)[0]
    return Commitment(
        commitment_id=cid,
        run_id="run",
        directive_id="d1",
        objective_id=objective,
        domain="WORKFORCE",
        created_tick=created,
        due_tick=created + 60000,
        review_tick=created + 2500,
        review_interval_ticks=2500,
        priority_order=1,
        phase="NEAR",
        status=CommitmentStatus.PLANNED,
        completion_predicate_id=predicate,
        completion_args=args,
        predicate_hash=predicate_fingerprint(predicate, args),
        source_guardian="POPULATION_WORKFORCE",
        strategic_reason="gap",
        last_checked_tick=created,
    )


def _setup(tmp_path: Path) -> tuple[Ledger, CommitmentLedger, CommitmentLinker]:
    ledger = Ledger(tmp_path / "links.sqlite3", settings=Settings())
    store = LedgerCommitmentStore(ledger)
    commitments = CommitmentLedger(store, "run")
    for cid, work in (("cmt-a", "Hauling"), ("cmt-b", "Construction")):
        store.save(_commitment(cid, f"workforce.work_type_covered:{work}", {"work": work, "min_pawns": 1}))
    return ledger, commitments, CommitmentLinker(commitments, store=LedgerLinkStore(ledger))


def test_links_persist_with_outcomes_in_sqlite(tmp_path: Path) -> None:
    ledger, _commitments, linker = _setup(tmp_path)
    state = _state()
    targets = linker.targets(state)
    verdicts = linker.validate(
        [
            SemanticProposal(tool="increase_hauling"),
            SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction", "commitment": "cmt-zzz"}),
        ],
        state,
        targets,
    )
    intents = [SimpleNamespace(intent_id=f"i{k}", kind="set_work_priority") for k in range(2)]
    linker.record(verdicts[0], 1000, intents, route="needle")
    linker.record(verdicts[1], 1000, [], route="needle")
    linker.note_outcome("i0", "SUCCESS", "VERIFIED_EFFECT", 1001)
    linker.note_outcome("i1", "REJECTED", "GAME_REJECTED", 1001)
    rows = ledger.list_commitment_links("run")
    assert [(r["intent_id"], r["verdict"], r["commitment_id"], r["outcome_class"]) for r in rows] == [
        ("i0", LINKED, "cmt-a", "VERIFIED_EFFECT"),
        ("i1", LINKED, "cmt-a", "GAME_REJECTED"),
        (None, "REJECTED", None, None),
    ]
    assert rows[0]["args"] == {} and rows[2]["reason"] == "COMMITMENT_UNKNOWN"
    stored = linker.store.all("run")
    assert all(isinstance(row, LinkRecord) for row in stored)
    assert stored[0].route == "needle"


def test_link_metrics_per_commitment(tmp_path: Path) -> None:
    ledger, commitments, linker = _setup(tmp_path)
    state = _state()
    targets = linker.targets(state)
    [verdict] = linker.validate([SemanticProposal(tool="increase_hauling")], state, targets)
    intents = [SimpleNamespace(intent_id=f"i{k}", kind="set_work_priority") for k in range(3)]
    linker.record(verdict, 1000, intents, route="needle")
    linker.note_outcome("i0", "SUCCESS", "VERIFIED_EFFECT", 1001)
    linker.note_outcome("i1", "SUCCESS", "UNCHANGED", 1001)
    metrics = commitment_metrics(commitments, now_tick=1000 + 24 * 2500, links=linker.store.all("run"))
    assert metrics["linked_intents_total"] == 3
    assert metrics["linked_verified_effects_total"] == 1
    assert metrics["per_commitment"]["cmt-a"] == {"linked_intents": 3, "actions": 2, "verified": 1}
    assert metrics["per_commitment"]["cmt-b"] == {"linked_intents": 0, "actions": 0, "verified": 0}
    assert metrics["actions_per_commitment"] == 1.0
    assert metrics["verified_effects_per_commitment"] == 0.5
    assert metrics["link_methods"] == {"PATH_MATCH": 3}
    assert "cer_6h" in metrics and "cer_1d" in metrics


def test_blocked_with_reason_rate_and_no_action_count(tmp_path: Path) -> None:
    _ledger, commitments, _linker = _setup(tmp_path)
    rows = {row.commitment_id: row for row in commitments.all()}
    commitments.transition(
        rows["cmt-a"], CommitmentStatus.BLOCKED, CommitmentEventKind.BLOCKED, tick=5,
        reason="NO_VERIFIED_ACTION_PATH: x", block_reason="NO_VERIFIED_ACTION_PATH: x",
    )
    commitments.transition(rows["cmt-b"], CommitmentStatus.BLOCKED, CommitmentEventKind.BLOCKED, tick=5)
    commitments.record_event(
        CommitmentEventKind.NEEDLE_NO_ACTION, objective_id=rows["cmt-a"].objective_id, tick=6, reason="3 cycles"
    )
    metrics = commitment_metrics(commitments, now_tick=10)
    assert metrics["blocked_with_reason_rate"] == 0.5
    assert metrics["blocked_by_reason"] == {"NO_VERIFIED_ACTION_PATH": 1, "UNSPECIFIED": 1}
    assert metrics["needle_no_action_count"] == 1
    assert "actions_per_commitment" not in metrics


def test_link_metrics_empty() -> None:
    result = link_metrics([], [])
    assert result["actions_per_commitment"] is None
    assert result["verified_effects_per_commitment"] is None
