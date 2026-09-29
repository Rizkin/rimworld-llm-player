"""Deterministic ObjectiveCandidate generation from observed state + active directive domains.

A candidate exists only for a gap: its completion predicate currently evaluates NOT_SATISFIED.
Every rule that yields no candidate records a CandidateExclusion.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from rimplayer.commitments.actionability import actionability
from rimplayer.commitments.domain import Domain
from rimplayer.commitments.models import (
    CandidateExclusion,
    CandidateSet,
    ObjectiveCandidate,
    PredicateOutcome,
    TargetRef,
)
from rimplayer.commitments.predicates import (
    accessible_meal_units,
    current_research,
    evaluate,
    living_colonists,
    medicine_units,
)
from rimplayer.state import ColonyState
from rimplayer.work_policy import pawn_work_priority_map, work_type_blocked

MAX_CANDIDATES = 12

GUARDIAN_DOMAINS: dict[str, frozenset[Domain]] = {
    "FOOD_AGRICULTURE": frozenset({Domain.FOOD, Domain.LOGISTICS}),
    "MEDICAL_HEALTH": frozenset({Domain.MEDICAL, Domain.POPULATION}),
    "POPULATION_WORKFORCE": frozenset({Domain.WORKFORCE, Domain.POPULATION}),
    "RESOURCES_LOGISTICS": frozenset({Domain.LOGISTICS}),
    "TECHNOLOGY_RESEARCH": frozenset({Domain.RESEARCH}),
}

SURVIVAL_WORK = ("Cooking", "Doctor")
DOMAIN_WORK: tuple[tuple[str, Domain], ...] = (
    ("Growing", Domain.FOOD),
    ("Hauling", Domain.WORKFORCE),
    ("Construction", Domain.WORKFORCE),
    ("Research", Domain.RESEARCH),
)


def active_domains(guardians: Iterable[str]) -> frozenset[Domain]:
    domains: set[Domain] = set()
    for guardian in guardians:
        domains |= GUARDIAN_DOMAINS.get(str(guardian), frozenset())
    return frozenset(domains)


class _Builder:
    def __init__(self, state: ColonyState, domains: frozenset[Domain]) -> None:
        self.state = state
        self.domains = domains
        self.tick = int(state.game_tick)
        self.candidates: list[ObjectiveCandidate] = []
        self.exclusions: list[CandidateExclusion] = []

    def exclude(self, rule: str, reason: Any, detail: str = "") -> None:
        self.exclusions.append(CandidateExclusion(rule=rule, reason=reason, detail=detail))

    def evidence(self, **fields: object) -> list[str]:
        return [f"obs:{self.tick}:{name}={value}" for name, value in sorted(fields.items())]

    def offer(
        self,
        rule: str,
        *,
        objective_id: str,
        domain: Domain,
        predicate_id: str,
        args: dict[str, bool | int | float | str],
        horizon: tuple[float, float],
        guardian: str,
        summary: str,
        target: TargetRef | None = None,
    ) -> None:
        result = evaluate(predicate_id, args, self.state)
        if result.outcome == PredicateOutcome.UNKNOWN:
            self.exclude(rule, "READBACK_UNAVAILABLE", result.detail)
            return
        if result.outcome == PredicateOutcome.SATISFIED:
            self.exclude(rule, "SATISFIED", objective_id)
            return
        self.candidates.append(
            ObjectiveCandidate(
                objective_id=objective_id,
                domain=domain,
                target=target,
                completion_predicate_id=predicate_id,
                completion_args=dict(args),
                allowed_horizon_hours=horizon,
                source_guardian=guardian,
                evidence_ids=self.evidence(**{k: v for k, v in result.observed.items() if v is not None}),
                summary=summary[:120],
                action_paths=actionability(predicate_id, args, self.state).labels(),
            )
        )


def _food_days(b: _Builder) -> None:
    rule = "food.days"
    probe = evaluate("food.days_at_least", {"min_days": 3.0}, b.state)
    if probe.outcome == PredicateOutcome.UNKNOWN:
        b.exclude(rule, "READBACK_UNAVAILABLE", probe.detail)
        return
    days = float(b.state.derived.food_days)
    if days < 3.0:
        minimum, horizon = 3.0, (6.0, 72.0)
    elif days < 5.0 and Domain.FOOD in b.domains:
        minimum, horizon = 5.0, (12.0, 120.0)
    else:
        b.exclude(rule, "SATISFIED", f"food_days={days:.2f}")
        return
    b.offer(
        rule,
        objective_id=f"food.days_at_least:{minimum:g}",
        domain=Domain.FOOD,
        predicate_id="food.days_at_least",
        args={"min_days": minimum},
        horizon=horizon,
        guardian="FOOD_AGRICULTURE",
        summary=f"raise food reserve to {minimum:g} days (now {days:.1f})",
    )


def _meals(b: _Builder) -> None:
    rule = "food.meals"
    meals = accessible_meal_units(b.state)
    living = len(living_colonists(b.state))
    if meals is None or living == 0:
        b.exclude(rule, "READBACK_UNAVAILABLE", "map things or colonists unread")
        return
    threshold = living * 2 if Domain.FOOD in b.domains else living
    if meals >= threshold:
        b.exclude(rule, "SATISFIED", f"meals={meals}")
        return
    target = living * 3
    b.offer(
        rule,
        objective_id=f"food.meals_at_least:{target}",
        domain=Domain.FOOD,
        predicate_id="food.meals_at_least",
        args={"min_meals": target},
        horizon=(4.0, 48.0),
        guardian="FOOD_AGRICULTURE",
        summary=f"stock {target} meals (now {meals})",
    )


def _forbidden_food(b: _Builder) -> None:
    b.offer(
        "logistics.forbidden_food",
        objective_id="logistics.no_forbidden_food",
        domain=Domain.LOGISTICS,
        predicate_id="logistics.no_forbidden_food",
        args={},
        horizon=(1.0, 24.0),
        guardian="RESOURCES_LOGISTICS",
        summary=f"make forbidden food usable ({b.state.derived.forbidden_food_stacks} stacks)",
    )


def _medicine(b: _Builder) -> None:
    rule = "medical.medicine"
    units = medicine_units(b.state)
    living = len(living_colonists(b.state))
    if units is None or living == 0:
        b.exclude(rule, "READBACK_UNAVAILABLE", "resources summary or colonists unread")
        return
    if Domain.MEDICAL not in b.domains and units > 0:
        b.exclude(rule, "DOMAIN_INACTIVE", f"medicine={units:g}")
        return
    target = max(living, 2)
    b.offer(
        rule,
        objective_id=f"medical.medicine_at_least:{target}",
        domain=Domain.MEDICAL,
        predicate_id="medical.medicine_at_least",
        args={"min_units": float(target)},
        horizon=(24.0, 120.0),
        guardian="MEDICAL_HEALTH",
        summary=f"hold {target} medicine (now {units:g})",
    )


def _downed(b: _Builder) -> None:
    b.offer(
        "population.downed",
        objective_id="population.none_downed",
        domain=Domain.POPULATION,
        predicate_id="population.none_downed",
        args={},
        horizon=(1.0, 24.0),
        guardian="MEDICAL_HEALTH",
        summary="get every downed colonist back on their feet",
    )


def _capable(state: ColonyState, work: str) -> int | None:
    seen = False
    capable = 0
    for pawn in living_colonists(state):
        if pawn_work_priority_map(pawn) is None:
            continue
        seen = True
        if not work_type_blocked(pawn, work):
            capable += 1
    return capable if seen else None


def _work(b: _Builder) -> None:
    works: list[str] = list(SURVIVAL_WORK)
    for work, domain in DOMAIN_WORK:
        if domain in b.domains:
            works.append(work)
        else:
            b.exclude(f"workforce.{work}", "DOMAIN_INACTIVE")
    for work in works:
        rule = f"workforce.{work}"
        capable = _capable(b.state, work)
        if capable is None:
            b.exclude(rule, "READBACK_UNAVAILABLE", "work priorities unread")
            continue
        if capable == 0:
            b.exclude(rule, "NOT_APPLICABLE", "no capable colonist")
            continue
        b.offer(
            rule,
            objective_id=f"workforce.work_type_covered:{work}",
            domain=Domain.WORKFORCE,
            predicate_id="workforce.work_type_covered",
            args={"work": work, "min_pawns": 1},
            horizon=(1.0, 24.0),
            guardian="POPULATION_WORKFORCE",
            summary=f"at least one colonist assigned to {work}",
            target=TargetRef(kind="work_type", key=work),
        )


def _research(b: _Builder) -> None:
    rule = "research.active"
    if Domain.RESEARCH not in b.domains:
        b.exclude(rule, "DOMAIN_INACTIVE")
        return
    if current_research(b.state) is None:
        b.exclude(rule, "READBACK_UNAVAILABLE", "research progress unread")
        return
    b.offer(
        rule,
        objective_id="research.any_target_active",
        domain=Domain.RESEARCH,
        predicate_id="research.any_target_active",
        args={},
        horizon=(1.0, 24.0),
        guardian="TECHNOLOGY_RESEARCH",
        summary="keep a research project selected",
    )


_RULES = (_food_days, _meals, _forbidden_food, _medicine, _downed, _work, _research)


def actionable_only(candidates: CandidateSet) -> CandidateSet:
    """Keep candidates with a verified action path; the rest become recorded exclusions."""
    kept = [row for row in candidates.candidates if row.action_paths]
    dropped = [
        CandidateExclusion(rule=row.objective_id, reason="NO_VERIFIED_ACTION_PATH", detail=row.summary)
        for row in candidates.candidates
        if not row.action_paths
    ]
    return CandidateSet(tick=candidates.tick, candidates=kept, exclusions=[*candidates.exclusions, *dropped])


def generate_candidates(state: ColonyState, *, active_guardians: Iterable[str] = ()) -> CandidateSet:
    builder = _Builder(state, active_domains(active_guardians))
    for rule in _RULES:
        rule(builder)
    kept = builder.candidates[:MAX_CANDIDATES]
    for dropped in builder.candidates[MAX_CANDIDATES:]:
        builder.exclude(dropped.objective_id, "NOT_APPLICABLE", "candidate cap")
    return CandidateSet(tick=builder.tick, candidates=kept, exclusions=builder.exclusions)
