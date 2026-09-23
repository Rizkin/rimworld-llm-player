"""RagDocument formatting, enrichment, and dedup unit tests (Agent A)."""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass, KnowledgeLayer
from rimplayer.knowledge.rag.documents import (
    card_to_rag_document,
    deduplicate_documents,
    format_rag_document_text,
    normalize_dedup_text,
)
from rimplayer.knowledge.rag.models import RagDocument
from tests.rag.factories import make_rag_document


def _card(**overrides: object) -> KnowledgeCard:
    base: dict[str, object] = {
        "id": "CARD-UNIT-1",
        "title": "Strategy: Cool the colony",
        "topics": ["temperature"],
        "entities": [],
        "layer": ["COMMANDER"],
        "trigger_keywords": ["heat"],
        "conditions": [{"phase": "mid", "biome": "desert"}],
        "summary": "Use coolers. See https://wiki.example/heat and <b>HTML</b>.",
        "actions": ["build_cooler"],
        "warnings": ["Watch power."],
        "source_ids": ["SRC-1"],
        "confidence": 0.7,
        "versions": ["1.5"],
        "dlc_required": [],
        "knowledge_class": KnowledgeClass.STRATEGY,
    }
    base.update(overrides)
    return KnowledgeCard(**base)  # type: ignore[arg-type]


def test_format_has_deterministic_sections_without_urls_or_html() -> None:
    text = format_rag_document_text(
        title="Strategy: Cool the colony",
        knowledge_type=KnowledgeClass.STRATEGY,
        conditions=[{"biome": "desert", "phase": "mid"}],
        summary="Use coolers. See https://wiki.example/heat and <b>HTML</b>.",
        actions=["build_cooler"],
        warnings=["Watch power."],
    )
    assert text.startswith("TITLE:\n")
    assert "TYPE:\nSTRATEGY" in text
    assert "CONDITIONS:\nbiome=desert; phase=mid" in text
    assert "SUMMARY:\n" in text
    assert "ACTIONS:\n- build_cooler" in text
    assert "WARNINGS:\n- Watch power." in text
    assert "http" not in text.lower()
    assert "<b>" not in text
    assert "HTML" in text


def test_card_maps_one_to_one_and_secondary_fills_missing_only() -> None:
    card = _card(
        id="CARD-ENRICH",
        title="Other: Needs secondary biomes",
        knowledge_class=KnowledgeClass.OTHER,
        conditions=[],
        trigger_keywords=["MECH-RAG-FOOD-0001"],
        linked_record_ids=["MECH-RAG-FOOD-0001"],
        summary="No biome on the card.",
        actions=[],
        warnings=[],
    )
    # linked_record_ids is set by classify in loader; set explicitly for unit test.
    card = card.model_copy(update={"linked_record_ids": ["MECH-RAG-FOOD-0001"]})
    secondary = {
        "MECH-RAG-FOOD-0001": {
            "id": "MECH-RAG-FOOD-0001",
            "biomes": ["temperate_forest"],
            "colony_phases": ["early"],
            "versions": ["1.5"],
        }
    }
    doc = card_to_rag_document(card, secondary_by_id=secondary)
    assert doc.document_id == "CARD-ENRICH"
    assert doc.source_record_id == "MECH-RAG-FOOD-0001"
    assert doc.biomes == ["temperate_forest"]
    assert doc.colony_phases == ["early"]
    assert doc.metadata.get("secondary_enriched") is True


def test_secondary_records_do_not_become_documents() -> None:
    # Mapping path only consumes cards; secondary dict alone yields nothing to map.
    secondary = {"MECH-ONLY": {"id": "MECH-ONLY", "biomes": ["tundra"]}}
    assert card_to_rag_document(_card(), secondary_by_id=secondary).document_id.startswith("CARD-")


def test_dedup_by_id_exact_text_and_shingles_keeps_conditional_strategies() -> None:
    shared_summary = (
        "During a heat wave prioritize powered coolers and reduce work outdoors "
        "until temperature recovers to safe levels for colonists."
    )
    base_text = format_rag_document_text(
        title="Strategy: Heat wave cooling with coolers",
        knowledge_type=KnowledgeClass.STRATEGY,
        conditions=[{"biome": "arid_shrubland", "phase": "mid"}],
        summary=shared_summary,
        actions=["build_cooler", "restrict_outdoors"],
        warnings=["Watch power draw."],
    )
    arid = make_rag_document(
        document_id="CARD-A",
        title="Strategy: Heat wave cooling with coolers",
        text=base_text,
        biomes=["arid_shrubland"],
        colony_phases=["mid"],
    )
    arid_dup_id = make_rag_document(
        document_id="CARD-A",
        title="Strategy: Heat wave cooling with coolers",
        text=base_text,
        biomes=["arid_shrubland"],
        colony_phases=["mid"],
    )
    exact_text_other_id = make_rag_document(
        document_id="CARD-A-COPY",
        title="Strategy: Heat wave cooling with coolers",
        text=base_text,
        biomes=["arid_shrubland"],
        colony_phases=["mid"],
    )
    near = make_rag_document(
        document_id="CARD-NEAR",
        title="Strategy: Heat wave cooling with coolers",
        text=format_rag_document_text(
            title="Strategy: Heat wave cooling with coolers",
            knowledge_type=KnowledgeClass.STRATEGY,
            conditions=[{"biome": "arid_shrubland", "phase": "mid"}],
            summary=shared_summary,
            actions=["build_cooler", "restrict_outdoors"],
            warnings=["Watch power draw carefully."],
        ),
        biomes=["arid_shrubland"],
        colony_phases=["mid"],
    )
    desert = make_rag_document(
        document_id="CARD-B",
        title="Strategy: Heat wave cooling with coolers",
        text=format_rag_document_text(
            title="Strategy: Heat wave cooling with coolers",
            knowledge_type=KnowledgeClass.STRATEGY,
            conditions=[{"biome": "desert", "phase": "mid"}],
            summary=shared_summary,
            actions=["build_cooler", "restrict_outdoors"],
            warnings=["Watch power draw."],
        ),
        biomes=["desert"],
        colony_phases=["mid"],
    )

    kept, exclusions = deduplicate_documents(
        [arid, arid_dup_id, exact_text_other_id, near, desert]
    )
    kept_ids = {d.document_id for d in kept}
    assert "CARD-A" in kept_ids
    assert "CARD-B" in kept_ids  # conditionally distinct biome retained
    assert "CARD-A-COPY" not in kept_ids
    assert "CARD-NEAR" not in kept_ids
    reasons = {e.reason for e in exclusions}
    assert "duplicate_id" in reasons
    assert "duplicate_text" in reasons
    assert "near_duplicate" in reasons
    assert normalize_dedup_text(arid.text) == normalize_dedup_text(exact_text_other_id.text)


def test_rag_document_layers_parsed_from_card() -> None:
    doc = card_to_rag_document(_card(layer=["GRAND", "COMMANDER", "NOT_A_LAYER"]))
    assert KnowledgeLayer.GRAND in doc.layers
    assert KnowledgeLayer.COMMANDER in doc.layers
    assert len(doc.layers) == 2


def test_factory_document_is_valid_rag_document() -> None:
    doc = make_rag_document()
    assert isinstance(doc, RagDocument)
    assert "TITLE:" in doc.text
