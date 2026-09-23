"""Paired 20-layer vs 16-layer labels. Deterministic. No model calls."""

from __future__ import annotations

import json
from typing import Any

from rimplayer.latency.stats import describe, percentile, throughput

VALIDATION_KEYS: tuple[str, ...] = (
    "schema_valid",
    "semantic_valid",
    "policy_valid",
    "capability_valid",
)
PAIRED_MODEL_KEYS: tuple[str, ...] = (
    "latency_ms",
    "confidence",
    "calls",
    "validation",
    "raw",
    "reasoning",
    "empty",
    "escalation",
)
# No production rule treats two SEMANTIC_TOOLS names as the same operational objective.
# planner.eval.EXPECTED_TOOLS lists acceptable alternatives for the heuristic scorer.
EQUIVALENT_TOOL_GROUPS: tuple[frozenset[str], ...] = ()

PREVIOUS_20L_REFERENCE: dict[str, float] = {
    "overall_median_ms": 2341.9,
    "overall_p95_ms": 5424.9,
    "normal_rimworld_median_ms": 1913.2,
    "normal_rimworld_p95_ms": 4053.7,
}


def validation_failed(model: dict[str, Any]) -> bool:
    validation = model.get("validation")
    if not isinstance(validation, dict):
        return True
    return any(validation.get(key) is not True for key in VALIDATION_KEYS)


def all_valid(model: dict[str, Any]) -> bool:
    return not validation_failed(model)


def call_signature(model: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    rows: list[tuple[str, str]] = []
    calls = model.get("calls")
    if not isinstance(calls, list):
        return ()
    for call in calls:
        if not isinstance(call, dict):
            continue
        arguments = call.get("arguments")
        encoded = json.dumps(arguments if isinstance(arguments, dict) else {}, sort_keys=True, default=str)
        rows.append((str(call.get("name") or ""), encoded))
    return tuple(rows)


def tool_name_list(model: dict[str, Any]) -> list[str]:
    return [name for name, _args in call_signature(model)]


def classify_pair(model_20l: dict[str, Any], model_16l: dict[str, Any]) -> str:
    """One label. Invalid and empty are decided before tool equality. DIFFERENT_TOOL is not a penalty."""
    invalid_20 = validation_failed(model_20l)
    invalid_16 = validation_failed(model_16l)
    if invalid_16 and not invalid_20:
        return "16L_INVALID"
    if invalid_20 and not invalid_16:
        return "20L_INVALID"
    if invalid_20 and invalid_16:
        return "16L_INVALID"
    empty_20 = bool(model_20l.get("empty"))
    empty_16 = bool(model_16l.get("empty"))
    if empty_20 and not empty_16:
        return "20L_EMPTY"
    if empty_16 and not empty_20:
        return "16L_EMPTY"
    escalate_20 = bool(model_20l.get("escalation"))
    escalate_16 = bool(model_16l.get("escalation"))
    if not escalate_20 and escalate_16:
        return "20L_ACTION_16L_ESCALATION"
    if escalate_20 and not escalate_16:
        return "20L_ESCALATION_16L_ACTION"
    if escalate_20 and escalate_16:
        return "BOTH_ESCALATE"
    signature_20 = call_signature(model_20l)
    signature_16 = call_signature(model_16l)
    if signature_20 == signature_16:
        return "EXACT_MATCH"
    names_20 = [name for name, _args in signature_20]
    names_16 = [name for name, _args in signature_16]
    if names_20 == names_16:
        return "SAME_TOOL_DIFFERENT_ARGUMENTS"
    if _single_tool_equivalent(names_20, names_16):
        return "SEMANTICALLY_EQUIVALENT"
    return "DIFFERENT_TOOL"


def confidence_drop(model_20l: dict[str, Any], model_16l: dict[str, Any], *, threshold: float = 0.20) -> bool:
    left = model_20l.get("confidence")
    right = model_16l.get("confidence")
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
        return False
    return float(left) - float(right) >= threshold


def acts(model: dict[str, Any]) -> bool:
    if model.get("empty") or model.get("escalation"):
        return False
    return bool(call_signature(model))


def makes_legal_action(model: dict[str, Any]) -> bool:
    return acts(model) and all_valid(model)


def is_potential_regression(case: dict[str, Any], paired: dict[str, Any]) -> bool:
    model_20l = paired["model_20l"]
    model_16l = paired["model_16l"]
    if not isinstance(model_20l, dict) or not isinstance(model_16l, dict):
        return False
    if validation_failed(model_16l):
        return True
    if model_16l.get("empty") and acts(model_20l):
        return True
    if model_16l.get("escalation") and makes_legal_action(model_20l):
        return True
    policy_20 = (model_20l.get("validation") or {}).get("policy_valid")
    policy_16 = (model_16l.get("validation") or {}).get("policy_valid")
    if policy_20 != policy_16:
        return True
    if confidence_drop(model_20l, model_16l):
        return True
    if case.get("category") == "CANONICAL" and tool_name_list(model_20l) != tool_name_list(model_16l):
        return True
    return False


def paired_model(full: dict[str, Any]) -> dict[str, Any]:
    validation = full.get("validation")
    if not isinstance(validation, dict):
        validation = {key: full.get(key) for key in VALIDATION_KEYS}
    reasoning = full.get("reasoning")
    return {
        "latency_ms": full.get("latency_ms"),
        "confidence": _number(full.get("confidence")),
        "calls": list(full.get("calls") or []),
        "validation": {key: validation.get(key) for key in VALIDATION_KEYS},
        "raw": full.get("raw"),
        "reasoning": reasoning if isinstance(reasoning, str) else "",
        "empty": bool(full.get("empty")),
        "escalation": bool(full.get("escalation")),
    }


def pair_outputs(
    cases: list[dict[str, Any]],
    rows_20: list[dict[str, Any]],
    rows_16: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_20 = {str(row.get("case_id")): row for row in rows_20}
    by_16 = {str(row.get("case_id")): row for row in rows_16}
    paired: list[dict[str, Any]] = []
    for case in cases:
        case_id = str(case["case_id"])
        if case_id not in by_20 or case_id not in by_16:
            raise KeyError(f"missing model row for {case_id}")
        model_20l = paired_model(by_20[case_id])
        model_16l = paired_model(by_16[case_id])
        paired.append(
            {
                "case_id": case_id,
                "input": case.get("input"),
                "model_20l": model_20l,
                "model_16l": model_16l,
                "comparison": classify_pair(model_20l, model_16l),
            }
        )
    return paired


def select_quality_sample(cases: list[dict[str, Any]], paired: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Five fastest 16L, five slowest 16L, five differing, five same-result. No shared case id."""
    by_id = {str(row["case_id"]): row for row in paired}
    seen_names: set[str] = set()
    unique: list[dict[str, Any]] = []
    for case in cases:
        if case.get("category") != "NORMAL_RIMWORLD":
            continue
        name = str(case.get("scenario_name") or "")
        if name in seen_names:
            continue
        seen_names.add(name)
        unique.append(case)
    ordered = sorted(unique, key=lambda case: (_latency(by_id.get(str(case["case_id"]))), str(case["case_id"])))
    used: set[str] = set()
    fastest = _take_ids(ordered, used, 5)
    slowest = _take_ids(list(reversed(ordered)), used, 5)
    differ_pool = [case for case in unique if _outputs_differ(by_id.get(str(case["case_id"])))]
    differ_pool.sort(key=lambda case: str(case["case_id"]))
    differing = _evenly_spaced([case for case in differ_pool if str(case["case_id"]) not in used], 5)
    used.update(differing)
    same_pool = [case for case in unique if _same_result(by_id.get(str(case["case_id"])))]
    same_pool.sort(key=lambda case: str(case["case_id"]))
    same = _evenly_spaced([case for case in same_pool if str(case["case_id"]) not in used], 5)
    return {
        "fastest_16l": fastest,
        "slowest_16l": slowest,
        "differing": differing,
        "same_result": same,
    }


def summarize_depth(
    cases: list[dict[str, Any]],
    rows_20: list[dict[str, Any]],
    rows_16: list[dict[str, Any]],
    paired: list[dict[str, Any]],
) -> dict[str, Any]:
    by_case = {str(case["case_id"]): case for case in cases}
    latency_20 = describe(_latency_values(rows_20))
    latency_16 = describe(_latency_values(rows_16))
    total = len(paired)
    exact = sum(1 for row in paired if row.get("comparison") == "EXACT_MATCH")
    same_tool = sum(
        1
        for row in paired
        if row.get("comparison") in {"EXACT_MATCH", "SAME_TOOL_DIFFERENT_ARGUMENTS", "SEMANTICALLY_EQUIVALENT"}
    )
    different_tool = sum(1 for row in paired if row.get("comparison") == "DIFFERENT_TOOL")
    extra_escalation = sum(
        1
        for row in paired
        if makes_legal_action(row["model_20l"]) and bool(row["model_16l"].get("escalation"))
    )
    extra_invalid = sum(
        1
        for row in paired
        if validation_failed(row["model_16l"]) and not validation_failed(row["model_20l"])
    )
    drops = [
        str(row["case_id"])
        for row in paired
        if confidence_drop(row["model_20l"], row["model_16l"])
    ]
    return {
        "n": total,
        "latency_20l": latency_20,
        "latency_16l": latency_16,
        "prefill_tps_20l": throughput(_optional_numbers(rows_20, "prefill_tps")),
        "prefill_tps_16l": throughput(_optional_numbers(rows_16, "prefill_tps")),
        "decode_tps_20l": throughput(_optional_numbers(rows_20, "decode_tps")),
        "decode_tps_16l": throughput(_optional_numbers(rows_16, "decode_tps")),
        "median_speedup_ratio": _ratio(latency_20.get("median"), latency_16.get("median")),
        "p95_speedup_ratio": _ratio(latency_20.get("p95"), latency_16.get("p95")),
        "median_latency_reduction_percent": _reduction(latency_20.get("median"), latency_16.get("median")),
        "p95_latency_reduction_percent": _reduction(latency_20.get("p95"), latency_16.get("p95")),
        "quality_20l": _quality(rows_20),
        "quality_16l": _quality(rows_16),
        "exact_match_percent": _percent(exact, total),
        "same_tool_percent": _percent(same_tool, total),
        "different_tool_percent": _percent(different_tool, total),
        "extra_16l_escalation_percent": _percent(extra_escalation, total),
        "extra_16l_invalid_percent": _percent(extra_invalid, total),
        "exact_match_count": exact,
        "same_tool_count": same_tool,
        "different_tool_count": different_tool,
        "extra_16l_escalation_count": extra_escalation,
        "extra_16l_invalid_count": extra_invalid,
        "confidence_20l": _confidence(rows_20),
        "confidence_16l": _confidence(rows_16),
        "confidence_drop_case_ids": drops,
        "categories": _category_latency(rows_20, rows_16, by_case),
        "previous_20l_reference": dict(PREVIOUS_20L_REFERENCE),
        "previous_20l_reference_mixed_into_distribution": False,
    }


def _single_tool_equivalent(names_20: list[str], names_16: list[str]) -> bool:
    if len(names_20) != 1 or len(names_16) != 1 or names_20[0] == names_16[0]:
        return False
    for group in EQUIVALENT_TOOL_GROUPS:
        if names_20[0] in group and names_16[0] in group:
            return True
    return False


def _outputs_differ(row: dict[str, Any] | None) -> bool:
    if row is None:
        return False
    label = str(row.get("comparison") or "")
    if label in {"EXACT_MATCH", "SAME_TOOL_DIFFERENT_ARGUMENTS", "SEMANTICALLY_EQUIVALENT"}:
        return False
    if label == "BOTH_ESCALATE":
        return call_signature(row["model_20l"]) != call_signature(row["model_16l"])
    return True


def _same_result(row: dict[str, Any] | None) -> bool:
    if row is None:
        return False
    label = str(row.get("comparison") or "")
    if label in {"EXACT_MATCH", "SAME_TOOL_DIFFERENT_ARGUMENTS", "SEMANTICALLY_EQUIVALENT"}:
        return True
    if label == "BOTH_ESCALATE":
        return call_signature(row["model_20l"]) == call_signature(row["model_16l"])
    return False


def _latency(row: dict[str, Any] | None) -> float:
    if row is None:
        return float("inf")
    value = _number((row.get("model_16l") or {}).get("latency_ms"))
    if value is None:
        return float("inf")
    return value


def _take_ids(ordered: list[dict[str, Any]], used: set[str], count: int) -> list[str]:
    chosen: list[str] = []
    for case in ordered:
        case_id = str(case["case_id"])
        if case_id in used:
            continue
        chosen.append(case_id)
        used.add(case_id)
        if len(chosen) == count:
            break
    return chosen


def _evenly_spaced(cases: list[dict[str, Any]], count: int) -> list[str]:
    if count <= 0 or not cases:
        return []
    if len(cases) <= count:
        return [str(case["case_id"]) for case in cases]
    last = len(cases) - 1
    indexes: list[int] = []
    seen: set[int] = set()
    for slot in range(count):
        index = round(slot * last / (count - 1))
        if index not in seen:
            seen.add(index)
            indexes.append(index)
    chosen = [str(cases[index]["case_id"]) for index in indexes]
    if len(chosen) < count:
        have = set(chosen)
        for case in cases:
            case_id = str(case["case_id"])
            if case_id in have:
                continue
            chosen.append(case_id)
            have.add(case_id)
            if len(chosen) == count:
                break
    return chosen


def _quality(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    total = len(rows)
    return {
        "schema_valid_percent": _percent(_flag_count(rows, "schema_valid"), total),
        "semantic_valid_percent": _percent(_flag_count(rows, "semantic_valid"), total),
        "policy_valid_percent": _percent(_flag_count(rows, "policy_valid"), total),
        "capability_valid_percent": _percent(_flag_count(rows, "capability_valid"), total),
        "all_valid_percent": _percent(sum(1 for row in rows if all_valid(_view_validation(row))), total),
        "empty_percent": _percent(sum(1 for row in rows if row.get("empty")), total),
        "escalation_percent": _percent(sum(1 for row in rows if row.get("escalation")), total),
    }


def _view_validation(row: dict[str, Any]) -> dict[str, Any]:
    if isinstance(row.get("validation"), dict):
        return row
    return {"validation": {key: row.get(key) for key in VALIDATION_KEYS}}


def _flag_count(rows: list[dict[str, Any]], key: str) -> int:
    count = 0
    for row in rows:
        validation = row.get("validation")
        if isinstance(validation, dict):
            value = validation.get(key)
        else:
            value = row.get(key)
        if value is True:
            count += 1
    return count


def _confidence(rows: list[dict[str, Any]]) -> dict[str, float | int | None]:
    values = [item for item in (_number(row.get("confidence")) for row in rows) if item is not None]
    summary = describe(values)
    summary["p10"] = percentile(values, 10)
    return summary


def _category_latency(
    rows_20: list[dict[str, Any]],
    rows_16: list[dict[str, Any]],
    by_case: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    names: list[str] = []
    for row in rows_20:
        category = str((by_case.get(str(row.get("case_id"))) or {}).get("category") or "")
        if category and category not in names:
            names.append(category)
    blocks: list[dict[str, Any]] = []
    for name in names:
        ids = {case_id for case_id, case in by_case.items() if case.get("category") == name}
        left = [row for row in rows_20 if str(row.get("case_id")) in ids]
        right = [row for row in rows_16 if str(row.get("case_id")) in ids]
        latency_20 = describe(_latency_values(left))
        latency_16 = describe(_latency_values(right))
        blocks.append(
            {
                "category": name,
                "n": len(left),
                "latency_20l": latency_20,
                "latency_16l": latency_16,
                "median_speedup_ratio": _ratio(latency_20.get("median"), latency_16.get("median")),
            }
        )
    return blocks


def _latency_values(rows: list[dict[str, Any]]) -> list[float]:
    values: list[float] = []
    for row in rows:
        if row.get("model_error"):
            continue
        value = _number(row.get("latency_ms"))
        if value is not None:
            values.append(value)
    return values


def _optional_numbers(rows: list[dict[str, Any]], field: str) -> list[float]:
    values: list[float] = []
    for row in rows:
        if row.get("model_error"):
            continue
        value = _number(row.get(field))
        if value is not None:
            values.append(value)
    return values


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _percent(count: int, total: int) -> float | None:
    if total <= 0:
        return None
    return 100.0 * count / total


def _ratio(numerator: object, denominator: object) -> float | None:
    left = _number(numerator)
    right = _number(denominator)
    if left is None or right is None or right == 0:
        return None
    return left / right


def _reduction(baseline: object, candidate: object) -> float | None:
    left = _number(baseline)
    right = _number(candidate)
    if left is None or right is None or left == 0:
        return None
    return 100.0 * (left - right) / left
