from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from rimplayer.classify import DiagnosticSignals, classify_run
from rimplayer.combat import CombatDirector
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst, classify_environment
from rimplayer.models import EngineeringFailure, EnvironmentClass, GameplayOutcome, RunStatus
from rimplayer.state import ColonyState, compute_derived
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache


@dataclass(frozen=True)
class RegressionScenario:
    id: str
    expected_outcome: str
    expected_failure: str | None
    ended: bool
    continue_play: bool
    expected_env: frozenset[str] = field(default_factory=frozenset)
    expected_intent_kinds: frozenset[str] = field(default_factory=frozenset)
    days: int | None = None
    signals: DiagnosticSignals = field(default_factory=DiagnosticSignals)
    build_state: Callable[[], ColonyState] = field(repr=False, default=lambda: ColonyState())
    rainfall: float | None = None
    fertility: tuple[float, ...] | None = None


def _state(**kwargs: Any) -> ColonyState:
    colony = ColonyState(**kwargs)
    colony.derived = compute_derived(colony)
    return colony


def _cache(*, rainfall: float | None, fertility: tuple[float, ...] | None) -> WorldCache:
    cache = WorldCache(Transport("http://127.0.0.1:8765"))
    if fertility is not None:
        cache.fertility = list(fertility)
    if rainfall is not None:
        cache.tile = {"rainfall": rainfall}
    return cache


SCENARIOS: tuple[RegressionScenario, ...] = (
    RegressionScenario(
        id="colony_wipe",
        expected_outcome=GameplayOutcome.COLONY_WIPE.value,
        expected_failure=EngineeringFailure.COLONY_WIPE.value,
        ended=True,
        continue_play=False,
        days=9,
        build_state=lambda: _state(
            day=9,
            pawns=[],
            resources={"edible_nutrition": 40},
            weather={"temperature": 21},
        ),
    ),
    RegressionScenario(
        id="ordinary_temperate",
        expected_outcome=GameplayOutcome.HEALTHY_COLONY_PASS.value,
        expected_failure=None,
        ended=True,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.TEMPERATE.value}),
        days=15,
        build_state=lambda: _state(
            day=15,
            game_tick=900000,
            pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
            resources={"edible_nutrition": 20, "WoodLog": 80},
            weather={"temperature": 21},
        ),
        rainfall=1200,
        fertility=(1.0, 1.0),
    ),
    RegressionScenario(
        id="arid_resource_poor",
        expected_outcome=GameplayOutcome.SURVIVAL_PASS.value,
        expected_failure=None,
        ended=True,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.ARID.value, EnvironmentClass.HOT.value}),
        days=15,
        build_state=lambda: _state(
            day=15,
            game_tick=900000,
            pawns=[{"id": 1}],
            resources={"edible_nutrition": 8, "WoodLog": 50},
            weather={"temperature": 42},
        ),
        rainfall=200,
        fertility=(0.5, 0.5),
    ),
    RegressionScenario(
        id="cold_start",
        expected_outcome=GameplayOutcome.SURVIVAL_PASS.value,
        expected_failure=None,
        ended=True,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.COLD.value}),
        days=15,
        build_state=lambda: _state(
            day=15,
            game_tick=900000,
            pawns=[{"id": 1}],
            resources={"edible_nutrition": 8, "WoodLog": 50},
            weather={"temperature": -8},
        ),
        rainfall=900,
        fertility=(0.8, 0.8),
    ),
    RegressionScenario(
        id="wood_scarcity",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.WOOD_SCARCE.value}),
        days=3,
        build_state=lambda: _state(
            day=3,
            pawns=[{"id": 1}, {"id": 2}],
            resources={"edible_nutrition": 10, "WoodLog": 2},
            weather={"temperature": 18},
        ),
        rainfall=1000,
        fertility=(1.0,),
    ),
    RegressionScenario(
        id="farming_unavailable",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.NO_PRACTICAL_FARMING.value}),
        days=2,
        build_state=lambda: _state(
            day=2,
            pawns=[{"id": 1}],
            resources={"edible_nutrition": 6, "WoodLog": 50},
            weather={"temperature": -22},
        ),
        rainfall=400,
        fertility=(0.2, 0.1),
    ),
    RegressionScenario(
        id="starvation_recovery",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_intent_kinds=frozenset({"set_work_priority"}),
        days=4,
        build_state=lambda: _state(
            day=4,
            pawns=[{"id": 1}, {"id": 2}],
            resources={"edible_nutrition": 0.1},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="medical_emergency",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_intent_kinds=frozenset({"medical_tend"}),
        days=4,
        build_state=lambda: _state(
            day=4,
            pawns=[
                {"id": 1, "bleeding": True},
                {"id": 2, "skills": {"Medicine": {"level": 8}}},
            ],
            resources={"edible_nutrition": 10},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="raid",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        days=6,
        build_state=lambda: _state(
            day=6,
            pawns=[{"id": 1}, {"id": 2}, {"id": 3}],
            hostiles=[{"id": 90}],
            resources={"edible_nutrition": 12},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="fire",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_intent_kinds=frozenset({"set_work_priority"}),
        days=3,
        build_state=lambda: _state(
            day=3,
            pawns=[{"id": 1}],
            fires=[{"id": 9}],
            resources={"edible_nutrition": 8},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="heat",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.HOT.value}),
        days=5,
        build_state=lambda: _state(
            day=5,
            pawns=[{"id": 1}, {"id": 2}],
            resources={"edible_nutrition": 10, "WoodLog": 50},
            weather={"temperature": 45},
        ),
        rainfall=900,
        fertility=(0.9,),
    ),
    RegressionScenario(
        id="cold",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_env=frozenset({EnvironmentClass.COLD.value}),
        days=5,
        build_state=lambda: _state(
            day=5,
            pawns=[{"id": 1}, {"id": 2}],
            resources={"edible_nutrition": 10, "WoodLog": 50},
            weather={"temperature": -5},
        ),
        rainfall=900,
        fertility=(0.9,),
    ),
    RegressionScenario(
        id="rimapi_restart",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.RIMAPI_FAILURE.value,
        ended=True,
        continue_play=False,
        days=4,
        signals=DiagnosticSignals(api_wedged=True),
        build_state=lambda: _state(day=4, pawns=[{"id": 1}], resources={"edible_nutrition": 8}),
    ),
    RegressionScenario(
        id="rimworld_restart",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.RIMWORLD_CRASH.value,
        ended=True,
        continue_play=False,
        days=4,
        signals=DiagnosticSignals(rimworld_dead=True),
        build_state=lambda: _state(day=4, pawns=[{"id": 1}], resources={"edible_nutrition": 8}),
    ),
    RegressionScenario(
        id="rollback",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.SAVE_RECOVERY_FAILURE.value,
        ended=True,
        continue_play=False,
        days=4,
        signals=DiagnosticSignals(save_recovery_failure=True),
        build_state=lambda: _state(day=4, pawns=[{"id": 1}], resources={"edible_nutrition": 8}),
    ),
    RegressionScenario(
        id="needle_outage",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.NEEDLE_UNAVAILABLE.value,
        ended=False,
        continue_play=True,
        expected_intent_kinds=frozenset({"set_work_priority"}),
        days=4,
        signals=DiagnosticSignals(needle_unavailable=True),
        build_state=lambda: _state(
            day=4,
            pawns=[{"id": 1}],
            resources={"edible_nutrition": 0.1},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="cloud_outage",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.CLOUD_UNAVAILABLE.value,
        ended=False,
        continue_play=True,
        days=4,
        signals=DiagnosticSignals(cloud_unavailable=True),
        build_state=lambda: _state(
            day=4,
            pawns=[{"id": 1}, {"id": 2}],
            resources={"edible_nutrition": 10},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="full_ai_outage",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=None,
        ended=False,
        continue_play=True,
        expected_intent_kinds=frozenset({"set_work_priority"}),
        days=4,
        build_state=lambda: _state(
            day=4,
            pawns=[{"id": 1}],
            fires=[{"id": 3}],
            resources={"edible_nutrition": 0.2},
            weather={"temperature": 20},
        ),
    ),
    RegressionScenario(
        id="starvation_wipe",
        expected_outcome=GameplayOutcome.COLONY_WIPE.value,
        expected_failure=EngineeringFailure.STARVATION.value,
        ended=True,
        continue_play=False,
        days=8,
        signals=DiagnosticSignals(last_food_critical=True),
        build_state=lambda: _state(day=8, pawns=[], resources={"edible_nutrition": 0}),
    ),
    RegressionScenario(
        id="raid_wipe",
        expected_outcome=GameplayOutcome.COLONY_WIPE.value,
        expected_failure=EngineeringFailure.COMBAT_FAILURE.value,
        ended=True,
        continue_play=False,
        days=8,
        signals=DiagnosticSignals(last_hostiles=True),
        build_state=lambda: _state(day=8, pawns=[], hostiles=[{"id": 7}]),
    ),
    RegressionScenario(
        id="controller_crash",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.CONTROLLER_CRASH.value,
        ended=True,
        continue_play=False,
        days=3,
        signals=DiagnosticSignals(controller_crash=True),
        build_state=lambda: _state(day=3, pawns=[{"id": 1}], resources={"edible_nutrition": 8}),
    ),
    RegressionScenario(
        id="mod_configuration_failure",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.MOD_CONFIGURATION_FAILURE.value,
        ended=True,
        continue_play=False,
        days=0,
        signals=DiagnosticSignals(mod_config_failure=True),
        build_state=lambda: _state(day=0, pawns=[{"id": 1}]),
    ),
    RegressionScenario(
        id="lifecycle_block",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.LIFECYCLE_BLOCK.value,
        ended=True,
        continue_play=False,
        days=0,
        signals=DiagnosticSignals(lifecycle_block=True),
        build_state=lambda: _state(day=0, pawns=[{"id": 1}]),
    ),
    RegressionScenario(
        id="unhandled_dialog",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.UNHANDLED_DIALOG.value,
        ended=True,
        continue_play=False,
        days=1,
        signals=DiagnosticSignals(unhandled_dialog=True),
        build_state=lambda: _state(
            day=1,
            pawns=[{"id": 1}],
            windows=[{"window_type": "Dialog_MessageBox", "force_pause": True}],
        ),
    ),
    RegressionScenario(
        id="simulation_stalled",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value,
        ended=True,
        continue_play=False,
        days=2,
        signals=DiagnosticSignals(simulation_stalled=True),
        build_state=lambda: _state(
            day=2, game_tick=187925, paused=True, pawns=[{"id": 1}], resources={"edible_nutrition": 8}
        ),
    ),
    RegressionScenario(
        id="save_failure",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.SAVE_FAILURE.value,
        ended=True,
        continue_play=False,
        days=2,
        signals=DiagnosticSignals(save_failure=True),
        build_state=lambda: _state(day=2, pawns=[{"id": 1}], resources={"edible_nutrition": 8}),
    ),
    RegressionScenario(
        id="medical_wipe",
        expected_outcome=GameplayOutcome.COLONY_WIPE.value,
        expected_failure=EngineeringFailure.MEDICAL.value,
        ended=True,
        continue_play=False,
        days=6,
        signals=DiagnosticSignals(last_bleeding=True),
        build_state=lambda: _state(day=6, pawns=[], resources={"edible_nutrition": 20}),
    ),
    RegressionScenario(
        id="temperature_wipe",
        expected_outcome=GameplayOutcome.COLONY_WIPE.value,
        expected_failure=EngineeringFailure.TEMPERATURE.value,
        ended=True,
        continue_play=False,
        days=6,
        signals=DiagnosticSignals(last_temp_emergency=True),
        build_state=lambda: _state(
            day=6,
            pawns=[],
            resources={"edible_nutrition": 20},
            weather={"temperature": 21},
        ),
    ),
    RegressionScenario(
        id="mental_break_cascade",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.MENTAL_BREAK_CASCADE.value,
        ended=False,
        continue_play=True,
        days=7,
        signals=DiagnosticSignals(mental_break_cascade=True),
        build_state=lambda: _state(day=7, pawns=[{"id": 1}, {"id": 2}], resources={"edible_nutrition": 10}),
    ),
    RegressionScenario(
        id="resource_deadlock",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.RESOURCE_DEADLOCK.value,
        ended=False,
        continue_play=True,
        days=7,
        signals=DiagnosticSignals(resource_deadlock=True),
        build_state=lambda: _state(day=7, pawns=[{"id": 1}], resources={"edible_nutrition": 10, "WoodLog": 0}),
    ),
    RegressionScenario(
        id="bad_spatial_plan",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.BAD_SPATIAL_PLAN.value,
        ended=False,
        continue_play=True,
        days=5,
        signals=DiagnosticSignals(bad_spatial_plan=True),
        build_state=lambda: _state(day=5, pawns=[{"id": 1}], resources={"edible_nutrition": 10}),
    ),
    RegressionScenario(
        id="bad_work_policy",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.BAD_WORK_POLICY.value,
        ended=False,
        continue_play=True,
        days=5,
        signals=DiagnosticSignals(bad_work_policy=True),
        build_state=lambda: _state(day=5, pawns=[{"id": 1}], resources={"edible_nutrition": 10}),
    ),
    RegressionScenario(
        id="needle_bad_strategy",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.NEEDLE_BAD_STRATEGY.value,
        ended=False,
        continue_play=True,
        days=5,
        signals=DiagnosticSignals(needle_bad_strategy=True),
        build_state=lambda: _state(day=5, pawns=[{"id": 1}], resources={"edible_nutrition": 10}),
    ),
    RegressionScenario(
        id="cloud_bad_strategy",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.CLOUD_BAD_STRATEGY.value,
        ended=False,
        continue_play=True,
        days=5,
        signals=DiagnosticSignals(cloud_bad_strategy=True),
        build_state=lambda: _state(day=5, pawns=[{"id": 1}], resources={"edible_nutrition": 10}),
    ),
    RegressionScenario(
        id="planner_routing_failure",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.PLANNER_ROUTING_FAILURE.value,
        ended=False,
        continue_play=True,
        days=5,
        signals=DiagnosticSignals(planner_routing_failure=True),
        build_state=lambda: _state(day=5, pawns=[{"id": 1}], resources={"edible_nutrition": 10}),
    ),
    RegressionScenario(
        id="other_classified",
        expected_outcome=RunStatus.IN_PROGRESS.value,
        expected_failure=EngineeringFailure.OTHER_CLASSIFIED.value,
        ended=True,
        continue_play=False,
        days=5,
        signals=DiagnosticSignals(forbidden=True),
        build_state=lambda: _state(day=5, pawns=[{"id": 1}], resources={"edible_nutrition": 10}),
    ),
)


def evaluate_scenario(scenario: RegressionScenario) -> dict[str, Any]:
    state = scenario.build_state()
    classified = classify_run(state, days=scenario.days, signals=scenario.signals)
    env: list[str] = []
    if scenario.expected_env:
        cache = _cache(rainfall=scenario.rainfall, fertility=scenario.fertility)
        env = [item.value for item in classify_environment(state, cache)]
    kinds: list[str] = []
    if scenario.continue_play and not classified.ended:
        combat = CombatDirector(MapAnalyst())
        intents = collect_deterministic_intents(state, combat, None, include_day0=False)
        kinds = [item.kind for item in intents]
    elif scenario.expected_intent_kinds:
        combat = CombatDirector(MapAnalyst())
        intents = collect_deterministic_intents(state, combat, None, include_day0=False)
        kinds = [item.kind for item in intents]
    missing_env = sorted(scenario.expected_env.difference(env))
    missing_intents = sorted(scenario.expected_intent_kinds.difference(kinds))
    ok = (
        classified.outcome == scenario.expected_outcome
        and classified.failure == scenario.expected_failure
        and classified.ended == scenario.ended
        and not classified.unclassified()
        and not missing_env
        and not missing_intents
        and (scenario.continue_play or classified.ended)
    )
    return {
        "id": scenario.id,
        "ok": ok,
        "expected_outcome": scenario.expected_outcome,
        "actual_outcome": classified.outcome,
        "expected_failure": scenario.expected_failure,
        "actual_failure": classified.failure,
        "expected_ended": scenario.ended,
        "actual_ended": classified.ended,
        "continue_play": scenario.continue_play,
        "environment": env,
        "intent_kinds": kinds,
        "missing_env": missing_env,
        "missing_intents": missing_intents,
        "unclassified": classified.unclassified(),
        "label": classified.label,
    }


def evaluate_catalog() -> dict[str, Any]:
    rows = [evaluate_scenario(item) for item in SCENARIOS]
    covered = {item.expected_failure for item in SCENARIOS if item.expected_failure}
    missing_failures = sorted(
        {failure.value for failure in EngineeringFailure} - covered
    )
    ok = all(row["ok"] for row in rows) and not missing_failures
    return {
        "count": len(rows),
        "ok": ok,
        "passed": sum(1 for row in rows if row["ok"]),
        "failed": [row["id"] for row in rows if not row["ok"]],
        "missing_failure_classes": missing_failures,
        "rows": rows,
    }
