"""Runtime metadata eligibility for RAG retrieval (version / layer / DLC).

Compile keeps all official DLC documents; every retrieval applies ``active_dlcs``.
Version and layer are hard filters applied before lexical/vector scoring.
"""

from __future__ import annotations

from collections.abc import Sequence

from rimplayer.knowledge.loader import (
    dlc_compatible,
    normalize_dlc_required,
    version_compatible,
)
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.models import RagDocument, RagQuery


def normalize_active_dlcs(active_dlcs: Sequence[str] | None) -> list[str]:
    """Normalize query-time active DLC names (Core stripped, order preserved)."""
    return normalize_dlc_required(list(active_dlcs) if active_dlcs is not None else [])


def is_version_eligible(document: RagDocument, *, version: str) -> bool:
    """True when document versions intersect the target RimWorld version."""
    return version_compatible(list(document.versions), target=version)


def is_layer_eligible(document: RagDocument, *, layer: KnowledgeLayer) -> bool:
    """True when the query layer is listed on the document (empty layers → ineligible)."""
    if not document.layers:
        return False
    return layer in document.layers


def is_dlc_eligible(document: RagDocument, *, active_dlcs: Sequence[str]) -> bool:
    """True when document ``dlc_required`` is a subset of active DLCs (Core already stripped)."""
    required = normalize_dlc_required(list(document.dlc_required))
    active = normalize_active_dlcs(active_dlcs)
    return dlc_compatible(required, active)


def is_metadata_eligible(document: RagDocument, query: RagQuery) -> bool:
    """Hard eligibility: version + layer + active-DLC before any scoring."""
    if not is_version_eligible(document, version=query.version):
        return False
    if not is_layer_eligible(document, layer=query.layer):
        return False
    if not is_dlc_eligible(document, active_dlcs=query.active_dlcs):
        return False
    return True


def filter_eligible(
    documents: Sequence[RagDocument],
    query: RagQuery,
) -> list[RagDocument]:
    """Return eligible documents in input order (deterministic)."""
    return [doc for doc in documents if is_metadata_eligible(doc, query)]
