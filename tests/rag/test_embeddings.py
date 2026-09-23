"""Unit tests for FakeEmbeddingProvider and pinned ONNX provider surface."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from rimplayer.knowledge.rag.embeddings import (
    PINNED_EMBEDDING_DIMENSION,
    PINNED_EMBEDDING_MODEL_ID,
    PINNED_EMBEDDING_MODEL_REVISION,
    PINNED_EMBEDDING_ONNX_SHA256,
    EmbeddingModelSpec,
    EmbeddingProviderError,
    FakeEmbeddingProvider,
    OnnxEmbeddingProvider,
    default_embedding_cache_dir,
    probe_onnx_runtime,
    verify_local_model_files,
)
from rimplayer.knowledge.rag.protocols import EmbeddingProviderProtocol


def test_fake_embeddings_are_deterministic_and_normalised() -> None:
    provider: EmbeddingProviderProtocol = FakeEmbeddingProvider(dimension=8)
    assert provider.model_id == "fake/deterministic-hash"
    assert provider.dimension == 8
    a = list(provider.embed_texts(["food shortage meals"]))[0]
    b = list(provider.embed_texts(["food shortage meals"]))[0]
    assert a == b
    norm = sum(v * v for v in a) ** 0.5
    assert abs(norm - 1.0) < 1e-6
    other = list(provider.embed_texts(["geothermal power"]))[0]
    assert a != other


def test_fake_embeddings_batch_preserves_order() -> None:
    provider = FakeEmbeddingProvider(dimension=4)
    texts = ["alpha", "beta", "gamma"]
    vectors = list(provider.embed_texts(texts))
    assert len(vectors) == 3
    assert vectors[0] == list(provider.embed_texts(["alpha"]))[0]


def test_pinned_model_spec_matches_constants() -> None:
    spec = EmbeddingModelSpec.pinned()
    assert spec.model_id == PINNED_EMBEDDING_MODEL_ID
    assert spec.model_revision == PINNED_EMBEDDING_MODEL_REVISION
    assert spec.dimension == PINNED_EMBEDDING_DIMENSION
    assert spec.onnx_sha256 == PINNED_EMBEDDING_ONNX_SHA256
    assert PINNED_EMBEDDING_DIMENSION == 384
    assert "MiniLM" in PINNED_EMBEDDING_MODEL_ID


def test_probe_onnx_runtime_does_not_raise() -> None:
    status = probe_onnx_runtime()
    assert isinstance(status.available, bool)
    if not status.available:
        assert status.failure_category == "RAG_VECTOR_PROVIDER_UNAVAILABLE"


def test_verify_local_model_files_missing(tmp_path: Path) -> None:
    status = verify_local_model_files(tmp_path)
    assert status.available is False
    assert status.failure_category == "RAG_VECTOR_MISSING_MODEL"


def test_verify_local_model_files_hash_mismatch(tmp_path: Path) -> None:
    onnx = tmp_path / "onnx"
    onnx.mkdir()
    (onnx / "model_quantized.onnx").write_bytes(b"not-a-real-model")
    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    status = verify_local_model_files(tmp_path, check_hash=True)
    assert status.available is False
    assert status.failure_category == "RAG_VECTOR_CORRUPT"


def test_onnx_provider_lazy_and_fails_without_model(tmp_path: Path) -> None:
    provider = OnnxEmbeddingProvider(tmp_path)
    assert provider.is_loaded is False
    assert provider.model_id == PINNED_EMBEDDING_MODEL_ID
    assert provider.dimension == PINNED_EMBEDDING_DIMENSION
    with pytest.raises(EmbeddingProviderError) as exc_info:
        provider.embed_texts(["hello"])
    assert exc_info.value.failure_category in {
        "RAG_VECTOR_MISSING_MODEL",
        "RAG_VECTOR_PROVIDER_UNAVAILABLE",
    }
    assert provider.is_loaded is False


def test_default_cache_dir_is_under_runtime() -> None:
    path = default_embedding_cache_dir(Path("runtime"))
    assert "rag_embeddings" in str(path)
    assert "Xenova" in str(path) or "all-MiniLM" in str(path)


@pytest.mark.rag_onnx
def test_onnx_provider_smoke_when_model_present() -> None:
    """Optional smoke: requires [rag] extra + local pinned model; never downloads."""
    if os.environ.get("RAG_ONNX_SMOKE", "").strip() not in {"1", "true", "yes"}:
        pytest.skip("set RAG_ONNX_SMOKE=1 to run real ONNX smoke")
    cache = default_embedding_cache_dir()
    status = verify_local_model_files(cache)
    if not status.available:
        pytest.skip(status.reason or "pinned ONNX model not cached locally")
    runtime = probe_onnx_runtime()
    if not runtime.available:
        pytest.skip(runtime.reason or "onnxruntime not installed")
    provider = OnnxEmbeddingProvider(cache)
    vectors = list(provider.embed_texts(["Short-term food shortage with limited meals."]))
    assert len(vectors) == 1
    assert len(vectors[0]) == PINNED_EMBEDDING_DIMENSION
    norm = sum(v * v for v in vectors[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-3
