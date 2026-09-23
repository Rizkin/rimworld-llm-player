"""WAVE 1 / Agent E — pawn dossier + relationship focused tests (E034, E101–E107)."""

from __future__ import annotations

import json
from pathlib import Path

from rimplayer.intelligence.collectors.pawns import (
    collect_pawn_dossiers,
    collect_pawn_dossiers_from_state,
)
from rimplayer.intelligence.collectors.social import (
    assess_social_risk,
    build_relationship_graph,
    grand_social_resilience_summary,
)
from rimplayer.intelligence.models.common import ProvenanceKind
from rimplayer.state import ColonyState

PROBE = Path(__file__).resolve().parents[2] / "artifacts" / "probes" / "colonists_detailed_v2.json"


def _load_probe() -> list[dict]:
    assert PROBE.is_file(), f"missing live probe fixture: {PROBE}"
    payload = json.loads(PROBE.read_text(encoding="utf-8"))
    assert isinstance(payload, list) and len(payload) >= 3
    return payload


def test_e034_three_distinct_pawn_dossiers_from_live_probe() -> None:
    batch = collect_pawn_dossiers(_load_probe(), observation_tick=12_000)
    assert len(batch.dossiers) == 3
    ids = {d.pawn_id for d in batch.dossiers}
    assert ids == {686, 689, 692}
    names = {d.name for d in batch.dossiers}
    assert names == {"Blackburn", "Wolfe", "Swirb"}
    assert batch.observation_tick == 12_000

    by_id = {d.pawn_id: d for d in batch.dossiers}

    blackburn = by_id[686]
    assert blackburn.age == 46.0
    assert blackburn.gender == "Male"
    assert blackburn.mood == 0.56
    assert blackburn.current_job == "Wait_Combat"
    assert any(t.name == "Psychopath" for t in blackburn.traits)
    assert any(s.name == "Melee" and s.level == 5 and s.passion == 2 for s in blackburn.skills)
    assert blackburn.health.health == 1.0
    assert blackburn.health.is_downed is False
    # Observed 0.0 — must not be coerced to a healthy invent.
    assert blackburn.health.moving == 0.0
    assert blackburn.health.consciousness == 0.0
    assert blackburn.health.manipulation is None
    assert blackburn.health.sight is None
    assert len(blackburn.health.hediffs) == 3
    assert any(h.def_name == "Gunshot" and h.is_permanent for h in blackburn.health.permanent_hediffs)
    assert any(bp.part_def_name == "Ear" for bp in blackburn.health.body_parts)
    assert blackburn.social.children_count == 1
    assert {r.relation_def_name for r in blackburn.social.direct_relations} == {"Parent", "Lover"}
    assert blackburn.needs.hunger is not None
    assert blackburn.needs.energy == 0.0  # observed zero, not coerced
    assert blackburn.provenance_of("skills") == ProvenanceKind.OBSERVED
    assert blackburn.provenance_of("equipment") == ProvenanceKind.UNKNOWN
    assert blackburn.provenance_of("ideology") == ProvenanceKind.UNKNOWN
    assert blackburn.provenance_of("xenotype") == ProvenanceKind.UNKNOWN
    assert blackburn.equipment is None
    assert blackburn.backstories is None
    assert blackburn.xenotype is None
    assert blackburn.ideology_membership is None
    assert blackburn.royal_title is None
    assert blackburn.mechanitor is None
    assert blackburn.pregnancy is None
    assert blackburn.combat.equipment_known is False
    assert blackburn.combat.shooting_level == 1
    assert blackburn.combat.melee_level == 5

    swirb = by_id[692]
    assert swirb.age == 55.0
    assert any(t.label == "pyromaniac" for t in swirb.traits)
    assert any(r.relation_def_name == "Bond" for r in swirb.social.direct_relations)
    assert swirb.social.children_count == 0
    assert len(swirb.health.hediffs) == 1

    wolfe = by_id[689]
    assert wolfe.age == 63.0
    assert wolfe.social.direct_relations == []
    assert wolfe.social.children_count == 1
    assert wolfe.health.hediffs == []
    assert any(t.name == "Transhumanist" for t in wolfe.traits)


def test_e031_unsupported_fields_stay_null() -> None:
    batch = collect_pawn_dossiers(_load_probe())
    for dossier in batch.dossiers:
        assert dossier.backstories is None
        assert dossier.equipment is None
        assert dossier.apparel is None
        assert dossier.genes is None
        assert dossier.psycasts is None
        assert dossier.growth_stage is None
        assert dossier.explicit_incapabilities is None
        assert dossier.provenance_of("backstories") == ProvenanceKind.UNKNOWN
        assert dossier.provenance_of("royalty") == ProvenanceKind.UNKNOWN


def test_e101_relationship_graph_from_direct_relations() -> None:
    batch = collect_pawn_dossiers(_load_probe(), observation_tick=99)
    graph = build_relationship_graph(batch)
    assert len(graph.nodes) == 3
    assert graph.observation_tick == 99
    kinds = {e.relation_def_name for e in graph.edges}
    assert "Parent" in kinds
    assert "Lover" in kinds
    assert "Bond" in kinds
    parent_edge = next(e for e in graph.edges if e.relation_def_name == "Parent" and e.from_pawn_id == 686)
    assert parent_edge.to_pawn_id == 689
    assert parent_edge.relation_kind == "parent"
    bond_edge = next(e for e in graph.edges if e.relation_def_name == "Bond")
    assert bond_edge.from_pawn_id == 692
    assert bond_edge.relation_kind == "bond"


def test_e104_social_risk_no_emotion_inference() -> None:
    batch = collect_pawn_dossiers(_load_probe())
    graph = build_relationship_graph(batch)
    risk = assess_social_risk(graph)
    assert risk.edge_count == len(graph.edges)
    assert risk.family_edge_count >= 1
    assert risk.lover_edge_count >= 1
    assert risk.bond_edge_count >= 1
    assert risk.conflict_signal is None
    assert risk.bereavement_concentration is None
    assert risk.provenance.get("conflict_signal") == ProvenanceKind.UNKNOWN
    summary = grand_social_resilience_summary(batch, graph, risk)
    assert summary.conflict_data == "UNKNOWN"
    assert "conflict=UNKNOWN" in summary.summary
    assert summary.pawn_count == 3


def test_collect_from_colony_state_merged_rows() -> None:
    """Observer-flattened rows (no wrap) still produce dossiers."""
    from rimplayer.observer import flatten_colonist_rows

    flat = flatten_colonist_rows(_load_probe())
    state = ColonyState(game_tick=500, pawns=flat)
    batch = collect_pawn_dossiers_from_state(state)
    assert batch.observation_tick == 500
    assert len(batch.dossiers) == 3
    assert all(d.skills for d in batch.dossiers)


def test_moving_zero_not_treated_as_missing() -> None:
    batch = collect_pawn_dossiers(_load_probe())
    for dossier in batch.dossiers:
        # Probe shows moving/consciousness 0.0 for active pawns — keep as observed.
        assert dossier.health.moving == 0.0
        assert dossier.provenance_of("moving") == ProvenanceKind.OBSERVED


def test_intelligence_package_has_no_action_executor_import() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            # Skip module/docstring prose that mentions the forbidden name.
            if stripped.startswith(('"""', "'''", '"', "'")):
                continue
            if stripped.startswith("from ") or stripped.startswith("import "):
                if "ActionExecutor" in stripped or "AllowedMutation" in stripped:
                    raise AssertionError(f"mutation import in {path}: {line}")
