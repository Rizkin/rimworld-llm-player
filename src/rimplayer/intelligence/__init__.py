"""Read-only colony intelligence package.

WAVE 1 collectors/models across domains. P50-01 adds WorldObservation,
IntelligenceRuntime, adapters, and schema-v2 store. Never call RIMAPI
mutation endpoints, never import ActionExecutor for writes, never emit
ActionIntent. Unknown fields stay UNKNOWN/null — never invent healthy defaults.
"""

from __future__ import annotations

from rimplayer.intelligence.adapters import commander_brief_for, grand_brief_for
from rimplayer.intelligence.collectors.world import WorldRawInputs, collect_world_dossier
from rimplayer.intelligence.collectors.world_observation import WorldCollector
from rimplayer.intelligence.models.common import FieldProvenance, ProvenanceKind
from rimplayer.intelligence.models.world import (
    FactionDossier,
    GameContext,
    QuestDossier,
    QuestEvaluation,
    WorldDossier,
)
from rimplayer.intelligence.models.world_observation import WorldObservation
from rimplayer.intelligence.runtime import IntelligenceRuntime

__all__ = [
    "FactionDossier",
    "FieldProvenance",
    "GameContext",
    "IntelligenceRuntime",
    "ProvenanceKind",
    "QuestDossier",
    "QuestEvaluation",
    "WorldCollector",
    "WorldDossier",
    "WorldObservation",
    "WorldRawInputs",
    "collect_world_dossier",
    "commander_brief_for",
    "grand_brief_for",
]
