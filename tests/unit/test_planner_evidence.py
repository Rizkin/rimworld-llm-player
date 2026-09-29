from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from rimplayer.config import AiMode, Settings
from rimplayer.loop import planner_evidence
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.graph import plan
from rimplayer.planner.router import build_observation
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.state import ColonyState

ROOT = Path(__file__).resolve().parents[2]


def _logic() -> ModuleType:
    spec = importlib.util.spec_from_file_location("night_run_logic_ev", ROOT / "scripts" / "night_run" / "logic.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["night_run_logic_ev"] = module
    spec.loader.exec_module(module)
    return module


class ScriptedNeedle:
    def __init__(self, proposals: list[SemanticProposal], presented: bool) -> None:
        self.proposals = proposals
        self.presented = presented

    async def decide(self, observation: Any, candidates: Any, **_: Any) -> PlannerDecision:
        names = ["advance_commitment", "rebalance_work"] if self.presented else ["rebalance_work"]
        return PlannerDecision(
            proposals=list(self.proposals),
            confidence=0.6,
            source="needle",
            raw={"retrieved_tools": names, "commitment_slots": "presented" if self.presented else None},
        )


class TimeoutProvider:
    async def decide(self, observation: Any, tools: Any) -> PlannerDecision:
        raise TimeoutError


SLOT = SemanticProposal(tool="advance_commitment", args={"target": "T1"}, rationale="T1")
BAD_RESEARCH = SemanticProposal(tool="prioritize_survival_tech", args={"project": "NotAllowlisted"})


@pytest.mark.asyncio
async def test_escalated_slot_proposal_is_recorded_when_cloud_times_out() -> None:
    settings = Settings(ai_mode=AiMode.HYBRID, needle_enabled=True, cloud_enabled=True)
    colony = ColonyState()
    obs = build_observation(colony, [], []).model_copy(update={"commitment_tools": ["advance_commitment"]})
    needle = ScriptedNeedle([SLOT, BAD_RESEARCH], presented=True)

    graph_state = await plan(obs, colony, settings, needle, CloudPlanner(TimeoutProvider()))  # type: ignore[arg-type]

    assert graph_state.final_proposals == []
    ev = planner_evidence(graph_state)
    assert ev["needle"]["slot_tool_presented"] is True
    assert ev["needle"]["commitment_slots"] == "presented"
    assert {"tool": "advance_commitment", "args": {"target": "T1"}} in ev["needle"]["proposed"]
    assert ev["cloud"]["outcome"] == "cloud_unavailable"
    assert str(ev["cloud"]["escalation_reason"]).startswith("validation_failure:")
    assert json.loads(json.dumps(ev)) == ev


def test_planner_evidence_without_needle_or_cloud_is_empty() -> None:
    colony = ColonyState()
    from rimplayer.planner.state import GraphState

    gs = GraphState(snapshot_id="x", observation_tick=1, observation=build_observation(colony, [], []))
    assert planner_evidence(gs) == {}


def test_scalar_args_drop_nested_values() -> None:
    decision = PlannerDecision(
        proposals=[SemanticProposal(tool="rebalance_work", args={"emphasis": "Construction", "x": {"a": 1}})],
        source="needle",
    )
    from rimplayer.planner.state import GraphState

    gs = GraphState(
        snapshot_id="x",
        observation_tick=1,
        observation=build_observation(ColonyState(), [], []),
        needle_proposal=decision,
    )
    expected = [{"tool": "rebalance_work", "args": {"emphasis": "Construction"}}]
    assert planner_evidence(gs)["needle"]["proposed"] == expected
    assert planner_evidence(gs)["needle"]["slot_tool_presented"] is False


def test_summary_attributes_lost_slot_proposals() -> None:
    L = _logic()
    escalated = {
        "accepted": [],
        "needle": {"proposed": [{"tool": "advance_commitment", "args": {"target": "T1"}}], "slot_tool_presented": True},
        "cloud": {"escalation_reason": "validation_failure:research_def_not_allowlisted:X",
                  "outcome": "cloud_unavailable"},
    }
    kept = {
        "accepted": [{"tool": "advance_commitment"}],
        "needle": {"proposed": [{"tool": "advance_commitment", "args": {"target": "T2"}}], "slot_tool_presented": True},
    }
    unpresented = {"accepted": [], "needle": {"proposed": [], "slot_tool_presented": False},
                   "cloud": {"escalation_reason": "empty_tool_selection", "outcome": "cloud_unavailable"}}
    legacy = {"accepted": [{"tool": "rebalance_work", "rationale": ""}]}
    stale = json.dumps({"needle": {"proposed": [{"tool": "advance_commitment", "args": {"target": "T3"}}],
                                   "slot_tool_presented": True}})
    log = (
        "x INFO rimplayer.planner.cloud cloud planner failed: TimeoutError: \n"
        f"x INFO rimplayer.loop discarding stale planner response reason=STALE_NEEDLE_RESULT evidence={stale}\n"
    )
    rows = [json.dumps(escalated), json.dumps(kept), json.dumps(unpresented), json.dumps(legacy), "not json"]

    out = L.planner_evidence_summary(rows, log)

    assert out["cycles_with_evidence"] == 4
    assert out["stale_discards"] == 1
    assert out["slot_tool_presented"] == 3
    assert out["needle_proposed_advance_commitment"] == 3
    assert out["advance_commitment_kept_by_router"] == 1
    assert out["advance_commitment_lost_to_escalation"] == 1
    assert out["advance_commitment_lost_to_stale"] == 1
    assert out["escalation_reasons"] == {"validation_failure": 1, "empty_tool_selection": 1}
    assert out["cloud_outcomes"] == {"cloud_unavailable": 2}
    assert out["cloud_planner_failed_lines"] == 1
