"""Relationship / social intelligence (WAVE 1 / Agent E — E101–E107)."""

from __future__ import annotations

from pydantic import Field

from rimplayer.intelligence.models.common import IntelModel, ProvenanceMap


class RelationshipNode(IntelModel):
    pawn_id: int
    name: str | None = None
    social_id: str | None = None


class RelationshipEdge(IntelModel):
    from_pawn_id: int
    to_pawn_id: int | None = None
    to_pawn_ref: str | None = None
    to_pawn_name: str | None = None
    relation_def_name: str
    # Normalized only when relation_def_name is a known observed kind.
    relation_kind: str | None = None


class RelationshipGraph(IntelModel):
    nodes: list[RelationshipNode] = Field(default_factory=list)
    edges: list[RelationshipEdge] = Field(default_factory=list)
    observation_tick: int | None = None
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class SocialRisk(IntelModel):
    """Observable concentration metrics only — no emotion inference (E105)."""

    edge_count: int = 0
    node_count: int = 0
    family_edge_count: int = 0
    lover_edge_count: int = 0
    bond_edge_count: int = 0
    max_degree: int = 0
    max_degree_pawn_id: int | None = None
    # Friend/rival / bereavement require opinions or death events — UNKNOWN.
    conflict_signal: str | None = None
    bereavement_concentration: str | None = None
    notes: list[str] = Field(default_factory=list)
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)


class SocialResilienceSummary(IntelModel):
    """Compact Grand-facing social summary (E106)."""

    pawn_count: int = 0
    relationship_edge_count: int = 0
    family_links: int = 0
    lover_links: int = 0
    animal_bonds: int = 0
    highest_degree_pawn_id: int | None = None
    highest_degree: int = 0
    conflict_data: str = "UNKNOWN"
    summary: str = ""
    provenance: ProvenanceMap = Field(default_factory=ProvenanceMap)
