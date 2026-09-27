from __future__ import annotations

from pathlib import Path

import pytest
from tools.validation.planner_eval import EXPECTED_TOOLS, evaluate_needle, load_snapshots

from rimplayer.config import Settings
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner
from rimplayer.planner.router import build_observation
from rimplayer.planner.tools import tool_names
from rimplayer.state import ColonyState, compute_derived


@pytest.mark.asyncio
async def test_needle_eval_meets_gate7a_thresholds(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path)
    summary = await evaluate_needle(settings)
    assert summary["count"] >= 12
    assert summary["schema_valid_rate"] == 1.0
    assert summary["legal_tool_rate"] == 1.0
    assert summary["tool_correct_rate"] >= 0.75
    assert summary["empty_call_rate"] == 0.0
    assert summary["p95_latency_ms"] <= 250.0
    assert summary["confidence_cutoff"] is None
    assert summary["ok"] is True
    by_id = {row["id"]: row for row in summary["rows"]}
    assert by_id["critical_food"]["tools"] == ["expand_crops"]
    assert by_id["stable_food_idle_research"]["tools"][0] in {
        "change_research_priority",
        "prioritize_survival_tech",
        "hold_current_plan",
    }
    assert by_id["low_power"]["tools"][0] in {"rebalance_work", "increase_hauling", "hold_current_plan"}


@pytest.mark.asyncio
async def test_heuristic_only_uses_legal_tools() -> None:
    snapshots = load_snapshots()
    runtime = HeuristicNeedleRuntime()
    planner = NeedlePlanner(runtime)
    legal = set(tool_names())
    for snap in snapshots:
        raw = {key: value for key, value in snap.items() if key not in {"id", "expected_tools"}}
        colony = ColonyState.model_validate(raw)
        colony.derived = compute_derived(colony)
        obs = build_observation(colony, [], [])
        decision = await planner.decide(obs, [])
        tools = [item.tool for item in decision.proposals]
        assert tools
        assert all(tool in legal for tool in tools)
        expected = set(snap.get("expected_tools") or EXPECTED_TOOLS[str(snap["id"])])
        assert expected.intersection(tools)
