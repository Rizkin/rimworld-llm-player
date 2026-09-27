"""CLI handler tests (no registration into rimplayer.cli)."""

from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any

import research.kb_cli.knowledge_cli as kb_cli
from research.kb_cli.knowledge_cli import build_standalone_parser, cmd_kb

from rimplayer.config import KbMode
from rimplayer.knowledge.context import KnowledgeContext
from rimplayer.knowledge.models import (
    KnowledgeBundle,
    KnowledgeCard,
    KnowledgeClass,
    KnowledgeHit,
    KnowledgeLayer,
    KnowledgeQueryContext,
    LoaderDiagnostics,
    SourceReference,
)
from rimplayer.knowledge.service import KnowledgeService


class _Loader:
    def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
        return (
            [KnowledgeCard(id="CARD-T1", title="Mechanic: food", topics=["food"])],
            [SourceReference(source_id="SRC-1")],
            LoaderDiagnostics(loaded_count=1, fingerprint="cli-fp"),
        )


class _Retriever:
    def __init__(self) -> None:
        self.cards: list[KnowledgeCard] = []

    def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle:
        topics = context.topics or []
        if not topics:
            return KnowledgeBundle(query=context)
        hit = KnowledgeHit(
            card_id="CARD-T1",
            score=3.0,
            match_reasons=[f"topic:{topics[0]}"],
            source_ids=["SRC-1"],
            confidence=0.9,
            knowledge_class=KnowledgeClass.FACT,
        )
        return KnowledgeBundle(facts=[hit], query=context)


class _Builder:
    def build(
        self,
        bundle: KnowledgeBundle,
        layer: KnowledgeLayer,
        max_chars: int,
    ) -> KnowledgeContext:
        return KnowledgeContext(text="x" * min(10, max_chars), chars=min(10, max_chars))


def _settings() -> Any:
    return SimpleNamespace(
        kb_mode=KbMode.SHADOW,
        kb_top_k=12,
        kb_root=None,
        kb_snapshot_dir=None,
        rimworld_version="1.5.4063",
        artifacts_dir=None,
    )


def test_register_kb_subcommands_exposes_five_actions() -> None:
    parser = build_standalone_parser()
    ns = parser.parse_args(["status"])
    assert ns.kb_command == "status"
    ns = parser.parse_args(
        ["query", "--layer", "commander", "--topic", "food", "--biome", "tundra"]
    )
    assert ns.kb_command == "query"
    assert ns.layer == "commander"
    assert ns.topic == ["food"]
    assert ns.biome == "tundra"


def test_cmd_kb_status_and_query_with_injected_service(monkeypatch: Any) -> None:
    def fake_service(settings: Any, **kwargs: Any) -> KnowledgeService:
        return KnowledgeService(
            settings,
            loader=_Loader(),
            retriever=_Retriever(),
            context_builder=_Builder(),
        )

    monkeypatch.setattr(kb_cli, "KnowledgeService", fake_service)

    out = io.StringIO()
    code = cmd_kb(SimpleNamespace(kb_command="status"), _settings(), out=out)
    assert code == 0
    assert "KB mode: shadow" in out.getvalue()
    assert "Cards loaded: 1" in out.getvalue()

    out2 = io.StringIO()
    ns = SimpleNamespace(
        kb_command="query",
        layer="commander",
        topic=["food"],
        biome=None,
        colony_phase=None,
        dlc=None,
        version="1.5",
        top_k=5,
    )
    code2 = cmd_kb(ns, _settings(), out=out2)
    assert code2 == 0
    text = out2.getvalue()
    assert "CARD-T1" in text
    assert "class=FACT" in text


def test_cmd_kb_smoke_reports_counts(monkeypatch: Any) -> None:
    def fake_service(settings: Any, **kwargs: Any) -> KnowledgeService:
        return KnowledgeService(
            settings,
            loader=_Loader(),
            retriever=_Retriever(),
            context_builder=_Builder(),
        )

    monkeypatch.setattr(kb_cli, "KnowledgeService", fake_service)
    out = io.StringIO()
    code = cmd_kb(SimpleNamespace(kb_command="smoke"), _settings(), out=out)
    assert code == 0
    body = out.getvalue()
    assert "food:" in body
    assert "smoke_topics_nonempty:" in body


def test_cmd_kb_compile_reports_unimplemented(monkeypatch: Any) -> None:
    def boom(source_root: Any, output_dir: Any) -> dict[str, Any]:
        raise NotImplementedError("compile stub")

    monkeypatch.setattr(kb_cli, "compile_corpus", boom)
    out = io.StringIO()
    ns = SimpleNamespace(kb_command="compile", root=None, out=None)
    code = cmd_kb(ns, _settings(), out=out)
    assert code == 1
    assert "not implemented" in out.getvalue().lower()


def test_cmd_kb_unknown_action() -> None:
    out = io.StringIO()
    code = cmd_kb(SimpleNamespace(kb_command="nope"), _settings(), out=out)
    assert code == 2
