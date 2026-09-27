"""Offline Needle prompt scenarios built from the production observation shape.

No RimWorld process and no RIMAPI.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Any

from tools.validation.planner_eval import colony_from_snapshot, load_snapshots
from rimplayer.planner.needle import _prompt, _tool_schema
from rimplayer.planner.router import build_observation
from rimplayer.planner.state import PlannerObservation, ToolDefinition
from rimplayer.planner.tools import SEMANTIC_TOOLS
from rimplayer.state import ColonyState
from rimplayer.strategy.models import ConstraintCode, HardConstraint

CATEGORIES: tuple[str, ...] = (
    "SIMPLE",
    "NORMAL_RIMWORLD",
    "LARGE_RIMWORLD",
    "TOOL_STRESS",
    "CORPUS_REALISTIC",
)

POLICY_CONSTRAINTS: tuple[HardConstraint, ...] = (
    HardConstraint(
        code=ConstraintCode.NO_RECRUIT,
        statement="No recruitment until the food buffer is stable.",
    ),
    HardConstraint(
        code=ConstraintCode.NO_RISKY_COMBAT,
        statement="Do not pursue hostiles away from the home area.",
    ),
    HardConstraint(
        code=ConstraintCode.NO_WEALTH_SPIKE,
        statement="Do not hoard wealth while floors are thin.",
    ),
)

_OBJECTIVES: tuple[str, ...] = (
    "Keep food above four days",
    "Finish a bedroom for each colonist",
    "Keep medicine stocked for one wound each",
    "Hold a wood buffer for the next roof",
    "Research a survival weapon only after meals are stable",
    "Keep the freezer above freezing",
    "Do not expand the dining room this epoch",
)

_TRAITS: tuple[str, ...] = (
    "Industrious",
    "Careful",
    "Tough",
    "Nervous",
    "Fast walker",
    "Night owl",
    "Green thumb",
    "Slowpoke",
)
_SKILLS: tuple[str, ...] = (
    "Plants",
    "Construction",
    "Cooking",
    "Medicine",
    "Mining",
    "Crafting",
    "Intellectual",
    "Shooting",
)
_NAMES: tuple[str, ...] = (
    "Asha",
    "Bram",
    "Cora",
    "Dain",
    "Ellis",
    "Faye",
    "Glen",
    "Hana",
    "Ivo",
    "June",
    "Kael",
    "Lark",
    "Moss",
    "Nia",
    "Otto",
    "Pia",
    "Quin",
    "Reed",
    "Sable",
    "Tess",
)
_JOBS: tuple[str, ...] = ("cooking", "constructing", "hauling", "growing", "mining", "researching")
_ALERTS: tuple[str, ...] = (
    "Low food",
    "Need colonist beds",
    "Unroofed stockpile",
    "Blight risk",
    "Minor infection",
    "Recreation low",
)


@dataclass(frozen=True)
class BenchScenario:
    scenario_id: str
    category: str
    corpus_id: str
    observation: PlannerObservation
    tools: tuple[ToolDefinition, ...]
    colony: ColonyState
    schemas_embedded: bool


def build_scenarios(requests: int, seed: int) -> list[BenchScenario]:
    if requests <= 0 or requests % len(CATEGORIES) != 0:
        raise ValueError("requests must be a positive multiple of 5 so the five classes are equal")
    per = requests // len(CATEGORIES)
    rng = random.Random(seed)
    items: list[BenchScenario] = []
    items.extend(_simple(per, rng))
    items.extend(_normal(per, rng))
    items.extend(_large(per, rng))
    items.extend(_tool_stress(per, rng))
    items.extend(_corpus(per, rng))
    rng.shuffle(items)
    return items


def render_prompt(scenario: BenchScenario) -> str:
    return _prompt(scenario.observation, list(scenario.tools))


def schema_chars(tools: tuple[ToolDefinition, ...] | list[ToolDefinition]) -> int:
    payload = [_tool_schema(tool) for tool in tools]
    return len(json.dumps(payload, separators=(",", ":")))


def _simple(count: int, rng: random.Random) -> list[BenchScenario]:
    food_lines = (
        "Food critically low.",
        "Meals run out today.",
        "The nutrient store is nearly empty.",
        "One simple meal remains.",
    )
    quiet_lines = ("No combat.", "The map is quiet.", "No hostiles are on the home tile.")
    asks = ("Choose operational priority.", "Pick the next colony priority.", "Select the semantic action.")
    rows: list[BenchScenario] = []
    for index in range(count):
        k = rng.randint(1, 3)
        tools = tuple(rng.sample(list(SEMANTIC_TOOLS), k))
        population = rng.choice((1, 2, 3))
        food_days = rng.choice((0.1, 0.4, 0.8))
        text = " ".join((rng.choice(food_lines), f"{population} colonists.", rng.choice(quiet_lines), rng.choice(asks)))
        observation = _observation(
            scenario_id=f"SIMPLE-{index:03d}",
            day=rng.randint(1, 4),
            population=population,
            food_days=food_days,
            brief=text,
            tools=tools,
        )
        rows.append(
            _row(
                category="SIMPLE",
                index=index,
                observation=observation,
                tools=tools,
                colony=_colony(population, food_days),
                corpus_id="",
                schemas_embedded=False,
            )
        )
    return rows


def _normal(count: int, rng: random.Random) -> list[BenchScenario]:
    rows: list[BenchScenario] = []
    for index in range(count):
        population = 3
        food_days = rng.choice((1.5, 3.0, 4.5, 8.0))
        hostile = rng.random() < 0.15
        objectives = rng.sample(list(_OBJECTIVES), rng.randint(2, 5))
        brief = "Commander policy Moderate. Objectives: " + "; ".join(objectives)
        alerts = [{"label": name, "severity": "active"} for name in rng.sample(list(_ALERTS), rng.randint(0, 2))]
        observation = _observation(
            scenario_id=f"NORMAL-{index:03d}",
            day=rng.randint(3, 12),
            population=population,
            food_days=food_days,
            brief=brief,
            tools=tuple(SEMANTIC_TOOLS),
            temperature=rng.choice((8.0, 16.0, 22.0, 31.0)),
            health={"bleeding": rng.choice((0, 0, 1)), "downed": 0, "colonists": _compact_people(rng, 3)},
            alerts=alerts,
            resources={
                "food_days": food_days,
                "meals": rng.randint(2, 18),
                "medicine": rng.randint(0, 8),
                "wood": rng.randint(20, 180),
            },
            research={"current": rng.choice(("Smithing", "RecurveBow", None))},
            recent=tuple(f"last:{job}" for job in rng.sample(list(_JOBS), 3)),
            concerns=tuple(objectives[:2]),
            hard_constraints=tuple(item.statement for item in POLICY_CONSTRAINTS),
        )
        rows.append(
            _row(
                category="NORMAL_RIMWORLD",
                index=index,
                observation=observation,
                tools=tuple(SEMANTIC_TOOLS),
                colony=_colony(population, food_days, hostile=hostile),
                corpus_id="",
                schemas_embedded=False,
            )
        )
    return rows


def _large(count: int, rng: random.Random) -> list[BenchScenario]:
    rows: list[BenchScenario] = []
    for index in range(count):
        population = rng.randint(8, 15)
        food_days = rng.choice((2.0, 6.0, 12.0))
        people = _detailed_people(rng, population)
        objectives = rng.sample(list(_OBJECTIVES), rng.randint(4, 6))
        cards = [
            {
                "title": person["name"],
                "trait": person["trait"],
                "best_skill": person["skill"],
                "job": person["job"],
                "health": person["health"],
            }
            for person in people
        ]
        history = [
            f"day {day}: {name} finished {job}"
            for day, (name, job) in enumerate(rng.sample(list(zip(_NAMES, _JOBS, strict=False)), 6), start=2)
        ]
        observation = _observation(
            scenario_id=f"LARGE-{index:03d}",
            day=rng.randint(15, 40),
            population=population,
            food_days=food_days,
            brief="Commander policy Survivalist. Objectives: " + "; ".join(objectives),
            tools=tuple(SEMANTIC_TOOLS),
            temperature=rng.choice((2.0, 18.0, 34.0)),
            health={"bleeding": rng.randint(0, 2), "downed": rng.randint(0, 1), "colonists": people},
            alerts=[{"label": name, "severity": "active"} for name in _ALERTS],
            resources={
                "food_days": food_days,
                "meals_simple": rng.randint(10, 40),
                "meals_fine": rng.randint(0, 8),
                "pemmican": rng.randint(0, 30),
                "medicine": rng.randint(2, 14),
                "herbal": rng.randint(0, 20),
                "wood": rng.randint(80, 400),
                "steel": rng.randint(40, 250),
                "components": rng.randint(0, 12),
                "cloth": rng.randint(10, 80),
                "silver": rng.randint(0, 300),
                "chemfuel": rng.randint(0, 40),
                "stone_blocks": rng.randint(20, 200),
            },
            research={"current": "MicroelectronicsBasics", "finished": ["Smithing", "ComplexFurniture"]},
            recent=tuple(history),
            concerns=tuple(f"{person['name']} concern: {person['health']}" for person in people),
            cards=cards,
            power={"margin": rng.choice((-200, 400, 1200)), "generators": 2, "batteries": 3},
            production={"bills": rng.randint(3, 8), "active": ["simple meal", "stone blocks", "parkas"]},
            defenses={"hostiles": False, "turrets": 0, "traps": rng.randint(0, 4), "walls": "partial"},
        )
        rows.append(
            _row(
                category="LARGE_RIMWORLD",
                index=index,
                observation=observation,
                tools=tuple(SEMANTIC_TOOLS),
                colony=_colony(population, food_days),
                corpus_id="",
                schemas_embedded=False,
            )
        )
    return rows


def _tool_stress(count: int, rng: random.Random) -> list[BenchScenario]:
    schemas = json.dumps([_tool_schema(tool) for tool in SEMANTIC_TOOLS], separators=(",", ":"))
    rows: list[BenchScenario] = []
    for index in range(count):
        population = 3
        food_days = rng.choice((2.0, 5.0, 9.0))
        objectives = rng.sample(list(_OBJECTIVES), 3)
        brief = (
            "Commander policy Moderate. Full production tool catalogue is in force. Objectives: "
            + "; ".join(objectives)
            + " Schemas: "
            + schemas
        )
        observation = _observation(
            scenario_id=f"TOOLS-{index:03d}",
            day=rng.randint(4, 10),
            population=population,
            food_days=food_days,
            brief=brief,
            tools=tuple(SEMANTIC_TOOLS),
            temperature=18.0,
            health={"bleeding": 0, "downed": 0, "colonists": _compact_people(rng, 3)},
            resources={"food_days": food_days, "medicine": 4, "wood": 90},
            recent=("last:cooking", "last:hauling"),
            concerns=tuple(objectives),
        )
        rows.append(
            _row(
                category="TOOL_STRESS",
                index=index,
                observation=observation,
                tools=tuple(SEMANTIC_TOOLS),
                colony=_colony(population, food_days),
                corpus_id="",
                schemas_embedded=True,
            )
        )
    return rows


def _corpus(count: int, rng: random.Random) -> list[BenchScenario]:
    snapshots = load_snapshots()
    if not snapshots:
        raise RuntimeError("planner snapshot corpus is empty")
    counts = [count // len(snapshots)] * len(snapshots)
    order = list(range(len(snapshots)))
    rng.shuffle(order)
    for slot in range(count % len(snapshots)):
        counts[order[slot]] += 1
    rows: list[BenchScenario] = []
    serial = 0
    for snap_index, repeats in enumerate(counts):
        snap = snapshots[snap_index]
        corpus_id = str(snap.get("id") or snap_index)
        colony = colony_from_snapshot(snap)
        observation = build_observation(colony, [], [])
        for _ in range(repeats):
            stamped = observation.model_copy(update={"planner_request_id": f"CORPUS-{serial:03d}"})
            rows.append(
                _row(
                    category="CORPUS_REALISTIC",
                    index=serial,
                    observation=stamped,
                    tools=tuple(SEMANTIC_TOOLS),
                    colony=colony,
                    corpus_id=corpus_id,
                    schemas_embedded=False,
                )
            )
            serial += 1
    rng.shuffle(rows)
    return rows


def _row(
    *,
    category: str,
    index: int,
    observation: PlannerObservation,
    tools: tuple[ToolDefinition, ...],
    colony: ColonyState,
    corpus_id: str,
    schemas_embedded: bool,
) -> BenchScenario:
    return BenchScenario(
        scenario_id=f"{category}-{index:03d}",
        category=category,
        corpus_id=corpus_id,
        observation=observation,
        tools=tools,
        colony=colony,
        schemas_embedded=schemas_embedded,
    )


def _observation(
    *,
    scenario_id: str,
    day: int,
    population: int,
    food_days: float,
    brief: str,
    tools: tuple[ToolDefinition, ...],
    temperature: float | None = None,
    health: dict[str, Any] | None = None,
    alerts: list[dict[str, Any]] | None = None,
    resources: dict[str, Any] | None = None,
    research: dict[str, Any] | None = None,
    recent: tuple[str, ...] = (),
    concerns: tuple[str, ...] = (),
    cards: list[dict[str, Any]] | None = None,
    power: dict[str, Any] | None = None,
    production: dict[str, Any] | None = None,
    defenses: dict[str, Any] | None = None,
    hard_constraints: tuple[str, ...] = (),
) -> PlannerObservation:
    return PlannerObservation(
        planner_request_id=scenario_id,
        observation_game_tick=day * 60_000,
        day=day,
        priorities=["survival", "safety", "food"],
        environment=["temperate"],
        population=population,
        food_days=food_days,
        temperature=temperature,
        health=dict(health or {"bleeding": 0, "downed": 0}),
        alerts=list(alerts or []),
        resources=dict(resources or {"food_days": food_days}),
        research=dict(research or {}),
        power=dict(power or {}),
        production=dict(production or {}),
        defenses=dict(defenses or {}),
        recent_strategic_decisions=list(recent),
        unresolved_tasks=list(concerns),
        strategy_cards=list(cards or []),
        semantic_tools=[tool.name for tool in tools],
        commander_brief=brief,
        hard_constraints=list(hard_constraints),
    )


def _colony(population: int, food_days: float, *, hostile: bool = False) -> ColonyState:
    colony = ColonyState(
        game_tick=1,
        day=1,
        pawns=[{"id": index + 1} for index in range(population)],
    )
    colony.derived.living_colonists = population
    colony.derived.food_days = food_days
    colony.derived.hostile_presence = hostile
    colony.derived.fire_emergency = False
    return colony


def _compact_people(rng: random.Random, count: int) -> list[dict[str, str]]:
    names = rng.sample(list(_NAMES), count)
    return [
        {"name": name, "job": rng.choice(_JOBS), "health": rng.choice(("well", "bruised", "hungry"))}
        for name in names
    ]


def _detailed_people(rng: random.Random, count: int) -> list[dict[str, str]]:
    names = [f"{_NAMES[index % len(_NAMES)]}-{index}" for index in range(count)]
    return [
        {
            "name": name,
            "trait": rng.choice(_TRAITS),
            "skill": f"{rng.choice(_SKILLS)} {rng.randint(3, 14)}",
            "job": rng.choice(_JOBS),
            "health": rng.choice(("well", "cut on arm", "flu mild", "resting")),
        }
        for name in names
    ]
