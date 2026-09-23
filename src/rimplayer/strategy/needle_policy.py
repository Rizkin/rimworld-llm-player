"""Needle proposals are checked against Commander hard constraints. Needle cannot replace policy."""

from __future__ import annotations

from rimplayer.strategy.models import (
    ConstraintCode,
    HardConstraint,
    OperationalProposal,
    PolicyVerdict,
)

_RECRUIT_TOOLS = frozenset({"recruit_prisoner", "accept_colonist", "recruit"})


def validate_proposal(
    proposal: OperationalProposal,
    constraints: list[HardConstraint],
    *,
    population: int,
    food_days: float,
) -> PolicyVerdict:
    for rule in constraints:
        if rule.code == ConstraintCode.NO_RECRUIT and proposal.tool in _RECRUIT_TOOLS:
            return PolicyVerdict(
                accepted=False,
                code="REJECTED_POLICY_CONSTRAINT",
                short_rationale=rule.statement,
            )
        if rule.code == ConstraintCode.MAX_POPULATION_UNTIL_FOOD and proposal.tool in _RECRUIT_TOOLS:
            limit = rule.max_population if rule.max_population is not None else 6
            food_need = rule.min_food_days if rule.min_food_days is not None else 8.0
            if population >= limit and food_days < food_need:
                return PolicyVerdict(
                    accepted=False,
                    code="REJECTED_POLICY_CONSTRAINT",
                    short_rationale=rule.statement,
                )
        if rule.code == ConstraintCode.NO_RISKY_COMBAT and proposal.tool in {"pursue_hostiles", "raid"}:
            return PolicyVerdict(
                accepted=False,
                code="REJECTED_POLICY_CONSTRAINT",
                short_rationale=rule.statement,
            )
        if rule.code == ConstraintCode.NO_WEALTH_SPIKE and proposal.tool in {"stockpile_wealth", "hoard"}:
            return PolicyVerdict(
                accepted=False,
                code="REJECTED_POLICY_CONSTRAINT",
                short_rationale=rule.statement,
            )
    return PolicyVerdict(accepted=True, code="ACCEPTED", short_rationale=proposal.rationale or "within policy")
