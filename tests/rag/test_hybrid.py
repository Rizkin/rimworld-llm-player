"""Hybrid fusion / ranking: weighted vs RRF, deadlines, contested, diversity."""

from __future__ import annotations

import time
from collections.abc import Sequence

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeEvidenceType, KnowledgeLayer
from rimplayer.knowledge.rag.hybrid import (
    RAG_DEADLINE_EXCEEDED,
    HybridFusionConfig,
    HybridRetrieveOptions,
    HybridRetriever,
    clamp_layer_top_k,
    compare_fusion_methods_on_fakes,
)
from rimplayer.knowledge.rag.lexical import LexicalRetriever
from rimplayer.knowledge.rag.models import (
    FusionMethod,
    RagComponentScores,
    RagScoredDocument,
    VectorIndexStatus,
)
from tests.rag.factories import make_rag_document, make_rag_query, make_scored_document


def _corpus() -> list:
    return [
        make_rag_document(
            document_id="CARD-FOOD-A",
            title="Cook meals during food shortage",
            topics=["food", "food_shortage"],
            keywords=["food", "cook", "meals"],
            text="TITLE:\nCook meals\n\nSUMMARY:\nCook available meals from raw food.",
            knowledge_type=KnowledgeClass.STRATEGY,
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.NEEDLE],
            colony_phases=["early"],
            confidence=0.9,
            source_ids=["SRC-000001"],
        ),
        make_rag_document(
            document_id="CARD-FOOD-B",
            title="Hunt wildlife when stores empty",
            topics=["food", "hunting"],
            keywords=["food", "hunt", "wildlife"],
            text="TITLE:\nHunt wildlife\n\nSUMMARY:\nSend hunters when meal stores are empty.",
            knowledge_type=KnowledgeClass.STRATEGY,
            contested=True,
            evidence_type=KnowledgeEvidenceType.CONTESTED,
            layers=[KnowledgeLayer.COMMANDER],
            colony_phases=["early"],
            confidence=0.6,
            source_ids=["SRC-000002"],
        ),
        make_rag_document(
            document_id="CARD-FOOD-FACT",
            title="Colonists consume ~1.6 nutrition/day",
            topics=["food"],
            keywords=["nutrition", "food"],
            text="TITLE:\nNutrition rate\n\nSUMMARY:\nColonists consume about 1.6 nutrition per day.",
            knowledge_type=KnowledgeClass.FACT,
            evidence_type=KnowledgeEvidenceType.MECHANIC_FACT,
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.GRAND, KnowledgeLayer.NEEDLE],
            confidence=0.95,
            source_ids=["SRC-000003"],
        ),
        make_rag_document(
            document_id="CARD-POWER",
            title="Geothermal baseload",
            topics=["power", "geothermal"],
            keywords=["geothermal", "power"],
            text="TITLE:\nGeothermal\n\nSUMMARY:\nBuild geothermal on steam geysers.",
            knowledge_type=KnowledgeClass.STRATEGY,
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.GRAND],
            confidence=0.8,
            source_ids=["SRC-000004"],
        ),
        make_rag_document(
            document_id="CARD-FOOD-DUP",
            title="Cook meals during food shortage duplicate",
            topics=["food", "food_shortage"],
            keywords=["food", "cook", "meals"],
            text="TITLE:\nCook meals\n\nSUMMARY:\nCook available meals from raw food.",
            knowledge_type=KnowledgeClass.STRATEGY,
            layers=[KnowledgeLayer.COMMANDER],
            confidence=0.7,
            source_ids=["SRC-000005"],
        ),
    ]


class _FakeVector:
    """Deterministic vector lane returning pre-scored docs."""

    def __init__(self, hits: Sequence[RagScoredDocument], *, delay_s: float = 0.0) -> None:
        self._hits = list(hits)
        self._delay_s = delay_s
        self.status = VectorIndexStatus.ENABLED
        self.failure_category = None
        self.notes: list[str] = []

    def retrieve(self, query, *, top_n: int = 40) -> Sequence[RagScoredDocument]:
        _ = query
        if self._delay_s > 0:
            time.sleep(self._delay_s)
        return self._hits[:top_n]


def test_clamp_layer_top_k_ranges() -> None:
    assert clamp_layer_top_k(KnowledgeLayer.GRAND, 20) == 12
    assert clamp_layer_top_k(KnowledgeLayer.GRAND, 3) == 5
    assert clamp_layer_top_k(KnowledgeLayer.COMMANDER, 10) == 8
    assert clamp_layer_top_k(KnowledgeLayer.COMMANDER, 2) == 4
    assert clamp_layer_top_k(KnowledgeLayer.NEEDLE, 9) == 3
    assert clamp_layer_top_k(KnowledgeLayer.NEEDLE, 1) == 1


def test_hybrid_fuses_lexical_and_vector_with_observable_scores() -> None:
    docs = _corpus()
    lexical = LexicalRetriever(docs)
    vector_hits = [
        make_scored_document(
            document=docs[0],
            scores=RagComponentScores(semantic=0.91, final=0.91, reasons=["cosine"]),
            rank=1,
        ),
        make_scored_document(
            document=docs[2],
            scores=RagComponentScores(semantic=0.55, final=0.55, reasons=["cosine"]),
            rank=2,
        ),
    ]
    hybrid = HybridRetriever(
        lexical,
        _FakeVector(vector_hits),
        config=HybridFusionConfig(
            fusion_method=FusionMethod.WEIGHTED, lexical_top_n=10, vector_top_n=10
        ),
    )
    query = make_rag_query(
        topics=["food", "food_shortage"],
        semantic_query="food shortage cook meals",
        current_objective="stabilize_food",
        phase="early",
        layer=KnowledgeLayer.COMMANDER,
    )
    result = hybrid.retrieve(query, options=HybridRetrieveOptions(top_k=5))
    assert result.documents
    assert result.diagnostics.lexical_candidate_count >= 1
    assert result.diagnostics.vector_candidate_count >= 1
    top = result.documents[0]
    assert top.scores.final > 0.0
    assert top.scores.reasons
    ids = [d.document.document_id for d in result.documents]
    assert "CARD-FOOD-A" in ids or "CARD-FOOD-FACT" in ids


def test_weighted_vs_rrf_on_fakes_selects_weighted_by_default() -> None:
    docs = _corpus()
    lexical_hits = [
        make_scored_document(
            document=docs[0],
            scores=RagComponentScores(lexical=3.0, final=3.0),
            rank=1,
        ),
        make_scored_document(
            document=docs[2],
            scores=RagComponentScores(lexical=2.0, final=2.0),
            rank=2,
        ),
        make_scored_document(
            document=docs[3],
            scores=RagComponentScores(lexical=0.5, final=0.5),
            rank=3,
        ),
    ]
    vector_hits = [
        make_scored_document(
            document=docs[2],
            scores=RagComponentScores(semantic=0.99, final=0.99),
            rank=1,
        ),
        make_scored_document(
            document=docs[0],
            scores=RagComponentScores(semantic=0.80, final=0.80),
            rank=2,
        ),
    ]
    comparison = compare_fusion_methods_on_fakes(
        lexical_hits=lexical_hits,
        vector_hits=vector_hits,
        query=make_rag_query(),
        relevant_ids=["CARD-FOOD-A", "CARD-FOOD-FACT"],
        k=2,
    )
    assert comparison["chosen"] == FusionMethod.WEIGHTED.value
    assert comparison["weighted_recall_at_k"] >= comparison["rrf_recall_at_k"] - 1e-9


def test_recency_penalty_bypassed_for_critical_fact() -> None:
    docs = _corpus()
    lexical = LexicalRetriever(docs)
    hybrid = HybridRetriever(lexical, None, config=HybridFusionConfig(recency_penalty=0.5))
    query = make_rag_query(topics=["food"], semantic_query="food nutrition")
    result = hybrid.retrieve(
        query,
        options=HybridRetrieveOptions(
            top_k=5,
            recently_supplied_ids=["CARD-FOOD-FACT", "CARD-FOOD-A"],
        ),
    )
    by_id = {d.document.document_id: d for d in result.documents}
    if "CARD-FOOD-FACT" in by_id:
        assert by_id["CARD-FOOD-FACT"].scores.recency_penalty == 0.0
        assert "recency_bypass_critical_fact" in by_id["CARD-FOOD-FACT"].scores.reasons
    if "CARD-FOOD-A" in by_id:
        assert by_id["CARD-FOOD-A"].scores.recency_penalty > 0.0


def test_contested_counter_for_commander_not_needle() -> None:
    docs = _corpus()
    lexical = LexicalRetriever(docs)
    hybrid = HybridRetriever(lexical, None, config=HybridFusionConfig(lexical_top_n=20))
    commander_q = make_rag_query(
        topics=["food", "hunting"],
        semantic_query="hunt wildlife empty stores contested",
        layer=KnowledgeLayer.COMMANDER,
    )
    commander = hybrid.retrieve(commander_q, options=HybridRetrieveOptions(top_k=5))
    contested_selected = any(
        d.document.contested and d.document.knowledge_type is KnowledgeClass.STRATEGY
        for d in commander.documents
    )
    if contested_selected and len(commander.documents) >= 2:
        commander_reasons = [r for d in commander.documents for r in d.scores.reasons]
        assert "contested_counter" in commander_reasons or any(
            d.document.document_id == "CARD-FOOD-A" for d in commander.documents
        )

    needle_q = make_rag_query(
        topics=["food", "hunting"],
        semantic_query="hunt wildlife empty stores contested",
        layer=KnowledgeLayer.NEEDLE,
    )
    needle = hybrid.retrieve(needle_q, options=HybridRetrieveOptions(top_k=3))
    needle_reasons = [r for d in needle.documents for r in d.scores.reasons]
    assert "contested_counter" not in needle_reasons
    assert len(needle.documents) <= 3


def test_near_duplicate_suppressed() -> None:
    docs = _corpus()
    lexical = LexicalRetriever(docs)
    hybrid = HybridRetriever(lexical, None)
    query = make_rag_query(
        topics=["food", "food_shortage"], semantic_query="cook meals food shortage"
    )
    result = hybrid.retrieve(query, options=HybridRetrieveOptions(top_k=5))
    ids = [d.document.document_id for d in result.documents]
    if "CARD-FOOD-A" in ids:
        assert "CARD-FOOD-DUP" not in ids


def test_vector_deadline_falls_back_to_lexical() -> None:
    docs = _corpus()
    lexical = LexicalRetriever(docs)
    vector_hits = [
        make_scored_document(
            document=docs[3],
            scores=RagComponentScores(semantic=0.99, final=0.99),
            rank=1,
        )
    ]
    slow = _FakeVector(vector_hits, delay_s=0.05)
    hybrid = HybridRetriever(lexical, slow)
    query = make_rag_query(topics=["food"], semantic_query="food shortage cook")
    result = hybrid.retrieve(
        query,
        options=HybridRetrieveOptions(top_k=4, deadline_ms=5),
    )
    assert result.diagnostics.deadline_exceeded is True
    assert result.diagnostics.failure_category == RAG_DEADLINE_EXCEEDED
    assert result.diagnostics.vector_candidate_count == 0


def test_both_lanes_fail_returns_empty() -> None:
    class _BoomLexical:
        def retrieve(self, query, *, top_n: int = 40):
            raise RuntimeError("lexical boom")

    class _BoomVector:
        status = VectorIndexStatus.DISABLED_CORRUPT
        failure_category = "RAG_VECTOR_CORRUPT"
        notes = ["boom"]

        def retrieve(self, query, *, top_n: int = 40):
            raise RuntimeError("vector boom")

    hybrid = HybridRetriever(_BoomLexical(), _BoomVector())
    result = hybrid.retrieve(make_rag_query(), options=HybridRetrieveOptions(top_k=4))
    assert result.documents == []


def test_needle_hard_cap_three() -> None:
    docs = _corpus() + [
        make_rag_document(
            document_id=f"CARD-EXTRA-{i}",
            title=f"Food tip {i}",
            topics=["food"],
            keywords=["food"],
            text=f"SUMMARY:\nFood tip number {i}.",
            layers=[KnowledgeLayer.NEEDLE],
        )
        for i in range(6)
    ]
    lexical = LexicalRetriever(docs)
    hybrid = HybridRetriever(lexical, None)
    result = hybrid.retrieve(
        make_rag_query(layer=KnowledgeLayer.NEEDLE, topics=["food"], semantic_query="food"),
        options=HybridRetrieveOptions(top_k=12),
    )
    assert len(result.documents) <= 3
