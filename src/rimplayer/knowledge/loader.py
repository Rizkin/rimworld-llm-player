"""Load and filter knowledge corpus (source layout or helpers for compile)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from rimplayer.knowledge.index import CORPUS_RUNTIME_RELPATHS, load_retrieval_indexes
from rimplayer.knowledge.models import (
    KnowledgeCard,
    KnowledgeClass,
    KnowledgeEvidenceType,
    LoaderDiagnostics,
    SourceReference,
)

DEFAULT_ACTIVE_DLCS: tuple[str, ...] = ("Royalty", "Ideology", "Biotech", "Anomaly")
TARGET_VERSION_DEFAULT = "1.5"

_FACT_EVIDENCE: frozenset[KnowledgeEvidenceType] = frozenset(
    {
        KnowledgeEvidenceType.MECHANIC_FACT,
        KnowledgeEvidenceType.GAME_DATA,
        KnowledgeEvidenceType.OFFICIAL_STATEMENT,
    }
)
_STRATEGY_EVIDENCE: frozenset[KnowledgeEvidenceType] = frozenset(
    {
        KnowledgeEvidenceType.COMMON_STRATEGY,
        KnowledgeEvidenceType.NICHE_STRATEGY,
        KnowledgeEvidenceType.COMMON_CONSENSUS,
    }
)

# Record ids appear in card trigger_keywords as e.g. mech-food-0008 / strat-base-0001.
_RECORD_ID_RE = re.compile(
    r"(?i)\b("
    r"(?:MECH|STRAT|FAIL(?:URE)?|PLAYBOOK|DOCT(?:RINE)?|ENTITY)"
    r"-[A-Z0-9]+(?:-[A-Z0-9]+)*"
    r")\b"
)

def project_root() -> Path:
    """Repository root (``src/rimplayer/knowledge`` → parents[3])."""
    return Path(__file__).resolve().parents[3]


def resolve_kb_root(kb_root: Path | None = None) -> Path:
    """Resolve corpus root: explicit path wins, else ``<repo>/research/rimworld_kb``."""
    if kb_root is not None:
        return kb_root.expanduser().resolve()
    return (project_root() / "research" / "rimworld_kb").resolve()


def compute_source_fingerprint(kb_root: Path) -> str:
    """SHA256 over the seven corpus runtime files (path + bytes, stable order)."""
    import hashlib

    digest = hashlib.sha256()
    for rel in CORPUS_RUNTIME_RELPATHS:
        path = kb_root / rel
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        if path.is_file():
            digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def normalize_dlc_required(dlc_required: list[str] | None) -> list[str]:
    """Drop Core / empties; preserve order of remaining DLC names."""
    if not dlc_required:
        return []
    out: list[str] = []
    for item in dlc_required:
        name = str(item).strip()
        if not name or name == "Core":
            continue
        if name not in out:
            out.append(name)
    return out


def version_compatible(versions: list[str], *, target: str = TARGET_VERSION_DEFAULT) -> bool:
    """True iff ``versions`` contains target or a target.* entry (empty → incompatible)."""
    if not versions:
        return False
    for raw in versions:
        ver = str(raw).strip()
        if not ver or ver.upper() == "MODDED_ONLY":
            continue
        if ver == target or ver.startswith(f"{target}."):
            return True
    return False


def is_modded_only(
    *,
    versions: list[str],
    dlc_required: list[str],
    evidence_type: str | None,
) -> bool:
    """True when MODDED_ONLY appears in versions, dlc_required, or evidence_type."""
    token = "MODDED_ONLY"
    if any(str(v).upper() == token for v in versions):
        return True
    if any(str(d).upper() == token for d in dlc_required):
        return True
    if evidence_type is not None and str(evidence_type).upper() == token:
        return True
    return False


def dlc_compatible(normalized_dlc: list[str], active_dlcs: list[str]) -> bool:
    """``normalized_dlc`` must be a subset of ``active_dlcs`` (Core already stripped)."""
    return set(normalized_dlc).issubset(set(active_dlcs))


def _parse_evidence(raw: Any) -> KnowledgeEvidenceType | None:
    if raw is None or raw == "":
        return None
    try:
        return KnowledgeEvidenceType(str(raw))
    except ValueError:
        return None


def _class_from_evidence(evidence: KnowledgeEvidenceType | None) -> KnowledgeClass | None:
    if evidence is None:
        return None
    if evidence in _FACT_EVIDENCE:
        return KnowledgeClass.FACT
    if evidence in _STRATEGY_EVIDENCE:
        return KnowledgeClass.STRATEGY
    return None


def classify_card(
    *,
    title: str,
    trigger_keywords: list[str],
    evidence_by_record_id: dict[str, KnowledgeEvidenceType],
) -> tuple[KnowledgeClass, KnowledgeEvidenceType | None, list[str], bool, bool]:
    """Deterministic classification + evidence join (plan Agent A rules)."""
    contested = False
    version_sensitive = False
    linked: list[str] = []
    evidence: KnowledgeEvidenceType | None = None

    for kw in trigger_keywords:
        for match in _RECORD_ID_RE.finditer(str(kw)):
            rid = match.group(1).upper()
            if rid not in linked:
                linked.append(rid)
            if evidence is None and rid in evidence_by_record_id:
                evidence = evidence_by_record_id[rid]

    if evidence is KnowledgeEvidenceType.CONTESTED:
        contested = True
    if evidence is KnowledgeEvidenceType.VERSION_SENSITIVE:
        version_sensitive = True

    title_s = title.strip()
    knowledge_class: KnowledgeClass
    if title_s.startswith("Mechanic:"):
        knowledge_class = KnowledgeClass.FACT
    elif title_s.startswith("Strategy:"):
        knowledge_class = KnowledgeClass.STRATEGY
    elif title_s.startswith("Failure"):
        knowledge_class = KnowledgeClass.FAILURE_MODE
    elif title_s.startswith("Doctrine:"):
        knowledge_class = KnowledgeClass.DOCTRINE
    elif title_s.startswith("Playbook:"):
        knowledge_class = KnowledgeClass.PLAYBOOK
    else:
        mapped = _class_from_evidence(evidence)
        # Unresolved → OTHER, never FACT without an explicit fact mapping/title.
        knowledge_class = mapped if mapped is not None else KnowledgeClass.OTHER

    return knowledge_class, evidence, linked, contested, version_sensitive


def tag_doctrine_layers(title: str, layers: list[str]) -> list[str]:
    """Keep DOCTRINE class; ensure Needle/Reflex/Commander tags appear in ``layer``."""
    out = list(layers)
    upper = {str(x).upper() for x in out}
    title_l = title.lower()

    def ensure(tag: str) -> None:
        if tag not in upper:
            out.append(tag)
            upper.add(tag)

    if "needle card" in title_l:
        ensure("NEEDLE")
    if "reflex" in title_l:
        ensure("REFLEX")
    if "commander" in title_l:
        ensure("COMMANDER")
    return out


def compact_playbook(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a playbook record to the compiled lane shape (no prose copy fields)."""
    dlc = normalize_dlc_required([str(x) for x in (raw.get("dlc_required") or [])])
    versions = [str(v) for v in (raw.get("versions") or [])]
    layer = raw.get("layer") or []
    if not isinstance(layer, list):
        layer = [layer]
    return {
        "id": str(raw.get("id", "")),
        "name": str(raw.get("name", "")),
        "trigger_conditions": list(raw.get("trigger_conditions") or []),
        "immediate_objectives": list(raw.get("immediate_objectives") or []),
        "priority_order": list(raw.get("priority_order") or []),
        "do_not_do": list(raw.get("do_not_do") or []),
        "exit_conditions": list(raw.get("exit_conditions") or []),
        "layer": [str(x) for x in layer],
        "dlc_required": dlc,
        "versions": versions,
        "source_ids": [str(x) for x in (raw.get("source_ids") or [])],
        "confidence": float(raw.get("confidence") or 0.0),
    }


def _load_evidence_by_record_id(kb_root: Path) -> dict[str, KnowledgeEvidenceType]:
    """Scan record files for ``id`` → ``evidence_type`` joins."""
    out: dict[str, KnowledgeEvidenceType] = {}
    roots: list[Path] = []
    for name in (
        "mechanics",
        "strategy",
        "failures",
        "doctrines",
        "entities",
        "playbooks",
        "production",
        "relations",
        "dlc",
    ):
        path = kb_root / name
        if path.exists():
            roots.append(path)

    files: list[Path] = []
    for root in roots:
        files.extend(sorted(root.rglob("*.jsonl")))
        files.extend(sorted(root.rglob("*.json")))

    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if path.suffix == ".jsonl":
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                _ingest_evidence_obj(obj, out)
        else:
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                _ingest_evidence_obj(obj, out)
            elif isinstance(obj, list):
                for item in obj:
                    if isinstance(item, dict):
                        _ingest_evidence_obj(item, out)
    return out


def _ingest_evidence_obj(obj: dict[str, Any], out: dict[str, KnowledgeEvidenceType]) -> None:
    rid = obj.get("id")
    if not rid:
        return
    evidence = _parse_evidence(obj.get("evidence_type"))
    if evidence is None:
        return
    out[str(rid).upper()] = evidence


def _load_sources(kb_root: Path) -> tuple[list[SourceReference], dict[str, SourceReference]]:
    path = kb_root / "sources" / "source_index.json"
    if not path.is_file():
        # Compiled snapshot layout.
        path = kb_root / "sources.json"
    if not path.is_file():
        return [], {}
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_sources: list[Any]
    if isinstance(data, dict) and "sources" in data:
        raw_sources = list(data["sources"] or [])
    elif isinstance(data, list):
        raw_sources = data
    else:
        raw_sources = []

    sources: list[SourceReference] = []
    by_id: dict[str, SourceReference] = {}
    for item in raw_sources:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("source_id") or "")
        if not sid:
            continue
        ref = SourceReference(
            source_id=sid,
            title=str(item.get("title") or ""),
            url=str(item.get("url") or ""),
            reliability_class=str(item.get("reliability_class") or ""),
            rimworld_version=item.get("rimworld_version"),
            dlc_relevance=item.get("dlc_relevance"),
            link_status=str(item.get("link_status") or ""),
        )
        sources.append(ref)
        by_id[sid] = ref
    return sources, by_id


def _load_playbooks_raw(kb_root: Path) -> list[dict[str, Any]]:
    playbooks: list[dict[str, Any]] = []
    playbook_dir = kb_root / "playbooks"
    if playbook_dir.is_dir():
        for path in sorted(playbook_dir.glob("*.json")):
            try:
                obj = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(obj, dict) and obj.get("id"):
                playbooks.append(obj)
    dlc_root = kb_root / "dlc"
    if dlc_root.is_dir():
        for path in sorted(dlc_root.glob("*/playbooks.jsonl")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("id"):
                    playbooks.append(obj)
    return playbooks


def _card_source_ids_valid(source_ids: list[str], known: dict[str, SourceReference]) -> bool:
    if not source_ids:
        return True
    return all(sid in known for sid in source_ids)


class KnowledgeCorpusLoader:
    """Loads research/rimworld_kb (or explicit root), classifies, and applies exclusions."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        rimworld_version: str = TARGET_VERSION_DEFAULT,
        active_dlcs: list[str] | None = None,
    ) -> None:
        self.root = resolve_kb_root(root)
        self.rimworld_version = rimworld_version
        self.active_dlcs = list(active_dlcs) if active_dlcs is not None else list(DEFAULT_ACTIVE_DLCS)
        self.master_index: dict[str, Any] = {}
        self.topic_index: dict[str, list[str]] = {}
        self.keyword_index: dict[str, list[str]] = {}
        self.entity_index: dict[str, list[str]] = {}
        self.strategy_index: dict[str, list[str]] = {}
        self.playbooks: list[dict[str, Any]] = []
        self.cards: list[KnowledgeCard] = []
        self.sources: list[SourceReference] = []
        self.diagnostics: LoaderDiagnostics = LoaderDiagnostics()

    def load(self) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
        kb = self.root
        master_path = kb / "master_index.json"
        if master_path.is_file():
            self.master_index = json.loads(master_path.read_text(encoding="utf-8"))
        else:
            self.master_index = {}

        fingerprint = compute_source_fingerprint(kb)
        sources, source_by_id = _load_sources(kb)
        self.sources = sources

        indexes = load_retrieval_indexes(kb)
        self.topic_index = indexes["topic_index"]
        self.keyword_index = indexes["keyword_index"]
        self.entity_index = indexes["entity_index"]
        self.strategy_index = indexes["strategy_index"]

        evidence_by_id = _load_evidence_by_record_id(kb)

        cards_path = kb / "retrieval" / "retrieval_cards.jsonl"
        if not cards_path.is_file():
            cards_path = kb / "cards.jsonl"

        diagnostics = LoaderDiagnostics(fingerprint=fingerprint)
        active: list[KnowledgeCard] = []

        if cards_path.is_file():
            for line in cards_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    raw = json.loads(stripped)
                except json.JSONDecodeError:
                    diagnostics.invalid_records += 1
                    continue
                if not isinstance(raw, dict):
                    diagnostics.invalid_records += 1
                    continue
                card = self._materialize_card(raw, evidence_by_id)
                if card is None:
                    diagnostics.invalid_records += 1
                    continue
                reason = self._exclusion_reason(card, source_by_id)
                if reason == "modded":
                    diagnostics.excluded_modded += 1
                    continue
                if reason == "version":
                    diagnostics.excluded_version += 1
                    continue
                if reason == "dlc":
                    diagnostics.excluded_dlc += 1
                    continue
                if reason == "source":
                    diagnostics.invalid_source_refs += 1
                    continue
                active.append(card)

        # Filter indexes to active card ids for callers/compiler.
        active_ids = {c.id for c in active}
        from rimplayer.knowledge.index import filter_index_to_ids

        self.topic_index = filter_index_to_ids(self.topic_index, active_ids)
        self.keyword_index = filter_index_to_ids(self.keyword_index, active_ids)
        self.entity_index = filter_index_to_ids(self.entity_index, active_ids)
        # strategy_index keys STRAT-* ids; keep as loaded (not card-id filtered).

        self.playbooks = self._filter_playbooks(_load_playbooks_raw(kb), source_by_id, diagnostics)

        diagnostics.loaded_count = len(active)
        self.cards = active
        self.diagnostics = diagnostics
        return active, sources, diagnostics

    def _materialize_card(
        self,
        raw: dict[str, Any],
        evidence_by_id: dict[str, KnowledgeEvidenceType],
    ) -> KnowledgeCard | None:
        card_id = raw.get("id")
        if not card_id:
            return None
        title = str(raw.get("title") or "")
        trigger_keywords = [str(x) for x in (raw.get("trigger_keywords") or [])]
        versions = [str(x) for x in (raw.get("versions") or [])]
        dlc_raw = [str(x) for x in (raw.get("dlc_required") or [])]
        dlc_norm = normalize_dlc_required(dlc_raw)
        source_ids = [str(x) for x in (raw.get("source_ids") or [])]
        layer = [str(x) for x in (raw.get("layer") or [])]

        knowledge_class, evidence, linked, contested, version_sensitive = classify_card(
            title=title,
            trigger_keywords=trigger_keywords,
            evidence_by_record_id=evidence_by_id,
        )
        if knowledge_class is KnowledgeClass.DOCTRINE:
            layer = tag_doctrine_layers(title, layer)

        try:
            confidence = float(raw.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0

        return KnowledgeCard(
            id=str(card_id),
            title=title,
            topics=[str(x) for x in (raw.get("topics") or [])],
            entities=[str(x) for x in (raw.get("entities") or [])],
            layer=layer,
            trigger_keywords=trigger_keywords,
            conditions=list(raw.get("conditions") or []),
            summary=str(raw.get("summary") or ""),
            actions=[str(x) for x in (raw.get("actions") or [])],
            warnings=[str(x) for x in (raw.get("warnings") or [])],
            source_ids=source_ids,
            confidence=confidence,
            versions=versions,
            dlc_required=dlc_norm,
            ai_importance=str(raw.get("ai_importance") or "MEDIUM"),
            knowledge_class=knowledge_class,
            evidence_type=evidence,
            linked_record_ids=linked,
            contested=contested,
            version_sensitive=version_sensitive,
        )

    def _exclusion_reason(
        self,
        card: KnowledgeCard,
        source_by_id: dict[str, SourceReference],
    ) -> str | None:
        if is_modded_only(
            versions=card.versions,
            dlc_required=card.dlc_required,
            evidence_type=card.evidence_type.value if card.evidence_type else None,
        ):
            return "modded"
        if not version_compatible(card.versions, target=self.rimworld_version):
            return "version"
        if not dlc_compatible(card.dlc_required, self.active_dlcs):
            return "dlc"
        if not _card_source_ids_valid(card.source_ids, source_by_id):
            return "source"
        return None

    def _filter_playbooks(
        self,
        raw_playbooks: list[dict[str, Any]],
        source_by_id: dict[str, SourceReference],
        diagnostics: LoaderDiagnostics,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in raw_playbooks:
            compact = compact_playbook(raw)
            pid = compact["id"]
            if not pid or pid in seen:
                continue
            evidence_raw = raw.get("evidence_type")
            evidence_s = str(evidence_raw) if evidence_raw is not None else None
            if is_modded_only(
                versions=compact["versions"],
                dlc_required=compact["dlc_required"],
                evidence_type=evidence_s,
            ):
                continue
            if not version_compatible(compact["versions"], target=self.rimworld_version):
                continue
            if not dlc_compatible(compact["dlc_required"], self.active_dlcs):
                continue
            if not _card_source_ids_valid(compact["source_ids"], source_by_id):
                continue
            seen.add(pid)
            out.append(compact)
        out.sort(key=lambda p: str(p["id"]))
        _ = diagnostics  # playbook exclusions are soft drops (not card diagnostic counters)
        return out


def load_corpus(
    root: Path | None = None,
    *,
    rimworld_version: str = TARGET_VERSION_DEFAULT,
    active_dlcs: list[str] | None = None,
) -> tuple[list[KnowledgeCard], list[SourceReference], LoaderDiagnostics]:
    """Convenience wrapper around ``KnowledgeCorpusLoader.load``."""
    return KnowledgeCorpusLoader(
        root,
        rimworld_version=rimworld_version,
        active_dlcs=active_dlcs,
    ).load()
