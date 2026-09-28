from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from rimplayer.commitments.domain import Domain
from rimplayer.commitments.ledger import (
    MAX_COMMITMENTS_PER_DIRECTIVE,
    CommitmentError,
    CommitmentLedger,
    commitment_id_for,
)
from rimplayer.commitments.models import (
    CandidateSet,
    CommitmentEventKind,
    CommitmentStatus,
    ObjectiveCandidate,
)
from rimplayer.commitments.monitor import CommitmentMonitor, silent_drop_audit, silent_drop_count
from rimplayer.commitments.runtime import CommitmentRuntime
from rimplayer.commitments.store import LedgerCommitmentStore, MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.council.models import (
    CommitmentProposal,
    CommitmentProposalRejection,
    FiveDayDirective,
    InstallSource,
)
from rimplayer.ledger import Ledger
from rimplayer.state import ColonyState, compute_derived

RUN = "run-1"


def _candidate(oid: str, predicate: str, args: dict[str, Any], domain: Domain, horizon=(6.0, 72.0)):
    return ObjectiveCandidate(
        objective_id=oid,
        domain=domain,
        completion_predicate_id=predicate,
        completion_args=args,
        allowed_horizon_hours=horizon,
        source_guardian="FOOD_AGRICULTURE",
        evidence_ids=[f"obs:100:{oid}"],
    )


FOOD = _candidate("food.days_at_least:3", "food.days_at_least", {"min_days": 3.0}, Domain.FOOD)
MEALS = _candidate("food.meals_at_least:6", "food.meals_at_least", {"min_meals": 6}, Domain.FOOD, (4.0, 48.0))
FORBID = _candidate(
    "logistics.no_forbidden_food", "logistics.no_forbidden_food", {}, Domain.LOGISTICS, (1.0, 24.0)
)
RESEARCH = _candidate(
    "research.any_target_active", "research.any_target_active", {}, Domain.RESEARCH, (1.0, 24.0)
)
CANDIDATES = CandidateSet(tick=100, candidates=[FOOD, MEALS, FORBID, RESEARCH])


def _proposal(oid: str, domain: str = "FOOD", **kw: Any) -> CommitmentProposal:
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


def _book() -> CommitmentLedger:
    return CommitmentLedger(MemoryCommitmentStore(), RUN)


def _state(tick: int, *, meals: int = 0, forbidden: int = 0, research: str | None = "none") -> ColonyState:
    things: list[dict[str, Any]] = []
    if meals:
        things.append({"def_name": "MealSimple", "categories": ["FoodMeals"], "stack_count": meals})
    if forbidden:
        things.append(
            {"def_name": "RawRice", "categories": ["FoodRaw"], "stack_count": forbidden, "is_forbidden": True}
        )
    state = ColonyState(
        game_tick=tick,
        pawns=[{"id": 1}, {"id": 2}],
        things=things,
        research={} if research is None else {"progress": {"name": research}},
    )
    state.derived = compute_derived(state)
    return state


def test_unknown_objective_rejected_and_recorded() -> None:
    book = _book()
    result = book.materialize(
        directive_id="d1", proposals=[_proposal("food.days_at_least:9")], candidates=CANDIDATES, tick=100
    )
    assert result.created == []
    assert result.rejected == [("food.days_at_least:9", "UNKNOWN_OBJECTIVE")]
    events = book.store.events(RUN)
    assert [e.kind for e in events] == [CommitmentEventKind.REJECTED]


def test_domain_mismatch_and_out_of_bounds_rejected() -> None:
    book = _book()
    result = book.materialize(
        directive_id="d1",
        proposals=[
            _proposal("food.days_at_least:3", domain="MEDICAL"),
            _proposal("food.meals_at_least:6", due_in_game_hours=200),
        ],
        candidates=CANDIDATES,
        tick=100,
    )
    reasons = [reason.split(":")[0] for _, reason in result.rejected]
    assert reasons == ["DOMAIN_MISMATCH", "DUE_OUT_OF_BOUNDS"]


def test_parse_rejections_are_recorded_not_dropped() -> None:
    book = _book()
    book.materialize(
        directive_id="d1",
        proposals=[],
        candidates=CANDIDATES,
        tick=100,
        parse_rejections=[CommitmentProposalRejection(index=0, objective_id="x.y", error="bad phase")],
    )
    events = book.store.events(RUN)
    assert events[0].kind == CommitmentEventKind.REJECTED
    assert events[0].reason.startswith("SCHEMA_INVALID")


def test_predicate_immutable_from_candidate_and_ticks_deterministic() -> None:
    book = _book()
    result = book.materialize(
        directive_id="d1",
        proposals=[_proposal("food.days_at_least:3", due_in_game_hours=24, review_in_game_hours=6)],
        candidates=CANDIDATES,
        tick=1000,
    )
    [cid] = result.created
    assert cid == commitment_id_for(RUN, "d1", "food.days_at_least:3")
    [row] = book.all()
    assert row.completion_predicate_id == FOOD.completion_predicate_id
    assert row.completion_args == FOOD.completion_args
    assert row.predicate_hash == FOOD.predicate_hash()
    assert row.due_tick == 1000 + 24 * 2500
    assert row.review_tick == 1000 + 6 * 2500
    assert row.status == CommitmentStatus.PLANNED
    # The proposal model has no field that could carry a predicate.
    assert "completion_predicate_id" not in CommitmentProposal.model_fields


def test_due_defaults_to_candidate_upper_bound_and_review_clamped() -> None:
    book = _book()
    book.materialize(
        directive_id="d1",
        proposals=[_proposal("logistics.no_forbidden_food", domain="LOGISTICS", due_in_game_hours=None,
                             review_in_game_hours=100)],
        candidates=CANDIDATES,
        tick=0,
    )
    [row] = book.all()
    assert row.due_tick == 24 * 2500
    assert row.review_tick == 24 * 2500


def test_idempotent_materialization() -> None:
    book = _book()
    kwargs = {
        "directive_id": "d1",
        "proposals": [_proposal("food.days_at_least:3"), _proposal("food.meals_at_least:6", priority_order=2)],
        "candidates": CANDIDATES,
        "tick": 100,
    }
    first = book.materialize(**kwargs)
    rows_before = [r.model_dump() for r in book.all()]
    events_before = len(book.store.events(RUN))
    second = book.materialize(**kwargs)
    assert len(first.created) == 2
    assert second.created == [] and sorted(second.unchanged) == sorted(first.created)
    assert [r.model_dump() for r in book.all()] == rows_before
    assert len(book.store.events(RUN)) == events_before


def test_directive_refresh_preserves_open_commitments_unless_superseded() -> None:
    book = _book()
    book.materialize(directive_id="d1", proposals=[_proposal("food.days_at_least:3")], candidates=CANDIDATES, tick=0)
    # Next directive does not mention it: preserved.
    book.materialize(directive_id="d2", proposals=[_proposal("food.meals_at_least:6")], candidates=CANDIDATES,
                     tick=300000)
    statuses = {r.objective_id: r.status for r in book.all()}
    assert statuses == {
        "food.days_at_least:3": CommitmentStatus.PLANNED,
        "food.meals_at_least:6": CommitmentStatus.PLANNED,
    }
    # Re-selecting an open objective reaffirms, never duplicates.
    result = book.materialize(directive_id="d3", proposals=[_proposal("food.days_at_least:3")],
                              candidates=CANDIDATES, tick=600000)
    assert result.created == [] and len(result.reaffirmed) == 1
    assert len(book.all()) == 2
    # Explicit supersession with reason.
    result = book.materialize(
        directive_id="d4",
        proposals=[
            _proposal(
                "logistics.no_forbidden_food",
                domain="LOGISTICS",
                supersedes_objective_id="food.meals_at_least:6",
                supersession_reason="unforbidding stock covers meals",
            )
        ],
        candidates=CANDIDATES,
        tick=900000,
    )
    assert len(result.superseded) == 1
    rows = {r.objective_id: r for r in book.all()}
    old = rows["food.meals_at_least:6"]
    assert old.status == CommitmentStatus.SUPERSEDED
    assert old.superseded_by == rows["logistics.no_forbidden_food"].commitment_id
    superseded_events = [e for e in book.store.events(RUN) if e.kind == CommitmentEventKind.SUPERSEDED]
    assert superseded_events[0].reason == "unforbidding stock covers meals"


def test_supersede_missing_target_is_recorded() -> None:
    book = _book()
    result = book.materialize(
        directive_id="d1",
        proposals=[
            _proposal("food.days_at_least:3", supersedes_objective_id="food.meals_at_least:6",
                      supersession_reason="replace")
        ],
        candidates=CANDIDATES,
        tick=0,
    )
    assert len(result.created) == 1
    assert result.rejected[0][1].startswith("SUPERSEDE_TARGET_NOT_OPEN")


def test_directive_cap() -> None:
    many = [
        _candidate(f"workforce.work_type_covered:W{i}", "workforce.work_type_covered",
                   {"work": "Cooking", "min_pawns": 1}, Domain.WORKFORCE, (1.0, 24.0))
        for i in range(MAX_COMMITMENTS_PER_DIRECTIVE + 2)
    ]
    book = _book()
    result = book.materialize(
        directive_id="d1",
        proposals=[_proposal(c.objective_id, domain="WORKFORCE", due_in_game_hours=12, priority_order=i + 1)
                   for i, c in enumerate(many)],
        candidates=CandidateSet(tick=0, candidates=many),
        tick=0,
    )
    assert len(result.created) == MAX_COMMITMENTS_PER_DIRECTIVE
    assert [reason for _, reason in result.rejected] == ["OVER_DIRECTIVE_CAP"] * 2


def test_cancellation_reason_mandatory() -> None:
    book = _book()
    [cid] = book.materialize(directive_id="d1", proposals=[_proposal("food.days_at_least:3")],
                             candidates=CANDIDATES, tick=0).created
    for reason in ("", "   "):
        with pytest.raises(CommitmentError):
            book.cancel(cid, reason=reason, tick=10)
    row = book.cancel(cid, reason="operator withdrew", tick=10)
    assert row.status == CommitmentStatus.CANCELLED
    assert row.cancellation_reason == "operator withdrew"
    with pytest.raises(CommitmentError):
        book.cancel(cid, reason="again", tick=11)


def test_monitor_lifecycle_active_done_expired_blocked_with_evidence() -> None:
    book = _book()
    book.materialize(
        directive_id="d1",
        proposals=[
            _proposal("food.meals_at_least:6", due_in_game_hours=10),
            _proposal("logistics.no_forbidden_food", domain="LOGISTICS", due_in_game_hours=2, priority_order=2),
            _proposal("research.any_target_active", domain="RESEARCH", due_in_game_hours=20, priority_order=3),
        ],
        candidates=CANDIDATES,
        tick=0,
    )
    monitor = CommitmentMonitor(book)
    monitor.run(_state(2500, meals=2, forbidden=5, research=None))
    status = {r.objective_id: r.status for r in book.all()}
    assert status == {
        "food.meals_at_least:6": CommitmentStatus.ACTIVE,
        "logistics.no_forbidden_food": CommitmentStatus.ACTIVE,
        "research.any_target_active": CommitmentStatus.BLOCKED,
    }
    monitor.run(_state(5000, meals=8, forbidden=5, research="none"))
    status = {r.objective_id: r.status for r in book.all()}
    assert status == {
        "food.meals_at_least:6": CommitmentStatus.DONE,
        "logistics.no_forbidden_food": CommitmentStatus.EXPIRED,
        "research.any_target_active": CommitmentStatus.ACTIVE,
    }
    events = book.store.events(RUN)
    done = next(e for e in events if e.kind == CommitmentEventKind.DONE)
    assert done.evidence["meals"] == 8 and done.evidence["outcome"] == "SATISFIED"
    unblocked = next(e for e in events if e.kind == CommitmentEventKind.UNBLOCKED)
    assert unblocked.to_status == CommitmentStatus.ACTIVE
    assert silent_drop_count(book, now_tick=5000) == 0


def test_monitor_cadence_and_review_due_with_fake_clock() -> None:
    book = _book()
    book.materialize(directive_id="d1", proposals=[_proposal("food.meals_at_least:6", due_in_game_hours=40,
                                                             review_in_game_hours=2)],
                     candidates=CANDIDATES, tick=0)
    monitor = CommitmentMonitor(book, cadence_ticks=2500)
    assert monitor.due(0)
    monitor.run(_state(0))
    assert not monitor.due(2499)
    assert monitor.due(2500)
    for tick in (2500, 5000, 7500, 10000):
        monitor.run(_state(tick))
    reviews = [e.tick for e in book.store.events(RUN) if e.kind == CommitmentEventKind.REVIEW_DUE]
    assert reviews == [5000, 10000]


def test_silent_drop_audit_detects_unwatched_and_unevidenced() -> None:
    book = _book()
    book.materialize(directive_id="d1", proposals=[_proposal("food.days_at_least:3")],
                     candidates=CANDIDATES, tick=0)
    assert silent_drop_count(book, now_tick=5000) == 0
    audit = silent_drop_audit(book, now_tick=4 * 2500 + 1)
    assert len(audit["open_unwatched"]) == 1
    [row] = book.all()
    book.store.save(row.model_copy(update={"status": CommitmentStatus.DONE}))
    audit = silent_drop_audit(book, now_tick=0)
    assert audit["terminal_without_event"] == [row.commitment_id]


def test_ledger_store_roundtrip(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "l.sqlite3", settings=Settings())
    try:
        book = CommitmentLedger(LedgerCommitmentStore(ledger), RUN)
        [cid] = book.materialize(directive_id="d1", proposals=[_proposal("food.meals_at_least:6")],
                                 candidates=CANDIDATES, tick=0).created
        CommitmentMonitor(book).run(_state(2500, meals=9))
        [row] = book.all()
        assert row.commitment_id == cid and row.status == CommitmentStatus.DONE
        kinds = [e.kind for e in book.store.events(RUN)]
        assert kinds == [CommitmentEventKind.MATERIALIZED, CommitmentEventKind.DONE]
        second = Ledger(tmp_path / "l.sqlite3", settings=Settings())
        try:
            reopened = CommitmentLedger(LedgerCommitmentStore(second), RUN)
            assert reopened.all()[0].model_dump() == row.model_dump()
        finally:
            second.close()
    finally:
        ledger.close()


class _Council:
    def __init__(self, directive: FiveDayDirective, proposal: Any) -> None:
        self.directive = directive
        self.last_proposal = proposal


def _directive(source: InstallSource) -> FiveDayDirective:
    from rimplayer.council.models import DirectiveObjective

    return FiveDayDirective(
        directive_id="dir-1",
        snapshot_id="snap",
        window_start_tick=0,
        window_end_tick=300000,
        objectives=[
            DirectiveObjective(objective_id=f"o.{i}", title="t", description="d", priority=i + 1, metric_name="m")
            for i in range(3)
        ],
        needle_operating_brief="brief",
        install_source=source,
    )


def test_runtime_materializes_only_provider_directives_once() -> None:
    from rimplayer.council.models import CouncilDirectiveProposal, ObjectivePlanEntry

    runtime = CommitmentRuntime(MemoryCommitmentStore(), RUN)
    state = _state(100, meals=1, forbidden=3)
    context = runtime.context_factory(state)(["FOOD_AGRICULTURE", "TECHNOLOGY_RESEARCH"])
    assert context is not None and context.commitment_candidates
    ids = [row["objective_id"] for row in context.commitment_candidates]
    assert "logistics.no_forbidden_food" in ids
    proposal = CouncilDirectiveProposal(
        snapshot_id="snap",
        objective_plan=[ObjectivePlanEntry(objective_id="food.reserve.raise", priority_order=1)],
        commitments=[_proposal("logistics.no_forbidden_food", domain="LOGISTICS", due_in_game_hours=12)],
    )
    assert runtime.after_council(_Council(_directive(InstallSource.BASELINE_SURVIVAL), proposal), 100) is None
    result = runtime.after_council(_Council(_directive(InstallSource.PROVIDER), proposal), 100)
    assert result is not None and len(result.created) == 1
    assert runtime.after_council(_Council(_directive(InstallSource.PROVIDER), proposal), 200) is None
    assert runtime.needle_lines(100) == ["logistics.no_forbidden_food [PLANNED] due 12.0h"]
    assert runtime.on_tick(_state(2600, meals=1, forbidden=3)) is not None
    assert runtime.on_tick(_state(2700, meals=1, forbidden=3)) is None
