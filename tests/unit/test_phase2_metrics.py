from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from rimplayer.commitments.domain import Domain
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.metrics import commitment_metrics
from rimplayer.commitments.models import CandidateSet, ObjectiveCandidate
from rimplayer.commitments.monitor import CommitmentMonitor
from rimplayer.commitments.store import LedgerCommitmentStore, MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.council.models import CommitmentProposal
from rimplayer.ledger import Ledger
from rimplayer.monitoring.metrics import monitoring_metrics, request_rate
from rimplayer.state import ColonyState, compute_derived

RUN = "run-m"
ROOT = Path(__file__).resolve().parents[2]


def _candidate(oid: str, predicate: str, args: dict[str, Any], domain: Domain, horizon: tuple[float, float]):
    return ObjectiveCandidate(
        objective_id=oid,
        domain=domain,
        completion_predicate_id=predicate,
        completion_args=args,
        allowed_horizon_hours=horizon,
        source_guardian="FOOD_AGRICULTURE",
        evidence_ids=[f"obs:100:{oid}"],
    )


MEALS = _candidate("food.meals_at_least:6", "food.meals_at_least", {"min_meals": 6}, Domain.FOOD, (4.0, 48.0))
FORBID = _candidate("logistics.no_forbidden_food", "logistics.no_forbidden_food", {}, Domain.LOGISTICS, (1.0, 24.0))
RESEARCH = _candidate("research.any_target_active", "research.any_target_active", {}, Domain.RESEARCH, (1.0, 24.0))
CANDIDATES = CandidateSet(tick=100, candidates=[MEALS, FORBID, RESEARCH])


def _proposal(oid: str, domain: str, **kw: Any) -> CommitmentProposal:
    base: dict[str, Any] = {
        "objective_id": oid,
        "domain": domain,
        "priority_order": 1,
        "phase": "NEAR",
        "due_in_game_hours": 24,
        "review_in_game_hours": 6,
        "strategic_reason": "close the gap",
    }
    base.update(kw)
    return CommitmentProposal.model_validate(base)


def _state(tick: int, *, meals: int) -> ColonyState:
    things = [{"def_name": "MealSimple", "categories": ["FoodMeals"], "stack_count": meals}] if meals else []
    state = ColonyState(game_tick=tick, pawns=[{"id": 1}, {"id": 2}], things=things, research={})
    state.derived = compute_derived(state)
    return state


def _scenario(book: CommitmentLedger) -> None:
    book.materialize(
        directive_id="d1",
        proposals=[
            _proposal(MEALS.objective_id, "FOOD"),
            _proposal(RESEARCH.objective_id, "RESEARCH", priority_order=2),
            _proposal("food.days_at_least:99", "FOOD", priority_order=3),
        ],
        candidates=CANDIDATES,
        tick=100,
    )
    book.materialize(
        directive_id="d2",
        proposals=[
            _proposal(
                FORBID.objective_id,
                "LOGISTICS",
                supersedes_objective_id=RESEARCH.objective_id,
                supersession_reason="research blocked; forbidden food is the real gap",
            )
        ],
        candidates=CANDIDATES,
        tick=200,
    )
    monitor = CommitmentMonitor(book)
    monitor.run(_state(2600, meals=10), 2600)


def test_commitment_metrics_cer_and_counts() -> None:
    book = CommitmentLedger(MemoryCommitmentStore(), RUN)
    _scenario(book)

    early = commitment_metrics(book, now_tick=5000)
    assert early["cer_6h"] is None
    assert early["cer_6h_eligible"] == 0

    CommitmentMonitor(book).run(_state(15200, meals=10), 15200)
    metrics = commitment_metrics(book, now_tick=15200)
    assert metrics["commitments"] == 3
    assert metrics["cer_6h_eligible"] == 3
    assert metrics["cer_6h_done"] == 2
    assert metrics["cer_6h"] == round(2 / 3, 4)
    assert metrics["cer_1d"] is None
    assert metrics["superseded_count"] == 1
    assert metrics["supersession_with_reason_rate"] == 1.0
    assert metrics["rejected_count"] == 1
    assert metrics["rejected_by_reason"] == {"UNKNOWN_OBJECTIVE": 1}
    assert metrics["expired_count"] == 0
    assert metrics["silent_drop_count"] == 0
    assert metrics["by_status"] == {"DONE": 2, "SUPERSEDED": 1}


def test_open_unwatched_commitment_counts_as_silent_drop() -> None:
    book = CommitmentLedger(MemoryCommitmentStore(), RUN)
    book.materialize(
        directive_id="d1", proposals=[_proposal(MEALS.objective_id, "FOOD")], candidates=CANDIDATES, tick=100
    )
    metrics = commitment_metrics(book, now_tick=100 + 4 * 2500)
    assert metrics["silent_drop_count"] == 1
    assert metrics["silent_drop_audit"]["open_unwatched"]


def test_monitoring_metrics_coverage_staleness_surfacing() -> None:
    evaluations = [
        {"obligation_id": "food.days", "slot": s, "status": "FRESH"} for s in (4, 5, 7)
    ] + [
        {"obligation_id": "hostiles.presence", "slot": 7, "status": "FRESH"},
        {"obligation_id": "hostiles.presence", "slot": 8, "status": "UNAVAILABLE"},
    ]
    surfacing = [
        {"consumer": "needle", "available": ["CRITICAL a", "CRITICAL b"], "surfaced": ["CRITICAL a"]},
        {"consumer": "council", "available": ["CRITICAL a"], "surfaced": ["CRITICAL a"]},
        {"consumer": "needle", "available": [], "surfaced": []},
    ]
    metrics = monitoring_metrics(evaluations, surfacing, now_tick=20000)
    assert metrics["per_obligation"]["food.days"]["expected_slots"] == 5
    assert metrics["per_obligation"]["food.days"]["coverage"] == 0.6
    assert metrics["per_obligation"]["hostiles.presence"]["coverage"] == 1.0
    assert metrics["monitoring_coverage_rate"] == round(5 / 7, 4)
    assert metrics["critical_signal_stale_rate"] == 0.5
    assert metrics["critical_signal_surfaced_rate"] == round(2 / 3, 4)
    assert metrics["available_not_surfaced_count"] == 1
    assert metrics["surfacing_by_consumer"]["needle"] == {"calls": 2, "available": 2, "surfaced": 1}
    assert "fire.alert" in metrics["never_evaluated"]


def test_monitoring_metrics_empty_is_not_measurable() -> None:
    metrics = monitoring_metrics([], [], now_tick=0)
    assert metrics["monitoring_coverage_rate"] is None
    assert metrics["critical_signal_stale_rate"] is None
    assert metrics["critical_signal_surfaced_rate"] is None
    assert metrics["available_not_surfaced_count"] == 0


def test_request_rate_from_cumulative_counters() -> None:
    assert request_rate([])["requests_per_min"] is None
    rows = [
        {"wall_time": 1000.0, "total": 100},
        {"wall_time": 1060.0, "total": 160},
        {"wall_time": 1120.0, "total": 220},
    ]
    assert request_rate(rows) == {"samples": 3, "wall_minutes": 2.0, "requests": 120, "requests_per_min": 60.0}


def test_phase2_report_script_reads_ledger(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "p2.sqlite3", settings=Settings())
    book = CommitmentLedger(LedgerCommitmentStore(ledger), RUN)
    _scenario(book)
    ledger.insert_monitoring_evaluations(
        [
            {
                "run_id": RUN,
                "tick": 2600,
                "slot": 1,
                "obligation_id": "food.days",
                "domain": "FOOD",
                "status": "FRESH",
                "severity": None,
                "source_tick": 2600,
                "staleness_ticks": 0,
                "value": {"food_days": 4.0},
                "signal": None,
            }
        ]
    )
    ledger.record_request_counters(run_id=RUN, tick=2600, wall_time=10.0, total=5, by_route={"/a": 5})
    ledger.record_request_counters(run_id=RUN, tick=5100, wall_time=70.0, total=35, by_route={"/a": 35})
    spec = importlib.util.spec_from_file_location("phase2_metrics", ROOT / "scripts" / "phase2_metrics.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["phase2_metrics"] = module
    spec.loader.exec_module(module)
    assert module._latest_run_id(tmp_path / "p2.sqlite3") == RUN
    report = module.phase2_report(ledger, RUN)
    assert report["now_tick"] == 2600
    assert report["commitments"]["commitments"] == 3
    assert report["monitoring"]["evaluations"] == 1
    assert report["requests"]["requests_per_min"] == 30.0
