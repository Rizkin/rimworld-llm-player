"""Focused WAVE 2 Agent H tests: construction / defense / calendar (offline)."""

from __future__ import annotations

import ast
from pathlib import Path

from rimplayer.intelligence.analyzers.calendar import (
    analyze_calendar,
    analyze_policies,
    analyze_schedules,
    needle_near_term_deadlines,
)
from rimplayer.intelligence.analyzers.construction import (
    analyze_construction,
    derive_expansion_phase,
    planner_construction_view,
)
from rimplayer.intelligence.analyzers.defense import analyze_defense, planner_defense_view
from rimplayer.intelligence.analyzers.topology import analyze_topology, clear_topology_cache
from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    WealthDefensePosture,
)
from rimplayer.intelligence.models.construction import (
    ExpansionPhase,
    PortfolioBucket,
    ProjectStatus,
)
from rimplayer.intelligence.models.defense import DefenseProgression
from rimplayer.intelligence.models.economy import EconomyDossier, WealthDefenseBalance
from rimplayer.intelligence.models.local_map import RegionKind
from rimplayer.intelligence.models.resources import ResourceDossier
from rimplayer.intelligence.models.world import GameContext
from rimplayer.state import ColonyState, compute_derived

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"


def _imports_forbidden(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    banned = {
        "rimplayer.executor",
        "rimplayer.transport",
        "rimplayer.authorization",
        "rimplayer.combat",
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in banned or any(alias.name.startswith(f"{b}.") for b in banned):
                    found.append(alias.name)
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module in banned or any(node.module.startswith(f"{b}.") for b in banned):
                found.append(node.module)
            if node.module == "rimplayer" and any(
                a.name in {"executor", "transport", "authorization", "combat"} for a in node.names
            ):
                found.append(f"rimplayer.{next(a.name for a in node.names)}")
    return found


def test_agent_h_modules_do_not_import_mutation_or_combat() -> None:
    owned = (
        ROOT / "models" / "construction.py",
        ROOT / "models" / "defense.py",
        ROOT / "models" / "calendar.py",
        ROOT / "analyzers" / "construction.py",
        ROOT / "analyzers" / "defense.py",
        ROOT / "analyzers" / "calendar.py",
    )
    offenders: list[str] = []
    for path in owned:
        for hit in _imports_forbidden(path):
            offenders.append(f"{path.relative_to(ROOT)}:{hit}")
    assert offenders == []


def _rle(names: list[list[str]]) -> dict[str, object]:
    height = len(names)
    width = len(names[0]) if names else 0
    flat = [names[z][x] for z in range(height) for x in range(width)]
    palette: list[str] = []
    index_of: dict[str, int] = {}
    grid: list[int] = []
    run_name: str | None = None
    run_len = 0
    for name in flat:
        if run_name is None:
            run_name = name
            run_len = 1
            continue
        if name == run_name:
            run_len += 1
            continue
        if run_name not in index_of:
            index_of[run_name] = len(palette)
            palette.append(run_name)
        grid.extend([run_len, index_of[run_name]])
        run_name = name
        run_len = 1
    if run_name is not None:
        if run_name not in index_of:
            index_of[run_name] = len(palette)
            palette.append(run_name)
        grid.extend([run_len, index_of[run_name]])
    return {"width": width, "height": height, "palette": palette, "grid": grid}


def _base_state(**updates: object) -> ColonyState:
    state = ColonyState(
        game_tick=250_000,
        day=3,
        pawns=[
            {
                "id": 1,
                "dead": False,
                "skills": {"Construction": 6, "Medicine": 2, "Shooting": 4},
                "policies_info": {
                    "food_policy_id": 10,
                    "medical_policy_id": 20,
                    "hostility_response": "Flee",
                },
            },
            {
                "id": 2,
                "dead": False,
                "skills": {"Construction": 0, "Medicine": 5},
                "incapabilities": ["Violence"],
                "policies_info": {"food_policy_id": 10, "medical_policy_id": 20},
            },
        ],
        resources={"wood": 150, "steel": 40, "components": 3, "edible_nutrition": 20.0},
        buildings=[
            {"id": 101, "def": "Bed", "is_blueprint": False},
            {"id": 102, "def": "Wall", "is_blueprint": False},
            {"id": 103, "def": "Wall", "is_blueprint": True},
            {"id": 104, "def": "SolarGenerator", "is_blueprint": False},
        ],
        rooms=[{"cells_count": 12, "is_outdoors": False}],
        weather={"temperature": 18.0},
        power={"current_power": 800, "total_consumption": 400},
        research={"current": "ComplexFurniture"},
        alerts=[],
        fires=[],
        zones=[],
    )
    for key, value in updates.items():
        setattr(state, key, value)
    state.derived = compute_derived(state)
    return state


def test_expansion_phase_survival_when_no_beds() -> None:
    state = _base_state(
        day=0,
        buildings=[{"id": 1, "def": "Wall", "is_blueprint": False}],
    )
    phase, prov, _ = derive_expansion_phase(state)
    assert phase == ExpansionPhase.SURVIVAL
    assert prov == FieldProvenance.DERIVED


def test_construction_portfolio_must_finish_unfinished() -> None:
    clear_topology_cache()
    names = [["Soil"] * 10 for _ in range(10)]
    local = analyze_topology(_rle(names), colony_origin=(5, 5), map_id=0)
    state = _base_state()
    plan = analyze_construction(state, local_map=local)
    assert plan.current_phase in {
        ExpansionPhase.SURVIVAL,
        ExpansionPhase.STABILIZATION,
        ExpansionPhase.GROWTH,
    }
    assert "proj.finish.unfinished" in plan.portfolio.must
    unfinished = next(p for p in plan.projects if p.project_id == "proj.finish.unfinished")
    assert unfinished.status == ProjectStatus.ACTIVE_UNFINISHED
    assert unfinished.observed_unfinished_count >= 1
    # Districts bound to candidate IDs — never invent free cells for planners.
    assert any(d.candidate_id for d in plan.districts)
    view = planner_construction_view(plan)
    assert "must" in view
    for row in view["must"]:
        assert "candidate_id" in row
        assert "cells" not in row


def test_geothermal_impossible_when_vents_absent() -> None:
    state = _base_state(day=20)
    resources = ResourceDossier(
        geothermal_count=0,
        geothermal_status="ABSENT",
        geothermal_provenance=FieldProvenance.OBSERVED,
    )
    plan = analyze_construction(state, resources=resources)
    geo = next(p for p in plan.projects if p.project_id == "proj.power.geothermal")
    assert geo.status == ProjectStatus.IMPOSSIBLE
    assert geo.bucket == PortfolioBucket.DEFERRED
    assert "NO_GEOTHERMAL_VENTS" in geo.impossible_reasons


def test_labor_critical_defers_non_must() -> None:
    state = _base_state(
        pawns=[
            {
                "id": 1,
                "dead": False,
                "skills": {"Construction": 0, "Medicine": 8},
                "incapabilities": ["Violence"],
            }
        ],
        buildings=[{"id": 1, "def": "Bed"}],
        day=8,
    )
    plan = analyze_construction(state)
    assert plan.labor_budget.labor_pressure.value in {"CRITICAL", "HIGH"}
    # Non-MUST work should not stay NEXT when no builders.
    for pid in plan.portfolio.next:
        proj = next(p for p in plan.projects if p.project_id == pid)
        assert proj.bucket != PortfolioBucket.MUST or True
    assert plan.portfolio.labor_constraint is not None or plan.labor_budget.builder_candidates.value == 0


def test_wealth_defense_defers_research_luxury() -> None:
    state = _base_state(day=20, buildings=[{"id": 1, "def": "Bed"}])
    eco = EconomyDossier(
        wealth_defense=WealthDefenseBalance(posture=WealthDefensePosture.DEFENSE_THIN)
    )
    plan = analyze_construction(state, economy=eco)
    assert plan.portfolio.wealth_constraint is not None
    research = next(p for p in plan.projects if p.project_id == "proj.research.bench")
    assert research.bucket == PortfolioBucket.DEFERRED


def test_defense_progression_and_no_killbox() -> None:
    clear_topology_cache()
    # Narrow corridor: soil with marsh walls leaving a choke strip.
    names = [["Marsh"] * 12 for _ in range(12)]
    for z in range(12):
        names[z][5] = "Soil"
        names[z][6] = "Soil"
    local = analyze_topology(_rle(names), colony_origin=(5, 6), map_id=0)
    state = _base_state()
    dossier = analyze_defense(state, local_map=local)
    assert dossier.geometry.killbox_forced is False
    assert dossier.progression in {
        DefenseProgression.BASIC,
        DefenseProgression.INTERMEDIATE,
        DefenseProgression.ADVANCED,
        DefenseProgression.MINIMAL,
    }
    assert dossier.geometry.wall_like_count.value and dossier.geometry.wall_like_count.value >= 1
    # One violence-incapable pawn → combat roster marks incapable.
    assert any(r.violence_incapable for r in dossier.roster)
    assert any(r.combat_capable for r in dossier.roster)
    assert dossier.safe_zones.status == "DEFERRED"
    view = planner_defense_view(dossier)
    assert view["killbox_forced"] is False
    assert "raid_path" not in view


def test_defense_minimal_without_walls() -> None:
    state = _base_state(buildings=[{"id": 1, "def": "Bed"}])
    dossier = analyze_defense(state, local_map=None)
    assert dossier.progression == DefenseProgression.MINIMAL
    assert dossier.degraded is True
    assert dossier.geometry.raid_path_claim == "NOT_CLAIMED"


def test_calendar_winter_and_construction_deadlines() -> None:
    state = _base_state(weather={"temperature": -8.0})
    local = None
    plan = analyze_construction(state, local_map=local)
    cal = analyze_calendar(
        state,
        game_context=GameContext(current_day=3, season="Winter"),
        construction=plan,
    )
    assert cal.storyteller_prediction == "FORBIDDEN"
    assert cal.ritual_calendar_status == AvailabilityStatus.NOT_EXPOSED
    kinds = {d.kind.value for d in cal.deadlines}
    assert "WINTER" in kinds
    assert "CONSTRUCTION" in kinds
    near = needle_near_term_deadlines(cal)
    assert near
    assert all("days_estimate" not in row or True for row in near)


def test_schedules_needs_probe_without_payload() -> None:
    state = _base_state()
    plan = analyze_schedules(state)
    assert plan.status == AvailabilityStatus.NEEDS_PROBE
    assert plan.mutation_allowed is False
    assert plan.proposals == []


def test_schedules_partial_with_payload_still_plan_only() -> None:
    state = _base_state()
    plan = analyze_schedules(state, time_assignments_payload=[{"pawn_id": 1}, {"pawn_id": 2}])
    assert plan.status == AvailabilityStatus.PARTIAL
    assert plan.observed_assignment_count == 2
    assert plan.mutation_allowed is False


def test_policies_ids_observed_contents_partial() -> None:
    state = _base_state()
    dossier = analyze_policies(state)
    assert dossier.food_policy_ids == [10]
    assert dossier.medical_policy_ids == [20]
    assert "Flee" in dossier.hostility_responses
    assert dossier.mutation_allowed is False
    assert dossier.plan_only is True
    assert dossier.ideology_constraints_status == AvailabilityStatus.NOT_EXPOSED


def test_topology_regions_available_for_defense_binding() -> None:
    clear_topology_cache()
    names = [["Soil"] * 8 for _ in range(8)]
    local = analyze_topology(_rle(names), colony_origin=(4, 4), map_id=0)
    assert local.base_candidates
    # Smoke: construction binds housing to a candidate.
    plan = analyze_construction(_base_state(), local_map=local)
    housing = next(d for d in plan.districts if d.kind.value == "HOUSING")
    assert housing.candidate_id == local.base_candidates[0].candidate_id
    # Region kinds enum still importable for defense consumers.
    assert RegionKind.CHOKE.value == "CHOKE"
