"""Relationship graph + social risk from pawn dossiers (E101–E107).

Read-only. Friend/rival / bereavement stay UNKNOWN without opinions endpoints.
"""

from __future__ import annotations

from collections import defaultdict

from rimplayer.intelligence.models.common import FieldProvenance, ProvenanceMap
from rimplayer.intelligence.models.pawns import PawnDossier, PawnDossierBatch
from rimplayer.intelligence.models.social import (
    RelationshipEdge,
    RelationshipGraph,
    RelationshipNode,
    SocialResilienceSummary,
    SocialRisk,
)

_FAMILY_KINDS = frozenset({"Parent", "Child", "Sibling"})
_LOVER_KINDS = frozenset({"Lover", "Spouse", "Fiance"})
_BOND_KINDS = frozenset({"Bond"})

# Observed RelationDef → normalized kind (only when name matches exactly).
_KIND_MAP = {
    "Parent": "parent",
    "Child": "child",
    "Sibling": "sibling",
    "Spouse": "spouse",
    "Lover": "lover",
    "Fiance": "fiance",
    "Bond": "bond",
}


def build_relationship_graph(
    batch: PawnDossierBatch,
) -> RelationshipGraph:
    nodes: list[RelationshipNode] = []
    edges: list[RelationshipEdge] = []
    for dossier in batch.dossiers:
        nodes.append(
            RelationshipNode(
                pawn_id=dossier.pawn_id,
                name=dossier.name,
                social_id=dossier.social.social_id,
            )
        )
        for rel in dossier.social.direct_relations:
            kind = _KIND_MAP.get(rel.relation_def_name)
            edges.append(
                RelationshipEdge(
                    from_pawn_id=dossier.pawn_id,
                    to_pawn_id=rel.other_pawn_numeric_id,
                    to_pawn_ref=rel.other_pawn_id,
                    to_pawn_name=rel.other_pawn_name,
                    relation_def_name=rel.relation_def_name,
                    relation_kind=kind,
                )
            )
    nodes.sort(key=lambda n: n.pawn_id)
    edges.sort(
        key=lambda e: (
            e.from_pawn_id,
            e.relation_def_name,
            e.to_pawn_id if e.to_pawn_id is not None else -1,
            e.to_pawn_ref or "",
        )
    )
    prov = ProvenanceMap(
        fields={
            "nodes": FieldProvenance.OBSERVED,
            "edges": FieldProvenance.OBSERVED if edges else FieldProvenance.UNKNOWN,
            "friend_rival": FieldProvenance.UNKNOWN,
        }
    )
    return RelationshipGraph(
        nodes=nodes,
        edges=edges,
        observation_tick=batch.observation_tick,
        provenance=prov,
    )


def assess_social_risk(graph: RelationshipGraph) -> SocialRisk:
    """Concentration metrics from direct_relations only — no emotion inference."""
    degree: dict[int, int] = defaultdict(int)
    family = 0
    lover = 0
    bond = 0
    for edge in graph.edges:
        degree[edge.from_pawn_id] += 1
        if edge.to_pawn_id is not None:
            degree[edge.to_pawn_id] += 1
        if edge.relation_def_name in _FAMILY_KINDS:
            family += 1
        elif edge.relation_def_name in _LOVER_KINDS:
            lover += 1
        elif edge.relation_def_name in _BOND_KINDS:
            bond += 1

    max_degree = 0
    max_pawn: int | None = None
    for pawn_id, count in sorted(degree.items()):
        if count > max_degree:
            max_degree = count
            max_pawn = pawn_id

    notes: list[str] = [
        "conflict_signal=UNKNOWN (opinions not probed)",
        "bereavement_concentration=UNKNOWN (no death-event feed)",
    ]
    if family:
        notes.insert(0, f"family_edges={family}")
    if lover:
        notes.insert(0 if not family else 1, f"lover_edges={lover}")
    if bond:
        notes.append(f"bond_edges={bond}")

    prov = ProvenanceMap(
        fields={
            "edge_count": FieldProvenance.DERIVED,
            "family_edge_count": FieldProvenance.DERIVED,
            "lover_edge_count": FieldProvenance.DERIVED,
            "bond_edge_count": FieldProvenance.DERIVED,
            "max_degree": FieldProvenance.DERIVED,
            "conflict_signal": FieldProvenance.UNKNOWN,
            "bereavement_concentration": FieldProvenance.UNKNOWN,
        }
    )
    return SocialRisk(
        edge_count=len(graph.edges),
        node_count=len(graph.nodes),
        family_edge_count=family,
        lover_edge_count=lover,
        bond_edge_count=bond,
        max_degree=max_degree,
        max_degree_pawn_id=max_pawn,
        conflict_signal=None,
        bereavement_concentration=None,
        notes=notes,
        provenance=prov,
    )


def grand_social_resilience_summary(
    batch: PawnDossierBatch,
    graph: RelationshipGraph | None = None,
    risk: SocialRisk | None = None,
) -> SocialResilienceSummary:
    """Compact Grand summary (E106)."""
    graph = graph or build_relationship_graph(batch)
    risk = risk or assess_social_risk(graph)
    summary = (
        f"{risk.node_count} pawns, {risk.edge_count} direct relations "
        f"(family={risk.family_edge_count}, lover={risk.lover_edge_count}, "
        f"bond={risk.bond_edge_count}); conflict=UNKNOWN"
    )
    prov = ProvenanceMap(
        fields={
            "summary": FieldProvenance.DERIVED,
            "conflict_data": FieldProvenance.UNKNOWN,
        }
    )
    return SocialResilienceSummary(
        pawn_count=risk.node_count,
        relationship_edge_count=risk.edge_count,
        family_links=risk.family_edge_count,
        lover_links=risk.lover_edge_count,
        animal_bonds=risk.bond_edge_count,
        highest_degree_pawn_id=risk.max_degree_pawn_id,
        highest_degree=risk.max_degree,
        conflict_data="UNKNOWN",
        summary=summary,
        provenance=prov,
    )


def dossiers_by_id(batch: PawnDossierBatch) -> dict[int, PawnDossier]:
    return {d.pawn_id: d for d in batch.dossiers}
