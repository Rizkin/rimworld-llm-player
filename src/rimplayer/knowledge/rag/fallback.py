"""Lexical fallback hook for unavailable/corrupt vector retrieval (Hybrid wiring)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from rimplayer.knowledge.rag.models import (
    RagQuery,
    RagScoredDocument,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.protocols import VectorRetrieverProtocol
from rimplayer.knowledge.rag.vector import (
    RAG_VECTOR_DISABLED,
    VectorRetriever,
)


@dataclass(slots=True)
class VectorLaneOutcome:
    """Observable vector-lane result for HybridRetriever (lexical fallback signal)."""

    documents: list[RagScoredDocument] = field(default_factory=list)
    vector_status: VectorIndexStatus = VectorIndexStatus.DISABLED_BY_CONFIG
    failure_category: str | None = None
    use_lexical_fallback: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def vector_ok(self) -> bool:
        return (
            self.vector_status is VectorIndexStatus.ENABLED
            and not self.use_lexical_fallback
            and bool(self.documents)
        )


def run_vector_lane(
    retriever: VectorRetrieverProtocol,
    query: RagQuery,
    *,
    top_n: int = 40,
) -> VectorLaneOutcome:
    """
    Execute vector retrieval and emit a structured fallback signal.

    Does not invoke lexical BM25 — Hybrid owns fusion. This only reports whether
    the vector lane should be abandoned in favour of lexical-only ranking.
    """
    documents = list(retriever.retrieve(query, top_n=top_n))

    status = VectorIndexStatus.ENABLED
    failure_category: str | None = None
    notes: list[str] = []

    if isinstance(retriever, VectorRetriever):
        status = retriever.status
        failure_category = retriever.failure_category
        notes = list(retriever.notes)
    elif not documents:
        # Protocol-only fake: empty results still allow lexical fallback.
        status = VectorIndexStatus.DISABLED_BY_CONFIG
        failure_category = RAG_VECTOR_DISABLED
        notes = ["vector lane returned no candidates"]

    use_fallback = status is not VectorIndexStatus.ENABLED or not documents
    if status is VectorIndexStatus.ENABLED and documents:
        use_fallback = False

    return VectorLaneOutcome(
        documents=documents,
        vector_status=status,
        failure_category=failure_category if use_fallback else None,
        use_lexical_fallback=use_fallback,
        notes=notes,
    )


def lexical_fallback_required(outcome: VectorLaneOutcome) -> bool:
    """Predicate Hybrid can call without importing VectorRetriever internals."""
    return outcome.use_lexical_fallback


def empty_vector_outcome(
    *,
    status: VectorIndexStatus = VectorIndexStatus.DISABLED_BY_CONFIG,
    failure_category: str | None = RAG_VECTOR_DISABLED,
    notes: Sequence[str] | None = None,
) -> VectorLaneOutcome:
    """Stub outcome when vector retrieval is skipped entirely."""
    return VectorLaneOutcome(
        documents=[],
        vector_status=status,
        failure_category=failure_category,
        use_lexical_fallback=True,
        notes=list(notes or ()),
    )
