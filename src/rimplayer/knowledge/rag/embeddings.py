"""Optional local ONNX sentence embeddings for hybrid RAG (Agent C).

Core / lexical-only installs never import ``onnxruntime``. Real model I/O is
lazy and compile/setup-only — no runtime network.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

# ---------------------------------------------------------------------------
# Pinned compact English sentence model (ONNX quantised MiniLM, ~23 MB).
# Verified against Hugging Face API for Xenova/all-MiniLM-L6-v2 (not guessed).
# ---------------------------------------------------------------------------
PINNED_EMBEDDING_MODEL_ID: Final[str] = "Xenova/all-MiniLM-L6-v2"
PINNED_EMBEDDING_MODEL_REVISION: Final[str] = "751bff37182d3f1213fa05d7196b954e230abad9"
PINNED_EMBEDDING_ONNX_RELPATH: Final[str] = "onnx/model_quantized.onnx"
PINNED_EMBEDDING_TOKENIZER_RELPATH: Final[str] = "tokenizer.json"
# Hugging Face LFS OID for onnx/model_quantized.onnx at the pinned revision
# (SHA-256 of file bytes).
PINNED_EMBEDDING_ONNX_SHA256: Final[str] = (
    "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"
)
PINNED_EMBEDDING_DIMENSION: Final[int] = 384
PINNED_EMBEDDING_MAX_SEQ_LENGTH: Final[int] = 256

# Soft pins for the optional ``[rag]`` extra (see pyproject.toml).
PINNED_ONNXRUNTIME_SPEC: Final[str] = "onnxruntime>=1.17,<2"
PINNED_TOKENIZERS_SPEC: Final[str] = "tokenizers>=0.19"
PINNED_NUMPY_SPEC: Final[str] = "numpy>=1.26"


@dataclass(frozen=True, slots=True)
class EmbeddingModelSpec:
    """Immutable identity of the embedding model used for compile + retrieve."""

    model_id: str
    model_revision: str
    onnx_relpath: str
    tokenizer_relpath: str
    onnx_sha256: str
    dimension: int
    max_seq_length: int = PINNED_EMBEDDING_MAX_SEQ_LENGTH

    @classmethod
    def pinned(cls) -> EmbeddingModelSpec:
        return cls(
            model_id=PINNED_EMBEDDING_MODEL_ID,
            model_revision=PINNED_EMBEDDING_MODEL_REVISION,
            onnx_relpath=PINNED_EMBEDDING_ONNX_RELPATH,
            tokenizer_relpath=PINNED_EMBEDDING_TOKENIZER_RELPATH,
            onnx_sha256=PINNED_EMBEDDING_ONNX_SHA256,
            dimension=PINNED_EMBEDDING_DIMENSION,
        )


@dataclass(frozen=True, slots=True)
class EmbeddingProviderStatus:
    """Structured availability result (never raises for missing optional deps)."""

    available: bool
    reason: str = ""
    failure_category: str | None = None


class EmbeddingProviderError(RuntimeError):
    """Raised when a provider is selected but cannot embed (corrupt/missing)."""

    def __init__(self, message: str, *, failure_category: str) -> None:
        super().__init__(message)
        self.failure_category = failure_category


def default_embedding_cache_dir(runtime_dir: Path | None = None) -> Path:
    """Default on-disk cache for the pinned ONNX model files."""
    root = runtime_dir if runtime_dir is not None else Path("runtime")
    return (root / "models" / "rag_embeddings" / PINNED_EMBEDDING_MODEL_ID.replace("/", "__")).resolve()


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return list(vec)
    return [v / norm for v in vec]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def probe_onnx_runtime() -> EmbeddingProviderStatus:
    """Return whether ``onnxruntime`` (and tokenizers/numpy) can be imported."""
    try:
        import importlib

        importlib.import_module("onnxruntime")
        importlib.import_module("tokenizers")
        importlib.import_module("numpy")
    except ImportError as exc:
        return EmbeddingProviderStatus(
            available=False,
            reason=f"optional [rag] extra unavailable: {exc}",
            failure_category="RAG_VECTOR_PROVIDER_UNAVAILABLE",
        )
    return EmbeddingProviderStatus(available=True)


def verify_local_model_files(
    cache_dir: Path,
    *,
    spec: EmbeddingModelSpec | None = None,
    check_hash: bool = True,
) -> EmbeddingProviderStatus:
    """Check pinned model files exist under ``cache_dir`` (no network)."""
    model = spec or EmbeddingModelSpec.pinned()
    onnx_path = cache_dir / model.onnx_relpath
    tok_path = cache_dir / model.tokenizer_relpath
    if not onnx_path.is_file():
        return EmbeddingProviderStatus(
            available=False,
            reason=f"missing ONNX model at {onnx_path}",
            failure_category="RAG_VECTOR_MISSING_MODEL",
        )
    if not tok_path.is_file():
        return EmbeddingProviderStatus(
            available=False,
            reason=f"missing tokenizer at {tok_path}",
            failure_category="RAG_VECTOR_MISSING_MODEL",
        )
    if check_hash:
        actual = _sha256_file(onnx_path)
        if actual.lower() != model.onnx_sha256.lower():
            return EmbeddingProviderStatus(
                available=False,
                reason=(
                    f"ONNX hash mismatch for {onnx_path}: "
                    f"expected {model.onnx_sha256}, got {actual}"
                ),
                failure_category="RAG_VECTOR_CORRUPT",
            )
    return EmbeddingProviderStatus(available=True)


class FakeEmbeddingProvider:
    """Deterministic hash-based embeddings for unit tests (no ONNX)."""

    def __init__(
        self,
        *,
        dimension: int = 8,
        model_id: str = "fake/deterministic-hash",
        model_revision: str = "test-0",
    ) -> None:
        if dimension < 2:
            msg = "FakeEmbeddingProvider dimension must be >= 2"
            raise ValueError(msg)
        self._dimension = dimension
        self._model_id = model_id
        self._model_revision = model_revision

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def model_revision(self) -> str:
        return self._model_revision

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_texts(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        # Expand digest into dimension floats in [-1, 1], then L2-normalise.
        values: list[float] = []
        counter = 0
        while len(values) < self._dimension:
            block = hashlib.sha256(digest + counter.to_bytes(4, "little")).digest()
            counter += 1
            for i in range(0, len(block), 4):
                if len(values) >= self._dimension:
                    break
                raw = int.from_bytes(block[i : i + 4], "little")
                values.append((raw / 0xFFFFFFFF) * 2.0 - 1.0)
        return _l2_normalize(values)


class OnnxEmbeddingProvider:
    """Lazy local ONNX MiniLM provider. Imports numerical deps only on load."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        spec: EmbeddingModelSpec | None = None,
        verify_hash: bool = True,
    ) -> None:
        self._cache_dir = cache_dir.expanduser().resolve()
        self._spec = spec or EmbeddingModelSpec.pinned()
        self._verify_hash = verify_hash
        self._session: object | None = None
        self._tokenizer: object | None = None
        self._input_names: set[str] = set()
        self._np: object | None = None

    @property
    def model_id(self) -> str:
        return self._spec.model_id

    @property
    def model_revision(self) -> str:
        return self._spec.model_revision

    @property
    def dimension(self) -> int:
        return self._spec.dimension

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    def availability(self) -> EmbeddingProviderStatus:
        runtime = probe_onnx_runtime()
        if not runtime.available:
            return runtime
        return verify_local_model_files(
            self._cache_dir,
            spec=self._spec,
            check_hash=self._verify_hash,
        )

    def ensure_loaded(self) -> None:
        """Import ONNX/tokenizers and open the session (no network)."""
        if self._session is not None:
            return
        status = self.availability()
        if not status.available:
            raise EmbeddingProviderError(
                status.reason or "embedding provider unavailable",
                failure_category=status.failure_category or "RAG_VECTOR_PROVIDER_UNAVAILABLE",
            )
        try:
            import numpy as np
            import onnxruntime as ort  # type: ignore[import-not-found]
            from tokenizers import Tokenizer  # type: ignore[import-untyped]
        except ImportError as exc:
            raise EmbeddingProviderError(
                f"optional [rag] extra unavailable: {exc}",
                failure_category="RAG_VECTOR_PROVIDER_UNAVAILABLE",
            ) from exc

        onnx_path = self._cache_dir / self._spec.onnx_relpath
        tok_path = self._cache_dir / self._spec.tokenizer_relpath
        try:
            tokenizer = Tokenizer.from_file(str(tok_path))
            tokenizer.enable_truncation(max_length=self._spec.max_seq_length)
            tokenizer.enable_padding()
            session = ort.InferenceSession(
                str(onnx_path),
                providers=["CPUExecutionProvider"],
            )
        except Exception as exc:  # noqa: BLE001 — surface as structured RAG failure
            raise EmbeddingProviderError(
                f"failed to load ONNX embedding model: {exc}",
                failure_category="RAG_VECTOR_CORRUPT",
            ) from exc

        self._np = np
        self._tokenizer = tokenizer
        self._session = session
        self._input_names = {inp.name for inp in session.get_inputs()}

    def embed_texts(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        self.ensure_loaded()
        assert self._session is not None
        assert self._tokenizer is not None
        assert self._np is not None
        # Optional deps typed as Any so core mypy stays clean without [rag] stubs.
        np: Any = self._np
        tokenizer: Any = self._tokenizer
        session: Any = self._session

        if not texts:
            return []

        encs = tokenizer.encode_batch(list(texts))
        input_ids = np.array([e.ids for e in encs], dtype=np.int64)
        attention_mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
        feeds: dict[str, object] = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }
        if "token_type_ids" in self._input_names:
            feeds["token_type_ids"] = np.array([e.type_ids for e in encs], dtype=np.int64)

        try:
            outputs = session.run(None, feeds)
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingProviderError(
                f"ONNX inference failed: {exc}",
                failure_category="RAG_VECTOR_CORRUPT",
            ) from exc

        hidden = outputs[0]
        mask = attention_mask[:, :, None].astype(np.float32)
        summed = (hidden * mask).sum(axis=1)
        counts = np.clip(mask.sum(axis=1), 1e-9, None)
        emb = summed / counts
        norms = np.clip(np.linalg.norm(emb, axis=1, keepdims=True), 1e-12, None)
        normalised = (emb / norms).astype(np.float32)
        return [row.tolist() for row in normalised]


def build_embedding_provider(
    *,
    cache_dir: Path | None = None,
    prefer_onnx: bool = True,
    allow_fake_fallback: bool = False,
    fake_dimension: int = 8,
) -> FakeEmbeddingProvider | OnnxEmbeddingProvider:
    """Factory: real ONNX when available, optional fake for tests/dev only."""
    if prefer_onnx:
        provider = OnnxEmbeddingProvider(
            cache_dir if cache_dir is not None else default_embedding_cache_dir(),
        )
        status = provider.availability()
        if status.available:
            return provider
        if not allow_fake_fallback:
            raise EmbeddingProviderError(
                status.reason or "ONNX embedding provider unavailable",
                failure_category=status.failure_category or "RAG_VECTOR_PROVIDER_UNAVAILABLE",
            )
    return FakeEmbeddingProvider(dimension=fake_dimension)
