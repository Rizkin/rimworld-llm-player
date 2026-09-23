"""Smoke imports for Phase 0 knowledge package surface."""

from __future__ import annotations

from pathlib import Path

from rimplayer.knowledge import StrategyCard, load_library
from rimplayer.knowledge.models import (
    KnowledgeClass,
    KnowledgeEvidenceType,
    KnowledgeLayer,
    KnowledgeQueryContext,
)


def test_package_reexports_strategy_library() -> None:
    assert StrategyCard is not None
    cards = load_library()
    assert isinstance(cards, list)
    assert cards


def test_models_contract_defaults() -> None:
    ctx = KnowledgeQueryContext(layer=KnowledgeLayer.GRAND)
    assert ctx.rimworld_version == "1.5"
    assert set(ctx.active_dlcs) == {"Royalty", "Ideology", "Biotech", "Anomaly"}
    assert KnowledgeEvidenceType.MECHANIC_FACT.value == "MECHANIC_FACT"
    assert KnowledgeClass.FACT.value == "FACT"


def test_mini_kb_fixture_layout_exists() -> None:
    root = Path(__file__).resolve().parent / "fixtures" / "mini_kb"
    assert (root / "master_index.json").is_file()
    assert (root / "retrieval" / "retrieval_cards.jsonl").is_file()
    assert (root / "sources" / "source_index.json").is_file()
    for name in (
        "topic_index.json",
        "keyword_index.json",
        "entity_index.json",
        "strategy_index.json",
    ):
        assert (root / "retrieval" / name).is_file()
