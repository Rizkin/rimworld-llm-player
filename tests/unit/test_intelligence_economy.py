"""Focused WAVE 1 Agent G tests: COLONY_SYSTEMS + ECONOMY intelligence (offline)."""

from __future__ import annotations

import ast
from pathlib import Path

from rimplayer.intelligence.collectors.colony_systems import collect_colony_systems
from rimplayer.intelligence.collectors.economy import (
    collect_colony_economy_bundle,
    collect_economy,
)
from rimplayer.intelligence.models.common import (
    BottleneckKind,
    FieldProvenance,
    ReserveBand,
    WealthDefensePosture,
)
from rimplayer.models import FoodBand
from rimplayer.state import ColonyState, compute_derived

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"


def _imports_forbidden(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    banned = {
        "rimplayer.executor",
        "rimplayer.transport",
        "rimplayer.authorization",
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
                a.name in {"executor", "transport", "authorization"} for a in node.names
            ):
                found.append(f"rimplayer.{next(a.name for a in node.names)}")
    return found


def test_intelligence_package_does_not_import_mutation_paths() -> None:
    offenders: list[str] = []
    owned = (
        ROOT / "collectors" / "economy.py",
        ROOT / "collectors" / "colony_systems.py",
        ROOT / "models" / "economy.py",
        ROOT / "models" / "colony_systems.py",
    )
    for path in owned:
        hits = _imports_forbidden(path)
        for hit in hits:
            offenders.append(f"{path.relative_to(ROOT)}:{hit}")
    assert offenders == []


def _base_state(**updates: object) -> ColonyState:
    state = ColonyState(
        game_tick=120_000,
        day=2,
        pawns=[
            {
                "id": 1,
                "dead": False,
                "skills": {"Medicine": 5, "Cooking": 4, "Construction": 3, "Plants": 3},
                "mood": 0.6,
                "policies_info": {
                    "food_policy_id": 10,
                    "medical_policy_id": 20,
                    "hostility_response": "Flee",
                },
            },
            {
                "id": 2,
                "dead": False,
                "skills": {"Medicine": 0, "Cooking": 0},
                "mood": 0.4,
            },
        ],
        resources={
            "silver": 250,
            "steel": 80,
            "wood": 120,
            "components": 4,
            "medicine": 2,
            "edible_nutrition": 16.0,
            "stored": {"ok": True},
        },
        power={
            "current_power": 1200,
            "total_consumption": 800,
            "produce_power_buildings": [101, 102],
            "consume_power_buildings": [201, 202, 203],
        },
        weather={"temperature": 21.0},
        research={"current": "ComplexFurniture", "progress": 0.35},
        buildings=[{"def": "Bed", "id": 1}, {"def": "Bed", "id": 2}],
        rooms=[{"is_outdoors": False, "cells_count": 20}, {"is_outdoors": True, "cells_count": 5}],
        zones=[{"label": "Stockpile", "zone_type": "Stockpile"}, {"label": "Growing"}],
        bills=[
            {
                "building_id": 50,
                "recipe_def_name": "CookMealSimple",
                "suspended": False,
            },
            {
                "building_id": 50,
                "recipe_def_name": "CookMealSimple",
                "suspended": True,
            },
            {
                "building_id": 51,
                "recipe_def_name": "ButcherFlesh",
                "suspended": False,
            },
        ],
        raw_fast={
            "/api/v1/game/state": {
                "game_tick": 120_000,
                "colony_wealth": 16718.18,
                "program_state": "Playing",
            }
        },
        raw_strategic={
            "/api/v1/map/work-tables": [
                {"id": 50, "def_name": "ElectricStove"},
                {"id": 51, "def_name": "TableButcher"},
            ],
            "/api/v1/map/animals": [
                {"id": 9, "def_name": "Chicken", "faction": "PlayerColony", "tamed": True},
                {"id": 10, "def_name": "Deer", "faction": "Wild"},
            ],
        },
        things=[
            {"def_name": "Apparel_Parka", "categories": ["Apparel"]},
            {"def_name": "Steel", "categories": ["ResourcesRaw"]},
        ],
        alerts=[],
    )
    for key, value in updates.items():
        setattr(state, key, value)
    state.derived = compute_derived(state)
    return state


def test_collect_economy_food_power_wealth_observed() -> None:
    state = _base_state()
    eco = collect_economy(state)
    assert eco.food.food_band == FoodBand.STABLE
    assert eco.food.reserve_band == ReserveBand.ABUNDANT
    assert eco.food.food_days.provenance == FieldProvenance.DERIVED
    assert eco.power.margin.value == 400.0
    assert eco.power.margin.provenance in {FieldProvenance.DERIVED, FieldProvenance.OBSERVED}
    assert eco.wealth.current.value == 16718.18
    assert eco.wealth.current.provenance == FieldProvenance.OBSERVED
    assert eco.wealth.category_breakdown is None
    assert eco.wealth.category_breakdown_provenance == FieldProvenance.UNKNOWN
    assert eco.wealth.delta.value is None
    assert eco.silver.value == 250.0
    assert eco.logistics.status == "DEFERRED"
    assert eco.storage.stored_present is True
    assert eco.storage.capacity_summary.provenance == FieldProvenance.UNKNOWN


def test_production_chains_from_observed_bills() -> None:
    eco = collect_economy(_base_state())
    assert eco.production.work_table_count.value == 2
    assert eco.production.bill_count.value == 3
    chain_ids = {c.chain_id for c in eco.production.chains}
    assert "cook_meals" in chain_ids
    assert "butcher" in chain_ids
    cook = next(c for c in eco.production.chains if c.chain_id == "cook_meals")
    assert cook.active_bill_count == 1
    assert cook.suspended_bill_count == 1
    assert cook.status == "ACTIVE"


def test_food_bottleneck_stable_id_anti_spam() -> None:
    state = _base_state(resources={"edible_nutrition": 0.1, "medicine": 0})
    state.things = []
    state.derived = compute_derived(state)
    eco1 = collect_economy(state)
    eco2 = collect_economy(state)
    food_bns = [b for b in eco1.bottlenecks if b.bottleneck_id == "bn.food.buffer"]
    assert len(food_bns) == 1
    assert food_bns[0].kind == BottleneckKind.RESOURCE
    assert food_bns[0].anti_spam_key == "bn.food.buffer"
    assert [b.bottleneck_id for b in eco1.bottlenecks] == [b.bottleneck_id for b in eco2.bottlenecks]


def test_wealth_delta_when_previous_supplied() -> None:
    state = _base_state()
    eco = collect_economy(state, previous_wealth=16000.0)
    assert eco.wealth.delta.value is not None
    assert abs(eco.wealth.delta.value - (16718.18 - 16000.0)) < 0.01
    assert eco.wealth.delta.provenance == FieldProvenance.DERIVED


def test_wealth_defense_qualitative_no_raid_math() -> None:
    state = _base_state()
    eco = collect_economy(state)
    assert eco.wealth_defense.posture != WealthDefensePosture.UNKNOWN or eco.wealth_defense.wealth.value is None
    assert any("raid" in n.lower() or "Raid" in n for n in eco.wealth_defense.notes)
    assert "raid_points" not in str(eco.wealth_defense.model_dump()).lower()


def test_colony_systems_mood_housing_rooms_policies() -> None:
    systems = collect_colony_systems(_base_state())
    assert systems.mood.average_mood.value == 0.5
    assert systems.mood.mood_sample_count.value == 2
    assert systems.housing.bed_capacity.value == 2
    assert systems.rooms.room_count.value == 2
    assert systems.rooms.indoor_room_count.value == 1
    assert systems.policies.food_policy_ids == [10]
    assert systems.policies.medical_policy_ids == [20]
    assert systems.policies.provenance == FieldProvenance.OBSERVED
    assert systems.research.current_project.value == "ComplexFurniture"
    assert systems.temperature.outdoor_temperature.value == 21.0
    assert systems.animals.owned_animal_count.value == 1
    assert systems.animals.total_animal_rows.value == 2
    assert systems.apparel.apparel_thing_count.value == 1
    assert systems.drugs.stock_status == "UNKNOWN"
    assert systems.schedules.status == "NEEDS_PROBE"


def test_unknown_wealth_when_absent() -> None:
    state = _base_state(raw_fast={}, resources={"silver": 1})
    state.derived = compute_derived(state)
    eco = collect_economy(state)
    assert eco.wealth.current.value is None
    assert eco.wealth.current.provenance == FieldProvenance.UNKNOWN
    assert "WEALTH_UNKNOWN" in eco.degraded


def test_bundle_collectors() -> None:
    systems, eco = collect_colony_economy_bundle(_base_state())
    assert systems.observation_tick == eco.observation_tick == 120_000


def test_negative_power_bottleneck() -> None:
    state = _base_state(
        power={
            "current_power": 100,
            "total_consumption": 500,
            "produce_power_buildings": [],
            "consume_power_buildings": [1],
        }
    )
    state.derived = compute_derived(state)
    eco = collect_economy(state)
    assert eco.power.margin.value == -400.0
    assert any(b.bottleneck_id == "bn.power.margin" for b in eco.bottlenecks)
