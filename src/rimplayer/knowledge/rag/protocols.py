"""Typed protocols for lexical and vector RAG backends (implemented in Phase 1)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from rimplayer.knowledge.rag.models import RagQuery, RagScoredDocument


@runtime_checkable
class LexicalRetrieverProtocol(Protocol):
    """Deterministic lexical/BM25 (+ existing index) retrieval backend."""

    def retrieve(
        self,
        query: RagQuery,
        *,
        top_n: int = 40,
    ) -> Sequence[RagScoredDocument]:
        """Return lexical-scored candidates (metadata eligibility applied by implementer)."""
        ...


@runtime_checkable
class VectorRetrieverProtocol(Protocol):
    """Optional local ONNX vector retrieval; must degrade cleanly when unavailable."""

    def retrieve(
        self,
        query: RagQuery,
        *,
        top_n: int = 40,
    ) -> Sequence[RagScoredDocument]:
        """Return semantic-scored candidates; empty/structured failure → lexical fallback."""
        ...


@runtime_checkable
class EmbeddingProviderProtocol(Protocol):
    """Lazy local embedding provider (import ONNX only inside implementers)."""

    @property
    def model_id(self) -> str:
        ...

    @property
    def model_revision(self) -> str:
        ...

    @property
    def dimension(self) -> int:
        ...

    def embed_texts(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed texts to float vectors; never performs runtime network I/O."""
        ...
