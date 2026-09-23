"""Unit tests for vector compile, cosine search, and fingerprint checks."""

from __future__ import annotations

from pathlib import Path

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.embeddings import FakeEmbeddingProvider
from rimplayer.knowledge.rag.models import VectorIndexStatus
from rimplayer.knowledge.rag.vector import (
    RAG_INDEX_FINGERPRINT_MISMATCH,
    RAG_VECTOR_CORRUPT,
    VectorCompileFingerprints,
    VectorRetriever,
    compile_vector_index,
    cosine_search,
    document_embedding_text,
    load_vector_index,
)
from tests.rag.factories import make_rag_document, make_rag_query


def _docs() -> list:
    return [
        make_rag_document(
            document_id="CARD-FOOD",
            title="Food shortage meals",
            text="Cook available meals from raw food before hunger spikes.",
            topics=["food", "food_shortage"],
            layers=[KnowledgeLayer.COMMANDER],
        ),
        make_rag_document(
            document_id="CARD-POWER",
            title="Geothermal power redundancy",
            text="Build geothermal generators for stable mid-game power.",
            topics=["power", "geothermal"],
            layers=[KnowledgeLayer.COMMANDER, KnowledgeLayer.GRAND],
        ),
        make_rag_document(
            document_id="CARD-HEAT",
            title="Heat wave cooling",
            text="Use passive coolers and reduce fire risk during heat waves.",
            topics=["temperature", "heat_wave"],
            layers=[KnowledgeLayer.COMMANDER],
        ),
    ]


def test_compile_writes_float32_matrix_and_row_map(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=8)
    docs = _docs()
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="corpus-a",
        document_set_fingerprint="docset-a",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    artifacts = compile_vector_index(docs, provider, tmp_path / "vector", fps)
    assert artifacts.row_count == 3
    assert artifacts.dimension == 8
    assert (tmp_path / "vector" / "embeddings.f32").is_file()
    assert (tmp_path / "vector" / "row_map.json").is_file()
    assert (tmp_path / "vector" / "manifest.json").is_file()
    # Deterministic row order by document_id.
    assert artifacts.document_ids == ["CARD-FOOD", "CARD-HEAT", "CARD-POWER"]


def test_cosine_search_ranks_identical_vector_first() -> None:
    matrix = [
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.7071, 0.7071, 0.0],
    ]
    hits = cosine_search(matrix, [1.0, 0.0, 0.0], top_n=2)
    assert hits[0][0] == 0
    assert abs(hits[0][1] - 1.0) < 1e-5
    assert len(hits) == 2


def test_vector_retriever_returns_semantic_scores(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=8)
    docs = _docs()
    by_id = {d.document_id: d for d in docs}
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="corpus-a",
        document_set_fingerprint="docset-a",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    artifacts = compile_vector_index(docs, provider, tmp_path / "vector", fps)
    retriever = VectorRetriever(
        documents_by_id=by_id,
        provider=provider,
        artifacts=artifacts,
    )
    query = make_rag_query(
        semantic_query=document_embedding_text(by_id["CARD-FOOD"]),
        topics=["food"],
        layer=KnowledgeLayer.COMMANDER,
    )
    results = list(retriever.retrieve(query, top_n=2))
    assert results
    assert results[0].document.document_id == "CARD-FOOD"
    assert results[0].scores.semantic > 0.5
    assert results[0].rank == 1


def test_load_vector_index_fingerprint_mismatch(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=4)
    docs = _docs()
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="corpus-a",
        document_set_fingerprint="docset-a",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    compile_vector_index(docs, provider, tmp_path / "vector", fps)
    loaded = load_vector_index(
        tmp_path / "vector",
        expected_source_corpus_fingerprint="corpus-OTHER",
    )
    assert loaded.ok is False
    assert loaded.status is VectorIndexStatus.DISABLED_STALE_INDEX
    assert loaded.failure_category == RAG_INDEX_FINGERPRINT_MISMATCH


def test_load_vector_index_corrupt_matrix(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=4)
    docs = _docs()
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="corpus-a",
        document_set_fingerprint="docset-a",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    compile_vector_index(docs, provider, tmp_path / "vector", fps)
    (tmp_path / "vector" / "embeddings.f32").write_bytes(b"\x00\x01")
    loaded = load_vector_index(tmp_path / "vector")
    assert loaded.status is VectorIndexStatus.DISABLED_CORRUPT
    assert loaded.failure_category == RAG_VECTOR_CORRUPT


def test_vector_retriever_applies_layer_eligibility(tmp_path: Path) -> None:
    provider = FakeEmbeddingProvider(dimension=8)
    docs = [
        make_rag_document(
            document_id="CARD-GRAND-ONLY",
            title="Long horizon food doctrine",
            text="Plan multi-year food reserves and crop diversity.",
            topics=["food"],
            layers=[KnowledgeLayer.GRAND],
        ),
        make_rag_document(
            document_id="CARD-CMD",
            title="Cook meals now",
            text="Cook meals immediately from raw ingredients.",
            topics=["food"],
            layers=[KnowledgeLayer.COMMANDER],
        ),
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
    query = make_rag_query(
        semantic_query=document_embedding_text(docs[1]),
        layer=KnowledgeLayer.COMMANDER,
    )
    ids = [item.document.document_id for item in retriever.retrieve(query, top_n=5)]
    assert "CARD-CMD" in ids
    assert "CARD-GRAND-ONLY" not in ids
