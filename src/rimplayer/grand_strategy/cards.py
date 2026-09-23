"""Broader strategy cards for the Grand Strategist. Cards are text, not tools."""

from __future__ import annotations

from rimplayer.knowledge import StrategyCard, load_library

_STATIC: tuple[tuple[str, str, str], ...] = (
    ("gs-growth", "long-term colony growth", "Grow only after food, beds, and medicine can absorb people."),
    ("gs-base", "base planning", "Keep hospital, kitchen, and bedrooms in one walkable core."),
    ("gs-wealth", "wealth management", "A wealth spike without defenses invites raids the colony cannot hold."),
    ("gs-research", "research arcs", "Power, food preservation, and medicine precede optional branches."),
    ("gs-population", "population composition", "Replace the only doctor, cook, and researcher before expanding."),
    ("gs-defense", "defense evolution", "A fallback position matters more than an unfinished killbox."),
    ("gs-economy", "economy", "Days of supply matter more than a single stockpile count."),
    ("gs-trade", "trade and diplomacy", "Sell surplus only after reserves. Do not spend goodwill on a raid."),
    ("gs-royalty", "royalty", "Honor and titles wait until food and defenses are stable."),
    ("gs-ideology", "ideology", "Rituals and roles follow the user's ideology settings."),
    ("gs-biotech", "biotech", "Genes and mechanitors are a branch, not a substitute for food."),
    ("gs-anomaly", "anomaly", "Contain anomalies conservatively until the colony can spare specialists."),
)


def select_grand_cards(
    library: list[StrategyCard] | None = None,
    *,
    limit: int = 30,
) -> list[dict[str, str]]:
    """Return 10 to 30 cards when the library can fill that, otherwise every card on hand."""
    cap = 30 if limit > 30 else limit
    if cap < 1:
        cap = 1
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for card_id, category, principle in _STATIC:
        rows.append({"card_id": card_id, "category": category, "principle": principle})
        seen.add(card_id)
    for card in library if library is not None else load_library():
        if card.card_id in seen:
            continue
        principle = card.principles[0] if card.principles else card.title
        rows.append({"card_id": card.card_id, "category": card.category, "principle": principle})
        seen.add(card.card_id)
    if len(rows) <= 30:
        return rows[:cap]
    return rows[:cap]
