"""Phase 0 surface: imports, config defaults, model instantiate (no production RAG)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from rimplayer.config import RagMode, Settings, get_settings, reset_settings
from rimplayer.knowledge.models import KnowledgeClass, KnowledgeLayer
from rimplayer.knowledge.rag import (
    EmbeddingProviderProtocol,
    LexicalRetrieverProtocol,
    RagCompileManifest,
    RagComponentScores,
    RagDocument,
    RagQuery,
    RagRetrievalDiagnostics,
    RagRetrievalResult,
    RagScoredDocument,
    VectorRetrieverProtocol,
)
from tests.rag.factories import (
    make_compile_manifest,
    make_component_scores,
    make_rag_document,
    make_rag_query,
    make_retrieval_diagnostics,
    make_scored_document,
)


def test_rag_package_exports_contracts() -> None:
    assert RagDocument is not None
    assert RagQuery is not None
    assert RagComponentScores is not None
    assert RagScoredDocument is not None
    assert RagRetrievalResult is not None
    assert RagCompileManifest is not None
    assert RagRetrievalDiagnostics is not None
    assert LexicalRetrieverProtocol is not None
    assert VectorRetrieverProtocol is not None
    assert EmbeddingProviderProtocol is not None


def test_rag_mode_defaults_shadow_ceiling_and_layer_modes() -> None:
    fields = Settings.model_fields
    assert fields["rag_mode"].default is RagMode.SHADOW
    assert fields["rag_grand"].default is RagMode.SHADOW
    assert fields["rag_commander"].default is RagMode.SHADOW
    assert fields["rag_needle"].default is RagMode.OFF
    assert fields["rag_deadline_grand_ms"].default == 250
    assert fields["rag_deadline_commander_ms"].default == 200
    assert fields["rag_deadline_needle_ms"].default == 100
    assert fields["rag_lexical_top_n"].default == 40
    assert fields["rag_vector_top_n"].default == 40
    assert fields["rag_grand_top_k"].default == 12
    assert fields["rag_commander_top_k"].default == 8
    assert fields["rag_needle_top_k"].default == 3
    assert fields["rag_fusion_lexical_weight"].default == 0.55
    assert fields["rag_fusion_semantic_weight"].default == 0.45
    assert fields["rag_recency_penalty"].default == 0.05
    settings = Settings(
        rag_mode=RagMode.SHADOW,
        rag_grand=RagMode.SHADOW,
        rag_commander=RagMode.SHADOW,
        rag_needle=RagMode.OFF,
    )
    assert settings.rag_grand_top_k >= settings.rag_commander_top_k
    assert settings.rag_needle_top_k <= 3


def test_get_settings_exposes_rag_fields() -> None:
    reset_settings()
    cfg = get_settings()
    assert hasattr(cfg, "rag_mode")
    assert isinstance(cfg.rag_mode, RagMode)


def test_rag_document_and_query_forbid_extra_and_reuse_enums() -> None:
    doc = make_rag_document()
    assert doc.knowledge_type is KnowledgeClass.STRATEGY
    assert KnowledgeLayer.COMMANDER in doc.layers
    with pytest.raises(ValidationError):
        RagDocument(
            document_id="d1",
            title="t",
            knowledge_type=KnowledgeClass.FACT,
            text="x",
            unexpected="nope",  # type: ignore[call-arg]
        )
    query = make_rag_query()
    assert query.layer is KnowledgeLayer.COMMANDER
    with pytest.raises(ValidationError):
        RagQuery(layer=KnowledgeLayer.GRAND, bogus=1)  # type: ignore[call-arg]


def test_component_scores_result_manifest_diagnostics_instantiate() -> None:
    scores = make_component_scores()
    scored = make_scored_document(scores=scores)
    assert scored.document.document_id == "CARD-FIXTURE-0001"
    result = RagRetrievalResult(
        query=make_rag_query(),
        documents=[scored],
        diagnostics=make_retrieval_diagnostics(),
    )
    assert len(result.documents) == 1
    manifest = make_compile_manifest()
    assert manifest.document_count == 1
    assert manifest.source_corpus_fingerprint
    diag = make_retrieval_diagnostics()
    assert diag.latency_ms is not None or diag.latency_ms is None


def test_contract_sample_fixture_loads_into_models() -> None:
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parent / "fixtures" / "contract_sample.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    doc = RagDocument.model_validate(raw["documents"][0])
    query = RagQuery.model_validate(raw["queries"][0])
    assert doc.document_id == "CARD-FIXTURE-0001"
    assert query.layer is KnowledgeLayer.COMMANDER


def test_rag_knowledge_modules_do_not_import_executor_or_httpx() -> None:
    from pathlib import Path

    rag_root = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "knowledge" / "rag"
    forbidden = ("httpx", "ActionExecutor", "rimapi", "rimplayer.executor", "rimplayer.actions")
    for path in sorted(rag_root.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        for token in forbidden:
            assert token.lower() not in lowered, f"{path.name} must not reference {token}"
