from __future__ import annotations

from rimplayer.latency.commander_cases import build_commander_cases, paired_calls
from rimplayer.latency.openrouter_stats import over_budget, project_cost, summarize_openrouter
from rimplayer.planner.commander_client import commander_messages


def test_prompt_classes_and_pairs_are_balanced() -> None:
    cases = build_commander_cases(150, 42)
    again = build_commander_cases(150, 42)
    assert [item.scenario_id for item in cases] == [item.scenario_id for item in again]
    counts: dict[str, int] = {}
    for item in cases:
        counts[item.category] = counts.get(item.category, 0) + 1
    assert counts == {
        "SIMPLE_COMMANDER": 30,
        "NORMAL_EPOCH_DOSSIER": 60,
        "LARGE_EPOCH_DOSSIER": 60,
    }
    assert [item.category for item in cases[:30]] != ["SIMPLE_COMMANDER"] * 30
    calls = paired_calls(cases, 42)
    assert len(calls) == 300
    seen = {(item.scenario_id, mode) for item, mode in calls}
    assert len(seen) == 300
    assert sum(1 for _, mode in calls if mode == "streaming") == 150


def test_large_dossier_is_longer_than_simple() -> None:
    cases = build_commander_cases(5, 7)
    simple = next(item for item in cases if item.category == "SIMPLE_COMMANDER")
    large = next(item for item in cases if item.category == "LARGE_EPOCH_DOSSIER")
    simple_text = commander_messages(simple.dossier, epoch_days=3)[1]["content"]
    large_text = commander_messages(large.dossier, epoch_days=3)[1]["content"]
    assert "benchmark_case_id" in simple_text
    assert len(large_text) > len(simple_text)
    assert "example" in simple_text


def test_cost_projection_stops_at_the_cap() -> None:
    projected = project_cost(spent=0.30, known_costs=[0.01, 0.03], done=10, planned=300)
    assert projected == 0.30 + 0.02 * 290
    assert over_budget(projected, 0.30, 5.0) is True
    under = project_cost(spent=0.10, known_costs=[0.01, 0.01], done=10, planned=300)
    assert under == 0.10 + 0.01 * 290
    assert over_budget(under, 0.10, 5.0) is False
    assert over_budget(6.0, 0.1, 5.0) is True
    assert over_budget(None, 5.1, 5.0) is True
    assert project_cost(spent=0.0, known_costs=[], done=10, planned=300) is None


def test_summary_separates_timeouts_from_successful_latency() -> None:
    rows = [
        {
            "mode": "non_streaming",
            "category": "SIMPLE_COMMANDER",
            "client_total_ms": 800.0,
            "prompt_chars": 1500,
            "schema_valid": True,
            "provider_error": False,
            "timeout": False,
            "parse_failure": False,
            "cost": 0.001,
            "provider": "deepseek",
        },
        {
            "mode": "streaming",
            "category": "SIMPLE_COMMANDER",
            "client_total_ms": 9000.0,
            "ttft_ms": 400.0,
            "stream_generation_ms": 8000.0,
            "prompt_chars": 1500,
            "schema_valid": False,
            "provider_error": True,
            "timeout": True,
            "parse_failure": False,
            "error_type": "timeout",
            "provider": "deepseek",
        },
    ]
    summary = summarize_openrouter(rows)
    assert summary["timeouts"] == 1
    assert summary["successful"]["non_streaming"]["client_total_ms"]["n"] == 1
    assert summary["successful"]["streaming"]["client_total_ms"]["n"] == 0
    assert summary["all_attempt"]["streaming"]["client_total_ms"]["n"] == 1
    assert summary["error_counts"]["timeout"] == 1
    assert summary["cost"]["total_usd"] == 0.001
