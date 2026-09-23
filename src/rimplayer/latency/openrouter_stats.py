"""Aggregation for the OpenRouter Commander latency benchmark. No network."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from rimplayer.latency.stats import describe, pearson, size_bucket

OUTPUT_BUCKETS: tuple[tuple[int, int, str], ...] = (
    (0, 100, "<=100"),
    (101, 250, "101-250"),
    (251, 500, "251-500"),
    (501, 10**9, ">500"),
)


def project_cost(*, spent: float, known_costs: Sequence[float], done: int, planned: int) -> float | None:
    """Project the full measured-run cost from calls that reported a cost."""
    if not known_costs or done <= 0:
        return None
    mean = sum(known_costs) / len(known_costs)
    remaining = max(0, planned - done)
    # `spent` already includes warmup and the probe. Remaining measured calls use the probe mean.
    return spent + mean * remaining


def over_budget(projected: float | None, spent: float, cap: float) -> bool:
    if spent > cap:
        return True
    return projected is not None and projected > cap


def summarize_openrouter(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    ok = [row for row in rows if not row.get("provider_error") and not row.get("timeout")]
    return {
        "n": len(rows),
        "errors": sum(1 for row in rows if row.get("provider_error") or row.get("timeout") or row.get("parse_failure")),
        "timeouts": sum(1 for row in rows if row.get("timeout")),
        "provider_errors": sum(1 for row in rows if row.get("provider_error")),
        "parse_failures": sum(1 for row in rows if row.get("parse_failure")),
        "schema_valid_rate": _rate(rows, "schema_valid"),
        "all_attempt": _by_mode(list(rows)),
        "successful": _by_mode(ok),
        "categories": _categories(rows),
        "providers": _providers(rows),
        "error_counts": _error_counts(rows),
        "input_size_buckets": _size_buckets(ok),
        "output_buckets": _output_buckets(ok),
        "correlations": _correlations(ok),
        "cache": _cache(rows),
        "cost": _cost(rows),
    }


def _by_mode(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    block: dict[str, Any] = {}
    for mode in ("non_streaming", "streaming"):
        group = [row for row in rows if row.get("mode") == mode]
        block[mode] = {
            "n": len(group),
            "client_total_ms": describe(_nums(group, "client_total_ms")),
            "ttft_ms": describe(_nums(group, "ttft_ms")),
            "stream_generation_ms": describe(_nums(group, "stream_generation_ms")),
            "headers_latency_ms": describe(_nums(group, "headers_latency_ms")),
            "output_tps": describe(_nums(group, "output_tps")),
        }
    block["client_total_ms"] = describe(_nums(rows, "client_total_ms"))
    return block


def _categories(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    names: list[str] = []
    for row in rows:
        name = str(row.get("category") or "")
        if name and name not in names:
            names.append(name)
    out: list[dict[str, Any]] = []
    for name in names:
        group = [row for row in rows if row.get("category") == name]
        ok_group = [row for row in group if not row.get("provider_error") and not row.get("timeout")]
        streaming = [row for row in ok_group if row.get("mode") == "streaming"]
        non_streaming = [row for row in ok_group if row.get("mode") == "non_streaming"]
        out.append(
            {
                "category": name,
                "n": len(group),
                "successful_n": len(ok_group),
                "streaming": {
                    "ttft_ms": describe(_nums(streaming, "ttft_ms")),
                    "client_total_ms": describe(_nums(streaming, "client_total_ms")),
                    "stream_generation_ms": describe(_nums(streaming, "stream_generation_ms")),
                    "output_tps": describe(_nums(streaming, "output_tps")),
                },
                "non_streaming": {
                    "client_total_ms": describe(_nums(non_streaming, "client_total_ms")),
                },
                "schema_valid_rate": _rate(group, "schema_valid"),
            }
        )
    return out


def _providers(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    names = sorted({str(row.get("provider") or "unknown") for row in rows})
    out: list[dict[str, Any]] = []
    for name in names:
        group = [row for row in rows if str(row.get("provider") or "unknown") == name]
        ok_group = [row for row in group if not row.get("provider_error") and not row.get("timeout")]
        streaming = [row for row in ok_group if row.get("mode") == "streaming"]
        total = describe(_nums(ok_group, "client_total_ms"))
        ttft = describe(_nums(streaming, "ttft_ms"))
        errors = sum(1 for row in group if row.get("provider_error") or row.get("timeout"))
        out.append(
            {
                "provider": name,
                "n": len(group),
                "median_ttft_ms": ttft["median"],
                "p95_ttft_ms": ttft["p95"],
                "median_total_ms": total["median"],
                "p95_total_ms": total["p95"],
                "error_rate": (100.0 * errors / len(group)) if group else 0.0,
            }
        )
    return out


def _error_counts(rows: Sequence[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "http": 0,
        "429": 0,
        "5xx": 0,
        "timeout": 0,
        "provider_fallback": 0,
        "schema": 0,
        "empty_output": 0,
        "cancelled_stream": 0,
    }
    for row in rows:
        kind = str(row.get("error_type") or "")
        if row.get("timeout") or kind == "timeout":
            counts["timeout"] += 1
        if kind == "429":
            counts["429"] += 1
        if kind == "5xx":
            counts["5xx"] += 1
        if kind in {"http", "connection"}:
            counts["http"] += 1
        if kind == "provider_fallback":
            counts["provider_fallback"] += 1
        if row.get("parse_failure") or (row.get("schema_valid") is False and not row.get("provider_error")):
            counts["schema"] += 1
        if kind == "empty_output":
            counts["empty_output"] += 1
        if kind == "cancelled_stream":
            counts["cancelled_stream"] += 1
    return counts


def _size_buckets(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        chars = row.get("prompt_chars")
        if not isinstance(chars, (int, float)) or isinstance(chars, bool):
            continue
        grouped.setdefault(size_bucket(float(chars)), []).append(row)
    out: list[dict[str, Any]] = []
    for label in ("<2K chars", "2-5K", "5-10K", "10-20K", ">20K"):
        group = grouped.get(label, [])
        streaming = [row for row in group if row.get("mode") == "streaming"]
        out.append(
            {
                "bucket": label,
                "n": len(group),
                "median_total_ms": describe(_nums(group, "client_total_ms"))["median"],
                "median_ttft_ms": describe(_nums(streaming, "ttft_ms"))["median"],
            }
        )
    return out


def _output_buckets(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {label: [] for *_, label in OUTPUT_BUCKETS}
    for row in rows:
        tokens = row.get("completion_tokens")
        if not isinstance(tokens, (int, float)) or isinstance(tokens, bool):
            continue
        grouped[_output_bucket(int(tokens))].append(row)
    out: list[dict[str, Any]] = []
    for *_, label in OUTPUT_BUCKETS:
        group = grouped[label]
        streaming = [row for row in group if row.get("mode") == "streaming"]
        out.append(
            {
                "bucket": label,
                "n": len(group),
                "median_total_ms": describe(_nums(group, "client_total_ms"))["median"],
                "median_generation_ms": describe(_nums(streaming, "stream_generation_ms"))["median"],
            }
        )
    return out


def _output_bucket(tokens: int) -> str:
    for low, high, label in OUTPUT_BUCKETS:
        if low == 0 and tokens <= high:
            return label
        if low <= tokens <= high:
            return label
    return ">500"


def _correlations(rows: Sequence[dict[str, Any]]) -> dict[str, float | None]:
    def pair(left: str, right: str, *, mode: str | None = None) -> float | None:
        xs: list[float] = []
        ys: list[float] = []
        for row in rows:
            if mode is not None and row.get("mode") != mode:
                continue
            x = row.get(left)
            y = row.get(right)
            if isinstance(x, bool) or isinstance(y, bool):
                continue
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                xs.append(float(x))
                ys.append(float(y))
        return pearson(xs, ys)

    return {
        "prompt_chars_vs_client_total_ms": pair("prompt_chars", "client_total_ms"),
        "prompt_chars_vs_ttft_ms": pair("prompt_chars", "ttft_ms", mode="streaming"),
        "prompt_tokens_vs_client_total_ms": pair("prompt_tokens", "client_total_ms"),
        "completion_tokens_vs_client_total_ms": pair("completion_tokens", "client_total_ms"),
        "completion_tokens_vs_stream_generation_ms": pair(
            "completion_tokens",
            "stream_generation_ms",
            mode="streaming",
        ),
    }


def _cache(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    known = [row for row in rows if isinstance(row.get("cached_tokens"), (int, float))]
    hits = [row for row in known if float(row["cached_tokens"]) > 0]
    return {
        "calls_with_cache_field": len(known),
        "cache_hits": len(hits),
        "median_cached_tokens": describe(_nums(hits, "cached_tokens"))["median"],
    }


def _cost(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    costs = _nums(rows, "cost")
    return {
        "calls_with_cost": len(costs),
        "total_usd": sum(costs) if costs else None,
        "mean_usd": (sum(costs) / len(costs)) if costs else None,
    }


def _nums(rows: Sequence[dict[str, Any]], field: str) -> list[float]:
    found: list[float] = []
    for row in rows:
        value = row.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        found.append(float(value))
    return found


def _rate(rows: Sequence[dict[str, Any]], field: str) -> float | None:
    if not rows:
        return None
    good = sum(1 for row in rows if row.get(field) is True)
    return 100.0 * good / len(rows)
