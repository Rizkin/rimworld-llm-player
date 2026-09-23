"""Deterministic scores for the previous grand cycle. Computed before the model call."""

from __future__ import annotations

from rimplayer.grand_strategy.dossier import GrandStrategySummary, ObjectiveScorecard
from rimplayer.grand_strategy.models import GrandDoctrineStatus, GrandObjectiveOutcome, GrandStrategyPlan


def score_grand_plan(
    plan: GrandStrategyPlan,
    *,
    population: int,
    food_days: float,
    medicine: float,
    wealth: float | None = None,
) -> GrandStrategySummary:
    """Score each previous objective. Unobserved metrics stay PARTIAL with that evidence."""
    if plan.status == GrandDoctrineStatus.INVALIDATED:
        cards = [
            ObjectiveScorecard(
                objective_id=item.objective_id,
                title=item.title,
                outcome=GrandObjectiveOutcome.INVALIDATED,
                expected=f"{item.metric_name} {item.target_value}",
                actual="invalidated",
                evidence="The doctrine was invalidated before the cycle closed.",
            )
            for item in plan.primary_goals
        ]
        return GrandStrategySummary(
            grand_strategy_id=plan.grand_strategy_id,
            strategic_thesis=plan.strategic_thesis,
            personality=plan.personality,
            scorecard=cards,
        )
    scored: list[ObjectiveScorecard] = []
    for item in plan.primary_goals:
        actual, outcome, evidence = _score_one(
            item.metric_name,
            item.target_value,
            population=population,
            food_days=food_days,
            medicine=medicine,
            wealth=wealth,
        )
        scored.append(
            ObjectiveScorecard(
                objective_id=item.objective_id,
                title=item.title,
                outcome=outcome,
                expected=f"{item.metric_name} {item.target_value}",
                actual=actual,
                evidence=evidence,
            )
        )
    return GrandStrategySummary(
        grand_strategy_id=plan.grand_strategy_id,
        strategic_thesis=plan.strategic_thesis,
        personality=plan.personality,
        scorecard=scored,
    )


def _score_one(
    metric: str,
    target: float,
    *,
    population: int,
    food_days: float,
    medicine: float,
    wealth: float | None,
) -> tuple[str, GrandObjectiveOutcome, str]:
    observed = {
        "population": float(population),
        "food_days": food_days,
        "medicine": medicine,
        "beds": float(population),
        "defense": 1.0 if population > 0 else 0.0,
    }
    if metric == "wealth":
        if wealth is None:
            return "unobserved", GrandObjectiveOutcome.PARTIAL, "Wealth was not on the snapshot."
        return _compare(metric, target, wealth)
    if metric not in observed:
        return "unobserved", GrandObjectiveOutcome.PARTIAL, f"{metric} is not on the compact snapshot."
    return _compare(metric, target, observed[metric])


def _compare(metric: str, target: float, value: float) -> tuple[str, GrandObjectiveOutcome, str]:
    actual = f"{value:.2f}"
    if value >= target:
        return actual, GrandObjectiveOutcome.SUCCESS, f"{metric} reached {actual} against {target}."
    if value > 0:
        return actual, GrandObjectiveOutcome.PARTIAL, f"{metric} is {actual}, short of {target}."
    return actual, GrandObjectiveOutcome.FAILED, f"{metric} is {actual}, target {target}."
