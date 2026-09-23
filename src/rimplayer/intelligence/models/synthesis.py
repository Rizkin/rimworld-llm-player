"""StrategicSynthesis models (WAVE 3 / Agent K — J001–J008 ownership in intel).

Evidence-backed SWOT + constraints only. Never invent DLC/ideology detail.
Questions must cite evidence gaps — no free-form mystery claims.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    IntelModel,
    SeverityBand,
)


class SynthesisItemKind(StrEnum):
    STRENGTH = "STRENGTH"
    WEAKNESS = "WEAKNESS"
    OPPORTUNITY = "OPPORTUNITY"
    THREAT = "THREAT"
    HARD_CONSTRAINT = "HARD_CONSTRAINT"
    SINGLE_POINT_FAILURE = "SINGLE_POINT_FAILURE"
    STRATEGIC_DEPENDENCY = "STRATEGIC_DEPENDENCY"
    BOTTLENECK = "BOTTLENECK"


class StrategicItem(IntelModel):
    """J001–J008 finding with evidence + provenance (no invented severity)."""

    item_id: str
    kind: SynthesisItemKind
    category: str
    severity: SeverityBand = SeverityBand.UNKNOWN
    title: str
    evidence: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED
    affected_systems: list[str] = Field(default_factory=list)
    observation_tick: int = 0
    source_refs: list[str] = Field(default_factory=list)


class StrategicQuestion(IntelModel):
    """Evidence-gap question that can drive lexical RAG (J008 / K001)."""

    question_id: str
    question: str
    evidence_gap: str
    related_item_ids: list[str] = Field(default_factory=list)
    rag_topics: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class StrategicSynthesis(IntelModel):
    """Colony SWOT + constraints / SPF / dependencies / bottlenecks."""

    observation_tick: int = 0
    strengths: list[StrategicItem] = Field(default_factory=list)
    weaknesses: list[StrategicItem] = Field(default_factory=list)
    opportunities: list[StrategicItem] = Field(default_factory=list)
    threats: list[StrategicItem] = Field(default_factory=list)
    hard_constraints: list[StrategicItem] = Field(default_factory=list)
    single_point_failures: list[StrategicItem] = Field(default_factory=list)
    strategic_dependencies: list[StrategicItem] = Field(default_factory=list)
    bottlenecks: list[StrategicItem] = Field(default_factory=list)
    questions: list[StrategicQuestion] = Field(default_factory=list)
    degraded_domains: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def all_items(self) -> list[StrategicItem]:
        return [
            *self.strengths,
            *self.weaknesses,
            *self.opportunities,
            *self.threats,
            *self.hard_constraints,
            *self.single_point_failures,
            *self.strategic_dependencies,
            *self.bottlenecks,
        ]
