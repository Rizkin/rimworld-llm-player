"""Focused WORLD intelligence unit tests (Agent B / B028)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from rimplayer.intelligence.analyzers.world import (
    assess_caravan_readiness,
    derive_nearby_settlements,
    evaluate_quest,
    faction_posture_from_observed,
)
from rimplayer.intelligence.collectors.world import (
    WorldRawInputs,
    collect_game_context,
    collect_quests,
    collect_world_dossier,
)
from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance
from rimplayer.intelligence.models.world import (
    CaravanReadinessStatus,
    FactionPosture,
    QuestDossier,
    QuestOpportunityBand,
    SettlementRef,
    WorldDossier,
)
from rimplayer.models import EnvironmentClass
from rimplayer.state import ColonyState


def test_game_context_uses_observed_state_leaves_scenario_unknown() -> None:
    state = ColonyState(
        game_tick=120000,
        day=2,
        storyteller="Cassandra",
        difficulty="Medium",
        starting_tile="112216",
        world_seed="seed-1",
    )
    raw = WorldRawInputs(
        version={"rimworld_version": "1.5.4063", "rimapi_version": "1.10.0", "api_version": "v1"},
        mods=[
            {"package_id": "ludeon.rimworld"},
            {"package_id": "ludeon.rimworld.biotech"},
            {"package_id": "redeyedev.rimapi"},
        ],
        datetime_payload={"day": 2},
    )
    ctx = collect_game_context(state, raw)
    assert ctx.rimworld_version == "1.5.4063"
    assert ctx.storyteller == "Cassandra"
    assert ctx.current_tile_id == "112216"
    assert ctx.scenario is None
    assert ctx.provenance.get("scenario") == FieldProvenance.NEEDS_PROBE
    assert "ludeon.rimworld.biotech" in ctx.dlc_package_ids
    assert ctx.season is None
    assert ctx.provenance.get("season") == FieldProvenance.PARTIAL


def test_quests_container_partial_no_invented_rewards() -> None:
    payload = {
        "active_quests": [
            {"id": "q1", "title": "Refugee hospitality"},
            {"id": "q2", "name": "Shuttle crash", "status": "Active"},
        ],
        "historical_quests": [{"id": "qh1", "title": "Old favor"}],
    }
    active, historical, status = collect_quests(payload)
    assert status == AvailabilityStatus.PARTIAL
    assert len(active) == 2
    assert active[0].quest_id == "q1"
    assert active[0].rewards_observed == []
    assert active[0].provenance.get("rewards_observed") == FieldProvenance.UNKNOWN
    assert len(historical) == 1
    assert historical[0].historical is True


def test_quest_evaluation_never_auto_accept() -> None:
    quest = QuestDossier(quest_id="q1", title="Trade request", rewards_observed=["silver"])
    evaluation = evaluate_quest(quest)
    assert evaluation.auto_accept_forbidden is True
    assert evaluation.band in {
        QuestOpportunityBand.CONDITIONAL,
        QuestOpportunityBand.LOW_PRIORITY,
        QuestOpportunityBand.UNKNOWN,
    }
    assert evaluation.combat_pressure.value == "UNKNOWN"


def test_nearby_settlements_do_not_rank_without_travel_cost() -> None:
    settlements = [
        SettlementRef(settlement_id="home", tile_id="1", is_player=True),
        SettlementRef(settlement_id="a", tile_id="10", is_player=False, relation="friendly"),
        SettlementRef(settlement_id="b", tile_id="20", is_player=False, relation="hostile"),
    ]
    nearby = derive_nearby_settlements(
        origin_tile_id="1",
        settlements=settlements,
        travel_costs=None,
    )
    assert len(nearby.nearby) == 2
    assert nearby.nearest_friendly is None
    assert nearby.nearest_hostile is None
    assert nearby.travel_accessibility_status == AvailabilityStatus.NEEDS_PROBE


def test_nearby_settlements_rank_when_travel_cost_exposed() -> None:
    settlements = [
        SettlementRef(settlement_id="home", tile_id="1", is_player=True),
        SettlementRef(
            settlement_id="far_friend",
            tile_id="99",
            faction_id="f1",
            is_player=False,
            tradeable=True,
        ),
        SettlementRef(
            settlement_id="near_friend",
            tile_id="5",
            faction_id="f1",
            is_player=False,
            tradeable=True,
        ),
        SettlementRef(
            settlement_id="near_hostile",
            tile_id="6",
            faction_id="f2",
            is_player=False,
        ),
    ]
    from rimplayer.intelligence.models.world import FactionDossier

    factions = [
        FactionDossier(faction_id="f1", posture=FactionPosture.FRIENDLY),
        FactionDossier(faction_id="f2", posture=FactionPosture.HOSTILE),
    ]
    nearby = derive_nearby_settlements(
        origin_tile_id="1",
        settlements=settlements,
        factions=factions,
        travel_costs={"5": 10.0, "6": 12.0, "99": 100.0},
    )
    assert nearby.nearest_friendly is not None
    assert nearby.nearest_friendly.settlement_id == "near_friend"
    assert nearby.nearest_hostile is not None
    assert nearby.nearest_hostile.settlement_id == "near_hostile"
    assert nearby.ranking_basis == "observed_travel_cost"


def test_faction_posture_needs_probe_without_data() -> None:
    assert faction_posture_from_observed(relation=None, goodwill=None) == FactionPosture.NEEDS_PROBE
    assert faction_posture_from_observed(relation="Hostile", goodwill=None) == FactionPosture.HOSTILE


def test_caravan_readiness_needs_probe_without_payloads() -> None:
    ready = assess_caravan_readiness()
    assert ready.status == CaravanReadinessStatus.NEEDS_PROBE
    assert ready.travel_cost_exposed is False


def test_world_dossier_degraded_flags_when_factions_unprobed() -> None:
    state = ColonyState(
        game_tick=60000,
        day=1,
        starting_tile="42",
        storyteller="Randy",
        environment=[EnvironmentClass.TEMPERATE],
    )
    dossier = collect_world_dossier(state, raw=WorldRawInputs())
    assert isinstance(dossier, WorldDossier)
    assert dossier.factions_status == AvailabilityStatus.NEEDS_PROBE
    assert "WORLD_FACTION_DATA=UNKNOWN" in dossier.degraded_flags
    assert dossier.geography.roads_rivers_status == AvailabilityStatus.NOT_EXPOSED
    assert dossier.caravan.status == CaravanReadinessStatus.NEEDS_PROBE
    assert dossier.quests_status == AvailabilityStatus.PARTIAL
    assert dossier.trade.survival_reserves_protected is True
    assert dossier.trade.export_candidates == []


def test_world_dossier_with_grid_and_quests() -> None:
    state = ColonyState(game_tick=100, day=0, starting_tile="7")
    raw = WorldRawInputs(
        world_grid={
            "tiles": [
                {"id": 7, "biome": "TemperateForest", "temperature": 18.0, "rainfall": 1100.0, "hilliness": "Flat"},
                {"id": 8, "biome": "Ocean", "temperature": 10.0, "rainfall": 0.0, "hilliness": "Flat"},
            ]
        },
        quests={"active_quests": [{"id": "a1", "title": "Joiner"}], "historical_quests": []},
        player_settlements={"settlements": [{"tile_id": 7, "faction": {"is_player": True, "name": "Colony"}}]},
    )
    dossier = collect_world_dossier(state, raw=raw)
    assert dossier.geography.tile_count == 2
    assert dossier.geography.land_tile_count == 1
    assert dossier.geography.current_tile is not None
    assert dossier.geography.current_tile.biome == "TemperateForest"
    assert len(dossier.quests_active) == 1
    assert dossier.active_opportunity_labels
    assert dossier.quest_posture_for_grand != ""


def test_world_models_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        WorldDossier(unexpected=True)  # type: ignore[call-arg]


def test_collectors_do_not_import_transport() -> None:
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "src" / "rimplayer" / "intelligence"
    # Validation/qualify helpers may open read-only Transport; collectors/analyzers must not.
    skip_names = {"qualify_runtime.py", "fixtures_runtime.py", "diagnostics.py"}
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if path.name in skip_names:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "transport" in alias.name or "executor" in alias.name:
                        offenders.append(str(path))
            if isinstance(node, ast.ImportFrom) and node.module:
                if "transport" in node.module or node.module.endswith("executor"):
                    offenders.append(str(path))
                if any(alias.name in {"transport", "ActionExecutor", "ActionIntent"} for alias in node.names):
                    offenders.append(str(path))
    assert offenders == []
