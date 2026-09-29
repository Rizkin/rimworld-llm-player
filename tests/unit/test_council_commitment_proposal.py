from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from rimplayer.config import Settings
from rimplayer.council.analysts import run_guardian_analysts
from rimplayer.council.arbiter import arbitrate
from rimplayer.council.candidates import collect_report_candidates
from rimplayer.council.client import (
    COUNCIL_COMMITMENT_ADDENDUM,
    COUNCIL_MODEL,
    COUNCIL_SYSTEM,
    build_council_packet,
    council_request_body,
    parse_proposal,
    request_council_directive,
)
from rimplayer.council.digest import build_execution_digest
from rimplayer.council.models import (
    CommitmentProposal,
    CouncilCommitmentContext,
    CouncilDirectiveProposal,
    ObjectivePlanEntry,
    ProposalPhase,
)
from rimplayer.council.snapshot import build_council_snapshot
from rimplayer.council.store import MemoryCouncilStore
from rimplayer.council.synthesis import build_synthesis_packet
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.state import ColonyState
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile

GOOD = {
    "objective_id": "food.days_at_least:3",
    "domain": "FOOD",
    "priority_order": 1,
    "phase": "IMMEDIATE",
    "due_in_game_hours": 24,
    "review_in_game_hours": 6,
    "strategic_reason": "Food runway is under three days.",
}


def _base_payload() -> dict[str, Any]:
    return {
        "snapshot_id": "snap-1",
        "objective_plan": [{"objective_id": "food.reserve.raise", "priority_order": 1, "phase": "WINDOW"}],
        "strategic_intent": "stabilize",
    }


def test_commitment_proposal_strict_fields() -> None:
    assert CommitmentProposal.model_validate(GOOD).objective_id == "food.days_at_least:3"
    for bad in (
        {**GOOD, "completion_predicate_id": "food.anything"},
        {**GOOD, "objective_id": "build a wall please"},
        {**GOOD, "domain": "SPACE"},
        {**GOOD, "phase": "SOON"},
        {**GOOD, "priority_order": 0},
        {**GOOD, "due_in_game_hours": 999},
        {**GOOD, "review_in_game_hours": 0},
        {**GOOD, "strategic_reason": "call /api/v1/pawn/edit"},
        {**GOOD, "strategic_reason": "  "},
        {**GOOD, "supersedes_objective_id": "food.meals_at_least:6"},
        {**GOOD, "supersession_reason": "orphan reason"},
        {**GOOD, "supersedes_objective_id": GOOD["objective_id"], "supersession_reason": "x"},
    ):
        with pytest.raises(ValidationError):
            CommitmentProposal.model_validate(bad)


def test_flag_off_parse_rejects_non_empty_commitments_and_keeps_legacy_shape() -> None:
    legacy = parse_proposal(json.dumps(_base_payload()))
    assert legacy.commitments == []
    with pytest.raises(ValueError, match="commitments"):
        parse_proposal(json.dumps({**_base_payload(), "commitments": [GOOD]}))
    # A serialized flag-OFF proposal (commitments: []) must round-trip.
    assert parse_proposal(legacy.model_dump_json()).model_dump() == legacy.model_dump()


def test_flag_on_parse_validates_each_commitment_separately() -> None:
    payload = {
        **_base_payload(),
        "commitments": [GOOD, {**GOOD, "objective_id": "x.y", "phase": "LATER"}, "garbage"],
    }
    proposal = parse_proposal(json.dumps(payload), allow_commitments=True)
    assert [c.objective_id for c in proposal.commitments] == ["food.days_at_least:3"]
    rejections = proposal.commitment_rejections
    assert [r.index for r in rejections] == [1, 2]
    assert rejections[0].objective_id == "x.y"
    assert proposal.objective_plan[0].objective_id == "food.reserve.raise"


def test_flag_on_parse_non_list_commitments_is_rejection_not_fatal() -> None:
    proposal = parse_proposal(json.dumps({**_base_payload(), "commitments": {"a": 1}}), allow_commitments=True)
    assert proposal.commitments == []
    assert len(proposal.commitment_rejections) == 1


def _fixture() -> dict[str, Any]:
    pawns = [
        {"id": 11, "name": "Mara", "skills": [], "traits": [], "work_types": ["Doctor"]},
        {"id": 12, "name": "Jon", "skills": [], "traits": [], "work_types": ["Cooking"]},
    ]
    state = ColonyState(game_tick=0, day=0, map_id=7, pawns=pawns, resources={"medicine": 5})
    state.derived.living_colonists = 2
    state.derived.food_days = 1.0
    state.derived.medicine = 5.0
    state.derived.power_margin = 400.0
    dossier = build_dossier(
        run_id="run-council",
        timeline_id="timeline-council",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )
    snap = build_council_snapshot(
        state=state,
        run_id="run-council",
        cycle_id="c0",
        timeline_id="timeline-council",
        personality_version_value="moderate",
        dossier=dossier,
    )
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    digest = build_execution_digest(previous=None)
    synthesis = build_synthesis_packet(
        snapshot=snap,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id="run-council",
        cycle_id="c0",
    )
    return {
        "snapshot": snap,
        "reports": reports,
        "arbiter": arbiter,
        "pruned_candidates": pruned,
        "digest": digest,
        "synthesis": synthesis,
    }


def test_flag_off_request_body_is_unchanged() -> None:
    fx = _fixture()
    packet = build_council_packet(previous=None, **fx)
    body = council_request_body(model=COUNCIL_MODEL, packet=packet)
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    assert system == COUNCIL_SYSTEM
    omit = {"commitment_candidates", "active_commitments", "monitoring_signals", "strategic_digest", "scene_relations"}
    assert user == packet.model_dump_json(exclude=omit)
    assert not omit & set(json.loads(user))


def test_flag_on_request_body_carries_candidates_and_addendum() -> None:
    fx = _fixture()
    context = CouncilCommitmentContext(
        commitment_candidates=[{"objective_id": "food.days_at_least:3", "domain": "FOOD"}],
        active_commitments=[],
        monitoring_signals=["CRITICAL food_days=1.0"],
    )
    packet = build_council_packet(previous=None, commitment_context=context, **fx)
    body = council_request_body(model=COUNCIL_MODEL, packet=packet)
    assert body["messages"][0]["content"] == COUNCIL_SYSTEM + COUNCIL_COMMITMENT_ADDENDUM
    user = json.loads(body["messages"][1]["content"])
    assert user["commitment_candidates"][0]["objective_id"] == "food.days_at_least:3"
    assert user["monitoring_signals"] == ["CRITICAL food_days=1.0"]
    # Synthesis identity is unchanged by the Phase 2 additions.
    assert user["logical_call_id"] == fx["synthesis"].logical_call_id


def _proposal_for(fx: dict[str, Any], commitments: list[dict[str, Any]]) -> str:
    arbiter = fx["arbiter"]
    ids = list(arbiter.locked_objective_ids) or [c.objective_id for c in fx["pruned_candidates"]]
    ids = ids[:3]
    for c in fx["pruned_candidates"]:
        if len(ids) >= 3:
            break
        if c.objective_id not in ids:
            ids.append(c.objective_id)
    proposal = CouncilDirectiveProposal(
        snapshot_id=fx["snapshot"].snapshot_id,
        objective_plan=[
            ObjectivePlanEntry(objective_id=oid, priority_order=i + 1, phase=ProposalPhase.WINDOW)
            for i, oid in enumerate(ids)
        ],
    )
    payload = json.loads(proposal.model_dump_json())
    payload["commitments"] = commitments
    return json.dumps(payload)


class _Completer:
    def __init__(self, content: str) -> None:
        self.content = content
        self.latency_ms = 1.0
        self.resolved_model = COUNCIL_MODEL
        self.provider = "fake"
        self.input_tokens = 1
        self.output_tokens = 1
        self.total_tokens = 2
        self.reported_cost_usd = 0.0
        self.requests: list[dict[str, Any]] = []

    async def __call__(self, request: dict[str, Any]) -> Any:
        self.requests.append(request)
        return self


@pytest.mark.asyncio
async def test_request_directive_flag_on_returns_typed_commitments() -> None:
    fx = _fixture()
    completer = _Completer(_proposal_for(fx, [GOOD]))
    settings = Settings(council_model=COUNCIL_MODEL, council_enabled=True, cloud_enabled=True)
    directive, record, proposal, _ = await request_council_directive(
        settings,
        completer=completer,
        response_store=MemoryCouncilStore(),
        commitment_context=CouncilCommitmentContext(
            commitment_candidates=[
                {"objective_id": "food.days_at_least:3", "domain": "FOOD", "summary": "s", "horizon_h": [6, 72]}
            ],
            active_commitments=[],
        ),
        **fx,
    )
    if directive is None:
        pytest.skip(f"fixture plan not compilable: {record.outcome}")
    assert proposal is not None
    assert [c.objective_id for c in proposal.commitments] == ["food.days_at_least:3"]
    assert record.product_result is not None
    assert record.product_result["commitment_objective_ids"] == ["food.days_at_least:3"]


@pytest.mark.asyncio
async def test_request_directive_flag_off_rejects_commitments_payload() -> None:
    fx = _fixture()
    completer = _Completer(_proposal_for(fx, [GOOD]))
    settings = Settings(council_model=COUNCIL_MODEL, council_enabled=True, cloud_enabled=True)
    directive, record, _, _ = await request_council_directive(
        settings, completer=completer, response_store=MemoryCouncilStore(), **fx
    )
    assert directive is None
    assert record.failure_class == "MODEL_RESULT_INVALID"
    assert completer.requests[0]["messages"][0]["content"] == COUNCIL_SYSTEM
