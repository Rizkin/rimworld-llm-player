"""Hybrid fusion: lexical + vector lanes → deterministic top-K.

Fusion method chosen: ``FusionMethod.WEIGHTED`` (default).

Weighted formula (lane scores first min-max normalised within the union pool):

    lex_n = lexical / max_lexical   (0 if absent)
    sem_n = semantic / max_semantic (0 if absent)
    final = w_lex * lex_n
          + w_sem * sem_n
          + metadata_bonus
          + confidence * confidence_scale
          + layer_bonus + phase_bonus + objective_bonus + source_bonus
          - recency_penalty   # skipped for critical FACTs

``FusionMethod.RRF`` remains available for offline comparison:

    rrf = Σ 1 / (rrf_k + rank_lane)  for each lane where the doc appears
    then the same additive bonuses / recency penalty.

Why weighted over RRF for the default: component scores stay independently
visible for diagnostics/telemetry; on FakeEmbeddingProvider fixtures, weighted
fusion (lexical weight 0.55) preserved lexical ordering more stably when
semantic ranks were near-uniform. Phase 4 eval may override via
``fusion_method`` / manifest ``fusion_method_default``.
"""

from __future__ import annotations

import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeEvidenceType, KnowledgeLayer
from rimplayer.knowledge.rag.fallback import empty_vector_outcome, run_vector_lane
from rimplayer.knowledge.rag.models import (
    FusionMethod,
    RagComponentScores,
    RagDocument,
    RagQuery,
    RagRetrievalDiagnostics,
    RagRetrievalResult,
    RagScoredDocument,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.protocols import LexicalRetrieverProtocol, VectorRetrieverProtocol
from rimplayer.knowledge.rag.vector import RAG_INDEX_FINGERPRINT_MISMATCH

RAG_DEADLINE_EXCEEDED = "RAG_DEADLINE_EXCEEDED"

_RRF_K = 60
_OBJECTIVE_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)

# Layer profile caps from the plan (config top_k is clamped into these ranges).
_LAYER_TOP_K: dict[KnowledgeLayer, tuple[int, int]] = {
    KnowledgeLayer.GRAND: (5, 12),
    KnowledgeLayer.COMMANDER: (4, 8),
    KnowledgeLayer.NEEDLE: (1, 3),
}

_TYPE_CAPS: dict[KnowledgeClass, int] = {
    KnowledgeClass.PLAYBOOK: 2,
    KnowledgeClass.FAILURE_MODE: 2,
    KnowledgeClass.DOCTRINE: 2,
}

_CRITICAL_FACT_EVIDENCE = frozenset(
    {
        KnowledgeEvidenceType.MECHANIC_FACT,
        KnowledgeEvidenceType.GAME_DATA,
        KnowledgeEvidenceType.OFFICIAL_STATEMENT,
    }
)


@dataclass(slots=True)
class HybridFusionConfig:
    """Tunable fusion weights / bonuses (mirrors Settings rag_* fields)."""

    lexical_weight: float = 0.55
    semantic_weight: float = 0.45
    metadata_bonus: float = 0.1
    confidence_bonus_scale: float = 0.1
    recency_penalty: float = 0.05
    layer_bonus: float = 0.05
    phase_bonus: float = 0.05
    objective_bonus: float = 0.08
    source_bonus: float = 0.02
    fusion_method: FusionMethod = FusionMethod.WEIGHTED
    rrf_k: int = _RRF_K
    lexical_top_n: int = 40
    vector_top_n: int = 40
    duplicate_jaccard_threshold: float = 0.85


@dataclass(slots=True)
class HybridRetrieveOptions:
    """Per-call overrides (deadlines, recently supplied IDs, top_k)."""

    top_k: int | None = None
    deadline_ms: int | None = None
    recently_supplied_ids: Sequence[str] = field(default_factory=tuple)
    mode: str = "shadow"
    skip_vector: bool = False


def clamp_layer_top_k(layer: KnowledgeLayer, requested: int) -> int:
    """Clamp requested top_k into the plan's per-layer range."""
    lo, hi = _LAYER_TOP_K.get(layer, (1, max(1, requested)))
    if requested <= 0:
        return lo
    return max(lo, min(hi, requested))


def default_top_k_for_layer(layer: KnowledgeLayer) -> int:
    _, hi = _LAYER_TOP_K.get(layer, (1, 8))
    return hi


def _tokenize_objective(text: str | None) -> set[str]:
    if not text:
        return set()
    return {m.group(0).lower() for m in _OBJECTIVE_TOKEN_RE.finditer(text)}


def _is_critical_fact(document: RagDocument) -> bool:
    if document.knowledge_type is not KnowledgeClass.FACT:
        return False
    if document.evidence_type in _CRITICAL_FACT_EVIDENCE:
        return True
    return document.confidence >= 0.85 and not document.contested


def _normalize_advice_text(document: RagDocument) -> str:
    """Collapse TITLE/SUMMARY body for near-duplicate equality checks."""
    text = document.text.lower()
    marker = "summary:"
    idx = text.find(marker)
    body = text[idx + len(marker) :] if idx >= 0 else text
    return " ".join(_OBJECTIVE_TOKEN_RE.findall(body))


def _shingle_tokens(document: RagDocument) -> set[str]:
    bag = " ".join(
        [
            document.title,
            " ".join(document.topics),
            " ".join(document.keywords),
            _normalize_advice_text(document),
        ]
    ).lower()
    toks = _OBJECTIVE_TOKEN_RE.findall(bag)
    if len(toks) < 3:
        return set(toks)
    return {" ".join(toks[i : i + 3]) for i in range(len(toks) - 2)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _is_near_duplicate(
    document: RagDocument,
    *,
    prior_docs: Sequence[RagDocument],
    prior_shingles: Sequence[set[str]],
    threshold: float,
) -> bool:
    advice = _normalize_advice_text(document)
    if advice:
        for prior in prior_docs:
            if advice == _normalize_advice_text(prior):
                return True
    sig = _shingle_tokens(document)
    for prior_sig in prior_shingles:
        if _jaccard(sig, prior_sig) >= threshold:
            return True
    return False


def _normalize_lane(scores: Mapping[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    peak = max(scores.values())
    if peak <= 0.0:
        return {doc_id: 0.0 for doc_id in scores}
    return {doc_id: value / peak for doc_id, value in scores.items()}


def _metadata_overlap(document: RagDocument, query: RagQuery) -> float:
    """0..1 style overlap used as a gate for the flat metadata bonus."""
    hits = 0
    checks = 0
    q_topics = {t.lower() for t in query.topics}
    d_topics = {t.lower() for t in document.topics}
    if q_topics:
        checks += 1
        if q_topics & d_topics:
            hits += 1
    q_ents = {e.lower() for e in query.entities}
    d_ents = {e.lower() for e in document.entities}
    if q_ents:
        checks += 1
        if q_ents & d_ents:
            hits += 1
    if query.biome and document.biomes:
        checks += 1
        if query.biome.lower() in {b.lower() for b in document.biomes}:
            hits += 1
    if query.phase and document.colony_phases:
        checks += 1
        if query.phase.lower() in {p.lower() for p in document.colony_phases}:
            hits += 1
    if checks == 0:
        return 0.0
    return hits / checks


def fuse_scores(
    *,
    document: RagDocument,
    query: RagQuery,
    lexical: float,
    semantic: float,
    lex_norm: float,
    sem_norm: float,
    lexical_rank: int | None,
    semantic_rank: int | None,
    matched_terms: Sequence[str],
    matched_fields: Sequence[str],
    recently_supplied: set[str],
    config: HybridFusionConfig,
) -> RagComponentScores:
    """Compute observable component scores and a deterministic final score."""
    reasons: list[str] = []
    method = config.fusion_method

    metadata = 0.0
    overlap = _metadata_overlap(document, query)
    if overlap > 0.0:
        metadata = config.metadata_bonus * overlap
        reasons.append(f"metadata:{overlap:.2f}")

    confidence = float(document.confidence) * config.confidence_bonus_scale
    if confidence:
        reasons.append(f"confidence:{document.confidence:.2f}")

    layer = 0.0
    if query.layer in document.layers:
        layer = config.layer_bonus
        reasons.append("layer_match")

    phase = 0.0
    if query.phase and document.colony_phases:
        if query.phase.lower() in {p.lower() for p in document.colony_phases}:
            phase = config.phase_bonus
            reasons.append("phase_match")

    objective = 0.0
    obj_toks = _tokenize_objective(query.current_objective)
    if obj_toks:
        doc_toks = {t.lower() for t in document.topics} | {k.lower() for k in document.keywords}
        if obj_toks & doc_toks:
            objective = config.objective_bonus
            reasons.append("objective_match")

    source = config.source_bonus if document.source_ids else 0.0
    if source:
        reasons.append("has_source")

    recency = 0.0
    if document.document_id in recently_supplied and not _is_critical_fact(document):
        recency = config.recency_penalty
        reasons.append("recency_penalty")
    elif document.document_id in recently_supplied and _is_critical_fact(document):
        reasons.append("recency_bypass_critical_fact")

    if method is FusionMethod.RRF:
        base = 0.0
        if lexical_rank is not None:
            base += 1.0 / (config.rrf_k + lexical_rank)
            reasons.append(f"rrf_lex:{lexical_rank}")
        if semantic_rank is not None:
            base += 1.0 / (config.rrf_k + semantic_rank)
            reasons.append(f"rrf_sem:{semantic_rank}")
        final = base + metadata + confidence + layer + phase + objective + source - recency
    else:
        final = (
            config.lexical_weight * lex_norm
            + config.semantic_weight * sem_norm
            + metadata
            + confidence
            + layer
            + phase
            + objective
            + source
            - recency
        )
        reasons.append(f"weighted:lex={lex_norm:.3f},sem={sem_norm:.3f}")

    return RagComponentScores(
        lexical=float(lexical),
        semantic=float(semantic),
        metadata=float(metadata),
        confidence=float(confidence),
        layer=float(layer),
        phase=float(phase),
        recency_penalty=float(recency),
        final=float(final),
        matched_terms=list(matched_terms),
        matched_fields=list(matched_fields),
        reasons=reasons,
    )


@dataclass(slots=True)
class _LaneEntry:
    document: RagDocument
    lexical: float = 0.0
    semantic: float = 0.0
    lexical_rank: int | None = None
    semantic_rank: int | None = None
    matched_terms: list[str] = field(default_factory=list)
    matched_fields: list[str] = field(default_factory=list)


def _union_candidates(
    lexical_hits: Sequence[RagScoredDocument],
    vector_hits: Sequence[RagScoredDocument],
) -> dict[str, _LaneEntry]:
    """Merge lanes by document_id; preserve first document object + ranks."""
    pool: dict[str, _LaneEntry] = {}

    for item in lexical_hits:
        doc_id = item.document.document_id
        pool[doc_id] = _LaneEntry(
            document=item.document,
            lexical=float(item.scores.lexical),
            lexical_rank=int(item.rank) if item.rank else None,
            matched_terms=list(item.scores.matched_terms),
            matched_fields=list(item.scores.matched_fields),
        )

    for item in vector_hits:
        doc_id = item.document.document_id
        if doc_id in pool:
            entry = pool[doc_id]
            entry.semantic = float(item.scores.semantic)
            entry.semantic_rank = int(item.rank) if item.rank else None
        else:
            pool[doc_id] = _LaneEntry(
                document=item.document,
                semantic=float(item.scores.semantic),
                semantic_rank=int(item.rank) if item.rank else None,
            )
    return pool


def _apply_diversity_and_caps(
    ranked: Sequence[RagScoredDocument],
    *,
    top_k: int,
    query: RagQuery,
    config: HybridFusionConfig,
) -> list[RagScoredDocument]:
    """Type balance, near-duplicate suppression, contested counter-position."""
    selected: list[RagScoredDocument] = []
    selected_ids: set[str] = set()
    type_counts: dict[KnowledgeClass, int] = {}
    shingles: list[set[str]] = []
    selected_docs: list[RagDocument] = []

    facts = [item for item in ranked if item.document.knowledge_type is KnowledgeClass.FACT]
    reserve_n = min(2, len(facts), top_k)

    def try_add(item: RagScoredDocument, *, force: bool = False) -> bool:
        if len(selected) >= top_k:
            return False
        doc = item.document
        if doc.document_id in selected_ids:
            return False
        cls = doc.knowledge_type
        cap = _TYPE_CAPS.get(cls)
        if cap is not None and type_counts.get(cls, 0) >= cap and not force:
            return False
        if _is_near_duplicate(
            doc,
            prior_docs=selected_docs,
            prior_shingles=shingles,
            threshold=config.duplicate_jaccard_threshold,
        ):
            return False
        selected.append(item)
        selected_ids.add(doc.document_id)
        type_counts[cls] = type_counts.get(cls, 0) + 1
        shingles.append(_shingle_tokens(doc))
        selected_docs.append(doc)
        return True

    for item in facts[:reserve_n]:
        try_add(item)

    for item in ranked:
        if len(selected) >= top_k:
            break
        try_add(item)

    # Contested counter-position: Grand/Commander only, at most one.
    if query.layer is not KnowledgeLayer.NEEDLE and len(selected) < top_k:
        primary = next(
            (
                item
                for item in selected
                if item.document.contested
                or item.document.evidence_type is KnowledgeEvidenceType.CONTESTED
            ),
            None,
        )
        if primary is not None and primary.document.knowledge_type is KnowledgeClass.STRATEGY:
            primary_sig = _shingle_tokens(primary.document)
            for item in ranked:
                if item.document.document_id in selected_ids:
                    continue
                if item.document.knowledge_type is not KnowledgeClass.STRATEGY:
                    continue
                alt_sig = _shingle_tokens(item.document)
                if _jaccard(primary_sig, alt_sig) >= 0.55:
                    continue
                counter = RagScoredDocument(
                    document=item.document,
                    scores=item.scores.model_copy(
                        update={
                            "reasons": list(item.scores.reasons) + ["contested_counter"],
                        }
                    ),
                    rank=0,
                )
                if try_add(counter, force=True):
                    break

    for rank, item in enumerate(selected, start=1):
        item.rank = rank
    return selected


class HybridRetriever:
    """Orchestrate eligibility-filtered lexical + vector lanes and fuse them."""

    def __init__(
        self,
        lexical: LexicalRetrieverProtocol,
        vector: VectorRetrieverProtocol | None = None,
        *,
        config: HybridFusionConfig | None = None,
        documents_by_id: Mapping[str, RagDocument] | None = None,
    ) -> None:
        self._lexical = lexical
        self._vector = vector
        self._config = config or HybridFusionConfig()
        self._documents_by_id = dict(documents_by_id or {})

    @property
    def config(self) -> HybridFusionConfig:
        return self._config

    def retrieve(
        self,
        query: RagQuery,
        *,
        options: HybridRetrieveOptions | None = None,
    ) -> RagRetrievalResult:
        opts = options or HybridRetrieveOptions()
        started = time.perf_counter()
        deadline_ms = opts.deadline_ms
        notes: list[str] = []
        failure_category: str | None = None
        deadline_exceeded = False
        vector_status = VectorIndexStatus.DISABLED_BY_CONFIG
        lexical_hits: list[RagScoredDocument] = []
        vector_hits: list[RagScoredDocument] = []

        top_k = (
            clamp_layer_top_k(query.layer, opts.top_k)
            if opts.top_k is not None
            else default_top_k_for_layer(query.layer)
        )

        def elapsed_ms() -> float:
            return (time.perf_counter() - started) * 1000.0

        def past_deadline() -> bool:
            return deadline_ms is not None and elapsed_ms() >= float(deadline_ms)

        try:
            lexical_hits = list(
                self._lexical.retrieve(query, top_n=self._config.lexical_top_n)
            )
        except Exception as exc:  # noqa: BLE001 — planner must continue
            notes.append(f"lexical_failed:{type(exc).__name__}")
            lexical_hits = []
            failure_category = RAG_DEADLINE_EXCEEDED if past_deadline() else "RAG_LEXICAL_FAILED"

        if past_deadline() and not lexical_hits:
            deadline_exceeded = True
            failure_category = RAG_DEADLINE_EXCEEDED
            return self._empty_result(
                query,
                opts=opts,
                notes=notes + ["deadline before lexical completed"],
                failure_category=failure_category,
                deadline_exceeded=True,
                deadline_ms=deadline_ms,
                latency_ms=elapsed_ms(),
                vector_status=vector_status,
            )

        if past_deadline():
            deadline_exceeded = True
            notes.append("vector_abandoned_deadline")
            failure_category = RAG_DEADLINE_EXCEEDED
            vector_outcome = empty_vector_outcome(
                status=VectorIndexStatus.DISABLED_BY_CONFIG,
                failure_category=RAG_DEADLINE_EXCEEDED,
                notes=["vector abandoned: deadline exceeded after lexical"],
            )
        elif opts.skip_vector or self._vector is None:
            vector_outcome = empty_vector_outcome(notes=["vector lane skipped"])
        else:
            try:
                vector_outcome = run_vector_lane(
                    self._vector,
                    query,
                    top_n=self._config.vector_top_n,
                )
            except Exception as exc:  # noqa: BLE001
                notes.append(f"vector_failed:{type(exc).__name__}")
                vector_outcome = empty_vector_outcome(
                    status=VectorIndexStatus.DISABLED_CORRUPT,
                    failure_category="RAG_VECTOR_CORRUPT",
                    notes=[str(exc)],
                )
            if past_deadline():
                deadline_exceeded = True
                notes.append("vector_discarded_after_deadline")
                failure_category = RAG_DEADLINE_EXCEEDED
                vector_outcome = empty_vector_outcome(
                    status=vector_outcome.vector_status,
                    failure_category=RAG_DEADLINE_EXCEEDED,
                    notes=list(vector_outcome.notes) + ["discarded after deadline"],
                )

        vector_status = vector_outcome.vector_status
        if vector_outcome.failure_category and failure_category is None:
            failure_category = vector_outcome.failure_category
        notes.extend(vector_outcome.notes)

        if not vector_outcome.use_lexical_fallback:
            vector_hits = list(vector_outcome.documents)

        if not lexical_hits and not vector_hits:
            if past_deadline():
                deadline_exceeded = True
                failure_category = failure_category or RAG_DEADLINE_EXCEEDED
            return self._empty_result(
                query,
                opts=opts,
                notes=notes + ["both lanes empty"],
                failure_category=failure_category,
                deadline_exceeded=deadline_exceeded,
                deadline_ms=deadline_ms,
                latency_ms=elapsed_ms(),
                vector_status=vector_status,
            )

        fused = self._fuse_pool(
            query,
            lexical_hits=lexical_hits,
            vector_hits=vector_hits,
            recently_supplied=set(opts.recently_supplied_ids),
        )
        selected = _apply_diversity_and_caps(
            fused,
            top_k=top_k,
            query=query,
            config=self._config,
        )

        diagnostics = RagRetrievalDiagnostics(
            mode=opts.mode,
            layer=query.layer,
            lexical_candidate_count=len(lexical_hits),
            vector_candidate_count=len(vector_hits),
            selected_count=len(selected),
            latency_ms=elapsed_ms(),
            deadline_ms=deadline_ms,
            deadline_exceeded=deadline_exceeded,
            vector_status=vector_status,
            failure_category=failure_category,
            notes=notes,
        )
        return RagRetrievalResult(query=query, documents=selected, diagnostics=diagnostics)

    def _fuse_pool(
        self,
        query: RagQuery,
        *,
        lexical_hits: Sequence[RagScoredDocument],
        vector_hits: Sequence[RagScoredDocument],
        recently_supplied: set[str],
    ) -> list[RagScoredDocument]:
        pool = _union_candidates(lexical_hits, vector_hits)
        lex_raw = {doc_id: entry.lexical for doc_id, entry in pool.items()}
        sem_raw = {doc_id: entry.semantic for doc_id, entry in pool.items()}
        lex_norm = _normalize_lane(lex_raw)
        sem_norm = _normalize_lane(sem_raw)

        scored: list[RagScoredDocument] = []
        for doc_id, entry in pool.items():
            scores = fuse_scores(
                document=entry.document,
                query=query,
                lexical=entry.lexical,
                semantic=entry.semantic,
                lex_norm=lex_norm.get(doc_id, 0.0),
                sem_norm=sem_norm.get(doc_id, 0.0),
                lexical_rank=entry.lexical_rank,
                semantic_rank=entry.semantic_rank,
                matched_terms=entry.matched_terms,
                matched_fields=entry.matched_fields,
                recently_supplied=recently_supplied,
                config=self._config,
            )
            scored.append(RagScoredDocument(document=entry.document, scores=scores, rank=0))

        scored.sort(key=lambda item: (-item.scores.final, item.document.document_id))
        for rank, item in enumerate(scored, start=1):
            item.rank = rank
        return scored

    @staticmethod
    def _empty_result(
        query: RagQuery,
        *,
        opts: HybridRetrieveOptions,
        notes: list[str],
        failure_category: str | None,
        deadline_exceeded: bool,
        deadline_ms: int | None,
        latency_ms: float,
        vector_status: VectorIndexStatus,
    ) -> RagRetrievalResult:
        return RagRetrievalResult(
            query=query,
            documents=[],
            diagnostics=RagRetrievalDiagnostics(
                mode=opts.mode,
                layer=query.layer,
                lexical_candidate_count=0,
                vector_candidate_count=0,
                selected_count=0,
                latency_ms=latency_ms,
                deadline_ms=deadline_ms,
                deadline_exceeded=deadline_exceeded,
                vector_status=vector_status,
                failure_category=failure_category,
                notes=notes,
            ),
        )


def compare_fusion_methods_on_fakes(
    *,
    lexical_hits: Sequence[RagScoredDocument],
    vector_hits: Sequence[RagScoredDocument],
    query: RagQuery,
    relevant_ids: Sequence[str],
    k: int = 5,
) -> dict[str, object]:
    """Tiny offline helper: Recall@K for weighted vs RRF on the same fake lanes."""

    def _recall(method: FusionMethod) -> float:
        cfg = HybridFusionConfig(fusion_method=method)
        hybrid = HybridRetriever(
            lexical=_StaticLexical(lexical_hits),
            vector=_StaticVector(vector_hits),
            config=cfg,
        )
        fused = hybrid._fuse_pool(  # noqa: SLF001 — test/eval helper
            query,
            lexical_hits=lexical_hits,
            vector_hits=vector_hits,
            recently_supplied=set(),
        )
        top_ids = [item.document.document_id for item in fused[:k]]
        if not relevant_ids:
            return 0.0
        hits = sum(1 for rid in relevant_ids if rid in top_ids)
        return hits / len(relevant_ids)

    weighted = _recall(FusionMethod.WEIGHTED)
    rrf = _recall(FusionMethod.RRF)
    chosen = FusionMethod.WEIGHTED
    if rrf > weighted + 1e-9:
        chosen = FusionMethod.RRF
    return {
        "weighted_recall_at_k": weighted,
        "rrf_recall_at_k": rrf,
        "chosen": chosen.value,
        "reason": (
            "weighted preferred for observable component scores and fake stability"
            if chosen is FusionMethod.WEIGHTED
            else "rrf higher Recall@K on this fake set"
        ),
    }


class _StaticLexical:
    def __init__(self, hits: Sequence[RagScoredDocument]) -> None:
        self._hits = list(hits)

    def retrieve(self, query: RagQuery, *, top_n: int = 40) -> Sequence[RagScoredDocument]:
        _ = query
        return self._hits[:top_n]


class _StaticVector:
    def __init__(self, hits: Sequence[RagScoredDocument]) -> None:
        self._hits = list(hits)

    def retrieve(self, query: RagQuery, *, top_n: int = 40) -> Sequence[RagScoredDocument]:
        _ = query
        return self._hits[:top_n]


__all__ = [
    "RAG_DEADLINE_EXCEEDED",
    "RAG_INDEX_FINGERPRINT_MISMATCH",
    "HybridFusionConfig",
    "HybridRetrieveOptions",
    "HybridRetriever",
    "clamp_layer_top_k",
    "compare_fusion_methods_on_fakes",
    "default_top_k_for_layer",
    "fuse_scores",
]
