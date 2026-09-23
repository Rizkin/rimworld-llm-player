"""Topic derivation and query helpers for deterministic KB retrieval.

``derive_topics`` is a pure mapping table from ``KnowledgeQueryContext`` state
fields to normalized lowercase topic strings. Corpus topics mix ``food`` /
``FOOD``; all derived topics are casefolded for index lookup.
"""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeQueryContext

# (field_name, accepted values) → topics appended in order.
_STATE_TOPIC_RULES: tuple[tuple[str, frozenset[str], tuple[str, ...]], ...] = (
    ("food_state", frozenset({"low", "critical", "starving", "crisis", "insufficient"}), ("food",)),
    ("combat_state", frozenset({"hostile", "raid", "active_raid", "combat", "under_attack"}), ("combat", "raid")),
    ("medical_state", frozenset({"bleeding", "injured", "critical", "downed"}), ("health", "medical")),
    ("temperature_state", frozenset({"heat", "hot", "heatwave", "heat_wave"}), ("temperature", "heat")),
    ("temperature_state", frozenset({"cold", "freezing", "cold_snap", "hypothermia"}), ("temperature", "cold")),
    ("power_state", frozenset({"deficit", "failure", "outage", "blackout", "brownout"}), ("power",)),
    ("research_state", frozenset({"idle", "stalled", "blocked"}), ("research",)),
    ("wealth_state", frozenset({"spike", "high", "surge"}), ("wealth",)),
    ("season", frozenset({"winter"}), ("winter",)),
    ("season", frozenset({"summer"}), ("summer",)),
)

def _norm(value: str) -> str:
    return value.strip().casefold()


def derive_topics(context: KnowledgeQueryContext) -> list[str]:
    """Map query context state fields to normalized topic strings.

    Pure function: no I/O, no randomness. Explicit ``context.topics`` are
    included first (normalized), then state-derived topics, biome, storyteller,
    domain, doctrine, and post-raid signals.

    ``active_dlcs`` is a load-time filter, not an automatic topic source—DLC
    topics must be supplied via ``topics`` / ``domain`` when the query is about
    them.
    """
    seen: set[str] = set()
    out: list[str] = []

    def add(topic: str) -> None:
        key = _norm(topic)
        if not key or key in seen:
            return
        seen.add(key)
        out.append(key)

    if context.topics:
        for topic in context.topics:
            add(topic)

    for field_name, values, topics in _STATE_TOPIC_RULES:
        raw = getattr(context, field_name, None)
        if raw is None:
            continue
        if _norm(str(raw)) in values:
            for topic in topics:
                add(topic)

    if context.biome:
        add(context.biome)
        add("biomes")

    if context.storyteller:
        add(context.storyteller)
        add("storytellers")

    if context.domain:
        add(context.domain)

    if context.doctrine_name:
        add(context.doctrine_name)
        add("doctrine")

    if context.post_raid:
        add("raid")
        add("combat")
        add("post_raid")

    if context.alerts:
        for alert in context.alerts:
            add(alert)

    return out