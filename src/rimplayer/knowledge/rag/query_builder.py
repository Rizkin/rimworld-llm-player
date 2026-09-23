"""Deterministic colony-state → ``RagQuery`` mapping (no LLM).

Uses existing adapter topic helpers and ``derive_topics`` so Grand/Commander/Needle
and the KB retriever share one topic vocabulary.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from rimplayer.knowledge.adapters._mapping import topics_from_states
from rimplayer.knowledge.models import KnowledgeQueryContext
from rimplayer.knowledge.query import derive_topics
from rimplayer.knowledge.rag.models import RagQuery

_CRITICAL_FOOD = frozenset({"critical", "starving", "crisis", "insufficient"})
_HIGH_FOOD = frozenset({"low"})
_CRITICAL_COMBAT = frozenset({"hostile", "raid", "active_raid", "combat", "under_attack"})
_CRITICAL_MEDICAL = frozenset({"bleeding", "injured", "critical", "downed"})
_HIGH_POWER = frozenset({"deficit", "failure", "outage", "blackout", "brownout"})
_HIGH_TEMP = frozenset({"heat", "hot", "heatwave", "heat_wave", "cold", "freezing", "cold_snap", "hypothermia"})

_URGENCY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "none": 4}

_DEFAULT_DLC = ("Royalty", "Ideology", "Biotech", "Anomaly")

_OBJECTIVE_FROM_STATE: tuple[tuple[str, frozenset[str], str], ...] = (
    ("food_state", _CRITICAL_FOOD | _HIGH_FOOD, "stabilize_food"),
    ("combat_state", _CRITICAL_COMBAT, "survive_raid"),
    ("medical_state", _CRITICAL_MEDICAL, "stabilize_medical"),
    ("power_state", _HIGH_POWER, "restore_power"),
    ("temperature_state", frozenset({"heat", "hot", "heatwave", "heat_wave"}), "mitigate_heat"),
    ("temperature_state", frozenset({"cold", "freezing", "cold_snap", "hypothermia"}), "mitigate_cold"),
    ("research_state", frozenset({"idle", "stalled", "blocked"}), "advance_research"),
)

_DOMAIN_OBJECTIVE: dict[str, str] = {
    "food": "stabilize_food",
    "medical": "stabilize_medical",
    "defense": "hold_defense",
    "shelter": "restore_shelter",
    "power": "restore_power",
    "labour": "cover_labour",
    "research": "advance_research",
    "production": "unblock_production",
    "mood": "reduce_mood_risk",
    "recruitment": "evaluate_recruitment",
    "trade": "secure_trade",
    "royalty": "apply_royalty",
    "ideology": "apply_ideology",
    "biotech": "apply_biotech",
    "anomaly": "apply_anomaly",
}


def _norm(value: str) -> str:
    return value.strip().casefold()


def _uniq(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = item.strip()
        if not text:
            continue
        key = _norm(text)
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text or _norm(text) in {"unobserved", "unknown"}:
        return None
    return text


def winter_approaching(*, season: str | None, colony_day: int | None) -> bool:
    """True when fall is current or day-of-year is in the late-fall window."""
    if season is not None and _norm(season) in {"fall", "autumn"}:
        return True
    if season is not None and _norm(season) == "winter":
        return False
    if colony_day is None:
        return False
    day_of_year = int(colony_day) % 60
    return 40 <= day_of_year < 60


def derive_urgency(context: KnowledgeQueryContext) -> str:
    """Map colony signals to a coarse urgency band (deterministic)."""
    ranks: list[int] = []

    food = _norm(str(context.food_state)) if context.food_state else ""
    if food in _CRITICAL_FOOD or (context.food_days is not None and context.food_days < 1.0):
        ranks.append(_URGENCY_RANK["critical"])
    elif food in _HIGH_FOOD or (context.food_days is not None and context.food_days < 3.0):
        ranks.append(_URGENCY_RANK["high"])

    combat = _norm(str(context.combat_state)) if context.combat_state else ""
    if combat in _CRITICAL_COMBAT:
        ranks.append(_URGENCY_RANK["critical"])

    medical = _norm(str(context.medical_state)) if context.medical_state else ""
    if medical in _CRITICAL_MEDICAL:
        ranks.append(_URGENCY_RANK["critical"])

    power = _norm(str(context.power_state)) if context.power_state else ""
    if power in _HIGH_POWER:
        ranks.append(_URGENCY_RANK["high"])

    temperature = _norm(str(context.temperature_state)) if context.temperature_state else ""
    if temperature in _HIGH_TEMP:
        ranks.append(_URGENCY_RANK["high"])

    if context.post_raid:
        ranks.append(_URGENCY_RANK["high"])

    if winter_approaching(season=context.season, colony_day=context.colony_day):
        ranks.append(_URGENCY_RANK["medium"])
    elif context.season is not None and _norm(str(context.season)) == "winter":
        ranks.append(_URGENCY_RANK["medium"])

    research = _norm(str(context.research_state)) if context.research_state else ""
    if research in {"idle", "stalled", "blocked"}:
        ranks.append(_URGENCY_RANK["medium"])

    if context.construction_backlog is not None and context.construction_backlog > 0:
        ranks.append(_URGENCY_RANK["medium"])

    if not ranks:
        return "low"
    best = min(ranks)
    for name, rank in _URGENCY_RANK.items():
        if rank == best:
            return name
    return "low"


def derive_objective(
    context: KnowledgeQueryContext,
    *,
    current_objective: str | None = None,
) -> str | None:
    if current_objective is not None:
        cleaned = _clean_optional(current_objective)
        if cleaned:
            return cleaned

    if context.domain:
        key = _norm(context.domain)
        mapped = _DOMAIN_OBJECTIVE.get(key)
        if mapped:
            return mapped

    if context.doctrine_name:
        cleaned = _clean_optional(context.doctrine_name)
        if cleaned:
            return cleaned

    for field_name, values, objective in _OBJECTIVE_FROM_STATE:
        raw = getattr(context, field_name, None)
        if raw is None:
            continue
        if _norm(str(raw)) in values:
            return objective

    if winter_approaching(season=context.season, colony_day=context.colony_day):
        return "prepare_winter"
    if context.season is not None and _norm(str(context.season)) == "winter":
        return "survive_winter"
    if context.post_raid:
        return "post_raid_recovery"
    return None


def derive_blockers(
    context: KnowledgeQueryContext,
    *,
    current_blockers: Sequence[str] | None = None,
) -> list[str]:
    blockers: list[str] = []
    if current_blockers:
        blockers.extend(current_blockers)
    if context.alerts:
        blockers.extend(context.alerts)
    if context.construction_backlog is not None and context.construction_backlog > 0:
        blockers.append(f"construction_backlog:{context.construction_backlog}")
    research = _norm(str(context.research_state)) if context.research_state else ""
    if research in {"idle", "stalled", "blocked"}:
        blockers.append("research_idle")
    return _uniq(blockers)


def _adapter_topics(context: KnowledgeQueryContext) -> list[str]:
    """Reuse ``topics_from_states`` so adapter and RAG vocabularies stay aligned."""
    return topics_from_states(
        food_state=context.food_state,
        combat_state=context.combat_state,
        medical_state=context.medical_state,
        temperature_state=context.temperature_state,
        power_state=context.power_state,
        research_state=context.research_state,
        wealth_state=context.wealth_state,
        season=context.season,
        biome=context.biome,
        storyteller=context.storyteller,
        active_dlcs=None,  # DLC lives on RagQuery.active_dlcs, not as topics
        post_raid=context.post_raid,
        domain=context.domain,
    )


def merge_topics(context: KnowledgeQueryContext) -> list[str]:
    """Union of retriever ``derive_topics`` and adapter ``topics_from_states``."""
    seen: set[str] = set()
    out: list[str] = []

    def add(topic: str) -> None:
        key = _norm(topic)
        if not key or key in seen:
            return
        seen.add(key)
        out.append(key)

    for topic in derive_topics(context):
        add(topic)
    for topic in _adapter_topics(context):
        add(topic)
    if winter_approaching(season=context.season, colony_day=context.colony_day):
        add("winter")
        add("winter_approaching")
    if context.post_raid:
        add("post_raid")
    return out


def build_semantic_query(
    context: KnowledgeQueryContext,
    *,
    topics: Sequence[str],
    urgency: str | None,
    current_objective: str | None,
    current_blockers: Sequence[str],
    recent_failures: Sequence[str],
    needle_candidate_names: Sequence[str],
) -> str:
    """Deterministic prose-ish query string; callers assert concepts, not exact text."""
    chunks: list[str] = []

    phase = _clean_optional(context.colony_phase)
    if phase:
        chunks.append(f"{phase} colony phase")

    if context.food_state:
        chunks.append(f"food {context.food_state}")
    elif context.food_days is not None and context.food_days < 3.0:
        chunks.append(f"food buffer {context.food_days:.1f} days")

    if context.combat_state:
        chunks.append(f"combat {context.combat_state}")
    if context.medical_state:
        chunks.append(f"medical {context.medical_state}")
    if context.power_state:
        chunks.append(f"power {context.power_state}")
    if context.temperature_state:
        chunks.append(f"temperature {context.temperature_state}")
    if context.research_state:
        chunks.append(f"research {context.research_state}")

    if winter_approaching(season=context.season, colony_day=context.colony_day):
        chunks.append("winter approaching")
    elif context.season:
        chunks.append(f"season {context.season}")

    if context.post_raid:
        chunks.append("post-raid recovery")

    biome = _clean_optional(context.biome)
    if biome:
        chunks.append(f"biome {biome}")
    storyteller = _clean_optional(context.storyteller)
    if storyteller:
        chunks.append(f"storyteller {storyteller}")

    if context.domain:
        chunks.append(f"domain {context.domain}")

    focus = [t for t in topics if t not in {"biomes", "storytellers", "doctrine", "post_raid", "winter_approaching"}]
    if focus:
        chunks.append("topics " + " ".join(focus[:12]))

    if urgency:
        chunks.append(f"urgency {urgency}")
    if current_objective:
        chunks.append(f"objective {current_objective}")
    if current_blockers:
        chunks.append("blockers " + ", ".join(current_blockers[:8]))
    if recent_failures:
        chunks.append("recent failures " + ", ".join(recent_failures[:6]))
        chunks.append("prefer alternative actions after failures")
    if needle_candidate_names:
        chunks.append("needle candidates " + ", ".join(needle_candidate_names[:12]))

    if not chunks:
        return "colony status review"
    return "; ".join(chunks)


class RagQueryBuilder:
    """Build ``RagQuery`` from dossiers, observations, or a ``KnowledgeQueryContext``."""

    def build(
        self,
        context: KnowledgeQueryContext,
        *,
        current_objective: str | None = None,
        current_blockers: Sequence[str] | None = None,
        recent_failures: Sequence[str] | None = None,
        needle_candidate_names: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        urgency: str | None = None,
        version: str | None = None,
        active_dlcs: Sequence[str] | None = None,
    ) -> RagQuery:
        topics = merge_topics(context)
        objective = derive_objective(context, current_objective=current_objective)
        blockers = derive_blockers(context, current_blockers=current_blockers)
        failures = _uniq(list(recent_failures or ()))
        candidates = _uniq(list(needle_candidate_names or ()))
        entity_list = _uniq([*(context.entities or ()), *(entities or ())])
        urgency_value = _clean_optional(urgency) or derive_urgency(context)
        dlc_list = (
            list(active_dlcs)
            if active_dlcs is not None
            else list(context.active_dlcs)
            if context.active_dlcs
            else list(_DEFAULT_DLC)
        )
        semantic = build_semantic_query(
            context,
            topics=topics,
            urgency=urgency_value,
            current_objective=objective,
            current_blockers=blockers,
            recent_failures=failures,
            needle_candidate_names=candidates,
        )
        return RagQuery(
            topics=topics,
            entities=entity_list,
            semantic_query=semantic,
            layer=context.layer,
            phase=_clean_optional(context.colony_phase),
            biome=_clean_optional(context.biome),
            storyteller=_clean_optional(context.storyteller),
            active_dlcs=dlc_list,
            version=(version or context.rimworld_version or "1.5").strip() or "1.5",
            urgency=urgency_value,
            current_objective=objective,
            current_blockers=blockers,
            recent_failures=failures,
            needle_candidate_names=candidates,
        )

    def from_grand(
        self,
        dossier: Any,
        profile: Any = None,
        **kwargs: Any,
    ) -> RagQuery:
        from rimplayer.knowledge.adapters.grand import GrandKnowledgeAdapter

        context = GrandKnowledgeAdapter().context(dossier, profile)
        return self.build(context, **kwargs)

    def from_commander(
        self,
        dossier: Any,
        snapshot: Any = None,
        grand_doctrine_json: Any = None,
        **kwargs: Any,
    ) -> RagQuery:
        from rimplayer.knowledge.adapters.commander import CommanderKnowledgeAdapter

        context = CommanderKnowledgeAdapter().context(
            dossier, snapshot=snapshot, grand_doctrine_json=grand_doctrine_json
        )
        return self.build(context, **kwargs)

    def from_needle(
        self,
        observation: Any,
        domain: str | None = None,
        **kwargs: Any,
    ) -> RagQuery:
        from rimplayer.knowledge.adapters.needle import NeedleKnowledgeAdapter

        context = NeedleKnowledgeAdapter().context(observation, domain=domain)
        if kwargs.get("recent_failures") is None and getattr(observation, "suppressed_failures", None):
            kwargs = {**kwargs, "recent_failures": list(observation.suppressed_failures)}
        if kwargs.get("needle_candidate_names") is None and getattr(observation, "semantic_tools", None):
            kwargs = {**kwargs, "needle_candidate_names": list(observation.semantic_tools)}
        if kwargs.get("current_objective") is None:
            priorities = getattr(observation, "priorities", None) or []
            if priorities and isinstance(priorities[0], str) and priorities[0].strip():
                kwargs = {**kwargs, "current_objective": priorities[0].strip()}
        return self.build(context, **kwargs)

    def from_context(self, context: KnowledgeQueryContext, **kwargs: Any) -> RagQuery:
        """Alias for ``build`` (explicit name for call sites)."""
        return self.build(context, **kwargs)
