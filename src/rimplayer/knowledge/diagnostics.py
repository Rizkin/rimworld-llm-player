"""Knowledge diagnostics helpers for status reporting and CLI output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rimplayer.knowledge.models import (
    KnowledgeBundle,
    KnowledgeHit,
    KnowledgeStatus,
    LoaderDiagnostics,
)

# Spec §49 smoke topics (nine).
SMOKE_TOPICS: tuple[str, ...] = (
    "food",
    "combat",
    "medical",
    "temperature",
    "power",
    "wealth",
    "research",
    "Biotech",
    "Anomaly",
)


def empty_diagnostics() -> LoaderDiagnostics:
    return LoaderDiagnostics()


def summarize_diagnostics(diagnostics: LoaderDiagnostics) -> dict[str, Any]:
    return diagnostics.model_dump()


def repo_root() -> Path:
    """Project root (parents[3] from this package file)."""
    return Path(__file__).resolve().parents[3]


def resolve_kb_root(settings: Any | None = None, explicit: Path | None = None) -> Path:
    """Resolve corpus root: explicit > settings.kb_root > research/rimworld_kb."""
    if explicit is not None:
        return Path(explicit).resolve()
    if settings is not None:
        configured = getattr(settings, "kb_root", None)
        if configured is not None:
            return Path(configured).resolve()
    return (repo_root() / "research" / "rimworld_kb").resolve()


def resolve_snapshot_dir(settings: Any | None = None, explicit: Path | None = None) -> Path:
    """Resolve compiled snapshot dir: explicit > settings.kb_snapshot_dir > default."""
    if explicit is not None:
        return Path(explicit).resolve()
    if settings is not None:
        configured = getattr(settings, "kb_snapshot_dir", None)
        if configured is not None:
            return Path(configured).resolve()
    return (repo_root() / "runtime" / "knowledge" / "rimworld_1_5").resolve()


def validate_script_path() -> Path:
    return repo_root() / "research" / "rimworld_kb" / "scripts" / "validate_kb.py"


def bundle_all_hits(bundle: KnowledgeBundle) -> list[KnowledgeHit]:
    return [
        *bundle.facts,
        *bundle.strategies,
        *bundle.playbooks,
        *bundle.failure_modes,
        *bundle.doctrines,
        *bundle.other_cards,
    ]


def bundle_hit_count(bundle: KnowledgeBundle) -> int:
    return len(bundle_all_hits(bundle))


def format_status_report(status: KnowledgeStatus, *, rimworld_version: str | None = None) -> str:
    """Human-readable `kb status` block (spec §44)."""
    diag = status.diagnostics or empty_diagnostics()
    target = rimworld_version or "1.5.4063"
    lines = [
        f"KB mode: {status.mode}",
        f"Target: RimWorld {target}",
        f"Loaded: {status.loaded}",
        f"KB root: {status.kb_root or '(unset)'}",
        f"Snapshot: {status.snapshot_dir or '(unset)'}",
        f"Corpus fingerprint: {status.corpus_fingerprint or diag.fingerprint or '(none)'}",
        f"Cards loaded: {status.card_count}",
        f"Sources: {status.source_count}",
        f"Excluded wrong version: {diag.excluded_version}",
        f"Excluded DLC: {diag.excluded_dlc}",
        f"Excluded modded: {diag.excluded_modded}",
        f"Invalid source refs: {diag.invalid_source_refs}",
        f"Invalid records: {diag.invalid_records}",
    ]
    return "\n".join(lines)


def format_hit_compact(index: int, hit: KnowledgeHit) -> str:
    """Compact multi-line hit for `kb query` (spec §44)."""
    reasons = ", ".join(hit.match_reasons) if hit.match_reasons else "(none)"
    sources = ",".join(hit.source_ids) if hit.source_ids else "(none)"
    evidence = hit.evidence_type.value if hit.evidence_type else "-"
    return (
        f"{index}. {hit.card_id}\n"
        f"   class={hit.knowledge_class.value}\n"
        f"   score={hit.score:.3f}\n"
        f"   confidence={hit.confidence:.2f}\n"
        f"   evidence={evidence}\n"
        f"   reasons={reasons}\n"
        f"   sources={sources}"
    )


def median_ms(samples: list[float]) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return float((ordered[mid - 1] + ordered[mid]) / 2.0)
