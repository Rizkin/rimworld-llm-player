"""Focused wildlife intelligence tests (Agent D / D016–D018)."""

from __future__ import annotations

from rimplayer.intelligence.collectors.wildlife import collect_wildlife_dossier
from rimplayer.intelligence.kb.animal_entities import load_animal_entity_index
from rimplayer.intelligence.models.wildlife import HuntClass, OpportunityKind, PredatorRiskBand
from rimplayer.models import FoodBand
from rimplayer.state import ColonyState, DerivedMetrics, compute_derived


def _index():
    return load_animal_entity_index()


def test_d018_dangerous_hunt_exclusion_manhunter_and_predator() -> None:
    state = ColonyState(
        game_tick=100,
        pawns=[{"id": 1, "position": {"x": 10, "y": 0, "z": 10}}],
        raw_strategic={
            "/api/v1/map/animals": [
                {
                    "id": 1,
                    "def": "Hare",
                    "position": {"x": 12, "y": 11, "z": 0},
                },
                {
                    "id": 2,
                    "def": "Wolf",
                    "predator": True,
                    "position": {"x": 14, "y": 12, "z": 0},
                },
                {
                    "id": 3,
                    "def": "Boomalope",
                    "position": {"x": 15, "y": 10, "z": 0},
                },
                {
                    "id": 4,
                    "def": "Cougar",
                    "manhunter": True,
                    "position": {"x": 20, "y": 20, "z": 0},
                },
            ],
            "/api/v1/map/creatures/summary": {"enemies_count": 0, "insectoids_count": 0},
        },
    )
    state.derived = compute_derived(state)
    dossier = collect_wildlife_dossier(state, animal_index=_index())

    by_id = {a.animal_id: a for a in dossier.animals}
    assert by_id[2].hunt_class == HuntClass.DANGEROUS
    assert by_id[4].hunt_class == HuntClass.DANGEROUS
    assert by_id[3].hunt_class == HuntClass.DANGEROUS  # boom token and/or KB
    assert 2 in dossier.dangerous_hunt_ids
    assert 4 in dossier.dangerous_hunt_ids
    assert 2 not in dossier.safe_hunt_ids
    assert 4 not in dossier.safe_hunt_ids

    avoid_ids = {
        o.animal_id for o in dossier.opportunities if o.kind == OpportunityKind.AVOID
    }
    assert 2 in avoid_ids
    assert 4 in avoid_ids
    assert dossier.predator_risk.band in {PredatorRiskBand.NEAR, PredatorRiskBand.PRESENT}
    assert dossier.predator_risk.predator_or_manhunter_count >= 2


def test_d017_useful_pack_animal_identification() -> None:
    state = ColonyState(
        game_tick=50,
        pawns=[{"id": 1, "position": {"x": 5, "y": 0, "z": 5}}],
        resources={"edible_nutrition": 40.0},
        raw_strategic={
            "/api/v1/map/animals": [
                {
                    "id": 10,
                    "def": "Muffalo",
                    "faction": "PlayerColony",
                    "position": {"x": 6, "y": 5, "z": 0},
                },
                {
                    "id": 11,
                    "def": "Horse",
                    "faction": "PlayerColony",
                    "position": {"x": 7, "y": 5, "z": 0},
                },
                {
                    "id": 12,
                    "def": "Chicken",
                    "faction": "PlayerColony",
                    "position": {"x": 8, "y": 5, "z": 0},
                },
                {
                    "id": 13,
                    "def": "Hare",
                    "position": {"x": 9, "y": 6, "z": 0},
                },
            ]
        },
    )
    state.derived = compute_derived(state)
    dossier = collect_wildlife_dossier(state, animal_index=_index())
    pack_ids = set(dossier.animal_economy.useful_pack_animal_ids)
    assert 10 in pack_ids
    assert 11 in pack_ids
    assert 12 not in pack_ids
    assert dossier.owned_count == 3
    muffalo = next(a for a in dossier.animals if a.animal_id == 10)
    assert muffalo.kb_fact is not None
    assert muffalo.kb_fact.category == "pack"
    assert muffalo.kb_fact.provenance.value == "KB"


def test_d016_animal_food_overload_warning() -> None:
    state = ColonyState(
        game_tick=80,
        pawns=[{"id": 1, "position": {"x": 1, "y": 0, "z": 1}}],
        resources={"edible_nutrition": 0.05},
        raw_strategic={
            "/api/v1/map/animals": [
                {
                    "id": 20 + i,
                    "def": "Chicken",
                    "faction": "PlayerColony",
                    "position": {"x": 2, "y": 1, "z": 0},
                }
                for i in range(4)
            ]
        },
    )
    state.derived = compute_derived(state)
    assert state.derived.food_band in {FoodBand.CRITICAL, FoodBand.LOW}
    dossier = collect_wildlife_dossier(state, animal_index=_index())
    assert dossier.animal_economy.owned_count == 4
    assert dossier.animal_economy.animal_food_overload_warning is True
    assert dossier.animal_economy.food_burden_band in {"HIGH", "ELEVATED", "MODERATE"}


def test_unknown_species_without_kb_is_not_safe() -> None:
    """No invented SAFE when flags absent and species not in KB."""
    state = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 0, "y": 0, "z": 0}}],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 99, "def": "UnknownCritter99", "position": {"x": 1, "y": 1, "z": 0}}
            ]
        },
    )
    state.derived = compute_derived(state)
    dossier = collect_wildlife_dossier(state, animal_index=_index())
    assert dossier.animals[0].hunt_class == HuntClass.UNKNOWN
    assert 99 not in dossier.safe_hunt_ids


def test_kb_safe_species_and_fact_strategy_separation() -> None:
    state = ColonyState(
        game_tick=10,
        pawns=[{"id": 1, "position": {"x": 0, "y": 0, "z": 0}}],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 5, "def": "Cow", "position": {"x": 2, "y": 2, "z": 0}}
            ]
        },
    )
    state.derived = compute_derived(state)
    dossier = collect_wildlife_dossier(state, animal_index=_index())
    cow = dossier.animals[0]
    assert cow.hunt_class == HuntClass.SAFE
    assert cow.kb_fact is not None
    # STRATEGY catalog values must not appear on FACT kb_fact model.
    assert not hasattr(cow.kb_fact, "early_game_value")
    assert cow.livestock_class.value == "OPPORTUNITY"
    # Wild livestock → TAME (utility) or HUNT (SAFE); never AVOID.
    cow_ops = [o for o in dossier.opportunities if o.animal_id == 5]
    assert cow_ops
    assert cow_ops[0].kind in {OpportunityKind.TAME, OpportunityKind.HUNT}
    assert 5 in dossier.safe_hunt_ids


def test_missing_animals_payload_degraded() -> None:
    state = ColonyState(game_tick=1, pawns=[{"id": 1}])
    state.derived = DerivedMetrics(living_colonists=1, food_band=FoodBand.STABLE)
    dossier = collect_wildlife_dossier(state, animal_index=_index())
    assert dossier.degraded is True
    assert dossier.animals_payload_present is False
    assert dossier.animal_count == 0


def test_live_shaped_y_axis_position() -> None:
    state = ColonyState(
        game_tick=1,
        pawns=[{"id": 1, "position": {"x": 48, "y": 0, "z": 38}}],
        raw_strategic={
            "/api/v1/map/animals": [
                {"id": 8547, "def": "Hare", "position": {"x": 50, "y": 40, "z": 0}}
            ]
        },
    )
    state.derived = compute_derived(state)
    dossier = collect_wildlife_dossier(state, animal_index=_index())
    animal = dossier.animals[0]
    assert animal.position_x == 50
    assert animal.position_z == 40
    assert animal.distance_to_colony == abs(50 - 48) + abs(40 - 38)
