"""Effective RAG mode: global ceiling vs per-layer setting."""

from __future__ import annotations

from rimplayer.config import RagMode
from rimplayer.knowledge.models import KnowledgeLayer

_RANK: dict[RagMode, int] = {
    RagMode.OFF: 0,
    RagMode.SHADOW: 1,
    RagMode.ACTIVE: 2,
}


def effective_rag_mode(ceiling: RagMode, layer_mode: RagMode) -> RagMode:
    """Return the more restrictive of global ceiling and per-layer mode."""
    if _RANK[layer_mode] <= _RANK[ceiling]:
        return layer_mode
    return ceiling


def layer_rag_mode(settings: object, layer: KnowledgeLayer) -> RagMode:
    """Resolve effective mode for a planner layer (Reflex has no RAG)."""
    ceiling_raw = getattr(settings, "rag_mode", RagMode.SHADOW)
    ceiling = ceiling_raw if isinstance(ceiling_raw, RagMode) else RagMode(str(ceiling_raw))
    if layer is KnowledgeLayer.GRAND:
        raw = getattr(settings, "rag_grand", RagMode.SHADOW)
    elif layer is KnowledgeLayer.COMMANDER:
        raw = getattr(settings, "rag_commander", RagMode.SHADOW)
    elif layer is KnowledgeLayer.NEEDLE:
        raw = getattr(settings, "rag_needle", RagMode.OFF)
    else:
        return RagMode.OFF
    layer_mode = raw if isinstance(raw, RagMode) else RagMode(str(raw))
    return effective_rag_mode(ceiling, layer_mode)


__all__ = ["effective_rag_mode", "layer_rag_mode"]
