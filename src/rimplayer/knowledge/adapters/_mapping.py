"""Shared field→state/topic helpers for layer adapters. No planner imports."""

from __future__ import annotations

import json
from typing import Any

# RimWorld year length used when deriving season from colony day.
_DAYS_PER_YEAR = 60

_DOMAIN_TOPICS: dict[str, list[str]] = {
    "food": ["food"],
    "medical": ["health", "medical"],
    "defense": ["combat", "raid"],
    "shelter": ["temperature", "construction"],
    "power": ["power"],
    "labour": ["labour"],
    "research": ["research"],
    "production": ["production"],
    "mood": ["mood"],
    "recruitment": ["recruitment"],
    "trade": ["trade"],
    "royalty": ["royalty"],
    "ideology": ["ideology"],
    "biotech": ["biotech"],
    "anomaly": ["anomaly"],
    "general": [],
}


def colony_phase_from_day(day: float | int | None) -> str | None:
    if day is None:
        return None
    value = float(day)
    if value <= 0:
        return "day0"
    if value < 5:
        return "early"
    return "established"


def food_state_from_days(food_days: float | None) -> str | None:
    if food_days is None:
        return None
    if food_days < 3.0:
        return "low"
    return None


def combat_state_from_hostiles(hostile_count: int | None, *, under_attack: bool = False) -> str | None:
    if under_attack or (hostile_count is not None and hostile_count > 0):
        return "hostile"
    return None


def medical_state_from_bleeding(bleeding: int | None) -> str | None:
    if bleeding is not None and bleeding > 0:
        return "bleeding"
    return None


def power_state_from_margin(margin: float | None) -> str | None:
    if margin is None:
        return None
    if margin < 0:
        return "deficit"
    return None


def research_state_from_current(current: Any) -> str | None:
    if current is None:
        return "idle"
    if isinstance(current, str) and not current.strip():
        return "idle"
    if isinstance(current, dict) and not current:
        return "idle"
    return "active"


def temperature_state_from_text(temperature: str | float | None) -> str | None:
    if temperature is None:
        return None
    if isinstance(temperature, int | float):
        if float(temperature) >= 50:
            return "heat"
        if float(temperature) <= -10:
            return "cold"
        return None
    text = str(temperature).strip().lower()
    if not text or text == "unobserved":
        return None
    if any(token in text for token in ("heat", "hot", "scorch", "desert")):
        return "heat"
    if any(token in text for token in ("cold", "freeze", "arctic", "tundra", "ice")):
        return "cold"
    return None


def wealth_state_from_trend(trend: str | None) -> str | None:
    if trend is None:
        return None
    text = trend.strip().lower()
    if not text or text == "unknown":
        return None
    if "spike" in text or text in {"up", "rising", "increasing"}:
        return "spike"
    return None


def season_from_day(day: float | int | None) -> str | None:
    """Map colony day onto a 60-day RimWorld year (4×15-day quadrums)."""
    if day is None:
        return None
    idx = int(float(day)) % _DAYS_PER_YEAR
    if idx < 15:
        return "spring"
    if idx < 30:
        return "summer"
    if idx < 45:
        return "fall"
    return "winter"


def season_from_growing_text(growing_season: str | None) -> str | None:
    if growing_season is None:
        return None
    text = growing_season.strip().lower()
    if not text or text == "unobserved":
        return None
    for name in ("winter", "summer", "spring", "fall", "autumn"):
        if name in text:
            return "fall" if name == "autumn" else name
    return None


def active_dlcs_from_flags(
    *,
    royalty: bool | None = None,
    ideology: bool | None = None,
    biotech: bool | None = None,
    anomaly: bool | None = None,
) -> list[str]:
    found: list[str] = []
    if royalty:
        found.append("Royalty")
    if ideology:
        found.append("Ideology")
    if biotech:
        found.append("Biotech")
    if anomaly:
        found.append("Anomaly")
    return found


def doctrine_name_from_json(raw: Any) -> str | None:
    data: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
    if not isinstance(data, dict):
        return None
    for key in ("strategic_thesis", "personality", "grand_strategy_id", "name", "title"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def topics_from_states(
    *,
    food_state: str | None = None,
    combat_state: str | None = None,
    medical_state: str | None = None,
    temperature_state: str | None = None,
    power_state: str | None = None,
    research_state: str | None = None,
    wealth_state: str | None = None,
    season: str | None = None,
    biome: str | None = None,
    storyteller: str | None = None,
    active_dlcs: list[str] | None = None,
    post_raid: bool | None = None,
    domain: str | None = None,
) -> list[str]:
    """Mirror the plan's derive_topics table for adapter-side assertions."""
    topics: list[str] = []

    def add(*names: str) -> None:
        for name in names:
            key = name.strip().lower()
            if key and key not in topics:
                topics.append(key)

    if food_state == "low":
        add("food")
    if combat_state == "hostile":
        add("combat", "raid")
    if medical_state == "bleeding":
        add("health", "medical")
    if temperature_state == "heat":
        add("temperature", "heat")
    elif temperature_state == "cold":
        add("temperature", "cold")
    if power_state == "deficit":
        add("power")
    if research_state == "idle":
        add("research")
    if wealth_state == "spike":
        add("wealth")
    if season == "winter":
        add("winter")
    elif season:
        add(season)
    if biome and biome.strip().lower() not in {"", "unobserved", "unknown"}:
        add(biome)
    if storyteller and storyteller.strip().lower() not in {"", "unobserved", "unknown"}:
        add(storyteller)
    if active_dlcs:
        for dlc in active_dlcs:
            add(dlc)
    if post_raid:
        add("raid", "combat")

    if domain:
        key = domain.strip().lower()
        allowed = _DOMAIN_TOPICS.get(key)
        if allowed is None:
            return [key]
        if not allowed:
            return topics
        limited = [t for t in topics if t in allowed]
        for token in allowed:
            if token not in limited:
                limited.append(token)
        return limited
    return topics
