"""Paired depth-benchmark cases. No Needle process and no RIMAPI."""

from __future__ import annotations

import json
import random
from typing import Any

from rimplayer.latency.scenarios import POLICY_CONSTRAINTS
from rimplayer.latency.scenarios import _normal as normal_scenarios
from rimplayer.planner.eval import colony_from_snapshot, load_snapshots
from rimplayer.planner.needle import _prompt
from rimplayer.planner.router import build_observation
from rimplayer.planner.state import PlannerObservation, ToolDefinition
from rimplayer.planner.tools import SEMANTIC_TOOLS
from rimplayer.state import ColonyState


def hard_constraint_rows() -> list[dict[str, str]]:
    """The same Commander constraints the Needle latency runner scores."""
    return [{"code": item.code.value, "statement": item.statement} for item in POLICY_CONSTRAINTS]


def build_depth_cases(realistic: int, seed: int, *, realistic_repeats: int = 1) -> list[dict[str, Any]]:
    """Canonical snapshots once, then NORMAL_RIMWORLD from `_normal`, repeated in order."""
    if realistic <= 0:
        raise ValueError("realistic cases must be positive")
    if realistic_repeats <= 0:
        raise ValueError("realistic_repeats must be positive")
    rows: list[dict[str, Any]] = []
    rows.extend(_canonical_cases())
    generated = normal_scenarios(realistic, random.Random(seed))
    for repeat in range(realistic_repeats):
        for scenario in generated:
            suffix = "" if repeat == 0 else f"#{repeat + 1}"
            rows.append(
                _pack(
                    case_id=f"normal:{scenario.observation.planner_request_id}{suffix}",
                    category="NORMAL_RIMWORLD",
                    scenario_name=scenario.observation.planner_request_id,
                    observation=scenario.observation,
                    tools=list(scenario.tools),
                    colony=scenario.colony,
                    repeat_index=repeat,
                )
            )
    return rows


def case_prompt(case: dict[str, Any]) -> str:
    observation = PlannerObservation.model_validate(case["observation"])
    tools = tools_for_names(list(case["tool_names"]))
    return _prompt(observation, tools)


def tools_for_names(names: list[str]) -> list[ToolDefinition]:
    by_name = {tool.name: tool for tool in SEMANTIC_TOOLS}
    resolved: list[ToolDefinition] = []
    for name in names:
        tool = by_name.get(name)
        if tool is None:
            raise ValueError(f"unknown semantic tool {name}")
        resolved.append(tool)
    return resolved


def colony_for_case(case: dict[str, Any]) -> ColonyState:
    return ColonyState.model_validate(case["colony"])


def write_cases(path: Any, cases: list[dict[str, Any]]) -> None:
    lines = [json.dumps(case, separators=(",", ":"), ensure_ascii=False) for case in cases]
    text = "\n".join(lines) + ("\n" if lines else "")
    path.write_text(text, encoding="utf-8")


def read_cases(path: Any) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError("case row must be an object")
        cases.append(payload)
    return cases


def _canonical_cases() -> list[dict[str, Any]]:
    snapshots = load_snapshots()
    if not snapshots:
        raise RuntimeError("planner snapshot corpus is empty")
    rows: list[dict[str, Any]] = []
    for snap in snapshots:
        scenario_name = str(snap.get("id") or "")
        if not scenario_name:
            raise RuntimeError("canonical snapshot is missing id")
        colony = colony_from_snapshot(snap)
        observation = build_observation(colony, [], [])
        observation = observation.model_copy(update={"planner_request_id": f"CANONICAL-{scenario_name}"})
        rows.append(
            _pack(
                case_id=f"canonical:{scenario_name}",
                category="CANONICAL",
                scenario_name=scenario_name,
                observation=observation,
                tools=list(SEMANTIC_TOOLS),
                colony=colony,
                repeat_index=0,
            )
        )
    return rows


def _pack(
    *,
    case_id: str,
    category: str,
    scenario_name: str,
    observation: PlannerObservation,
    tools: list[ToolDefinition],
    colony: ColonyState,
    repeat_index: int,
) -> dict[str, Any]:
    observation_payload = observation.model_dump(mode="json")
    restored = PlannerObservation.model_validate(observation_payload)
    colony_payload = colony.model_dump(mode="json")
    ColonyState.model_validate(colony_payload)
    prompt = _prompt(restored, tools)
    encoded = prompt.encode("utf-8")
    return {
        "case_id": case_id,
        "category": category,
        "scenario_name": scenario_name,
        "input": prompt,
        "input_chars": len(prompt),
        "input_bytes": len(encoded),
        "tool_names": [tool.name for tool in tools],
        "hard_constraints": hard_constraint_rows(),
        "active_strategic_objective": _objective(restored),
        "population": restored.population,
        "food_days": restored.food_days,
        "repeat_index": repeat_index,
        "observation": observation_payload,
        "colony": colony_payload,
    }


def _objective(observation: PlannerObservation) -> str:
    brief = observation.commander_brief.strip()
    marker = "Objectives:"
    if marker in brief:
        return brief.split(marker, 1)[1].strip()
    return brief

