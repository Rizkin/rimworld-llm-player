"""Knowledge CLI entrypoints (handler ready for Phase 2 coordinator registration)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from rimplayer.knowledge.compiler import compile_corpus
from rimplayer.knowledge.diagnostics import (
    SMOKE_TOPICS,
    bundle_all_hits,
    bundle_hit_count,
    format_hit_compact,
    format_status_report,
    resolve_kb_root,
    resolve_snapshot_dir,
    validate_script_path,
)
from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.knowledge.service import KnowledgeService


def register_kb_subcommands(kb_parser: argparse.ArgumentParser) -> None:
    """Attach status|validate|compile|query|smoke under an existing ``kb`` parser.

    Coordinator calls this from ``rimplayer.cli`` in Phase 2; Agent E does not
    register the top-level command.
    """
    sub = kb_parser.add_subparsers(dest="kb_command", required=True)

    sub.add_parser("status", help="Show KB mode, fingerprint, and load diagnostics")

    validate_p = sub.add_parser("validate", help="Run research/rimworld_kb validate_kb.py")
    validate_p.add_argument("--root", type=Path, default=None, help="Override KB root")

    compile_p = sub.add_parser("compile", help="Compile corpus into runtime snapshot")
    compile_p.add_argument("--root", type=Path, default=None, help="Source KB root")
    compile_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output snapshot directory (default: runtime/knowledge/rimworld_1_5)",
    )

    query_p = sub.add_parser("query", help="Retrieve compact hits for a layer/topic")
    query_p.add_argument(
        "--layer",
        required=True,
        choices=[layer.value.lower() for layer in KnowledgeLayer],
        help="GRAND|COMMANDER|NEEDLE|REFLEX",
    )
    query_p.add_argument("--topic", action="append", default=None, help="Topic (repeatable)")
    query_p.add_argument("--biome", default=None)
    query_p.add_argument("--phase", dest="colony_phase", default=None)
    query_p.add_argument(
        "--dlc",
        action="append",
        default=None,
        help="Active DLC name (repeatable; default all four)",
    )
    query_p.add_argument("--version", default="1.5", help="Target RimWorld version major")
    query_p.add_argument("--top-k", type=int, default=None)

    sub.add_parser("smoke", help="Run nine smoke topics and print non-empty hit counts")


def _parse_layer(raw: str) -> KnowledgeLayer:
    return KnowledgeLayer(raw.strip().upper())


def _cmd_status(settings: Any, out: TextIO) -> int:
    service = KnowledgeService(settings)
    service.reload()
    status = service.status()
    version = getattr(settings, "rimworld_version", None) if settings else None
    out.write(format_status_report(status, rimworld_version=version) + "\n")
    if service.load_error:
        out.write(f"Load note: {service.load_error}\n")
    return 0 if status.loaded or service.load_error else 0


def _cmd_validate(ns: Any, settings: Any, out: TextIO) -> int:
    root = resolve_kb_root(settings, getattr(ns, "root", None))
    script = validate_script_path()
    if not script.is_file():
        out.write(f"ERROR: validate script missing: {script}\n")
        return 2
    cmd = [sys.executable, str(script), "--root", str(root)]
    completed = subprocess.run(cmd, check=False)  # noqa: S603 — fixed local script path
    return int(completed.returncode)


def _cmd_compile(ns: Any, settings: Any, out: TextIO) -> int:
    source = resolve_kb_root(settings, getattr(ns, "root", None))
    output = resolve_snapshot_dir(settings, getattr(ns, "out", None))
    try:
        result = compile_corpus(source, output)
    except NotImplementedError as exc:
        from rimplayer.failures import record_exception

        record_exception(
            None,
            component="knowledge",
            category="KB_COMPILE_FAILED",
            message=f"{type(exc).__name__}: {exc}",
            exc=exc,
            operation="compile",
            recoverable=True,
        )
        out.write(f"ERROR: compile not implemented yet: {exc}\n")
        return 1
    except Exception as exc:  # noqa: BLE001
        from rimplayer.failures import record_exception

        record_exception(
            None,
            component="knowledge",
            category="KB_COMPILE_FAILED",
            message=f"{type(exc).__name__}: {exc}",
            exc=exc,
            operation="compile",
            recoverable=True,
        )
        out.write(f"ERROR: compile failed: {type(exc).__name__}: {exc}\n")
        return 1
    out.write(f"Compiled snapshot → {output}\n")
    if isinstance(result, dict):
        out.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return 0


def _cmd_query(ns: Any, settings: Any, out: TextIO) -> int:
    layer = _parse_layer(ns.layer)
    topics = list(ns.topic) if ns.topic else None
    active_dlcs = (
        list(ns.dlc)
        if ns.dlc
        else ["Royalty", "Ideology", "Biotech", "Anomaly"]
    )
    context = KnowledgeQueryContext(
        layer=layer,
        rimworld_version=str(ns.version),
        active_dlcs=active_dlcs,
        topics=topics,
        biome=ns.biome,
        colony_phase=ns.colony_phase,
    )
    service = KnowledgeService(settings)
    service.reload()
    top_k = ns.top_k
    if top_k is None and settings is not None:
        top_k = getattr(settings, "kb_top_k", None)
    bundle = service.retrieve(context, top_k=top_k)
    hits = bundle_all_hits(bundle)
    if not hits:
        out.write("No hits.\n")
        if service.load_error:
            out.write(f"Load note: {service.load_error}\n")
        return 0
    for i, hit in enumerate(hits, start=1):
        out.write(format_hit_compact(i, hit) + "\n")
    return 0


def _cmd_smoke(settings: Any, out: TextIO) -> int:
    service = KnowledgeService(settings)
    service.reload()
    nonempty = 0
    for topic in SMOKE_TOPICS:
        context = KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            topics=[topic],
        )
        bundle = service.retrieve(context)
        count = bundle_hit_count(bundle)
        flag = "nonempty" if count > 0 else "empty"
        if count > 0:
            nonempty += 1
        out.write(f"{topic}: {count} hits ({flag})\n")
    out.write(f"smoke_topics_nonempty: {nonempty}/{len(SMOKE_TOPICS)}\n")
    if service.load_error:
        out.write(f"Load note: {service.load_error}\n")
    return 0


def cmd_kb(
    ns: Any,
    settings: Any,
    *,
    out: TextIO | None = None,
) -> int:
    """Dispatch ``kb`` subcommands. Returns process exit code."""
    stream = out if out is not None else sys.stdout
    action = getattr(ns, "kb_command", None)
    if action is None:
        stream.write("ERROR: missing kb_command (status|validate|compile|query|smoke)\n")
        return 2
    if action == "status":
        return _cmd_status(settings, stream)
    if action == "validate":
        return _cmd_validate(ns, settings, stream)
    if action == "compile":
        return _cmd_compile(ns, settings, stream)
    if action == "query":
        return _cmd_query(ns, settings, stream)
    if action == "smoke":
        return _cmd_smoke(settings, stream)
    stream.write(f"ERROR: unknown kb_command={action!r}\n")
    return 2


def build_standalone_parser() -> argparse.ArgumentParser:
    """Parser for local/unit tests; not wired into ``python -m rimplayer`` yet."""
    parser = argparse.ArgumentParser(prog="rimplayer kb")
    register_kb_subcommands(parser)
    return parser


def parse_kb_argv(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_standalone_parser().parse_args(list(argv) if argv is not None else None)
