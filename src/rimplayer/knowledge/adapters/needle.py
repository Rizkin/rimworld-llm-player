"""Needle → KnowledgeQueryContext adapter."""

from __future__ import annotations

from typing import Any

from rimplayer.knowledge.adapters._mapping import (
    colony_phase_from_day,
    combat_state_from_hostiles,
    food_state_from_days,
    medical_state_from_bleeding,
    power_state_from_margin,
    research_state_from_current,
    season_from_day,
    temperature_state_from_text,
    topics_from_states,
)
from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.planner.state import PlannerObservation


class NeedleKnowledgeAdapter:
    """Map a PlannerObservation into a retrieval query context.

    When ``domain`` is set, ``topics`` are limited to that domain's topic set.
    Raw food on ``resources`` is only used to reinforce ``food_state`` when
    ``food_days`` alone is unavailable; no invented KnowledgeQueryContext fields.
    """

    def context(self, observation: PlannerObservation, domain: str | None = None) -> KnowledgeQueryContext:
        food_days = float(observation.food_days)
        # Prefer explicit food_days; if zero, raw nutrition can still mark low food.
        raw_food = _float_field(observation.resources, "edible_nutrition")
        if raw_food is None:
            raw_food = _float_field(observation.resources, "food")
        food_state = food_state_from_days(food_days)
        if food_state is None and raw_food is not None and raw_food <= 0:
            food_state = "low"

        bleeding = _int_field(observation.health, "bleeding")
        medical_state = medical_state_from_bleeding(bleeding)

        margin = _float_field(observation.power, "margin")
        power_state = power_state_from_margin(margin)

        research_current = None
        if isinstance(observation.research, dict):
            research_current = observation.research.get("current")
        research_state = research_state_from_current(research_current)

        hostile_count = _int_field(observation.defenses, "enemy_count")
        under_attack = False
        if isinstance(observation.defenses, dict):
            under_attack = bool(observation.defenses.get("under_attack"))
            if hostile_count is None:
                hostile_count = 1 if observation.defenses.get("hostiles") else 0
        combat_state = combat_state_from_hostiles(hostile_count, under_attack=under_attack)

        temperature_state = temperature_state_from_text(observation.temperature)
        post_raid = _post_raid(observation)
        season = season_from_day(observation.day)

        domain_key = domain.strip() if isinstance(domain, str) and domain.strip() else None
        topics = topics_from_states(
            food_state=food_state,
            combat_state=combat_state,
            medical_state=medical_state,
            temperature_state=temperature_state,
            power_state=power_state,
            research_state=research_state,
            season=season,
            post_raid=post_raid,
            domain=domain_key,
        )

        alerts = _alert_labels(observation)

        return KnowledgeQueryContext(
            layer=KnowledgeLayer.NEEDLE,
            topics=topics or None,
            colony_phase=colony_phase_from_day(observation.day),
            colony_day=int(observation.day),
            population=int(observation.population),
            food_state=food_state,
            food_days=food_days,
            combat_state=combat_state,
            medical_state=medical_state,
            temperature_state=temperature_state,
            power_state=power_state,
            research_state=research_state,
            season=season,
            domain=domain_key,
            alerts=alerts or None,
            post_raid=post_raid,
            construction_backlog=int(observation.construction_backlog),
        )

    def empty(self) -> KnowledgeQueryContext:
        return KnowledgeQueryContext(layer=KnowledgeLayer.NEEDLE)


def _int_field(bag: Any, key: str) -> int | None:
    if not isinstance(bag, dict) or key not in bag:
        return None
    raw = bag.get(key)
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _float_field(bag: Any, key: str) -> float | None:
    if not isinstance(bag, dict) or key not in bag:
        return None
    raw = bag.get(key)
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _post_raid(observation: PlannerObservation) -> bool | None:
    blob_parts = [
        *observation.threats,
        *observation.unresolved_tasks,
        *observation.recent_strategic_decisions,
        observation.commander_brief,
    ]
    blob = " ".join(str(part) for part in blob_parts).lower()
    if "post_raid" in blob or "post-raid" in blob or "after raid" in blob:
        return True
    hostiles = False
    if isinstance(observation.defenses, dict):
        hostiles = bool(observation.defenses.get("hostiles")) or bool(
            observation.defenses.get("under_attack")
        )
    if "raid" in blob and not hostiles:
        return True
    return None


def _alert_labels(observation: PlannerObservation) -> list[str]:
    found: list[str] = []
    for row in list(observation.active_alerts) + list(observation.alerts):
        if not isinstance(row, dict):
            continue
        for key in ("label", "kind", "family", "name"):
            value = row.get(key)
            if isinstance(value, str) and value.strip() and value.strip() not in found:
                found.append(value.strip())
                break
    return found
