"""Curated RimWorld strategy cards. Cards inform planning. They never emit actions."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rimplayer.state import ColonyState

_MAX_CARDS = 8


@dataclass(frozen=True)
class StrategyCard:
    card_id: str
    title: str
    category: str
    principles: tuple[str, ...]
    tradeoffs: tuple[str, ...]
    sources: tuple[str, ...]
    confidence: float
    conditions: dict[str, Any] = field(default_factory=dict)
    game_version: str = "1.5"

    def brief(self) -> dict[str, Any]:
        return {
            "card_id": self.card_id,
            "title": self.title,
            "category": self.category,
            "principles": list(self.principles[:3]),
            "sources": list(self.sources),
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Situation:
    day: int
    population: int
    food_days: float
    temperature: float | None
    hostile: bool
    bleeding: bool
    environments: frozenset[str]
    scenario: str = "crashlanded"


def library_root() -> Path:
    return Path(__file__).resolve().parents[3] / "knowledge"


def load_library(root: Path | None = None) -> list[StrategyCard]:
    base = root or library_root()
    cards: list[StrategyCard] = []
    for folder in ("strategies", "pawn_profiles", "scenarios"):
        directory = base / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.yaml")):
            parsed = _parse_yaml(path.read_text(encoding="utf-8"))
            if not parsed.get("id") or not parsed.get("title"):
                continue
            cards.append(_card(parsed))
    return cards


def situation_from_state(state: ColonyState, *, scenario: str = "crashlanded") -> Situation:
    weather = state.weather.get("temperature")
    temperature = float(weather) if isinstance(weather, int | float) else None
    return Situation(
        day=state.day,
        population=state.derived.living_colonists,
        food_days=state.derived.food_days,
        temperature=temperature,
        hostile=bool(state.derived.hostile_presence or state.derived.under_attack),
        bleeding=state.derived.bleeding_count > 0,
        environments=frozenset(item.value for item in state.environment),
        scenario=scenario,
    )


def select_cards(cards: list[StrategyCard], situation: Situation, *, limit: int = _MAX_CARDS) -> list[StrategyCard]:
    matched = [card for card in cards if _matches(card, situation)]
    matched.sort(key=lambda card: (-card.confidence, card.card_id))
    return matched[:limit]


def _as_list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _card(parsed: dict[str, Any]) -> StrategyCard:
    principles = _as_list(parsed.get("principles"))
    tradeoffs = _as_list(parsed.get("tradeoffs"))
    sources = _as_list(parsed.get("sources"))
    raw_conditions = parsed.get("conditions")
    conditions = raw_conditions if isinstance(raw_conditions, dict) else {}
    confidence = parsed.get("confidence")
    return StrategyCard(
        card_id=str(parsed["id"]),
        title=str(parsed["title"]),
        category=str(parsed.get("category") or "general"),
        principles=tuple(str(item) for item in principles),
        tradeoffs=tuple(str(item) for item in tradeoffs),
        sources=tuple(str(item) for item in sources),
        confidence=float(confidence) if isinstance(confidence, int | float) else 0.5,
        conditions=conditions,
        game_version=str(parsed.get("game_version") or "1.5"),
    )


def _matches(card: StrategyCard, situation: Situation) -> bool:
    cond = card.conditions
    if _over(cond, "day_max", situation.day):
        return False
    if _under(cond, "day_min", situation.day):
        return False
    if _over(cond, "population_max", situation.population):
        return False
    if _under(cond, "population_min", situation.population):
        return False
    if "food_days_below" in cond and situation.food_days >= float(cond["food_days_below"]):
        return False
    if "temperature_below" in cond:
        if situation.temperature is None or situation.temperature >= float(cond["temperature_below"]):
            return False
    if "temperature_above" in cond:
        if situation.temperature is None or situation.temperature <= float(cond["temperature_above"]):
            return False
    if cond.get("when_hostile") is True and not situation.hostile:
        return False
    if cond.get("when_hostile") is False and situation.hostile:
        return False
    if cond.get("when_bleeding") is True and not situation.bleeding:
        return False
    scenario = cond.get("scenario")
    if isinstance(scenario, str) and scenario != situation.scenario:
        return False
    environments = cond.get("environments")
    if isinstance(environments, list) and environments:
        if not set(str(item) for item in environments) & situation.environments:
            return False
    return True


def _over(cond: dict[str, Any], key: str, value: int | float) -> bool:
    return key in cond and value > float(cond[key])


def _under(cond: dict[str, Any], key: str, value: int | float) -> bool:
    return key in cond and value < float(cond[key])


def _parse_yaml(text: str) -> dict[str, Any]:
    """One mapping document. Nested values are either a list of scalars or a scalar map."""
    data: dict[str, Any] = {}
    section: str | None = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith("  - "):
            if section is None:
                continue
            items = data.get(section)
            if not isinstance(items, list):
                items = []
                data[section] = items
            items.append(_scalar(raw[4:].strip()))
            continue
        if raw.startswith("  ") and ":" in raw:
            if section is None:
                continue
            nested = data.get(section)
            if not isinstance(nested, dict):
                nested = {}
                data[section] = nested
            key, _, value = raw.strip().partition(":")
            nested[key.strip()] = _scalar(value.strip())
            continue
        key, _, value = raw.partition(":")
        section = key.strip()
        if value.strip():
            data[section] = _scalar(value.strip())
            section = None
        else:
            data[section] = {}
    return data


def _scalar(value: str) -> Any:
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1]
    if value in {"true", "false"}:
        return value == "true"
    try:
        if "." in value:
            return float(value)
        return int(value)
    except ValueError:
        return value
