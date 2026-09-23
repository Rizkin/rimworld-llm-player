"""Offline Needle 3 latency benchmark.

Measures CactusNeedleRuntime. Does not start RimWorld and does not call RIMAPI.
"""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.metadata
import json
import os
import platform
import random
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.latency.report import render_report, terminal_summary
from rimplayer.latency.scenarios import (
    POLICY_CONSTRAINTS,
    BenchScenario,
    build_scenarios,
    render_prompt,
    schema_chars,
)
from rimplayer.latency.stats import percentile, summarize_rows
from rimplayer.planner.needle import (
    OPERATIONAL_MAX_NEW_TOKENS,
    CactusNeedleRuntime,
    needle_turn_to_payload,
)
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.tools import SEMANTIC_TOOLS, tool_names
from rimplayer.planner.validators import validate_decision
from rimplayer.strategy.models import OperationalProposal
from rimplayer.strategy.needle_policy import validate_proposal

_NATIVE_FIELDS: tuple[str, ...] = (
    "prefill_tps",
    "decode_tps",
    "peak_ram_mb",
    "time_to_first_token_ms",
    "total_time_ms",
    "prefill_tokens",
    "decode_tokens",
    "total_tokens",
)
_NATIVE_ALIASES: dict[str, str] = {
    "ttft_ms": "time_to_first_token_ms",
    "ttft": "time_to_first_token_ms",
    "input_tokens": "input_tokens",
    "output_tokens": "decode_tokens",
    "prompt_tokens": "prefill_tokens",
    "completion_tokens": "decode_tokens",
}
_CSV_FIELDS: tuple[str, ...] = (
    "request_index",
    "category",
    "scenario_id",
    "corpus_id",
    "prompt_hash",
    "prompt_chars",
    "prompt_bytes",
    "tool_count",
    "tool_schema_chars",
    "schemas_embedded",
    "prompt_build_ms",
    "reset_ms",
    "needle_wall_ms",
    "response_parse_ms",
    "semantic_validation_ms",
    "policy_validation_ms",
    "planner_total_ms",
    "result_type",
    "function_call_count",
    "selected_tools",
    "reasoning_chars",
    "confidence",
    "empty",
    "suppressed_call_count",
    "escalated",
    "schema_valid",
    "semantic_valid",
    "policy_valid",
    "capability_valid",
    "model_error",
    "error_type",
    "input_tokens",
    "prefill_tps",
    "decode_tps",
    "peak_ram_mb",
    "time_to_first_token_ms",
    "total_time_ms",
    "prefill_tokens",
    "decode_tokens",
    "total_tokens",
    "estimated_prefill_ms_derived",
    "estimated_decode_ms_derived",
    "native_extra",
    "rss_mb",
    "above_p95",
    "above_p99",
)


def run_needle_benchmark(settings: Settings, *, requests: int, warmup: int, seed: int) -> int:
    if warmup < 0:
        raise ValueError("warmup must be >= 0")
    scenarios = build_scenarios(requests, seed)
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["NEEDLE_TELEMETRY"] = "0"
    started = datetime.now(UTC)
    environment = _environment(settings)
    weights = _weights_path(settings)
    if not weights.is_file():
        print(f"Needle weights missing: {weights}", flush=True)
        return 2
    environment["weights_path"] = str(weights)
    environment["weights_size"] = weights.stat().st_size
    environment["weights_sha256"] = _sha256(weights)
    environment["rimworld_process_running"] = _image_running("RimWorldWin64.exe")

    import_started = time.perf_counter_ns()
    importlib.import_module("needle")
    import_ms = _ms(import_started)
    create_started = time.perf_counter_ns()
    runtime = CactusNeedleRuntime(
        generation=int(settings.needle_generation),
        weights=str(weights),
    )
    agent_create_ms = _ms(create_started)
    print(
        f"Needle agent ready import_ms={import_ms:.1f} constructor_ms={agent_create_ms:.1f}",
        flush=True,
    )
    first = _measure(runtime, scenarios[0], request_index=0)
    first_inference_ms = first.get("needle_wall_ms")
    print(f"cold first complete needle_wall_ms={first_inference_ms}", flush=True)

    warm_order = list(scenarios)
    random.Random(seed + 997).shuffle(warm_order)
    for index in range(warmup):
        _measure(runtime, warm_order[index % len(warm_order)], request_index=0)
        if (index + 1) % 10 == 0 or index + 1 == warmup:
            print(f"warmup {index + 1}/{warmup}", flush=True)

    rows: list[dict[str, Any]] = []
    for index, scenario in enumerate(scenarios, start=1):
        row = _measure(runtime, scenario, request_index=index)
        if index % 25 == 0:
            row["rss_mb"] = _rss_mb()
        rows.append(row)
        if index % 25 == 0 or index == len(scenarios):
            wall = row.get("needle_wall_ms")
            print(
                f"measured {index}/{len(scenarios)} category={scenario.category} needle_wall_ms={wall}",
                flush=True,
            )

    _mark_outliers(rows)
    comparison = _adapter_comparison(runtime, scenarios, seed)
    summary = summarize_rows(rows)
    summary["warmup"] = warmup
    summary["seed"] = seed
    summary["concurrency"] = 1
    summary["max_new_tokens"] = OPERATIONAL_MAX_NEW_TOKENS
    summary["agent_tool_count"] = len(SEMANTIC_TOOLS)
    summary["cold_initialization_ms"] = import_ms + agent_create_ms
    summary["import_ms"] = import_ms
    summary["agent_create_ms"] = agent_create_ms
    summary["weights_load_ms"] = agent_create_ms
    summary["first_inference_ms"] = first_inference_ms
    summary["first_planner_total_ms"] = first.get("planner_total_ms")
    summary["adapter_comparison"] = comparison
    summary["environment"] = environment
    summary["tool_names"] = tool_names()

    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    out_dir = settings.artifacts_dir / "latency" / "needle3" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    config = {
        "requests": requests,
        "warmup": warmup,
        "seed": seed,
        "concurrency": 1,
        "max_new_tokens": OPERATIONAL_MAX_NEW_TOKENS,
        "categories": ["SIMPLE", "NORMAL_RIMWORLD", "LARGE_RIMWORLD", "TOOL_STRESS", "CORPUS_REALISTIC"],
        "runtime": "CactusNeedleRuntime",
        "weights": str(weights),
        "started_utc": started.isoformat(),
        "tool_stress_embeds_production_schemas": True,
    }
    _write_json(out_dir / "config.json", config)
    _write_csv(out_dir / "raw.csv", rows)
    _write_json(out_dir / "summary.json", _round(summary))
    report = render_report(summary)
    (out_dir / "REPORT.md").write_text(report, encoding="utf-8")
    _write_chart_csvs(out_dir, rows, summary)
    pointer = {
        "path": str(out_dir),
        "started_utc": started.isoformat(),
        "requests": requests,
        "seed": seed,
    }
    latest = settings.artifacts_dir / "latency" / "needle3" / "latest.json"
    latest.parent.mkdir(parents=True, exist_ok=True)
    _write_json(latest, pointer)
    print(terminal_summary(summary), flush=True)
    print(f"wrote {out_dir}", flush=True)
    return 0 if len(rows) == requests else 1


def _measure(runtime: CactusNeedleRuntime, scenario: BenchScenario, *, request_index: int) -> dict[str, Any]:
    row: dict[str, Any] = {
        "request_index": request_index,
        "category": scenario.category,
        "scenario_id": scenario.scenario_id,
        "corpus_id": scenario.corpus_id,
        "schemas_embedded": scenario.schemas_embedded,
        "tool_count": len(scenario.tools),
        "tool_schema_chars": schema_chars(scenario.tools),
        "model_error": False,
        "error_type": "",
        "input_tokens": None,
        "rss_mb": None,
        "above_p95": False,
        "above_p99": False,
    }
    for name in _NATIVE_FIELDS:
        row[name] = None
    started = time.perf_counter_ns()
    prompt = render_prompt(scenario)
    row["prompt_build_ms"] = _ms(started)
    row["prompt_chars"] = len(prompt)
    row["prompt_bytes"] = len(prompt.encode("utf-8"))
    row["prompt_hash"] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    try:
        reset_started = time.perf_counter_ns()
        runtime.reset_context()
        row["reset_ms"] = _ms(reset_started)
        wall_started = time.perf_counter_ns()
        raw = runtime.complete_raw(prompt, OPERATIONAL_MAX_NEW_TOKENS)
        row["needle_wall_ms"] = _ms(wall_started)
    except Exception as exc:
        row["model_error"] = True
        row["error_type"] = type(exc).__name__
        row["planner_total_ms"] = _ms(started)
        row["empty"] = True
        row["escalated"] = True
        row["schema_valid"] = False
        row["semantic_valid"] = False
        row["policy_valid"] = False
        row["capability_valid"] = False
        return row
    _fill_native(row, raw)
    parse_started = time.perf_counter_ns()
    payload = needle_turn_to_payload(raw)
    row["response_parse_ms"] = _ms(parse_started)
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
    semantic_started = time.perf_counter_ns()
    issues = validate_decision(decision, scenario.colony)
    row["semantic_validation_ms"] = _ms(semantic_started)
    policy_started = time.perf_counter_ns()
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
    row["policy_validation_ms"] = _ms(policy_started)
    row["planner_total_ms"] = _ms(started)
    calls = raw.get("function_calls")
    suppressed = raw.get("suppressed_calls")
    legal = set(tool_names())
    selected = [item.tool for item in proposals]
    reasoning = raw.get("reasoning")
    row["result_type"] = str(raw.get("type") or "")
    row["function_call_count"] = len(calls) if isinstance(calls, list) else 0
    row["selected_tools"] = ";".join(selected)
    row["reasoning_chars"] = len(reasoning) if isinstance(reasoning, str) else 0
    row["confidence"] = raw.get("confidence") if isinstance(raw.get("confidence"), (int, float)) else None
    row["empty"] = not selected
    row["suppressed_call_count"] = len(suppressed) if isinstance(suppressed, list) else 0
    row["escalated"] = (not selected) or ("request_strategic_review" in selected)
    row["schema_valid"] = True
    row["semantic_valid"] = not issues
    row["policy_valid"] = policy_ok
    row["capability_valid"] = all(name in legal for name in selected)
    row["estimated_prefill_ms_derived"] = _derived_ms(row.get("prefill_tokens"), row.get("prefill_tps"))
    row["estimated_decode_ms_derived"] = _derived_ms(row.get("decode_tokens"), row.get("decode_tps"))
    return row


def _adapter_comparison(
    runtime: CactusNeedleRuntime,
    scenarios: list[BenchScenario],
    seed: int,
) -> dict[str, Any]:
    rng = random.Random(seed + 17)
    picked: list[BenchScenario] = []
    for category in ("SIMPLE", "NORMAL_RIMWORLD", "LARGE_RIMWORLD", "TOOL_STRESS", "CORPUS_REALISTIC"):
        group = [item for item in scenarios if item.category == category]
        rng.shuffle(group)
        picked.extend(group[: min(10, len(group))])
    raw_walls: list[float] = []
    adapter_walls: list[float] = []
    adapter_totals: list[float] = []
    overheads: list[float] = []
    for scenario in picked:
        prompt = render_prompt(scenario)
        try:
            runtime.reset_context()
            wall_started = time.perf_counter_ns()
            runtime.complete_raw(prompt, OPERATIONAL_MAX_NEW_TOKENS)
            raw_walls.append(_ms(wall_started))
        except Exception:
            pass
        adapter = _measure(runtime, scenario, request_index=0)
        wall = adapter.get("needle_wall_ms")
        total = adapter.get("planner_total_ms")
        if isinstance(wall, float) and isinstance(total, float):
            adapter_walls.append(wall)
            adapter_totals.append(total)
            overheads.append(total - wall)
    wall_median = percentile(adapter_walls, 50)
    overhead_median = percentile(overheads, 50)
    percent = None
    if wall_median and overhead_median is not None and wall_median > 0:
        percent = 100.0 * overhead_median / wall_median
    return {
        "n": len(picked),
        "raw_median_ms": percentile(raw_walls, 50),
        "adapter_wall_median_ms": wall_median,
        "adapter_total_median_ms": percentile(adapter_totals, 50),
        "overhead_median_ms": overhead_median,
        "overhead_percent": percent,
    }


def _fill_native(row: dict[str, Any], raw: dict[str, Any]) -> None:
    extra: dict[str, float] = {}
    for key, value in raw.items():
        if key in {"reasoning", "function_calls", "suppressed_calls", "content", "text", "tools"}:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            continue
        alias = _NATIVE_ALIASES.get(key)
        if key in _NATIVE_FIELDS and isinstance(value, (int, float)) and not isinstance(value, bool):
            row[key] = value
        elif alias == "input_tokens" and isinstance(value, (int, float)) and not isinstance(value, bool):
            row["input_tokens"] = value
        elif alias in _NATIVE_FIELDS and row.get(alias) is None and isinstance(value, (int, float)):
            if not isinstance(value, bool):
                row[alias] = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and _metric_name(key):
            extra[key] = float(value)
    row["native_extra"] = json.dumps(extra, separators=(",", ":"))


def _metric_name(key: str) -> bool:
    lowered = key.lower()
    return any(token in lowered for token in ("tps", "token", "time", "latency", "ram", "ttft"))


def _mark_outliers(rows: list[dict[str, Any]]) -> None:
    walls = [
        float(row["needle_wall_ms"])
        for row in rows
        if not row.get("model_error") and isinstance(row.get("needle_wall_ms"), float)
    ]
    p95 = percentile(walls, 95)
    p99 = percentile(walls, 99)
    for row in rows:
        wall = row.get("needle_wall_ms")
        if not isinstance(wall, float):
            continue
        row["above_p95"] = p95 is not None and wall > p95
        row["above_p99"] = p99 is not None and wall > p99


def _derived_ms(tokens: object, tps: object) -> float | None:
    if isinstance(tokens, bool) or isinstance(tps, bool):
        return None
    if not isinstance(tokens, (int, float)) or not isinstance(tps, (int, float)):
        return None
    if float(tps) <= 0 or float(tokens) <= 0:
        return None
    return float(tokens) / float(tps) * 1000.0


def _weights_path(settings: Settings) -> Path:
    raw = str(settings.needle_weights or "")
    if raw:
        return Path(raw)
    return settings.runtime_dir / "models" / "needle3.cact"


def _environment(settings: Settings) -> dict[str, Any]:
    version = ""
    try:
        version = importlib.metadata.version("cactus-needle")
    except importlib.metadata.PackageNotFoundError:
        version = ""
    ram = _ram()
    freq = None
    physical = None
    try:
        import psutil  # type: ignore[import-untyped]

        physical = psutil.cpu_count(logical=False)
        cpu_freq = psutil.cpu_freq()
        if cpu_freq is not None:
            freq = cpu_freq.current
    except ImportError:
        physical = None
    return {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "os": platform.platform(),
        "python": sys.version,
        "cactus_needle": version,
        "needle_generation": int(settings.needle_generation),
        "cpu_model": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "physical_cpus": physical,
        "cpu_frequency_mhz": freq,
        "ram_total_mb": ram[0],
        "ram_available_mb": ram[1],
        "process_architecture": platform.architecture()[0],
        "psutil": _psutil_present(),
    }


def _ram() -> tuple[float | None, float | None]:
    if sys.platform != "win32":
        return None, None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None, None
    megabyte = 1024.0 * 1024.0
    return status.ullTotalPhys / megabyte, status.ullAvailPhys / megabyte


def _rss_mb() -> float | None:
    try:
        import psutil
    except ImportError:
        return None
    return float(psutil.Process().memory_info().rss) / (1024.0 * 1024.0)


def _psutil_present() -> bool:
    try:
        import psutil  # noqa: F401
    except ImportError:
        return False
    return True


def _image_running(image: str) -> bool:
    try:
        output = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {image}", "/NH"],
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return image.lower() in output.lower()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_chart_csvs(out_dir: Path, rows: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    with (out_dir / "latency_by_request.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["request_index", "category", "needle_wall_ms", "planner_total_ms", "prompt_chars"],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in writer.fieldnames})
    with (out_dir / "latency_by_input_size.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["bucket", "n", "mean", "median", "p95"])
        writer.writeheader()
        for row in summary.get("input_size_buckets") or []:
            writer.writerow(row)
    with (out_dir / "latency_by_category.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["category", "n", "mean", "median", "p95"])
        writer.writeheader()
        for row in summary.get("categories") or []:
            wall = (row.get("successful") or {}).get("needle_wall_ms") or {}
            writer.writerow(
                {
                    "category": row.get("category"),
                    "n": wall.get("n"),
                    "mean": wall.get("mean"),
                    "median": wall.get("median"),
                    "p95": wall.get("p95"),
                }
            )


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_CSV_FIELDS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in _CSV_FIELDS})


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _round(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {key: _round(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round(item) for item in value]
    return value


def _ms(started_ns: int) -> float:
    return (time.perf_counter_ns() - started_ns) / 1_000_000.0
