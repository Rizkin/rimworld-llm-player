"""Fixed MonitoringObligation set. Only facts the current Observer reliably supplies.

Power is excluded: power_margin read 0.0 in all 106 samples of the outcome_fixes micro-run
(`artifacts/outcome_fixes/20260928_203234`), so the telemetry cannot support an obligation.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.commitments.domain import Domain
from rimplayer.commitments.predicates import (
    current_research,
    downed_count,
    living_colonists,
    medicine_units,
    nutrition_readable,
)
from rimplayer.council.models import Severity
from rimplayer.state import ColonyState

# Symbolic source keys → observer payload keys (internal only; never sent to a model).
SOURCE_ROUTES: dict[str, tuple[str, str]] = {
    "fast.weather": ("fast", "/api/v1/map/weather"),
    "fast.creatures": ("fast", "/api/v1/map/creatures/summary"),
    "fast.alerts": ("fast", "/api/v1/ui/alerts"),
    "fast.colonists": ("fast", "/api/v1/colonists"),
    "strategic.things": ("strategic", "/api/v1/map/things"),
    "strategic.resources": ("strategic", "/api/v1/resources/summary"),
    "strategic.colonists_detailed": ("strategic", "/api/v2/colonists/detailed"),
    "strategic.research_progress": ("strategic", "/api/v1/research/progress"),
    "ledger.commitments": ("ledger", "commitments"),
}


class MonitoringObligation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    obligation_id: str
    domain: Domain
    cadence_game_ticks: int = Field(gt=0)
    max_staleness_ticks: int = Field(gt=0)
    event_triggers: list[str] = Field(default_factory=list)
    severity_if_stale: Severity
    source_query: str
    digest_field: str


@dataclass(frozen=True)
class Reading:
    """Rule output for a FRESH source. severity None = nothing to surface."""

    value: dict[str, Any]
    severity: Severity | None = None
    digest: str = ""


class MonitorContext:
    """Read-only inputs for rules (state + optional commitment rows)."""

    def __init__(self, state: ColonyState, commitments: list[Any] | None = None) -> None:
        self.state = state
        self.commitments = commitments


Rule = Callable[[MonitorContext], Reading | None]


def _food(ctx: MonitorContext) -> Reading | None:
    state = ctx.state
    if not nutrition_readable(state) or not living_colonists(state):
        return None
    days = round(float(state.derived.food_days), 2)
    severity = Severity.CRITICAL if days < 1.0 else Severity.HIGH if days < 2.0 else None
    return Reading({"food_days": days}, severity, f"food_days={days}")


def _medicine(ctx: MonitorContext) -> Reading | None:
    units = medicine_units(ctx.state)
    if units is None:
        return None
    severity = Severity.HIGH if units <= 0 and living_colonists(ctx.state) else None
    return Reading({"medicine": units}, severity, f"medicine={units:g}")


def _temperature(ctx: MonitorContext) -> Reading | None:
    weather = ctx.state.weather if isinstance(ctx.state.weather, dict) else {}
    raw = weather.get("temperature", weather.get("outdoor_temp"))
    if raw is None:
        return None
    try:
        temp = round(float(raw), 1)
    except (TypeError, ValueError):
        return None
    severity = Severity.CRITICAL if ctx.state.derived.temperature_emergency else None
    return Reading({"outdoor_temp": temp}, severity, f"outdoor_temp={temp}C")


def _hostiles(ctx: MonitorContext) -> Reading | None:
    derived = ctx.state.derived
    value = {
        "hostile_count": derived.hostile_count,
        "threat_alerts": derived.threat_alerts,
        "under_attack": derived.under_attack,
    }
    if derived.hostile_presence:
        return Reading(value, Severity.CRITICAL, f"hostiles={derived.hostile_count} alerts={derived.threat_alerts}")
    return Reading(value)


def _fire(ctx: MonitorContext) -> Reading | None:
    if ctx.state.derived.fire_emergency:
        return Reading({"fire": True}, Severity.CRITICAL, "fire_alert")
    return Reading({"fire": False})


def _downed(ctx: MonitorContext) -> Reading | None:
    count = downed_count(ctx.state)
    if count is None:
        return None
    bleeding = int(ctx.state.derived.bleeding_count)
    severity = Severity.CRITICAL if count > 0 or bleeding > 0 else None
    return Reading({"downed": count, "bleeding": bleeding}, severity, f"downed={count} bleeding={bleeding}")


def _population(ctx: MonitorContext) -> Reading | None:
    raw = ctx.state.raw_fast.get("/api/v1/colonists")
    if raw is None:
        return None
    living = len(living_colonists(ctx.state))
    severity = Severity.CRITICAL if living == 0 else None
    return Reading({"living": living}, severity, f"living={living}")


def _research(ctx: MonitorContext) -> Reading | None:
    name = current_research(ctx.state)
    if name is None:
        return None
    idle = name.lower() == "none"
    return Reading({"project": name}, Severity.LOW if idle else None, "research_idle" if idle else "")


def _commitments(ctx: MonitorContext) -> Reading | None:
    if ctx.commitments is None:
        return None
    now = int(ctx.state.game_tick)
    open_rows = [row for row in ctx.commitments if getattr(row, "is_open", False)]
    blocked = [row.objective_id for row in open_rows if row.status.value == "BLOCKED"]
    due_soon = [
        row.objective_id
        for row in open_rows
        if row.due_tick is not None and 0 <= row.due_tick - now <= 5000
    ]
    value = {"open": len(open_rows), "blocked": len(blocked), "due_within_2h": len(due_soon)}
    if blocked or due_soon:
        parts = ["commitments"]
        if blocked:
            parts.append(f"blocked={len(blocked)}")
        if due_soon:
            parts.append(f"due_2h={len(due_soon)}")
        return Reading(value, Severity.HIGH, " ".join(parts))
    return Reading(value)


def _alerts(ctx: MonitorContext) -> Reading | None:
    raw = ctx.state.raw_fast.get("/api/v1/ui/alerts")
    if not isinstance(raw, list):
        return None
    derived = ctx.state.derived
    value = {
        "alerts": len(raw),
        "lethal_needs_pawns": derived.lethal_needs_pawns,
        "starving": derived.starving_colonists,
    }
    if derived.starving_colonists or derived.lethal_needs_pawns:
        return Reading(
            value,
            Severity.HIGH,
            f"lethal_needs={derived.lethal_needs_pawns} starving={derived.starving_colonists}",
        )
    return Reading(value)


def _ob(
    oid: str,
    domain: Domain,
    cadence: int,
    staleness: int,
    stale: Severity,
    source: str,
    field: str,
    triggers: list[str] | None = None,
) -> MonitoringObligation:
    return MonitoringObligation(
        obligation_id=oid,
        domain=domain,
        cadence_game_ticks=cadence,
        max_staleness_ticks=staleness,
        event_triggers=triggers or [],
        severity_if_stale=stale,
        source_query=source,
        digest_field=field,
    )


# Strategic data refreshes every >=3000 ticks (and >=20 s wall); fast data every loop iteration.
OBLIGATIONS: tuple[tuple[MonitoringObligation, Rule], ...] = (
    (_ob("food.days", Domain.FOOD, 2500, 9000, Severity.HIGH, "strategic.things", "food_days",
         ["starvation_alert"]), _food),
    (_ob("medicine.stock", Domain.MEDICAL, 15000, 15000, Severity.LOW, "strategic.resources", "medicine"),
     _medicine),
    (_ob("temperature.outdoor", Domain.TEMPERATURE, 2500, 2500, Severity.HIGH, "fast.weather",
         "outdoor_temp"), _temperature),
    (_ob("hostiles.presence", Domain.HOSTILES, 2500, 2500, Severity.CRITICAL, "fast.creatures",
         "hostile_count", ["threat_alert", "fresh_wound"]), _hostiles),
    (_ob("fire.alert", Domain.FIRE, 2500, 2500, Severity.CRITICAL, "fast.alerts", "fire", ["fire_alert"]),
     _fire),
    (_ob("population.downed", Domain.POPULATION, 2500, 9000, Severity.HIGH, "strategic.colonists_detailed",
         "downed"), _downed),
    (_ob("population.living", Domain.POPULATION, 2500, 2500, Severity.HIGH, "fast.colonists", "living"),
     _population),
    (_ob("research.current", Domain.RESEARCH, 15000, 15000, Severity.LOW, "strategic.research_progress",
         "project"), _research),
    (_ob("commitments.open", Domain.COMMITMENTS, 2500, 5000, Severity.MEDIUM, "ledger.commitments",
         "open"), _commitments),
    (_ob("alerts.lethal_needs", Domain.ALERTS, 2500, 2500, Severity.HIGH, "fast.alerts", "lethal_needs_pawns",
         ["lethal_needs_alert"]), _alerts),
)

EXCLUDED_OBLIGATIONS: dict[str, str] = {
    "power.margin": "power_margin read 0.0 in all 106 outcome_fixes micro-run samples; telemetry unusable",
    "construction.backlog": "blueprint/unfinished fields unverified on RIMAPI 1.10.0",
    "letters": "letter capability not proven on the pinned build",
}


def obligation_document() -> dict[str, Any]:
    return {
        "obligations": [ob.model_dump(mode="json") for ob, _ in OBLIGATIONS],
        "excluded": [{"obligation_id": k, "reason": v} for k, v in EXCLUDED_OBLIGATIONS.items()],
    }
