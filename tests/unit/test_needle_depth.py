"""Needle depth benchmark: labels, pairing, CLI, artifact schema. No model calls."""

from __future__ import annotations

from pathlib import Path

from rimplayer.cli import build_parser
from rimplayer.latency.depth_cases import build_depth_cases, case_prompt
from rimplayer.latency.depth_compare import (
    EQUIVALENT_TOOL_GROUPS,
    PAIRED_MODEL_KEYS,
    classify_pair,
    is_potential_regression,
    pair_outputs,
    select_quality_sample,
    summarize_depth,
)
from rimplayer.latency.depth_models import bits_flag_available, layer_build_argv, layers_flag_available
from rimplayer.latency.depth_report import terminal_summary


def _valid() -> dict[str, bool]:
    return {
        "schema_valid": True,
        "semantic_valid": True,
        "policy_valid": True,
        "capability_valid": True,
    }


def _model(
    calls: list[dict[str, object]] | None = None,
    *,
    empty: bool = False,
    escalation: bool = False,
    validation: dict[str, bool] | None = None,
    confidence: float | None = 0.9,
    latency: float = 100.0,
) -> dict[str, object]:
    return {
        "latency_ms": latency,
        "confidence": confidence,
        "calls": calls or [],
        "validation": validation or _valid(),
        "raw": {"function_calls": calls or []},
        "reasoning": "because",
        "empty": empty,
        "escalation": escalation,
    }


def _call(name: str, **arguments: object) -> dict[str, object]:
    return {"name": name, "arguments": arguments}


def test_comparison_labels() -> None:
    power = _model([_call("prioritize_power")])
    power_days = _model([_call("prioritize_power", days=4)])
    food = _model([_call("increase_meal_production")])
    review = _model([_call("request_strategic_review")], escalation=True)
    empty = _model([], empty=True, escalation=True)
    invalid = _model([_call("draft pawn")], validation={**_valid(), "capability_valid": False})
    assert classify_pair(power, power) == "EXACT_MATCH"
    assert classify_pair(power, power_days) == "SAME_TOOL_DIFFERENT_ARGUMENTS"
    assert classify_pair(power, food) == "DIFFERENT_TOOL"
    assert classify_pair(power, review) == "20L_ACTION_16L_ESCALATION"
    assert classify_pair(review, power) == "20L_ESCALATION_16L_ACTION"
    assert classify_pair(empty, empty) == "BOTH_ESCALATE"
    assert classify_pair(review, review) == "BOTH_ESCALATE"
    assert classify_pair(empty, review) == "20L_EMPTY"
    assert classify_pair(empty, power) == "20L_EMPTY"
    assert classify_pair(power, empty) == "16L_EMPTY"
    assert classify_pair(invalid, power) == "20L_INVALID"
    assert classify_pair(power, invalid) == "16L_INVALID"
    assert classify_pair(invalid, invalid) == "16L_INVALID"
    assert EQUIVALENT_TOOL_GROUPS == ()
    delay = _model([_call("delay_expansion")])
    posture = _model([_call("set_expansion_posture", posture="delay")])
    assert classify_pair(delay, posture) == "DIFFERENT_TOOL"


def test_regression_rules_and_canonical_tool_change() -> None:
    case = {"case_id": "canonical:low_power", "category": "CANONICAL", "input": "obs"}
    left = _model([_call("prioritize_power")], confidence=0.95, latency=2000)
    right = _model([_call("prioritize_power")], confidence=0.7, latency=1000)
    paired = {
        "case_id": case["case_id"],
        "input": "obs",
        "model_20l": left,
        "model_16l": right,
        "comparison": "EXACT_MATCH",
    }
    assert is_potential_regression(case, paired) is True
    same_tool = _model([_call("delay_expansion")], confidence=0.9)
    assert is_potential_regression(case, {**paired, "model_16l": same_tool}) is True
    normal = {"case_id": "normal:NORMAL-000", "category": "NORMAL_RIMWORLD"}
    different = _model([_call("delay_expansion")])
    assert is_potential_regression(
        normal,
        {"model_20l": left, "model_16l": different, "comparison": "DIFFERENT_TOOL"},
    ) is False
    empty = _model([], empty=True, escalation=True)
    assert is_potential_regression(normal, {"model_20l": left, "model_16l": empty}) is True


def test_pairing_schema_and_summary() -> None:
    cases = [
        {"case_id": "canonical:low_power", "category": "CANONICAL", "input": "alpha", "scenario_name": "low_power"},
        {"case_id": "normal:NORMAL-000", "category": "NORMAL_RIMWORLD", "input": "beta", "scenario_name": "NORMAL-000"},
    ]
    def _row(model: dict[str, object], case_id: str, prefill: float, decode: float) -> dict[str, object]:
        return {**model, "case_id": case_id, "prefill_tps": prefill, "decode_tps": decode}

    rows_20 = [
        _row(_model([_call("prioritize_power")], latency=2000, confidence=0.9), cases[0]["case_id"], 500, 200),
        _row(_model([_call("delay_expansion")], latency=1800, confidence=0.8), cases[1]["case_id"], 400, 180),
    ]
    rows_16 = [
        _row(_model([_call("prioritize_power")], latency=1000, confidence=0.9), cases[0]["case_id"], 800, 300),
        _row(_model([_call("prioritize_defenses")], latency=900, confidence=0.5), cases[1]["case_id"], 700, 250),
    ]
    paired = pair_outputs(cases, rows_20, rows_16)
    assert set(paired[0]) == {"case_id", "input", "model_20l", "model_16l", "comparison"}
    assert set(paired[0]["model_20l"]) == set(PAIRED_MODEL_KEYS)
    assert paired[0]["comparison"] == "EXACT_MATCH"
    assert paired[1]["comparison"] == "DIFFERENT_TOOL"
    summary = summarize_depth(cases, rows_20, rows_16, paired)
    assert summary["n"] == 2
    assert summary["median_speedup_ratio"] is not None
    assert float(summary["median_speedup_ratio"]) > 1
    assert summary["different_tool_percent"] == 50.0
    assert summary["confidence_drop_case_ids"] == ["normal:NORMAL-000"]
    assert summary["previous_20l_reference_mixed_into_distribution"] is False
    text = terminal_summary(
        {
            **summary,
            "quality_path": "QUALITY_COMPARISON.md",
            "regression_path": "POTENTIAL_16L_REGRESSIONS.md",
        }
    )
    labels = [
        "NEEDLE 20L VS 16L",
        "20L median:",
        "16L median:",
        "speedup:",
        "20L P95:",
        "16L P95:",
        "speedup:",
        "20L valid:",
        "16L valid:",
        "different outputs:",
        "extra 16L escalations:",
        "extra 16L invalid:",
        "Quality dump:",
        "Potential regressions:",
    ]
    cursor = 0
    for label in labels:
        found = text.find(label, cursor)
        assert found >= cursor
        cursor = found + len(label)


def test_quality_sample_has_no_shared_ids() -> None:
    cases = []
    paired = []
    for index in range(20):
        case_id = f"normal:NORMAL-{index:03d}"
        cases.append(
            {
                "case_id": case_id,
                "category": "NORMAL_RIMWORLD",
                "scenario_name": f"NORMAL-{index:03d}",
                "input": "x",
            }
        )
        if index < 10:
            right_calls = [_call("prioritize_power")]
            comparison = "EXACT_MATCH"
        else:
            right_calls = [_call("delay_expansion")]
            comparison = "DIFFERENT_TOOL"
        paired.append(
            {
                "case_id": case_id,
                "input": "x",
                "model_20l": _model([_call("prioritize_power")], latency=float((index + 1) * 2)),
                "model_16l": _model(right_calls, latency=float(index + 1)),
                "comparison": comparison,
            }
        )
    sample = select_quality_sample(cases, paired)
    seen: list[str] = []
    for group in sample.values():
        assert len(group) == 5
        seen.extend(group)
    assert len(seen) == len(set(seen))


def test_cli_needle_depth_defaults() -> None:
    parser = build_parser()
    parsed = parser.parse_args(
        ["latency", "needle-depth", "--layers", "20", "16", "--cases", "100", "--warmup", "20", "--seed", "42"]
    )
    assert parsed.latency_command == "needle-depth"
    assert parsed.layers == [20, 16]
    assert parsed.cases == 100
    assert parsed.warmup == 20
    assert parsed.seed == 42
    assert parsed.dump_quality is True
    assert parsed.realistic_repeats == 1
    disabled = parser.parse_args(["latency", "needle-depth", "--no-dump-quality"])
    assert disabled.dump_quality is False


def test_build_requires_bits_flag() -> None:
    help_text = "usage: needle build [-h] [--out OUT] [--layers LAYERS] [checkpoint]"
    assert layers_flag_available(help_text) is True
    assert bits_flag_available(help_text) is False
    assert layer_build_argv(Path("needle"), Path("weights.safetensors"), 16, Path("out.cact"), help_text) is None


def test_ladder_slice_preserves_cq_bits(tmp_path: Path) -> None:
    from rimplayer.latency.depth_models import inspect_cact, quantization_matches, slice_cact_to_depth

    source = Path("runtime/models/needle3.cact")
    if not source.is_file():
        return
    destination = tmp_path / "needle3_16L.cact"
    meta = slice_cact_to_depth(source, destination, 16)
    assert meta["layers"] == 16
    assert destination.is_file()
    left = inspect_cact(source)
    right = inspect_cact(destination)
    assert right["layers"] == 16
    assert quantization_matches(left, right)
    assert right["size"] < left["size"]
    assert meta["selected_layers"] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 16, 17, 19]

def test_depth_cases_are_deterministic_and_canonical_once() -> None:
    first = build_depth_cases(2, 42, realistic_repeats=2)
    second = build_depth_cases(2, 42, realistic_repeats=2)
    assert [row["case_id"] for row in first] == [row["case_id"] for row in second]
    canonical = [row for row in first if row["category"] == "CANONICAL"]
    assert len(canonical) == 12
    assert len({row["scenario_name"] for row in canonical}) == 12
    normal = [row for row in first if row["category"] == "NORMAL_RIMWORLD"]
    assert len(normal) == 4
    assert normal[0]["input"] == case_prompt(normal[0])
    assert canonical[0]["input"] == case_prompt(canonical[0])
    assert "api_key" not in canonical[0]["input"].lower()
    assert canonical[0]["tool_names"]
    assert canonical[0]["hard_constraints"]
