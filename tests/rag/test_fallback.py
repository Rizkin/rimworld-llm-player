"""Vector-lane structured failures and lexical fallback hook tests."""

from __future__ import annotations

from pathlib import Path

from rimplayer.knowledge.rag.embeddings import FakeEmbeddingProvider
from rimplayer.knowledge.rag.fallback import (
    empty_vector_outcome,
    lexical_fallback_required,
    run_vector_lane,
)
from rimplayer.knowledge.rag.models import VectorIndexStatus
from rimplayer.knowledge.rag.vector import (
    RAG_VECTOR_DISABLED,
    RAG_VECTOR_MISSING_MODEL,
    RAG_VECTOR_PROVIDER_UNAVAILABLE,
    VectorCompileFingerprints,
    VectorRetriever,
    compile_vector_index,
    document_embedding_text,
)
from tests.rag.factories import make_rag_document, make_rag_query


def test_missing_vector_dir_triggers_lexical_fallback() -> None:
    retriever = VectorRetriever(
        documents_by_id={},
        provider=FakeEmbeddingProvider(dimension=4),
        vector_dir=Path("runtime/knowledge/rag/vector-does-not-exist"),
        enabled=True,
    )
    outcome = run_vector_lane(retriever, make_rag_query(), top_n=5)
    assert outcome.use_lexical_fallback is True
    assert lexical_fallback_required(outcome) is True
    assert outcome.documents == []
    assert outcome.vector_status is VectorIndexStatus.DISABLED_MISSING_MODEL
    assert outcome.failure_category == RAG_VECTOR_MISSING_MODEL


def test_disabled_by_config_triggers_fallback() -> None:
    retriever = VectorRetriever(
        documents_by_id={},
        enabled=False,
    )
    outcome = run_vector_lane(retriever, make_rag_query())
    assert outcome.use_lexical_fallback is True
    assert outcome.vector_status is VectorIndexStatus.DISABLED_BY_CONFIG
    assert outcome.failure_category == RAG_VECTOR_DISABLED


def test_provider_missing_at_query_time_triggers_fallback(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=4)
    docs = [make_rag_document(document_id="CARD-A")]
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="c",
        document_set_fingerprint="d",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    artifacts = compile_vector_index(docs, provider, tmp_path / "vector", fps)
    retriever = VectorRetriever(
        documents_by_id={d.document_id: d for d in docs},
        provider=None,
        artifacts=artifacts,
    )
    outcome = run_vector_lane(retriever, make_rag_query(), top_n=3)
    assert outcome.use_lexical_fallback is True
    assert outcome.vector_status is VectorIndexStatus.DISABLED_PROVIDER
    assert outcome.failure_category == RAG_VECTOR_PROVIDER_UNAVAILABLE


def test_successful_vector_lane_skips_lexical_fallback(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=8)
    docs = [
        make_rag_document(
            document_id="CARD-FOOD",
            title="Food shortage meals",
            text="Cook available meals from raw food before hunger spikes.",
            topics=["food"],
        )
    ]
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="c",
        document_set_fingerprint="d",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    artifacts = compile_vector_index(docs, provider, tmp_path / "vector", fps)
    retriever = VectorRetriever(
        documents_by_id={d.document_id: d for d in docs},
        provider=provider,
        artifacts=artifacts,
    )
    query = make_rag_query(semantic_query=document_embedding_text(docs[0]))
    outcome = run_vector_lane(retriever, query, top_n=3)
    assert outcome.use_lexical_fallback is False
    assert outcome.vector_status is VectorIndexStatus.ENABLED
    assert outcome.failure_category is None
    assert outcome.documents
    assert outcome.vector_ok is True


def test_corrupt_index_triggers_fallback(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=4)
    docs = [make_rag_document(document_id="CARD-A")]
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="c",
        document_set_fingerprint="d",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    compile_vector_index(docs, provider, tmp_path / "vector", fps)
    (tmp_path / "vector" / "embeddings.f32").write_bytes(b"xx")
    retriever = VectorRetriever(
        documents_by_id={d.document_id: d for d in docs},
        provider=provider,
        vector_dir=tmp_path / "vector",
    )
    outcome = run_vector_lane(retriever, make_rag_query())
    assert outcome.use_lexical_fallback is True
    assert outcome.vector_status is VectorIndexStatus.DISABLED_CORRUPT
    assert outcome.failure_category == "RAG_VECTOR_CORRUPT"


def test_empty_vector_outcome_stub() -> None:
    outcome = empty_vector_outcome(notes=["not justified"])
    assert outcome.use_lexical_fallback is True
    assert outcome.documents == []
    assert "not justified" in outcome.notes
