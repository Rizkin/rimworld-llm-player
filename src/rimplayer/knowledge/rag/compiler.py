"""Compile canonical RagDocuments into ``runtime/knowledge/rag`` artifacts."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.knowledge.index import dump_json
from rimplayer.knowledge.loader import (
    DEFAULT_ACTIVE_DLCS,
    TARGET_VERSION_DEFAULT,
    KnowledgeCorpusLoader,
    compute_source_fingerprint,
    is_modded_only,
    resolve_kb_root,
    version_compatible,
)
from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass, SourceReference
from rimplayer.knowledge.rag.documents import (
    authoritative_fact_excluded,
    card_to_rag_document,
    deduplicate_documents,
    secondary_allows_uncertain,
)
from rimplayer.knowledge.rag.models import (
    FusionMethod,
    RagCompileExclusion,
    RagCompileManifest,
    RagDocument,
    VectorIndexStatus,
)

OFFICIAL_COMPILE_DLCS: tuple[str, ...] = ("Core", "Royalty", "Ideology", "Biotech", "Anomaly")

_SECONDARY_ROOTS: tuple[str, ...] = (
    "mechanics",
    "strategy",
    "failures",
    "doctrines",
    "entities",
    "playbooks",
    "production",
    "relations",
    "dlc",
)


def default_rag_runtime_dir() -> Path:
    """Default compiled RAG snapshot: ``runtime/knowledge/rag``."""
    return Path(__file__).resolve().parents[4] / "runtime" / "knowledge" / "rag"


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [_canonical_json(row) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def load_secondary_records(kb_root: Path) -> dict[str, dict[str, Any]]:
    """Load secondary corpus records keyed by id (enrichment only; never become documents)."""
    out: dict[str, dict[str, Any]] = {}
    files: list[Path] = []
    for name in _SECONDARY_ROOTS:
        root = kb_root / name
        if not root.exists():
            continue
        files.extend(sorted(root.rglob("*.jsonl")))
        files.extend(sorted(root.rglob("*.json")))

    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if path.suffix == ".jsonl":
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("id"):
                    out[str(obj["id"])] = obj
        else:
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("id"):
                out[str(obj["id"])] = obj
            elif isinstance(obj, list):
                for item in obj:
                    if isinstance(item, dict) and item.get("id"):
                        out[str(item["id"])] = item
    return out


def _card_source_ids_valid(source_ids: list[str], known: dict[str, SourceReference]) -> bool:
    if not source_ids:
        return True
    return all(sid in known for sid in source_ids)


_UNCERTAIN_VERSION_TOKENS = frozenset(
    {"uncertain", "unknown", "unspecified", "?", "n/a", "na", "any?"}
)


def _card_allows_uncertain(
    card: KnowledgeCard,
    secondary_by_id: Mapping[str, Mapping[str, Any]],
) -> bool:
    for rid in card.linked_record_ids:
        record = secondary_by_id.get(rid)
        if record is None:
            for key, value in secondary_by_id.items():
                if key.upper() == rid.upper():
                    record = value
                    break
        if secondary_allows_uncertain(record):
            return True
    return False


def _has_clear_wrong_version(versions: list[str], *, target: str) -> bool:
    """True when a non-uncertain version token exists and none match target."""
    clear: list[str] = []
    for raw in versions:
        token = str(raw).strip()
        if not token or token.upper() == "MODDED_ONLY":
            continue
        if token.casefold() in _UNCERTAIN_VERSION_TOKENS:
            continue
        clear.append(token)
    if not clear:
        return False
    return not version_compatible(clear, target=target)


def load_compile_cards(
    kb_root: Path,
    *,
    rimworld_version: str = TARGET_VERSION_DEFAULT,
    secondary_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[list[KnowledgeCard], list[RagCompileExclusion], str]:
    """Load retrieval cards with hard version/modded filters; DLC is retained."""
    secondary_by_id = secondary_by_id or {}
    loader = KnowledgeCorpusLoader(
        kb_root,
        rimworld_version=rimworld_version,
        active_dlcs=list(DEFAULT_ACTIVE_DLCS),
    )
    fingerprint = compute_source_fingerprint(loader.root)
    _sources, source_by_id = _load_sources_via_loader(loader)
    evidence_by_id = _load_evidence_via_loader(loader)

    cards_path = loader.root / "retrieval" / "retrieval_cards.jsonl"
    if not cards_path.is_file():
        cards_path = loader.root / "cards.jsonl"

    exclusions: list[RagCompileExclusion] = []
    active: list[KnowledgeCard] = []
    seen_ids: set[str] = set()

    if not cards_path.is_file():
        return active, exclusions, fingerprint

    for line in cards_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            raw = json.loads(stripped)
        except json.JSONDecodeError:
            exclusions.append(
                RagCompileExclusion(document_id="?", reason="invalid_record", detail="json_decode")
            )
            continue
        if not isinstance(raw, dict):
            exclusions.append(
                RagCompileExclusion(document_id="?", reason="invalid_record", detail="not_object")
            )
            continue
        card = loader._materialize_card(raw, evidence_by_id)
        if card is None:
            exclusions.append(
                RagCompileExclusion(document_id="?", reason="invalid_record", detail="materialize")
            )
            continue
        if card.id in seen_ids:
            exclusions.append(
                RagCompileExclusion(
                    document_id=card.id,
                    reason="duplicate_id",
                    detail="duplicate card id in source corpus",
                )
            )
            continue
        seen_ids.add(card.id)

        if is_modded_only(
            versions=card.versions,
            dlc_required=card.dlc_required,
            evidence_type=card.evidence_type.value if card.evidence_type else None,
        ):
            exclusions.append(
                RagCompileExclusion(
                    document_id=card.id,
                    reason="modded",
                    detail="MODDED_ONLY",
                )
            )
            continue

        if _has_clear_wrong_version(card.versions, target=rimworld_version):
            exclusions.append(
                RagCompileExclusion(
                    document_id=card.id,
                    reason="wrong_version",
                    detail=f"versions={card.versions!r} target={rimworld_version}",
                )
            )
            continue

        allows_uncertain = _card_allows_uncertain(card, secondary_by_id)
        if authoritative_fact_excluded(
            card,
            target=rimworld_version,
            metadata_allows_uncertain=allows_uncertain,
        ):
            exclusions.append(
                RagCompileExclusion(
                    document_id=card.id,
                    reason="uncertain_version",
                    detail="authoritative FACT with uncertain version metadata",
                )
            )
            continue

        if not version_compatible(card.versions, target=rimworld_version):
            # Non-FACT uncertain/empty versions still hard-excluded.
            exclusions.append(
                RagCompileExclusion(
                    document_id=card.id,
                    reason="wrong_version",
                    detail=f"versions={card.versions!r} target={rimworld_version}",
                )
            )
            continue

        if not _card_source_ids_valid(card.source_ids, source_by_id):
            exclusions.append(
                RagCompileExclusion(
                    document_id=card.id,
                    reason="invalid_source_refs",
                    detail=f"source_ids={card.source_ids!r}",
                )
            )
            continue

        # Intentionally do NOT filter by dlc_required at compile time.
        active.append(card)

    active.sort(key=lambda c: c.id)
    return active, exclusions, fingerprint


def _load_sources_via_loader(
    loader: KnowledgeCorpusLoader,
) -> tuple[list[SourceReference], dict[str, SourceReference]]:
    from rimplayer.knowledge.loader import _load_sources

    return _load_sources(loader.root)


def _load_evidence_via_loader(loader: KnowledgeCorpusLoader) -> dict[str, Any]:
    from rimplayer.knowledge.loader import _load_evidence_by_record_id

    return _load_evidence_by_record_id(loader.root)


def compute_document_set_fingerprint(documents: Sequence[RagDocument]) -> str:
    digest = hashlib.sha256()
    for doc in sorted(documents, key=lambda d: d.document_id):
        payload = {
            "document_id": doc.document_id,
            "knowledge_type": doc.knowledge_type.value,
            "text": doc.text,
            "versions": doc.versions,
            "dlc_required": doc.dlc_required,
            "topics": doc.topics,
            "layers": [layer.value for layer in doc.layers],
        }
        digest.update(_canonical_json(payload).encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def compute_manifest_content_hash(
    *,
    documents: list[dict[str, Any]],
    metadata: dict[str, Any],
    manifest_body: dict[str, Any],
) -> str:
    """SHA256 over documents + metadata + manifest fields excluding generated_at/content_hash."""
    manifest_for_hash = {
        key: value
        for key, value in sorted(manifest_body.items())
        if key not in {"generated_at", "content_hash"}
    }
    payload = {
        "documents": documents,
        "manifest": manifest_for_hash,
        "metadata": metadata,
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _metadata_payload(documents: list[RagDocument]) -> dict[str, Any]:
    by_id: dict[str, Any] = {}
    for doc in documents:
        by_id[doc.document_id] = {
            "biomes": doc.biomes,
            "colony_phases": doc.colony_phases,
            "confidence": doc.confidence,
            "contested": doc.contested,
            "dlc_required": doc.dlc_required,
            "entities": doc.entities,
            "evidence_type": doc.evidence_type.value if doc.evidence_type else None,
            "knowledge_type": doc.knowledge_type.value,
            "keywords": doc.keywords,
            "layers": [layer.value for layer in doc.layers],
            "source_ids": doc.source_ids,
            "source_record_id": doc.source_record_id,
            "storytellers": doc.storytellers,
            "title": doc.title,
            "topics": doc.topics,
            "version_sensitive": doc.version_sensitive,
            "versions": doc.versions,
        }
    return {
        "document_count": len(documents),
        "documents": by_id,
    }


def _ensure_stub_dirs(out: Path) -> None:
    lexical = out / "lexical"
    vector = out / "vector"
    lexical.mkdir(parents=True, exist_ok=True)
    vector.mkdir(parents=True, exist_ok=True)
    (lexical / ".gitkeep").write_text("", encoding="utf-8")
    (vector / ".gitkeep").write_text("", encoding="utf-8")
    stub = {
        "note": "Lexical index stats are produced by Agent B; this stub reserves the path.",
        "status": "placeholder",
    }
    if not (lexical / "stats.json").is_file():
        dump_json(lexical / "stats.json", stub)


def compile_rag_documents(
    source_root: Path | None = None,
    output_dir: Path | None = None,
    *,
    rimworld_version: str = TARGET_VERSION_DEFAULT,
) -> RagCompileManifest:
    """
    Compile retrieval cards into canonical RagDocuments.

    Writes under ``runtime/knowledge/rag`` (or ``output_dir``):
      manifest.json, documents.jsonl, metadata.json, lexical/, vector/
    """
    src = resolve_kb_root(source_root)
    out = (output_dir if output_dir is not None else default_rag_runtime_dir()).expanduser().resolve()

    secondary = load_secondary_records(src)
    cards, load_exclusions, source_fp = load_compile_cards(
        src,
        rimworld_version=rimworld_version,
        secondary_by_id=secondary,
    )

    mapped: list[RagDocument] = [
        card_to_rag_document(card, secondary_by_id=secondary) for card in cards
    ]
    documents, dedup_exclusions = deduplicate_documents(mapped)
    documents = sorted(documents, key=lambda d: d.document_id)

    exclusions = list(load_exclusions) + list(dedup_exclusions)
    exclusions.sort(key=lambda e: (e.reason, e.document_id))

    doc_payloads = [doc.model_dump(mode="json") for doc in documents]
    metadata = _metadata_payload(documents)
    document_set_fp = compute_document_set_fingerprint(documents)

    master_path = src / "master_index.json"
    master: dict[str, Any] = {}
    if master_path.is_file():
        master = json.loads(master_path.read_text(encoding="utf-8"))
    target_version = str(master.get("target_rimworld_version") or rimworld_version)
    manifest_target = rimworld_version if target_version.startswith(rimworld_version) else target_version
    dlc_meta = list(master.get("dlcs") or list(OFFICIAL_COMPILE_DLCS))

    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat()

    manifest_body: dict[str, Any] = {
        "target_version": manifest_target,
        "dlcs": dlc_meta,
        "document_count": len(documents),
        "source_corpus_fingerprint": source_fp,
        "document_set_fingerprint": document_set_fp,
        "lexical_index_fingerprint": None,
        "vector_row_map_fingerprint": None,
        "embedding_model_id": None,
        "embedding_model_revision": None,
        "embedding_dimension": None,
        "vector_status": VectorIndexStatus.DISABLED_BY_CONFIG.value,
        "fusion_method_default": FusionMethod.WEIGHTED.value,
        "semantic_decision": None,
        "exclusions": [exc.model_dump(mode="json") for exc in exclusions],
    }

    content_hash = compute_manifest_content_hash(
        documents=doc_payloads,
        metadata=metadata,
        manifest_body=manifest_body,
    )
    manifest_body["content_hash"] = content_hash
    manifest_body["generated_at"] = generated_at

    out.mkdir(parents=True, exist_ok=True)
    dump_json(out / "manifest.json", manifest_body)
    _write_jsonl(out / "documents.jsonl", doc_payloads)
    dump_json(out / "metadata.json", metadata)
    _ensure_stub_dirs(out)

    return RagCompileManifest.model_validate(manifest_body)


def compile_counts_by_type(documents: Sequence[RagDocument]) -> dict[str, int]:
    counts: dict[str, int] = {kc.value: 0 for kc in KnowledgeClass}
    for doc in documents:
        counts[doc.knowledge_type.value] = counts.get(doc.knowledge_type.value, 0) + 1
    return counts
