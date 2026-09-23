"""RagService: fingerprints, deadlines, lexical continuation, load-once."""

from __future__ import annotations

import json
import time
from pathlib import Path

from rimplayer.config import Settings
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.embeddings import PINNED_EMBEDDING_MODEL_ID, FakeEmbeddingProvider
from rimplayer.knowledge.rag.hybrid import RAG_DEADLINE_EXCEEDED, HybridRetriever
from rimplayer.knowledge.rag.lexical import LexicalRetriever
from rimplayer.knowledge.rag.models import (
    FusionMethod,
    RagComponentScores,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.service import RagService
from rimplayer.knowledge.rag.vector import (
    RAG_INDEX_FINGERPRINT_MISMATCH,
    VectorCompileFingerprints,
    compile_vector_index,
)
from tests.rag.factories import make_compile_manifest, make_rag_document, make_rag_query, make_scored_document


def _write_runtime(tmp_path: Path, docs: list, *, source_fp: str = "corpus-a", docset_fp: str = "docset-a"):
    runtime = tmp_path / "rag"
    runtime.mkdir(parents=True)
    manifest = make_compile_manifest(
        source_corpus_fingerprint=source_fp,
        document_set_fingerprint=docset_fp,
        document_count=len(docs),
        fusion_method_default=FusionMethod.WEIGHTED,
        vector_status=VectorIndexStatus.DISABLED_BY_CONFIG,
    )
    (runtime / "manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    with (runtime / "documents.jsonl").open("w", encoding="utf-8") as handle:
        for doc in docs:
            handle.write(json.dumps(doc.model_dump(mode="json"), ensure_ascii=False) + "\n")
    (runtime / "lexical").mkdir(exist_ok=True)
    (runtime / "vector").mkdir(exist_ok=True)
    return runtime


def test_config_defaults_pin_minilm() -> None:
    fields = Settings.model_fields
    assert fields["rag_embedding_model_id"].default == PINNED_EMBEDDING_MODEL_ID
    assert fields["rag_embedding_dimension"].default == 384
    assert fields["rag_embedding_model_revision"].default


def test_service_loads_once_and_retrieves_lexical(tmp_path: Path) -> None:
    docs = [
        make_rag_document(
            document_id="CARD-FOOD",
            topics=["food", "food_shortage"],
            keywords=["food", "cook"],
            text="SUMMARY:\nCook meals from raw food.",
            layers=[KnowledgeLayer.COMMANDER],
        )
    ]
    runtime = _write_runtime(tmp_path, docs)
    service = RagService(
        runtime_dir=runtime,
        expected_source_corpus_fingerprint="corpus-a",
        expected_document_set_fingerprint="docset-a",
        auto_load=True,
    )
    status = service.status()
    assert status.loaded is True
    assert status.lexical_ok is True
    assert status.document_count == 1

    result = service.retrieve(
        make_rag_query(topics=["food"], semantic_query="food shortage cook meals")
    )
    assert result.documents
    packed = service.build_context(result)
    assert packed.chars > 0
    assert "untrusted reference data" in packed.text


def test_fingerprint_mismatch_disables_vector_lexical_continues(tmp_path: Path) -> None:
    docs = [
        make_rag_document(
            document_id="CARD-FOOD",
            topics=["food"],
            keywords=["food"],
            text="SUMMARY:\nCook meals.",
            layers=[KnowledgeLayer.COMMANDER],
        )
    ]
    runtime = _write_runtime(tmp_path, docs, source_fp="corpus-a", docset_fp="docset-a")
    provider = FakeEmbeddingProvider(dimension=8)
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint="corpus-STALE",
        document_set_fingerprint="docset-a",
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    compile_vector_index(docs, provider, runtime / "vector", fps)

    failures: list[str] = []

    def _on_failure(category: str, exc: BaseException, corr: dict) -> None:
        _ = exc, corr
        failures.append(category)

    service = RagService(
        runtime_dir=runtime,
        expected_source_corpus_fingerprint="corpus-a",
        expected_document_set_fingerprint="docset-a",
        expected_embedding_model_id=provider.model_id,
        expected_embedding_model_revision=provider.model_revision,
        expected_embedding_dimension=provider.dimension,
        auto_load=True,
        on_failure=_on_failure,
    )
    assert service.status().lexical_ok is True
    assert service.vector_status is VectorIndexStatus.DISABLED_STALE_INDEX
    assert RAG_INDEX_FINGERPRINT_MISMATCH in failures

    result = service.retrieve(make_rag_query(topics=["food"], semantic_query="food cook"))
    assert result.documents  # lexical still works
    assert result.diagnostics.vector_status is VectorIndexStatus.DISABLED_STALE_INDEX


def test_source_fingerprint_mismatch_skips_rag(tmp_path: Path) -> None:
    docs = [make_rag_document(document_id="CARD-X", layers=[KnowledgeLayer.COMMANDER])]
    runtime = _write_runtime(tmp_path, docs, source_fp="corpus-a", docset_fp="docset-a")
    failures: list[str] = []

    def _on_failure(category: str, exc: BaseException, corr: dict) -> None:
        _ = exc, corr
        failures.append(category)

    service = RagService(
        runtime_dir=runtime,
        expected_source_corpus_fingerprint="corpus-OTHER",
        expected_document_set_fingerprint="docset-a",
        auto_load=True,
        on_failure=_on_failure,
    )
    assert service.status().loaded is False
    assert service.status().lexical_ok is False
    assert RAG_INDEX_FINGERPRINT_MISMATCH in failures
    result = service.retrieve(make_rag_query())
    assert result.documents == []


def test_service_deadline_grand_commander_needle() -> None:
    settings = Settings(
        rag_deadline_grand_ms=250,
        rag_deadline_commander_ms=200,
        rag_deadline_needle_ms=100,
    )
    assert settings.rag_deadline_grand_ms == 250
    assert settings.rag_deadline_commander_ms == 200
    assert settings.rag_deadline_needle_ms == 100


def test_service_deadline_abandons_vector(tmp_path: Path) -> None:
    docs = [
        make_rag_document(
            document_id="CARD-FOOD",
            topics=["food"],
            keywords=["food", "cook"],
            text="SUMMARY:\nCook meals.",
            layers=[KnowledgeLayer.NEEDLE, KnowledgeLayer.COMMANDER],
        )
    ]
    runtime = _write_runtime(tmp_path, docs)

    class _SlowVector:
        status = VectorIndexStatus.ENABLED
        failure_category = None
        notes: list[str] = []

        def retrieve(self, query, *, top_n: int = 40):
            time.sleep(0.05)
            return [
                make_scored_document(
                    document=docs[0],
                    scores=RagComponentScores(semantic=0.9, final=0.9),
                    rank=1,
                )
            ]

    lexical = LexicalRetriever(docs)
    hybrid = HybridRetriever(lexical, _SlowVector())
    service = RagService(
        runtime_dir=runtime,
        expected_source_corpus_fingerprint="corpus-a",
        expected_document_set_fingerprint="docset-a",
        lexical=lexical,
        vector=_SlowVector(),
        hybrid=hybrid,
        auto_load=True,
    )
    result = service.retrieve(
        make_rag_query(layer=KnowledgeLayer.NEEDLE, topics=["food"], semantic_query="food cook"),
        deadline_ms=5,
    )
    assert result.diagnostics.deadline_exceeded is True
    assert result.diagnostics.failure_category == RAG_DEADLINE_EXCEEDED
    # Lexical may still have returned before the slow vector finished.
    assert result.diagnostics.vector_candidate_count == 0
