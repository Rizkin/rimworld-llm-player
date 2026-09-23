"""Canonical RagDocument formatting, secondary-record enrichment, and dedup."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from rimplayer.knowledge.loader import normalize_dlc_required
from rimplayer.knowledge.models import KnowledgeCard, KnowledgeClass, KnowledgeLayer
from rimplayer.knowledge.rag.models import RagCompileExclusion, RagDocument
from rimplayer.knowledge.security import KnowledgeTextSanitizer

# Conservative near-duplicate detection (exact text already covered separately).
_SHINGLE_SIZE = 5
_SHINGLE_JACCARD_THRESHOLD = 0.92

_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)
_UNCERTAIN_VERSION_TOKENS = frozenset(
    {"uncertain", "unknown", "unspecified", "?", "n/a", "na", "any?"}
)

_sanitizer = KnowledgeTextSanitizer()


def normalize_dedup_text(text: str) -> str:
    """Collapse case/whitespace for exact-text deduplication."""
    cleaned = _sanitizer.sanitize(text)
    return " ".join(cleaned.casefold().split())


def _tokenize(text: str) -> list[str]:
    return [m.group(0).casefold() for m in _TOKEN_RE.finditer(text or "")]


def token_shingles(text: str, *, size: int = _SHINGLE_SIZE) -> set[tuple[str, ...]]:
    tokens = _tokenize(normalize_dedup_text(text))
    if not tokens:
        return set()
    if len(tokens) < size:
        return {tuple(tokens)}
    return {tuple(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


def shingle_jaccard(a: set[tuple[str, ...]], b: set[tuple[str, ...]]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _format_condition_value(value: Any) -> str:
    if isinstance(value, list):
        return ",".join(str(v) for v in value)
    return str(value)


def format_conditions(conditions: Sequence[Any]) -> str:
    """Deterministic CONDITIONS block body (no URLs/HTML)."""
    lines: list[str] = []
    for cond in conditions:
        if isinstance(cond, Mapping):
            parts = [
                f"{key}={_format_condition_value(cond[key])}"
                for key in sorted(cond.keys(), key=lambda k: str(k))
            ]
            lines.append("; ".join(parts))
        elif cond is None:
            continue
        else:
            lines.append(_sanitizer.sanitize(str(cond)))
    return "\n".join(lines)


def format_bullet_list(items: Sequence[str]) -> str:
    lines: list[str] = []
    for item in items:
        cleaned = _sanitizer.sanitize_action_or_warning(str(item))
        if cleaned:
            lines.append(f"- {cleaned}")
    return "\n".join(lines)


def format_rag_document_text(
    *,
    title: str,
    knowledge_type: KnowledgeClass,
    conditions: Sequence[Any],
    summary: str,
    actions: Sequence[str],
    warnings: Sequence[str],
) -> str:
    """Build deterministic TITLE/TYPE/CONDITIONS/SUMMARY/ACTIONS/WARNINGS text."""
    sections: list[str] = [
        f"TITLE:\n{_sanitizer.sanitize(title)}",
        f"TYPE:\n{knowledge_type.value}",
    ]
    cond_body = format_conditions(conditions)
    if cond_body:
        sections.append(f"CONDITIONS:\n{cond_body}")
    summary_body = _sanitizer.sanitize_summary(summary)
    if summary_body:
        sections.append(f"SUMMARY:\n{summary_body}")
    actions_body = format_bullet_list(actions)
    if actions_body:
        sections.append(f"ACTIONS:\n{actions_body}")
    warnings_body = format_bullet_list(warnings)
    if warnings_body:
        sections.append(f"WARNINGS:\n{warnings_body}")
    return "\n\n".join(sections) + "\n"


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if item is None:
                continue
            text = str(item).strip()
            if text and text not in out:
                out.append(text)
        return out
    text = str(value).strip()
    return [text] if text else []


def extract_condition_facets(conditions: Sequence[Any]) -> tuple[list[str], list[str], list[str]]:
    """Pull biomes / colony_phases / storytellers from card condition dicts."""
    biomes: list[str] = []
    phases: list[str] = []
    storytellers: list[str] = []

    def add(target: list[str], raw: Any) -> None:
        for item in _as_str_list(raw):
            if item.lower() in {"any", "*", "all"}:
                continue
            if item not in target:
                target.append(item)

    for cond in conditions:
        if not isinstance(cond, Mapping):
            continue
        add(biomes, cond.get("biome") or cond.get("biomes"))
        add(phases, cond.get("phase") or cond.get("colony_phase") or cond.get("phases"))
        add(storytellers, cond.get("storyteller") or cond.get("storytellers"))
    return biomes, phases, storytellers


def condition_signature(
    *,
    biomes: Sequence[str],
    colony_phases: Sequence[str],
    storytellers: Sequence[str],
    conditions_text: str,
) -> str:
    """Signature used to retain conditionally distinct near-duplicate strategies."""
    return "|".join(
        [
            ",".join(sorted(biomes)),
            ",".join(sorted(colony_phases)),
            ",".join(sorted(storytellers)),
            normalize_dedup_text(conditions_text),
        ]
    )


def version_is_uncertain(versions: Sequence[str], *, target: str) -> bool:
    """True when version metadata is missing/ambiguous for authoritative use."""
    if not versions:
        return True
    clear: list[str] = []
    saw_uncertain = False
    for raw in versions:
        token = str(raw).strip()
        if not token:
            continue
        if token.casefold() in _UNCERTAIN_VERSION_TOKENS:
            saw_uncertain = True
            continue
        if token.upper() == "MODDED_ONLY":
            continue
        clear.append(token)
    if not clear:
        return True
    from rimplayer.knowledge.loader import version_compatible

    if not version_compatible(clear, target=target):
        return True
    # Uncertain tokens alone do not block when a clear target match also exists.
    _ = saw_uncertain
    return False


def authoritative_fact_excluded(
    card: KnowledgeCard,
    *,
    target: str,
    metadata_allows_uncertain: bool = False,
) -> bool:
    """Exclude uncertain-version FACT unless metadata explicitly allows retention."""
    if card.knowledge_class is not KnowledgeClass.FACT:
        return False
    if metadata_allows_uncertain:
        return False
    if version_is_uncertain(card.versions, target=target):
        return True
    if card.version_sensitive and version_is_uncertain(card.versions, target=target):
        return True
    return False


def _parse_layers(raw_layers: Sequence[str]) -> list[KnowledgeLayer]:
    out: list[KnowledgeLayer] = []
    for item in raw_layers:
        try:
            layer = KnowledgeLayer(str(item).strip().upper())
        except ValueError:
            continue
        if layer not in out:
            out.append(layer)
    return out


def secondary_allows_uncertain(record: Mapping[str, Any] | None) -> bool:
    """True when secondary metadata explicitly permits retaining an uncertain FACT."""
    if not record:
        return False
    if record.get("allow_uncertain_version") is True:
        return True
    if record.get("threshold_source_supported") is True and record.get("versions"):
        return True
    return False

def enrich_missing_metadata(
    *,
    biomes: list[str],
    colony_phases: list[str],
    storytellers: list[str],
    versions: list[str],
    dlc_required: list[str],
    secondary: Mapping[str, Any] | None,
) -> tuple[list[str], list[str], list[str], list[str], list[str]]:
    """Fill only missing facets from a secondary record (never invents a document)."""
    if not secondary:
        return biomes, colony_phases, storytellers, versions, dlc_required

    def fill(current: list[str], *keys: str) -> list[str]:
        if current:
            return current
        for key in keys:
            if key in secondary:
                values = _as_str_list(secondary.get(key))
                if values:
                    return values
        return current

    biomes = fill(biomes, "biomes", "biome")
    colony_phases = fill(colony_phases, "colony_phases", "phases", "phase")
    storytellers = fill(storytellers, "storytellers", "storyteller")
    if not versions:
        versions = _as_str_list(secondary.get("versions"))
    if not dlc_required:
        dlc_required = normalize_dlc_required(_as_str_list(secondary.get("dlc_required")))
    return biomes, colony_phases, storytellers, versions, dlc_required


def card_to_rag_document(
    card: KnowledgeCard,
    *,
    secondary_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> RagDocument:
    """Map one retrieval card to one RagDocument; secondary records fill gaps only."""
    secondary_by_id = secondary_by_id or {}
    biomes, phases, storytellers = extract_condition_facets(card.conditions)
    versions = list(card.versions)
    dlc_required = list(card.dlc_required)
    source_record_id: str | None = None
    secondary: Mapping[str, Any] | None = None
    for rid in card.linked_record_ids:
        source_record_id = rid
        secondary = secondary_by_id.get(rid)
        if secondary is not None:
            break
        # Try case-insensitive lookup.
        for key, value in secondary_by_id.items():
            if key.upper() == rid.upper():
                secondary = value
                source_record_id = key
                break
        if secondary is not None:
            break

    biomes, phases, storytellers, versions, dlc_required = enrich_missing_metadata(
        biomes=biomes,
        colony_phases=phases,
        storytellers=storytellers,
        versions=versions,
        dlc_required=dlc_required,
        secondary=secondary,
    )

    text = format_rag_document_text(
        title=card.title,
        knowledge_type=card.knowledge_class,
        conditions=card.conditions,
        summary=card.summary,
        actions=card.actions,
        warnings=card.warnings,
    )
    return RagDocument(
        document_id=card.id,
        source_record_id=source_record_id,
        title=_sanitizer.sanitize(card.title),
        knowledge_type=card.knowledge_class,
        text=text,
        topics=list(card.topics),
        entities=list(card.entities),
        keywords=list(card.trigger_keywords),
        layers=_parse_layers(card.layer),
        versions=versions,
        dlc_required=normalize_dlc_required(dlc_required),
        biomes=biomes,
        colony_phases=phases,
        storytellers=storytellers,
        confidence=float(card.confidence),
        evidence_type=card.evidence_type,
        source_ids=list(card.source_ids),
        contested=bool(card.contested),
        version_sensitive=bool(card.version_sensitive),
        metadata={
            "ai_importance": card.ai_importance,
            "linked_record_ids": list(card.linked_record_ids),
            "secondary_enriched": bool(secondary),
        },
    )


def deduplicate_documents(
    documents: Sequence[RagDocument],
) -> tuple[list[RagDocument], list[RagCompileExclusion]]:
    """Dedup by ID, exact normalized text, then conservative shingles.

    Conditionally distinct strategies (different condition signatures) are retained
    even when shingle similarity is high.
    """
    exclusions: list[RagCompileExclusion] = []
    kept: list[RagDocument] = []
    seen_ids: set[str] = set()
    seen_text: set[str] = set()
    kept_shingles: list[tuple[RagDocument, set[tuple[str, ...]], str]] = []

    ordered = sorted(documents, key=lambda d: d.document_id)
    for doc in ordered:
        if doc.document_id in seen_ids:
            exclusions.append(
                RagCompileExclusion(
                    document_id=doc.document_id,
                    reason="duplicate_id",
                    detail="already kept identical document_id",
                )
            )
            continue
        norm = normalize_dedup_text(doc.text)
        if norm in seen_text:
            exclusions.append(
                RagCompileExclusion(
                    document_id=doc.document_id,
                    reason="duplicate_text",
                    detail="exact normalized text match",
                )
            )
            continue

        cond_text = ""
        if "CONDITIONS:" in doc.text:
            after = doc.text.split("CONDITIONS:", 1)[1]
            cond_text = after.split("\n\n", 1)[0]
        sig = condition_signature(
            biomes=doc.biomes,
            colony_phases=doc.colony_phases,
            storytellers=doc.storytellers,
            conditions_text=cond_text,
        )
        shingles = token_shingles(doc.text)
        near_dup_of: str | None = None
        for other, other_shingles, other_sig in kept_shingles:
            if sig != other_sig:
                # Conditionally distinct — keep both.
                continue
            if shingle_jaccard(shingles, other_shingles) >= _SHINGLE_JACCARD_THRESHOLD:
                near_dup_of = other.document_id
                break
        if near_dup_of is not None:
            exclusions.append(
                RagCompileExclusion(
                    document_id=doc.document_id,
                    reason="near_duplicate",
                    detail=f"shingle_jaccard>={_SHINGLE_JACCARD_THRESHOLD} vs {near_dup_of}",
                )
            )
            continue

        seen_ids.add(doc.document_id)
        seen_text.add(norm)
        kept.append(doc)
        kept_shingles.append((doc, shingles, sig))

    return kept, exclusions
