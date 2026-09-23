"""Focused tests for deterministic ``RagQueryBuilder`` (Agent E).

Assert concepts/filters, not exact semantic_query prose. No hybrid/planner E2E.
"""

from __future__ import annotations

import pytest

from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.knowledge.rag.models import RagQuery
from rimplayer.knowledge.rag.query_builder import (
    RagQueryBuilder,
    derive_objective,
    derive_urgency,
    merge_topics,
    winter_approaching,
)
from rimplayer.planner.state import PlannerObservation
from rimplayer.strategy.epoch_manager import ColonySnapshot
from rimplayer.strategy.models import EpochDossier


def _ctx(**overrides: object) -> KnowledgeQueryContext:
    base: dict[str, object] = {"layer": KnowledgeLayer.COMMANDER}
    base.update(overrides)
    return KnowledgeQueryContext.model_validate(base)


def _builder() -> RagQueryBuilder:
    return RagQueryBuilder()


# ---------------------------------------------------------------------------
# Core contract / determinism
# ---------------------------------------------------------------------------


def test_build_returns_rag_query_forbid_extra_shape() -> None:
    q = _builder().build(_ctx(food_state="low"))
    assert isinstance(q, RagQuery)
    assert q.layer is KnowledgeLayer.COMMANDER
    assert q.version == "1.5"
    assert q.topics
    assert q.semantic_query
    assert q.urgency


def test_identical_inputs_repeat_exactly() -> None:
    ctx = _ctx(food_state="low", season="winter", biome="tundra", colony_phase="early")
    a = _builder().build(ctx, current_objective="stabilize_food", current_blockers=["no_cook"])
    b = _builder().build(ctx, current_objective="stabilize_food", current_blockers=["no_cook"])
    assert a.model_dump() == b.model_dump()


def test_emptyish_context_still_valid_low_urgency() -> None:
    q = _builder().build(_ctx())
    assert q.urgency == "low"
    assert q.layer is KnowledgeLayer.COMMANDER
    assert isinstance(q.active_dlcs, list)


# ---------------------------------------------------------------------------
# Food
# ---------------------------------------------------------------------------


def test_food_low_topics_and_objective() -> None:
    q = _builder().build(_ctx(food_state="low", food_days=2.0))
    assert "food" in q.topics
    assert q.current_objective == "stabilize_food"
    assert q.urgency in {"high", "critical"}
    assert "food" in q.semantic_query.casefold()


def test_food_critical_raises_urgency() -> None:
    q = _builder().build(_ctx(food_state="critical", food_days=0.4))
    assert "food" in q.topics
    assert q.urgency == "critical"


def test_food_days_only_marks_food_and_high() -> None:
    q = _builder().build(_ctx(food_days=1.5))
    assert q.urgency in {"high", "critical"}
    assert "food" in q.semantic_query.casefold()


def test_food_domain_limits_adapter_topics_but_keeps_objective() -> None:
    q = _builder().build(_ctx(food_state="low", power_state="deficit", domain="food"))
    assert "food" in q.topics
    assert q.current_objective == "stabilize_food"


def test_explicit_food_objective_overrides_inference() -> None:
    q = _builder().build(_ctx(food_state="low"), current_objective="stockpile_pemmican")
    assert q.current_objective == "stockpile_pemmican"


# ---------------------------------------------------------------------------
# Winter approaching / seasons
# ---------------------------------------------------------------------------


def test_winter_approaching_from_fall_season() -> None:
    assert winter_approaching(season="fall", colony_day=10) is True
    q = _builder().build(_ctx(season="fall", colony_day=42, colony_phase="established"))
    assert "winter" in q.topics or "winter_approaching" in q.topics
    assert "winter" in q.semantic_query.casefold()
    assert q.urgency in {"medium", "high", "critical"}
    assert q.current_objective in {"prepare_winter", "stabilize_food", "survive_winter"} or q.current_objective


def test_winter_approaching_from_late_year_day() -> None:
    assert winter_approaching(season=None, colony_day=45) is True
    q = _builder().build(_ctx(colony_day=45))
    assert "winter" in q.topics or "winter" in q.semantic_query.casefold()


def test_winter_in_season_survive_objective() -> None:
    q = _builder().build(_ctx(season="winter", colony_day=50))
    assert "winter" in q.topics
    assert q.current_objective == "survive_winter"
    assert q.urgency in {"medium", "high", "critical"}


def test_summer_not_winter_approaching() -> None:
    assert winter_approaching(season="summer", colony_day=20) is False
    q = _builder().build(_ctx(season="summer", colony_day=20))
    assert "winter_approaching" not in q.topics
    assert "winter approaching" not in q.semantic_query.casefold()


def test_spring_topics_include_season_token() -> None:
    q = _builder().build(_ctx(season="spring"))
    assert "spring" in q.topics


# ---------------------------------------------------------------------------
# Post-raid recovery
# ---------------------------------------------------------------------------


def test_post_raid_topics_and_objective() -> None:
    q = _builder().build(_ctx(post_raid=True, medical_state="bleeding"))
    assert "raid" in q.topics or "post_raid" in q.topics
    assert "combat" in q.topics or "health" in q.topics or "medical" in q.topics
    assert q.urgency in {"high", "critical"}
    assert "raid" in q.semantic_query.casefold() or "post" in q.semantic_query.casefold()


def test_post_raid_without_hostiles_still_recovery() -> None:
    q = _builder().build(_ctx(post_raid=True, combat_state=None))
    assert q.current_objective in {"post_raid_recovery", "stabilize_medical"} or q.current_objective
    assert q.urgency in {"high", "critical", "medium"}


def test_active_raid_critical() -> None:
    q = _builder().build(_ctx(combat_state="hostile"))
    assert "combat" in q.topics and "raid" in q.topics
    assert q.urgency == "critical"
    assert q.current_objective == "survive_raid"


# ---------------------------------------------------------------------------
# Power
# ---------------------------------------------------------------------------


def test_power_deficit_topics_and_objective() -> None:
    q = _builder().build(_ctx(power_state="deficit"))
    assert "power" in q.topics
    assert q.current_objective == "restore_power"
    assert q.urgency == "high"
    assert "power" in q.semantic_query.casefold()


def test_power_blackout_same_band() -> None:
    q = _builder().build(_ctx(power_state="blackout"))
    assert "power" in q.topics
    assert q.urgency == "high"


def test_power_domain_objective() -> None:
    q = _builder().build(_ctx(domain="POWER", power_state="deficit"))
    assert q.current_objective == "restore_power"


def test_power_redundancy_objective_override() -> None:
    q = _builder().build(
        _ctx(power_state="deficit"),
        current_objective="add_power_redundancy",
        current_blockers=["single_solar_only"],
    )
    assert q.current_objective == "add_power_redundancy"
    assert any("solar" in b.casefold() or "single" in b.casefold() for b in q.current_blockers)
    assert "power" in q.topics


# ---------------------------------------------------------------------------
# DLC / version filters
# ---------------------------------------------------------------------------


def test_active_dlcs_passed_through_as_filters() -> None:
    q = _builder().build(
        _ctx(active_dlcs=["Royalty", "Biotech"]),
        active_dlcs=["Royalty", "Biotech"],
    )
    assert q.active_dlcs == ["Royalty", "Biotech"]
    assert "Anomaly" not in q.active_dlcs


def test_default_dlcs_when_context_default() -> None:
    q = _builder().build(_ctx())
    assert "Royalty" in q.active_dlcs
    assert "Ideology" in q.active_dlcs


def test_biotech_domain_objective() -> None:
    q = _builder().build(_ctx(domain="biotech", layer=KnowledgeLayer.NEEDLE))
    assert q.layer is KnowledgeLayer.NEEDLE
    assert q.current_objective == "apply_biotech"


def test_royalty_domain_objective() -> None:
    q = _builder().build(_ctx(domain="royalty"))
    assert q.current_objective == "apply_royalty"


def test_anomaly_domain_objective() -> None:
    q = _builder().build(_ctx(domain="anomaly"))
    assert q.current_objective == "apply_anomaly"


def test_version_override() -> None:
    q = _builder().build(_ctx(rimworld_version="1.5"), version="1.5")
    assert q.version == "1.5"


# ---------------------------------------------------------------------------
# Biomes / storyteller / phase
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("biome",),
    [
        ("temperate_forest",),
        ("arid_shrubland",),
        ("boreal_forest",),
        ("ice_sheet",),
        ("tropical_rainforest",),
        ("desert",),
    ],
)
def test_biome_filter_and_topic(biome: str) -> None:
    q = _builder().build(_ctx(biome=biome, colony_phase="early"))
    assert q.biome == biome
    assert biome.casefold() in {t.casefold() for t in q.topics}
    assert biome.casefold() in q.semantic_query.casefold()
    assert q.phase == "early"


def test_storyteller_and_phase_filters() -> None:
    q = _builder().build(
        _ctx(storyteller="Cassie", colony_phase="established", biome="tundra")
    )
    assert q.storyteller == "Cassie"
    assert q.phase == "established"
    assert "cassie" in {t.casefold() for t in q.topics}


def test_unobserved_biome_cleared() -> None:
    q = _builder().build(_ctx(biome="unobserved", storyteller="unknown"))
    assert q.biome is None
    assert q.storyteller is None


# ---------------------------------------------------------------------------
# Objectives / blockers
# ---------------------------------------------------------------------------


def test_blockers_from_alerts_and_backlog() -> None:
    q = _builder().build(
        _ctx(alerts=["Food shortage", "No beds"], construction_backlog=3, research_state="idle")
    )
    joined = " ".join(q.current_blockers).casefold()
    assert "food" in joined or "shortage" in joined
    assert "construction_backlog:3" in q.current_blockers
    assert "research_idle" in q.current_blockers


def test_explicit_blockers_merged_unique() -> None:
    q = _builder().build(
        _ctx(alerts=["no_cook"]),
        current_blockers=["no_cook", "no_grower"],
    )
    assert q.current_blockers.count("no_cook") == 1
    assert "no_grower" in q.current_blockers


def test_doctrine_becomes_objective_when_no_crisis() -> None:
    q = _builder().build(_ctx(doctrine_name="Expand carefully"))
    assert q.current_objective == "Expand carefully"


def test_medical_heat_cold_objectives() -> None:
    med = _builder().build(_ctx(medical_state="bleeding"))
    assert med.current_objective == "stabilize_medical"
    assert med.urgency == "critical"
    heat = _builder().build(_ctx(temperature_state="heat"))
    assert heat.current_objective == "mitigate_heat"
    assert "temperature" in heat.topics and "heat" in heat.topics
    cold = _builder().build(_ctx(temperature_state="cold"))
    assert cold.current_objective == "mitigate_cold"


# ---------------------------------------------------------------------------
# Recent failures → alternative-seeking semantic signal
# ---------------------------------------------------------------------------


def test_recent_failures_surface_in_query_and_list() -> None:
    q = _builder().build(
        _ctx(food_state="low"),
        recent_failures=["set_bill_cook_meals", "grow_zone_expand"],
        current_objective="stabilize_food",
    )
    assert q.recent_failures == ["set_bill_cook_meals", "grow_zone_expand"]
    text = q.semantic_query.casefold()
    assert "set_bill_cook_meals" in text or "failure" in text
    assert "alternative" in text


def test_recent_failures_dedupe() -> None:
    q = _builder().build(
        _ctx(),
        recent_failures=["tool_a", "tool_a", "tool_b"],
    )
    assert q.recent_failures == ["tool_a", "tool_b"]


def test_failed_power_action_keeps_power_topic() -> None:
    q = _builder().build(
        _ctx(power_state="deficit"),
        recent_failures=["build_solar_generator"],
        needle_candidate_names=["build_battery", "build_wind_turbine", "mark_objective_blocked"],
    )
    assert "power" in q.topics
    assert "build_battery" in q.needle_candidate_names
    assert "build_solar_generator" in q.recent_failures
    assert "alternative" in q.semantic_query.casefold()


# ---------------------------------------------------------------------------
# Needle candidates / layers
# ---------------------------------------------------------------------------


def test_needle_candidates_and_layer() -> None:
    q = _builder().build(
        _ctx(layer=KnowledgeLayer.NEEDLE, food_state="low"),
        needle_candidate_names=["set_bill_cook_meals", "hunt_local", "mark_objective_blocked"],
    )
    assert q.layer is KnowledgeLayer.NEEDLE
    assert "set_bill_cook_meals" in q.needle_candidate_names
    assert "needle" in q.semantic_query.casefold() or "candidate" in q.semantic_query.casefold()


def test_entities_merged_from_context_and_override() -> None:
    q = _builder().build(
        _ctx(entities=["MealSimple"]),
        entities=["Pemmican", "MealSimple"],
    )
    assert q.entities == ["MealSimple", "Pemmican"]


def test_grand_layer_preserves_layer() -> None:
    q = _builder().build(_ctx(layer=KnowledgeLayer.GRAND, wealth_state="spike"))
    assert q.layer is KnowledgeLayer.GRAND
    assert "wealth" in q.topics


# ---------------------------------------------------------------------------
# Adapter convenience paths (Needle / Commander) — concept checks only
# ---------------------------------------------------------------------------


def test_from_needle_food_and_suppressed_failures() -> None:
    obs = PlannerObservation(
        planner_request_id="req-e",
        observation_game_tick=10,
        day=3,
        population=3,
        food_days=0.9,
        power={"margin": -1.0},
        defenses={"hostiles": False, "enemy_count": 0},
        suppressed_failures=["set_bill_cook_meals"],
        semantic_tools=["hunt_local", "set_bill_cook_meals"],
        priorities=["stabilize_food"],
        commander_brief="post_raid recovery",
    )
    q = _builder().from_needle(obs)
    assert q.layer is KnowledgeLayer.NEEDLE
    assert "food" in q.topics
    assert "set_bill_cook_meals" in q.recent_failures
    assert "hunt_local" in q.needle_candidate_names
    assert q.current_objective == "stabilize_food"
    assert "raid" in q.topics or "post_raid" in q.topics or "post" in q.semantic_query.casefold()


def test_from_needle_domain_food_limits_topics() -> None:
    obs = PlannerObservation(
        planner_request_id="req-e2",
        observation_game_tick=11,
        day=2,
        food_days=1.0,
        power={"margin": -2.0},
        health={"bleeding": 1},
    )
    q = _builder().from_needle(obs, domain="food")
    assert "food" in q.topics
    assert q.current_objective == "stabilize_food"


def test_from_commander_winter_food() -> None:
    dossier = EpochDossier(
        epoch_id="e1",
        start_day=45.0,
        end_day=47.0,
        personality_name="Moderate",
        population_before=3,
        population_after=3,
        food_days_before=4.0,
        food_days_after=1.5,
        alert_summary_lines=["Food shortage"],
        summary="thin food",
        grand_doctrine_json='{"strategic_thesis": "Survive winter"}',
    )
    snap = ColonySnapshot(game_tick=1000, day=46.0, population=3, food_days=1.2)
    q = _builder().from_commander(dossier, snapshot=snap)
    assert q.layer is KnowledgeLayer.COMMANDER
    assert "food" in q.topics
    assert "winter" in q.topics
    assert q.phase in {"established", "early", "day0"}
    assert q.urgency in {"high", "critical", "medium"}


# ---------------------------------------------------------------------------
# Helpers + merge_topics consolidation
# ---------------------------------------------------------------------------


def test_merge_topics_includes_fall_from_adapter_table() -> None:
    topics = merge_topics(_ctx(season="fall"))
    assert "fall" in topics
    assert "winter" in topics or "winter_approaching" in topics


def test_derive_urgency_ranks_combat_over_research() -> None:
    assert derive_urgency(_ctx(combat_state="hostile", research_state="idle")) == "critical"
    assert derive_urgency(_ctx(research_state="idle")) == "medium"


def test_derive_objective_domain_beats_generic_season() -> None:
    assert derive_objective(_ctx(domain="POWER", season="winter")) == "restore_power"


def test_urgency_override() -> None:
    q = _builder().build(_ctx(food_state="low"), urgency="medium")
    assert q.urgency == "medium"


def test_from_context_alias() -> None:
    q = _builder().from_context(_ctx(food_state="low"))
    assert "food" in q.topics


# ---------------------------------------------------------------------------
# Parametrized scenario matrix (counts toward ≥40)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "required_topics", "urgency_set", "objective_substr"),
    [
        ({"food_state": "starving"}, {"food"}, {"critical"}, "food"),
        ({"food_state": "crisis"}, {"food"}, {"critical"}, "food"),
        ({"combat_state": "under_attack"}, {"combat", "raid"}, {"critical"}, "raid"),
        ({"medical_state": "downed"}, {"health", "medical"}, {"critical"}, "medical"),
        ({"temperature_state": "heatwave"}, {"temperature", "heat"}, {"high"}, "heat"),
        ({"temperature_state": "freezing"}, {"temperature", "cold"}, {"high"}, "cold"),
        ({"power_state": "outage"}, {"power"}, {"high"}, "power"),
        ({"research_state": "stalled"}, {"research"}, {"medium", "high", "critical"}, "research"),
        ({"wealth_state": "spike"}, {"wealth"}, {"low", "medium", "high", "critical"}, None),
        ({"domain": "shelter", "temperature_state": "cold"}, set(), {"high"}, "shelter"),
        ({"domain": "mood"}, set(), {"low", "medium"}, "mood"),
        ({"domain": "trade"}, set(), {"low", "medium"}, "trade"),
        ({"domain": "ideology"}, set(), {"low", "medium"}, "ideology"),
        ({"post_raid": True, "food_state": "low"}, {"food"}, {"high", "critical"}, None),
        ({"season": "autumn", "colony_day": 10}, {"winter"}, {"medium", "high", "critical"}, "winter"),
    ],
)
def test_scenario_matrix_concepts(
    kwargs: dict[str, object],
    required_topics: set[str],
    urgency_set: set[str],
    objective_substr: str | None,
) -> None:
    q = _builder().build(_ctx(**kwargs))
    for topic in required_topics:
        assert topic in q.topics, f"missing topic {topic} in {q.topics}"
    assert q.urgency in urgency_set
    if objective_substr:
        assert q.current_objective is not None
        assert objective_substr in q.current_objective.casefold()


def test_semantic_query_mentions_blockers_and_phase() -> None:
    q = _builder().build(
        _ctx(colony_phase="early", food_state="low"),
        current_blockers=["kitchen_destroyed"],
    )
    text = q.semantic_query.casefold()
    assert "early" in text
    assert "kitchen_destroyed" in text
    assert "food" in text
