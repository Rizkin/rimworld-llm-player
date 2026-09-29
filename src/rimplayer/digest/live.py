"""Live adapter: ColonyState + in-memory runtime facts -> DigestInputs. Read-only, no I/O."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from rimplayer.alerts.models import AlertKind
from rimplayer.alerts.normalizer import default_severity, priority_to_severity
from rimplayer.alerts.tracker import normalize_alert
from rimplayer.commitments.predicates import current_research, downed_count, medicine_units, nutrition_readable
from rimplayer.digest.models import (
    ActionFact,
    AlertFact,
    CommitmentFact,
    DigestInputs,
    DigestScalars,
    MetricSample,
    MonitoringFact,
)

if TYPE_CHECKING:
    from rimplayer.commitments.models import Commitment
    from rimplayer.monitoring.scheduler import Evaluation
    from rimplayer.state import ColonyState


def _int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def _outdoor_temp(state: ColonyState) -> float | None:
    for key in ("temperature", "outdoor_temperature", "outdoorTemp"):
        value = _float(state.weather.get(key)) if isinstance(state.weather, dict) else None
        if value is not None:
            return value
    return None


def _power_reliable(power: dict[str, Any]) -> bool:
    producers = power.get("producers") or power.get("produce_power_buildings")
    return isinstance(producers, list) and len(producers) > 0


def _meal_counts(things: list[dict[str, Any]] | None) -> tuple[int | None, int | None]:
    if things is None:
        return None, None
    meals = raw = 0
    for row in things:
        if not isinstance(row, dict):
            continue
        cats = row.get("categories")
        text = " ".join(str(c) for c in cats) if isinstance(cats, list) else ""
        count = _int(row.get("stack_count")) or 1
        def_name = str(row.get("def_name") or row.get("def") or "")
        if def_name.startswith("Meal"):
            meals += count
        elif "FoodRaw" in text or "Foods" in text:
            raw += count
    return meals, raw


def scalars_from_state(state: ColonyState) -> DigestScalars:
    d = state.derived
    power = state.power if isinstance(state.power, dict) else {}
    resources = state.resources if isinstance(state.resources, dict) else {}
    meals, raw = _meal_counts(state.things if isinstance(state.things, list) else None)
    reliable = _power_reliable(power)
    return DigestScalars(
        population=d.living_colonists,
        food_days=round(d.food_days, 2) if nutrition_readable(state) else None,
        medicine=medicine_units(state),
        meals=meals,
        raw_food=raw,
        power_margin=d.power_margin if reliable else None,
        power_reliable=reliable,
        critical_unpowered=d.critical_unpowered_count,
        hostile_count=d.hostile_count,
        under_attack=d.under_attack,
        downed=downed_count(state),
        bleeding=d.bleeding_count,
        starving=d.starving_colonists,
        fire_emergency=d.fire_emergency or bool(state.fires),
        temperature_emergency=d.temperature_emergency,
        outdoor_temp=_outdoor_temp(state),
        research_project=current_research(state),
        wealth=_float(resources.get("wealth")),
        beds=d.bed_capacity,
        combat_capable=d.combat_capable_colonists,
    )


def alerts_from_state(state: ColonyState) -> list[AlertFact]:
    facts: list[AlertFact] = []
    for row in state.alerts:
        item = normalize_alert(row)
        if item is None:
            continue
        base = int(default_severity(AlertKind(item["kind"])))
        priority = priority_to_severity(item["priority"])
        severity = base if priority is None else max(base, int(priority))
        facts.append(AlertFact(kind=item["kind"], severity=severity, label=item["label"]))
    return facts


def monitoring_facts(evaluations: Iterable[Evaluation]) -> list[MonitoringFact]:
    return [
        MonitoringFact(
            obligation_id=ev.obligation_id,
            domain=str(ev.domain),
            status=ev.status,
            severity=None if ev.severity is None else str(ev.severity.value),
            signal=ev.signal,
        )
        for ev in evaluations
    ]


def commitment_facts(rows: Iterable[Commitment]) -> list[CommitmentFact]:
    return [
        CommitmentFact(
            objective_id=row.objective_id,
            domain=str(row.domain.value),
            status=str(row.status.value),
            due_tick=row.due_tick,
            closed_tick=row.closed_tick,
        )
        for row in rows
    ]


def metric_sample_from_state(state: ColonyState, scalars: DigestScalars | None = None) -> MetricSample:
    s = scalars or scalars_from_state(state)
    return MetricSample(
        tick=int(state.game_tick),
        food_days=s.food_days,
        population=s.population,
        medicine=s.medicine,
        meals=s.meals,
        hostile_count=s.hostile_count,
        downed=s.downed,
        wealth=s.wealth,
    )


def digest_inputs_from_state(
    state: ColonyState,
    *,
    monitoring: Iterable[Evaluation] = (),
    commitments: Iterable[Commitment] = (),
    history: Iterable[MetricSample] = (),
    actions: Iterable[ActionFact] = (),
    engineering_terminal: str | None = None,
) -> DigestInputs:
    blocking = sum(1 for w in state.windows if isinstance(w, dict) and w.get("force_pause") is True)
    return DigestInputs(
        tick=max(int(state.game_tick), 0),
        day=round(int(state.game_tick) / 60000, 2),
        scalars=scalars_from_state(state),
        alerts=alerts_from_state(state),
        monitoring=monitoring_facts(monitoring),
        commitments=commitment_facts(commitments),
        history=list(history),
        actions=list(actions),
        blocking_windows=blocking,
        engineering_terminal=engineering_terminal,
    )
