"""RAG CLI: status|compile|query|eval|smoke (read-only; never mutates game APIs)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.knowledge.rag.compiler import compile_rag_documents
from rimplayer.knowledge.rag.eval import load_eval_cases
from rimplayer.knowledge.rag.models import RagQuery
from rimplayer.knowledge.rag.service import RagService, default_rag_runtime_dir


def register_rag_subcommands(rag_parser: argparse.ArgumentParser) -> None:
    """Attach status|compile|query|eval|smoke under an existing ``rag`` parser."""
    sub = rag_parser.add_subparsers(dest="rag_command", required=True)

    sub.add_parser("status", help="Show RAG mode, fingerprints, vector status")

    compile_p = sub.add_parser("compile", help="Compile RAG documents into runtime/knowledge/rag")
    compile_p.add_argument("--root", type=Path, default=None, help="Source KB root")
    compile_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: runtime/knowledge/rag)",
    )

    query_p = sub.add_parser("query", help="Hybrid retrieve with lane scores/bonuses/reasons")
    query_p.add_argument(
        "--layer",
        required=True,
        choices=[
            layer.value.lower()
            for layer in KnowledgeLayer
            if layer != KnowledgeLayer.REFLEX
        ],
        help="GRAND|COMMANDER|NEEDLE",
    )
    query_p.add_argument("--topic", action="append", default=None, help="Topic (repeatable)")
    query_p.add_argument("--query", dest="semantic_query", default="", help="Semantic query text")
    query_p.add_argument("--biome", default=None)
    query_p.add_argument("--phase", dest="colony_phase", default=None)
    query_p.add_argument("--objective", default=None)
    query_p.add_argument("--blocker", action="append", default=None)
    query_p.add_argument("--candidate", action="append", default=None, help="Needle candidate name")
    query_p.add_argument("--top-k", type=int, default=None)
    query_p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    eval_p = sub.add_parser("eval", help="Validate eval corpus (full metrics in Phase 4)")
    eval_p.add_argument(
        "--cases",
        type=Path,
        default=None,
        help="Eval cases JSON (default: tests/rag/eval_cases.json)",
    )

    sub.add_parser("smoke", help="Smoke retrieve a few topics; lexical fallback OK")


def _parse_layer(raw: str) -> KnowledgeLayer:
    return KnowledgeLayer(raw.strip().upper())


def _runtime(settings: Any, override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser().resolve()
    return default_rag_runtime_dir(settings)


def _cmd_status(settings: Any, out: TextIO) -> int:
    service = RagService(settings)
    service.reload()
    status = service.status()
    out.write(f"mode: {status.mode}\n")
    out.write(f"loaded: {status.loaded}\n")
    out.write(f"documents: {status.document_count}\n")
    out.write(f"lexical_ok: {status.lexical_ok}\n")
    out.write(f"vector_status: {status.vector_status.value}\n")
    out.write(f"source_corpus_fingerprint: {status.source_corpus_fingerprint or '-'}\n")
    out.write(f"document_set_fingerprint: {status.document_set_fingerprint or '-'}\n")
    if status.load_error:
        out.write(f"load_error: {status.load_error}\n")
    for note in status.notes:
        out.write(f"note: {note}\n")
    return 0


def _cmd_compile(ns: Any, settings: Any, out: TextIO) -> int:
    out_dir = _runtime(settings, getattr(ns, "out", None))
    try:
        from rimplayer.knowledge.diagnostics import resolve_kb_root

        root = resolve_kb_root(settings, getattr(ns, "root", None))
        manifest = compile_rag_documents(root, out_dir)
    except Exception as exc:  # noqa: BLE001
        out.write(f"ERROR: RAG compile failed: {type(exc).__name__}: {exc}\n")
        return 2
    out.write(f"compiled_documents: {manifest.document_count}\n")
    out.write(f"output: {out_dir}\n")
    out.write(f"source_corpus_fingerprint: {manifest.source_corpus_fingerprint}\n")
    out.write(f"document_set_fingerprint: {manifest.document_set_fingerprint}\n")
    out.write(f"content_hash: {manifest.content_hash}\n")
    return 0


def _format_scored(i: int, scored: Any) -> str:
    doc = scored.document
    scores = scored.scores
    reasons = ", ".join(scores.reasons) if scores.reasons else "-"
    sources = ",".join(doc.source_ids) if doc.source_ids else "-"
    return (
        f"{i}. {doc.document_id} [{doc.knowledge_type.value}] "
        f"final={scores.final:.3f} lex={scores.lexical:.3f} sem={scores.semantic:.3f} "
        f"meta={scores.metadata:.3f} conf={scores.confidence:.3f} "
        f"layer={scores.layer:.3f} phase={scores.phase:.3f} "
        f"recency_pen={scores.recency_penalty:.3f} "
        f"reasons=[{reasons}] sources=[{sources}] title={doc.title!r}"
    )


def _cmd_query(ns: Any, settings: Any, out: TextIO) -> int:
    layer = _parse_layer(ns.layer)
    query = RagQuery(
        topics=list(ns.topic or []) or ["general"],
        semantic_query=str(ns.semantic_query or "").strip()
        or " ".join(ns.topic or [])
        or "colony status",
        layer=layer,
        phase=ns.colony_phase,
        biome=ns.biome,
        current_objective=ns.objective,
        current_blockers=list(ns.blocker or []),
        needle_candidate_names=list(ns.candidate or []),
    )
    service = RagService(settings)
    service.reload()
    result = service.retrieve(query, top_k=ns.top_k)
    diag = result.diagnostics
    if ns.json:
        payload = {
            "retrieval_id": result.retrieval_id,
            "query": query.model_dump(mode="json"),
            "diagnostics": diag.model_dump(mode="json"),
            "documents": [
                {
                    "document_id": item.document.document_id,
                    "title": item.document.title,
                    "knowledge_type": item.document.knowledge_type.value,
                    "source_ids": list(item.document.source_ids),
                    "scores": item.scores.model_dump(mode="json"),
                    "rank": item.rank,
                }
                for item in result.documents
            ],
        }
        out.write(json.dumps(payload, indent=2) + "\n")
        return 0

    out.write(f"layer: {layer.value}\n")
    out.write(f"mode: {diag.mode}\n")
    out.write(f"filters: biome={query.biome or '-'} phase={query.phase or '-'} "
              f"dlc={','.join(query.active_dlcs)} version={query.version}\n")
    out.write(
        f"candidates: lexical={diag.lexical_candidate_count} "
        f"vector={diag.vector_candidate_count} selected={diag.selected_count}\n"
    )
    out.write(f"vector_status: {diag.vector_status.value}\n")
    if diag.latency_ms is not None:
        out.write(f"latency_ms: {diag.latency_ms:.1f}\n")
    if diag.failure_category:
        out.write(f"failure_category: {diag.failure_category}\n")
    if not result.documents:
        out.write("No hits.\n")
        return 0
    for i, scored in enumerate(result.documents, start=1):
        out.write(_format_scored(i, scored) + "\n")
    return 0


def _cmd_eval(ns: Any, settings: Any, out: TextIO) -> int:
    cases_path = getattr(ns, "cases", None)
    if cases_path is None:
        cases_path = Path("tests/rag/eval_cases.json")
    path = Path(cases_path)
    if not path.is_file():
        out.write(f"eval corpus missing: {path}\n")
        return 2
    try:
        cases = load_eval_cases(path)
    except Exception as exc:  # noqa: BLE001
        out.write(f"ERROR: eval corpus invalid: {type(exc).__name__}: {exc}\n")
        return 2
    out.write(f"eval_cases: {len(cases)}\n")
    try:
        from rimplayer.knowledge.rag.phase4_runner import run_phase4

        summary = run_phase4(settings=settings)
    except Exception as exc:  # noqa: BLE001
        out.write(f"ERROR: phase4 eval failed: {type(exc).__name__}: {exc}\n")
        return 2
    out.write(f"semantic_decision: {summary.get('semantic_decision')}\n")
    out.write(f"needle_verdict: {summary.get('needle_verdict')}\n")
    out.write(f"hard_recall_gain_pp: {summary.get('hard_recall_gain_pp')}\n")
    out.write(f"hybrid_p95_ms: {summary.get('hybrid_p95_ms')}\n")
    out.write(f"artifacts: {summary.get('artifacts_dir')}\n")
    return 0


def _cmd_smoke(settings: Any, out: TextIO) -> int:
    topics = ("food", "medical", "power", "temperature", "combat")
    service = RagService(settings)
    service.reload()
    nonempty = 0
    for topic in topics:
        query = RagQuery(
            topics=[topic],
            semantic_query=f"{topic} colony situation",
            layer=KnowledgeLayer.COMMANDER,
        )
        result = service.retrieve(query, top_k=5)
        count = len(result.documents)
        flag = "nonempty" if count > 0 else "empty"
        if count > 0:
            nonempty += 1
        out.write(f"{topic}: {count} hits ({flag})\n")
    status = service.status()
    out.write(f"smoke_topics_nonempty: {nonempty}/{len(topics)}\n")
    out.write(f"vector_status: {status.vector_status.value}\n")
    if status.load_error:
        out.write(f"load_note: {status.load_error}\n")
    return 0


def cmd_rag(
    ns: Any,
    settings: Any,
    *,
    out: TextIO | None = None,
) -> int:
    """Dispatch ``rag`` subcommands. Returns process exit code."""
    stream = out if out is not None else sys.stdout
    action = getattr(ns, "rag_command", None)
    if action is None:
        stream.write("ERROR: missing rag_command (status|compile|query|eval|smoke)\n")
        return 2
    if action == "status":
        return _cmd_status(settings, stream)
    if action == "compile":
        return _cmd_compile(ns, settings, stream)
    if action == "query":
        return _cmd_query(ns, settings, stream)
    if action == "eval":
        return _cmd_eval(ns, settings, stream)
    if action == "smoke":
        return _cmd_smoke(settings, stream)
    stream.write(f"ERROR: unknown rag_command={action!r}\n")
    return 2


def build_standalone_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rimplayer rag")
    register_rag_subcommands(parser)
    return parser


def parse_rag_argv(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_standalone_parser().parse_args(list(argv) if argv is not None else None)
