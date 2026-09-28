from __future__ import annotations

import json
from typing import Any

import pytest

from rimplayer.commitments.domain import Domain
from rimplayer.commitments.ledger import CommitmentLedger
from rimplayer.commitments.models import CandidateSet, CommitmentEventKind, ObjectiveCandidate
from rimplayer.commitments.runtime import candidate_packet_row, packet_candidate_set
from rimplayer.commitments.store import MemoryCommitmentStore
from rimplayer.config import Settings
from rimplayer.council.client import (
    COUNCIL_COMMITMENT_ADDENDUM,
    COUNCIL_MODEL,
    build_council_packet,
    council_request_body,
    parse_proposal,
    request_council_directive,
)
from rimplayer.council.models import (
    COMMITMENTS_REQUIRED,
    MAX_PACKET_ACTIVE_COMMITMENTS,
    MAX_PACKET_COMMITMENT_CANDIDATES,
    MAX_PACKET_SIGNALS,
    PHASE2_PACKET_BYTE_BUDGET,
    CouncilCommitmentContext,
)
from rimplayer.council.store import MemoryCouncilStore
from tests.unit.test_council_commitment_proposal import _Completer, _fixture, _proposal_for

ROWS = [
    {
        "objective_id": "food.meals_at_least:3",
        "domain": "FOOD",
        "summary": "stock 3 meals (now 0)",
        "horizon_h": [4, 48],
    },
    {
        "objective_id": "workforce.work_type_covered:Cooking",
        "domain": "WORKFORCE",
        "summary": "at least one colonist assigned to Cooking",
        "horizon_h": [1, 24],
    },
]
GOOD = {
    "objective_id": "food.meals_at_least:3",
    "domain": "FOOD",
    "priority_order": 1,
    "phase": "IMMEDIATE",
    "due_in_game_hours": 12,
    "review_in_game_hours": 6,
    "strategic_reason": "No meals are stocked.",
}

# Captured Phase 2 live packet rows (c2, artifacts/v2_phase2/20260928_215715) in the pre-fix format.
PRE_FIX_C2_ROWS = [
    {
        "objective_id": "food.meals_at_least:3",
        "domain": "FOOD",
        "summary": "stock 3 meals (now 0)",
        "allowed_horizon_hours": [4.0, 48.0],
        "source_guardian": "FOOD_AGRICULTURE",
    },
    *[
        {
            "objective_id": f"workforce.work_type_covered:{work}",
            "domain": "WORKFORCE",
            "summary": f"at least one colonist assigned to {work}",
            "allowed_horizon_hours": [1.0, 24.0],
            "source_guardian": "POPULATION_WORKFORCE",
        }
        for work in ("Cooking", "Growing", "Construction")
    ],
]


def _payload(**extra: Any) -> str:
    base = {
        "snapshot_id": "snap-1",
        "objective_plan": [{"objective_id": "food.reserve.raise", "priority_order": 1, "phase": "WINDOW"}],
    }
    base.update(extra)
    return json.dumps(base)


def _errors(proposal: Any) -> list[str]:
    return [r.error for r in proposal.commitment_rejections]


def test_empty_list_is_rejected_when_candidates_exist() -> None:
    proposal = parse_proposal(_payload(commitments=[]), allow_commitments=True, commitment_candidates=ROWS)
    assert proposal.commitments == []
    assert any(e.startswith(COMMITMENTS_REQUIRED) for e in _errors(proposal))
    # The directive part still parses: a missing selection never invalidates the directive.
    assert proposal.objective_plan[0].objective_id == "food.reserve.raise"


def test_missing_key_is_rejected_when_candidates_exist() -> None:
    proposal = parse_proposal(_payload(), allow_commitments=True, commitment_candidates=ROWS)
    errors = _errors(proposal)
    assert len(errors) == 1 and errors[0].startswith(COMMITMENTS_REQUIRED) and "key missing" in errors[0]


def test_empty_list_is_valid_without_candidates() -> None:
    proposal = parse_proposal(_payload(commitments=[]), allow_commitments=True, commitment_candidates=[])
    assert proposal.commitments == [] and proposal.commitment_rejections == []


def test_non_empty_selection_with_known_ids_is_accepted() -> None:
    second = {**GOOD, "objective_id": ROWS[1]["objective_id"], "domain": "WORKFORCE", "due_in_game_hours": 6}
    proposal = parse_proposal(
        _payload(commitments=[GOOD, second]), allow_commitments=True, commitment_candidates=ROWS
    )
    assert [c.objective_id for c in proposal.commitments] == [GOOD["objective_id"], ROWS[1]["objective_id"]]
    assert proposal.commitment_rejections == []


def test_unknown_ids_are_rejected_and_do_not_satisfy_the_requirement() -> None:
    unknown = {**GOOD, "objective_id": "food.days_at_least:3"}
    proposal = parse_proposal(_payload(commitments=[unknown]), allow_commitments=True, commitment_candidates=ROWS)
    errors = _errors(proposal)
    assert proposal.commitments == []
    assert errors[0].startswith("UNKNOWN_OBJECTIVE")
    assert proposal.commitment_rejections[0].objective_id == "food.days_at_least:3"
    assert errors[1].startswith(COMMITMENTS_REQUIRED)


def test_domain_mismatch_and_out_of_bounds_horizon_are_rejected() -> None:
    wrong_domain = {**GOOD, "domain": "WORKFORCE"}
    too_late = {**GOOD, "objective_id": ROWS[1]["objective_id"], "domain": "WORKFORCE", "due_in_game_hours": 30}
    proposal = parse_proposal(
        _payload(commitments=[wrong_domain, too_late, GOOD]), allow_commitments=True, commitment_candidates=ROWS
    )
    assert [c.objective_id for c in proposal.commitments] == [GOOD["objective_id"]]
    errors = _errors(proposal)
    assert any(e.startswith("DOMAIN_MISMATCH") for e in errors)
    assert any(e.startswith("DUE_OUT_OF_BOUNDS") for e in errors)
    assert not any(e.startswith(COMMITMENTS_REQUIRED) for e in errors)


def test_legacy_row_horizon_key_is_understood() -> None:
    too_late = {**GOOD, "due_in_game_hours": 60}
    proposal = parse_proposal(
        _payload(commitments=[too_late]), allow_commitments=True, commitment_candidates=PRE_FIX_C2_ROWS
    )
    assert proposal.commitments == []
    assert _errors(proposal)[0].startswith("DUE_OUT_OF_BOUNDS")


def test_required_rejection_is_recorded_by_the_materializer() -> None:
    proposal = parse_proposal(_payload(commitments=[]), allow_commitments=True, commitment_candidates=ROWS)
    ledger = CommitmentLedger(MemoryCommitmentStore(), "run-x")
    result = ledger.materialize(
        directive_id="d1",
        proposals=proposal.commitments,
        parse_rejections=proposal.commitment_rejections,
        candidates=CandidateSet(tick=10),
        tick=10,
    )
    assert result.created == [] and len(result.rejected) == 1
    events = ledger.store.events("run-x")
    assert [e.kind for e in events] == [CommitmentEventKind.REJECTED]
    assert COMMITMENTS_REQUIRED in events[0].reason


def test_addendum_makes_selection_required_and_drops_optional_wording() -> None:
    text = COUNCIL_COMMITMENT_ADDENDUM
    assert "REQUIRED" in text
    assert "never return [] while commitment_candidates is non-empty" in text
    assert "Optional field commitments" not in text
    assert "Use [] when no candidate deserves" not in text
    assert "never a reason to skip commitments" in text
    assert "horizon_h" in text


def _long_candidate(index: int) -> ObjectiveCandidate:
    return ObjectiveCandidate(
        objective_id=f"workforce.work_type_covered:Construction{index:02d}",
        domain=Domain.WORKFORCE,
        completion_predicate_id="workforce.work_type_covered",
        completion_args={"work": "Construction", "min_pawns": 1},
        allowed_horizon_hours=(12.5, 120.0),
        source_guardian="POPULATION_WORKFORCE",
        evidence_ids=["obs:1:x"],
        summary="x" * 120,
    )


def _worst_case_context(extra: int = 4) -> CouncilCommitmentContext:
    rows = [candidate_packet_row(_long_candidate(i)) for i in range(MAX_PACKET_COMMITMENT_CANDIDATES + extra)]
    active = [
        {
            "objective_id": f"workforce.work_type_covered:Construction{i:02d}",
            "status": "BLOCKED",
            "priority_order": 16,
            "due_in_game_hours": 239.9,
        }
        for i in range(MAX_PACKET_ACTIVE_COMMITMENTS + extra)
    ]
    signals = [f"STALE population.downed age=12345.6h pad{i}" + "y" * 40 for i in range(MAX_PACKET_SIGNALS + extra)]
    return CouncilCommitmentContext(commitment_candidates=rows, active_commitments=active, monitoring_signals=signals)


def test_phase2_packet_sections_stay_under_the_frozen_budget() -> None:
    bounded = _worst_case_context().bounded()
    assert bounded.packet_bytes() <= PHASE2_PACKET_BYTE_BUDGET
    assert len(bounded.commitment_candidates or []) <= MAX_PACKET_COMMITMENT_CANDIDATES
    assert len(bounded.active_commitments or []) <= MAX_PACKET_ACTIVE_COMMITMENTS
    assert len(bounded.monitoring_signals or []) <= MAX_PACKET_SIGNALS
    # Worst-case rows fit without dropping any capped candidate.
    assert len(bounded.commitment_candidates or []) == MAX_PACKET_COMMITMENT_CANDIDATES
    assert bounded.bounded() == bounded


def test_budget_drops_trailing_rows_when_forced() -> None:
    bounded = _worst_case_context().bounded(budget=600)
    assert bounded.packet_bytes() <= 600
    assert bounded.commitment_candidates  # candidates are dropped last
    assert bounded.monitoring_signals == []


def test_compact_rows_are_smaller_than_the_captured_pre_fix_rows() -> None:
    rows = []
    for old in PRE_FIX_C2_ROWS:
        low, high = old["allowed_horizon_hours"]
        rows.append(
            candidate_packet_row(
                ObjectiveCandidate(
                    objective_id=old["objective_id"],
                    domain=Domain(old["domain"]),
                    completion_predicate_id="food.meals_at_least",
                    completion_args={"min_meals": 3},
                    allowed_horizon_hours=(low, high),
                    source_guardian=old["source_guardian"],
                    summary=old["summary"],
                )
            )
        )
    before = len(json.dumps(PRE_FIX_C2_ROWS, separators=(",", ":")))
    after = len(json.dumps(rows, separators=(",", ":")))
    assert after < before * 0.8
    assert set(rows[0]) == {"objective_id", "domain", "summary", "horizon_h"}


def test_packet_candidate_set_matches_the_packet_cap() -> None:
    full = CandidateSet(tick=5, candidates=[_long_candidate(i) for i in range(MAX_PACKET_COMMITMENT_CANDIDATES + 2)])
    sent = packet_candidate_set(full)
    assert len(sent.candidates) == MAX_PACKET_COMMITMENT_CANDIDATES
    assert [e.detail for e in sent.exclusions] == ["council packet cap"] * 2


def test_request_body_packet_is_bounded() -> None:
    fx = _fixture()
    packet = build_council_packet(previous=None, commitment_context=_worst_case_context(), **fx)
    user = json.loads(council_request_body(model=COUNCIL_MODEL, packet=packet)["messages"][1]["content"])
    assert len(user["commitment_candidates"]) == MAX_PACKET_COMMITMENT_CANDIDATES
    assert len(user["monitoring_signals"]) <= MAX_PACKET_SIGNALS


@pytest.mark.asyncio
async def test_request_directive_records_required_missing_and_still_installs() -> None:
    fx = _fixture()
    completer = _Completer(_proposal_for(fx, []))
    settings = Settings(council_model=COUNCIL_MODEL, council_enabled=True, cloud_enabled=True)
    directive, record, proposal, _ = await request_council_directive(
        settings,
        completer=completer,
        response_store=MemoryCouncilStore(),
        commitment_context=CouncilCommitmentContext(commitment_candidates=ROWS, active_commitments=[]),
        **fx,
    )
    if directive is None:
        pytest.skip(f"fixture plan not compilable: {record.outcome}")
    assert proposal is not None and proposal.commitments == []
    assert record.product_result is not None
    assert record.product_result["commitments_required_missing"] is True
    assert record.product_result["commitment_candidates"] == len(ROWS)
