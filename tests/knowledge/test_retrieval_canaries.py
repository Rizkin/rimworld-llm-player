"""Retrieval canaries K0501–K0510 (deterministic, fixture-backed)."""

from __future__ import annotations

import pytest

from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.knowledge.query import derive_topics
from rimplayer.knowledge.retriever import KnowledgeRetriever, all_hits
from tests.knowledge.fixture_corpus import (
    REAL_KB_ROOT,
    load_active_fixture_cards,
    make_retriever,
)


def _ids(bundle) -> list[str]:
    return [h.card_id for h in all_hits(bundle)]


def test_derive_topics_food_combat_heat_power() -> None:
    food = derive_topics(
        KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, food_state="low")
    )
    assert "food" in food

    combat = derive_topics(
        KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, combat_state="hostile")
    )
    assert "combat" in combat and "raid" in combat

    heat = derive_topics(
        KnowledgeQueryContext(layer=KnowledgeLayer.NEEDLE, temperature_state="heat")
    )
    assert "temperature" in heat and "heat" in heat

    power = derive_topics(
        KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, power_state="deficit")
    )
    assert "power" in power


def test_k0501_food_crisis_ranks_above_combat() -> None:
    """K0501: food crisis → food cards rank above unrelated combat cards."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            food_state="crisis",
            topics=["food"],
        ),
        top_k=8,
    )
    ids = _ids(bundle)
    assert ids, "expected food hits"
    assert "CARD-FIX-0015" in ids
    food_pos = ids.index("CARD-FIX-0015")
    if "CARD-FIX-COMBAT15" in ids:
        assert food_pos < ids.index("CARD-FIX-COMBAT15")


def test_k0502_active_raid_retrieves_combat() -> None:
    """K0502: active raid → combat/raid cards retrieved."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            combat_state="hostile",
            topics=["raid", "combat"],
        ),
        top_k=8,
    )
    ids = _ids(bundle)
    assert "CARD-FIX-COMBAT15" in ids
    assert any("combat" in h.match_reasons[0] or "raid" in ",".join(h.match_reasons) for h in all_hits(bundle))


def test_k0503_heat_emergency_temperature_cards() -> None:
    """K0503: heat emergency → temperature cards."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.NEEDLE,
            temperature_state="heat",
        ),
        top_k=8,
    )
    ids = _ids(bundle)
    assert "CARD-FIX-HEAT" in ids
    assert len(ids) <= 3  # NEEDLE hard cap


def test_k0504_power_failure_power_cards() -> None:
    """K0504: power failure → power cards."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            power_state="failure",
        ),
        top_k=8,
    )
    assert "CARD-FIX-POWER" in _ids(bundle)


def test_k0505_grand_excludes_needle_only() -> None:
    """K0505: Layer=GRAND excludes Needle-only cards."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.GRAND,
            medical_state="bleeding",
            topics=["medical", "health", "wealth"],
            entities=["Rice"],
        ),
        top_k=12,
    )
    ids = _ids(bundle)
    assert "CARD-FIX-NEEDLEONLY" not in ids
    # Entity-only hits dropped for GRAND
    assert "CARD-FIX-ENTITYONLY" not in ids


def test_k0506_needle_excludes_grand_only_doctrine() -> None:
    """K0506: Layer=NEEDLE excludes Grand-only doctrine material."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.NEEDLE,
            wealth_state="spike",
            topics=["wealth", "doctrine"],
        ),
        top_k=12,
    )
    ids = _ids(bundle)
    assert "CARD-FIX-DOCTRINE" not in ids
    assert len(ids) <= 3


def test_k0507_tundra_outranks_desert() -> None:
    """K0507: Biome=tundra → tundra material outranks desert material."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            biome="tundra",
            topics=["tundra", "food"],
        ),
        top_k=8,
    )
    ids = _ids(bundle)
    assert "CARD-FIX-TUNDRA" in ids
    if "CARD-FIX-DESERT" in ids:
        assert ids.index("CARD-FIX-TUNDRA") < ids.index("CARD-FIX-DESERT")


def test_k0508_royalty_excluded_when_dlc_inactive() -> None:
    """K0508: Active DLC excludes Royalty → Royalty-required card excluded."""
    cards = load_active_fixture_cards(
        active_dlcs=["Ideology", "Biotech", "Anomaly"],
        include_supplemental=True,
    )
    assert all(c.id != "CARD-FIX-ROYAL" for c in cards)
    retriever = make_retriever(
        active_dlcs=["Ideology", "Biotech", "Anomaly"],
        cards=cards,
    )
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            active_dlcs=["Ideology", "Biotech", "Anomaly"],
            topics=["royalty", "titles"],
            trigger_keywords=["royalty", "title"],
        ),
        top_k=8,
    )
    assert "CARD-FIX-ROYAL" not in _ids(bundle)


def test_k0509_version_1_6_excluded_for_1_5() -> None:
    """K0509: Target version 1.5 → explicit 1.6-only record excluded."""
    cards = load_active_fixture_cards(rimworld_version="1.5", include_supplemental=True)
    assert all(c.id != "CARD-FIX-0016" for c in cards)
    # Also empty versions / modded / bad source excluded at load
    excluded = {"CARD-FIX-0016", "CARD-FIX-EMPTYV", "CARD-FIX-MODDED", "CARD-FIX-BADSRC"}
    assert excluded.isdisjoint({c.id for c in cards})


def test_k0510_unknown_topic_empty_bundle() -> None:
    """K0510: Unknown nonsense topic → empty bundle, no fabricated advice."""
    retriever = make_retriever()
    bundle = retriever.retrieve(
        KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            topics=["zz_nonexistent_topic_xyzzy"],
            trigger_keywords=["zz_nonexistent_keyword_xyzzy"],
        ),
        top_k=12,
    )
    assert _ids(bundle) == []
    assert bundle.facts == []
    assert bundle.strategies == []
    assert bundle.playbooks == []
    assert bundle.failure_modes == []
    assert bundle.doctrines == []
    assert bundle.other_cards == []


def test_scoring_deterministic_and_documented() -> None:
    """Same query twice → identical ordered hits and scores."""
    retriever = make_retriever()
    ctx = KnowledgeQueryContext(
        layer=KnowledgeLayer.COMMANDER,
        food_state="low",
        colony_phase="early",
        topics=["food"],
    )
    a = all_hits(retriever.retrieve(ctx, top_k=5))
    b = all_hits(retriever.retrieve(ctx, top_k=5))
    assert [(h.card_id, h.score, h.match_reasons) for h in a] == [
        (h.card_id, h.score, h.match_reasons) for h in b
    ]
    assert a and a[0].match_reasons


def test_two_lane_reserves_facts() -> None:
    """Facts are not entirely displaced when many strategies match."""
    cards = load_active_fixture_cards()
    # Duplicate-ish strategies sharing food topic to pressure fact slots.
    from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass

    extras = [
        KnowledgeCard(
            id=f"CARD-FIX-STRAT-FOOD-{i:02d}",
            title=f"Strategy: Food filler {i}",
            topics=["food"],
            entities=[],
            layer=["COMMANDER"],
            trigger_keywords=["food"],
            conditions=[],
            summary="filler",
            actions=[],
            warnings=[],
            source_ids=["SRC-FIX-0001"],
            confidence=0.99,
            versions=["1.5"],
            dlc_required=[],
            ai_importance="CRITICAL",
            knowledge_class=KnowledgeClass.STRATEGY,
        )
        for i in range(6)
    ]
    retriever = KnowledgeRetriever(cards + extras)
    bundle = retriever.retrieve(
        KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, topics=["food"], food_state="low"),
        top_k=4,
    )
    assert bundle.facts, "expected reserved fact slot"
    assert "CARD-FIX-0015" in {h.card_id for h in bundle.facts}


@pytest.mark.skipif(not REAL_KB_ROOT.is_dir(), reason="research/rimworld_kb absent")
def test_real_corpus_smoke_food_topic_nonempty() -> None:
    """Smoke: if real corpus exists, food topic yields at least one card id in indexes."""
    topic_path = REAL_KB_ROOT / "retrieval" / "topic_index.json"
    if not topic_path.is_file():
        pytest.skip("topic_index.json missing")
    import json

    data = json.loads(topic_path.read_text(encoding="utf-8"))
    food_ids = data.get("FOOD") or data.get("food") or []
    assert food_ids
