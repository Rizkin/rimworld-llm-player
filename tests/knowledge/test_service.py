"""Unit tests for KnowledgeService with injected fake loader/retriever/builder."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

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


class FakeLoader:
    def __init__(
        self,
        cards: list[KnowledgeCard] | None = None,
        sources: list[SourceReference] | None = None,
        diagnostics: LoaderDiagnostics | None = None,
        *,
        fail: Exception | None = None,
    ) -> None:
        self.cards = cards or [
            KnowledgeCard(id="CARD-T1", title="Mechanic: test", topics=["food"])
        ]
        self.sources = sources or [SourceReference(source_id="SRC-000001")]
        self.diagnostics = diagnostics or LoaderDiagnostics(
            loaded_count=len(self.cards), fingerprint="fake-fp"
        )
        self.fail = fail
        self.calls = 0

    def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return self.cards, self.sources, self.diagnostics


class FakeRetriever:
    def __init__(self) -> None:
        self.cards: list[KnowledgeCard] = []
        self.calls: list[KnowledgeQueryContext] = []

    def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle:
        self.calls.append(context)
        hit = KnowledgeHit(
            card_id="CARD-T1",
            score=3.0,
            match_reasons=["topic:food"],
            source_ids=["SRC-000001"],
            confidence=0.9,
            knowledge_class=KnowledgeClass.FACT,
        )
        return KnowledgeBundle(facts=[hit], query=context)


class FakeBuilder:
    def __init__(self) -> None:
        self.calls = 0

    def build(
        self,
        bundle: KnowledgeBundle,
        layer: KnowledgeLayer,
        max_chars: int,
    ) -> KnowledgeContext:
        self.calls += 1
        text = (
            f"<RIMWORLD_KNOWLEDGE_REFERENCE>"
            f"n={len(bundle.facts)} layer={layer.value} max={max_chars}"
            f"</RIMWORLD_KNOWLEDGE_REFERENCE>"
        )
        return KnowledgeContext(
            text=text[:max_chars],
            chars=min(len(text), max_chars),
            card_ids=["CARD-T1"],
        )


@pytest.fixture
def wired_service() -> KnowledgeService:
    return KnowledgeService(
        SimpleNamespace(kb_mode=KbMode.SHADOW, kb_top_k=12),
        loader=FakeLoader(),
        retriever=FakeRetriever(),
        context_builder=FakeBuilder(),
    )


def test_reload_loads_once_and_wires_retriever(wired_service: KnowledgeService) -> None:
    loader = wired_service._loader  # noqa: SLF001
    assert isinstance(loader, FakeLoader)
    wired_service.reload()
    assert wired_service.status().loaded is True
    assert wired_service.status().card_count == 1
    assert wired_service.status().corpus_fingerprint == "fake-fp"
    retriever = wired_service._retriever  # noqa: SLF001
    assert isinstance(retriever, FakeRetriever)
    assert len(retriever.cards) == 1
    assert loader.calls == 1
    wired_service.reload()
    assert loader.calls == 2


def test_retrieve_returns_bundle_with_fingerprint(wired_service: KnowledgeService) -> None:
    wired_service.reload()
    ctx = KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, topics=["food"])
    bundle = wired_service.retrieve(ctx)
    assert bundle.facts[0].card_id == "CARD-T1"
    assert bundle.corpus_fingerprint == "fake-fp"
    assert bundle.retrieval_id


def test_retrieve_off_mode_skips_retriever() -> None:
    retriever = FakeRetriever()
    service = KnowledgeService(
        SimpleNamespace(kb_mode=KbMode.OFF, kb_top_k=12),
        loader=FakeLoader(),
        retriever=retriever,
        context_builder=FakeBuilder(),
        auto_load=True,
    )
    bundle = service.retrieve(KnowledgeQueryContext(layer=KnowledgeLayer.GRAND))
    assert bundle.facts == []
    assert retriever.calls == []


def test_build_context_uses_builder(wired_service: KnowledgeService) -> None:
    wired_service.reload()
    ctx = KnowledgeQueryContext(layer=KnowledgeLayer.NEEDLE, topics=["food"])
    bundle = wired_service.retrieve(ctx)
    text = wired_service.build_context(bundle, max_chars=200)
    assert "RIMWORLD_KNOWLEDGE_REFERENCE" in text
    assert "NEEDLE" in text


def test_reload_unimplemented_does_not_raise() -> None:
    service = KnowledgeService(
        SimpleNamespace(kb_mode=KbMode.SHADOW, kb_top_k=12),
        loader=FakeLoader(fail=NotImplementedError("loader stub")),
        retriever=FakeRetriever(),
        context_builder=FakeBuilder(),
    )
    service.reload()
    assert service.status().loaded is False
    assert service.load_error is not None
    bundle = service.retrieve(KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER))
    assert bundle.facts == []


def test_build_context_graceful_on_builder_failure() -> None:
    class BoomBuilder:
        def build(self, bundle: KnowledgeBundle, layer: KnowledgeLayer, max_chars: int) -> KnowledgeContext:
            raise NotImplementedError("builder stub")

    service = KnowledgeService(
        SimpleNamespace(kb_mode=KbMode.SHADOW, kb_top_k=12),
        loader=FakeLoader(),
        retriever=FakeRetriever(),
        context_builder=BoomBuilder(),  # type: ignore[arg-type]
        auto_load=True,
    )
    bundle = service.retrieve(KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, topics=["food"]))
    assert service.build_context(bundle, max_chars=100) == ""
