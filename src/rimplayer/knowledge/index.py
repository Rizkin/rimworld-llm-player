"""In-memory KB indexes for deterministic retrieval (Phase 1).

Agent A owns raw index load/serialize helpers used by the compiler.
Agent B owns ``KnowledgeIndex`` build/lookup methods used by the retriever.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass

# Seven corpus runtime files hashed for ``source_fingerprint`` (plan Phase 0 / Agent A).
CORPUS_RUNTIME_RELPATHS: tuple[str, ...] = (
    "master_index.json",
    "retrieval/retrieval_cards.jsonl",
    "retrieval/topic_index.json",
    "retrieval/keyword_index.json",
    "retrieval/entity_index.json",
    "retrieval/strategy_index.json",
    "sources/source_index.json",
)

INDEX_FILENAMES: tuple[str, ...] = (
    "topic_index.json",
    "keyword_index.json",
    "entity_index.json",
    "strategy_index.json",
)


def load_json_object(path: Path) -> dict[str, Any]:
    """Load a JSON object from ``path``; empty dict if missing."""
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        msg = f"expected JSON object at {path}"
        raise TypeError(msg)
    return data


def load_string_list_index(path: Path) -> dict[str, list[str]]:
    """Load an index mapping string keys to string-id lists."""
    raw = load_json_object(path)
    out: dict[str, list[str]] = {}
    for key, value in raw.items():
        if isinstance(value, list):
            out[str(key)] = [str(item) for item in value]
        else:
            out[str(key)] = []
    return out


def dump_json(path: Path, data: Any, *, indent: int = 2) -> None:
    """Write JSON with stable key ordering and trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=indent, sort_keys=True, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def filter_index_to_ids(
    index: dict[str, list[str]],
    active_ids: set[str],
) -> dict[str, list[str]]:
    """Keep only entries whose id lists intersect ``active_ids`` (stable key order)."""
    out: dict[str, list[str]] = {}
    for key in sorted(index.keys()):
        kept = [item for item in index[key] if item in active_ids]
        if kept:
            out[key] = kept
    return out


def load_retrieval_indexes(kb_root: Path) -> dict[str, dict[str, list[str]]]:
    """Load the four retrieval indexes from a source corpus or compiled snapshot."""
    retrieval = kb_root / "retrieval"
    if (retrieval / "topic_index.json").is_file():
        base = retrieval
    else:
        base = kb_root
    return {
        "topic_index": load_string_list_index(base / "topic_index.json"),
        "keyword_index": load_string_list_index(base / "keyword_index.json"),
        "entity_index": load_string_list_index(base / "entity_index.json"),
        "strategy_index": load_string_list_index(base / "strategy_index.json"),
    }


def _norm(value: str) -> str:
    return value.strip().casefold()


def _normalize_map(raw: Mapping[str, Sequence[str]] | None) -> dict[str, list[str]]:
    if not raw:
        return {}
    out: dict[str, list[str]] = {}
    for key, ids in raw.items():
        nk = _norm(str(key))
        bucket = out.setdefault(nk, [])
        seen = set(bucket)
        for card_id in ids:
            cid = str(card_id)
            if cid not in seen:
                bucket.append(cid)
                seen.add(cid)
    return out


class KnowledgeIndex:
    """Topic/keyword/entity/strategy lookups over the active card set."""

    def __init__(self) -> None:
        self.topic_index: dict[str, list[str]] = {}
        self.keyword_index: dict[str, list[str]] = {}
        self.entity_index: dict[str, list[str]] = {}
        self.strategy_index: dict[str, list[str]] = {}
        self.cards_by_id: dict[str, KnowledgeCard] = {}

    def load_dicts(self, indexes: dict[str, dict[str, list[str]]]) -> None:
        """Populate from a ``load_retrieval_indexes`` result (keys casefolded)."""
        self.topic_index = _normalize_map(indexes.get("topic_index"))
        self.keyword_index = _normalize_map(indexes.get("keyword_index"))
        self.entity_index = _normalize_map(indexes.get("entity_index"))
        self.strategy_index = _normalize_map(indexes.get("strategy_index"))

    def load_maps(
        self,
        *,
        topic_index: Mapping[str, Sequence[str]] | None = None,
        keyword_index: Mapping[str, Sequence[str]] | None = None,
        entity_index: Mapping[str, Sequence[str]] | None = None,
        strategy_index: Mapping[str, Sequence[str]] | None = None,
        cards: Sequence[KnowledgeCard] | None = None,
    ) -> None:
        """Install pre-built maps (compiled snapshot) with normalized keys."""
        self.topic_index = _normalize_map(topic_index)
        self.keyword_index = _normalize_map(keyword_index)
        self.entity_index = _normalize_map(entity_index)
        self.strategy_index = _normalize_map(strategy_index)
        if cards is not None:
            self.cards_by_id = {card.id: card for card in cards}

    def build(self, cards: Sequence[KnowledgeCard]) -> None:
        """Rebuild all indexes from an active card list (deterministic order)."""
        self.topic_index = {}
        self.keyword_index = {}
        self.entity_index = {}
        self.strategy_index = {}
        self.cards_by_id = {card.id: card for card in cards}

        for card in sorted(cards, key=lambda c: c.id):
            for topic in card.topics:
                self._add(self.topic_index, topic, card.id)
            for keyword in card.trigger_keywords:
                self._add(self.keyword_index, keyword, card.id)
            for entity in card.entities:
                self._add(self.entity_index, entity, card.id)
            if card.knowledge_class == KnowledgeClass.STRATEGY:
                for topic in card.topics:
                    self._add(self.strategy_index, topic, card.id)
                self._add(self.strategy_index, "strategy", card.id)

    @staticmethod
    def _add(index: dict[str, list[str]], key: str, card_id: str) -> None:
        nk = _norm(key)
        if not nk:
            return
        bucket = index.setdefault(nk, [])
        if card_id not in bucket:
            bucket.append(card_id)

    def lookup_topic(self, topic: str) -> list[str]:
        return list(self.topic_index.get(_norm(topic), []))

    def lookup_keyword(self, keyword: str) -> list[str]:
        return list(self.keyword_index.get(_norm(keyword), []))

    def lookup_entity(self, entity: str) -> list[str]:
        return list(self.entity_index.get(_norm(entity), []))

    def lookup_strategy(self, key: str) -> list[str]:
        return list(self.strategy_index.get(_norm(key), []))

    def candidate_ids(
        self,
        *,
        topics: Iterable[str] = (),
        keywords: Iterable[str] = (),
        entities: Iterable[str] = (),
    ) -> list[str]:
        """Union of index hits; card IDs sorted for stable iteration."""
        found: set[str] = set()
        for topic in topics:
            found.update(self.lookup_topic(topic))
        for keyword in keywords:
            found.update(self.lookup_keyword(keyword))
        for entity in entities:
            found.update(self.lookup_entity(entity))
        return sorted(found)
