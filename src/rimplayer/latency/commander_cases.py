"""Commander dossiers for the offline-from-RimWorld OpenRouter latency benchmark.

Prompts go through the production Commander message builder. No RIMAPI.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from rimplayer.strategy.models import (
    EpochAssessment,
    EpochDossier,
    ObjectiveScore,
    PersonalityPreset,
)
from rimplayer.strategy.profiles import preset_profile

PROMPT_CLASSES: tuple[str, ...] = (
    "SIMPLE_COMMANDER",
    "NORMAL_EPOCH_DOSSIER",
    "LARGE_EPOCH_DOSSIER",
)
EPOCH_DAYS = 3


@dataclass(frozen=True)
class CommanderCase:
    scenario_id: str
    category: str
    pair_id: str
    dossier: EpochDossier


def build_commander_cases(prompt_count: int, seed: int) -> list[CommanderCase]:
    """`prompt_count` unique dossiers. Caller sends each one twice (stream and not)."""
    if prompt_count <= 0 or prompt_count % 5 != 0:
        raise ValueError("prompt count must be a positive multiple of 5")
    simple = prompt_count // 5
    normal = simple * 2
    large = simple * 2
    rng = random.Random(seed)
    rows: list[CommanderCase] = []
    rows.extend(_simple(simple, rng))
    rows.extend(_normal(normal, rng))
    rows.extend(_large(large, rng))
    rng.shuffle(rows)
    return rows


def paired_calls(cases: list[CommanderCase], seed: int) -> list[tuple[CommanderCase, str]]:
    calls: list[tuple[CommanderCase, str]] = []
    for case in cases:
        calls.append((case, "non_streaming"))
        calls.append((case, "streaming"))
    random.Random(seed).shuffle(calls)
    return calls


def _simple(count: int, rng: random.Random) -> list[CommanderCase]:
    rows: list[CommanderCase] = []
    for index in range(count):
        case_id = f"SIMPLE_COMMANDER-{index:03d}"
        population = 3
        food = rng.choice((4.0, 6.0, 8.0))
        summary = "\n".join(
            [
                f"benchmark_case_id: {case_id}",
                "personality: Moderate",
                _vector_line(PersonalityPreset.MODERATE),
                f"population: {population} stable, deaths 0, recruits 0",
                f"food_days: {food}, medicine: enough for two tendings",
                "emergencies: none",
                "research: choose the next survival project",
                "objectives: hold the food buffer; keep one research project moving",
                "needle: one legal operational call, no escalation",
            ]
        )
        rows.append(
            _case(
                case_id,
                "SIMPLE_COMMANDER",
                population=population,
                food_before=food,
                food_after=food,
                scores=_scores(("food", "Hold four food days", "4 days", f"{food} days", EpochAssessment.SUCCESS)),
                alerts={},
                cards=["food-buffer"],
                summary=summary,
                needle_plans=1,
            )
        )
    return rows


def _normal(count: int, rng: random.Random) -> list[CommanderCase]:
    rows: list[CommanderCase] = []
    titles = (
        ("food", "Food buffer", "4 days"),
        ("med", "Medicine reserve", "6 tendings"),
        ("beds", "Bedroom each", "3 beds"),
        ("research", "Smithing", "finished"),
        ("defense", "Perimeter", "one choke"),
        ("power", "Battery margin", "positive"),
        ("mood", "Recreation", "no breaks"),
    )
    for index in range(count):
        case_id = f"NORMAL_EPOCH_DOSSIER-{index:03d}"
        picked = rng.sample(list(titles), rng.randint(3, 7))
        scores = [
            _score(name, title, target, "met" if rng.random() > 0.3 else "short", EpochAssessment.PARTIAL)
            for name, title, target in picked
        ]
        population_before = 3
        deaths = rng.choice((0, 0, 1))
        recruits = rng.choice((0, 1))
        population_after = population_before - deaths + recruits
        food_before = rng.choice((1.5, 3.0, 5.0))
        food_after = rng.choice((2.0, 4.5, 7.0))
        summary = "\n".join(
            [
                f"benchmark_case_id: {case_id}",
                "personality: Moderate",
                _vector_line(PersonalityPreset.MODERATE),
                f"population: {population_before} -> {population_after}, deaths {deaths}, recruits {recruits}",
                f"food_days: {food_before} -> {food_after}",
                "medicine: 4 industrial, 8 herbal",
                "alerts: low food 1, beds 1, idle 1",
                "research: Smithing in progress",
                "production: simple meals bill, stone blocks bill",
                "defense: no active raid, one drafted fighter",
                "roles: cook, builder, plant worker",
                "strategy cards: food buffer, bedroom, research survival",
                "dlc: Royalty held, Ideology quiet, Biotech unused, Anomaly quiet",
                "needle: operational calls stayed inside policy, one escalation",
            ]
        )
        rows.append(
            _case(
                case_id,
                "NORMAL_EPOCH_DOSSIER",
                population=population_after,
                population_before=population_before,
                food_before=food_before,
                food_after=food_after,
                deaths=deaths,
                recruits=recruits,
                scores=scores,
                alerts={"low_food": 1, "beds": 1, "idle": 1},
                cards=["food-buffer", "bedroom", "research-survival"],
                summary=summary,
                needle_plans=rng.randint(4, 8),
            )
        )
    return rows


def _large(count: int, rng: random.Random) -> list[CommanderCase]:
    rows: list[CommanderCase] = []
    for index in range(count):
        case_id = f"LARGE_EPOCH_DOSSIER-{index:03d}"
        population_before = rng.randint(10, 16)
        deaths = rng.randint(1, 3)
        recruits = rng.randint(1, 3)
        population_after = max(8, population_before - deaths + recruits)
        roles = [
            f"{name}: {job}, {health}"
            for name, job, health in rng.sample(
                (
                    ("Asha", "cook", "well"),
                    ("Bram", "builder", "cut arm"),
                    ("Cora", "doctor", "well"),
                    ("Dain", "grower", "flu"),
                    ("Ellis", "miner", "well"),
                    ("Faye", "researcher", "well"),
                    ("Glen", "hunter", "resting"),
                    ("Hana", "crafter", "well"),
                    ("Ivo", "hauler", "well"),
                    ("June", "warden", "well"),
                    ("Kael", "shooter", "bruise"),
                    ("Lark", "plants", "well"),
                ),
                k=min(population_after, 8),
            )
        ]
        scores = [
            _score(name, title, target, result, assessment)
            for name, title, target, result, assessment in (
                ("food", "Food buffer", "8 days", "6 days", EpochAssessment.PARTIAL),
                ("med", "Hospital", "4 beds", "2 beds", EpochAssessment.PARTIAL),
                ("defense", "Killbox", "finished", "walls up", EpochAssessment.PARTIAL),
                ("research", "Microelectronics", "started", "Smithing done", EpochAssessment.SUCCESS),
                ("trade", "Silver reserve", "500", "220", EpochAssessment.FAILED),
                ("royal", "Throne room", "modest", "unstarted", EpochAssessment.CANCELLED),
                ("ideology", "Temple", "altar", "ritual held", EpochAssessment.PARTIAL),
                ("bio", "Gene bank", "one", "none", EpochAssessment.FAILED),
            )
        ]
        summary = "\n".join(
            [
                f"benchmark_case_id: {case_id}",
                "personality: Moderate",
                _vector_line(PersonalityPreset.MODERATE),
                f"population: {population_before} -> {population_after}, deaths {deaths}, recruits {recruits}",
                "food_days: 3.5 -> 6.0, medicine 12 industrial",
                "combat: one raid repelled, two colonists injured, no colony wipe",
                "research: Smithing finished, Microelectronics started",
                "production: meals, stone, parkas, medicine bills",
                "defense: partial stone wall, no turrets",
                "pawns: " + "; ".join(roles),
                "strategy cards: food buffer, hospital, perimeter, research, trade, throne, temple",
                "dlc: Royalty title quest waiting, Ideology altar built, Biotech gene bank absent, Anomaly quiet",
                "risks: food dip after raid, doctor injured, silver low, no comms console",
                "needle: twelve operational calls, two policy rejections, one strategic-review request",
            ]
        )
        rows.append(
            _case(
                case_id,
                "LARGE_EPOCH_DOSSIER",
                population=population_after,
                population_before=population_before,
                food_before=3.5,
                food_after=6.0,
                deaths=deaths,
                recruits=recruits,
                scores=scores,
                alerts={"raid": 1, "medical": 2, "low_silver": 1, "beds": 1},
                cards=["food-buffer", "hospital", "perimeter", "research", "trade", "throne", "temple"],
                summary=summary,
                needle_plans=12,
                policy_rejections=2,
            )
        )
    return rows


def _vector_line(preset: PersonalityPreset) -> str:
    vector = preset_profile(preset, epoch_length_days=EPOCH_DAYS).vector
    return (
        "policy_vector: "
        f"survival {vector.survival_priority}, expansion {vector.expansion_appetite}, "
        f"combat {vector.combat_aggression}, research {vector.research_ambition}, "
        f"recruitment {vector.recruitment_appetite}, wealth {vector.wealth_tolerance}"
    )


def _score(
    name: str,
    title: str,
    target: str,
    result: str,
    assessment: EpochAssessment,
) -> ObjectiveScore:
    return ObjectiveScore(
        objective_id=name,
        title=title,
        target=target,
        result=result,
        assessment=assessment,
        short_rationale=f"{title} ended {assessment.value.lower()}",
    )


def _scores(
    item: tuple[str, str, str, str, EpochAssessment],
) -> list[ObjectiveScore]:
    return [_score(*item)]


def _case(
    case_id: str,
    category: str,
    *,
    population: int,
    food_before: float,
    food_after: float,
    scores: list[ObjectiveScore],
    alerts: dict[str, int],
    cards: list[str],
    summary: str,
    needle_plans: int,
    population_before: int | None = None,
    deaths: int = 0,
    recruits: int = 0,
    policy_rejections: int = 0,
) -> CommanderCase:
    dossier = EpochDossier(
        epoch_id=case_id,
        start_day=12,
        end_day=15,
        personality_name="Moderate",
        population_before=population if population_before is None else population_before,
        population_after=population,
        food_days_before=food_before,
        food_days_after=food_after,
        deaths=deaths,
        recruits=recruits,
        objective_scores=scores,
        alert_counts=alerts,
        needle_plan_count=needle_plans,
        commander_calls=1,
        policy_rejections=policy_rejections,
        strategy_card_ids=cards,
        controller_failures=0,
        summary=summary,
    )
    return CommanderCase(scenario_id=case_id, category=category, pair_id=case_id, dossier=dossier)
