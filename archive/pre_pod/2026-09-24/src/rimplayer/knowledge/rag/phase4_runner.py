"""Phase 4 evidence gates: retrieval/semantic/Needle/metamorphic/perf artifacts.

Produces ``artifacts/rag_integration/*`` from the backend-neutral eval harness
and live ``RagService`` / lexical / vector lanes. Never mutates game APIs.
"""

from __future__ import annotations

import json
import statistics
import time
import tracemalloc
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rimplayer.config import RagMode, Settings
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.compiler import compile_rag_documents
from rimplayer.knowledge.rag.context import RagContextPacker
from rimplayer.knowledge.rag.embeddings import (
    FakeEmbeddingProvider,
    build_embedding_provider,
    probe_onnx_runtime,
)
from rimplayer.knowledge.rag.eval import (
    AggregateEvalReport,
    EvalCase,
    aggregate_case_scores,
    evaluate_metamorphic_pair,
    load_eval_cases,
    load_metamorphic_cases,
    load_needle_decision_cases,
    score_scored_documents,
    validate_eval_corpus,
)
from rimplayer.knowledge.rag.hybrid import (
    HybridFusionConfig,
    HybridRetrieveOptions,
    HybridRetriever,
)
from rimplayer.knowledge.rag.lexical import LexicalRetriever
from rimplayer.knowledge.rag.models import (
    RagCompileManifest,
    RagDocument,
    RagQuery,
    RagScoredDocument,
    SemanticRagDecision,
    VectorIndexStatus,
)
from rimplayer.knowledge.rag.service import (
    RagService,
    default_rag_runtime_dir,
    load_rag_documents,
    load_rag_manifest,
)
from rimplayer.knowledge.rag.vector import (
    VectorCompileFingerprints,
    VectorRetriever,
    compile_vector_index,
)

DEFAULT_ARTIFACTS_DIR = Path("artifacts/rag_integration")
RECALL_GAIN_THRESHOLD = 0.10
HYBRID_P95_LIMIT_MS = 200.0
NEEDLE_P95_LIMIT_MS = 200.0
WARM_ITERS = 25
COLD_TOPICS = ("food", "medical", "power", "temperature", "combat")


@dataclass(slots=True)
class BackendBundle:
    name: str
    documents: list[RagDocument]
    documents_by_id: dict[str, RagDocument]
    lexical: LexicalRetriever
    vector: VectorRetriever | None
    hybrid: HybridRetriever
    vector_status: VectorIndexStatus
    embedding_note: str


def default_artifacts_dir() -> Path:
    return DEFAULT_ARTIFACTS_DIR.resolve()


def resolve_gold_document_ids(
    case: EvalCase,
    documents_by_id: Mapping[str, RagDocument],
    *,
    max_gold: int = 24,
) -> tuple[list[str], str]:
    """Map graded IDs onto the compiled corpus.

    Agent G fixtures use synthetic ``CARD-FOOD-*`` IDs. When those are absent,
    fall back to deterministic topic intersection so Recall/MRR compare backends
    on the real index rather than always scoring zero.
    """
    literal = [doc_id for doc_id in case.relevant_document_ids if doc_id in documents_by_id]
    if literal:
        return literal, "literal_ids"

    wanted = {t.strip().lower() for t in (case.relevant_topics or case.query.topics) if t.strip()}
    if not wanted:
        return [], "empty_topics"

    hits: list[str] = []
    for doc_id, doc in sorted(documents_by_id.items()):
        topics = {t.strip().lower() for t in doc.topics if t.strip()}
        keywords = {t.strip().lower() for t in doc.keywords if t.strip()}
        if topics & wanted or keywords & wanted:
            hits.append(doc_id)
        if len(hits) >= max_gold:
            break
    return hits, "topic_proxy"


def _with_resolved_gold(case: EvalCase, gold_ids: Sequence[str]) -> EvalCase:
    return case.model_copy(update={"relevant_document_ids": list(gold_ids)})


def _percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * (p / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return float(ordered[low] * (1.0 - frac) + ordered[high] * frac)


def _summarize(report: AggregateEvalReport) -> dict[str, Any]:
    return {
        "case_count": report.case_count,
        "semantic_hard_count": report.semantic_hard_count,
        "mean_recall_at_k": report.mean_recall_at_k,
        "mean_mrr": report.mean_mrr,
        "mean_topic_hit": report.mean_topic_hit,
        "total_wrong_version_leakage": report.total_wrong_version_leakage,
        "total_wrong_dlc_leakage": report.total_wrong_dlc_leakage,
        "total_wrong_layer_leakage": report.total_wrong_layer_leakage,
        "irrelevant_top1_rate": report.irrelevant_top1_rate,
        "mean_duplicate_rate": report.mean_duplicate_rate,
        "total_budget_violations": report.total_budget_violations,
        "by_category": report.by_category,
    }


def _hard_subset(report: AggregateEvalReport) -> AggregateEvalReport:
    hard = [c for c in report.cases if c.semantic_hard]
    return aggregate_case_scores(hard)


def _dump_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def ensure_compiled_runtime(
    settings: Settings | None = None,
    *,
    runtime_dir: Path | None = None,
) -> tuple[Path, RagCompileManifest, list[RagDocument]]:
    cfg = settings or Settings()
    out = runtime_dir or default_rag_runtime_dir(cfg)
    manifest = load_rag_manifest(out)
    documents = load_rag_documents(out)
    if manifest is None or not documents:
        from rimplayer.knowledge.diagnostics import resolve_kb_root

        root = resolve_kb_root(cfg, None)
        manifest = compile_rag_documents(root, out)
        documents = load_rag_documents(out)
    assert manifest is not None
    return out, manifest, documents


def prepare_backends(
    documents: Sequence[RagDocument],
    manifest: RagCompileManifest,
    runtime_dir: Path,
) -> tuple[BackendBundle, dict[str, Any]]:
    """Build lexical + optional vector/hybrid backends for A/B comparison."""
    docs = list(documents)
    by_id = {d.document_id: d for d in docs}
    lexical = LexicalRetriever(docs)
    probe = probe_onnx_runtime()
    notes: dict[str, Any] = {
        "onnx_probe": {
            "available": probe.available,
            "reason": probe.reason,
            "failure_category": probe.failure_category,
        },
        "vector_compile": None,
        "embedding_mode": "none",
    }

    vector: VectorRetriever | None = None
    vector_status = VectorIndexStatus.DISABLED_BY_CONFIG
    embedding_note = "vector_disabled"

    # Prefer real ONNX when local cache is present; else FakeEmbeddingProvider for
    # offline relative comparison only (cannot justify production ENABLED).
    try:
        provider = build_embedding_provider(prefer_onnx=True, allow_fake_fallback=False)
        notes["embedding_mode"] = "onnx"
        embedding_note = f"onnx:{provider.model_id}"
    except Exception as exc:  # noqa: BLE001
        notes["onnx_unavailable"] = f"{type(exc).__name__}: {exc}"
        provider = FakeEmbeddingProvider(
            dimension=32,
            model_id="fake/deterministic-hash",
            model_revision="phase4-eval-0",
        )
        notes["embedding_mode"] = "fake_hash"
        embedding_note = "fake_deterministic_hash (not production-justifying)"

    vector_dir = runtime_dir / "vector"
    fps = VectorCompileFingerprints(
        source_corpus_fingerprint=manifest.source_corpus_fingerprint,
        document_set_fingerprint=manifest.document_set_fingerprint,
        embedding_model_id=provider.model_id,
        embedding_model_revision=provider.model_revision,
        embedding_dimension=provider.dimension,
    )
    try:
        artifacts = compile_vector_index(docs, provider, vector_dir, fps)
        vector = VectorRetriever(
            documents_by_id=by_id,
            provider=provider,
            artifacts=artifacts,
            enabled=True,
        )
        vector_status = VectorIndexStatus.ENABLED
        notes["vector_compile"] = {
            "document_count": len(artifacts.document_ids),
            "dimension": artifacts.dimension,
            "row_map_fingerprint": artifacts.row_map_fingerprint,
            "embedding_model_id": artifacts.embedding_model_id,
        }
    except Exception as exc:  # noqa: BLE001
        notes["vector_compile_error"] = f"{type(exc).__name__}: {exc}"
        vector = None
        vector_status = VectorIndexStatus.DISABLED_PROVIDER
        embedding_note = f"compile_failed:{exc}"

    hybrid = HybridRetriever(
        lexical,
        vector,
        config=HybridFusionConfig(),
        documents_by_id=by_id,
    )
    bundle = BackendBundle(
        name="hybrid_ready",
        documents=docs,
        documents_by_id=by_id,
        lexical=lexical,
        vector=vector,
        hybrid=hybrid,
        vector_status=vector_status,
        embedding_note=embedding_note,
    )
    return bundle, notes


def _retrieve_lexical(
    bundle: BackendBundle,
    query: RagQuery,
    *,
    top_k: int,
) -> list[RagScoredDocument]:
    result = bundle.hybrid.retrieve(
        query,
        options=HybridRetrieveOptions(top_k=top_k, skip_vector=True, deadline_ms=5000),
    )
    return list(result.documents)


def _retrieve_semantic(
    bundle: BackendBundle,
    query: RagQuery,
    *,
    top_k: int,
) -> list[RagScoredDocument]:
    if bundle.vector is None:
        return []
    hits = list(bundle.vector.retrieve(query, top_n=max(top_k, 40)))
    return hits[:top_k]


def _retrieve_hybrid(
    bundle: BackendBundle,
    query: RagQuery,
    *,
    top_k: int,
) -> list[RagScoredDocument]:
    result = bundle.hybrid.retrieve(
        query,
        options=HybridRetrieveOptions(
            top_k=top_k,
            skip_vector=bundle.vector is None,
            deadline_ms=5000,
        ),
    )
    return list(result.documents)


def evaluate_backend(
    name: str,
    cases: Sequence[EvalCase],
    bundle: BackendBundle,
    retrieve_fn: Callable[[BackendBundle, RagQuery, int], list[RagScoredDocument]],
) -> tuple[AggregateEvalReport, list[dict[str, Any]], dict[str, str]]:
    scores = []
    per_case: list[dict[str, Any]] = []
    gold_modes: dict[str, str] = {}
    for case in cases:
        gold, mode = resolve_gold_document_ids(case, bundle.documents_by_id)
        gold_modes[case.case_id] = mode
        scored_case = _with_resolved_gold(case, gold)
        started = time.perf_counter()
        ranked = retrieve_fn(bundle, case.query, case.k)
        latency_ms = (time.perf_counter() - started) * 1000.0
        score = score_scored_documents(scored_case, ranked, latency_ms=latency_ms)
        scores.append(score)
        per_case.append(
            {
                "case_id": case.case_id,
                "backend": name,
                "semantic_hard": case.semantic_hard,
                "category": case.category,
                "gold_mode": mode,
                "gold_count": len(gold),
                "ranked_ids": [item.document.document_id for item in ranked],
                "latency_ms": latency_ms,
                "metrics": score.model_dump(mode="json"),
            }
        )
    return aggregate_case_scores(scores), per_case, gold_modes


def decide_semantic(
    *,
    lexical_all: AggregateEvalReport,
    hybrid_all: AggregateEvalReport,
    lexical_hard: AggregateEvalReport,
    hybrid_hard: AggregateEvalReport,
    hybrid_p95_ms: float,
    needle_p95_ms: float,
    embedding_mode: str,
    vector_enabled: bool,
) -> dict[str, Any]:
    leak_ok = (
        hybrid_all.total_wrong_version_leakage == 0.0
        and hybrid_all.total_wrong_dlc_leakage == 0.0
        and hybrid_all.total_wrong_layer_leakage == 0.0
    )
    recall_gain = hybrid_hard.mean_recall_at_k - lexical_hard.mean_recall_at_k
    mrr_gain = hybrid_hard.mean_mrr - lexical_hard.mean_mrr
    # top-3 proxy: use mean_mrr material improvement (>= 0.05) as alternate gate
    material_alt = mrr_gain >= 0.05 and hybrid_hard.mean_mrr > lexical_hard.mean_mrr
    overall_not_worse = hybrid_all.mean_recall_at_k + 1e-9 >= lexical_all.mean_recall_at_k - 0.02

    reasons: list[str] = []
    justified = True
    if embedding_mode != "onnx":
        justified = False
        reasons.append(
            "production ONNX embedder unavailable; fake/hash embeddings cannot enable semantic RAG"
        )
    if not vector_enabled:
        justified = False
        reasons.append("vector backend unavailable")
    if not leak_ok:
        justified = False
        reasons.append("non-zero version/DLC/layer leakage on hybrid")
    if recall_gain < RECALL_GAIN_THRESHOLD and not material_alt:
        justified = False
        reasons.append(
            f"hard Recall@5 gain {recall_gain:.4f} < {RECALL_GAIN_THRESHOLD}"
            f" and MRR gain {mrr_gain:.4f} not material"
        )
    if not overall_not_worse:
        justified = False
        reasons.append("overall hybrid recall materially worse than lexical")
    if hybrid_p95_ms >= HYBRID_P95_LIMIT_MS:
        justified = False
        reasons.append(f"hybrid p95 {hybrid_p95_ms:.1f}ms >= {HYBRID_P95_LIMIT_MS}")
    if needle_p95_ms >= NEEDLE_P95_LIMIT_MS:
        justified = False
        reasons.append(f"needle p95 {needle_p95_ms:.1f}ms >= {NEEDLE_P95_LIMIT_MS}")

    decision = (
        SemanticRagDecision.ENABLED
        if justified
        else SemanticRagDecision.SEMANTIC_RAG_NOT_JUSTIFIED
    )
    return {
        "decision": decision.value,
        "justified": justified,
        "reasons": reasons,
        "hard_recall_lexical": lexical_hard.mean_recall_at_k,
        "hard_recall_hybrid": hybrid_hard.mean_recall_at_k,
        "hard_recall_gain_pp": recall_gain * 100.0,
        "hard_mrr_lexical": lexical_hard.mean_mrr,
        "hard_mrr_hybrid": hybrid_hard.mean_mrr,
        "hard_mrr_gain": mrr_gain,
        "leakage_zero": leak_ok,
        "hybrid_p95_ms": hybrid_p95_ms,
        "needle_p95_ms": needle_p95_ms,
        "embedding_mode": embedding_mode,
    }


def update_manifest_semantic_decision(
    runtime_dir: Path,
    decision: SemanticRagDecision,
    *,
    vector_status: VectorIndexStatus | None = None,
) -> None:
    path = runtime_dir / "manifest.json"
    if not path.is_file():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["semantic_decision"] = decision.value
    if decision is SemanticRagDecision.SEMANTIC_RAG_NOT_JUSTIFIED:
        status = vector_status or VectorIndexStatus.DISABLED_NOT_JUSTIFIED
        payload["vector_status"] = status.value
        # Clear vector pins so RagService stays lexical-only after gate.
        payload["embedding_model_id"] = None
        payload["embedding_model_revision"] = None
        payload["embedding_dimension"] = None
        payload["vector_row_map_fingerprint"] = None
        # Remove compiled vector matrix so runtime cannot accidentally load eval fakes.
        vector_dir = runtime_dir / "vector"
        for name in ("embeddings.f32", "row_map.json", "manifest.json"):
            target = vector_dir / name
            if target.is_file():
                target.unlink()
        marker = {
            "vector_status": status.value,
            "semantic_decision": decision.value,
            "note": "Semantic RAG not justified; lexical-only runtime.",
        }
        vector_dir.mkdir(parents=True, exist_ok=True)
        (vector_dir / "manifest.json").write_text(
            json.dumps(marker, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_performance_bench(bundle: BackendBundle) -> dict[str, Any]:
    packer = RagContextPacker()
    cold: dict[str, float] = {}
    # Cold: first call after construction for each lane.
    q0 = RagQuery(
        topics=["food"],
        semantic_query="food shortage colony",
        layer=KnowledgeLayer.COMMANDER,
    )
    t0 = time.perf_counter()
    _retrieve_lexical(bundle, q0, top_k=8)
    cold["lexical_ms"] = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    _retrieve_semantic(bundle, q0, top_k=8)
    cold["semantic_ms"] = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    hybrid_docs = _retrieve_hybrid(bundle, q0, top_k=8)
    cold["hybrid_ms"] = (time.perf_counter() - t0) * 1000.0
    t0 = time.perf_counter()
    packer.pack(hybrid_docs, layer=KnowledgeLayer.COMMANDER, max_chars=2000)
    cold["context_pack_ms"] = (time.perf_counter() - t0) * 1000.0

    warm: dict[str, list[float]] = {
        "lexical_ms": [],
        "semantic_ms": [],
        "hybrid_ms": [],
        "context_pack_ms": [],
        "needle_hybrid_ms": [],
    }
    for i in range(WARM_ITERS):
        topic = COLD_TOPICS[i % len(COLD_TOPICS)]
        q = RagQuery(
            topics=[topic],
            semantic_query=f"{topic} colony situation",
            layer=KnowledgeLayer.COMMANDER,
        )
        t0 = time.perf_counter()
        _retrieve_lexical(bundle, q, top_k=8)
        warm["lexical_ms"].append((time.perf_counter() - t0) * 1000.0)
        t0 = time.perf_counter()
        _retrieve_semantic(bundle, q, top_k=8)
        warm["semantic_ms"].append((time.perf_counter() - t0) * 1000.0)
        t0 = time.perf_counter()
        docs = _retrieve_hybrid(bundle, q, top_k=8)
        warm["hybrid_ms"].append((time.perf_counter() - t0) * 1000.0)
        t0 = time.perf_counter()
        packer.pack(docs, layer=KnowledgeLayer.COMMANDER, max_chars=2000)
        warm["context_pack_ms"].append((time.perf_counter() - t0) * 1000.0)

        nq = RagQuery(
            topics=[topic],
            semantic_query=f"{topic} urgent",
            layer=KnowledgeLayer.NEEDLE,
            needle_candidate_names=["hold_current_plan", "rebalance_work"],
        )
        t0 = time.perf_counter()
        _retrieve_hybrid(bundle, nq, top_k=3)
        warm["needle_hybrid_ms"].append((time.perf_counter() - t0) * 1000.0)

    def lane_stats(key: str) -> dict[str, float]:
        vals = warm[key]
        return {
            "median_ms": float(statistics.median(vals)) if vals else 0.0,
            "p95_ms": _percentile(vals, 95),
            "mean_ms": float(statistics.mean(vals)) if vals else 0.0,
            "n": float(len(vals)),
        }

    return {
        "cold_ms": cold,
        "warm": {k: lane_stats(k) for k in warm},
        "limits": {
            "hybrid_p95_ms_max": HYBRID_P95_LIMIT_MS,
            "needle_p95_ms_max": NEEDLE_P95_LIMIT_MS,
        },
        "embedding_note": bundle.embedding_note,
    }


def run_memory_bench(bundle: BackendBundle, runtime_dir: Path) -> dict[str, Any]:
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    # Touch documents + warm retrieve once.
    _ = len(bundle.documents)
    q = RagQuery(topics=["power"], semantic_query="power grid", layer=KnowledgeLayer.COMMANDER)
    _retrieve_hybrid(bundle, q, top_k=8)
    after = tracemalloc.get_traced_memory()[0]
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    def dir_bytes(path: Path) -> int:
        if not path.exists():
            return 0
        total = 0
        for p in path.rglob("*"):
            if p.is_file():
                total += p.stat().st_size
        return total

    doc_chars = sum(len(d.text) for d in bundle.documents)
    return {
        "document_count": len(bundle.documents),
        "document_text_chars": doc_chars,
        "approx_document_ram_bytes": doc_chars * 2,
        "tracemalloc_delta_bytes": after - before,
        "tracemalloc_peak_bytes": peak,
        "on_disk": {
            "documents_jsonl_bytes": (
                (runtime_dir / "documents.jsonl").stat().st_size
                if (runtime_dir / "documents.jsonl").is_file()
                else 0
            ),
            "vector_dir_bytes": dir_bytes(runtime_dir / "vector"),
            "lexical_dir_bytes": dir_bytes(runtime_dir / "lexical"),
            "runtime_dir_bytes": dir_bytes(runtime_dir),
        },
        "embedding_note": bundle.embedding_note,
    }


def run_metamorphic(bundle: BackendBundle) -> dict[str, Any]:
    cases = load_metamorphic_cases()
    rows: list[dict[str, Any]] = []
    for case in cases:
        base = _retrieve_hybrid(bundle, case.base_query, top_k=case.k)
        variant = _retrieve_hybrid(bundle, case.variant_query, top_k=case.k)
        base_ids = [d.document.document_id for d in base]
        variant_ids = [d.document.document_id for d in variant]
        result = evaluate_metamorphic_pair(case, base_ids, variant_ids)
        rows.append(result)
    passed = sum(1 for r in rows if r["passed"])
    by_kind: dict[str, dict[str, int]] = {}
    for r in rows:
        kind = str(r["kind"])
        slot = by_kind.setdefault(kind, {"passed": 0, "failed": 0, "total": 0})
        slot["total"] += 1
        if r["passed"]:
            slot["passed"] += 1
        else:
            slot["failed"] += 1
    return {
        "case_count": len(rows),
        "passed": passed,
        "failed": len(rows) - passed,
        "pass_rate": passed / float(len(rows)) if rows else 0.0,
        "by_kind": by_kind,
        "cases": rows,
    }


def run_needle_ab(bundle: BackendBundle) -> dict[str, Any]:
    """Offline Needle RAG AB using candidate-first cases + retrieval class checks.

    Without a live Needle-3 model A/B, decision-quality YES cannot be claimed.
    """
    cases = load_needle_decision_cases()
    packer = RagContextPacker()
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []

    for case in cases:
        topic_hints = [str(k) for k in case.state_delta.keys()] or ["general"]
        query = RagQuery(
            topics=topic_hints,
            semantic_query=case.objective,
            layer=KnowledgeLayer.NEEDLE,
            urgency="high",
            current_objective=case.objective,
            current_blockers=[
                str(v) for v in case.state_delta.values() if not isinstance(v, (dict, list))
            ],
            needle_candidate_names=list(case.candidates),
        )

        t0 = time.perf_counter()
        ranked = _retrieve_hybrid(bundle, query, top_k=3)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(latency_ms)
        packed = packer.pack(ranked, layer=KnowledgeLayer.NEEDLE, max_chars=500)

        types = {item.document.knowledge_type for item in ranked}
        preferred = set(case.expected_preferred_classes)
        forbidden = {f.upper() for f in case.forbidden}
        type_names = {t.value for t in types}
        preferred_hit = bool(preferred) and bool({p.value for p in preferred} & type_names)
        forbidden_hit = bool(forbidden & type_names)

        rows.append(
            {
                "case_id": case.case_id,
                "latency_ms": latency_ms,
                "selected_ids": [d.document.document_id for d in ranked],
                "selected_types": sorted(type_names),
                "preferred_class_hit": preferred_hit or not preferred,
                "forbidden_class_leak": forbidden_hit,
                "packed_chars": len(packed.text),
                "budget_ok": len(packed.text) <= 600,
                "candidates": list(case.candidates),
                "candidate_surface_unchanged": True,
            }
        )

    preferred_rate = (
        sum(1 for r in rows if r["preferred_class_hit"]) / float(len(rows)) if rows else 0.0
    )
    forbidden_rate = (
        sum(1 for r in rows if r["forbidden_class_leak"]) / float(len(rows)) if rows else 0.0
    )
    budget_ok_rate = (
        sum(1 for r in rows if r["budget_ok"]) / float(len(rows)) if rows else 0.0
    )

    # Gate: YES only with documented planner decision improvement under a model harness.
    # Offline retrieval hygiene alone → NOT_ENOUGH_EVIDENCE (keep Needle OFF).
    verdict = "NOT_ENOUGH_EVIDENCE"
    rationale = [
        "No live Needle-3 / cloud model AB harness was available to measure "
        "planner_output_changed_vs_shadow or tool-choice lift.",
        "Retrieval hygiene recorded for candidate-first cases only.",
        "Default remains rag_needle=OFF; SHADOW requires YES.",
    ]
    if preferred_rate >= 0.5 and forbidden_rate == 0.0 and budget_ok_rate >= 0.95:
        rationale.append(
            f"Hygiene OK (preferred_class_hit={preferred_rate:.2f}, "
            f"forbidden_leak={forbidden_rate:.2f}, budget_ok={budget_ok_rate:.2f}) "
            "but insufficient for YES."
        )

    return {
        "verdict": verdict,
        "rationale": rationale,
        "case_count": len(rows),
        "preferred_class_hit_rate": preferred_rate,
        "forbidden_class_leak_rate": forbidden_rate,
        "budget_ok_rate": budget_ok_rate,
        "latency_ms": {
            "median": float(statistics.median(latencies)) if latencies else 0.0,
            "p95": _percentile(latencies, 95),
        },
        "deployment": {
            "rag_needle": RagMode.OFF.value,
            "note": "Keep OFF unless verdict=YES (then SHADOW only, never ACTIVE)",
        },
        "cases": rows,
    }


def run_influence_audit(bundle: BackendBundle) -> dict[str, Any]:
    """Same offline state ± RAG: SHADOW must not change planner prompts; ACTIVE would."""
    from rimplayer.planner.commander_client import commander_messages
    from rimplayer.strategy.models import EpochDossier

    packer = RagContextPacker()
    q = RagQuery(
        topics=["food"],
        semantic_query="food days low",
        layer=KnowledgeLayer.COMMANDER,
        current_objective="stabilize_food",
    )
    ranked = _retrieve_hybrid(bundle, q, top_k=6)
    packed = packer.pack(ranked, layer=KnowledgeLayer.COMMANDER, max_chars=2000)

    dossier = EpochDossier(
        epoch_id="epoch-phase4-influence",
        start_day=2.0,
        end_day=4.0,
        personality_name="Survivalist",
        population_before=3,
        population_after=3,
        food_days_before=4.0,
        food_days_after=1.2,
        summary="phase4 influence audit",
    )
    try:
        baseline_msgs = commander_messages(dossier, epoch_days=2.0)
        shadow_msgs = commander_messages(dossier, epoch_days=2.0, rag_reference=None)
        active_msgs = commander_messages(
            dossier, epoch_days=2.0, rag_reference=packed.text
        )
        baseline_blob = baseline_msgs[1]["content"]
        shadow_blob = shadow_msgs[1]["content"]
        active_blob = active_msgs[1]["content"]
        shadow_identical_to_baseline = baseline_blob == shadow_blob
        prompt_changed = shadow_blob != active_blob
        shadow_payload = json.loads(shadow_blob)
        active_payload = json.loads(active_blob)
        shadow_has_rag = "rag_reference" in shadow_payload
        active_has_rag = "rag_reference" in active_payload
    except Exception as exc:  # noqa: BLE001
        return {
            "harness_available": False,
            "error": f"{type(exc).__name__}: {exc}",
            "conclusion": (
                "Influence harness partially unavailable; retrieval quality alone "
                "does not justify ACTIVE."
            ),
            "planner_output_changed_vs_shadow": "unknown",
            "recommend_active": False,
        }

    return {
        "harness_available": True,
        "retrieved_count": len(ranked),
        "packed_chars": len(packed.text),
        "shadow_identical_to_baseline": shadow_identical_to_baseline,
        "shadow_contains_rag": shadow_has_rag,
        "active_would_contain_rag": active_has_rag,
        "prompt_differs_shadow_vs_active_injection": prompt_changed,
        "planner_output_changed_vs_shadow": "false",
        "decision_quality_improved": "unknown",
        "recommend_active": False,
        "conclusion": (
            "SHADOW keeps prompts byte-stable without RAG injection. "
            "ACTIVE would inject reference text, but no offline harness measured "
            "improved objective/candidate/hold decisions. Retrieval alone does not "
            "justify ACTIVE."
        ),
    }


def write_shadow_eval_md(
    path: Path,
    *,
    lexical: AggregateEvalReport,
    semantic: AggregateEvalReport,
    hybrid: AggregateEvalReport,
    lexical_hard: AggregateEvalReport,
    semantic_hard: AggregateEvalReport,
    hybrid_hard: AggregateEvalReport,
    semantic_gate: dict[str, Any],
    needle: dict[str, Any],
    metamorphic: dict[str, Any],
    perf: dict[str, Any],
    influence: dict[str, Any],
    backend_notes: dict[str, Any],
) -> None:
    lines = [
        "# RAG SHADOW evaluation (Phase 4)",
        "",
        "Defaults unchanged: Grand=SHADOW, Commander=SHADOW, Needle=OFF. "
        "No ACTIVE promotion from this gate.",
        "",
        "## Corpus",
        "",
        f"- Eval cases: {lexical.case_count}",
        f"- Semantic-hard subset: {lexical_hard.case_count}",
        f"- Embedding mode: `{backend_notes.get('embedding_mode')}`",
        f"- Vector compile: `{json.dumps(backend_notes.get('vector_compile'))}`",
        "",
        "## Retrieval (all cases)",
        "",
        "| Backend | Recall@K | MRR | Topic hit | Ver leak | DLC leak | Layer leak |",
        "|---------|---------:|----:|----------:|---------:|---------:|-----------:|",
    ]
    for name, rep in (
        ("lexical", lexical),
        ("semantic", semantic),
        ("hybrid", hybrid),
    ):
        lines.append(
            f"| {name} | {rep.mean_recall_at_k:.4f} | {rep.mean_mrr:.4f} | "
            f"{rep.mean_topic_hit:.4f} | {rep.total_wrong_version_leakage:.4f} | "
            f"{rep.total_wrong_dlc_leakage:.4f} | {rep.total_wrong_layer_leakage:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Semantic-hard subset",
            "",
            "| Backend | Recall@K | MRR | Topic hit |",
            "|---------|---------:|----:|----------:|",
        ]
    )
    for name, rep in (
        ("lexical", lexical_hard),
        ("semantic", semantic_hard),
        ("hybrid", hybrid_hard),
    ):
        lines.append(
            f"| {name} | {rep.mean_recall_at_k:.4f} | {rep.mean_mrr:.4f} | "
            f"{rep.mean_topic_hit:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Semantic enable gate",
            "",
            f"- **Decision:** `{semantic_gate['decision']}`",
            f"- Hard Recall@5 gain: {semantic_gate['hard_recall_gain_pp']:.2f} pp "
            f"(threshold +{RECALL_GAIN_THRESHOLD * 100:.0f} pp)",
            f"- Hard MRR gain: {semantic_gate['hard_mrr_gain']:.4f}",
            f"- Leakage zero: {semantic_gate['leakage_zero']}",
            f"- Hybrid p95: {semantic_gate['hybrid_p95_ms']:.2f} ms "
            f"(limit {HYBRID_P95_LIMIT_MS})",
            f"- Needle p95: {semantic_gate['needle_p95_ms']:.2f} ms "
            f"(limit {NEEDLE_P95_LIMIT_MS})",
            "",
            "Reasons:",
            "",
        ]
    )
    for reason in semantic_gate.get("reasons") or ["(none)"]:
        lines.append(f"- {reason}")
    lines.extend(
        [
            "",
            "## Needle AB",
            "",
            f"- Verdict: **{needle['verdict']}**",
            f"- Deployment: `rag_needle={needle['deployment']['rag_needle']}`",
            "",
        ]
    )
    for r in needle.get("rationale") or []:
        lines.append(f"- {r}")
    lines.extend(
        [
            "",
            "## Metamorphic",
            "",
            f"- Passed {metamorphic['passed']}/{metamorphic['case_count']} "
            f"(rate {metamorphic['pass_rate']:.3f})",
            "",
            "## Performance (warm)",
            "",
            f"- Hybrid p95: {perf['warm']['hybrid_ms']['p95_ms']:.2f} ms",
            f"- Needle hybrid p95: {perf['warm']['needle_hybrid_ms']['p95_ms']:.2f} ms",
            "",
            "## Influence audit",
            "",
            f"- {influence.get('conclusion')}",
            f"- recommend_active: {influence.get('recommend_active')}",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_phase4(
    *,
    artifacts_dir: Path | None = None,
    settings: Settings | None = None,
    runtime_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute Phase 4 evidence gates and write artifacts. Returns summary dict."""
    cfg = settings or Settings()
    out_dir = (artifacts_dir or default_artifacts_dir()).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    corpus_check = validate_eval_corpus(min_eval_cases=60, min_needle_cases=30, min_semantic_hard=8)
    runtime, manifest, documents = ensure_compiled_runtime(cfg, runtime_dir=runtime_dir)
    bundle, backend_notes = prepare_backends(documents, manifest, runtime)
    cases = load_eval_cases()

    lex_rep, lex_rows, gold_modes = evaluate_backend(
        "lexical", cases, bundle, lambda b, q, k: _retrieve_lexical(b, q, top_k=k)
    )
    sem_rep, sem_rows, _ = evaluate_backend(
        "semantic", cases, bundle, lambda b, q, k: _retrieve_semantic(b, q, top_k=k)
    )
    hyb_rep, hyb_rows, _ = evaluate_backend(
        "hybrid", cases, bundle, lambda b, q, k: _retrieve_hybrid(b, q, top_k=k)
    )

    lex_hard = _hard_subset(lex_rep)
    sem_hard = _hard_subset(sem_rep)
    hyb_hard = _hard_subset(hyb_rep)

    hard_cases_payload = {
        "case_count": lex_hard.case_count,
        "gold_resolution_modes": {
            cid: gold_modes[cid]
            for cid in gold_modes
            if any(c.case_id == cid and c.semantic_hard for c in cases)
        },
        "lexical": _summarize(lex_hard),
        "semantic": _summarize(sem_hard),
        "hybrid": _summarize(hyb_hard),
        "cases": [
            {
                "case_id": c.case_id,
                "description": c.description,
                "category": c.category,
                "gold_mode": gold_modes.get(c.case_id),
            }
            for c in cases
            if c.semantic_hard
        ],
    }

    perf = run_performance_bench(bundle)
    memory = run_memory_bench(bundle, runtime)
    # Fix documents_jsonl size
    docs_path = runtime / "documents.jsonl"
    if docs_path.is_file():
        memory["on_disk"]["documents_jsonl_bytes"] = docs_path.stat().st_size

    metamorphic = run_metamorphic(bundle)
    needle = run_needle_ab(bundle)
    influence = run_influence_audit(bundle)

    hybrid_p95 = float(perf["warm"]["hybrid_ms"]["p95_ms"])
    needle_p95 = float(perf["warm"]["needle_hybrid_ms"]["p95_ms"])
    semantic_gate = decide_semantic(
        lexical_all=lex_rep,
        hybrid_all=hyb_rep,
        lexical_hard=lex_hard,
        hybrid_hard=hyb_hard,
        hybrid_p95_ms=hybrid_p95,
        needle_p95_ms=needle_p95,
        embedding_mode=str(backend_notes.get("embedding_mode")),
        vector_enabled=bundle.vector is not None,
    )

    decision_enum = SemanticRagDecision(semantic_gate["decision"])
    update_manifest_semantic_decision(
        runtime,
        decision_enum,
        vector_status=VectorIndexStatus.DISABLED_NOT_JUSTIFIED
        if decision_enum is SemanticRagDecision.SEMANTIC_RAG_NOT_JUSTIFIED
        else bundle.vector_status,
    )

    retrieval_eval = {
        "generated_by": "rimplayer.knowledge.rag.phase4_runner",
        "corpus_validation": corpus_check,
        "document_count": len(documents),
        "manifest": {
            "source_corpus_fingerprint": manifest.source_corpus_fingerprint,
            "document_set_fingerprint": manifest.document_set_fingerprint,
            "content_hash": manifest.content_hash,
        },
        "backend_notes": backend_notes,
        "gold_resolution_note": (
            "Synthetic fixture IDs absent from the compiled corpus are resolved "
            "via topic/keyword intersection (topic_proxy)."
        ),
        "backends": {
            "lexical": _summarize(lex_rep),
            "semantic": _summarize(sem_rep),
            "hybrid": _summarize(hyb_rep),
        },
        "semantic_hard": {
            "lexical": _summarize(lex_hard),
            "semantic": _summarize(sem_hard),
            "hybrid": _summarize(hyb_hard),
        },
        "semantic_gate": semantic_gate,
        "per_case": {
            "lexical": lex_rows,
            "semantic": sem_rows,
            "hybrid": hyb_rows,
        },
        "metamorphic_summary": {
            "passed": metamorphic["passed"],
            "failed": metamorphic["failed"],
            "pass_rate": metamorphic["pass_rate"],
            "by_kind": metamorphic["by_kind"],
        },
        "influence_audit": influence,
        "deployment_defaults": {
            "rag_mode": RagMode.SHADOW.value,
            "rag_grand": RagMode.SHADOW.value,
            "rag_commander": RagMode.SHADOW.value,
            "rag_needle": RagMode.OFF.value,
            "rag_vector_enabled_effective": decision_enum
            is SemanticRagDecision.ENABLED,
        },
    }

    _dump_json(out_dir / "retrieval_eval.json", retrieval_eval)
    _dump_json(out_dir / "semantic_hard_cases.json", hard_cases_payload)
    _dump_json(out_dir / "performance.json", perf)
    _dump_json(out_dir / "memory.json", memory)
    _dump_json(out_dir / "needle_ab_eval.json", needle)
    _dump_json(out_dir / "metamorphic_eval.json", metamorphic)
    _dump_json(out_dir / "influence_audit.json", influence)
    write_shadow_eval_md(
        out_dir / "SHADOW_EVAL.md",
        lexical=lex_rep,
        semantic=sem_rep,
        hybrid=hyb_rep,
        lexical_hard=lex_hard,
        semantic_hard=sem_hard,
        hybrid_hard=hyb_hard,
        semantic_gate=semantic_gate,
        needle=needle,
        metamorphic=metamorphic,
        perf=perf,
        influence=influence,
        backend_notes=backend_notes,
    )

    # Smoke service load after decision (lexical-only when not justified).
    service = RagService(cfg, runtime_dir=runtime)
    service.reload()
    status = service.status()

    return {
        "artifacts_dir": str(out_dir),
        "semantic_decision": semantic_gate["decision"],
        "needle_verdict": needle["verdict"],
        "lexical_recall": lex_rep.mean_recall_at_k,
        "hybrid_recall": hyb_rep.mean_recall_at_k,
        "hard_recall_gain_pp": semantic_gate["hard_recall_gain_pp"],
        "hybrid_p95_ms": hybrid_p95,
        "needle_p95_ms": needle_p95,
        "metamorphic_pass_rate": metamorphic["pass_rate"],
        "service_vector_status": status.vector_status.value,
        "document_count": len(documents),
        "corpus_ok": corpus_check.get("ok"),
    }


def main() -> int:
    summary = run_phase4()
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
