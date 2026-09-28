from __future__ import annotations

from rimplayer.planner.state import PlannerObservation
from rimplayer.strategy.needle_context import (
    MAX_COMMITMENT_LINES,
    MAX_SIGNAL_LINE_CHARS,
    NeedleContextBuilder,
    commitment_lines,
    request_from_observation,
    signal_lines,
)


def _obs(**kwargs: object) -> PlannerObservation:
    base: dict[str, object] = {
        "planner_request_id": "t1",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 4.0,
        "commander_brief": "Commander policy Moderate. Objectives: Keep food above four days",
        "hard_constraints": ["No recruitment until the food buffer is stable."],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def test_empty_phase2_inputs_leave_context_unchanged() -> None:
    plain = NeedleContextBuilder().build(request_from_observation(_obs()))
    empty = NeedleContextBuilder().build(
        request_from_observation(_obs().model_copy(update={"active_commitments": [], "monitoring_signals": []}))
    )
    assert plain.text == empty.text
    assert "commitments" not in plain.section_chars and "signals" not in plain.section_chars


def test_phase2_fields_are_excluded_from_observation_dumps() -> None:
    obs = _obs().model_copy(
        update={"active_commitments": ["food.days_at_least:3 [ACTIVE] due 20h"], "monitoring_signals": ["x"]}
    )
    dumped = obs.model_dump()
    assert "active_commitments" not in dumped and "monitoring_signals" not in dumped
    assert obs.model_dump_json() == _obs().model_dump_json()


def test_active_commitments_rendered_bounded() -> None:
    rows = [f"workforce.work_type_covered:Work{i} [ACTIVE] due {i}.0h" for i in range(9)]
    obs = _obs().model_copy(update={"active_commitments": rows})
    built = NeedleContextBuilder().build(request_from_observation(obs))
    lines = [line for line in built.text.splitlines() if line.startswith("COMMIT ")]
    assert 1 <= len(lines) <= MAX_COMMITMENT_LINES
    assert lines[0].startswith("COMMIT workforce.work_type_covered:Work0")
    assert built.call_needle
    assert len(commitment_lines(rows)) == MAX_COMMITMENT_LINES


def test_signal_line_is_mandatory_and_capped() -> None:
    signals = [f"CRITICAL signal_{i}=value" for i in range(30)]
    [line] = signal_lines(signals)
    assert len(line) <= MAX_SIGNAL_LINE_CHARS
    obs = _obs().model_copy(update={"monitoring_signals": signals})
    built = NeedleContextBuilder().build(request_from_observation(obs))
    assert line in built.text.splitlines()
    assert built.call_needle and not built.oversize
