"""Shared factories for RAG Phase 1+ agents (minimal Phase 0 surface)."""

from __future__ import annotations

from typing import Any

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeEvidenceType, KnowledgeLayer
from rimplayer.knowledge.rag.models import (
    FusionMethod,
    RagCompileExclusion,
    RagCompileManifest,
    RagComponentScores,
    RagDocument,
    RagQuery,
    RagRetrievalDiagnostics,
    RagScoredDocument,
    VectorIndexStatus,
)


def make_rag_document(**overrides: Any) -> RagDocument:
    base: dict[str, Any] = {
        "document_id": "CARD-FIXTURE-0001",
        "source_record_id": "STRAT-FOOD-0001",
        "title": "Low food with raw ingredients available",
        "knowledge_type": KnowledgeClass.STRATEGY,
        "text": (
            "TITLE:\nLow food with raw ingredients available\n\n"
            "TYPE:\nSTRATEGY\n\n"
            "SUMMARY:\nCook available meals from raw food before hunger spikes.\n"
        ),
        "topics": ["food", "food_shortage"],
        "entities": ["MealSimple"],
        "keywords": ["food", "cook", "meals"],
        "layers": [KnowledgeLayer.COMMANDER, KnowledgeLayer.NEEDLE],
        "versions": ["1.5"],
        "dlc_required": [],
        "biomes": [],
        "colony_phases": ["early"],
        "storytellers": [],
        "confidence": 0.8,
        "evidence_type": KnowledgeEvidenceType.COMMON_STRATEGY,
        "source_ids": ["SRC-000001"],
        "contested": False,
        "version_sensitive": False,
        "metadata": {},
    }
    base.update(overrides)
    return RagDocument(**base)


def make_rag_query(**overrides: Any) -> RagQuery:
    base: dict[str, Any] = {
        "topics": ["food", "food_shortage"],
        "entities": [],
        "semantic_query": "Short-term food shortage with limited prepared meals.",
        "layer": KnowledgeLayer.COMMANDER,
        "phase": "early",
        "biome": "temperate_forest",
        "storyteller": "Cassie",
        "active_dlcs": ["Royalty", "Ideology", "Biotech", "Anomaly"],
        "version": "1.5",
        "urgency": "high",
        "current_objective": "stabilize_food",
        "current_blockers": ["no_cook"],
        "recent_failures": [],
        "needle_candidate_names": [],
    }
    base.update(overrides)
    return RagQuery(**base)


def make_component_scores(**overrides: Any) -> RagComponentScores:
    base: dict[str, Any] = {
        "lexical": 0.7,
        "semantic": 0.2,
        "metadata": 0.1,
        "confidence": 0.8,
        "layer": 0.05,
        "phase": 0.0,
        "recency_penalty": 0.0,
        "final": 0.85,
        "matched_terms": ["food"],
        "matched_fields": ["topics"],
        "reasons": ["topic:food"],
    }
    base.update(overrides)
    return RagComponentScores(**base)


def make_scored_document(**overrides: Any) -> RagScoredDocument:
    doc = overrides.pop("document", None) or make_rag_document()
    scores = overrides.pop("scores", None) or make_component_scores()
    base: dict[str, Any] = {
        "document": doc,
        "scores": scores,
        "rank": 1,
    }
    base.update(overrides)
    return RagScoredDocument(**base)


def make_compile_exclusion(**overrides: Any) -> RagCompileExclusion:
    base: dict[str, Any] = {
        "document_id": "CARD-EXCLUDED",
        "reason": "wrong_version",
        "detail": "versions=['1.6']",
    }
    base.update(overrides)
    return RagCompileExclusion(**base)


def make_compile_manifest(**overrides: Any) -> RagCompileManifest:
    base: dict[str, Any] = {
        "target_version": "1.5",
        "dlcs": ["Core", "Royalty", "Ideology", "Biotech", "Anomaly"],
        "document_count": 1,
        "source_corpus_fingerprint": "fixture-corpus-fp",
        "document_set_fingerprint": "fixture-docset-fp",
        "lexical_index_fingerprint": "fixture-lex-fp",
        "vector_row_map_fingerprint": None,
        "embedding_model_id": None,
        "embedding_model_revision": None,
        "embedding_dimension": None,
        "vector_status": VectorIndexStatus.DISABLED_BY_CONFIG,
        "fusion_method_default": FusionMethod.WEIGHTED,
        "semantic_decision": None,
        "exclusions": [],
        "content_hash": "fixture-content-hash",
        "generated_at": None,
    }
    base.update(overrides)
    return RagCompileManifest(**base)


def make_retrieval_diagnostics(**overrides: Any) -> RagRetrievalDiagnostics:
    base: dict[str, Any] = {
        "mode": "shadow",
        "layer": KnowledgeLayer.COMMANDER,
        "lexical_candidate_count": 5,
        "vector_candidate_count": 0,
        "selected_count": 1,
        "latency_ms": 1.5,
        "deadline_ms": 200,
        "deadline_exceeded": False,
        "vector_status": VectorIndexStatus.DISABLED_BY_CONFIG,
        "source_corpus_fingerprint": "fixture-corpus-fp",
        "document_set_fingerprint": "fixture-docset-fp",
        "failure_category": None,
        "notes": [],
    }
    base.update(overrides)
    return RagRetrievalDiagnostics(**base)
