"""Offline Needle production-optimization benchmark.

100 NORMAL_RIMWORLD cases with 16L + compact context + 128 tokens.
Does not start RimWorld and does not call RIMAPI or OpenRouter.
"""

from __future__ import annotations

import csv
import importlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.latency.scenarios import POLICY_CONSTRAINTS, BenchScenario, build_scenarios
from rimplayer.latency.stats import percentile
from rimplayer.planner.needle import (
    PRODUCTION_MAX_NEW_TOKENS,
    CactusNeedleRuntime,
    needle_turn_to_payload,
    production_weights_path,
)
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.tools import SEMANTIC_TOOLS, tool_names
from rimplayer.planner.validators import validate_decision
from rimplayer.strategy.models import OperationalProposal
from rimplayer.strategy.needle_context import (
    MAX_NEEDLE_CONTEXT_CHARS,
    NeedleContextBuilder,
    request_from_observation,
)
from rimplayer.strategy.needle_policy import validate_proposal
from rimplayer.strategy.needle_runtime import REAL_LOCAL_AI_16L, runtime_status_label
from rimplayer.strategy.tool_index import ensure_tool_index


def run_needle_optimization_benchmark(
    settings: Settings,
    *,
    cases: int = 100,
    warmup: int = 20,
    seed: int = 42,
) -> int:
    if cases <= 0:
        raise ValueError("cases must be > 0")
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["NEEDLE_TELEMETRY"] = "0"
    started = datetime.now(UTC)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    out_dir = settings.artifacts_dir / "needle" / "optimization" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    weights = production_weights_path(settings)
    if weights is None or not weights.is_file():
        print(f"Needle 16L weights missing under {settings.needle_model_path}", flush=True)
        return 2
    importlib.import_module("needle")
    tool_index = Path(settings.needle_tool_index_path)
    if not tool_index.is_absolute():
        tool_index = Path.cwd() / tool_index
    schemas = [_schema(tool) for tool in SEMANTIC_TOOLS]
    ensure_tool_index(tool_index, schemas)
    runtime = CactusNeedleRuntime(
        generation=int(settings.needle_generation),
        weights=str(weights),
        max_new_tokens=int(settings.needle_max_new_tokens),
        context_max_chars=int(settings.needle_context_max_chars),
        tool_index_path=str(tool_index),
    )
    label = runtime_status_label(runtime)
    print(f"optimization runtime={label} layers={runtime.loaded_layers} weights={weights}", flush=True)

    pool = build_scenarios(max(cases * 5, 5), seed)
    normal = [item for item in pool if item.category == "NORMAL_RIMWORLD"]
    if len(normal) < cases:
        print(f"need {cases} NORMAL_RIMWORLD scenarios, got {len(normal)}", flush=True)
        return 2
    scenarios = normal[:cases]
    builder = NeedleContextBuilder()

    for index in range(warmup):
        _measure(runtime, scenarios[index % len(scenarios)], builder)
        if (index + 1) % 10 == 0 or index + 1 == warmup:
            print(f"warmup {index + 1}/{warmup}", flush=True)

    rows: list[dict[str, Any]] = []
    quality: list[dict[str, Any]] = []
    reduction: list[dict[str, Any]] = []
    for index, scenario in enumerate(scenarios, start=1):
        row = _measure(runtime, scenario, builder)
        rows.append(row)
        old_chars = _legacy_observation_chars(scenario)
        new_chars = int(row["context_chars"])
        reduction.append(
            {
                "scenario_id": scenario.scenario_id,
                "old_chars": old_chars,
                "new_chars": new_chars,
                "reduction_pct": round(100.0 * (1.0 - (new_chars / old_chars)), 2) if old_chars else 0.0,
            }
        )
        if len(quality) < 12:
            quality.append(
                {
                    "scenario_id": scenario.scenario_id,
                    "compact_input": row.get("prompt_preview", ""),
                    "selected_tool": row.get("selected_tool"),
                    "confidence": row.get("confidence"),
                    "latency_ms": row.get("needle_wall_ms"),
                    "context_chars": new_chars,
                    "validation": {
                        "schema_valid": row.get("schema_valid"),
                        "semantic_valid": row.get("semantic_valid"),
                        "policy_valid": row.get("policy_valid"),
                        "empty": row.get("empty"),
                    },
                }
            )
        if index % 25 == 0 or index == len(scenarios):
            print(
                f"measured {index}/{len(scenarios)} wall_ms={row.get('needle_wall_ms')} chars={new_chars}",
                flush=True,
            )

    walls = [float(row["needle_wall_ms"]) for row in rows if row.get("needle_wall_ms") is not None]
    context_chars_max = max((int(row["context_chars"]) for row in rows), default=0)
    schema_valid_rate = _rate(rows, "schema_valid")
    schemas_in_prompt = any(bool(row.get("schemas_in_prompt")) for row in rows)
    max_new_tokens = int(settings.needle_max_new_tokens)
    summary = {
        "cases": len(rows),
        "category": "NORMAL_RIMWORLD",
        "runtime_status": label,
        "layers": runtime.loaded_layers,
        "generation": settings.needle_generation,
        "max_new_tokens": max_new_tokens,
        "context_max_chars": settings.needle_context_max_chars,
        "weights_path": str(weights),
        "weights_sha256": runtime.weights_sha256,
        "median_ms": percentile(walls, 50) if walls else None,
        "p95_ms": percentile(walls, 95) if walls else None,
        "prior_20l_median_ms": 1913.2,
        "prior_20l_p95_ms": 4053.7,
        "schema_valid_rate": schema_valid_rate,
        "semantic_valid_rate": _rate(rows, "semantic_valid"),
        "policy_valid_rate": _rate(rows, "policy_valid"),
        "context_chars_max": context_chars_max,
        "context_chars_median": percentile([float(row["context_chars"]) for row in rows], 50),
        "mean_reduction_pct": (
            sum(float(item["reduction_pct"]) for item in reduction) / len(reduction) if reduction else 0.0
        ),
        "schemas_in_prompt": schemas_in_prompt,
        "tool_index_path": str(tool_index),
        "tool_names": tool_names(),
        "lora_status": "DEFERRED",
        "archive_20l_preserved": (Path(settings.runtime_dir) / "models" / "needle3.cact").is_file(),
    }
    config = {
        "cases": cases,
        "warmup": warmup,
        "seed": seed,
        "needle_model_path": settings.needle_model_path,
        "needle_layers": settings.needle_layers,
        "needle_context_max_chars": settings.needle_context_max_chars,
        "needle_context_target_chars": settings.needle_context_target_chars,
        "needle_max_new_tokens": settings.needle_max_new_tokens,
        "needle_tool_index_path": settings.needle_tool_index_path,
        "runtime_status": label,
        "started_utc": started.isoformat(),
        "lora": "DEFERRED",
    }
    _write_json(out_dir / "config.json", config)
    _write_json(out_dir / "latency_summary.json", summary)
    _write_csv(out_dir / "context_reduction.csv", reduction)
    _write_json(out_dir / "raw.json", rows)
    (out_dir / "QUALITY_SAMPLE.md").write_text(_quality_md(quality, summary), encoding="utf-8")
    print(
        f"optimization median={summary['median_ms']} p95={summary['p95_ms']} "
        f"prior_20l median=1913.2 p95=4053.7 wrote={out_dir}",
        flush=True,
    )
    context_max = context_chars_max
    schema_rate = schema_valid_rate
    max_tokens = max_new_tokens
    ok = (
        label == REAL_LOCAL_AI_16L
        and context_max <= MAX_NEEDLE_CONTEXT_CHARS
        and schema_rate == 1.0
        and not schemas_in_prompt
        and max_tokens <= PRODUCTION_MAX_NEW_TOKENS
    )
    return 0 if ok else 1


def _schema(tool: Any) -> dict[str, Any]:
    params = tool.parameters or {}
    if "properties" in params:
        properties = params.get("properties")
        required = params.get("required") or []
    else:
        properties = params
        required = [key for key, value in params.items() if isinstance(value, dict)]
    return {
        "name": tool.name,
        "description": tool.description,
        "parameters": {
            "type": "object",
            "properties": properties if isinstance(properties, dict) else {},
            "required": list(required) if isinstance(required, list) else [],
        },
    }


def _measure(
    runtime: CactusNeedleRuntime,
    scenario: BenchScenario,
    builder: NeedleContextBuilder,
) -> dict[str, Any]:
    built = builder.build(request_from_observation(scenario.observation))
    prompt = built.text
    row: dict[str, Any] = {
        "scenario_id": scenario.scenario_id,
        "domain": built.domain.value,
        "context_chars": built.context_chars,
        "context_bytes": built.context_bytes,
        "oversize": built.oversize,
        "schemas_in_prompt": "Schemas:" in prompt or '"parameters"' in prompt,
        "prompt_preview": prompt[:500],
        "hard_constraints_present": all(
            item in prompt for item in scenario.observation.hard_constraints if item.strip()
        )
        if scenario.observation.hard_constraints
        else True,
        "model_error": False,
        "empty": True,
        "selected_tool": None,
        "confidence": None,
        "schema_valid": True,
        "semantic_valid": True,
        "policy_valid": True,
        "needle_wall_ms": None,
    }
    if built.oversize or not built.call_needle:
        row["model_error"] = True
        row["error_type"] = "NEEDLE_CONTEXT_OVERSIZE"
        return row
    try:
        runtime.reset_context()
        wall_started = time.perf_counter()
        raw = runtime.complete_raw(prompt, runtime.max_new_tokens)
        row["needle_wall_ms"] = round((time.perf_counter() - wall_started) * 1000, 3)
        payload = needle_turn_to_payload(raw)
        proposals = [
            SemanticProposal(
                tool=str(item["tool"]),
                args=dict(item.get("args") or {}),
                rationale=str(item.get("rationale") or ""),
            )
            for item in payload.get("tools") or []
            if isinstance(item, dict) and item.get("tool")
        ]
        decision = PlannerDecision(
            proposals=proposals,
            confidence=payload.get("confidence") if isinstance(payload.get("confidence"), (int, float)) else None,
            escalate=bool(payload.get("escalate")),
            source="needle",
        )
        issues = validate_decision(decision, scenario.colony)
        row["empty"] = not proposals
        row["selected_tool"] = proposals[0].tool if proposals else None
        row["confidence"] = decision.confidence
        if proposals:
            row["schema_valid"] = not any("illegal_tool:" in item for item in issues)
            row["semantic_valid"] = len(issues) == 0
            policy_ok = True
            for proposal in proposals:
                verdict = validate_proposal(
                    OperationalProposal(tool=proposal.tool, rationale=proposal.rationale),
                    list(POLICY_CONSTRAINTS),
                    population=scenario.observation.population,
                    food_days=scenario.observation.food_days,
                )
                if not verdict.accepted:
                    policy_ok = False
            row["policy_valid"] = policy_ok
    except Exception as exc:
        row["model_error"] = True
        row["error_type"] = type(exc).__name__
        row["error"] = str(exc)
        row["schema_valid"] = False
        row["semantic_valid"] = False
        row["policy_valid"] = False
    return row


def _legacy_observation_chars(scenario: BenchScenario) -> int:
    return len(scenario.observation.model_dump_json())


def _rate(rows: list[dict[str, Any]], key: str) -> float:
    if not rows:
        return 0.0
    return sum(1 for row in rows if row.get(key)) / len(rows)


def _quality_md(samples: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = [
        "# Needle optimization quality sample",
        "",
        f"- runtime: `{summary.get('runtime_status')}` layers={summary.get('layers')}",
        f"- median_ms: {summary.get('median_ms')} (prior 20L {summary.get('prior_20l_median_ms')})",
        f"- p95_ms: {summary.get('p95_ms')} (prior 20L {summary.get('prior_20l_p95_ms')})",
        f"- schema_valid_rate: {summary.get('schema_valid_rate')}",
        f"- mean_context_reduction_pct: {summary.get('mean_reduction_pct')}",
        f"- LoRA: {summary.get('lora_status')}",
        "",
    ]
    for index, sample in enumerate(samples, start=1):
        lines.extend(
            [
                f"## {index}. {sample.get('scenario_id')}",
                "",
                "### Compact input",
                "```",
                str(sample.get("compact_input") or ""),
                "```",
                "",
                f"- selected_tool: `{sample.get('selected_tool')}`",
                f"- confidence: {sample.get('confidence')}",
                f"- latency_ms: {sample.get('latency_ms')}",
                f"- context_chars: {sample.get('context_chars')}",
                f"- validation: {json.dumps(sample.get('validation') or {})}",
                "",
            ]
        )
    return "\n".join(lines)


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("scenario_id,old_chars,new_chars,reduction_pct\n", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
