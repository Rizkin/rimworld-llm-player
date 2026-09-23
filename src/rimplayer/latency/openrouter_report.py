"""OpenRouter Commander latency report, including the Needle comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_NEEDLE = {
    "overall_median": 2341.9,
    "overall_p95": 5424.9,
    "SIMPLE_COMMANDER": {"median": 933.7, "p95": 2058.6, "needle_category": "SIMPLE"},
    "NORMAL_EPOCH_DOSSIER": {"median": 1913.2, "p95": 4053.7, "needle_category": "NORMAL_RIMWORLD"},
    "LARGE_EPOCH_DOSSIER": {"median": 3845.8, "p95": 6462.2, "needle_category": "LARGE_RIMWORLD"},
}


def render_openrouter_report(summary: dict[str, Any], artifacts_dir: Path) -> str:
    needle = _load_needle(artifacts_dir)
    lines = [
        "OPENROUTER COMMANDER LATENCY BENCHMARK",
        "",
        f"Measured requests: {summary.get('measured_requests')}",
        f"Planned requests: {summary.get('planned_requests')}",
        f"Warmup requests: {summary.get('warmup')}",
        f"Model: {summary.get('model')}",
        f"Reasoning effort: {summary.get('reasoning_effort')}",
        f"Production timeout seconds: {summary.get('timeout_seconds')}",
        f"Stopped: {summary.get('stopped')}",
        "",
        "Commander review delay is total time, tail latency, reliability, and cost while the colony is paused.",
        "Needle's number is time until a validated operational decision. Streaming TTFT is a separate clock.",
        "",
        "Non-streaming client_total_ms:",
        "",
        _mode_block(summary, "non_streaming", "client_total_ms"),
        "",
        "Streaming TTFT (first generated content):",
        "",
        _mode_block(summary, "streaming", "ttft_ms"),
        "",
        "Streaming stream_generation_ms:",
        "",
        _mode_block(summary, "streaming", "stream_generation_ms"),
        "",
        "Streaming client_total_ms:",
        "",
        _mode_block(summary, "streaming", "client_total_ms"),
        "",
        "Client-observed output tokens per second (streaming, separate from provider throughput):",
        "",
        _mode_block(summary, "streaming", "output_tps", unit=" tok/s"),
        "",
        "Comparison with the completed Needle 3 run:",
        "",
        (
            f"Needle overall median {_num(needle['overall_median'])} ms, "
            f"P95 {_num(needle['overall_p95'])} ms."
        ),
        "Needle total completion is not the same metric as OpenRouter time-to-first-token.",
        "",
        _comparison_table(summary, needle),
        "",
        "By Commander class:",
        "",
        _class_table(summary),
        "",
        _class_details(summary),
        "",
        "Providers:",
        "",
        _provider_table(summary.get("providers") or []),
        "",
        "Errors:",
        "",
        _error_block(summary),
        "",
        "Cache:",
        "",
        _cache_block(summary.get("cache") or {}),
        "",
        "Cost:",
        "",
        _cost_block(summary.get("cost") or {}),
        "",
        "Input size:",
        "",
        _size_table(summary.get("input_size_buckets") or []),
        "",
        "Output size:",
        "",
        _output_table(summary.get("output_buckets") or []),
        "",
        "Correlations:",
        "",
        _corr_table(summary.get("correlations") or {}),
        "",
    ]
    return "\n".join(lines)


def terminal_openrouter(summary: dict[str, Any]) -> str:
    streaming = ((summary.get("successful") or {}).get("streaming") or {})
    non_streaming = ((summary.get("successful") or {}).get("non_streaming") or {})
    total = non_streaming.get("client_total_ms") or {}
    ttft = streaming.get("ttft_ms") or {}
    stream_total = streaming.get("client_total_ms") or {}
    cost = summary.get("cost") or {}
    return "\n".join(
        [
            "OPENROUTER COMMANDER LATENCY",
            (
                f"Measured {summary.get('measured_requests')}/{summary.get('planned_requests')} "
                f"warmup {summary.get('warmup')} errors {summary.get('errors')} "
                f"timeouts {summary.get('timeouts')}"
            ),
            (
                f"Non-streaming total median {_num(total.get('median'))} ms "
                f"P95 {_num(total.get('p95'))} ms"
            ),
            (
                f"Streaming TTFT median {_num(ttft.get('median'))} ms "
                f"P95 {_num(ttft.get('p95'))} ms"
            ),
            (
                f"Streaming total median {_num(stream_total.get('median'))} ms "
                f"P95 {_num(stream_total.get('p95'))} ms"
            ),
            (
                f"Schema-valid {_num(summary.get('schema_valid_rate'))} percent  "
                f"mean cost usd {_usd(cost.get('mean_usd'))}"
            ),
        ]
    )


def _load_needle(artifacts_dir: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = {
        "overall_median": _NEEDLE["overall_median"],
        "overall_p95": _NEEDLE["overall_p95"],
    }
    for key, spec in _NEEDLE.items():
        if isinstance(spec, dict):
            loaded[key] = dict(spec)
    pointer = artifacts_dir / "latency" / "needle3" / "latest.json"
    if not pointer.is_file():
        return loaded
    try:
        latest = json.loads(pointer.read_text(encoding="utf-8"))
        summary_path = Path(str(latest.get("path") or "")) / "summary.json"
        if not summary_path.is_file():
            return loaded
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return loaded
    wall = ((summary.get("successful") or {}).get("needle_wall_ms") or {})
    if isinstance(wall.get("median"), (int, float)):
        loaded["overall_median"] = float(wall["median"])
    if isinstance(wall.get("p95"), (int, float)):
        loaded["overall_p95"] = float(wall["p95"])
    for row in summary.get("categories") or []:
        name = str(row.get("category") or "")
        stats = ((row.get("successful") or {}).get("needle_wall_ms") or {})
        for _key, spec in loaded.items():
            if not isinstance(spec, dict):
                continue
            if spec.get("needle_category") == name and isinstance(stats.get("median"), (int, float)):
                spec["median"] = float(stats["median"])
                if isinstance(stats.get("p95"), (int, float)):
                    spec["p95"] = float(stats["p95"])
    return loaded


def _comparison_table(summary: dict[str, Any], needle: dict[str, Any]) -> str:
    lines = [
        "| Workload | Needle total median | Needle P95 | OpenRouter TTFT median | "
        "OpenRouter total median | OpenRouter total P95 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    classes = summary.get("categories") or []
    by_name = {str(row.get("category")): row for row in classes}
    for name in ("SIMPLE_COMMANDER", "NORMAL_EPOCH_DOSSIER", "LARGE_EPOCH_DOSSIER"):
        spec = needle.get(name) or {}
        row = by_name.get(name) or {}
        streaming = row.get("streaming") or {}
        non_streaming = row.get("non_streaming") or {}
        ttft = (streaming.get("ttft_ms") or {}).get("median")
        total_median = (non_streaming.get("client_total_ms") or {}).get("median")
        total_p95 = (non_streaming.get("client_total_ms") or {}).get("p95")
        lines.append(
            "| "
            + " | ".join(
                [
                    name,
                    _num(spec.get("median")) if isinstance(spec, dict) else "null",
                    _num(spec.get("p95")) if isinstance(spec, dict) else "null",
                    _num(ttft),
                    _num(total_median),
                    _num(total_p95),
                ]
            )
            + " |"
        )
    cost = summary.get("cost") or {}
    lines.extend(
        [
            "",
            f"Error count: {summary.get('errors')}",
            f"Schema-valid rate: {_num(summary.get('schema_valid_rate'))} percent",
            f"Average cost per priced call: {_usd(cost.get('mean_usd'))} usd",
        ]
    )
    return "\n".join(lines)


def _mode_block(summary: dict[str, Any], mode: str, field: str, *, unit: str = " ms") -> str:
    successful = (((summary.get("successful") or {}).get(mode) or {}).get(field) or {})
    attempted = (((summary.get("all_attempt") or {}).get(mode) or {}).get(field) or {})
    return "\n".join(
        [
            "Successful-only:",
            _describe(successful, unit=unit),
            "",
            "All attempts:",
            _describe(attempted, unit=unit),
        ]
    )


def _describe(block: dict[str, Any], *, unit: str = " ms") -> str:
    rows = [("N", block.get("n"), "")]
    rows.extend(
        (label, block.get(key), unit)
        for label, key in (
            ("Mean", "mean"),
            ("Median", "median"),
            ("Trimmed mean 5%", "trimmed_mean_5pct"),
            ("Min", "min"),
            ("Max", "max"),
            ("Stddev", "standard_deviation"),
            ("P50", "p50"),
            ("P75", "p75"),
            ("P90", "p90"),
            ("P95", "p95"),
            ("P99", "p99"),
        )
    )
    return "\n".join(f"{label:<18}{_num(value)}{suffix}" for label, value, suffix in rows)


def _class_details(summary: dict[str, Any]) -> str:
    blocks: list[str] = []
    for row in summary.get("categories") or []:
        streaming = row.get("streaming") or {}
        non_streaming = row.get("non_streaming") or {}
        blocks.append(
            "\n".join(
                [
                    f"{row.get('category')} attempts {row.get('n')} successful {row.get('successful_n')}",
                    "Non-streaming client_total_ms:",
                    _describe(non_streaming.get("client_total_ms") or {}),
                    "Streaming ttft_ms:",
                    _describe(streaming.get("ttft_ms") or {}),
                    "Streaming stream_generation_ms:",
                    _describe(streaming.get("stream_generation_ms") or {}),
                    "Streaming client_total_ms:",
                    _describe(streaming.get("client_total_ms") or {}),
                ]
            )
        )
    return "\n\n".join(blocks)


def _class_table(summary: dict[str, Any]) -> str:
    lines = [
        "category | n | TTFT median | stream total | nonstream total | nonstream P95 | schema %",
        "--- | --- | --- | --- | --- | --- | ---",
    ]
    for row in summary.get("categories") or []:
        streaming = row.get("streaming") or {}
        non_streaming = row.get("non_streaming") or {}
        lines.append(
            " | ".join(
                [
                    str(row.get("category")),
                    str(row.get("n")),
                    _num((streaming.get("ttft_ms") or {}).get("median")),
                    _num((streaming.get("client_total_ms") or {}).get("median")),
                    _num((non_streaming.get("client_total_ms") or {}).get("median")),
                    _num((non_streaming.get("client_total_ms") or {}).get("p95")),
                    _num(row.get("schema_valid_rate")),
                ]
            )
        )
    return "\n".join(lines)


def _provider_table(rows: list[dict[str, Any]]) -> str:
    lines = [
        "provider | n | median TTFT | P95 TTFT | median total | P95 total | error %",
        "--- | --- | --- | --- | --- | --- | ---",
    ]
    for row in rows:
        lines.append(
            " | ".join(
                [
                    str(row.get("provider")),
                    str(row.get("n")),
                    _num(row.get("median_ttft_ms")),
                    _num(row.get("p95_ttft_ms")),
                    _num(row.get("median_total_ms")),
                    _num(row.get("p95_total_ms")),
                    _num(row.get("error_rate")),
                ]
            )
        )
    return "\n".join(lines)


def _size_table(rows: list[dict[str, Any]]) -> str:
    lines = ["bucket | n | median total ms | median TTFT ms", "--- | --- | --- | ---"]
    for row in rows:
        if not row.get("n"):
            continue
        lines.append(
            f"{row.get('bucket')} | {row.get('n')} | {_num(row.get('median_total_ms'))} | "
            f"{_num(row.get('median_ttft_ms'))}"
        )
    return "\n".join(lines)


def _output_table(rows: list[dict[str, Any]]) -> str:
    lines = ["completion tokens | n | median total ms | median generation ms", "--- | --- | --- | ---"]
    for row in rows:
        if not row.get("n"):
            continue
        lines.append(
            f"{row.get('bucket')} | {row.get('n')} | {_num(row.get('median_total_ms'))} | "
            f"{_num(row.get('median_generation_ms'))}"
        )
    return "\n".join(lines)


def _corr_table(rows: dict[str, Any]) -> str:
    lines = ["pair | pearson r", "--- | ---"]
    for key, value in rows.items():
        lines.append(f"{key} | {_num(value)}")
    return "\n".join(lines)


def _error_block(summary: dict[str, Any]) -> str:
    counts = summary.get("error_counts") or {}
    return "\n".join(f"{key}: {value}" for key, value in counts.items())


def _cache_block(cache: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"calls with cached_tokens field: {cache.get('calls_with_cache_field')}",
            f"cache hits: {cache.get('cache_hits')}",
            f"median cached tokens on hits: {_num(cache.get('median_cached_tokens'))}",
        ]
    )


def _cost_block(cost: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"priced calls: {cost.get('calls_with_cost')}",
            f"total usd: {_usd(cost.get('total_usd'))}",
            f"mean usd: {_usd(cost.get('mean_usd'))}",
        ]
    )


def _stat(label: str, value: object) -> str:
    return f"{label:<16}{_num(value)} ms"


def _num(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "null"
    return f"{float(value):.1f}"


def _usd(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "null"
    return f"{float(value):.6f}"
