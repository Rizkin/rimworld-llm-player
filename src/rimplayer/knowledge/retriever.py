"""Deterministic knowledge retrieval (Phase 1 Agent B).

Scoring (documented, no randomness, no URLs)
--------------------------------------------
Hard filters (not scored):
  - ``layer``: card.layer must include the query layer.
  - version / DLC / MODDED_ONLY / unresolved sources: applied at load time;
    the retriever scores only the active card set it is given.

Additive score components (exact string matches, case-insensitive):
  - topic exact match:            +3.0 per overlapping topic
  - trigger keyword match:        +2.0 per overlapping keyword (cap +6.0)
  - entity match:                 +2.0 per overlapping entity
  - colony_phase match:           +1.0 when phase appears in card conditions
  - biome match:                  +1.5 when biome appears in conditions/topics
  - ai_importance CRITICAL:       +1.0
  - ai_importance HIGH:           +0.5
  - confidence:                   +0.5 * confidence

Tie-break: ascending ``card_id``.

Two-lane top-K
--------------
Facts reserve ``min(2, matching_facts, top_k)`` slots. Remaining slots fill by
score. Per-lane caps then trim playbooks / failure_modes / doctrines.

Layer profiles
--------------
- GRAND: prefer DOCTRINE / STRATEGY / FAILURE_MODE; drop entity-only hits.
- COMMANDER: prefer PLAYBOOK / STRATEGY / FACT.
- NEEDLE: hard cap 3 hits; prefer FACT and warning-bearing cards.
- Empty candidate set → empty ``KnowledgeBundle`` (no fallback text).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from rimplayer.knowledge.index import KnowledgeIndex
from rimplayer.knowledge.models import (
    KnowledgeBundle,
    KnowledgeCard,
    KnowledgeClass,
    KnowledgeHit,
    KnowledgeLayer,
    KnowledgeQueryContext,
)
from rimplayer.knowledge.query import derive_topics

_TOPIC_EXACT = 3.0
_KEYWORD_EACH = 2.0
_KEYWORD_CAP = 6.0
_ENTITY_EACH = 2.0
_PHASE = 1.0
_BIOME = 1.5
_IMPORTANCE_CRITICAL = 1.0
_IMPORTANCE_HIGH = 0.5
_CONFIDENCE_SCALE = 0.5

_PREFER_BOOST = 0.25
_NEEDLE_FACT_BOOST = 0.5
_NEEDLE_WARNING_BOOST = 0.5

_MAX_PLAYBOOKS = 3
_MAX_FAILURE_MODES = 2
_MAX_DOCTRINES = 3

_GRAND_PREFER = frozenset(
    {KnowledgeClass.DOCTRINE, KnowledgeClass.STRATEGY, KnowledgeClass.FAILURE_MODE}
)
_COMMANDER_PREFER = frozenset(
    {KnowledgeClass.PLAYBOOK, KnowledgeClass.STRATEGY, KnowledgeClass.FACT}
)


def _norm(value: str) -> str:
    return value.strip().casefold()


def _layer_names(card: KnowledgeCard) -> set[str]:
    return {_norm(x) for x in card.layer}


def _condition_values(card: KnowledgeCard, key: str) -> set[str]:
    found: set[str] = set()
    for cond in card.conditions:
        if isinstance(cond, dict):
            raw = cond.get(key)
            if raw is None:
                continue
            if isinstance(raw, (list, tuple, set)):
                found.update(_norm(str(v)) for v in raw)
            else:
                found.add(_norm(str(raw)))
        elif isinstance(cond, str) and key in _norm(cond):
            found.add(_norm(cond))
    return found


@dataclass(frozen=True)
class _Scored:
    card: KnowledgeCard
    score: float
    reasons: tuple[str, ...]


class KnowledgeRetriever:
    """Two-lane top-K retriever over an in-memory card set + indexes."""

    def __init__(
        self,
        cards: Sequence[KnowledgeCard] | None = None,
        index: KnowledgeIndex | None = None,
        *,
        corpus_fingerprint: str | None = None,
    ) -> None:
        self.corpus_fingerprint = corpus_fingerprint
        if index is not None and cards is not None:
            self._index = index
            if not index.cards_by_id:
                index.cards_by_id = {c.id: c for c in cards}
            self._cards = {c.id: c for c in cards}
        elif index is not None:
            self._index = index
            self._cards = dict(index.cards_by_id)
        elif cards is not None:
            self._index = KnowledgeIndex()
            self._index.build(list(cards))
            self._cards = {c.id: c for c in cards}
        else:
            self._index = KnowledgeIndex()
            self._cards = {}

    def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle:
        if top_k < 0:
            raise ValueError("top_k must be >= 0")
        if not self._cards or top_k == 0:
            return self._empty_bundle(context)

        topics = derive_topics(context)
        keywords = [_norm(k) for k in (context.trigger_keywords or []) if k]
        # State-derived topics also act as trigger keywords for ranking.
        for topic in topics:
            if topic not in keywords:
                keywords.append(topic)
        entities = [_norm(e) for e in (context.entities or []) if e]

        candidate_ids = self._index.candidate_ids(
            topics=topics, keywords=keywords, entities=entities
        )
        # Phase / biome condition cards may not be in topic indexes.
        phase = _norm(context.colony_phase) if context.colony_phase else None
        biome = _norm(context.biome) if context.biome else None
        if phase or biome:
            for cid, loaded in self._cards.items():
                if phase and phase in _condition_values(loaded, "phase"):
                    candidate_ids.append(cid)
                if biome and (
                    biome in _condition_values(loaded, "biome")
                    or biome in {_norm(t) for t in loaded.topics}
                ):
                    candidate_ids.append(cid)
            candidate_ids = sorted(set(candidate_ids))

        layer_key = _norm(context.layer.value)
        scored: list[_Scored] = []
        for card_id in candidate_ids:
            candidate = self._cards.get(card_id)
            if candidate is None:
                candidate = self._index.cards_by_id.get(card_id)
            if candidate is None:
                continue
            if layer_key not in _layer_names(candidate):
                continue
            item = self._score_card(
                candidate,
                topics=topics,
                keywords=keywords,
                entities=entities,
                colony_phase=phase,
                biome=biome,
                layer=context.layer,
            )
            if item is None:
                continue
            if context.layer == KnowledgeLayer.GRAND and self._is_entity_only(item.reasons):
                continue
            scored.append(self._apply_layer_profile(item, context.layer))

        if not scored:
            return self._empty_bundle(context)

        effective_k = 3 if context.layer == KnowledgeLayer.NEEDLE else top_k
        selected = self._two_lane_select(scored, effective_k)
        selected = self._apply_lane_caps(selected)

        return self._bundle_from_hits(selected, context)

    def _score_card(
        self,
        card: KnowledgeCard,
        *,
        topics: Sequence[str],
        keywords: Sequence[str],
        entities: Sequence[str],
        colony_phase: str | None,
        biome: str | None,
        layer: KnowledgeLayer,
    ) -> _Scored | None:
        reasons: list[str] = []
        score = 0.0

        card_topics = {_norm(t) for t in card.topics}
        for topic in topics:
            if topic in card_topics:
                score += _TOPIC_EXACT
                reasons.append(f"topic:{topic}")

        card_keywords = {_norm(k) for k in card.trigger_keywords}
        keyword_points = 0.0
        for keyword in keywords:
            if keyword in card_keywords:
                add = min(_KEYWORD_EACH, _KEYWORD_CAP - keyword_points)
                if add <= 0:
                    break
                keyword_points += add
                score += add
                reasons.append(f"keyword:{keyword}")

        card_entities = {_norm(e) for e in card.entities}
        for entity in entities:
            if entity in card_entities:
                score += _ENTITY_EACH
                reasons.append(f"entity:{entity}")

        if colony_phase and colony_phase in _condition_values(card, "phase"):
            score += _PHASE
            reasons.append(f"phase:{colony_phase}")

        if biome and (
            biome in _condition_values(card, "biome")
            or biome in card_topics
            or any(biome in _norm(k) for k in card.trigger_keywords)
        ):
            score += _BIOME
            reasons.append(f"biome:{biome}")

        # Require at least one structural match reason (not just importance).
        structural = [r for r in reasons if not r.startswith("layer:")]
        if not structural:
            return None

        importance = _norm(card.ai_importance)
        if importance == "critical":
            score += _IMPORTANCE_CRITICAL
            reasons.append("importance:CRITICAL")
        elif importance == "high":
            score += _IMPORTANCE_HIGH
            reasons.append("importance:HIGH")

        score += _CONFIDENCE_SCALE * float(card.confidence)
        reasons.append(f"confidence:{card.confidence:.2f}")
        reasons.append(f"layer:{layer.value}")

        return _Scored(card=card, score=score, reasons=tuple(reasons))

    @staticmethod
    def _is_entity_only(reasons: Sequence[str]) -> bool:
        structural = [
            r
            for r in reasons
            if r.startswith(("topic:", "keyword:", "entity:", "phase:", "biome:"))
        ]
        return bool(structural) and all(r.startswith("entity:") for r in structural)

    @staticmethod
    def _apply_layer_profile(item: _Scored, layer: KnowledgeLayer) -> _Scored:
        boost = 0.0
        reasons = list(item.reasons)
        if layer == KnowledgeLayer.GRAND and item.card.knowledge_class in _GRAND_PREFER:
            boost += _PREFER_BOOST
            reasons.append("profile:grand_prefer")
        elif layer == KnowledgeLayer.COMMANDER and item.card.knowledge_class in _COMMANDER_PREFER:
            boost += _PREFER_BOOST
            reasons.append("profile:commander_prefer")
        elif layer == KnowledgeLayer.NEEDLE:
            if item.card.knowledge_class == KnowledgeClass.FACT:
                boost += _NEEDLE_FACT_BOOST
                reasons.append("profile:needle_fact")
            if item.card.warnings:
                boost += _NEEDLE_WARNING_BOOST
                reasons.append("profile:needle_warning")
        if boost == 0.0:
            return item
        return _Scored(card=item.card, score=item.score + boost, reasons=tuple(reasons))

    @staticmethod
    def _two_lane_select(scored: Sequence[_Scored], top_k: int) -> list[_Scored]:
        ordered = sorted(scored, key=lambda s: (-s.score, s.card.id))
        facts = [s for s in ordered if s.card.knowledge_class == KnowledgeClass.FACT]
        reserve_n = min(2, len(facts), top_k)
        selected: list[_Scored] = []
        selected_ids: set[str] = set()
        for item in facts[:reserve_n]:
            selected.append(item)
            selected_ids.add(item.card.id)
        for item in ordered:
            if len(selected) >= top_k:
                break
            if item.card.id in selected_ids:
                continue
            selected.append(item)
            selected_ids.add(item.card.id)
        return selected

    @staticmethod
    def _apply_lane_caps(selected: Sequence[_Scored]) -> list[_Scored]:
        caps = {
            KnowledgeClass.PLAYBOOK: _MAX_PLAYBOOKS,
            KnowledgeClass.FAILURE_MODE: _MAX_FAILURE_MODES,
            KnowledgeClass.DOCTRINE: _MAX_DOCTRINES,
        }
        counts: dict[KnowledgeClass, int] = {k: 0 for k in caps}
        kept: list[_Scored] = []
        # Already score-ordered within two-lane selection; preserve order.
        for item in selected:
            cls = item.card.knowledge_class
            if cls in caps:
                if counts[cls] >= caps[cls]:
                    continue
                counts[cls] += 1
            kept.append(item)
        return kept

    def _bundle_from_hits(
        self, selected: Sequence[_Scored], context: KnowledgeQueryContext
    ) -> KnowledgeBundle:
        facts: list[KnowledgeHit] = []
        strategies: list[KnowledgeHit] = []
        playbooks: list[KnowledgeHit] = []
        failure_modes: list[KnowledgeHit] = []
        doctrines: list[KnowledgeHit] = []
        other_cards: list[KnowledgeHit] = []

        for item in selected:
            hit = KnowledgeHit(
                card_id=item.card.id,
                score=item.score,
                match_reasons=list(item.reasons),
                source_ids=list(item.card.source_ids),
                confidence=item.card.confidence,
                knowledge_class=item.card.knowledge_class,
                evidence_type=item.card.evidence_type,
                version_compatibility=True,
                dlc_compatibility=True,
            )
            cls = item.card.knowledge_class
            if cls == KnowledgeClass.FACT:
                facts.append(hit)
            elif cls == KnowledgeClass.STRATEGY:
                strategies.append(hit)
            elif cls == KnowledgeClass.PLAYBOOK:
                playbooks.append(hit)
            elif cls == KnowledgeClass.FAILURE_MODE:
                failure_modes.append(hit)
            elif cls == KnowledgeClass.DOCTRINE:
                doctrines.append(hit)
            else:
                other_cards.append(hit)

        return KnowledgeBundle(
            facts=facts,
            strategies=strategies,
            playbooks=playbooks,
            failure_modes=failure_modes,
            doctrines=doctrines,
            other_cards=other_cards,
            query=context,
            corpus_fingerprint=self.corpus_fingerprint,
            retrieval_id=None,
        )

    def _empty_bundle(self, context: KnowledgeQueryContext) -> KnowledgeBundle:
        return KnowledgeBundle(
            query=context,
            corpus_fingerprint=self.corpus_fingerprint,
            retrieval_id=None,
        )


def all_hits(bundle: KnowledgeBundle) -> list[KnowledgeHit]:
    """Flatten bundle lanes preserving lane order (facts first)."""
    return [
        *bundle.facts,
        *bundle.strategies,
        *bundle.playbooks,
        *bundle.failure_modes,
        *bundle.doctrines,
        *bundle.other_cards,
    ]
