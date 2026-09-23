"""RagService facade: load compiled assets once, retrieve, pack context.

Beside ``KnowledgeService``. Never fetches at runtime. Vector → lexical → empty
degradation without blocking planners. Fingerprint mismatches disable the
vector lane (``DISABLED_STALE_INDEX`` + ``RAG_INDEX_FINGERPRINT_MISMATCH``);
lexical continues only when its compiled assets still match.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.context import RagContextPacker, RagPackedContext, default_budget_for_layer
from rimplayer.knowledge.rag.hybrid import (
    RAG_DEADLINE_EXCEEDED,
    HybridFusionConfig,
    HybridRetrieveOptions,
    HybridRetriever,
    clamp_layer_top_k,
)
from rimplayer.knowledge.rag.lexical import LexicalRetriever
from rimplayer.knowledge.rag.models import (
    FusionMethod,
    RagCompileManifest,
    RagDocument,
    RagQuery,
    RagRetrievalDiagnostics,
    RagRetrievalResult,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.protocols import LexicalRetrieverProtocol, VectorRetrieverProtocol
from rimplayer.knowledge.rag.vector import (
    RAG_INDEX_FINGERPRINT_MISMATCH,
    VectorRetriever,
    load_vector_index,
    provider_for_artifacts,
)

FailureReporter = Callable[[str, BaseException, dict[str, Any]], None]


@dataclass(slots=True)
class RagServiceStatus:
    loaded: bool = False
    mode: str = "shadow"
    document_count: int = 0
    vector_status: VectorIndexStatus = VectorIndexStatus.DISABLED_BY_CONFIG
    source_corpus_fingerprint: str | None = None
    document_set_fingerprint: str | None = None
    lexical_ok: bool = False
    load_error: str | None = None
    notes: list[str] = field(default_factory=list)


def default_rag_runtime_dir(settings: Any | None = None) -> Path:
    if settings is not None:
        override = getattr(settings, "rag_runtime_dir", None)
        if override is not None:
            return Path(override).expanduser().resolve()
    return Path("runtime/knowledge/rag").expanduser().resolve()


def load_rag_documents(runtime_dir: Path) -> list[RagDocument]:
    path = runtime_dir / "documents.jsonl"
    if not path.is_file():
        return []
    docs: list[RagDocument] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            docs.append(RagDocument.model_validate(json.loads(line)))
        except Exception:  # noqa: BLE001 — skip corrupt rows
            continue
    return docs


def load_rag_manifest(runtime_dir: Path) -> RagCompileManifest | None:
    path = runtime_dir / "manifest.json"
    if not path.is_file():
        return None
    try:
        return RagCompileManifest.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        return None


def _deadline_for_layer(settings: Any | None, layer: KnowledgeLayer) -> int:
    defaults = {
        KnowledgeLayer.GRAND: 250,
        KnowledgeLayer.COMMANDER: 200,
        KnowledgeLayer.NEEDLE: 100,
    }
    if settings is None:
        return defaults.get(layer, 200)
    mapping = {
        KnowledgeLayer.GRAND: "rag_deadline_grand_ms",
        KnowledgeLayer.COMMANDER: "rag_deadline_commander_ms",
        KnowledgeLayer.NEEDLE: "rag_deadline_needle_ms",
    }
    attr = mapping.get(layer)
    if attr is None:
        return 200
    return int(getattr(settings, attr, defaults.get(layer, 200)) or defaults.get(layer, 200))


def _top_k_for_layer(settings: Any | None, layer: KnowledgeLayer) -> int:
    defaults = {
        KnowledgeLayer.GRAND: 12,
        KnowledgeLayer.COMMANDER: 8,
        KnowledgeLayer.NEEDLE: 3,
    }
    if settings is None:
        return clamp_layer_top_k(layer, defaults.get(layer, 8))
    mapping = {
        KnowledgeLayer.GRAND: "rag_grand_top_k",
        KnowledgeLayer.COMMANDER: "rag_commander_top_k",
        KnowledgeLayer.NEEDLE: "rag_needle_top_k",
    }
    attr = mapping.get(layer, "rag_commander_top_k")
    raw = int(getattr(settings, attr, defaults.get(layer, 8)) or defaults.get(layer, 8))
    return clamp_layer_top_k(layer, raw)


def _budget_for_layer(settings: Any | None, layer: KnowledgeLayer) -> int:
    if settings is None:
        return default_budget_for_layer(layer)
    mapping = {
        KnowledgeLayer.GRAND: "rag_grand_context_chars",
        KnowledgeLayer.COMMANDER: "rag_commander_context_chars",
        KnowledgeLayer.NEEDLE: "rag_needle_context_chars",
    }
    attr = mapping.get(layer)
    configured = int(getattr(settings, attr, 0) or 0) if attr else 0
    return default_budget_for_layer(layer, configured=configured or None)


def _mode_str(settings: Any | None) -> str:
    if settings is None:
        return "shadow"
    mode = getattr(settings, "rag_mode", "shadow")
    return str(getattr(mode, "value", mode))


def _fusion_config_from_settings(settings: Any | None) -> HybridFusionConfig:
    if settings is None:
        return HybridFusionConfig()
    method_raw = getattr(settings, "rag_fusion_method", None)
    method = FusionMethod.WEIGHTED
    if method_raw is not None:
        try:
            method = FusionMethod(str(getattr(method_raw, "value", method_raw)))
        except ValueError:
            method = FusionMethod.WEIGHTED
    return HybridFusionConfig(
        lexical_weight=float(getattr(settings, "rag_fusion_lexical_weight", 0.55)),
        semantic_weight=float(getattr(settings, "rag_fusion_semantic_weight", 0.45)),
        metadata_bonus=float(getattr(settings, "rag_fusion_metadata_bonus", 0.1)),
        confidence_bonus_scale=float(
            getattr(settings, "rag_fusion_confidence_bonus_scale", 0.1)
        ),
        recency_penalty=float(getattr(settings, "rag_recency_penalty", 0.05)),
        fusion_method=method,
        lexical_top_n=int(getattr(settings, "rag_lexical_top_n", 40) or 40),
        vector_top_n=int(getattr(settings, "rag_vector_top_n", 40) or 40),
    )


class RagService:
    """Load compiled RAG assets once; hybrid retrieve + pack under hard deadlines."""

    def __init__(
        self,
        settings: Any | None = None,
        *,
        runtime_dir: Path | None = None,
        lexical: LexicalRetrieverProtocol | None = None,
        vector: VectorRetrieverProtocol | None = None,
        packer: RagContextPacker | None = None,
        hybrid: HybridRetriever | None = None,
        expected_source_corpus_fingerprint: str | None = None,
        expected_document_set_fingerprint: str | None = None,
        expected_vector_row_map_fingerprint: str | None = None,
        expected_embedding_model_id: str | None = None,
        expected_embedding_model_revision: str | None = None,
        expected_embedding_dimension: int | None = None,
        auto_load: bool = False,
        on_failure: FailureReporter | None = None,
    ) -> None:
        self._settings = settings
        self._runtime_dir = (
            runtime_dir.expanduser().resolve()
            if runtime_dir is not None
            else default_rag_runtime_dir(settings)
        )
        self._lexical_injected = lexical
        self._vector_injected = vector
        self._hybrid_injected = hybrid
        self._packer = packer or RagContextPacker()
        self._on_failure = on_failure

        self._expected_source_fp = expected_source_corpus_fingerprint
        self._expected_docset_fp = expected_document_set_fingerprint
        self._expected_row_map_fp = expected_vector_row_map_fingerprint
        self._expected_model_id = expected_embedding_model_id
        self._expected_model_rev = expected_embedding_model_revision
        self._expected_dim = expected_embedding_dimension

        self._loaded = False
        self._load_error: str | None = None
        self._documents: list[RagDocument] = []
        self._documents_by_id: dict[str, RagDocument] = {}
        self._manifest: RagCompileManifest | None = None
        self._lexical: LexicalRetrieverProtocol | None = lexical
        self._vector: VectorRetrieverProtocol | None = vector
        self._hybrid: HybridRetriever | None = hybrid
        self._vector_status = VectorIndexStatus.DISABLED_BY_CONFIG
        self._lexical_ok = False
        self._notes: list[str] = []

        if auto_load:
            self.reload()

    @property
    def documents(self) -> list[RagDocument]:
        return list(self._documents)

    @property
    def manifest(self) -> RagCompileManifest | None:
        return self._manifest

    @property
    def vector_status(self) -> VectorIndexStatus:
        return self._vector_status

    def set_failure_reporter(self, reporter: FailureReporter | None) -> None:
        self._on_failure = reporter

    def _report(
        self,
        category: str,
        exc: BaseException,
        *,
        correlation: dict[str, Any] | None = None,
    ) -> None:
        if self._on_failure is None:
            return
        try:
            self._on_failure(category, exc, correlation or {})
        except Exception:  # noqa: BLE001
            pass

    def _resolve_expected_fingerprints(self, manifest: RagCompileManifest) -> None:
        """Fill expected* from settings pins / manifest when caller left them unset."""
        settings = self._settings
        if self._expected_source_fp is None:
            self._expected_source_fp = manifest.source_corpus_fingerprint
        if self._expected_docset_fp is None:
            self._expected_docset_fp = manifest.document_set_fingerprint
        if self._expected_row_map_fp is None:
            self._expected_row_map_fp = manifest.vector_row_map_fingerprint
        if self._expected_model_id is None and settings is not None:
            mid = str(getattr(settings, "rag_embedding_model_id", "") or "")
            self._expected_model_id = mid or manifest.embedding_model_id
        elif self._expected_model_id is None:
            self._expected_model_id = manifest.embedding_model_id
        if self._expected_model_rev is None and settings is not None:
            mrev = str(getattr(settings, "rag_embedding_model_revision", "") or "")
            self._expected_model_rev = mrev or manifest.embedding_model_revision
        elif self._expected_model_rev is None:
            self._expected_model_rev = manifest.embedding_model_revision
        if self._expected_dim is None and settings is not None:
            dim = int(getattr(settings, "rag_embedding_dimension", 0) or 0)
            self._expected_dim = dim or manifest.embedding_dimension
        elif self._expected_dim is None:
            self._expected_dim = manifest.embedding_dimension

    def _verify_lexical_assets(self, manifest: RagCompileManifest) -> bool:
        """Lexical continues only when source + document-set fingerprints match."""
        if (
            self._expected_source_fp is not None
            and manifest.source_corpus_fingerprint != self._expected_source_fp
        ):
            self._notes.append("source_corpus_fingerprint mismatch")
            return False
        if (
            self._expected_docset_fp is not None
            and manifest.document_set_fingerprint != self._expected_docset_fp
        ):
            self._notes.append("document_set_fingerprint mismatch")
            return False
        return True

    def _wire_vector(self, manifest: RagCompileManifest) -> None:
        settings = self._settings
        vector_enabled = True if settings is None else bool(getattr(settings, "rag_vector_enabled", True))
        if self._vector_injected is not None:
            self._vector = self._vector_injected
            status = getattr(self._vector_injected, "status", None)
            self._vector_status = (
                status if isinstance(status, VectorIndexStatus) else VectorIndexStatus.ENABLED
            )
            return

        if not vector_enabled:
            self._vector = None
            self._vector_status = VectorIndexStatus.DISABLED_BY_CONFIG
            self._notes.append("vector disabled by config")
            return

        vector_dir = self._runtime_dir / "vector"
        loaded = load_vector_index(
            vector_dir,
            expected_source_corpus_fingerprint=self._expected_source_fp,
            expected_document_set_fingerprint=self._expected_docset_fp,
            expected_model_id=self._expected_model_id,
            expected_model_revision=self._expected_model_rev,
            expected_dimension=self._expected_dim,
        )

        # Extra row-map check against expected when provided separately.
        if (
            loaded.ok
            and loaded.artifacts is not None
            and self._expected_row_map_fp
            and loaded.artifacts.row_map_fingerprint != self._expected_row_map_fp
        ):
            loaded.status = VectorIndexStatus.DISABLED_STALE_INDEX
            loaded.failure_category = RAG_INDEX_FINGERPRINT_MISMATCH
            loaded.notes = list(loaded.notes) + ["vector_row_map_fingerprint mismatch vs expected"]
            loaded.artifacts = None

        if not loaded.ok or loaded.artifacts is None:
            self._vector = None
            self._vector_status = loaded.status
            self._notes.extend(loaded.notes)
            if loaded.failure_category == RAG_INDEX_FINGERPRINT_MISMATCH:
                self._vector_status = VectorIndexStatus.DISABLED_STALE_INDEX
                self._report(
                    RAG_INDEX_FINGERPRINT_MISMATCH,
                    RuntimeError("; ".join(loaded.notes) or "fingerprint mismatch"),
                    correlation={
                        "vector_status": self._vector_status.value,
                        "source_corpus_fingerprint": manifest.source_corpus_fingerprint,
                        "document_set_fingerprint": manifest.document_set_fingerprint,
                    },
                )
            return

        provider = provider_for_artifacts(loaded.artifacts)
        self._vector = VectorRetriever(
            documents_by_id=self._documents_by_id,
            provider=provider,
            artifacts=loaded.artifacts,
            enabled=True,
        )
        self._vector_status = VectorIndexStatus.ENABLED

    def reload(self) -> None:
        """Explicit reload only — never on every game tick."""
        self._load_error = None
        self._notes = []
        self._loaded = False
        self._lexical_ok = False
        self._vector_status = VectorIndexStatus.DISABLED_BY_CONFIG
        try:
            manifest = load_rag_manifest(self._runtime_dir)
            documents = load_rag_documents(self._runtime_dir)
            if manifest is None:
                self._load_error = "manifest.json missing or invalid"
                self._documents = []
                self._documents_by_id = {}
                self._manifest = None
                self._lexical = self._lexical_injected
                self._vector = self._vector_injected
                self._hybrid = self._hybrid_injected
                self._report("RAG_LOAD_FAILED", RuntimeError(self._load_error))
                return

            self._manifest = manifest
            self._resolve_expected_fingerprints(manifest)
            lexical_ok = self._verify_lexical_assets(manifest)
            if not lexical_ok:
                self._load_error = "lexical fingerprint mismatch"
                self._documents = []
                self._documents_by_id = {}
                self._lexical = None
                self._vector = None
                self._hybrid = None
                self._vector_status = VectorIndexStatus.DISABLED_STALE_INDEX
                self._report(
                    RAG_INDEX_FINGERPRINT_MISMATCH,
                    RuntimeError(self._load_error),
                    correlation={
                        "source_corpus_fingerprint": manifest.source_corpus_fingerprint,
                        "document_set_fingerprint": manifest.document_set_fingerprint,
                        "notes": list(self._notes),
                    },
                )
                return

            self._documents = documents
            self._documents_by_id = {d.document_id: d for d in documents}
            self._lexical_ok = True

            if self._lexical_injected is not None:
                self._lexical = self._lexical_injected
            else:
                self._lexical = LexicalRetriever(documents)

            self._wire_vector(manifest)

            if self._hybrid_injected is not None:
                self._hybrid = self._hybrid_injected
            else:
                cfg = _fusion_config_from_settings(self._settings)
                if manifest.fusion_method_default is not None:
                    cfg.fusion_method = manifest.fusion_method_default
                self._hybrid = HybridRetriever(
                    self._lexical,
                    self._vector,
                    config=cfg,
                    documents_by_id=self._documents_by_id,
                )
            self._loaded = True
        except Exception as exc:  # noqa: BLE001
            self._loaded = False
            self._load_error = f"{type(exc).__name__}: {exc}"
            self._documents = []
            self._documents_by_id = {}
            self._manifest = None
            self._lexical = None
            self._vector = None
            self._hybrid = None
            self._report("RAG_LOAD_FAILED", exc)

    def _ensure_loaded(self) -> None:
        if not self._loaded and self._load_error is None:
            self.reload()

    def retrieve(
        self,
        query: RagQuery,
        *,
        top_k: int | None = None,
        recently_supplied_ids: Sequence[str] | None = None,
        deadline_ms: int | None = None,
    ) -> RagRetrievalResult:
        """Hybrid retrieve under the layer deadline. Failures yield empty documents."""
        mode = _mode_str(self._settings)
        if mode == "off":
            return RagRetrievalResult(
                query=query,
                documents=[],
                diagnostics=RagRetrievalDiagnostics(
                    mode="off",
                    layer=query.layer,
                    vector_status=VectorIndexStatus.DISABLED_BY_CONFIG,
                    notes=["rag_mode=off"],
                ),
                retrieval_id=str(uuid.uuid4()),
            )

        self._ensure_loaded()
        started = time.perf_counter()
        deadline = (
            deadline_ms
            if deadline_ms is not None
            else _deadline_for_layer(self._settings, query.layer)
        )
        k = top_k if top_k is not None else _top_k_for_layer(self._settings, query.layer)

        if not self._loaded or self._hybrid is None or not self._lexical_ok:
            return RagRetrievalResult(
                query=query,
                documents=[],
                diagnostics=RagRetrievalDiagnostics(
                    mode=mode,
                    layer=query.layer,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    deadline_ms=deadline,
                    vector_status=self._vector_status,
                    source_corpus_fingerprint=(
                        self._manifest.source_corpus_fingerprint if self._manifest else None
                    ),
                    document_set_fingerprint=(
                        self._manifest.document_set_fingerprint if self._manifest else None
                    ),
                    failure_category=(
                        RAG_INDEX_FINGERPRINT_MISMATCH
                        if self._vector_status is VectorIndexStatus.DISABLED_STALE_INDEX
                        else "RAG_LOAD_FAILED"
                    ),
                    notes=list(self._notes) + ([self._load_error] if self._load_error else []),
                ),
                retrieval_id=str(uuid.uuid4()),
            )

        # Re-verify fingerprints before each retrieval (plan requirement).
        if self._manifest is not None and not self._verify_lexical_assets(self._manifest):
            self._lexical_ok = False
            self._vector_status = VectorIndexStatus.DISABLED_STALE_INDEX
            self._report(
                RAG_INDEX_FINGERPRINT_MISMATCH,
                RuntimeError("fingerprint mismatch at retrieve"),
                correlation={"layer": query.layer.value},
            )
            return RagRetrievalResult(
                query=query,
                documents=[],
                diagnostics=RagRetrievalDiagnostics(
                    mode=mode,
                    layer=query.layer,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    deadline_ms=deadline,
                    vector_status=self._vector_status,
                    failure_category=RAG_INDEX_FINGERPRINT_MISMATCH,
                    notes=list(self._notes),
                ),
                retrieval_id=str(uuid.uuid4()),
            )

        opts = HybridRetrieveOptions(
            top_k=k,
            deadline_ms=deadline,
            recently_supplied_ids=list(recently_supplied_ids or ()),
            mode=mode,
            skip_vector=self._vector is None
            or self._vector_status is not VectorIndexStatus.ENABLED,
        )
        try:
            result = self._hybrid.retrieve(query, options=opts)
        except Exception as exc:  # noqa: BLE001
            self._report(
                "RAG_RETRIEVAL_FAILED",
                exc,
                correlation={"layer": query.layer.value},
            )
            return RagRetrievalResult(
                query=query,
                documents=[],
                diagnostics=RagRetrievalDiagnostics(
                    mode=mode,
                    layer=query.layer,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    deadline_ms=deadline,
                    deadline_exceeded=False,
                    vector_status=self._vector_status,
                    failure_category="RAG_RETRIEVAL_FAILED",
                    notes=[f"{type(exc).__name__}: {exc}"],
                ),
                retrieval_id=str(uuid.uuid4()),
            )

        # Stamp fingerprints onto diagnostics.
        diag = result.diagnostics.model_copy(
            update={
                "source_corpus_fingerprint": (
                    self._manifest.source_corpus_fingerprint if self._manifest else None
                ),
                "document_set_fingerprint": (
                    self._manifest.document_set_fingerprint if self._manifest else None
                ),
                "vector_status": (
                    result.diagnostics.vector_status
                    if result.diagnostics.vector_status is not VectorIndexStatus.DISABLED_BY_CONFIG
                    else self._vector_status
                ),
            }
        )
        if diag.deadline_exceeded and diag.failure_category is None:
            diag = diag.model_copy(update={"failure_category": RAG_DEADLINE_EXCEEDED})
            self._report(
                RAG_DEADLINE_EXCEEDED,
                TimeoutError(f"rag deadline {deadline}ms exceeded"),
                correlation={"layer": query.layer.value, "latency_ms": diag.latency_ms},
            )

        return RagRetrievalResult(
            query=query,
            documents=list(result.documents),
            diagnostics=diag,
            retrieval_id=result.retrieval_id or str(uuid.uuid4()),
        )

    def build_context(
        self,
        result: RagRetrievalResult,
        *,
        max_chars: int | None = None,
    ) -> RagPackedContext:
        """Pack retrieval into the untrusted reference wrapper. Failures → empty."""
        layer = result.query.layer
        budget = max_chars if max_chars is not None else _budget_for_layer(self._settings, layer)
        try:
            return self._packer.pack(result.documents, layer=layer, max_chars=budget)
        except Exception as exc:  # noqa: BLE001
            self._report(
                "RAG_CONTEXT_BUILD_FAILED",
                exc,
                correlation={"layer": layer.value, "retrieval_id": result.retrieval_id},
            )
            return RagPackedContext(text="", chars=0, truncated=True)

    def status(self) -> RagServiceStatus:
        return RagServiceStatus(
            loaded=self._loaded,
            mode=_mode_str(self._settings),
            document_count=len(self._documents),
            vector_status=self._vector_status,
            source_corpus_fingerprint=(
                self._manifest.source_corpus_fingerprint if self._manifest else None
            ),
            document_set_fingerprint=(
                self._manifest.document_set_fingerprint if self._manifest else None
            ),
            lexical_ok=self._lexical_ok,
            load_error=self._load_error,
            notes=list(self._notes),
        )


__all__ = [
    "RagService",
    "RagServiceStatus",
    "default_rag_runtime_dir",
    "load_rag_documents",
    "load_rag_manifest",
]
