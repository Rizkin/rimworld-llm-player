"""Offline tests for compact Needle operational context and production 16L config."""

from __future__ import annotations

from pathlib import Path

from rimplayer.config import Settings
from rimplayer.latency.scenarios import build_scenarios
from rimplayer.planner.needle import (
    PRODUCTION_MAX_NEW_TOKENS,
    HeuristicNeedleRuntime,
    _prompt,
    production_weights_path,
)
from rimplayer.planner.state import PlannerObservation
from rimplayer.planner.tools import SEMANTIC_TOOLS
from rimplayer.state import ColonyState
from rimplayer.strategy.needle_context import (
    MAX_NEEDLE_CONTEXT_CHARS,
    NeedleContextBuilder,
    NeedleContextRequest,
    OperationalDomain,
    PawnCapability,
    capture_needle_stamp,
    executable_proposals,
    request_from_observation,
    score_primary_domain,
    stale_needle_reason,
)
from rimplayer.strategy.needle_runtime import (
    HEURISTIC_FALLBACK,
    REAL_LOCAL_AI_16L,
    REAL_LOCAL_AI_20L_FALLBACK,
    active_runtime_label,
    runtime_status_label,
)
from rimplayer.strategy.tool_index import catalogue_sha256, ensure_tool_index


def _obs(**kwargs: object) -> PlannerObservation:
    base: dict[str, object] = {
        "planner_request_id": "t1",
        "observation_game_tick": 1000,
        "day": 3,
        "population": 3,
        "food_days": 4.0,
        "commander_brief": "Commander policy Moderate. Objectives: Keep food above four days",
        "hard_constraints": ["No recruitment until the food buffer is stable."],
    }
    base.update(kwargs)
    return PlannerObservation.model_validate(base)


def test_context_budget_for_every_latency_fixture() -> None:
    builder = NeedleContextBuilder()
    for scenario in build_scenarios(50, 42):
        built = builder.build(request_from_observation(scenario.observation))
        assert len(built.text) <= MAX_NEEDLE_CONTEXT_CHARS
        assert built.context_chars == len(built.text)
        assert "Schemas:" not in built.text
        assert '"parameters"' not in built.text


def test_food_constraint_survives_compaction() -> None:
    builder = NeedleContextBuilder()
    obs = _obs(
        food_days=0.4,
        hard_constraints=["No recruitment until the food buffer is stable.", "Do not pursue hostiles."],
        commander_brief=(
            "Commander policy Moderate. Objectives: Stabilize food; "
            "Royalty throne impressiveness; Anomaly research history; Bedroom redesign"
        ),
    )
    built = builder.build(request_from_observation(obs))
    assert built.domain == OperationalDomain.FOOD
    assert "No recruitment until the food buffer is stable." in built.text
    assert "Do not pursue hostiles." in built.text
    assert "throne" not in built.text.lower()
    assert "anomaly" not in built.text.lower()
    assert len(built.text) <= MAX_NEEDLE_CONTEXT_CHARS


def test_recruitment_limit_preserved() -> None:
    obs = _obs(
        food_days=6.0,
        commander_brief="Commander policy. Objectives: Judge whether to recruit the prisoner",
        hard_constraints=["MAX_POPULATION_UNTIL_FOOD: population<=3 until food_days>=4"],
    )
    built = NeedleContextBuilder().build(
        NeedleContextRequest(
            observation=obs,
            hard_constraints=list(obs.hard_constraints),
            domain_override=OperationalDomain.RECRUITMENT,
        )
    )
    assert "MAX_POPULATION_UNTIL_FOOD" in built.text
    assert built.domain == OperationalDomain.RECRUITMENT


def test_medical_emergency_domain() -> None:
    obs = _obs(food_days=5.0, health={"bleeding": 2, "downed": 1})
    assert score_primary_domain(obs) == OperationalDomain.MEDICAL
    built = NeedleContextBuilder().build(request_from_observation(obs))
    assert "bleed=" in built.text
    assert len(built.text) <= MAX_NEEDLE_CONTEXT_CHARS


def test_combat_threat_domain() -> None:
    obs = _obs(food_days=5.0, defenses={"hostiles": True, "enemy_count": 4}, threats=["raid"])
    assert score_primary_domain(obs) == OperationalDomain.DEFENSE
    built = NeedleContextBuilder().build(request_from_observation(obs))
    assert "hostiles=" in built.text


def test_incapable_pawn_when_relevant() -> None:
    obs = _obs(food_days=0.8)
    request = NeedleContextRequest(
        observation=obs,
        hard_constraints=["Keep meals flowing"],
        pawns=[
            PawnCapability(name="Asha", skills={"cook": 8}, incapable=["Dumb Labor"], health="healthy"),
            PawnCapability(name="Bram", skills={"shoot": 9}, health="healthy"),
        ],
        domain_override=OperationalDomain.FOOD,
    )
    built = NeedleContextBuilder().build(request)
    assert "incapable Asha: Dumb Labor" in built.text or "incapable:Dumb Labor" in built.text


def test_blocked_resource_and_dlc_permission() -> None:
    obs = _obs(
        food_days=5.0,
        unresolved_tasks=["steel production blocked: no components"],
        commander_brief="Objectives: Unblock production",
    )
    built = NeedleContextBuilder().build(
        NeedleContextRequest(
            observation=obs,
            hard_constraints=["DLC Royalty=denied"],
            blocked_reason="steel production blocked: no components",
            dlc_permissions={"Royalty": False},
            domain_override=OperationalDomain.PRODUCTION,
        )
    )
    assert "BLOCKED" in built.text
    assert "steel production blocked" in built.text


def test_strategic_review_requirement() -> None:
    obs = _obs(unresolved_tasks=["strategic review required"], food_days=5.0)
    built = NeedleContextBuilder().build(request_from_observation(obs))
    assert "REVIEW required" in built.text


def test_tool_schema_not_duplicated_in_prompt() -> None:
    obs = _obs(
        commander_brief=(
            "Commander. Objectives: Keep food. Schemas: "
            + str([{"name": tool.name, "parameters": tool.parameters} for tool in SEMANTIC_TOOLS])
        )
    )
    text = _prompt(obs, list(SEMANTIC_TOOLS))
    assert "Schemas:" not in text
    for tool in SEMANTIC_TOOLS:
        assert f'"name": "{tool.name}"' not in text


def test_tool_index_invalidation(tmp_path: Path) -> None:
    index = tmp_path / "tools.idx"
    schemas = [{"name": "a", "description": "x", "parameters": {"type": "object", "properties": {}, "required": []}}]
    first = ensure_tool_index(index, schemas)
    index.write_text("stale-index", encoding="utf-8")
    Path(first.sidecar_path).write_text("deadbeef\n", encoding="utf-8")
    second = ensure_tool_index(index, schemas)
    assert second.discarded_stale is True
    assert not index.is_file()
    assert Path(second.sidecar_path).read_text(encoding="utf-8").strip() == catalogue_sha256(schemas)


def test_16l_config_defaults() -> None:
    settings = Settings()
    assert settings.needle_layers == 16
    assert settings.needle_model_path.endswith("needle3_16L.cact")
    assert settings.needle_context_max_chars == 2000
    assert settings.needle_context_target_chars == 1750
    assert settings.needle_max_new_tokens == 128
    assert settings.needle_max_new_tokens == PRODUCTION_MAX_NEW_TOKENS
    assert "rimworld_needle_tools.idx" in settings.needle_tool_index_path


def test_production_prefers_16l(tmp_path: Path, monkeypatch: object) -> None:
    models = tmp_path / "models"
    models.mkdir()
    sixteen = models / "needle3_16L.cact"
    twenty = models / "needle3.cact"
    sixteen.write_bytes(b"x")
    twenty.write_bytes(b"y")
    monkeypatch.chdir(tmp_path)  # type: ignore[attr-defined]
    settings = Settings(
        runtime_dir=tmp_path,
        needle_model_path=str(sixteen),
        needle_weights="",
    )
    chosen = production_weights_path(settings)
    assert chosen is not None
    assert chosen.name == "needle3_16L.cact"


def test_runtime_labels_distinct() -> None:
    assert active_runtime_label(runtime_kind="REAL_LOCAL_AI", loaded_layers=16) == REAL_LOCAL_AI_16L
    assert active_runtime_label(runtime_kind="REAL_LOCAL_AI", loaded_layers=20) == REAL_LOCAL_AI_20L_FALLBACK
    assert runtime_status_label(HeuristicNeedleRuntime()) == HEURISTIC_FALLBACK


def test_max_new_tokens_default() -> None:
    assert PRODUCTION_MAX_NEW_TOKENS == 128


def test_stale_result_rejection() -> None:
    state = ColonyState(game_tick=10, day=1, pawns=[{"id": 1}])
    state.derived.living_colonists = 1
    state.derived.food_days = 3.0
    start = capture_needle_stamp(state, timeline_id="t1", epoch_id="e1", policy_version="p1")
    other = capture_needle_stamp(state, timeline_id="t2", epoch_id="e1", policy_version="p1")
    reason = stale_needle_reason(start, other)
    assert reason == "STALE_NEEDLE_RESULT"
    assert executable_proposals([{"tool": "x"}], reason) == []


def test_domain_routing_and_irrelevant_exclusion() -> None:
    obs = _obs(
        food_days=0.3,
        commander_brief=(
            "Objectives: Stabilize food; Royalty title ceremony; Anomaly entity study; "
            "Bedroom impressiveness remodel"
        ),
        recent_strategic_decisions=["last:cooking", "last:royalty audience", "last:anomaly dig"],
    )
    built = NeedleContextBuilder().build(request_from_observation(obs))
    assert built.domain == OperationalDomain.FOOD
    assert "royalty" not in built.text.lower()
    assert "anomaly" not in built.text.lower()
    assert "bedroom" not in built.text.lower()


def test_oversize_mandatory_does_not_call_needle() -> None:
    obs = _obs(food_days=0.2)
    request = NeedleContextRequest(
        observation=obs,
        hard_constraints=[f"constraint-{index} " + ("x" * 900) for index in range(4)],
        strategic_goal="goal " + ("y" * 400),
        max_chars=2000,
        target_chars=1750,
    )
    built = NeedleContextBuilder().build(request)
    assert built.oversize is True
    assert built.call_needle is False
