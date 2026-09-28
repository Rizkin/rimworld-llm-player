"""Fixed completion-predicate registry over readbacks verified readable on the pinned RIMAPI build.

Predicates are pure functions of ``ColonyState``. A missing readback yields UNKNOWN, never a
default. The model can only reference predicates indirectly by picking a candidate.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from rimplayer.commitments.domain import Domain
from rimplayer.commitments.models import PredicateOutcome, PredicateResult, StrictValue
from rimplayer.models import WORK_TYPE_DEF_NAMES
from rimplayer.state import ColonyState
from rimplayer.work_policy import pawn_work_priority_map

PredicateFn = Callable[[ColonyState, dict[str, Any]], PredicateResult]


@dataclass(frozen=True)
class PredicateSpec:
    predicate_id: str
    domain: Domain
    description: str
    args: dict[str, type]
    readback: str
    evidence: str
    evaluate: PredicateFn


def _result(
    predicate_id: str,
    outcome: PredicateOutcome,
    detail: str = "",
    **observed: StrictValue | None,
) -> PredicateResult:
    return PredicateResult(predicate_id=predicate_id, outcome=outcome, observed=observed, detail=detail)


def _as_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def nutrition_readable(state: ColonyState) -> bool:
    if state.things is not None:
        return True
    resources = state.resources if isinstance(state.resources, dict) else {}
    for key in ("edible_nutrition", "nutrition", "total_nutrition"):
        if resources.get(key) not in (None, ""):
            return True
    critical = resources.get("critical_resources")
    if isinstance(critical, dict):
        food = critical.get("food_summary")
        if isinstance(food, dict) and food.get("total_nutrition") is not None:
            return True
    return False


def medicine_units(state: ColonyState) -> float | None:
    resources = state.resources if isinstance(state.resources, dict) else {}
    if "medicine" in resources:
        return _as_float(resources.get("medicine"))
    critical = resources.get("critical_resources")
    if isinstance(critical, dict) and "medicine_total" in critical:
        return _as_float(critical.get("medicine_total"))
    return None


def accessible_meal_units(state: ColonyState) -> int | None:
    if state.things is None:
        return None
    total = 0
    for row in state.things:
        if not isinstance(row, dict) or row.get("is_forbidden") is True:
            continue
        name = str(row.get("def_name") or row.get("defName") or "").lower()
        if not name.startswith("meal"):
            continue
        raw = row.get("stack_count") or row.get("stackCount") or row.get("count") or 1
        try:
            total += max(int(raw), 0)
        except (TypeError, ValueError):
            total += 1
    return total


def forbidden_food_stacks(state: ColonyState) -> int | None:
    if state.things is None:
        return None
    return int(state.derived.forbidden_food_stacks)


def _medical_holder(pawn: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("colonist_medical_info", "medical_info", "health"):
        holder = pawn.get(key)
        if isinstance(holder, dict):
            return holder
    return None


def living_colonists(state: ColonyState) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pawn in state.living():
        holder = _medical_holder(pawn)
        if holder is not None and holder.get("is_dead") is True:
            continue
        rows.append(pawn)
    return rows


def pawn_downed_flag(pawn: dict[str, Any]) -> bool | None:
    holder = _medical_holder(pawn)
    if holder is not None and isinstance(holder.get("is_downed"), bool):
        return bool(holder["is_downed"])
    for key in ("is_downed", "downed"):
        if isinstance(pawn.get(key), bool):
            return bool(pawn[key])
    return None


def downed_count(state: ColonyState) -> int | None:
    seen = False
    count = 0
    for pawn in living_colonists(state):
        flag = pawn_downed_flag(pawn)
        if flag is None:
            continue
        seen = True
        count += 1 if flag else 0
    return count if seen else None


def work_coverage(state: ColonyState, work: str) -> int | None:
    """Colonists with priority > 0 for ``work``; None when no work list was read."""
    seen = False
    covered = 0
    for pawn in living_colonists(state):
        values = pawn_work_priority_map(pawn)
        if values is None:
            continue
        seen = True
        if values.get(work.strip().lower(), 0) > 0:
            covered += 1
    return covered if seen else None


def current_research(state: ColonyState) -> str | None:
    """defName from GET /research/progress (``none`` when idle); None when unread."""
    research = state.research if isinstance(state.research, dict) else {}
    progress = research.get("progress")
    if not isinstance(progress, dict):
        return None
    name = progress.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return name.strip()


def _food_days_at_least(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "food.days_at_least"
    minimum = float(args["min_days"])
    if not nutrition_readable(state) or not living_colonists(state):
        return _result(pid, PredicateOutcome.UNKNOWN, "nutrition or colonists unread")
    days = round(float(state.derived.food_days), 3)
    outcome = PredicateOutcome.SATISFIED if days >= minimum else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, food_days=days, min_days=minimum)


def _meals_at_least(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "food.meals_at_least"
    minimum = int(args["min_meals"])
    meals = accessible_meal_units(state)
    if meals is None:
        return _result(pid, PredicateOutcome.UNKNOWN, "map things unread")
    outcome = PredicateOutcome.SATISFIED if meals >= minimum else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, meals=meals, min_meals=minimum)


def _no_forbidden_food(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "logistics.no_forbidden_food"
    stacks = forbidden_food_stacks(state)
    if stacks is None:
        return _result(pid, PredicateOutcome.UNKNOWN, "map things unread")
    outcome = PredicateOutcome.SATISFIED if stacks == 0 else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, forbidden_food_stacks=stacks)


def _medicine_at_least(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "medical.medicine_at_least"
    minimum = float(args["min_units"])
    units = medicine_units(state)
    if units is None:
        return _result(pid, PredicateOutcome.UNKNOWN, "resources summary unread")
    outcome = PredicateOutcome.SATISFIED if units >= minimum else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, medicine=units, min_units=minimum)


def _none_downed(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "population.none_downed"
    count = downed_count(state)
    if count is None:
        return _result(pid, PredicateOutcome.UNKNOWN, "detailed colonist medical info unread")
    outcome = PredicateOutcome.SATISFIED if count == 0 else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, downed=count)


def _work_type_covered(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "workforce.work_type_covered"
    work = str(args["work"])
    minimum = int(args["min_pawns"])
    if work not in WORK_TYPE_DEF_NAMES:
        return _result(pid, PredicateOutcome.UNKNOWN, "work is not a WorkTypeDef", work=work)
    covered = work_coverage(state, work)
    if covered is None:
        return _result(pid, PredicateOutcome.UNKNOWN, "work priorities unread", work=work)
    outcome = PredicateOutcome.SATISFIED if covered >= minimum else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, work=work, covered=covered, min_pawns=minimum)


def _research_any_active(state: ColonyState, args: dict[str, Any]) -> PredicateResult:
    pid = "research.any_target_active"
    name = current_research(state)
    if name is None:
        return _result(pid, PredicateOutcome.UNKNOWN, "research progress unread")
    active = name.lower() != "none"
    outcome = PredicateOutcome.SATISFIED if active else PredicateOutcome.NOT_SATISFIED
    return _result(pid, outcome, project=name)


PREDICATES: dict[str, PredicateSpec] = {
    spec.predicate_id: spec
    for spec in (
        PredicateSpec(
            "food.days_at_least",
            Domain.FOOD,
            "accessible food_days >= min_days",
            {"min_days": float},
            "GET /api/v1/map/things (+ resources/summary fallback) -> DerivedMetrics.food_days",
            "VERIFIED_LIVE readable (dashboard food_days varies 6.19->1.41 in outcome_fixes micro-run)",
            _food_days_at_least,
        ),
        PredicateSpec(
            "food.meals_at_least",
            Domain.FOOD,
            "non-forbidden Meal* units >= min_meals",
            {"min_meals": int},
            "GET /api/v1/map/things def_name/stack_count/is_forbidden",
            "VERIFIED_LIVE readable (dashboard meal_count varies in outcome_fixes micro-run)",
            _meals_at_least,
        ),
        PredicateSpec(
            "logistics.no_forbidden_food",
            Domain.LOGISTICS,
            "no forbidden food stacks on the map",
            {},
            "GET /api/v1/map/things is_forbidden on Food* rows",
            "VERIFIED_LIVE (LP-01 unforbid readback, CAPABILITY_MATRIX_ADDENDUM)",
            _no_forbidden_food,
        ),
        PredicateSpec(
            "medical.medicine_at_least",
            Domain.MEDICAL,
            "medicine units >= min_units",
            {"min_units": float},
            "GET /api/v1/resources/summary critical_resources.medicine_total",
            "VERIFIED_LIVE readable (dashboard medicine=7.0 across micro-run samples)",
            _medicine_at_least,
        ),
        PredicateSpec(
            "population.none_downed",
            Domain.POPULATION,
            "no living colonist is downed",
            {},
            "GET /api/v2/colonists/detailed colonist_medical_info.is_downed",
            "field present in live detailed rows (dialog_thaw_probe readbacks); true case unobserved",
            _none_downed,
        ),
        PredicateSpec(
            "workforce.work_type_covered",
            Domain.WORKFORCE,
            "at least min_pawns colonists have priority > 0 for work",
            {"work": str, "min_pawns": int},
            "GET /api/v2/colonists/detailed colonist_work_info.work_priorities",
            "VERIFIED_LIVE (work_priority_readback / ranked_work_priority, CAPABILITY_MATRIX + addendum)",
            _work_type_covered,
        ),
        PredicateSpec(
            "research.any_target_active",
            Domain.RESEARCH,
            "a research project is selected",
            {},
            "GET /api/v1/research/progress name (defName or 'none')",
            "VERIFIED_LIVE (set_research readback, CAPABILITY_MATRIX_ADDENDUM)",
            _research_any_active,
        ),
    )
}

BLOCKED_PREDICATES: dict[str, str] = {
    "research.project_completed": (
        "research/progress progress fraction stayed 0.0 across the outcome_fixes micro-run; "
        "completion readback not proven"
    ),
    "construction.critical_complete": (
        "buildings rows expose no verified blueprint/unfinished field on RIMAPI 1.10.0"
    ),
    "shelter.beds_cover_colonists": "bed ownership / capacity not sampled or verified live",
    "power.margin_non_negative": "power_margin read 0.0 in all 106 micro-run samples; telemetry unusable",
    "medical.no_bleeding": "hediff bleed field shape unobserved in live detailed rows (hediffs empty)",
    "population.living_at_least": "readable, but no deterministic gap-closing objective exists",
}


class PredicateError(ValueError):
    pass


def validate_args(predicate_id: str, args: dict[str, Any]) -> None:
    spec = PREDICATES.get(predicate_id)
    if spec is None:
        raise PredicateError(f"unknown completion predicate {predicate_id!r}")
    if set(args) != set(spec.args):
        raise PredicateError(f"{predicate_id} args must be exactly {sorted(spec.args)}")
    for name, kind in spec.args.items():
        value = args[name]
        if isinstance(value, bool):
            raise PredicateError(f"{predicate_id}.{name} must be {kind.__name__}")
        if kind is float and not isinstance(value, int | float):
            raise PredicateError(f"{predicate_id}.{name} must be numeric")
        if kind is int and not isinstance(value, int):
            raise PredicateError(f"{predicate_id}.{name} must be int")
        if kind is str and not isinstance(value, str):
            raise PredicateError(f"{predicate_id}.{name} must be str")


def evaluate(predicate_id: str, args: dict[str, Any], state: ColonyState) -> PredicateResult:
    validate_args(predicate_id, args)
    return PREDICATES[predicate_id].evaluate(state, args)


def registry_document() -> dict[str, Any]:
    return {
        "implemented": [
            {
                "predicate_id": spec.predicate_id,
                "domain": spec.domain.value,
                "description": spec.description,
                "args": {name: kind.__name__ for name, kind in spec.args.items()},
                "readback": spec.readback,
                "evidence": spec.evidence,
            }
            for spec in PREDICATES.values()
        ],
        "blocked_missing_readback": [
            {"predicate_id": pid, "reason": reason} for pid, reason in BLOCKED_PREDICATES.items()
        ],
    }
