"""Compile research/rimworld_kb into a deterministic runtime snapshot."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.knowledge.index import dump_json
from rimplayer.knowledge.loader import (
    DEFAULT_ACTIVE_DLCS,
    TARGET_VERSION_DEFAULT,
    KnowledgeCorpusLoader,
    resolve_kb_root,
)
from rimplayer.knowledge.models import KnowledgeCard


def default_snapshot_dir() -> Path:
    """Default compiled snapshot path: ``runtime/knowledge/rimworld_1_5``."""
    return Path(__file__).resolve().parents[3] / "runtime" / "knowledge" / "rimworld_1_5"


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _card_dump(card: KnowledgeCard) -> dict[str, Any]:
    return card.model_dump(mode="json")


def compute_content_hash(
    *,
    cards: list[dict[str, Any]],
    playbooks: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    indexes: dict[str, dict[str, list[str]]],
    manifest_without_generated: dict[str, Any],
) -> str:
    """SHA256 over sorted compiled payload excluding ``generated_at`` / ``content_hash``."""
    payload = {
        "cards": cards,
        "indexes": {
            "entity_index": indexes.get("entity_index", {}),
            "keyword_index": indexes.get("keyword_index", {}),
            "strategy_index": indexes.get("strategy_index", {}),
            "topic_index": indexes.get("topic_index", {}),
        },
        "manifest": {
            key: value
            for key, value in sorted(manifest_without_generated.items())
            if key not in {"generated_at", "content_hash"}
        },
        "playbooks": playbooks,
        "sources": sources,
    }
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8"))
    return digest.hexdigest()


def compile_corpus(
    source_root: Path | None = None,
    output_dir: Path | None = None,
    *,
    rimworld_version: str = TARGET_VERSION_DEFAULT,
    active_dlcs: list[str] | None = None,
) -> dict[str, Any]:
    """
    Compile a filtered runtime snapshot.

    Writes:
      manifest.json, cards.jsonl, playbooks.jsonl, sources.json,
      topic_index.json, keyword_index.json, entity_index.json, strategy_index.json
    """
    src = resolve_kb_root(source_root)
    out = (output_dir if output_dir is not None else default_snapshot_dir()).expanduser().resolve()
    dlcs = list(active_dlcs) if active_dlcs is not None else list(DEFAULT_ACTIVE_DLCS)

    loader = KnowledgeCorpusLoader(src, rimworld_version=rimworld_version, active_dlcs=dlcs)
    cards, sources, diagnostics = loader.load()

    cards_sorted = sorted(cards, key=lambda c: c.id)
    card_payloads = [_card_dump(c) for c in cards_sorted]
    playbook_payloads = list(loader.playbooks)
    source_payloads = [s.model_dump(mode="json") for s in sources]
    source_payloads.sort(key=lambda s: str(s.get("source_id", "")))

    indexes = {
        "topic_index": loader.topic_index,
        "keyword_index": loader.keyword_index,
        "entity_index": loader.entity_index,
        "strategy_index": loader.strategy_index,
    }

    master = loader.master_index
    target_version = str(master.get("target_rimworld_version") or rimworld_version)
    dlc_meta = master.get("dlcs") or ["Core", *dlcs]

    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat()

    manifest_body: dict[str, Any] = {
        "target_version": target_version,
        "rimworld_version_filter": rimworld_version,
        "dlcs": dlc_meta,
        "active_dlcs": dlcs,
        "kb_version": master.get("kb_version"),
        "source_fingerprint": diagnostics.fingerprint,
        "counts": {
            "cards": len(card_payloads),
            "playbooks": len(playbook_payloads),
            "sources": len(source_payloads),
        },
        "exclusions": {
            "excluded_version": diagnostics.excluded_version,
            "excluded_dlc": diagnostics.excluded_dlc,
            "excluded_modded": diagnostics.excluded_modded,
            "invalid_source_refs": diagnostics.invalid_source_refs,
            "invalid_records": diagnostics.invalid_records,
        },
        "loaded_count": diagnostics.loaded_count,
    }

    content_hash = compute_content_hash(
        cards=card_payloads,
        playbooks=playbook_payloads,
        sources=source_payloads,
        indexes=indexes,
        manifest_without_generated=manifest_body,
    )

    manifest: dict[str, Any] = {
        **manifest_body,
        "generated_at": generated_at,
        "content_hash": content_hash,
    }

    out.mkdir(parents=True, exist_ok=True)
    dump_json(out / "manifest.json", manifest)
    _write_jsonl(out / "cards.jsonl", card_payloads)
    _write_jsonl(out / "playbooks.jsonl", playbook_payloads)
    dump_json(out / "sources.json", {"sources": source_payloads, "source_count": len(source_payloads)})
    dump_json(out / "topic_index.json", indexes["topic_index"])
    dump_json(out / "keyword_index.json", indexes["keyword_index"])
    dump_json(out / "entity_index.json", indexes["entity_index"])
    dump_json(out / "strategy_index.json", indexes["strategy_index"])

    return manifest


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [_canonical_json(row) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
