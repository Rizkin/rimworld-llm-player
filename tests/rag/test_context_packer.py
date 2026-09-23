"""RagContextPacker: hard budget, untrusted preface, SRC IDs, Needle band."""

from __future__ import annotations

from rimplayer.knowledge.models import KnowledgeClass, KnowledgeLayer
from rimplayer.knowledge.rag.context import (
    NEEDLE_RAG_CHARS_MAX,
    NEEDLE_RAG_CHARS_MIN,
    RAG_UNTRUSTED_PREFACE,
    RAG_WRAPPER_CLOSE,
    RAG_WRAPPER_OPEN,
    RagContextPacker,
    default_budget_for_layer,
)
from tests.rag.factories import make_rag_document, make_scored_document


def _scored(**overrides):
    return make_scored_document(document=make_rag_document(**overrides))


def test_untrusted_preface_and_wrapper() -> None:
    packer = RagContextPacker()
    packed = packer.pack([_scored()], layer=KnowledgeLayer.COMMANDER, max_chars=2000)
    assert RAG_WRAPPER_OPEN in packed.text
    assert RAG_WRAPPER_CLOSE in packed.text
    assert RAG_UNTRUSTED_PREFACE in packed.text
    assert "untrusted reference data" in packed.text
    assert packed.document_ids == ["CARD-FIXTURE-0001"]
    assert "SRC-000001" in packed.source_ids


def test_source_ids_not_urls() -> None:
    packer = RagContextPacker()
    packed = packer.pack(
        [
            _scored(
                source_ids=["SRC-000099", "https://evil.example/x"],
                text="SUMMARY:\nSafe summary about food stores.",
            )
        ],
        layer=KnowledgeLayer.COMMANDER,
        max_chars=2000,
    )
    assert "SRC-000099" in packed.text
    assert "http" not in packed.text.lower()
    assert "evil.example" not in packed.text


def test_hard_budget_whole_entry_truncation() -> None:
    packer = RagContextPacker()
    docs = [
        _scored(
            document_id=f"CARD-BUDGET-{i:03d}",
            title=f"Budget card {i}",
            text=(
                f"SUMMARY:\nBudget filler card {i}: early colony food security depends on "
                f"reliable calorie production before the first hunger cycle ends for cohort {i}."
            ),
            source_ids=[f"SRC-BUDGET-{i:03d}"],
        )
        for i in range(20)
    ]
    packed = packer.pack(docs, layer=KnowledgeLayer.COMMANDER, max_chars=800)
    assert packed.chars <= 800
    assert packed.truncated is True or len(packed.document_ids) < 20
    assert packed.text.endswith(RAG_WRAPPER_CLOSE) or packed.text == ""


def test_needle_budget_clamped_300_600() -> None:
    assert NEEDLE_RAG_CHARS_MIN == 300
    assert NEEDLE_RAG_CHARS_MAX == 600
    assert default_budget_for_layer(KnowledgeLayer.NEEDLE) == 500
    assert default_budget_for_layer(KnowledgeLayer.NEEDLE, configured=900) == 600
    assert default_budget_for_layer(KnowledgeLayer.NEEDLE, configured=100) == 300

    packer = RagContextPacker()
    docs = [
        _scored(
            document_id=f"CARD-N-{i}",
            text=f"SUMMARY:\nNeedle tip {i} about food and heat for the colony.",
            layers=[KnowledgeLayer.NEEDLE],
            knowledge_type=KnowledgeClass.FACT,
        )
        for i in range(10)
    ]
    packed = packer.pack(docs, layer=KnowledgeLayer.NEEDLE, max_chars=500)
    assert packed.chars <= 600
    assert packed.chars <= 500


def test_strategy_prefix_applied() -> None:
    packer = RagContextPacker()
    packed = packer.pack(
        [
            _scored(
                knowledge_type=KnowledgeClass.STRATEGY,
                text="SUMMARY:\nCook meals before hunger spikes.",
            )
        ],
        layer=KnowledgeLayer.COMMANDER,
        max_chars=2000,
    )
    assert "A common approach is" in packed.text


def test_contested_and_version_markers_visible() -> None:
    packer = RagContextPacker()
    packed = packer.pack(
        [
            _scored(
                contested=True,
                version_sensitive=True,
                text="SUMMARY:\nContested winter food strategy.",
            )
        ],
        layer=KnowledgeLayer.GRAND,
        max_chars=4000,
    )
    assert "CONTESTED" in packed.text
    assert "VERSION_SENSITIVE" in packed.text
