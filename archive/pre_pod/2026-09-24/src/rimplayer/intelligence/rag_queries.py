"""Intelligence → lexical RAG query surfaces (WAVE 3 / Agent K — K001–K007).

Semantic RAG stays OFF. Needle layer returns None (OFF). Reflex independent.
Does not call RagService — only builds ``RagQuery`` / ``KnowledgeQueryContext``.
Shared ``RagQueryBuilder`` wiring into GameLoop remains SHARED_CHANGE_REQUEST.
"""

from __future__ import annotations

from collections.abc import Sequence

from rimplayer.intelligence.models.briefs import CommanderBrief, GrandStartupBrief
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.synthesis import StrategicSynthesis
from rimplayer.intelligence.models.world import GameContext
from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.knowledge.rag.models import RagQuery
from rimplayer.knowledge.rag.query_builder import RagQueryBuilder

# Domains Grand may retrieve (brief § K001).
_GRAND_TOPICS_CAP = 16
_COMMANDER_TOPICS_CAP = 12

_SEVERITY_URGENCY = {
    "CRITICAL": "critical",
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
    "UNKNOWN": "low",
}


def needle_rag_enabled() -> bool:
    """K001–K007: Needle intelligence KB queries stay OFF."""
    return False


def topics_from_synthesis(synthesis: StrategicSynthesis, *, limit: int = 16) -> list[str]:
    """Deterministic topics from questions + high-severity item categories."""
    topics: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        text = raw.strip().casefold().replace(" ", "_")
        if not text or text in seen:
            return
        seen.add(text)
        topics.append(text)

    for q in synthesis.questions:
        for t in q.rag_topics:
            _add(t)
            if len(topics) >= limit:
                return topics
    for item in synthesis.all_items():
        if item.severity.value in {"CRITICAL", "HIGH"}:
            _add(item.category)
            for sys in item.affected_systems[:3]:
                _add(sys)
            if len(topics) >= limit:
                return topics
    for item in synthesis.opportunities[:6]:
        _add(item.category)
        if len(topics) >= limit:
            return topics
    if not topics:
        _add("colony_startup")
        _add("survival")
    return topics


def urgency_from_synthesis(synthesis: StrategicSynthesis) -> str:
    ranks = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    best = 3
    for item in (*synthesis.threats, *synthesis.weaknesses, *synthesis.bottlenecks):
        u = _SEVERITY_URGENCY.get(item.severity.value, "low")
        best = min(best, ranks.get(u, 3))
    for name, rank in ranks.items():
        if rank == best:
            return name
    return "low"


def context_from_intelligence(
    *,
    layer: KnowledgeLayer,
    synthesis: StrategicSynthesis,
    bundle: IntelligenceBundle | None = None,
    game: GameContext | None = None,
) -> KnowledgeQueryContext:
    """Build KnowledgeQueryContext from synthesis (no invented DLC detail)."""
    game_ctx = game or (bundle.world.game if bundle and bundle.world else None)
    topics = topics_from_synthesis(
        synthesis,
        limit=_GRAND_TOPICS_CAP if layer == KnowledgeLayer.GRAND else _COMMANDER_TOPICS_CAP,
    )
    entities: list[str] = []
    for item in synthesis.all_items():
        entities.extend(item.source_refs[:2])
    entities = _uniq(entities)[:24]

    food_state = None
    food_days = None
    power_state = None
    medical_state = None
    combat_state = None
    population = None
    season = None
    colony_day = None
    biome = None
    storyteller = None
    difficulty = None
    version = "1.5"
    active_dlcs: list[str] = []
    construction_backlog = None
    colony_phase = None

    if bundle and bundle.economy:
        eco = bundle.economy
        if eco.food.food_band is not None:
            food_state = eco.food.food_band.value.lower()
        food_days = eco.food.food_days.value
        if eco.power.margin.value is not None:
            power_state = "deficit" if eco.power.margin.value < 0 else "ok"
        if eco.medical.reserve_band.value in {"CRITICAL", "SCARCE"}:
            medical_state = eco.medical.reserve_band.value.lower()
    if bundle and bundle.defense:
        hostiles = bundle.defense.hostile_count.value
        if hostiles is not None and hostiles > 0:
            combat_state = "hostile"
    if bundle and bundle.human_capital:
        population = bundle.human_capital.capability_matrix.pawn_count or None
    if bundle and bundle.construction:
        construction_backlog = len(bundle.construction.portfolio.must) + len(
            bundle.construction.portfolio.next
        )
        colony_phase = bundle.construction.current_phase.value.lower()
    if game_ctx is not None:
        season = game_ctx.season
        colony_day = game_ctx.current_day
        storyteller = game_ctx.storyteller
        difficulty = game_ctx.difficulty
        if game_ctx.rimworld_version:
            version = game_ctx.rimworld_version
        # Install package ids only — never invent Ideology memes.
        active_dlcs = [
            pid
            for pid in game_ctx.dlc_package_ids
            if pid and "ludeon" in pid.casefold()
        ]
        if bundle and bundle.world and bundle.world.geography.current_tile:
            biome = bundle.world.geography.current_tile.biome

    return KnowledgeQueryContext(
        layer=layer,
        rimworld_version=version,
        active_dlcs=active_dlcs or ["Royalty", "Ideology", "Biotech", "Anomaly"],
        topics=topics,
        entities=entities or None,
        biome=biome,
        storyteller=storyteller,
        difficulty=difficulty,
        colony_phase=colony_phase,
        colony_day=colony_day,
        population=population,
        food_state=food_state,
        food_days=food_days,
        combat_state=combat_state,
        medical_state=medical_state,
        power_state=power_state,
        season=season,
        construction_backlog=construction_backlog,
        alerts=[t.title for t in synthesis.threats[:8]] or None,
    )


def rag_query_from_synthesis(
    synthesis: StrategicSynthesis,
    *,
    layer: KnowledgeLayer,
    bundle: IntelligenceBundle | None = None,
    game: GameContext | None = None,
    builder: RagQueryBuilder | None = None,
) -> RagQuery | None:
    """K001–K007: Grand/Commander lexical queries; Needle → None (OFF)."""
    if layer == KnowledgeLayer.NEEDLE:
        return None
    if layer == KnowledgeLayer.REFLEX:
        return None
    ctx = context_from_intelligence(
        layer=layer, synthesis=synthesis, bundle=bundle, game=game
    )
    qb = builder or RagQueryBuilder()
    return qb.build(
        ctx,
        urgency=urgency_from_synthesis(synthesis),
        current_objective=_primary_objective(synthesis, layer),
        current_blockers=[w.title for w in synthesis.weaknesses[:6]],
    )


def grand_rag_query(
    synthesis: StrategicSynthesis,
    *,
    bundle: IntelligenceBundle | None = None,
    brief: GrandStartupBrief | None = None,
    builder: RagQueryBuilder | None = None,
) -> RagQuery | None:
    """Grand layer query from synthesis (lexical SHADOW consumers)."""
    _ = brief  # brief may later seed entities; synthesis is source of truth
    return rag_query_from_synthesis(
        synthesis,
        layer=KnowledgeLayer.GRAND,
        bundle=bundle,
        builder=builder,
    )


def commander_rag_query(
    synthesis: StrategicSynthesis,
    *,
    bundle: IntelligenceBundle | None = None,
    brief: CommanderBrief | None = None,
    builder: RagQueryBuilder | None = None,
) -> RagQuery | None:
    """Commander layer query from synthesis."""
    query = rag_query_from_synthesis(
        synthesis,
        layer=KnowledgeLayer.COMMANDER,
        bundle=bundle,
        builder=builder,
    )
    if query is None or brief is None:
        return query
    # Prefer commander objective titles when present.
    if brief.objectives:
        return query.model_copy(
            update={"current_objective": brief.objectives[0].title}
        )
    return query


def needle_rag_query(*_args: object, **_kwargs: object) -> None:
    """Needle intelligence RAG is OFF — always None."""
    return None


def _primary_objective(synthesis: StrategicSynthesis, layer: KnowledgeLayer) -> str | None:
    _ = layer
    for item in synthesis.threats:
        if item.severity.value == "CRITICAL":
            return f"mitigate_{item.category}"
    for item in synthesis.bottlenecks:
        if item.severity.value in {"CRITICAL", "HIGH"}:
            return f"resolve_{item.category}_bottleneck"
    for item in synthesis.single_point_failures[:1]:
        return f"cover_{item.category}_spf"
    if synthesis.opportunities:
        return f"pursue_{synthesis.opportunities[0].category}"
    return "review_colony_posture"


def _uniq(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


__all__ = [
    "commander_rag_query",
    "context_from_intelligence",
    "grand_rag_query",
    "needle_rag_enabled",
    "needle_rag_query",
    "rag_query_from_synthesis",
    "topics_from_synthesis",
    "urgency_from_synthesis",
]
