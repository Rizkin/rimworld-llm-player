"""Compile-once float32 vector index and cosine retrieval for hybrid RAG."""

from __future__ import annotations

import hashlib
import json
from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rimplayer.knowledge.rag.embeddings import (
    EmbeddingProviderError,
    FakeEmbeddingProvider,
    OnnxEmbeddingProvider,
)
from rimplayer.knowledge.rag.models import (
    RagComponentScores,
    RagDocument,
    RagQuery,
    RagScoredDocument,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.protocols import EmbeddingProviderProtocol

MATRIX_FILENAME = "embeddings.f32"
ROW_MAP_FILENAME = "row_map.json"
VECTOR_MANIFEST_FILENAME = "manifest.json"

# Failure categories consumed by Hybrid / ledger wiring (coordinator registers later).
RAG_VECTOR_MISSING_MODEL = "RAG_VECTOR_MISSING_MODEL"
RAG_VECTOR_PROVIDER_UNAVAILABLE = "RAG_VECTOR_PROVIDER_UNAVAILABLE"
RAG_VECTOR_CORRUPT = "RAG_VECTOR_CORRUPT"
RAG_INDEX_FINGERPRINT_MISMATCH = "RAG_INDEX_FINGERPRINT_MISMATCH"
RAG_VECTOR_DISABLED = "RAG_VECTOR_DISABLED"


@dataclass(frozen=True, slots=True)
class VectorCompileFingerprints:
    """Fingerprints recorded beside the float32 matrix at compile time."""

    source_corpus_fingerprint: str
    document_set_fingerprint: str
    embedding_model_id: str
    embedding_model_revision: str
    embedding_dimension: int


@dataclass(slots=True)
class VectorIndexArtifacts:
    """In-memory compiled vector assets."""

    matrix: list[list[float]]
    document_ids: list[str]
    dimension: int
    row_map_fingerprint: str
    source_corpus_fingerprint: str
    document_set_fingerprint: str
    embedding_model_id: str
    embedding_model_revision: str
    embedding_dimension: int
    vector_status: VectorIndexStatus = VectorIndexStatus.ENABLED

    @property
    def row_count(self) -> int:
        return len(self.document_ids)


@dataclass(slots=True)
class VectorLoadResult:
    """Structured load outcome for Hybrid fallback wiring."""

    artifacts: VectorIndexArtifacts | None = None
    status: VectorIndexStatus = VectorIndexStatus.DISABLED_BY_CONFIG
    failure_category: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.artifacts is not None and self.status is VectorIndexStatus.ENABLED


def default_vector_dir(rag_runtime_dir: Path | None = None) -> Path:
    root = rag_runtime_dir if rag_runtime_dir is not None else Path("runtime/knowledge/rag")
    return (root / "vector").resolve()


def document_embedding_text(document: RagDocument) -> str:
    """Stable text used for document embedding (title + topics + body)."""
    topics = " ".join(document.topics)
    parts = [document.title.strip(), topics.strip(), document.text.strip()]
    return "\n".join(part for part in parts if part)


def query_embedding_text(query: RagQuery) -> str:
    if query.semantic_query.strip():
        return query.semantic_query.strip()
    bits = list(query.topics) + list(query.entities)
    if query.current_objective:
        bits.append(query.current_objective)
    return " ".join(bits).strip()


def compute_row_map_fingerprint(document_ids: Sequence[str]) -> str:
    payload = json.dumps(list(document_ids), separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _write_float32_matrix(path: Path, matrix: Sequence[Sequence[float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    flat = array("f")
    for row in matrix:
        flat.extend(float(v) for v in row)
    with path.open("wb") as handle:
        flat.tofile(handle)


def _read_float32_matrix(path: Path, *, rows: int, dimension: int) -> list[list[float]]:
    expected_bytes = rows * dimension * 4
    raw = path.read_bytes()
    if len(raw) != expected_bytes:
        msg = (
            f"vector matrix size mismatch at {path}: "
            f"expected {expected_bytes} bytes for {rows}x{dimension}, got {len(raw)}"
        )
        raise ValueError(msg)
    values = array("f")
    values.frombytes(raw)
    if len(values) != rows * dimension:
        msg = f"vector matrix element count mismatch at {path}"
        raise ValueError(msg)
    out: list[list[float]] = []
    for row_idx in range(rows):
        start = row_idx * dimension
        out.append([float(values[start + col]) for col in range(dimension)])
    return out


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    # Prefer dot product when both sides are L2-normalised.
    return float(sum(x * y for x, y in zip(a, b, strict=True)))


def cosine_search(
    matrix: Sequence[Sequence[float]],
    query_vector: Sequence[float],
    *,
    top_n: int,
) -> list[tuple[int, float]]:
    """Return (row_index, score) pairs sorted by score desc, then row asc."""
    if top_n <= 0 or not matrix:
        return []
    scored: list[tuple[float, int]] = []
    for row_idx, row in enumerate(matrix):
        score = cosine_similarity(query_vector, row)
        scored.append((score, row_idx))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [(row_idx, score) for score, row_idx in scored[:top_n]]


def document_eligible(document: RagDocument, query: RagQuery) -> bool:
    """Minimal metadata eligibility (full fusion remains Hybrid's job)."""
    if document.versions and query.version not in document.versions:
        return False
    if query.layer not in document.layers and document.layers:
        return False
    if document.dlc_required:
        active = {d.strip() for d in query.active_dlcs}
        active.add("Core")
        for required in document.dlc_required:
            if required not in active and required != "Core":
                return False
    return True


def compile_vector_index(
    documents: Sequence[RagDocument],
    provider: EmbeddingProviderProtocol,
    output_dir: Path,
    fingerprints: VectorCompileFingerprints,
) -> VectorIndexArtifacts:
    """
    Embed documents once and persist float32 matrix + row map under ``output_dir``.

    Never called on gameplay launch — compile/setup only.
    """
    ordered = sorted(documents, key=lambda doc: doc.document_id)
    document_ids = [doc.document_id for doc in ordered]
    texts = [document_embedding_text(doc) for doc in ordered]
    vectors = list(provider.embed_texts(texts))
    if len(vectors) != len(document_ids):
        msg = "embedding provider returned wrong vector count"
        raise EmbeddingProviderError(msg, failure_category=RAG_VECTOR_CORRUPT)
    dimension = provider.dimension
    for vec in vectors:
        if len(vec) != dimension:
            msg = f"embedding dimension mismatch: expected {dimension}, got {len(vec)}"
            raise EmbeddingProviderError(msg, failure_category=RAG_VECTOR_CORRUPT)

    matrix = [[float(v) for v in row] for row in vectors]
    row_map_fp = compute_row_map_fingerprint(document_ids)
    out = output_dir.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    _write_float32_matrix(out / MATRIX_FILENAME, matrix)
    row_map_payload = {"document_ids": document_ids, "dimension": dimension}
    (out / ROW_MAP_FILENAME).write_text(
        json.dumps(row_map_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    manifest = {
        "source_corpus_fingerprint": fingerprints.source_corpus_fingerprint,
        "document_set_fingerprint": fingerprints.document_set_fingerprint,
        "vector_row_map_fingerprint": row_map_fp,
        "embedding_model_id": fingerprints.embedding_model_id,
        "embedding_model_revision": fingerprints.embedding_model_revision,
        "embedding_dimension": fingerprints.embedding_dimension,
        "document_count": len(document_ids),
        "vector_status": VectorIndexStatus.ENABLED.value,
        "matrix_filename": MATRIX_FILENAME,
        "row_map_filename": ROW_MAP_FILENAME,
    }
    # Keep a content hash excluding nothing volatile (compile time not stored).
    content_hash = hashlib.sha256(_canonical_json(manifest).encode("utf-8")).hexdigest()
    manifest["content_hash"] = content_hash
    (out / VECTOR_MANIFEST_FILENAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return VectorIndexArtifacts(
        matrix=matrix,
        document_ids=document_ids,
        dimension=dimension,
        row_map_fingerprint=row_map_fp,
        source_corpus_fingerprint=fingerprints.source_corpus_fingerprint,
        document_set_fingerprint=fingerprints.document_set_fingerprint,
        embedding_model_id=fingerprints.embedding_model_id,
        embedding_model_revision=fingerprints.embedding_model_revision,
        embedding_dimension=fingerprints.embedding_dimension,
        vector_status=VectorIndexStatus.ENABLED,
    )


def load_vector_index(
    vector_dir: Path,
    *,
    expected_source_corpus_fingerprint: str | None = None,
    expected_document_set_fingerprint: str | None = None,
    expected_model_id: str | None = None,
    expected_model_revision: str | None = None,
    expected_dimension: int | None = None,
) -> VectorLoadResult:
    """Load compiled vectors; mismatches/corruption become structured failures."""
    root = vector_dir.expanduser().resolve()
    manifest_path = root / VECTOR_MANIFEST_FILENAME
    matrix_path = root / MATRIX_FILENAME
    row_map_path = root / ROW_MAP_FILENAME

    if not manifest_path.is_file() or not matrix_path.is_file() or not row_map_path.is_file():
        return VectorLoadResult(
            status=VectorIndexStatus.DISABLED_MISSING_MODEL,
            failure_category=RAG_VECTOR_MISSING_MODEL,
            notes=[f"vector assets missing under {root}"],
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        row_map = json.loads(row_map_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or not isinstance(row_map, dict):
            raise TypeError("manifest/row_map must be JSON objects")
        document_ids = row_map.get("document_ids")
        if not isinstance(document_ids, list) or not all(isinstance(x, str) for x in document_ids):
            raise TypeError("row_map.document_ids must be a list of strings")
        dimension = int(manifest.get("embedding_dimension") or row_map.get("dimension") or 0)
        if dimension <= 0:
            raise ValueError("embedding_dimension missing or invalid")
        matrix = _read_float32_matrix(matrix_path, rows=len(document_ids), dimension=dimension)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return VectorLoadResult(
            status=VectorIndexStatus.DISABLED_CORRUPT,
            failure_category=RAG_VECTOR_CORRUPT,
            notes=[f"corrupt vector index: {exc}"],
        )

    row_map_fp = compute_row_map_fingerprint(document_ids)
    recorded_row_fp = str(manifest.get("vector_row_map_fingerprint") or "")
    if recorded_row_fp and recorded_row_fp != row_map_fp:
        return VectorLoadResult(
            status=VectorIndexStatus.DISABLED_STALE_INDEX,
            failure_category=RAG_INDEX_FINGERPRINT_MISMATCH,
            notes=["vector_row_map_fingerprint does not match row_map.json"],
        )

    source_fp = str(manifest.get("source_corpus_fingerprint") or "")
    docset_fp = str(manifest.get("document_set_fingerprint") or "")
    model_id = str(manifest.get("embedding_model_id") or "")
    model_rev = str(manifest.get("embedding_model_revision") or "")
    emb_dim = int(manifest.get("embedding_dimension") or dimension)

    checks: list[tuple[str | None, str, str]] = [
        (expected_source_corpus_fingerprint, source_fp, "source_corpus_fingerprint"),
        (expected_document_set_fingerprint, docset_fp, "document_set_fingerprint"),
        (expected_model_id, model_id, "embedding_model_id"),
        (expected_model_revision, model_rev, "embedding_model_revision"),
    ]
    for expected, actual, label in checks:
        if expected is not None and expected != actual:
            return VectorLoadResult(
                status=VectorIndexStatus.DISABLED_STALE_INDEX,
                failure_category=RAG_INDEX_FINGERPRINT_MISMATCH,
                notes=[f"{label} mismatch: expected {expected!r}, got {actual!r}"],
            )
    if expected_dimension is not None and expected_dimension != emb_dim:
        return VectorLoadResult(
            status=VectorIndexStatus.DISABLED_STALE_INDEX,
            failure_category=RAG_INDEX_FINGERPRINT_MISMATCH,
            notes=[
                f"embedding_dimension mismatch: expected {expected_dimension}, got {emb_dim}"
            ],
        )

    artifacts = VectorIndexArtifacts(
        matrix=matrix,
        document_ids=list(document_ids),
        dimension=dimension,
        row_map_fingerprint=row_map_fp,
        source_corpus_fingerprint=source_fp,
        document_set_fingerprint=docset_fp,
        embedding_model_id=model_id,
        embedding_model_revision=model_rev,
        embedding_dimension=emb_dim,
        vector_status=VectorIndexStatus.ENABLED,
    )
    return VectorLoadResult(artifacts=artifacts, status=VectorIndexStatus.ENABLED)


class VectorRetriever:
    """Cosine vector retriever. Degrades to structured failure when unavailable."""

    def __init__(
        self,
        *,
        documents_by_id: Mapping[str, RagDocument],
        provider: EmbeddingProviderProtocol | None = None,
        artifacts: VectorIndexArtifacts | None = None,
        vector_dir: Path | None = None,
        enabled: bool = True,
        expected_source_corpus_fingerprint: str | None = None,
        expected_document_set_fingerprint: str | None = None,
        expected_model_id: str | None = None,
        expected_model_revision: str | None = None,
        expected_dimension: int | None = None,
    ) -> None:
        self._documents_by_id = dict(documents_by_id)
        self._provider = provider
        self._enabled = enabled
        self._status = VectorIndexStatus.DISABLED_BY_CONFIG
        self._failure_category: str | None = None
        self._notes: list[str] = []
        self._artifacts: VectorIndexArtifacts | None = None

        if not enabled:
            self._status = VectorIndexStatus.DISABLED_BY_CONFIG
            self._failure_category = RAG_VECTOR_DISABLED
            self._notes = ["vector retrieval disabled by config"]
            return

        if artifacts is not None:
            self._artifacts = artifacts
            self._status = VectorIndexStatus.ENABLED
            return

        if vector_dir is None:
            self._status = VectorIndexStatus.DISABLED_MISSING_MODEL
            self._failure_category = RAG_VECTOR_MISSING_MODEL
            self._notes = ["no vector artifacts or vector_dir provided"]
            return

        loaded = load_vector_index(
            vector_dir,
            expected_source_corpus_fingerprint=expected_source_corpus_fingerprint,
            expected_document_set_fingerprint=expected_document_set_fingerprint,
            expected_model_id=expected_model_id,
            expected_model_revision=expected_model_revision,
            expected_dimension=expected_dimension,
        )
        self._artifacts = loaded.artifacts
        self._status = loaded.status
        self._failure_category = loaded.failure_category
        self._notes = list(loaded.notes)

    @property
    def status(self) -> VectorIndexStatus:
        return self._status

    @property
    def failure_category(self) -> str | None:
        return self._failure_category

    @property
    def notes(self) -> list[str]:
        return list(self._notes)

    @property
    def artifacts(self) -> VectorIndexArtifacts | None:
        return self._artifacts

    def retrieve(
        self,
        query: RagQuery,
        *,
        top_n: int = 40,
    ) -> Sequence[RagScoredDocument]:
        if self._status is not VectorIndexStatus.ENABLED or self._artifacts is None:
            return []
        if self._provider is None:
            self._status = VectorIndexStatus.DISABLED_PROVIDER
            self._failure_category = RAG_VECTOR_PROVIDER_UNAVAILABLE
            self._notes = ["embedding provider missing for query encoding"]
            return []

        text = query_embedding_text(query)
        if not text:
            return []

        try:
            vectors = list(self._provider.embed_texts([text]))
        except EmbeddingProviderError as exc:
            self._status = (
                VectorIndexStatus.DISABLED_MISSING_MODEL
                if exc.failure_category == RAG_VECTOR_MISSING_MODEL
                else VectorIndexStatus.DISABLED_PROVIDER
                if exc.failure_category == RAG_VECTOR_PROVIDER_UNAVAILABLE
                else VectorIndexStatus.DISABLED_CORRUPT
            )
            self._failure_category = exc.failure_category
            self._notes = [str(exc)]
            return []
        except Exception as exc:  # noqa: BLE001
            self._status = VectorIndexStatus.DISABLED_CORRUPT
            self._failure_category = RAG_VECTOR_CORRUPT
            self._notes = [f"query embedding failed: {exc}"]
            return []

        if not vectors or len(vectors[0]) != self._artifacts.dimension:
            self._status = VectorIndexStatus.DISABLED_CORRUPT
            self._failure_category = RAG_VECTOR_CORRUPT
            self._notes = ["query embedding dimension mismatch"]
            return []

        hits = cosine_search(self._artifacts.matrix, vectors[0], top_n=max(top_n * 3, top_n))
        scored: list[RagScoredDocument] = []
        for row_idx, score in hits:
            doc_id = self._artifacts.document_ids[row_idx]
            document = self._documents_by_id.get(doc_id)
            if document is None:
                continue
            if not document_eligible(document, query):
                continue
            scored.append(
                RagScoredDocument(
                    document=document,
                    scores=RagComponentScores(
                        semantic=float(score),
                        final=float(score),
                        reasons=[f"cosine:{score:.6f}"],
                    ),
                    rank=0,
                )
            )
            if len(scored) >= top_n:
                break

        for rank, item in enumerate(scored, start=1):
            item.rank = rank
        return scored


def provider_for_artifacts(
    artifacts: VectorIndexArtifacts,
    *,
    cache_dir: Path | None = None,
) -> EmbeddingProviderProtocol:
    """Pick a query-time provider matching compiled model metadata."""
    from rimplayer.knowledge.rag.embeddings import default_embedding_cache_dir

    if artifacts.embedding_model_id.startswith("fake/"):
        return FakeEmbeddingProvider(
            dimension=artifacts.embedding_dimension,
            model_id=artifacts.embedding_model_id,
            model_revision=artifacts.embedding_model_revision,
        )
    return OnnxEmbeddingProvider(cache_dir if cache_dir is not None else default_embedding_cache_dir())
