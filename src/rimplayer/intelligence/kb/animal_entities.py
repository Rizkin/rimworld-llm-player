"""Explicit animal entity KB lookup for wildlife enrichment (FACT only).

Loads ``research/rimworld_kb/entities/animals.jsonl``. Does not invent DefNames,
danger ratings, or taming chances absent from the corpus.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class AnimalEntityRecord:
    entity_id: str
    name: str
    canonical_name: str
    category: str | None
    functions: tuple[str, ...] = ()
    # STRATEGY-tagged catalog fields — never promote into FACT hunt safety.
    early_game_value: str | None = None
    mid_game_value: str | None = None
    late_game_value: str | None = None
    ai_importance: str | None = None
    aliases: tuple[str, ...] = ()


@dataclass
class AnimalEntityIndex:
    by_name: dict[str, AnimalEntityRecord] = field(default_factory=dict)

    def lookup(self, species: str | None) -> AnimalEntityRecord | None:
        if not species:
            return None
        key = species.strip().casefold()
        if not key:
            return None
        hit = self.by_name.get(key)
        if hit is not None:
            return hit
        # Strip common DefName prefixes if present (e.g. Animal_Hare) without inventing.
        for prefix in ("animal_", "pawn_"):
            if key.startswith(prefix):
                return self.by_name.get(key[len(prefix) :])
        return None


def _parse_row(row: dict[str, Any]) -> AnimalEntityRecord | None:
    name = str(row.get("name") or row.get("canonical_name") or "").strip()
    if not name:
        return None
    entity_id = str(row.get("id") or "").strip() or f"ANIMAL:{name}"
    functions_raw = row.get("functions") or []
    functions: list[str] = []
    if isinstance(functions_raw, list):
        functions = [str(item) for item in functions_raw if item]
    aliases_raw = row.get("aliases") or []
    aliases: list[str] = []
    if isinstance(aliases_raw, list):
        aliases = [str(item) for item in aliases_raw if item]
    category = row.get("category")
    return AnimalEntityRecord(
        entity_id=entity_id,
        name=name,
        canonical_name=str(row.get("canonical_name") or name),
        category=str(category) if category is not None else None,
        functions=tuple(functions),
        early_game_value=str(row["early_game_value"]) if row.get("early_game_value") is not None else None,
        mid_game_value=str(row["mid_game_value"]) if row.get("mid_game_value") is not None else None,
        late_game_value=str(row["late_game_value"]) if row.get("late_game_value") is not None else None,
        ai_importance=str(row["ai_importance"]) if row.get("ai_importance") is not None else None,
        aliases=tuple(aliases),
    )


def load_animal_entity_index(path: Path | None = None) -> AnimalEntityIndex:
    """Load animal entities from JSONL. Missing file → empty index (no invented rows)."""
    target = path if path is not None else _repo_root() / "research" / "rimworld_kb" / "entities" / "animals.jsonl"
    index = AnimalEntityIndex()
    if not target.is_file():
        return index
    for line in target.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text:
            continue
        try:
            row = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        record = _parse_row(row)
        if record is None:
            continue
        keys = {record.name.casefold(), record.canonical_name.casefold()}
        keys.update(alias.casefold() for alias in record.aliases)
        for key in keys:
            if key and key not in index.by_name:
                index.by_name[key] = record
    return index


@lru_cache(maxsize=1)
def default_animal_entity_index() -> AnimalEntityIndex:
    return load_animal_entity_index()
