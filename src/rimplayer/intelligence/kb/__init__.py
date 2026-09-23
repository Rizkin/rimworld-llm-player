"""KB helpers for intelligence enrichment (explicit corpus lookup only)."""

from __future__ import annotations

from rimplayer.intelligence.kb.animal_entities import (
    AnimalEntityIndex,
    AnimalEntityRecord,
    default_animal_entity_index,
    load_animal_entity_index,
)

__all__ = [
    "AnimalEntityIndex",
    "AnimalEntityRecord",
    "default_animal_entity_index",
    "load_animal_entity_index",
]
