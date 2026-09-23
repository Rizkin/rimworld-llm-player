"""Shared Pydantic contracts for hybrid strategy RAG (Phase 0 surface)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeEvidenceType, KnowledgeLayer


class VectorIndexStatus(StrEnum):
    """Runtime/compile status of the optional vector index."""

    ENABLED = "ENABLED"
    DISABLED_BY_CONFIG = "DISABLED_BY_CONFIG"
    DISABLED_MISSING_MODEL = "DISABLED_MISSING_MODEL"
    DISABLED_PROVIDER = "DISABLED_PROVIDER"
    DISABLED_STALE_INDEX = "DISABLED_STALE_INDEX"
    DISABLED_CORRUPT = "DISABLED_CORRUPT"
    DISABLED_NOT_JUSTIFIED = "DISABLED_NOT_JUSTIFIED"


class FusionMethod(StrEnum):
    WEIGHTED = "weighted"
    RRF = "rrf"


class SemanticRagDecision(StrEnum):
    """Compile/eval gate outcome for enabling semantic retrieval."""

    PENDING = "PENDING"
    ENABLED = "ENABLED"
    SEMANTIC_RAG_NOT_JUSTIFIED = "SEMANTIC_RAG_NOT_JUSTIFIED"


class RagDocument(BaseModel):
    """Canonical retrieval unit compiled from a knowledge card (no raw HTML/URLs)."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    source_record_id: str | None = None
    title: str
    knowledge_type: KnowledgeClass
    text: str
    topics: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    layers: list[KnowledgeLayer] = Field(default_factory=list)
    versions: list[str] = Field(default_factory=list)
    dlc_required: list[str] = Field(default_factory=list)
    biomes: list[str] = Field(default_factory=list)
    colony_phases: list[str] = Field(default_factory=list)
    storytellers: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    evidence_type: KnowledgeEvidenceType | None = None
    source_ids: list[str] = Field(default_factory=list)
    contested: bool = False
    version_sensitive: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class RagQuery(BaseModel):
    """Deterministic colony-state query produced by ``RagQueryBuilder`` (Phase 1 Agent E)."""

    model_config = ConfigDict(extra="forbid")

    topics: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    semantic_query: str = ""
    layer: KnowledgeLayer
    phase: str | None = None
    biome: str | None = None
    storyteller: str | None = None
    active_dlcs: list[str] = Field(
        default_factory=lambda: ["Royalty", "Ideology", "Biotech", "Anomaly"]
    )
    version: str = "1.5"
    urgency: str | None = None
    current_objective: str | None = None
    current_blockers: list[str] = Field(default_factory=list)
    recent_failures: list[str] = Field(default_factory=list)
    needle_candidate_names: list[str] = Field(default_factory=list)


class RagComponentScores(BaseModel):
    """Observable per-lane scores kept separate through fusion (IDs/scores only in telemetry)."""

    model_config = ConfigDict(extra="forbid")

    lexical: float = 0.0
    semantic: float = 0.0
    metadata: float = 0.0
    confidence: float = 0.0
    layer: float = 0.0
    phase: float = 0.0
    recency_penalty: float = 0.0
    final: float = 0.0
    matched_terms: list[str] = Field(default_factory=list)
    matched_fields: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class RagScoredDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document: RagDocument
    scores: RagComponentScores
    rank: int = 0


class RagRetrievalDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "shadow"
    layer: KnowledgeLayer | None = None
    lexical_candidate_count: int = 0
    vector_candidate_count: int = 0
    selected_count: int = 0
    latency_ms: float | None = None
    deadline_ms: int | None = None
    deadline_exceeded: bool = False
    vector_status: VectorIndexStatus = VectorIndexStatus.DISABLED_BY_CONFIG
    source_corpus_fingerprint: str | None = None
    document_set_fingerprint: str | None = None
    failure_category: str | None = None
    notes: list[str] = Field(default_factory=list)


class RagRetrievalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: RagQuery
    documents: list[RagScoredDocument] = Field(default_factory=list)
    diagnostics: RagRetrievalDiagnostics = Field(default_factory=RagRetrievalDiagnostics)
    retrieval_id: str | None = None


class RagCompileExclusion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    reason: str
    detail: str = ""


class RagCompileManifest(BaseModel):
    """Compile-time manifest; ``content_hash`` excludes ``generated_at``."""

    model_config = ConfigDict(extra="forbid")

    target_version: str = "1.5"
    dlcs: list[str] = Field(
        default_factory=lambda: ["Core", "Royalty", "Ideology", "Biotech", "Anomaly"]
    )
    document_count: int = 0
    source_corpus_fingerprint: str
    document_set_fingerprint: str
    lexical_index_fingerprint: str | None = None
    vector_row_map_fingerprint: str | None = None
    embedding_model_id: str | None = None
    embedding_model_revision: str | None = None
    embedding_dimension: int | None = None
    vector_status: VectorIndexStatus = VectorIndexStatus.DISABLED_BY_CONFIG
    fusion_method_default: FusionMethod = FusionMethod.WEIGHTED
    semantic_decision: SemanticRagDecision | None = None
    exclusions: list[RagCompileExclusion] = Field(default_factory=list)
    content_hash: str
    generated_at: str | None = None
