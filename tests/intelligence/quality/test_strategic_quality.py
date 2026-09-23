"""P50-02 strategic quality offline tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rimplayer.intelligence.analyzers.construction import (
    DEFERRED_REASON_CODES,
    analyze_construction,
    deferred_reason_code,
    explain_portfolio,
    portfolio_collective_cost,
)
from rimplayer.intelligence.analyzers.dlc import analyze_dlc_semantics
from rimplayer.intelligence.analyzers.human_capital import (
    analyze_human_capital,
    build_capability_matrix,
    build_development_plans,
    explain_role_fitness,
    marginal_recruit_value,
)
from rimplayer.intelligence.analyzers.topology import (
    analyze_topology,
    apply_geothermal_power_scores,
    clear_topology_cache,
)
from rimplayer.intelligence.analyzers.wildlife import analyze_wildlife_strategy
from rimplayer.intelligence.analyzers.world import (
    approximate_world_distance,
    derive_world_summaries,
    evaluate_quest,
    faction_summary_from_goodwill,
)
from rimplayer.intelligence.collectors.dlc import collect_dlc_surfaces
from rimplayer.intelligence.models.construction import PortfolioBucket
from rimplayer.intelligence.models.human_capital import RoleFamily
from rimplayer.intelligence.models.pawns import PawnDossierBatch
from rimplayer.intelligence.models.wildlife import (
    HuntClass,
    OpportunityKind,
    PredatorProximityRisk,
    PredatorRiskBand,
    WildlifeDossier,
    WildlifeOpportunity,
)
from rimplayer.intelligence.models.world import (
    FactionDossier,
    FactionPosture,
    QuestDossier,
    SettlementRef,
)
from rimplayer.models import FoodBand
from tests.unit.intelligence.fixtures_wave5 import (
    pawn,
    temperate_colony_state,
    temperate_resources,
)

QUALITY = Path(__file__).resolve().parent


def test_pawn_strategy_cases_json_min_30() -> None:
    payload = json.loads((QUALITY / "pawn_strategy_cases.json").read_text(encoding="utf-8"))
    assert len(payload["cases"]) >= 30
    for case in payload["cases"]:
        skills = {
            k: (v[0], v[1]) if isinstance(v, list) else v for k, v in case["skills"].items()
        }
        disabled = ["Construction"] if "incapable" in case["case_id"] else []
        is_dead = "dead" in case["case_id"]
        is_downed = "downed" in case["case_id"]
        mechanitor = True if "mechanitor" in case["case_id"] else None
        d = pawn(
            1,
            case["case_id"],
            skill_map=skills or {"Cooking": 1},
            disabled_work=disabled,
            is_dead=is_dead,
            is_downed=is_downed,
            mechanitor=mechanitor,
        )
        if "psylink" in case["case_id"]:
            d = d.model_copy(update={"psylink_level": 2})
        if "ideology_leader" in case["case_id"]:
            d = d.model_copy(update={"ideology_role": "Leader"})
        if "moral_guide" in case["case_id"]:
            d = d.model_copy(update={"ideology_role": "Moral Guide"})
        if "specialist" in case["case_id"]:
            d = d.model_copy(update={"ideology_role": "Specialist"})
        role = RoleFamily(case["focus_role"])
        dump = explain_role_fitness(d, role)
        for key in case["expect_explain_keys"]:
            assert key in dump
        assert "components" in dump
        assert isinstance(dump["components"], dict)


def test_role_explainability_debug_dump() -> None:
    d = pawn(1, "Doc", skill_map={"Medicine": (8, 2), "Shooting": 3})
    dump = explain_role_fitness(d, RoleFamily.DOCTOR)
    assert dump["capable"] is True
    assert "skill_score" in dump["components"]
    assert "PASSION" in " ".join(dump["reason_codes"]) or dump["components"]["passion_bonus"] > 0


def test_development_plan_ordering_coverage_first() -> None:
    # Colony missing doctor — coverage must assign a medicine-capable primary.
    colony = [
        pawn(1, "Cook", skill_map={"Cooking": (8, 2), "Medicine": (6, 1), "Construction": 2}),
        pawn(2, "Grow", skill_map={"Plants": (8, 2), "Cooking": 2, "Construction": 2}),
    ]
    matrix = build_capability_matrix(colony)
    plans = build_development_plans(colony, matrix)
    cook_plan = next(p for p in plans if p.pawn_id == 1)
    assert cook_plan.primary_role == RoleFamily.DOCTOR
    assert any(c.conflict_code for c in matrix.conflicts) or RoleFamily.DOCTOR in matrix.single_point_failures


def test_marginal_recruit_same_candidate_two_colonies() -> None:
    cand = pawn(99, "Medic", skill_map={"Medicine": (8, 2), "Cooking": 2})
    thin = [
        pawn(1, "Cook", skill_map={"Cooking": (7, 1), "Plants": 3, "Construction": 2}),
        pawn(2, "Grow", skill_map={"Plants": (7, 1), "Cooking": 2, "Construction": 2}),
    ]
    rich = thin + [
        pawn(3, "Doc", skill_map={"Medicine": (9, 2), "Cooking": 2}),
        pawn(4, "Doc2", skill_map={"Medicine": (7, 1), "Cooking": 2}),
    ]
    m_thin = build_capability_matrix(thin)
    m_rich = build_capability_matrix(rich)
    v_thin = marginal_recruit_value(m_thin, cand, colony_dossiers=thin)
    v_rich = marginal_recruit_value(m_rich, cand, colony_dossiers=rich)
    assert "doctor" in v_thin["roles_improved"]
    assert v_thin["fit_band"] in {"ATTRACTIVE", "CONDITIONAL"}
    # Same recruit is less critical once doctor coverage is already strong.
    assert RoleFamily.DOCTOR not in {
        RoleFamily(r) for r in v_rich["fills_gaps"]
    } or v_rich["fit_band"] in {"LOW_PRIORITY", "NOT_USEFUL", "CONDITIONAL"}
    assert v_thin["before"]["doctor"]["coverage"] in {"NONE", "SINGLE_POINT_FAILURE"}
    assert v_rich["before"]["doctor"]["capable_count"] >= 2


def test_construction_deferred_reason_codes_and_portfolio() -> None:
    state = temperate_colony_state(power_margin=None)
    # Force labor pressure via no builders.
    state = state.model_copy(
        update={
            "derived": state.derived.model_copy(update={"builder_candidates": 0, "living_colonists": 3})
        }
    )
    plan = analyze_construction(state, resources=temperate_resources())
    deferred = [p for p in plan.projects if p.bucket == PortfolioBucket.DEFERRED]
    later = [p for p in plan.projects if p.bucket == PortfolioBucket.LATER]
    assert deferred or later
    for proj in deferred + later:
        code = deferred_reason_code(proj)
        assert code in DEFERRED_REASON_CODES
        assert code in proj.reason_codes or f"DEFERRED_{code}" in proj.reason_codes
    cost = portfolio_collective_cost(plan)
    assert "relative_costs" in cost
    expl = explain_portfolio(plan, observed_counts=(0, 0, 3, 6))
    assert "narrative" in expl


def test_explain_live_90036_shape_narrative() -> None:
    """Explain capture shape must/next/later/deferred — live report was 0/0/3/6."""
    state = temperate_colony_state(power_margin=5.0)
    plan = analyze_construction(state, resources=temperate_resources())
    expl = explain_portfolio(plan)
    assert set(expl["counts"]) == {"must", "next", "later", "deferred"}
    assert isinstance(expl["deferred_reason_histogram"], dict)


def test_map_candidate_diversity_and_dedupe() -> None:
    clear_topology_cache()
    names = [["WaterDeep"] * 24 for _ in range(24)]
    for z in range(1, 8):
        for x in range(1, 8):
            names[z][x] = "Soil"
    for z in range(14, 22):
        for x in range(14, 22):
            names[z][x] = "SoilRich"
    for z in range(1, 6):
        for x in range(16, 22):
            names[z][x] = "Soil"
    from tests.unit.intelligence.fixtures_wave5 import rle_terrain

    d = analyze_topology(rle_terrain(names), colony_origin=(4, 4), map_id=42)
    assert len(d.base_candidates) >= 2
    with_geo = apply_geothermal_power_scores(
        d.base_candidates,
        geothermal_centroids=[(18, 18)],
    )
    assert any(c.power_score is not None and c.power_score > 0 for c in with_geo)
    ids = [c.candidate_id for c in d.base_candidates]
    assert len(ids) == len(set(ids))


def test_world_derived_summaries() -> None:
    factions = [
        FactionDossier(faction_id="a", name="Allies", goodwill=80, posture=FactionPosture.NEEDS_PROBE),
        FactionDossier(faction_id="h", name="Hostiles", goodwill=-80, posture=FactionPosture.NEEDS_PROBE),
        FactionDossier(faction_id="n", name="Neutral", goodwill=0, posture=FactionPosture.NEEDS_PROBE),
    ]
    summary = faction_summary_from_goodwill(factions)
    assert summary["goodwill_observed_count"] == 3
    assert summary["relations_route"] == "unsupported"
    dist = approximate_world_distance(
        origin_tile_id="t0",
        target_tile_id="t1",
        origin_coords=(0.0, 0.0),
        target_coords=(3.0, 4.0),
    )
    assert dist["kind"] == "APPROXIMATE_WORLD_DISTANCE"
    assert dist["status"] == "APPROXIMATE"
    settlements = [
        SettlementRef(settlement_id="s1", tile_id="t1", is_player=False, tradeable=True),
        SettlementRef(settlement_id="s2", tile_id="t2", is_player=False),
    ]
    world = derive_world_summaries(
        origin_tile_id="t0",
        settlements=settlements,
        factions=factions,
        tile_coords={"t0": (0.0, 0.0), "t1": (2.0, 2.0), "t2": (5.0, 1.0)},
    )
    assert world["faction_summary"]["faction_count"] == 3
    assert world["approximate_distances"]


def test_quest_cases_json_min_20() -> None:
    payload = json.loads((QUALITY / "quest_strategy_cases.json").read_text(encoding="utf-8"))
    assert len(payload["cases"]) >= 20
    for case in payload["cases"]:
        q = QuestDossier(**case["quest"])
        ctx = case["context"]
        food = ctx.get("food_band")
        food_band = FoodBand(food) if food else None
        ev = evaluate_quest(
            q,
            food_band=food_band,
            caravan_status=ctx.get("caravan_status"),
            colony_stable=ctx.get("colony_stable"),
        )
        assert ev.auto_accept_forbidden is True
        assert ev.combat_pressure.value == "UNKNOWN"


def test_wildlife_strategy_split() -> None:
    dossier = WildlifeDossier(
        safe_hunt_ids=[1],
        caution_hunt_ids=[2],
        dangerous_hunt_ids=[3],
        unknown_hunt_ids=[4],
        opportunities=[
            WildlifeOpportunity(animal_id=5, kind=OpportunityKind.TAME, hunt_class=HuntClass.SAFE),
            WildlifeOpportunity(animal_id=3, kind=OpportunityKind.AVOID, hunt_class=HuntClass.DANGEROUS),
        ],
        predator_risk=PredatorProximityRisk(band=PredatorRiskBand.NONE, predator_or_manhunter_count=0),
    )
    strat = analyze_wildlife_strategy(dossier)
    assert strat["auto_designate_forbidden"] is True
    assert 1 in strat["hunt"]["safe"]
    assert 3 in strat["avoid"]
    assert 5 in strat["tame"]


def test_dlc_semantics_no_insectoid_anomaly_proxy() -> None:
    surfaces = collect_dlc_surfaces(
        mods=[
            {"package_id": "ludeon.rimworld.royalty"},
            {"package_id": "ludeon.rimworld.ideology"},
            {"package_id": "ludeon.rimworld.biotech"},
            {"package_id": "ludeon.rimworld.anomaly"},
        ],
        insectoid_count=7,
        creatures_summary={"insectoids_count": 7},
    )
    assert surfaces.anomaly.insectoid_count is None
    assert surfaces.anomaly.insectoid_availability.value == "NOT_EXPOSED"
    sem = analyze_dlc_semantics(surfaces)
    anomaly = sem["by_dlc"]["Anomaly"]
    assert anomaly["insectoid_count_ignored_for_anomaly"] is True
    assert anomaly["bands"]["observed_engagement"] == "UNKNOWN"
    assert anomaly["bands"]["progression"] == "UNKNOWN"
    assert "insectoid-as-Anomaly proxy" in " ".join(anomaly["notes"])
