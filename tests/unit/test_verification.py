from __future__ import annotations

from rimplayer.intents import intent
from rimplayer.models import ActionClass, ActionResult, CacheEndpointReport, Priority
from rimplayer.state import ColonyState, compute_derived
from rimplayer.verification import Verifier, is_cache_safe


def test_cache_safe_prefers_realtime() -> None:
    reports = [
        CacheEndpointReport(
            route="/api/v1/colonists/detailed",
            cached=True,
            ttl=5.0,
            immediate_verification_safe=False,
            realtime_alternative="/api/v1/colonist/detailed",
        )
    ]
    assert is_cache_safe("/api/v1/colonists/detailed", reports) is False
    assert is_cache_safe("/api/v1/colonist/detailed", reports) is True


def test_immediate_draft() -> None:
    verifier = Verifier()
    before = ColonyState(pawns=[{"id": 1, "is_drafted": False}])
    after = ColonyState(pawns=[{"id": 1, "is_drafted": True}])
    item = intent(
        source="t",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"pawn_id": 1, "is_drafted": True},
        created_game_tick=1,
    )
    assert verifier.classify_acceptance(item, before, after) == ActionResult.SUCCESS


def test_stockpile_already_satisfied_by_label() -> None:
    verifier = Verifier()
    state = ColonyState(zones=[{"id": 6, "label": "gate3_replay"}])
    item = intent(
        source="gate3",
        priority=Priority.P7_MAINTENANCE,
        kind="stockpile_create",
        semantic="stockpile_create",
        args={"body": {"map_id": 0, "name": "gate3_replay"}},
        created_game_tick=1,
        action_class=ActionClass.DESIGNATION,
    )
    assert verifier.classify_acceptance(item, state, state) == ActionResult.ALREADY_SATISFIED


def test_already_satisfied() -> None:
    verifier = Verifier()
    state = ColonyState(pawns=[{"id": 1, "is_drafted": True}])
    item = intent(
        source="t",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"pawn_id": 1, "is_drafted": True},
        created_game_tick=1,
    )
    assert verifier.classify_acceptance(item, state, state) == ActionResult.ALREADY_SATISFIED


def test_omitted_draft_field_is_not_already_satisfied() -> None:
    verifier = Verifier()
    state = ColonyState(pawns=[{"id": 1, "name": "Freddy"}])
    draft_on = intent(
        source="t",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"pawn_id": 1, "is_drafted": True},
        created_game_tick=1,
    )
    undraft = intent(
        source="t",
        priority=Priority.P2_COMBAT,
        kind="set_draft",
        semantic="set_draft",
        args={"pawn_id": 1, "is_drafted": False},
        created_game_tick=1,
    )
    assert verifier.classify_acceptance(draft_on, state, state) == ActionResult.FAILED_VERIFIED
    assert verifier.classify_acceptance(undraft, state, state) == ActionResult.FAILED_VERIFIED


def test_pending_goto() -> None:
    verifier = Verifier()
    before = ColonyState(pawns=[{"id": 1, "position": {"x": 0, "z": 0}, "current_job": None}])
    after = ColonyState(
        pawns=[{"id": 1, "position": {"x": 0, "z": 0}, "current_job": "Goto"}]
    )
    item = intent(
        source="t",
        priority=Priority.P2_COMBAT,
        kind="goto",
        semantic="goto",
        args={"pawn_id": 1, "target_position": {"x": 10, "z": 10}},
        created_game_tick=1,
        action_class=ActionClass.JOB,
    )
    assert verifier.classify_acceptance(item, before, after) == ActionResult.ACCEPTED_PENDING
    done = ColonyState(pawns=[{"id": 1, "position": {"x": 10, "z": 10}, "current_job": "Goto"}])
    assert verifier.classify_acceptance(item, before, done) == ActionResult.SUCCESS


def test_timeout_deadline() -> None:
    item = intent(
        source="t",
        priority=Priority.P2_COMBAT,
        kind="goto",
        semantic="goto",
        args={},
        created_game_tick=1,
        action_class=ActionClass.JOB,
    )
    assert Verifier().pending_deadline(item, 100) > 100


def test_run_in_background_is_immediate() -> None:
    verifier = Verifier()
    item = intent(
        source="probe",
        priority=Priority.P0_LIFECYCLE,
        kind="run_in_background",
        semantic="run_in_background",
        args={"body": True},
        created_game_tick=1,
    )
    assert verifier.classify_acceptance(item, ColonyState(), ColonyState()) == ActionResult.SUCCESS


def test_derived_metrics_not_model() -> None:
    state = ColonyState(
        pawns=[{"id": 1, "skills": {"Medicine": {"level": 8}}}],
        resources={"edible_nutrition": 10},
    )
    derived = compute_derived(state)
    assert derived.living_colonists == 1
    assert derived.doctor_candidates == 1
    assert derived.food_days > 0
