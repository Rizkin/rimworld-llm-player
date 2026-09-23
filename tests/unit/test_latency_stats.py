from __future__ import annotations

import json
from pathlib import Path

from rimplayer.latency.report import answer_lines, render_report
from rimplayer.latency.scenarios import build_scenarios, render_prompt
from rimplayer.latency.stats import (
    bucket_counts,
    latency_bucket,
    percentile,
    size_bucket,
    summarize_rows,
    trimmed_mean,
)


def test_percentile_and_trimmed_mean() -> None:
    values = [float(item) for item in range(1, 101)]
    assert percentile(values, 50) == 50.5
    assert percentile(values, 0) == 1
    assert percentile(values, 100) == 100
    assert percentile([], 95) is None
    assert trimmed_mean(values, 0.05) == sum(range(6, 96)) / 90


def test_latency_and_size_buckets() -> None:
    assert latency_bucket(250) == "<=250 ms"
    assert latency_bucket(250.1) == "250-500 ms"
    assert latency_bucket(1000) == "750-1000 ms"
    assert latency_bucket(1000.1) == "1-2 sec"
    assert latency_bucket(5000) == "2-5 sec"
    assert latency_bucket(5000.1) == ">5 sec"
    assert size_bucket(1999) == "<2K chars"
    assert size_bucket(2000) == "2-5K"
    assert size_bucket(20000) == ">20K"
    counts = bucket_counts([100.0, 300.0, 6000.0], "latency")
    by_name = {row["bucket"]: row["count"] for row in counts}
    assert by_name["<=250 ms"] == 1
    assert by_name[">5 sec"] == 1
    assert sum(row["count"] for row in counts) == 3


def test_summary_keeps_errors_out_of_successful_latency() -> None:
    rows = [
        {"request_index": 1, "category": "SIMPLE", "needle_wall_ms": 100.0, "planner_total_ms": 110.0,
         "prompt_build_ms": 1.0, "response_parse_ms": 1.0, "semantic_validation_ms": 1.0,
         "policy_validation_ms": 1.0, "reset_ms": 1.0, "prompt_chars": 100, "tool_count": 2,
         "tool_schema_chars": 40, "model_error": False, "empty": False, "escalated": False,
         "semantic_valid": True, "prefill_tps": 1000.0, "decode_tps": 50.0},
        {"request_index": 2, "category": "SIMPLE", "needle_wall_ms": 9000.0, "planner_total_ms": 9010.0,
         "model_error": True, "empty": True, "escalated": True, "prompt_chars": 100, "tool_count": 2,
         "tool_schema_chars": 40},
    ]
    summary = summarize_rows(rows)
    assert summary["n"] == 2
    assert summary["errors"] == 1
    assert summary["successful"]["needle_wall_ms"]["n"] == 1
    assert summary["successful"]["needle_wall_ms"]["median"] == 100.0
    assert summary["all_attempt"]["needle_wall_ms"]["n"] == 2
    assert summary["slowest"][0]["model_error"] is True
    text = render_report({**summary, "warmup": 0})
    assert "Measured requests: 2" in text
    assert "Errors: 1" in text
    answers = "\n".join(answer_lines({**summary, "warmup": 0}))
    assert "1. Needle normally sub-second: yes" in answers


def test_scenarios_are_balanced_shuffled_and_deterministic() -> None:
    first = build_scenarios(50, 42)
    second = build_scenarios(50, 42)
    assert [item.scenario_id for item in first] == [item.scenario_id for item in second]
    counts: dict[str, int] = {}
    for item in first:
        counts[item.category] = counts.get(item.category, 0) + 1
    assert counts == {
        "SIMPLE": 10,
        "NORMAL_RIMWORLD": 10,
        "LARGE_RIMWORLD": 10,
        "TOOL_STRESS": 10,
        "CORPUS_REALISTIC": 10,
    }
    assert [item.category for item in first[:10]] != ["SIMPLE"] * 10
    corpus_ids = [item.corpus_id for item in first if item.category == "CORPUS_REALISTIC"]
    assert len(set(corpus_ids)) >= 10
    simple = next(item for item in first if item.category == "SIMPLE")
    large = next(item for item in first if item.category == "LARGE_RIMWORLD")
    stress = next(item for item in first if item.category == "TOOL_STRESS")
    simple_prompt = render_prompt(simple)
    large_prompt = render_prompt(large)
    stress_prompt = render_prompt(stress)
    assert len(large_prompt) > len(simple_prompt)
    assert len(simple_prompt) <= 2000
    assert len(large_prompt) <= 2000
    assert len(stress_prompt) <= 2000
    assert "Schemas:" not in stress_prompt
    assert stress.schemas_embedded is True
    assert "Schemas:" in stress.observation.commander_brief
    assert len(simple.tools) <= 3


def test_summary_json_roundtrip(tmp_path: Path) -> None:
    summary = summarize_rows(
        [
            {
                "request_index": index + 1,
                "category": "NORMAL_RIMWORLD",
                "scenario_id": f"n-{index}",
                "needle_wall_ms": 200.0 + index,
                "planner_total_ms": 210.0 + index,
                "prompt_build_ms": 0.2,
                "response_parse_ms": 0.1,
                "semantic_validation_ms": 0.1,
                "policy_validation_ms": 0.1,
                "reset_ms": 0.1,
                "prompt_chars": 3000 + index,
                "tool_count": 11,
                "tool_schema_chars": 800,
                "model_error": False,
                "empty": False,
                "escalated": False,
                "semantic_valid": True,
                "prefill_tps": None,
                "decode_tps": None,
            }
            for index in range(5)
        ]
    )
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary), encoding="utf-8")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["successful"]["needle_wall_ms"]["n"] == 5
    assert loaded["prefill_tps"]["n"] == 0
