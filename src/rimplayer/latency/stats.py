"""Percentiles, buckets, and summary aggregation for latency rows.

Pure functions. No Needle process and no RIMAPI.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

LATENCY_BUCKETS: tuple[tuple[float, float, str], ...] = (
    (0.0, 250.0, "<=250 ms"),
    (250.0, 500.0, "250-500 ms"),
    (500.0, 750.0, "500-750 ms"),
    (750.0, 1000.0, "750-1000 ms"),
    (1000.0, 2000.0, "1-2 sec"),
    (2000.0, 5000.0, "2-5 sec"),
    (5000.0, math.inf, ">5 sec"),
)

SIZE_BUCKETS: tuple[tuple[float, float, str], ...] = (
    (0.0, 2000.0, "<2K chars"),
    (2000.0, 5000.0, "2-5K"),
    (5000.0, 10000.0, "5-10K"),
    (10000.0, 20000.0, "10-20K"),
    (20000.0, math.inf, ">20K"),
)

TIMING_FIELDS: tuple[str, ...] = (
    "needle_wall_ms",
    "planner_total_ms",
    "prompt_build_ms",
    "response_parse_ms",
    "semantic_validation_ms",
    "policy_validation_ms",
    "reset_ms",
)


def percentile(values: Sequence[float], percent: float) -> float | None:
    """Linear interpolation percentile. `percent` is 0-100."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    if percent <= 0:
        return ordered[0]
    if percent >= 100:
        return ordered[-1]
    rank = (len(ordered) - 1) * (percent / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    fraction = rank - low
    return ordered[low] * (1.0 - fraction) + ordered[high] * fraction


def trimmed_mean(values: Sequence[float], trim_fraction: float = 0.05) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    cut = int(len(ordered) * trim_fraction)
    if cut == 0 or (len(ordered) - 2 * cut) < 1:
        return sum(ordered) / len(ordered)
    kept = ordered[cut : len(ordered) - cut]
    return sum(kept) / len(kept)


def sample_stdev(values: Sequence[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    variance = sum((item - mean) ** 2 for item in values) / (len(values) - 1)
    return math.sqrt(variance)


def describe(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "trimmed_mean_5pct": None,
            "min": None,
            "max": None,
            "standard_deviation": None,
            "p50": None,
            "p75": None,
            "p90": None,
            "p95": None,
            "p99": None,
        }
    return {
        "n": len(values),
        "mean": sum(values) / len(values),
        "median": percentile(values, 50),
        "trimmed_mean_5pct": trimmed_mean(values, 0.05),
        "min": min(values),
        "max": max(values),
        "standard_deviation": sample_stdev(values),
        "p50": percentile(values, 50),
        "p75": percentile(values, 75),
        "p90": percentile(values, 90),
        "p95": percentile(values, 95),
        "p99": percentile(values, 99),
    }


def throughput(values: Sequence[float]) -> dict[str, float | int | None]:
    present = [item for item in values if item is not None]
    if not present:
        return {"n": 0, "mean": None, "median": None, "p10": None, "p50": None, "p90": None}
    return {
        "n": len(present),
        "mean": sum(present) / len(present),
        "median": percentile(present, 50),
        "p10": percentile(present, 10),
        "p50": percentile(present, 50),
        "p90": percentile(present, 90),
    }


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    spread_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    spread_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if spread_x == 0 or spread_y == 0:
        return None
    return numerator / (spread_x * spread_y)


def latency_bucket(ms: float) -> str:
    for low, high, label in LATENCY_BUCKETS:
        if low == 0.0 and ms <= high:
            return label
        if low < ms <= high:
            return label
    return ">5 sec"


def size_bucket(chars: float) -> str:
    for low, high, label in SIZE_BUCKETS:
        if low == 0.0 and chars < high:
            return label
        if low <= chars < high:
            return label
    return ">20K"


def bucket_counts(values: Sequence[float], kind: str) -> list[dict[str, Any]]:
    labels = [item[2] for item in (LATENCY_BUCKETS if kind == "latency" else SIZE_BUCKETS)]
    counts = {label: 0 for label in labels}
    for value in values:
        label = latency_bucket(value) if kind == "latency" else size_bucket(value)
        counts[label] = counts.get(label, 0) + 1
    total = len(values)
    rows: list[dict[str, Any]] = []
    for label in labels:
        count = counts[label]
        rows.append(
            {
                "bucket": label,
                "count": count,
                "percent": (100.0 * count / total) if total else 0.0,
            }
        )
    return rows


def _numbers(rows: Sequence[dict[str, Any]], field: str) -> list[float]:
    found: list[float] = []
    for row in rows:
        value = row.get(field)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            found.append(float(value))
    return found


def _successful(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if not row.get("model_error")]


def summarize_rows(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate measured rows. Callers must already have excluded warmups."""
    ok = _successful(rows)
    categories = []
    seen: list[str] = []
    for row in rows:
        name = str(row.get("category") or "")
        if name and name not in seen:
            seen.append(name)
    for name in seen:
        group = [row for row in rows if row.get("category") == name]
        group_ok = _successful(group)
        categories.append(
            {
                "category": name,
                "all": _timing_block(group),
                "successful": _timing_block(group_ok),
                "errors": sum(1 for row in group if row.get("model_error")),
                "empty": sum(1 for row in group_ok if row.get("empty")),
                "escalated": sum(1 for row in group_ok if row.get("escalated")),
                "semantic_invalid": sum(1 for row in group_ok if row.get("semantic_valid") is False),
            }
        )
    return {
        "n": len(rows),
        "errors": sum(1 for row in rows if row.get("model_error")),
        "all_attempt": _timing_block(list(rows)),
        "successful": _timing_block(ok),
        "categories": categories,
        "prefill_tps": throughput(_optional_numbers(ok, "prefill_tps")),
        "decode_tps": throughput(_optional_numbers(ok, "decode_tps")),
        "latency_distribution": bucket_counts(_numbers(ok, "needle_wall_ms"), "latency"),
        "input_size_buckets": _size_summary(ok),
        "correlations": _correlations(ok),
        "over_time": _over_time(ok),
        "slowest": _slowest(list(rows), 20),
        "thresholds": _thresholds(ok),
        "derived_stage_ms": _derived_stage(ok),
        "python_overhead": _python_overhead(ok),
    }


def _timing_block(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {field: describe(_numbers(rows, field)) for field in TIMING_FIELDS}


def _optional_numbers(rows: Sequence[dict[str, Any]], field: str) -> list[float]:
    return _numbers(rows, field)


def _size_summary(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[float]] = {label: [] for *_, label in SIZE_BUCKETS}
    for row in rows:
        chars = row.get("prompt_chars")
        wall = row.get("needle_wall_ms")
        if not isinstance(chars, (int, float)) or isinstance(chars, bool):
            continue
        if not isinstance(wall, (int, float)) or isinstance(wall, bool):
            continue
        grouped[size_bucket(float(chars))].append(float(wall))
    summary: list[dict[str, Any]] = []
    for *_, label in SIZE_BUCKETS:
        walls = grouped[label]
        stats = describe(walls)
        summary.append(
            {
                "bucket": label,
                "n": stats["n"],
                "mean": stats["mean"],
                "median": stats["median"],
                "p95": stats["p95"],
            }
        )
    return summary


def _correlations(rows: Sequence[dict[str, Any]]) -> dict[str, float | None]:
    def pair(left: str, right: str) -> float | None:
        xs: list[float] = []
        ys: list[float] = []
        for row in rows:
            x = row.get(left)
            y = row.get(right)
            if isinstance(x, bool) or isinstance(y, bool):
                continue
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                xs.append(float(x))
                ys.append(float(y))
        return pearson(xs, ys)

    return {
        "prompt_chars_vs_needle_wall_ms": pair("prompt_chars", "needle_wall_ms"),
        "tool_count_vs_needle_wall_ms": pair("tool_count", "needle_wall_ms"),
        "tool_schema_chars_vs_needle_wall_ms": pair("tool_schema_chars", "needle_wall_ms"),
        "reasoning_chars_vs_needle_wall_ms": pair("reasoning_chars", "needle_wall_ms"),
        "function_call_count_vs_needle_wall_ms": pair("function_call_count", "needle_wall_ms"),
        "prefill_tps_vs_needle_wall_ms": pair("prefill_tps", "needle_wall_ms"),
        "decode_tps_vs_needle_wall_ms": pair("decode_tps", "needle_wall_ms"),
    }


def _over_time(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(rows, key=lambda row: int(row.get("request_index") or 0))
    if not ordered:
        return []
    groups = 5
    size = max(1, len(ordered) // groups)
    blocks: list[dict[str, Any]] = []
    for index in range(groups):
        start = index * size
        end = len(ordered) if index == groups - 1 else min(len(ordered), start + size)
        if start >= len(ordered):
            break
        chunk = ordered[start:end]
        walls = _numbers(chunk, "needle_wall_ms")
        stats = describe(walls)
        first = int(chunk[0].get("request_index") or start + 1)
        last = int(chunk[-1].get("request_index") or end)
        blocks.append(
            {
                "label": f"{first}-{last}",
                "n": len(chunk),
                "mean": stats["mean"],
                "p95": stats["p95"],
            }
        )
    return blocks


def _slowest(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    ranked = sorted(
        rows,
        key=lambda row: float(row["needle_wall_ms"]) if isinstance(row.get("needle_wall_ms"), (int, float)) else -1.0,
        reverse=True,
    )
    walls = _numbers(_successful(rows), "needle_wall_ms")
    p95 = percentile(walls, 95)
    p99 = percentile(walls, 99)
    picked: list[dict[str, Any]] = []
    for row in ranked[:limit]:
        wall = row.get("needle_wall_ms")
        wall_f = float(wall) if isinstance(wall, (int, float)) and not isinstance(wall, bool) else None
        picked.append(
            {
                "request_index": row.get("request_index"),
                "category": row.get("category"),
                "scenario_id": row.get("scenario_id"),
                "prompt_chars": row.get("prompt_chars"),
                "tool_count": row.get("tool_count"),
                "needle_wall_ms": wall_f,
                "prefill_tps": row.get("prefill_tps"),
                "decode_tps": row.get("decode_tps"),
                "function_call_count": row.get("function_call_count"),
                "confidence": row.get("confidence"),
                "empty": bool(row.get("empty")),
                "escalated": bool(row.get("escalated")),
                "model_error": bool(row.get("model_error")),
                "above_p95": wall_f is not None and p95 is not None and wall_f > p95,
                "above_p99": wall_f is not None and p99 is not None and wall_f > p99,
            }
        )
    return picked


def _thresholds(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    walls = _numbers(rows, "needle_wall_ms")
    total = len(walls)

    def share(predicate: Any) -> dict[str, float | int]:
        count = sum(1 for value in walls if predicate(value))
        return {"count": count, "percent": (100.0 * count / total) if total else 0.0}

    return {
        "n": total,
        "over_1s": share(lambda value: value > 1000.0),
        "over_2s": share(lambda value: value > 2000.0),
        "over_5s": share(lambda value: value > 5000.0),
        "sub_second": share(lambda value: value <= 1000.0),
    }


def _derived_stage(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    prefill: list[float] = []
    decode: list[float] = []
    for row in rows:
        prefill_tokens = row.get("prefill_tokens")
        prefill_tps = row.get("prefill_tps")
        decode_tokens = row.get("decode_tokens")
        decode_tps = row.get("decode_tps")
        prefill_ms = _ratio_ms(prefill_tokens, prefill_tps)
        decode_ms = _ratio_ms(decode_tokens, decode_tps)
        if prefill_ms is not None:
            prefill.append(prefill_ms)
        if decode_ms is not None:
            decode.append(decode_ms)
    return {
        "label": "DERIVED",
        "estimated_prefill_ms": describe(prefill),
        "estimated_decode_ms": describe(decode),
        "token_counts_present": bool(prefill or decode),
    }


def _ratio_ms(tokens: object, tps: object) -> float | None:
    if isinstance(tokens, bool) or isinstance(tps, bool):
        return None
    if not isinstance(tokens, (int, float)) or not isinstance(tps, (int, float)):
        return None
    if tokens <= 0 or tps <= 0:
        return None
    return float(tokens) / float(tps) * 1000.0


def _python_overhead(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    overhead: list[float] = []
    walls: list[float] = []
    for row in rows:
        total = row.get("planner_total_ms")
        wall = row.get("needle_wall_ms")
        if isinstance(total, (int, float)) and isinstance(wall, (int, float)):
            if isinstance(total, bool) or isinstance(wall, bool):
                continue
            overhead.append(float(total) - float(wall))
            walls.append(float(wall))
    overhead_stats = describe(overhead)
    wall_median = percentile(walls, 50)
    overhead_median = overhead_stats["median"]
    percent = None
    if isinstance(overhead_median, float) and isinstance(wall_median, float) and wall_median > 0:
        percent = 100.0 * overhead_median / wall_median
    return {
        "planner_minus_needle_wall_ms": overhead_stats,
        "median_overhead_percent_of_needle_wall": percent,
    }
