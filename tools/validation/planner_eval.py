from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from rimplayer.config import AiMode, Settings
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.needle import HeuristicNeedleRuntime, NeedlePlanner
from rimplayer.planner.router import build_observation, run_route
from rimplayer.planner.tools import tool_names
from rimplayer.planner.validators import validate_decision
from rimplayer.state import ColonyState, compute_derived

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "planner_snapshots.json"

# Gate 7A-H: historical bars for the heuristic planner. Real Needle 3 is scored separately.
NEEDLE_EVAL_THRESHOLDS = {
    "schema_valid_rate": 1.0,
    "legal_tool_rate": 1.0,
    "tool_correct_rate": 0.75,
    "empty_call_rate_max": 0.0,
    "p95_latency_ms_max": 250.0,
    "min_snapshots": 12,
}

EXPECTED_TOOLS: dict[str, set[str]] = {
    "critical_food": {
        "expand_crops",
        "start_hunting",
        "increase_food_stockpile",
        "protect_food_supply",
    },
    "stable_food_idle_research": {"change_research_priority", "prioritize_survival_tech", "hold_current_plan"},
    "winter_approaching": {
        "protect_critical_specialist",
        "increase_hauling",
        "hold_current_plan",
    },
    "low_power": {"rebalance_work", "increase_hauling", "hold_current_plan"},
    "injured_workforce": {
        "hold_current_plan",
        "request_strategic_review",
        "prioritize_treatment",
    },
    "construction_overload": {"reduce_low_value_work", "rebalance_work", "hold_current_plan"},
    "research_overload": {"change_research_priority", "prioritize_survival_tech", "hold_current_plan"},
    "weak_defense": {"protect_critical_specialist", "rebalance_work", "hold_current_plan"},
    "wood_scarcity": {"increase_hauling", "rebalance_work", "hold_current_plan"},
    "farming_impossible": {
        "protect_critical_specialist",
        "increase_hauling",
        "hold_current_plan",
    },
    "thermal_emergency_recovering": {
        "change_research_priority",
        "prioritize_survival_tech",
        "hold_current_plan",
    },
    "post_raid_recovery": {
        "hold_current_plan",
        "request_strategic_review",
        "prioritize_treatment",
    },
}


def load_snapshots(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or SNAPSHOT_PATH
    if not target.exists():
        return []
    payload = json.loads(target.read_text(encoding="utf-8"))
    return list(payload) if isinstance(payload, list) else []


def colony_from_snapshot(snap: dict[str, Any]) -> ColonyState:
    raw = snap.get("state") if isinstance(snap.get("state"), dict) else {
        key: value for key, value in snap.items() if key not in {"id", "expected_tools"}
    }
    colony = ColonyState.model_validate(raw)
    # Offline fixtures seed the live research/tree allowlist (R-3) when absent.
    research = dict(colony.research or {})
    if not research.get("projects"):
        research["projects"] = [{"name": "RecurveBow"}, {"name": "Smithing"}]
        colony.research = research
    colony.derived = compute_derived(colony)
    return colony


async def evaluate_needle(settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or Settings()
    cfg.ai_mode = AiMode.NEEDLE
    cfg.needle_enabled = True
    cfg.cloud_enabled = False
    snapshots = load_snapshots()
    needle = NeedlePlanner(HeuristicNeedleRuntime(), generation=cfg.needle_generation)
    cloud = CloudPlanner(None)
    legal = set(tool_names())
    rows: list[dict[str, Any]] = []
    for snap in snapshots:
        colony = colony_from_snapshot(snap)
        obs = build_observation(colony, [], [])
        decision, route, _needle = await run_route(obs, colony, cfg, needle, cloud)
        issues = validate_decision(decision, colony)
        tools = [item.tool for item in decision.proposals]
        expected = set(snap.get("expected_tools") or []) or EXPECTED_TOOLS.get(str(snap.get("id") or ""), set())
        correct = bool(tools) and (not expected or bool(expected.intersection(tools)))
        latency = 0.0
        if isinstance(decision.raw, dict):
            try:
                latency = float(decision.raw.get("latency_ms") or 0)
            except (TypeError, ValueError):
                latency = 0.0
        rows.append(
            {
                "id": snap.get("id"),
                "route": route,
                "tools": tools,
                "expected_tools": sorted(expected),
                "tool_correct": correct,
                "confidence": decision.confidence,
                "legal": all(tool in legal for tool in tools) and not issues,
                "schema_valid": not issues and all(tool in legal for tool in tools),
                "empty": not tools,
                "escalation_reason": decision.escalation_reason,
                "latency_ms": round(latency, 3),
                "issues": issues,
                "source": decision.source,
            }
        )
    latencies = [float(row["latency_ms"]) for row in rows]
    count = len(rows)
    schema_valid_rate = sum(1 for row in rows if row["schema_valid"]) / max(count, 1)
    legal_tool_rate = sum(1 for row in rows if row["legal"]) / max(count, 1)
    tool_correct_rate = sum(1 for row in rows if row["tool_correct"]) / max(count, 1)
    empty_call_rate = sum(1 for row in rows if row["empty"]) / max(count, 1)
    p95 = _percentile(latencies, 0.95)
    summary = {
        "target": "needle",
        "runtime": "heuristic",
        "count": count,
        "schema_valid_rate": schema_valid_rate,
        "legal_tool_rate": legal_tool_rate,
        "tool_correct_rate": tool_correct_rate,
        "empty_call_rate": empty_call_rate,
        "p95_latency_ms": p95,
        "median_latency_ms": statistics.median(latencies) if latencies else 0.0,
        "confidence_cutoff": None,
        "thresholds": NEEDLE_EVAL_THRESHOLDS,
        "ok": _passes(count, schema_valid_rate, legal_tool_rate, tool_correct_rate, empty_call_rate, p95),
        "rows": rows,
    }
    return summary


def write_eval_artifacts(summary: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = summary.get("rows") or []
    (out_dir / "needle_eval.jsonl").write_text(
        "\n".join(json.dumps(row, default=str) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )
    lines = [
        "# Needle eval",
        "",
        f"runtime={summary.get('runtime')}",
        f"count={summary.get('count')}",
        f"schema_valid_rate={summary.get('schema_valid_rate')}",
        f"legal_tool_rate={summary.get('legal_tool_rate')}",
        f"tool_correct_rate={summary.get('tool_correct_rate')}",
        f"empty_call_rate={summary.get('empty_call_rate')}",
        f"p95_latency_ms={summary.get('p95_latency_ms')}",
        f"confidence_cutoff={summary.get('confidence_cutoff')}",
        f"ok={summary.get('ok')}",
        "",
        "Live escalation still has no hardcoded Needle confidence cutoff.",
        "",
    ]
    for row in rows:
        lines.append(
            f"- {row.get('id')}: tools={row.get('tools')} correct={row.get('tool_correct')} "
            f"latency_ms={row.get('latency_ms')}"
        )
    (out_dir / "needle_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _passes(
    count: int,
    schema_valid_rate: float,
    legal_tool_rate: float,
    tool_correct_rate: float,
    empty_call_rate: float,
    p95: float,
) -> bool:
    bars = NEEDLE_EVAL_THRESHOLDS
    return (
        count >= int(bars["min_snapshots"])
        and schema_valid_rate >= float(bars["schema_valid_rate"])
        and legal_tool_rate >= float(bars["legal_tool_rate"])
        and tool_correct_rate >= float(bars["tool_correct_rate"])
        and empty_call_rate <= float(bars["empty_call_rate_max"])
        and p95 <= float(bars["p95_latency_ms_max"])
    )


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]
