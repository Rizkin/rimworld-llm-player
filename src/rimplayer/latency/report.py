"""Human-readable Needle latency report. Formatting only."""

from __future__ import annotations

from typing import Any


def render_report(summary: dict[str, Any]) -> str:
    successful = summary.get("successful") or {}
    wall = (successful.get("needle_wall_ms") or {}) if isinstance(successful, dict) else {}
    lines = [
        "NEEDLE 3 LATENCY BENCHMARK",
        "",
        f"Measured requests: {summary.get('n')}",
        f"Warmup requests: {summary.get('warmup')}",
        f"Errors: {summary.get('errors')}",
        "",
        "Steady-state overall (successful needle_wall_ms):",
        "",
        _stat_line("Mean", wall.get("mean")),
        _stat_line("Median", wall.get("median")),
        _stat_line("P90", wall.get("p90")),
        _stat_line("P95", wall.get("p95")),
        _stat_line("P99", wall.get("p99")),
        _stat_line("Maximum", wall.get("max")),
        "",
        _category_block(summary, "NORMAL_RIMWORLD", "Normal RimWorld observations"),
        "",
        _category_block(summary, "LARGE_RIMWORLD", "Large RimWorld observations"),
        "",
        "Prefill:",
        _tp_line("Median", (summary.get("prefill_tps") or {}).get("median")),
        "",
        "Decode:",
        _tp_line("Median", (summary.get("decode_tps") or {}).get("median")),
        "",
        "Threshold distribution (successful needle_wall_ms):",
        "",
        _distribution_table(summary.get("latency_distribution") or []),
        "",
        "By category (successful needle_wall_ms):",
        "",
        _category_table(summary),
        "",
        "Input-size buckets (successful needle_wall_ms):",
        "",
        _size_table(summary.get("input_size_buckets") or []),
        "",
        "Latency over measured order (successful):",
        "",
        _time_table(summary.get("over_time") or []),
        "",
        "Correlations with needle_wall_ms (successful):",
        "",
        _correlation_table(summary.get("correlations") or {}),
        "",
        "Python stages versus Needle wall (successful):",
        "",
        _overhead_block(summary),
        "",
        "Adapter comparison (separate from the measured set):",
        "",
        _adapter_block(summary.get("adapter_comparison") or {}),
        "",
        "Top slowest requests:",
        "",
        _slow_table(summary.get("slowest") or []),
        "",
        "Initialization (excluded from the measured set):",
        "",
        f"import_ms {_num(summary.get('import_ms'))}",
        f"constructor_ms {_num(summary.get('agent_create_ms'))}",
        f"first_inference_ms {_num(summary.get('first_inference_ms'))}",
        "",
        "Environment:",
        "",
        _environment_block(summary.get("environment") or {}),
        "",
        "Answers from this run:",
        "",
        *answer_lines(summary),
        "",
    ]
    return "\n".join(lines)


def terminal_summary(summary: dict[str, Any]) -> str:
    successful = summary.get("successful") or {}
    wall = successful.get("needle_wall_ms") or {}
    normal = _category_wall(summary, "NORMAL_RIMWORLD")
    large = _category_wall(summary, "LARGE_RIMWORLD")
    lines = [
        "NEEDLE 3 LATENCY BENCHMARK",
        f"Measured requests: {summary.get('n')}  Warmup: {summary.get('warmup')}  Errors: {summary.get('errors')}",
        (
            "Overall median "
            f"{_num(wall.get('median'))} ms  P95 {_num(wall.get('p95'))} ms  "
            f"P99 {_num(wall.get('p99'))} ms  max {_num(wall.get('max'))} ms"
        ),
        (
            "Normal median "
            f"{_num(normal.get('median'))} ms  P95 {_num(normal.get('p95'))} ms"
        ),
        (
            "Large median "
            f"{_num(large.get('median'))} ms  P95 {_num(large.get('p95'))} ms"
        ),
        (
            "Prefill median "
            f"{_num((summary.get('prefill_tps') or {}).get('median'))} tok/s  "
            "Decode median "
            f"{_num((summary.get('decode_tps') or {}).get('median'))} tok/s"
        ),
    ]
    lines.extend(answer_lines(summary))
    return "\n".join(lines)


def answer_lines(summary: dict[str, Any]) -> list[str]:
    wall = (summary.get("successful") or {}).get("needle_wall_ms") or {}
    thresholds = summary.get("thresholds") or {}
    median = wall.get("median")
    sub_second = isinstance(median, (int, float)) and not isinstance(median, bool) and float(median) <= 1000.0
    slowest = _slowest_category(summary)
    size_answer = _size_answer(summary.get("input_size_buckets") or [])
    tool_answer = _tool_answer(summary)
    stable = _stable_answer(summary.get("over_time") or [])
    stage = _stage_answer(summary)
    overhead = (summary.get("python_overhead") or {}).get("median_overhead_percent_of_needle_wall")
    return [
        f"1. Needle normally sub-second: {'yes' if sub_second else 'no'} (median {_num(median)} ms).",
        _share_line(2, ">1 second", thresholds.get("over_1s")),
        _share_line(3, ">2 seconds", thresholds.get("over_2s")),
        _share_line(4, ">5 seconds", thresholds.get("over_5s")),
        f"5. Slowest prompt category by median needle_wall_ms: {slowest}.",
        f"6. Larger input materially increases latency: {size_answer}",
        f"7. Full tool-schema prompt materially increases latency: {tool_answer}",
        f"8. Latency stable over the measured run: {stable}",
        f"9. Slow-call stage signal: {stage}",
        (
            "10. Python prompt/validation overhead versus Needle wall: median "
            f"{_num(_overhead_median_ms(summary))} ms "
            f"({_pct(overhead)} percent of median needle_wall_ms)."
        ),
    ]


def _stat_line(label: str, value: object) -> str:
    return f"{label:<16}{_num(value)} ms"


def _tp_line(label: str, value: object) -> str:
    return f"{label:<16}{_num(value)} tok/s"


def _pct(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "null"
    return f"{float(value):.2f}"


def _num(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "null"
    return f"{float(value):.1f}"


def _category_wall(summary: dict[str, Any], name: str) -> dict[str, Any]:
    for row in summary.get("categories") or []:
        if row.get("category") == name:
            block = row.get("successful") or {}
            wall = block.get("needle_wall_ms")
            return wall if isinstance(wall, dict) else {}
    return {}


def _category_block(summary: dict[str, Any], name: str, title: str) -> str:
    wall = _category_wall(summary, name)
    return "\n".join(
        [
            f"{title}:",
            "",
            _stat_line("Mean", wall.get("mean")),
            _stat_line("Median", wall.get("median")),
            _stat_line("P95", wall.get("p95")),
        ]
    )


def _distribution_table(rows: list[dict[str, Any]]) -> str:
    lines = ["bucket | count | percent", "--- | --- | ---"]
    for row in rows:
        lines.append(f"{row.get('bucket')} | {row.get('count')} | {_num(row.get('percent'))}")
    return "\n".join(lines)


def _category_table(summary: dict[str, Any]) -> str:
    lines = ["category | n | mean | median | p95", "--- | --- | --- | --- | ---"]
    for row in summary.get("categories") or []:
        wall = (row.get("successful") or {}).get("needle_wall_ms") or {}
        lines.append(
            f"{row.get('category')} | {wall.get('n')} | {_num(wall.get('mean'))} | "
            f"{_num(wall.get('median'))} | {_num(wall.get('p95'))}"
        )
    return "\n".join(lines)


def _size_table(rows: list[dict[str, Any]]) -> str:
    lines = ["bucket | n | mean | median | p95", "--- | --- | --- | --- | ---"]
    for row in rows:
        lines.append(
            f"{row.get('bucket')} | {row.get('n')} | {_num(row.get('mean'))} | "
            f"{_num(row.get('median'))} | {_num(row.get('p95'))}"
        )
    return "\n".join(lines)


def _time_table(rows: list[dict[str, Any]]) -> str:
    lines = ["requests | n | mean | p95", "--- | --- | --- | ---"]
    for row in rows:
        lines.append(f"{row.get('label')} | {row.get('n')} | {_num(row.get('mean'))} | {_num(row.get('p95'))}")
    return "\n".join(lines)


def _correlation_table(rows: dict[str, Any]) -> str:
    lines = ["pair | pearson r", "--- | ---"]
    for key, value in rows.items():
        lines.append(f"{key} | {_num(value)}")
    return "\n".join(lines)


def _overhead_median_ms(summary: dict[str, Any]) -> object:
    block = (summary.get("python_overhead") or {}).get("planner_minus_needle_wall_ms") or {}
    if isinstance(block, dict):
        return block.get("median")
    return None


def _environment_block(env: dict[str, Any]) -> str:
    if not env:
        return "not recorded"
    keys = (
        "timestamp_utc",
        "os",
        "cactus_needle",
        "needle_generation",
        "cpu_model",
        "logical_cpus",
        "physical_cpus",
        "cpu_frequency_mhz",
        "ram_total_mb",
        "ram_available_mb",
        "process_architecture",
        "weights_path",
        "weights_size",
        "weights_sha256",
        "rimworld_process_running",
    )
    return "\n".join(f"{key}: {env.get(key)}" for key in keys)


def _overhead_block(summary: dict[str, Any]) -> str:
    successful = summary.get("successful") or {}
    parts = []
    for field in ("prompt_build_ms", "reset_ms", "response_parse_ms", "semantic_validation_ms", "policy_validation_ms"):
        block = successful.get(field) or {}
        parts.append(f"{field} median {_num(block.get('median'))} ms")
    overhead = (summary.get("python_overhead") or {}).get("planner_minus_needle_wall_ms") or {}
    parts.append(f"planner_total minus needle_wall median {_num(overhead.get('median'))} ms")
    return "\n".join(parts)


def _adapter_block(block: dict[str, Any]) -> str:
    if not block:
        return "not run"
    return "\n".join(
        [
            f"n {block.get('n')}",
            f"raw complete median {_num(block.get('raw_median_ms'))} ms",
            f"adapter complete median {_num(block.get('adapter_wall_median_ms'))} ms",
            f"adapter planner_total median {_num(block.get('adapter_total_median_ms'))} ms",
            f"adapter overhead median {_num(block.get('overhead_median_ms'))} ms",
            f"adapter overhead {_pct(block.get('overhead_percent'))} percent of adapter needle wall",
        ]
    )


def _slow_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "none"
    lines = [
        "request | category | scenario | chars | tools | wall_ms | prefill | decode | calls | empty | >P95 | >P99",
        "--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---",
    ]
    for row in rows:
        lines.append(
            " | ".join(
                [
                    str(row.get("request_index")),
                    str(row.get("category")),
                    str(row.get("scenario_id")),
                    str(row.get("prompt_chars")),
                    str(row.get("tool_count")),
                    _num(row.get("needle_wall_ms")),
                    _num(row.get("prefill_tps")),
                    _num(row.get("decode_tps")),
                    str(row.get("function_call_count")),
                    str(row.get("empty")),
                    str(row.get("above_p95")),
                    str(row.get("above_p99")),
                ]
            )
        )
    return "\n".join(lines)


def _share_line(number: int, label: str, block: object) -> str:
    if not isinstance(block, dict):
        return f"{number}. Calls {label}: null."
    return (
        f"{number}. Calls {label}: {block.get('count')} "
        f"({_num(block.get('percent'))} percent of successful calls)."
    )


def _slowest_category(summary: dict[str, Any]) -> str:
    best_name = "null"
    best_median: float | None = None
    for row in summary.get("categories") or []:
        wall = (row.get("successful") or {}).get("needle_wall_ms") or {}
        median = wall.get("median")
        if not isinstance(median, (int, float)) or isinstance(median, bool):
            continue
        if best_median is None or float(median) > best_median:
            best_median = float(median)
            best_name = f"{row.get('category')} (median {_num(median)} ms)"
    return best_name


def _size_answer(rows: list[dict[str, Any]]) -> str:
    populated = [
        row
        for row in rows
        if isinstance(row.get("n"), int) and row["n"] >= 5 and isinstance(row.get("median"), (int, float))
    ]
    correlation_note = "Material means the highest populated bucket median is at least 25 percent above the lowest."
    if len(populated) < 2:
        return f"insufficient populated size buckets. {correlation_note}"
    lowest = min(populated, key=lambda row: float(row["median"]))
    highest = max(populated, key=lambda row: float(row["median"]))
    low = float(lowest["median"])
    high = float(highest["median"])
    material = low > 0 and high >= low * 1.25
    return (
        f"{'yes' if material else 'no'}. Lowest bucket {lowest.get('bucket')} median {_num(low)} ms; "
        f"highest bucket {highest.get('bucket')} median {_num(high)} ms. {correlation_note}"
    )


def _tool_answer(summary: dict[str, Any]) -> str:
    normal = _category_wall(summary, "NORMAL_RIMWORLD").get("median")
    stress = _category_wall(summary, "TOOL_STRESS").get("median")
    if not isinstance(normal, (int, float)) or not isinstance(stress, (int, float)):
        return "null. TOOL_STRESS or NORMAL median missing."
    material = float(normal) > 0 and float(stress) >= float(normal) * 1.25
    return (
        f"{'yes' if material else 'no'}. TOOL_STRESS median {_num(stress)} ms versus "
        f"NORMAL_RIMWORLD median {_num(normal)} ms. "
        "Material means TOOL_STRESS is at least 25 percent slower. "
        "TOOL_STRESS embeds the production schema JSON in the commander brief; "
        "the agent is still constructed once with the full semantic catalogue."
    )


def _stable_answer(rows: list[dict[str, Any]]) -> str:
    if len(rows) < 2:
        return "null. Fewer than two time groups."
    first = rows[0].get("mean")
    last = rows[-1].get("mean")
    if not isinstance(first, (int, float)) or not isinstance(last, (int, float)) or float(first) <= 0:
        return "null. Group means missing."
    ratio = float(last) / float(first)
    stable = 0.75 <= ratio <= 1.25
    return (
        f"{'yes' if stable else 'no'}. First group {rows[0].get('label')} mean {_num(first)} ms; "
        f"last group {rows[-1].get('label')} mean {_num(last)} ms; ratio {_num(ratio)}. "
        "Stable means the last-group mean stays within 25 percent of the first-group mean."
    )


def _stage_answer(summary: dict[str, Any]) -> str:
    derived = summary.get("derived_stage_ms") or {}
    if derived.get("token_counts_present"):
        prefill = (derived.get("estimated_prefill_ms") or {}).get("median")
        decode = (derived.get("estimated_decode_ms") or {}).get("median")
        return (
            "DERIVED median estimated_prefill_ms "
            f"{_num(prefill)} and estimated_decode_ms {_num(decode)}. "
            "These are token_count / tps, not a measured clock split."
        )
    correlations = summary.get("correlations") or {}
    prefill_r = correlations.get("prefill_tps_vs_needle_wall_ms")
    decode_r = correlations.get("decode_tps_vs_needle_wall_ms")
    if not isinstance(prefill_r, (int, float)) and not isinstance(decode_r, (int, float)):
        return "the installed Needle response did not expose prefill/decode token counts or throughput."
    return (
        f"token counts were absent, so prefill_ms and decode_ms were not derived. "
        f"Pearson r of prefill_tps versus wall is {_num(prefill_r)}; "
        f"decode_tps versus wall is {_num(decode_r)}. "
        "A more negative r means that throughput fell as wall time rose."
    )
