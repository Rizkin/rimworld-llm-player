"""Planner brief models (WAVE 3 / Agent K — K101–K303).

Doctrine / semantic intent surfaces only. No ActionIntent, no RIMAPI routes,
no cell coordinates (candidate/project IDs only). Needle stays compact.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from rimplayer.intelligence.models.common import FieldProvenance, IntelModel


class BriefSectionId(StrEnum):
    """GrandStartupBrief section order (K101)."""

    GAME = "GAME"
    WORLD = "WORLD"
    MAP = "MAP"
    RESOURCES = "RESOURCES"
    CAPABILITIES = "CAPABILITIES"
    PAWN_DEVELOPMENT = "PAWN_DEVELOPMENT"
    ECONOMY = "ECONOMY"
    CONSTRUCTION = "CONSTRUCTION"
    DEFENSE = "DEFENSE"
    FACTIONS = "FACTIONS"
    QUESTS = "QUESTS"
    DLC = "DLC"
    CALENDAR = "CALENDAR"
    RISKS = "RISKS"
    OPPORTUNITIES = "OPPORTUNITIES"
    CONSTRAINTS = "CONSTRAINTS"
    KB_REFERENCES = "KB_REFERENCES"


# Default hard character budgets (intelligence-local; loop may override).
DEFAULT_GRAND_BRIEF_CHARS = 12_000
DEFAULT_COMMANDER_BRIEF_CHARS = 6_000
DEFAULT_NEEDLE_BRIEF_CHARS = 2_000


class BriefSection(IntelModel):
    section_id: BriefSectionId
    title: str
    lines: list[str] = Field(default_factory=list)

    @property
    def text(self) -> str:
        body = "\n".join(f"- {line}" for line in self.lines if line.strip())
        return f"## {self.title}\n{body}".strip() if body else f"## {self.title}\n- (empty)"


class GrandStartupBrief(IntelModel):
    """K101–K107 Grand input — doctrine consumers only (Phase 23: no ActionIntent)."""

    observation_tick: int = 0
    intelligence_snapshot_id: str | None = None
    strategic_synthesis_id: str | None = None
    degraded_domains: list[str] = Field(default_factory=list)
    freshness_ok: bool = True
    freshness_code: str | None = None
    sections: list[BriefSection] = Field(default_factory=list)
    truncated_section_ids: list[BriefSectionId] = Field(default_factory=list)
    char_budget: int = DEFAULT_GRAND_BRIEF_CHARS
    char_used: int = 0
    degraded: bool = False
    baseline_fallback: bool = False
    synthesis_item_ids: list[str] = Field(default_factory=list)
    kb_reference_ids: list[str] = Field(default_factory=list)
    text: str = ""
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class CommanderObjective(IntelModel):
    """~48h plan objective (K201–K204). Semantic only — no mutation commands."""

    objective_id: str
    title: str
    why: str
    priority: str = "P1"  # P0 / P1 / P2
    prerequisites: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)
    role_class: str | None = None
    success_criteria: list[str] = Field(default_factory=list)
    abort_criteria: list[str] = Field(default_factory=list)
    horizon_hours: int = 48
    candidate_ids: list[str] = Field(default_factory=list)
    project_ids: list[str] = Field(default_factory=list)
    source_item_ids: list[str] = Field(default_factory=list)


class CommanderBrief(IntelModel):
    """Commander grounded brief — objectives + compact risks/deadlines."""

    observation_tick: int = 0
    intelligence_snapshot_id: str | None = None
    strategic_synthesis_id: str | None = None
    degraded_domains: list[str] = Field(default_factory=list)
    freshness_ok: bool = True
    freshness_code: str | None = None
    objectives: list[CommanderObjective] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    opportunities: list[str] = Field(default_factory=list)
    deadlines: list[str] = Field(default_factory=list)
    capability_gaps: list[str] = Field(default_factory=list)
    kb_reference_ids: list[str] = Field(default_factory=list)
    char_budget: int = DEFAULT_COMMANDER_BRIEF_CHARS
    char_used: int = 0
    truncated: bool = False
    degraded: bool = False
    text: str = ""
    notes: list[str] = Field(default_factory=list)
    provenance: FieldProvenance = FieldProvenance.DERIVED


class NeedleCompactBrief(IntelModel):
    """K301–K303 Needle compact context — not full dossiers; no RAG by default."""

    observation_tick: int = 0
    objective: str | None = None
    deltas: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    candidate_actions: list[str] = Field(default_factory=list)
    recent_outcomes: list[str] = Field(default_factory=list)
    capability_summary: list[str] = Field(default_factory=list)
    near_term_deadlines: list[str] = Field(default_factory=list)
    char_budget: int = DEFAULT_NEEDLE_BRIEF_CHARS
    char_used: int = 0
    truncated: bool = False
    degraded: bool = False
    text: str = ""
    notes: list[str] = Field(
        default_factory=lambda: [
            "Needle RAG is OFF for intelligence KB queries (K001–K007).",
            "No full pawn/map dossiers — compact labels only.",
        ]
    )
    provenance: FieldProvenance = FieldProvenance.DERIVED
