from __future__ import annotations

import json
from typing import Any

from rimplayer.config import Settings
from rimplayer.council.analysts import run_guardian_analysts
from rimplayer.council.arbiter import arbitrate
from rimplayer.council.candidates import collect_report_candidates
from rimplayer.council.client import (
    COUNCIL_COMMITMENT_ADDENDUM,
    COUNCIL_CONTEXT_ADDENDUM,
    COUNCIL_MODEL,
    COUNCIL_SYSTEM,
    build_council_packet,
    council_request_body,
)
from rimplayer.council.digest import build_execution_digest
from rimplayer.council.models import CouncilCommitmentContext
from rimplayer.council.snapshot import build_council_snapshot
from rimplayer.council.synthesis import build_synthesis_packet
from rimplayer.digest.runtime import Phase4ContextRuntime
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.planner.state import PlannerObservation
from rimplayer.state import ColonyState
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.needle_context import NeedleContextBuilder, request_from_observation
from rimplayer.strategy.profiles import preset_profile


def _state() -> ColonyState:
    pawns = [
        {"id": 11, "name": "Mara", "position": {"x": 10, "y": 0, "z": 10}},
        {"id": 12, "name": "Jon", "position": {"x": 40, "y": 0, "z": 40}},
    ]
    state = ColonyState(game_tick=120000, day=2, map_id=7, pawns=pawns, resources={"medicine": 5})
    state.derived.living_colonists = 2
    state.derived.food_days = 1.0
    state.derived.medicine = 5.0
    state.buildings = [
        {"id": 501, "def": "Bed", "type": "Building_Bed", "position": {"x": 11, "y": 0, "z": 10}},
    ]
    state.rooms = [
        {
            "id": 0,
            "role_label": "none",
            "temperature": 14.0,
            "cells_count": 50000,
            "touches_map_edge": True,
            "is_doorway": False,
            "open_roof_count": 50000,
            "contained_beds_ids": [501],
        }
    ]
    return state


def _fixture(state: ColonyState) -> dict[str, Any]:
    dossier = build_dossier(
        run_id="run-p4",
        timeline_id="timeline-p4",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )
    snap = build_council_snapshot(
        state=state,
        run_id="run-p4",
        cycle_id="c0",
        timeline_id="timeline-p4",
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
        run_id="run-p4",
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


def _body(context: CouncilCommitmentContext | None) -> dict[str, Any]:
    fx = _fixture(_state())
    packet = build_council_packet(previous=None, commitment_context=context, **fx)
    return council_request_body(model=COUNCIL_MODEL, packet=packet)


def test_flags_default_off_and_no_runtime_context() -> None:
    settings = Settings()
    assert settings.strategic_digest_enabled is False
    assert settings.scene_graph_enabled is False
    runtime = Phase4ContextRuntime(digest_enabled=False, scene_enabled=False)
    assert runtime.enabled is False
    assert runtime.council_factory(None, _state(), "t")(["FOOD"]) is None
    assert runtime.needle_lines(_state(), "t") == ([], [])


def test_off_request_identical_to_no_context() -> None:
    off = _body(None)
    empty_runtime = Phase4ContextRuntime(digest_enabled=False, scene_enabled=False)
    wrapped = _body(empty_runtime.council_factory(None, _state(), "t")(["FOOD"]))
    assert json.dumps(off, sort_keys=True) == json.dumps(wrapped, sort_keys=True)
    assert off["messages"][0]["content"] == COUNCIL_SYSTEM
    user = json.loads(off["messages"][1]["content"])
    assert "strategic_digest" not in user and "scene_relations" not in user


def test_on_request_carries_digest_scene_and_addendum_without_commitment_path() -> None:
    runtime = Phase4ContextRuntime(digest_enabled=True, scene_enabled=True)
    context = runtime.council_factory(None, _state(), "t")(["FOOD"])
    assert context is not None and context.allows_commitments is False
    body = _body(context)
    assert body["messages"][0]["content"] == COUNCIL_SYSTEM + COUNCIL_CONTEXT_ADDENDUM
    assert "reasoning" not in body["extra_body"]
    user = json.loads(body["messages"][1]["content"])
    assert user["strategic_digest"]["schema_id"] == "rimplayer.strategic_digest.v1"
    assert "SCENE beds 1: 0 in enclosed roofed rooms, 1 not" in user["scene_relations"]
    assert "commitment_candidates" not in user


def test_on_merges_into_phase2_context_outside_its_budget() -> None:
    base = CouncilCommitmentContext(
        commitment_candidates=[{"objective_id": "food.days_at_least:3", "domain": "FOOD"}],
        active_commitments=[],
        monitoring_signals=["CRITICAL food_days=1.0"],
    )
    runtime = Phase4ContextRuntime(digest_enabled=True, scene_enabled=False)
    merged = runtime.council_factory(lambda _g: base, _state(), "t")(["FOOD"])
    assert merged is not None
    assert merged.packet_bytes() == base.packet_bytes()
    bounded = merged.bounded()
    assert bounded.strategic_digest == merged.strategic_digest
    assert bounded.scene_relations is None
    body = _body(merged)
    assert body["messages"][0]["content"] == COUNCIL_SYSTEM + COUNCIL_COMMITMENT_ADDENDUM + COUNCIL_CONTEXT_ADDENDUM
    user = json.loads(body["messages"][1]["content"])
    assert user["commitment_candidates"][0]["objective_id"] == "food.days_at_least:3"
    assert "strategic_digest" in user and "scene_relations" not in user


def test_digest_uses_history_ring_and_is_cached_per_tick() -> None:
    runtime = Phase4ContextRuntime(digest_enabled=True, scene_enabled=False)
    state = _state()
    for tick in (60000, 61000, 70000, 90000, 120000):
        state.game_tick = tick
        runtime.on_tick(state)
    assert [s.tick for s in runtime.history] == [60000, 70000, 90000, 120000]
    first = runtime.digest(state, "t")
    assert first is not None and runtime.digest(state, "t") is first


def test_needle_sections_only_when_lines_present() -> None:
    obs = PlannerObservation.model_validate(
        {"planner_request_id": "t1", "observation_game_tick": 1000, "day": 3, "population": 2, "food_days": 1.0}
    )
    off = NeedleContextBuilder().build(request_from_observation(obs)).text
    runtime = Phase4ContextRuntime(digest_enabled=True, scene_enabled=True)
    digest_lines, scene_lines = runtime.needle_lines(_state(), "t")
    assert digest_lines and scene_lines
    on_obs = obs.model_copy(update={"digest_lines": digest_lines, "scene_lines": scene_lines})
    on = NeedleContextBuilder().build(request_from_observation(on_obs)).text
    assert digest_lines[0] in on
    assert any(line in on for line in scene_lines[:3])
    assert on_obs.model_dump() == obs.model_dump()
    blank = obs.model_copy(update={"digest_lines": [], "scene_lines": []})
    assert NeedleContextBuilder().build(request_from_observation(blank)).text == off
