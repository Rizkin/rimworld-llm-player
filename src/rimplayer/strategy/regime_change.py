"""Deterministic regime-change rules. Ordinary fluctuations do not call the Commander."""

from __future__ import annotations

from typing import Any

from rimplayer.alerts.models import AlertKind, AlertSeverity
from rimplayer.strategy.models import ColonyEpochSignals, RegimeChange, RegimeChangeKind

REVIEW_COOLDOWN_DAYS = 1.0
TICKS_PER_DAY = 60_000


def is_existential(*, baseline_population: int, population: int) -> bool:
    """True when at least two thirds of the epoch baseline are gone, and at least two died."""
    if baseline_population < 3:
        return False
    dead = baseline_population - population
    return dead >= 2 and population * 3 <= baseline_population


def enrich_signals_from_alerts(
    signals: ColonyEpochSignals,
    alert_rows: list[dict[str, Any]],
    *,
    population: int,
    now_tick: int,
) -> ColonyEpochSignals:
    """Fold sustained critical alerts into epoch signals. Ordinary alerts do nothing."""
    starving = 0
    medical = 0
    rescue = 0
    food_critical_sustained = signals.food_days_sustained_critical
    for row in alert_rows:
        if not row.get("active") and row.get("cleared_tick") is not None:
            continue
        kind = str(row.get("normalized_kind") or row.get("kind") or "")
        sev = int(row.get("severity") or 0)
        first = int(row.get("first_seen_tick") or 0)
        duration = max(0, now_tick - first)
        if kind == AlertKind.STARVATION.value:
            targets = row.get("targets_json")
            count = 1
            if isinstance(targets, str) and targets.startswith("["):
                try:
                    import json

                    parsed = json.loads(targets)
                    if isinstance(parsed, list) and parsed:
                        count = len(parsed)
                except (TypeError, ValueError):
                    count = 1
            starving = max(starving, count)
            if population > 0 and count / population >= 0.5 and duration >= TICKS_PER_DAY // 4:
                food_critical_sustained = True
        if kind in {
            AlertKind.NEEDS_TREATMENT.value,
            AlertKind.MEDICAL_REQUIRED.value,
            AlertKind.MEDICAL_EMERGENCY.value,
            AlertKind.BLEEDING.value,
        } and (sev >= int(AlertSeverity.DANGER) or duration >= 2500):
            medical += 1
        if kind in {AlertKind.COLONIST_DOWNED.value, AlertKind.RESCUE_REQUIRED.value}:
            rescue += 1
    return signals.model_copy(
        update={
            "starving_colonists": max(signals.starving_colonists, starving),
            "severe_medical": max(signals.severe_medical, medical),
            "rescue_targets": max(signals.rescue_targets, rescue),
            "food_days_sustained_critical": food_critical_sustained,
        }
    )


def detect_regime_changes(signals: ColonyEpochSignals) -> list[RegimeChange]:
    found: list[RegimeChange] = []
    baseline = signals.baseline_population
    if is_existential(baseline_population=baseline, population=signals.population):
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.COLONY_EXISTENTIAL_CRISIS,
                evidence=f"population {signals.population} of baseline {baseline}",
                bypass_cooldown=True,
            )
        )
    if signals.personality_changed:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.PERSONALITY_CHANGED,
                evidence="personality preset or policy vector changed",
                bypass_cooldown=True,
            )
        )
    if baseline > 0:
        delta = abs(signals.population - baseline) / baseline
        if signals.colonist_died or delta >= 0.25:
            found.append(
                RegimeChange(
                    kind=RegimeChangeKind.POPULATION_SHOCK,
                    evidence=f"population {baseline} -> {signals.population}",
                )
            )
    if signals.critical_specialist_lost:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.KEY_SPECIALIST_LOSS,
                evidence="an epoch-critical specialist is dead or long-term unavailable",
            )
        )
    if (
        signals.starving_colonists >= 2
        or signals.food_days_sustained_critical
        or signals.rescue_targets >= 2
        or signals.severe_medical >= 2
        or signals.shelter_unusable
        or signals.temperature_threat_sustained
    ):
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.SURVIVAL_COLLAPSE,
                evidence="sustained food, medical, shelter, or temperature failure",
            )
        )
    if signals.strategic_resource_missing:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.STRATEGIC_RESOURCE_FAILURE,
                evidence="a Commander objective is missing a required resource",
            )
        )
    if signals.objective_blocked:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.OBJECTIVES_INFEASIBLE,
                evidence="Needle marked an objective BLOCKED",
            )
        )
    if (
        signals.downed_colonists >= 2
        or signals.death_during_attack
        or signals.major_base_destruction
        or signals.defense_doctrine_failed
    ):
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.MAJOR_COMBAT_LOSS,
                evidence="combat losses exceeded an ordinary raid",
            )
        )
    if signals.colony_relocated:
        found.append(RegimeChange(kind=RegimeChangeKind.COLONY_RELOCATION, evidence="map changed"))
    if signals.major_tech_breakthrough:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.MAJOR_TECH_BREAKTHROUGH,
                evidence="research unlocked a new strategic branch",
            )
        )
    if signals.major_dlc_opportunity:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.MAJOR_DLC_OPPORTUNITY,
                evidence="a DLC opportunity can change doctrine",
            )
        )
    if signals.social_regime_change:
        found.append(
            RegimeChange(kind=RegimeChangeKind.SOCIAL_REGIME_CHANGE, evidence="social structure changed")
        )
    if signals.needle_requested_review:
        found.append(
            RegimeChange(
                kind=RegimeChangeKind.NEEDLE_ESCALATION,
                evidence="Needle requested a strategic review",
            )
        )
    return _apply_gates(found, signals)


def _apply_gates(found: list[RegimeChange], signals: ColonyEpochSignals) -> list[RegimeChange]:
    gated: list[RegimeChange] = []
    cooled = signals.days_since_last_review < REVIEW_COOLDOWN_DAYS
    for item in found:
        if item.kind not in {RegimeChangeKind.PERSONALITY_CHANGED, RegimeChangeKind.COLONY_EXISTENTIAL_CRISIS}:
            if not signals.emergency_reviews_enabled:
                continue
        if cooled and not item.bypass_cooldown:
            continue
        gated.append(item)
    return gated
