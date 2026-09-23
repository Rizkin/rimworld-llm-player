"""Shared Pydantic contracts for the RimWorld knowledge layer."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeEvidenceType(StrEnum):
    MECHANIC_FACT = "MECHANIC_FACT"
    GAME_DATA = "GAME_DATA"
    OFFICIAL_STATEMENT = "OFFICIAL_STATEMENT"
    COMMON_CONSENSUS = "COMMON_CONSENSUS"
    COMMON_STRATEGY = "COMMON_STRATEGY"
    NICHE_STRATEGY = "NICHE_STRATEGY"
    CONTESTED = "CONTESTED"
    VERSION_SENSITIVE = "VERSION_SENSITIVE"
    ANECDOTAL = "ANECDOTAL"
    INFERENCE = "INFERENCE"


class KnowledgeClass(StrEnum):
    FACT = "FACT"
    STRATEGY = "STRATEGY"
    PLAYBOOK = "PLAYBOOK"
    FAILURE_MODE = "FAILURE_MODE"
    DOCTRINE = "DOCTRINE"
    OTHER = "OTHER"


class KnowledgeLayer(StrEnum):
    GRAND = "GRAND"
    COMMANDER = "COMMANDER"
    NEEDLE = "NEEDLE"
    REFLEX = "REFLEX"


class KnowledgeCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    topics: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    layer: list[str] = Field(default_factory=list)
    trigger_keywords: list[str] = Field(default_factory=list)
    conditions: list[Any] = Field(default_factory=list)
    summary: str = ""
    actions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    versions: list[str] = Field(default_factory=list)
    dlc_required: list[str] = Field(default_factory=list)
    ai_importance: str = "MEDIUM"
    knowledge_class: KnowledgeClass = KnowledgeClass.OTHER
    evidence_type: KnowledgeEvidenceType | None = None
    linked_record_ids: list[str] = Field(default_factory=list)
    contested: bool = False
    version_sensitive: bool = False


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    title: str = ""
    url: str = ""
    reliability_class: str = ""
    rimworld_version: str | None = None
    dlc_relevance: list[str] | str | None = None
    link_status: str = ""


class KnowledgeQueryContext(BaseModel):
    """Retrieval query context (spec K0105). ``layer`` is required; all else optional."""

    model_config = ConfigDict(extra="forbid")

    layer: KnowledgeLayer
    rimworld_version: str = "1.5"
    active_dlcs: list[str] = Field(
        default_factory=lambda: ["Royalty", "Ideology", "Biotech", "Anomaly"]
    )
    topics: list[str] | None = None
    entities: list[str] | None = None
    trigger_keywords: list[str] | None = None
    biome: str | None = None
    storyteller: str | None = None
    difficulty: str | None = None
    colony_phase: str | None = None
    colony_day: int | None = None
    population: int | None = None
    food_state: str | None = None
    food_days: float | None = None
    combat_state: str | None = None
    medical_state: str | None = None
    temperature_state: str | None = None
    power_state: str | None = None
    research_state: str | None = None
    wealth_state: str | None = None
    season: str | None = None
    domain: str | None = None
    doctrine_name: str | None = None
    personality_preset: str | None = None
    alerts: list[str] | None = None
    post_raid: bool | None = None
    construction_backlog: int | None = None


class KnowledgeHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_id: str
    score: float
    match_reasons: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    knowledge_class: KnowledgeClass = KnowledgeClass.OTHER
    evidence_type: KnowledgeEvidenceType | None = None
    version_compatibility: bool = True
    dlc_compatibility: bool = True


class KnowledgeBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facts: list[KnowledgeHit] = Field(default_factory=list)
    strategies: list[KnowledgeHit] = Field(default_factory=list)
    playbooks: list[KnowledgeHit] = Field(default_factory=list)
    failure_modes: list[KnowledgeHit] = Field(default_factory=list)
    doctrines: list[KnowledgeHit] = Field(default_factory=list)
    other_cards: list[KnowledgeHit] = Field(default_factory=list)
    query: KnowledgeQueryContext | None = None
    corpus_fingerprint: str | None = None
    retrieval_id: str | None = None


class LoaderDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    loaded_count: int = 0
    excluded_version: int = 0
    excluded_dlc: int = 0
    excluded_modded: int = 0
    invalid_source_refs: int = 0
    invalid_records: int = 0
    fingerprint: str | None = None


class KnowledgeStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "shadow"
    loaded: bool = False
    kb_root: str | None = None
    snapshot_dir: str | None = None
    card_count: int = 0
    source_count: int = 0
    corpus_fingerprint: str | None = None
    diagnostics: LoaderDiagnostics | None = None


class KnowledgeRetrievalRecord(BaseModel):
    """Ledger row shape for ``knowledge_retrievals`` (Phase 2 wiring)."""

    model_config = ConfigDict(extra="forbid")

    retrieval_id: str
    run_id: str | None = None
    timeline_id: str | None = None
    game_tick: int | None = None
    layer: KnowledgeLayer
    query_json: str = "{}"
    card_ids_json: str = "[]"
    source_ids_json: str = "[]"
    fact_count: int = 0
    strategy_count: int = 0
    playbook_count: int = 0
    context_chars: int = 0
    corpus_fingerprint: str | None = None
    kb_mode: str = "shadow"
    latency_ms: float | None = None
    created_at: str | None = None
