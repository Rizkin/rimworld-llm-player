"""Markdown and terminal text for the Needle depth benchmark. Formatting only."""

from __future__ import annotations

import json
from typing import Any

from rimplayer.latency.depth_compare import PREVIOUS_20L_REFERENCE


def terminal_summary(summary: dict[str, Any]) -> str:
    latency_20 = summary.get("latency_20l") or {}
    latency_16 = summary.get("latency_16l") or {}
    quality_20 = summary.get("quality_20l") or {}
    quality_16 = summary.get("quality_16l") or {}
    lines = [
        "NEEDLE 20L VS 16L",
        f"20L median: {_num(latency_20.get('median'))}",
        f"16L median: {_num(latency_16.get('median'))}",
        f"speedup: {_num(summary.get('median_speedup_ratio'), 3)}",
        f"20L P95: {_num(latency_20.get('p95'))}",
        f"16L P95: {_num(latency_16.get('p95'))}",
        f"speedup: {_num(summary.get('p95_speedup_ratio'), 3)}",
        f"20L valid: {_pct(quality_20.get('all_valid_percent'))}",
        f"16L valid: {_pct(quality_16.get('all_valid_percent'))}",
        f"different outputs: {_pct(summary.get('different_tool_percent'))}",
        f"extra 16L escalations: {_pct(summary.get('extra_16l_escalation_percent'))}",
        f"extra 16L invalid: {_pct(summary.get('extra_16l_invalid_percent'))}",
        "Quality dump:",
        str(summary.get("quality_path") or ""),
        "Potential regressions:",
        str(summary.get("regression_path") or ""),
    ]
    return "\n".join(lines)


def render_report(summary: dict[str, Any]) -> str:
    reference = summary.get("previous_20l_reference") or PREVIOUS_20L_REFERENCE
    environment = summary.get("environment") or {}
    lines = [
        "# Needle 3 20-layer vs 16-layer",
        "",
        "Production weights stay on `runtime/models/needle3.cact`. This paired run is the 20 vs 16 record.",
        "",
        f"Measured calls per model: {summary.get('n')}",
        f"Warmup excluded: {summary.get('warmup')}",
        f"Seed: {summary.get('seed')}",
        f"max_new_tokens: {summary.get('max_new_tokens')}",
        "",
        "Previous 20-layer latency baseline, context only, not mixed into this distribution:",
        (
            f"overall median {reference.get('overall_median_ms')} ms, "
            f"P95 {reference.get('overall_p95_ms')} ms; "
            f"NORMAL_RIMWORLD median {reference.get('normal_rimworld_median_ms')} ms, "
            f"P95 {reference.get('normal_rimworld_p95_ms')} ms."
        ),
        "",
        "## Latency",
        "",
        _latency_table(summary),
        "",
        f"median_speedup_ratio (20L median / 16L median): {_num(summary.get('median_speedup_ratio'), 4)}",
        f"P95_speedup_ratio (20L P95 / 16L P95): {_num(summary.get('p95_speedup_ratio'), 4)}",
        f"median_latency_reduction_percent: {_num(summary.get('median_latency_reduction_percent'), 2)}",
        f"P95_latency_reduction_percent: {_num(summary.get('p95_latency_reduction_percent'), 2)}",
        "",
        "## Quality",
        "",
        _quality_block("20L", summary.get("quality_20l") or {}),
        "",
        _quality_block("16L", summary.get("quality_16l") or {}),
        "",
        "## Paired labels",
        "",
        f"Exact match: {_pct(summary.get('exact_match_percent'))} ({summary.get('exact_match_count')})",
        f"Same tool: {_pct(summary.get('same_tool_percent'))} ({summary.get('same_tool_count')})",
        f"Different tool: {_pct(summary.get('different_tool_percent'))} ({summary.get('different_tool_count')})",
        (
            "16L extra escalation: "
            f"{_pct(summary.get('extra_16l_escalation_percent'))} ({summary.get('extra_16l_escalation_count')})"
        ),
        (
            "16L extra invalid: "
            f"{_pct(summary.get('extra_16l_invalid_percent'))} ({summary.get('extra_16l_invalid_count')})"
        ),
        "",
        "DIFFERENT_TOOL is a label for a tool-name change. It is not scored as a regression by itself.",
        "When both responses fail validation, the comparison label is 16L_INVALID.",
        "Both validation objects stay on the paired row.",
        "",
        "## Confidence",
        "",
        _confidence_line("20L", summary.get("confidence_20l") or {}),
        _confidence_line("16L", summary.get("confidence_16l") or {}),
        "",
        "Cases where 16L confidence is at least 0.20 below 20L:",
        "",
    ]
    drops = summary.get("confidence_drop_case_ids") or []
    if drops:
        lines.extend(f"- {case_id}" for case_id in drops)
    else:
        lines.append("None.")
    lines.extend(["", "## Category latency", ""])
    for block in summary.get("categories") or []:
        left = block.get("latency_20l") or {}
        right = block.get("latency_16l") or {}
        lines.append(
            f"{block.get('category')}: n={block.get('n')} "
            f"20L median {_num(left.get('median'))} P95 {_num(left.get('p95'))}; "
            f"16L median {_num(right.get('median'))} P95 {_num(right.get('p95'))}; "
            f"median speedup {_num(block.get('median_speedup_ratio'), 3)}"
        )
    lines.extend(
        [
            "",
            "## Environment",
            "",
            f"OS: {environment.get('os')}",
            f"CPU: {environment.get('cpu_model')}",
            f"Logical CPUs: {environment.get('logical_cpus')}",
            f"RAM total MB: {environment.get('ram_total_mb')}",
            f"RAM available MB: {environment.get('ram_available_mb')}",
            f"Python: {environment.get('python')}",
            f"cactus-needle: {environment.get('cactus_needle')}",
            f"Seed: {summary.get('seed')}",
            f"Quantization: {summary.get('quantization')}",
            "",
        ]
    )
    for label, record in (("20L", summary.get("weights_20l")), ("16L", summary.get("weights_16l"))):
        payload = record or {}
        lines.append(
            f"{label}: path {payload.get('path')}; size {payload.get('size')}; "
            f"sha256 {payload.get('sha256')}; layers {payload.get('layers')}; "
            f"cq_bits {payload.get('cq_bits')}"
        )
    lines.append("")
    return "\n".join(lines)


def render_quality(
    cases: list[dict[str, Any]],
    paired: list[dict[str, Any]],
    sample: dict[str, list[str]],
) -> str:
    by_id = {str(row["case_id"]): row for row in paired}
    by_case = {str(case["case_id"]): case for case in cases}
    lines = [
        "# Needle 3 20-layer vs 16-layer quality",
        "",
        "Canonical cases are listed once. Realistic repeats are not copied into this canonical section.",
        "DIFFERENT_TOOL records a tool-name change and is not treated as a worse outcome by itself.",
        "",
        "## Canonical",
        "",
    ]
    for case in cases:
        if case.get("category") != "CANONICAL":
            continue
        lines.extend(_case_block(case, by_id.get(str(case["case_id"]))))
    lines.extend(["## Realistic sample", ""])
    titles = (
        ("fastest_16l", "5 fastest 16L"),
        ("slowest_16l", "5 slowest 16L"),
        ("differing", "5 where the models differ"),
        ("same_result", "5 representative same-result"),
    )
    for key, title in titles:
        ids = list(sample.get(key) or [])
        lines.append(f"### {title}")
        lines.append("")
        lines.append(f"Selected {len(ids)}.")
        lines.append("")
        for case_id in ids:
            matched = by_case.get(case_id)
            if matched is None:
                continue
            lines.extend(_case_block(matched, by_id.get(case_id)))
    return "\n".join(lines)


def render_regressions(cases: list[dict[str, Any]], paired: list[dict[str, Any]], flagged: list[str]) -> str:
    by_id = {str(row["case_id"]): row for row in paired}
    by_case = {str(case["case_id"]): case for case in cases}
    lines = [
        "# Potential 16-layer regressions",
        "",
        "Included when 16L is invalid, 16L is empty while 20L acts, 16L escalates while 20L makes a legal action,",
        "policy validity differs, 16L confidence is at least 0.20 below 20L, or the tool differs on a canonical case.",
        "DIFFERENT_TOOL on NORMAL_RIMWORLD is not included unless one of those conditions also holds.",
        "",
        f"Count: {len(flagged)}",
        "",
    ]
    if not flagged:
        lines.append("No case met the regression rules.")
        lines.append("")
        return "\n".join(lines)
    for case_id in flagged:
        case = by_case.get(case_id)
        row = by_id.get(case_id)
        if case is None or row is None:
            continue
        lines.extend(_case_block(case, row, include_raw=True))
    return "\n".join(lines)


def _latency_table(summary: dict[str, Any]) -> str:
    left = summary.get("latency_20l") or {}
    right = summary.get("latency_16l") or {}
    prefill_20 = (summary.get("prefill_tps_20l") or {}).get("median")
    prefill_16 = (summary.get("prefill_tps_16l") or {}).get("median")
    decode_20 = (summary.get("decode_tps_20l") or {}).get("median")
    decode_16 = (summary.get("decode_tps_16l") or {}).get("median")
    rows = [
        ("Mean", left.get("mean"), right.get("mean")),
        ("Median", left.get("median"), right.get("median")),
        ("P75", left.get("p75"), right.get("p75")),
        ("P90", left.get("p90"), right.get("p90")),
        ("P95", left.get("p95"), right.get("p95")),
        ("P99", left.get("p99"), right.get("p99")),
        ("Max", left.get("max"), right.get("max")),
        ("Prefill TPS", prefill_20, prefill_16),
        ("Decode TPS", decode_20, decode_16),
    ]
    lines = [
        "| Metric | 20L | 16L | change (16L-20L) |",
        "| --- | ---: | ---: | ---: |",
    ]
    for name, value_20, value_16 in rows:
        lines.append(f"| {name} | {_num(value_20)} | {_num(value_16)} | {_num(_change(value_20, value_16))} |")
    return "\n".join(lines)


def _quality_block(label: str, quality: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"### {label}",
            "",
            f"Schema valid: {_pct(quality.get('schema_valid_percent'))}",
            f"Semantic valid: {_pct(quality.get('semantic_valid_percent'))}",
            f"Policy valid: {_pct(quality.get('policy_valid_percent'))}",
            f"Capability valid: {_pct(quality.get('capability_valid_percent'))}",
            f"All validators valid: {_pct(quality.get('all_valid_percent'))}",
            f"Empty: {_pct(quality.get('empty_percent'))}",
            f"Escalation: {_pct(quality.get('escalation_percent'))}",
        ]
    )


def _confidence_line(label: str, block: dict[str, Any]) -> str:
    return f"{label} confidence median {_num(block.get('median'))} P10 {_num(block.get('p10'))}"


def _case_block(case: dict[str, Any], row: dict[str, Any] | None, *, include_raw: bool = False) -> list[str]:
    lines = [
        f"### {case.get('case_id')}",
        "",
        f"Category: {case.get('category')}",
        f"Scenario: {case.get('scenario_name')}",
        f"Active strategic objective: {case.get('active_strategic_objective') or ''}",
        f"Tools: {', '.join(case.get('tool_names') or [])}",
        "",
        "Hard constraints:",
        "",
    ]
    constraints = case.get("hard_constraints") or []
    if constraints:
        for item in constraints:
            lines.append(f"- {item.get('code')}: {item.get('statement')}")
    else:
        lines.append("None stored.")
    lines.extend(["", "Input:", "", _fence(str(case.get("input") or "")), ""])
    if row is None:
        lines.append("Missing paired output.")
        lines.append("")
        return lines
    lines.append(f"Comparison: {row.get('comparison')}")
    lines.append("")
    lines.extend(_model_block("20L", row.get("model_20l") or {}, include_raw=include_raw))
    lines.extend(_model_block("16L", row.get("model_16l") or {}, include_raw=include_raw))
    return lines


def _model_block(label: str, model: dict[str, Any], *, include_raw: bool) -> list[str]:
    validation = model.get("validation") or {}
    lines = [
        f"#### {label}",
        "",
        f"Latency ms: {_num(model.get('latency_ms'))}",
        f"Confidence: {_num(model.get('confidence'), 4)}",
        f"Empty: {bool(model.get('empty'))}",
        f"Escalation: {bool(model.get('escalation'))}",
        (
            "Validation: "
            f"schema {_pass(validation.get('schema_valid'))}, "
            f"semantic {_pass(validation.get('semantic_valid'))}, "
            f"policy {_pass(validation.get('policy_valid'))}, "
            f"capability {_pass(validation.get('capability_valid'))}"
        ),
        "",
        "Calls:",
        "",
    ]
    calls = model.get("calls") or []
    if not calls:
        lines.append("None.")
    else:
        for call in calls:
            if not isinstance(call, dict):
                continue
            lines.append(f"- {call.get('name')} {json_args(call.get('arguments'))}")
    lines.extend(["", "Reasoning:", "", _fence(str(model.get("reasoning") or "")), ""])
    if include_raw:
        lines.extend(["Raw:", "", _fence(_json(model.get("raw"))), ""])
    return lines


def json_args(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _json(value: object) -> str:
    return json.dumps(value, indent=2, default=str, ensure_ascii=False)


def _fence(text: str) -> str:
    marker = "~~~"
    if marker in text:
        marker = "````"
    return f"{marker}\n{text}\n{marker}"


def _pass(value: object) -> str:
    if value is True:
        return "PASS"
    if value is False:
        return "FAIL"
    return "ABSENT"


def _change(left: object, right: object) -> float | None:
    if isinstance(left, bool) or isinstance(right, bool):
        return None
    if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
        return None
    return float(right) - float(left)


def _num(value: object, digits: int = 1) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return f"{float(value):.{digits}f}"


def _pct(value: object) -> str:
    rendered = _num(value, 1)
    if not rendered:
        return ""
    return f"{rendered}%"
