"""Perf benchmark writing artifacts/kb_integration/perf.json (mocked corpus)."""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from rimplayer.knowledge.context import KnowledgeContext
from rimplayer.knowledge.diagnostics import median_ms, repo_root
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


class MiniLoader:
    """Simulates cold vs snapshot load with a tiny in-memory fixture."""

    def __init__(self, *, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.calls = 0

    def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
        self.calls += 1
        if self.delay_s:
            time.sleep(self.delay_s)
        cards = [
            KnowledgeCard(
                id=f"CARD-{i:04d}",
                title=f"Mechanic: topic-{i % 5}",
                topics=["food", "combat", "power"][i % 3 : i % 3 + 1] or ["food"],
                summary="x" * 40,
                knowledge_class=KnowledgeClass.FACT,
                confidence=0.8,
                source_ids=["SRC-1"],
            )
            for i in range(50)
        ]
        sources = [SourceReference(source_id="SRC-1")]
        return cards, sources, LoaderDiagnostics(loaded_count=50, fingerprint="perf-mini")


class MiniRetriever:
    def __init__(self) -> None:
        self.cards: list[KnowledgeCard] = []

    def retrieve(self, context: KnowledgeQueryContext, *, top_k: int = 12) -> KnowledgeBundle:
        topics = {t.lower() for t in (context.topics or [])}
        hits: list[KnowledgeHit] = []
        for card in self.cards:
            if topics and not topics.intersection(t.lower() for t in card.topics):
                continue
            hits.append(
                KnowledgeHit(
                    card_id=card.id,
                    score=3.0,
                    match_reasons=[f"topic:{next(iter(topics), 'any')}"],
                    source_ids=card.source_ids,
                    confidence=card.confidence,
                    knowledge_class=card.knowledge_class,
                )
            )
            if len(hits) >= top_k:
                break
        return KnowledgeBundle(facts=hits, query=context)


class MiniBuilder:
    def build(
        self,
        bundle: KnowledgeBundle,
        layer: KnowledgeLayer,
        max_chars: int,
    ) -> KnowledgeContext:
        lines = [f"[{h.card_id}]" for h in bundle.facts]
        text = "\n".join(lines)[:max_chars]
        return KnowledgeContext(text=text, chars=len(text), card_ids=[h.card_id for h in bundle.facts])


def test_perf_benchmark_writes_artifact() -> None:
    iterations = 21
    cold_loader = MiniLoader(delay_s=0.0)
    service = KnowledgeService(
        loader=cold_loader,
        retriever=MiniRetriever(),
        context_builder=MiniBuilder(),
    )

    t0 = time.perf_counter()
    service.reload()
    cold_load_ms = (time.perf_counter() - t0) * 1000.0

    # Snapshot load: second reload of already-warm in-memory fixture
    t1 = time.perf_counter()
    service.reload()
    snapshot_load_ms = (time.perf_counter() - t1) * 1000.0

    retrieval_samples: list[float] = []
    context_samples: list[float] = []
    ctx = KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER, topics=["food"])
    for _ in range(iterations):
        tr0 = time.perf_counter()
        bundle = service.retrieve(ctx, top_k=12)
        retrieval_samples.append((time.perf_counter() - tr0) * 1000.0)

        tc0 = time.perf_counter()
        _ = service.build_context(bundle, max_chars=350)
        context_samples.append((time.perf_counter() - tc0) * 1000.0)

    payload = {
        "cold_load_ms": round(cold_load_ms, 4),
        "snapshot_load_ms": round(snapshot_load_ms, 4),
        "retrieval_median_ms": round(median_ms(retrieval_samples), 4),
        "retrieval_max_ms": round(max(retrieval_samples), 4),
        "context_build_median_ms": round(median_ms(context_samples), 4),
        "context_build_mean_ms": round(float(statistics.mean(context_samples)), 4),
        "iterations": iterations,
        "card_count": len(service.cards),
        "fixture": "mini_kb_mocks",
        "corpus_fingerprint": "perf-mini",
    }

    out_dir = repo_root() / "artifacts" / "kb_integration"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "perf.json"
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert out_path.is_file()
    loaded = json.loads(out_path.read_text(encoding="utf-8"))
    assert loaded["iterations"] == iterations
    assert loaded["card_count"] == 50
    assert "retrieval_median_ms" in loaded
    assert "retrieval_max_ms" in loaded
    assert "context_build_median_ms" in loaded
    assert Path(out_path).name == "perf.json"
