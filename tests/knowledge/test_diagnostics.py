"""Tests for knowledge diagnostics helpers."""

from __future__ import annotations

from rimplayer.knowledge.diagnostics import (
    SMOKE_TOPICS,
    format_hit_compact,
    format_status_report,
    median_ms,
    resolve_kb_root,
    summarize_diagnostics,
)
from rimplayer.knowledge.models import (
    KnowledgeClass,
    KnowledgeHit,
    KnowledgeStatus,
    LoaderDiagnostics,
)


def test_smoke_topics_are_nine() -> None:
    assert len(SMOKE_TOPICS) == 9
    assert "food" in SMOKE_TOPICS
    assert "Anomaly" in SMOKE_TOPICS


def test_summarize_and_format_status() -> None:
    diag = LoaderDiagnostics(loaded_count=3, excluded_version=1, fingerprint="abc")
    assert summarize_diagnostics(diag)["fingerprint"] == "abc"
    status = KnowledgeStatus(
        mode="shadow",
        loaded=True,
        kb_root="/kb",
        snapshot_dir="/snap",
        card_count=3,
        source_count=2,
        corpus_fingerprint="abc",
        diagnostics=diag,
    )
    report = format_status_report(status, rimworld_version="1.5.4063")
    assert "KB mode: shadow" in report
    assert "Cards loaded: 3" in report
    assert "Excluded wrong version: 1" in report


def test_format_hit_compact() -> None:
    hit = KnowledgeHit(
        card_id="CARD-1",
        score=4.5,
        match_reasons=["topic:food"],
        source_ids=["SRC-1"],
        confidence=0.8,
        knowledge_class=KnowledgeClass.STRATEGY,
    )
    text = format_hit_compact(1, hit)
    assert text.startswith("1. CARD-1")
    assert "class=STRATEGY" in text
    assert "reasons=topic:food" in text


def test_median_ms() -> None:
    assert median_ms([]) == 0.0
    assert median_ms([1.0, 3.0, 2.0]) == 2.0
    assert median_ms([1.0, 2.0]) == 1.5


def test_resolve_kb_root_default() -> None:
    root = resolve_kb_root(None)
    assert root.name == "rimworld_kb"
    assert root.parent.name == "research"
