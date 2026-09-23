"""One Needle depth worker. Loads one weights file, measures, exits.

Invoked as `python -m rimplayer.latency.depth_worker`. Uses complete() only.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import time
from pathlib import Path
from typing import Any

from rimplayer.latency.depth_cases import case_prompt, colony_for_case, read_cases
from rimplayer.latency.depth_models import inspect_cact
from rimplayer.planner.needle import (
    OPERATIONAL_MAX_NEW_TOKENS,
    CactusNeedleRuntime,
    needle_turn_to_payload,
)
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.tools import tool_names
from rimplayer.planner.validators import validate_decision
from rimplayer.strategy.models import ConstraintCode, HardConstraint, OperationalProposal
from rimplayer.strategy.needle_policy import validate_proposal

_CSV_FIELDS: tuple[str, ...] = (
    "case_id",
    "category",
    "scenario_name",
    "model_layers",
    "needle_wall_ms",
    "prompt_build_ms",
    "reset_ms",
    "parse_ms",
    "semantic_validation_ms",
    "policy_validation_ms",
    "planner_total_ms",
    "prefill_tps",
    "decode_tps",
    "confidence",
    "input_chars",
    "tool_count",
    "function_call_count",
    "empty",
    "escalation",
    "schema_valid",
    "semantic_valid",
    "policy_valid",
    "capability_valid",
    "model_error",
    "error_type",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Needle depth worker")
    parser.add_argument("--cases", required=True)
    parser.add_argument("--weights", required=True)
    parser.add_argument("--layers", type=int, required=True)
    parser.add_argument("--warmup", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--outputs", required=True)
    parser.add_argument("--generation", type=int, default=3)
    args = parser.parse_args(argv)
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["NEEDLE_TELEMETRY"] = "0"
    cases = read_cases(Path(args.cases))
    for case in cases:
        if case_prompt(case) != case.get("input"):
            print(f"stored prompt does not match production _prompt case={case.get('case_id')}", flush=True)
            return 2
    weights = Path(args.weights)
    if not weights.is_file():
        print(f"weights missing: {weights}", flush=True)
        return 2
    try:
        inspected = inspect_cact(weights)
    except ValueError as exc:
        print(str(exc), flush=True)
        return 2
    if int(inspected["layers"]) != int(args.layers):
        print(
            f"weights layers {inspected['layers']} do not match requested {args.layers}: {weights}",
            flush=True,
        )
        return 2
    runtime = CactusNeedleRuntime(generation=int(args.generation), weights=str(weights))
    warm_order = list(cases)
    random.Random(int(args.seed) + 997).shuffle(warm_order)
    warmup = int(args.warmup)
    for index in range(warmup):
        _measure(runtime, warm_order[index % len(warm_order)], layers=int(args.layers))
        if (index + 1) % 10 == 0 or index + 1 == warmup:
            print(f"warmup {index + 1}/{warmup} layers={args.layers}", flush=True)
    rows: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        row = _measure(runtime, case, layers=int(args.layers))
        rows.append(row)
        if index % 10 == 0 or index == len(cases):
            print(
                f"measured {index}/{len(cases)} layers={args.layers} "
                f"category={case.get('category')} needle_wall_ms={row.get('needle_wall_ms')}",
                flush=True,
            )
    _write_csv(Path(args.csv), rows)
    _write_jsonl(Path(args.outputs), rows)
    print(f"worker exit layers={args.layers} measured={len(rows)}", flush=True)
    return 0 if len(rows) == len(cases) else 1


def _measure(runtime: CactusNeedleRuntime, case: dict[str, Any], *, layers: int) -> dict[str, Any]:
    row: dict[str, Any] = {
        "case_id": case.get("case_id"),
        "category": case.get("category"),
        "scenario_name": case.get("scenario_name"),
        "model_layers": layers,
        "input_chars": case.get("input_chars"),
        "tool_count": len(case.get("tool_names") or []),
        "model_error": False,
        "error_type": "",
        "prefill_tps": None,
        "decode_tps": None,
        "confidence": None,
        "function_call_count": 0,
        "empty": True,
        "escalation": True,
        "schema_valid": False,
        "semantic_valid": False,
        "policy_valid": False,
        "capability_valid": False,
        "calls": [],
        "reasoning": "",
        "raw": None,
        "latency_ms": None,
    }
    started = time.perf_counter_ns()
    prompt_started = time.perf_counter_ns()
    rebuilt = case_prompt(case)
    row["prompt_build_ms"] = _ms(prompt_started)
    prompt = str(case.get("input") or "")
    if rebuilt != prompt:
        row["model_error"] = True
        row["error_type"] = "PromptMismatch"
        row["planner_total_ms"] = _ms(started)
        row["validation"] = _validation(row)
        return row
    try:
        reset_started = time.perf_counter_ns()
        runtime.reset_context()
        row["reset_ms"] = _ms(reset_started)
        wall_started = time.perf_counter_ns()
        raw = runtime.complete_raw(prompt, OPERATIONAL_MAX_NEW_TOKENS)
        row["needle_wall_ms"] = _ms(wall_started)
        row["latency_ms"] = row["needle_wall_ms"]
    except Exception as exc:
        row["model_error"] = True
        row["error_type"] = type(exc).__name__
        row["planner_total_ms"] = _ms(started)
        row["validation"] = _validation(row)
        return row
    row["prefill_tps"] = _metric(raw, "prefill_tps")
    row["decode_tps"] = _metric(raw, "decode_tps")
    row["raw"] = _jsonable(raw)
    reasoning = raw.get("reasoning")
    if not isinstance(reasoning, str):
        reasoning = raw.get("derivation") if isinstance(raw.get("derivation"), str) else ""
    row["reasoning"] = reasoning
    parse_started = time.perf_counter_ns()
    payload = needle_turn_to_payload(raw)
    row["parse_ms"] = _ms(parse_started)
    proposals = [
        SemanticProposal(
            tool=str(item.get("tool") or ""),
            args=dict(item.get("args") or {}),
            rationale=str(item.get("rationale") or ""),
        )
        for item in payload.get("tools") or []
        if isinstance(item, dict)
    ]
    decision = PlannerDecision(
        proposals=proposals,
        confidence=payload.get("confidence") if isinstance(payload.get("confidence"), (int, float)) else None,
        escalate=bool(payload.get("escalate")),
        escalation_reason=payload.get("escalation_reason"),
        source="needle",
    )
    colony = colony_for_case(case)
    semantic_started = time.perf_counter_ns()
    issues = validate_decision(decision, colony)
    row["semantic_validation_ms"] = _ms(semantic_started)
    policy_started = time.perf_counter_ns()
    policy_ok = True
    constraints = _constraints(case)
    for proposal in proposals:
        verdict = validate_proposal(
            OperationalProposal(tool=proposal.tool, rationale=proposal.rationale),
            constraints,
            population=int(case.get("population") or 0),
            food_days=float(case.get("food_days") or 0.0),
        )
        if not verdict.accepted:
            policy_ok = False
    row["policy_validation_ms"] = _ms(policy_started)
    row["planner_total_ms"] = _ms(started)
    selected = [item.tool for item in proposals]
    legal = set(tool_names())
    confidence = raw.get("confidence")
    raw_calls = raw.get("function_calls")
    row["function_call_count"] = len(raw_calls) if isinstance(raw_calls, list) else len(selected)
    row["calls"] = [{"name": item.tool, "arguments": item.args} for item in proposals]
    if isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
        row["confidence"] = float(confidence)
    else:
        row["confidence"] = None
    row["empty"] = not selected
    row["escalation"] = (not selected) or ("request_strategic_review" in selected)
    row["schema_valid"] = True
    row["semantic_valid"] = not issues
    row["policy_valid"] = policy_ok
    row["capability_valid"] = all(name in legal for name in selected)
    row["validation"] = _validation(row)
    return row


def _constraints(case: dict[str, Any]) -> list[HardConstraint]:
    rows: list[HardConstraint] = []
    raw = case.get("hard_constraints")
    if not isinstance(raw, list):
        return rows
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = ConstraintCode(str(item.get("code")))
        statement = str(item.get("statement") or "")
        rows.append(HardConstraint(code=code, statement=statement))
    return rows


def _validation(row: dict[str, Any]) -> dict[str, bool]:
    return {
        "schema_valid": bool(row.get("schema_valid")),
        "semantic_valid": bool(row.get("semantic_valid")),
        "policy_valid": bool(row.get("policy_valid")),
        "capability_valid": bool(row.get("capability_valid")),
    }


def _metric(raw: dict[str, Any], key: str) -> float | None:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _jsonable(value: dict[str, Any]) -> dict[str, Any]:
    parsed = json.loads(json.dumps(value, default=str))
    if not isinstance(parsed, dict):
        return {}
    return parsed


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_CSV_FIELDS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in _CSV_FIELDS})


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    lines = [json.dumps(row, ensure_ascii=False, default=str) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _ms(started_ns: int) -> float:
    return (time.perf_counter_ns() - started_ns) / 1_000_000.0


if __name__ == "__main__":
    raise SystemExit(main())
