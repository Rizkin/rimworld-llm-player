"""Read-only colony intelligence package.

WAVE 1 collectors/models across domains. Never call RIMAPI mutation endpoints,
never import ActionExecutor for writes, never emit ActionIntent. Unknown fields
stay UNKNOWN/null — never invent healthy defaults.

Prefer subdomain imports (`rimplayer.intelligence.collectors.world`, etc.)
when package-root exports are mid-merge across parallel agents.
"""

from __future__ import annotations

from rimplayer.intelligence.collectors.world import WorldRawInputs, collect_world_dossier
from rimplayer.intelligence.models.common import FieldProvenance, ProvenanceKind
from rimplayer.intelligence.models.world import (
    FactionDossier,
    GameContext,
    QuestDossier,
    QuestEvaluation,
    WorldDossier,
)

__all__ = [
    "FactionDossier",
    "FieldProvenance",
    "GameContext",
    "ProvenanceKind",
    "QuestDossier",
    "QuestEvaluation",
    "WorldDossier",
    "WorldRawInputs",
    "collect_world_dossier",
]
