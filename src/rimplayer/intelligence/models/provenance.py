"""Compatibility shim — prefer models.common.

Kept so any stray imports of models.provenance keep working during WAVE 1 merge.
"""

from __future__ import annotations

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    IntelligenceModel,
    IntelModel,
    ProvenanceKind,
    ProvenanceMap,
)

# Re-export order kept stable for Agent E imports.

# Historical Agent E name: FieldProvenance was the map class; now ProvenanceMap.
# Callers that did FieldProvenance() as a map should use ProvenanceMap.

__all__ = [
    "FieldProvenance",
    "IntelModel",
    "IntelligenceModel",
    "ProvenanceKind",
    "ProvenanceMap",
]
