"""Focused unit tests for Grand/Commander/Needle knowledge adapters."""

from __future__ import annotations

from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.knowledge.adapters import (
    CommanderKnowledgeAdapter,
    GrandKnowledgeAdapter,
    NeedleKnowledgeAdapter,
)
from rimplayer.knowledge.models import KnowledgeLayer
from rimplayer.planner.state import PlannerObservation
from rimplayer.state import ColonyState
from rimplayer.strategy.epoch_manager import ColonySnapshot
from rimplayer.strategy.models import EpochDossier, PersonalityPreset
from rimplayer.strategy.profiles import preset_profile


def _grand_dossier(*, food_days: float = 1.0, hostiles: int = 2, bleeding: int = 1, day: int = 2):
    state = ColonyState(
        game_tick=day * TICKS_PER_DAY,
        day=day,
        map_id=1,
        pawns=[
            {"id": 1, "name": "Ada", "skills": [{"name": "Medicine", "level": 8}]},
            {"id": 2, "name": "Bea", "skills": [{"name": "Shooting", "level": 6}]},
        ],
        resources={"silver": 10, "wealth": 500, "edible_nutrition": max(0.1, food_days)},
        hostiles=[{"id": i, "faction": "Pirate"} for i in range(hostiles)],
        power={"margin": -5.0},
        research={},
    )
    # Force bleeding count via derived override after build is awkward; seed hediffs.
    if bleeding:
        state.pawns[0]["hediffs"] = [{"def_name": "Cut", "bleeding": True} for _ in range(bleeding)]
    profile = preset_profile(PersonalityPreset.SURVIVALIST, epoch_length_days=2)
    return build_dossier(run_id="run-kb", timeline_id="tl-kb", state=state, profile=profile)


def test_grand_adapter_derives_states_and_topics() -> None:
    dossier = _grand_dossier(food_days=1.0, hostiles=2, day=2)
    # Ensure food_days is low on the dossier even if derived nutrition differs.
    dossier = dossier.model_copy(
        update={
            "food": dossier.food.model_copy(update={"food_days": 1.0}),
            "power": dossier.power.model_copy(update={"margin": -3.0}),
            "research": dossier.research.model_copy(update={"current": None}),
            "defense": dossier.defense.model_copy(update={"hostile_count": 2}),
            "medicine": dossier.medicine.model_copy(update={"bleeding": 1}),
        }
    )
    ctx = GrandKnowledgeAdapter().context(dossier)

    assert ctx.layer == KnowledgeLayer.GRAND
    assert ctx.food_days == 1.0
    assert ctx.food_state == "low"
    assert ctx.combat_state == "hostile"
    assert ctx.medical_state == "bleeding"
    assert ctx.power_state == "deficit"
    assert ctx.research_state == "idle"
    assert ctx.population == 2
    assert ctx.colony_day == 2
    assert ctx.colony_phase == "early"
    assert ctx.personality_preset == "Survivalist"
    assert ctx.topics is not None
    assert "food" in ctx.topics
    assert "combat" in ctx.topics
    assert "medical" in ctx.topics
    assert "power" in ctx.topics
    assert "research" in ctx.topics
    # DLC dossiers present on Survivalist profile → mapped active_dlcs
    assert ctx.active_dlcs is not None
    assert "Royalty" in ctx.active_dlcs


def test_commander_adapter_maps_epoch_and_doctrine() -> None:
    dossier = EpochDossier(
        epoch_id="epoch-1",
        start_day=45.0,
        end_day=47.0,
        personality_name="Moderate",
        population_before=3,
        population_after=2,
        food_days_before=4.0,
        food_days_after=1.5,
        alert_summary_lines=["Food shortage"],
        alert_repeated_kinds=["FOOD_SHORTAGE"],
        controller_failures=2,
        summary="thin food",
        grand_doctrine_json='{"strategic_thesis": "Survive winter", "personality": "Moderate"}',
    )
    snap = ColonySnapshot(game_tick=1000, day=46.0, population=2, food_days=1.2)
    ctx = CommanderKnowledgeAdapter().context(dossier, snapshot=snap)

    assert ctx.layer == KnowledgeLayer.COMMANDER
    assert ctx.food_days == 1.2
    assert ctx.food_state == "low"
    assert ctx.population == 2
    assert ctx.colony_day == 46
    assert ctx.season == "winter"
    assert ctx.doctrine_name == "Survive winter"
    assert ctx.personality_preset == "Moderate"
    assert ctx.alerts is not None
    assert "Food shortage" in ctx.alerts
    assert "controller_failures:2" in ctx.alerts
    assert ctx.topics is not None
    assert "food" in ctx.topics
    assert "winter" in ctx.topics


def test_needle_adapter_limits_topics_to_domain() -> None:
    obs = PlannerObservation(
        planner_request_id="req-1",
        observation_game_tick=100,
        day=3,
        population=3,
        food_days=0.8,
        temperature=55.0,
        construction_backlog=4,
        health={"bleeding": 2, "downed": 0},
        power={"margin": -2.0},
        research={"current": None},
        defenses={"hostiles": False, "enemy_count": 0, "under_attack": False},
        resources={"edible_nutrition": 0.5, "food_days": 0.8},
        threats=[],
        commander_brief="post_raid recovery: tend wounded",
    )
    ctx = NeedleKnowledgeAdapter().context(obs, domain="FOOD")

    assert ctx.layer == KnowledgeLayer.NEEDLE
    assert ctx.food_state == "low"
    assert ctx.medical_state == "bleeding"
    assert ctx.power_state == "deficit"
    assert ctx.research_state == "idle"
    assert ctx.temperature_state == "heat"
    assert ctx.post_raid is True
    assert ctx.construction_backlog == 4
    assert ctx.domain == "FOOD"
    assert ctx.topics is not None
    assert ctx.topics == ["food"]
    # States still carry non-food signals even when topics are domain-limited.
    assert ctx.medical_state == "bleeding"


def test_needle_adapter_without_domain_keeps_derived_topics() -> None:
    obs = PlannerObservation(
        planner_request_id="req-2",
        observation_game_tick=50,
        day=1,
        population=2,
        food_days=5.0,
        health={"bleeding": 1},
        power={"margin": 10.0},
        research={"current": "Smithing"},
        defenses={"hostiles": True, "enemy_count": 3, "under_attack": True},
    )
    ctx = NeedleKnowledgeAdapter().context(obs)

    assert ctx.food_state is None
    assert ctx.medical_state == "bleeding"
    assert ctx.combat_state == "hostile"
    assert ctx.research_state == "active"
    assert ctx.power_state is None
    assert ctx.topics is not None
    assert "medical" in ctx.topics
    assert "combat" in ctx.topics
    assert "research" not in ctx.topics  # active research does not add research topic


def test_adapter_empty_helpers() -> None:
    assert GrandKnowledgeAdapter().empty().layer == KnowledgeLayer.GRAND
    assert CommanderKnowledgeAdapter().empty().layer == KnowledgeLayer.COMMANDER
    assert NeedleKnowledgeAdapter().empty().layer == KnowledgeLayer.NEEDLE
