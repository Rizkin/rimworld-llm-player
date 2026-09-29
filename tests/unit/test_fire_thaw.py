"""ADR-V2_1-FIRE-DOMAIN-01 §4.2-§4.5: Firefighter guard, back-stop, no ownership claim, flag."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from rimplayer.arbiter import IntentArbiter
from rimplayer.combat import CombatDirector
from rimplayer.config import Settings
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.loop import (
    FIRE_BACKSTOP_PREFIX,
    GameLoop,
    collect_deterministic_intents,
    note_fire_backstop,
)
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import PRIORITY_RANK, ActionResult, Priority
from rimplayer.monitoring.obligations import MonitorContext
from rimplayer.monitoring.obligations import _fire as fire_obligation_rule
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.validators import validate_decision
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.reflexes import reflex_intents
from rimplayer.state import ColonyState, compute_derived
from rimplayer.strategy.needle_context import critical_regime

ROOT = Path(__file__).resolve().parents[2]
# UNVERIFIED on the pinned build (ADR §1.4); vanilla Alert_Fire label, classified by label.
FIRE_ALERT = {"label": "Fire", "explanation": "", "priority": "High", "targets": [], "cells": []}
MEAL_ALERT = {
    "label": "Need meal source",
    "explanation": "Build a stove, campfire, or nutrient dispenser.",
    "priority": "Medium",
    "targets": [],
    "cells": [],
}
MANUAL_MARKER = 99
DELIVERED = [
    ActionResult.SUCCESS,
    ActionResult.ACCEPTED_PENDING,
    ActionResult.ALREADY_SATISFIED,
    ActionResult.PARTIAL_ACCEPTANCE,
    ActionResult.FAILED_VERIFIED,
    ActionResult.TIMED_OUT,
    ActionResult.UNKNOWN_RESULT,
]
UNDELIVERED = [
    ActionResult.DEFERRED,
    ActionResult.DEFERRED_PAUSED_UNKNOWN,
    ActionResult.CIRCUIT_OPEN,
    ActionResult.CAPABILITY_MISSING,
    ActionResult.REJECTED,
]


def _pawn(pawn_id: int, rows: dict[str, int] | None, **extra: Any) -> dict[str, Any]:
    pawn: dict[str, Any] = {"id": pawn_id, "position": {"x": pawn_id, "z": 1}, **extra}
    if rows is not None:
        pawn["work_info"] = {
            "work_priorities": [{"work_type": k, "priority": v} for k, v in rows.items() if v > 0]
        }
    return pawn


def _state(
    pawns: list[dict[str, Any]],
    *,
    alerts: list[dict[str, Any]] | None = None,
    fires: list[dict[str, Any]] | None = None,
    tick: int = 100,
) -> ColonyState:
    state = ColonyState(
        game_tick=tick,
        pawns=pawns,
        alerts=list([FIRE_ALERT] if alerts is None else alerts),
        fires=list(fires or []),
        resources={"edible_nutrition": 500.0},
    )
    state.derived = compute_derived(state)
    return state


def _with_mode(pawns: list[dict[str, Any]], manual: bool) -> list[dict[str, Any]]:
    # A colonist row other than 3 proves manual mode (work_policy.infer_work_priority_mode).
    return [*pawns, _pawn(MANUAL_MARKER, {"Mining": 4, "Firefighter": 1})] if manual else pawns


def _fire(intents: list[ActionIntent]) -> list[ActionIntent]:
    return [
        item
        for item in intents
        if item.kind == "set_work_priority" and item.idempotency_key.startswith(FIRE_BACKSTOP_PREFIX)
    ]


def _fire_ids(intents: list[ActionIntent]) -> list[int]:
    return [int(item.args["body"]["id"]) for item in _fire(intents) if item.args["body"]["id"] != MANUAL_MARKER]


def _shape(item: ActionIntent) -> tuple[Any, ...]:
    return (
        item.source,
        item.priority,
        item.kind,
        item.semantic,
        json.dumps(item.args, sort_keys=True),
        tuple(item.target_pawn_ids),
        item.idempotency_key,
        item.created_game_tick,
        item.claim_ownership,
        item.action_class,
        item.expires_game_tick,
        item.cooldown_game_ticks,
    )


# --- §4.5 flag ---------------------------------------------------------------------------------


def test_flag_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIRE_THAW_ENABLED", raising=False)
    assert Settings(_env_file=None).fire_thaw_enabled is False  # type: ignore[call-arg]


@pytest.mark.parametrize("name", [".env.example", ".env.p50", ".env"])
def test_committed_env_files_do_not_enable_fire_thaw(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} absent")
    text = path.read_text(encoding="utf-8", errors="replace")
    pattern = r"^\s*FIRE_THAW_ENABLED\s*=\s*(1|true|yes|on)\s*$"
    assert re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE) is None


def _loop(tmp_path: Path, settings: Settings) -> GameLoop:
    return GameLoop(
        observer=MagicMock(),
        executor=MagicMock(),
        lifecycle=MagicMock(),
        saves=MagicMock(),
        ledger=Ledger(tmp_path / "fire.sqlite3", settings=settings),
        watchdog=MagicMock(),
        analyst=MagicMock(),
        settings=settings,
    )


def test_loop_backstop_exists_only_with_flag(tmp_path: Path) -> None:
    assert _loop(tmp_path, Settings(_env_file=None)).fire_backstop is None  # type: ignore[call-arg]
    on = _loop(tmp_path, Settings(_env_file=None, fire_thaw_enabled=True))  # type: ignore[call-arg]
    assert on.fire_backstop == set()


@pytest.mark.parametrize("manual", [False, True])
@pytest.mark.parametrize("firefighter", [None, 1, 2, 3, 4])
def test_flag_off_is_baseline_behaviour(manual: bool, firefighter: int | None) -> None:
    rows = {"Mining": 3} if firefighter is None else {"Firefighter": firefighter}
    state = _state(_with_mode([_pawn(1, rows), _pawn(2, None)], manual))
    default = reflex_intents(state)
    off = reflex_intents(state, fire_thaw=False)
    assert [_shape(i) for i in default] == [_shape(i) for i in off]
    fire = _fire(off)
    # Baseline: one write per capable living pawn regardless of readback, claiming ownership.
    assert sorted(int(i.args["body"]["id"]) for i in fire) == sorted(
        [1, 2, MANUAL_MARKER] if manual else [1, 2]
    )
    assert all(item.claim_ownership for item in fire)


def test_flag_off_collect_matches_reflex_without_backstop() -> None:
    state = _state([_pawn(1, {"Firefighter": 1}), _pawn(2, {})])
    combat = CombatDirector(MapAnalyst())
    day0 = CrashlandedDay0(MapAnalyst())
    collected = _fire(collect_deterministic_intents(state, combat, day0, include_day0=False))
    direct = _fire(reflex_intents(state, combat.is_drafted, day0.unavailable | day0.food_backstop))
    assert [_shape(i) for i in collected] == [_shape(i) for i in direct]
    assert sorted(int(i.args["body"]["id"]) for i in collected) == [1, 2]


# --- §4.2 guard table ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("manual", "firefighter", "expect_write"),
    [
        (False, None, True),  # absent row -> enable
        (False, 1, False),
        (False, 3, False),  # simple mode: any present row is satisfied (rank inert)
        (True, None, True),
        (True, 1, False),
        (True, 2, True),  # manual mode: raise to 1
        (True, 3, True),
        (True, 4, True),
    ],
)
def test_guard_table(manual: bool, firefighter: int | None, expect_write: bool) -> None:
    rows = {"Mining": 3} if firefighter is None else {"Firefighter": firefighter}
    if not manual and firefighter == 1:
        rows["Mining"] = 3  # a lone 1 would itself prove manual mode; keep a simple-mode reading
    pawns = _with_mode([_pawn(1, rows)], manual)
    state = _state(pawns)
    ids = _fire_ids(reflex_intents(state, fire_thaw=True))
    if not manual and firefighter == 1:
        # Firefighter=1 is only observable in manual mode; the guard still treats it as satisfied.
        assert ids == []
        return
    assert ids == ([1] if expect_write else [])


def test_unknown_work_list_writes_bounded_by_backstop() -> None:
    state = _state([_pawn(1, None)])
    backstop: set[str] = set()
    emitted: list[int] = []
    for _ in range(50):
        for item in _fire(reflex_intents(state, fire_thaw=True, blocked=set(backstop))):
            emitted.append(int(item.args["body"]["id"]))
            note_fire_backstop(backstop, item, ActionResult.SUCCESS)
    assert emitted == [1]


def test_blocked_and_refused_keep_precedence() -> None:
    disabled = _pawn(1, None)
    disabled["work_info"] = {"work_priorities": [{"work_type": "Firefighter", "is_totally_disabled": True}]}
    state = _state([disabled, _pawn(2, {})])
    assert _fire_ids(reflex_intents(state, fire_thaw=True)) == [2]
    assert _fire_ids(reflex_intents(state, fire_thaw=True, blocked={"work:2:Firefighter"})) == []


def test_absent_incapable_rejected_once_then_refused() -> None:
    state = _state([_pawn(1, {"Mining": 3})])
    day0 = CrashlandedDay0(MapAnalyst())
    backstop: set[str] = set()
    emitted: list[int] = []
    for _ in range(20):
        for item in _fire(reflex_intents(state, None, day0.unavailable | backstop, fire_thaw=True)):
            emitted.append(int(item.args["body"]["id"]))
            day0.note_result(item, ActionResult.REJECTED, "Cannot set priority for disabled work type")
            note_fire_backstop(backstop, item, ActionResult.REJECTED)
    assert emitted == [1]
    assert "work:1:Firefighter" in day0.unavailable
    assert backstop == set()


# --- §4.3 bounded emissions ----------------------------------------------------------------------


@pytest.mark.parametrize("manual", [False, True])
def test_no_reemit_loop_1000_observations_readback_updated(manual: bool) -> None:
    rows: dict[int, dict[str, int]] = {1: {"Mining": 3}, 2: {"Firefighter": 3}, 3: {}}
    counts: dict[int, int] = {}
    for _ in range(1000):
        state = _state(_with_mode([_pawn(pid, dict(r)) for pid, r in rows.items()], manual))
        for pid in _fire_ids(reflex_intents(state, fire_thaw=True)):
            counts[pid] = counts.get(pid, 0) + 1
            # Readback after the write: manual reads 1, simple reads 3 (GetPriority clamps).
            rows[pid]["Firefighter"] = 1 if manual else 3
    assert counts, "a write was expected"
    assert max(counts.values()) == 1
    if manual:
        assert set(counts) == {1, 2, 3}
    else:
        assert set(counts) == {1, 3}


@pytest.mark.parametrize("manual", [False, True])
def test_frozen_readback_bounded_on_reflex_directly(manual: bool) -> None:
    rows: dict[int, dict[str, int]] = {1: {"Mining": 3}, 2: {"Firefighter": 2} if manual else {}}
    backstop: set[str] = set()
    counts: dict[int, int] = {}
    for _ in range(1000):
        state = _state(_with_mode([_pawn(pid, dict(r)) for pid, r in rows.items()], manual))
        for item in _fire(reflex_intents(state, fire_thaw=True, blocked=set(backstop))):
            pid = int(item.args["body"]["id"])
            counts[pid] = counts.get(pid, 0) + 1
            note_fire_backstop(backstop, item, ActionResult.SUCCESS)
    assert counts and max(counts.values()) == 1


@pytest.mark.parametrize("result", DELIVERED)
def test_delivered_results_feed_backstop(result: ActionResult) -> None:
    (item,) = _fire(reflex_intents(_state([_pawn(1, {})]), fire_thaw=True))
    backstop: set[str] = set()
    note_fire_backstop(backstop, item, result)
    assert backstop == {f"{FIRE_BACKSTOP_PREFIX}1"}


@pytest.mark.parametrize("result", UNDELIVERED)
def test_undelivered_results_do_not_feed_backstop(result: ActionResult) -> None:
    (item,) = _fire(reflex_intents(_state([_pawn(1, {})]), fire_thaw=True))
    backstop: set[str] = set()
    note_fire_backstop(backstop, item, result)
    assert backstop == set()


def test_backstop_ignores_other_sources_and_kinds() -> None:
    backstop: set[str] = set()
    for source, kind in (("needle", "set_work_priority"), ("reflexes", "set_draft")):
        other = intent(
            source=source,
            priority=Priority.P4_FIRE_STARVE_TEMP,
            kind=kind,
            semantic=kind,
            args={"body": {"id": 1, "work": "Firefighter", "priority": 1}},
            created_game_tick=100,
            idempotency_key=f"{FIRE_BACKSTOP_PREFIX}1",
        )
        note_fire_backstop(backstop, other, ActionResult.SUCCESS)
    assert backstop == set()


def test_backstop_via_loop_lasts_one_fire_episode() -> None:
    combat = CombatDirector(MapAnalyst())
    day0 = CrashlandedDay0(MapAnalyst())
    backstop: set[str] = set()
    burning = _state(_with_mode([_pawn(1, {"Firefighter": 2})], True))

    def fire_ids(state: ColonyState) -> list[int]:
        found = _fire(
            collect_deterministic_intents(state, combat, day0, include_day0=False, fire_backstop=backstop)
        )
        return [int(i.args["body"]["id"]) for i in found if i.args["body"]["id"] != MANUAL_MARKER]

    first = _fire(
        collect_deterministic_intents(burning, combat, day0, include_day0=False, fire_backstop=backstop)
    )
    assert [int(i.args["body"]["id"]) for i in first] == [1]
    note_fire_backstop(backstop, first[0], ActionResult.SUCCESS)
    # Readback frozen at 2 (write left it unchanged): not emitted again this episode.
    assert fire_ids(burning) == []
    calm = _state(_with_mode([_pawn(1, {"Firefighter": 2})], True), alerts=[MEAL_ALERT])
    assert calm.derived.fire_emergency is False
    assert fire_ids(calm) == []
    assert backstop == set()
    # New episode: the pair may be written once more.
    assert fire_ids(burning) == [1]


# --- §4.4 ownership ------------------------------------------------------------------------------


def test_fire_intent_does_not_claim_ownership_with_flag() -> None:
    fire = _fire(reflex_intents(_state([_pawn(1, {})]), fire_thaw=True))
    assert fire and all(item.claim_ownership is False for item in fire)


@pytest.mark.parametrize(("fire_thaw", "expected"), [(True, None), (False, ActionResult.DEFERRED)])
def test_p8_intent_on_same_pawn_not_deferred(fire_thaw: bool, expected: ActionResult | None) -> None:
    state = _state([_pawn(1, {})])
    (fire,) = _fire(reflex_intents(state, fire_thaw=fire_thaw))
    arbiter = IntentArbiter()
    assert arbiter.decide(fire, state.game_tick) is None
    arbiter.mark_submitted(fire, state.game_tick)
    needle = intent(
        source="needle",
        priority=Priority.P8_STRATEGIC,
        kind="set_work_priority",
        semantic="set_work_priority",
        args={"body": {"id": 1, "work": "Mining", "priority": 2}},
        created_game_tick=state.game_tick + 10,
        target_pawn_ids=[1],
        idempotency_key="needle:1:Mining",
    )
    assert arbiter.decide(needle, state.game_tick + 10) is expected
    assert arbiter.owner_of(1) is (None if fire_thaw else "reflexes")


# --- intent shape --------------------------------------------------------------------------------


def test_intent_shape_unchanged_except_ownership() -> None:
    state = _state([_pawn(7, {})])
    (off,) = _fire(reflex_intents(state))
    (on,) = _fire(reflex_intents(state, fire_thaw=True))
    for item in (off, on):
        assert item.source == "reflexes"
        assert item.priority == PRIORITY_RANK[Priority.P4_FIRE_STARVE_TEMP]
        assert item.kind == "set_work_priority"
        assert item.semantic == "set_work_priority"
        assert item.args == {"body": {"id": 7, "work": "Firefighter", "priority": 1}}
        assert item.target_pawn_ids == [7]
        assert item.idempotency_key == "firefight:7"
    ownership = 8
    assert _shape(off)[:ownership] + _shape(off)[ownership + 1 :] == (
        _shape(on)[:ownership] + _shape(on)[ownership + 1 :]
    )
    assert (off.claim_ownership, on.claim_ownership) == (True, False)


# --- detection and consumers ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("alerts", "fires", "expected"),
    [
        ([MEAL_ALERT], [], False),
        ([FIRE_ALERT], [], True),
        ([MEAL_ALERT, FIRE_ALERT], [], True),
        ([], [{"id": 9}], True),
        ([], [], False),
    ],
)
def test_detection_and_reflex_follow_label(
    alerts: list[dict[str, Any]], fires: list[dict[str, Any]], expected: bool
) -> None:
    state = _state([_pawn(1, {})], alerts=alerts, fires=fires)
    assert state.derived.fire_emergency is expected
    assert bool(_fire(reflex_intents(state, fire_thaw=True))) is expected


@pytest.mark.parametrize(("alerts", "fire"), [([MEAL_ALERT], False), ([FIRE_ALERT], True)])
def test_consumers_follow_the_flag(alerts: list[dict[str, Any]], fire: bool) -> None:
    state = _state([_pawn(1, {})], alerts=alerts)
    reading = fire_obligation_rule(MonitorContext(state))
    assert reading is not None
    assert (reading.severity is not None) is fire
    assert reading.value == {"fire": fire}
    assert ("fire" in critical_regime(state).split("|")) is fire
    decision = PlannerDecision(proposals=[SemanticProposal(tool="expand_shelter")])
    assert ("violates_safety_floor" in validate_decision(decision, state)) is fire


def test_saved_alert_samples_raise_no_fire_intent() -> None:
    globs = (
        "artifacts/rimapi_build_contract/*/work/PROBE_RESULTS.json",
        "artifacts/dialog_thaw_probe/*/READBACKS/*.json",
        "artifacts/outcome_fixes/*/LIVE_CHECKS.json",
    )
    samples = 0
    for pattern in globs:
        for path in sorted(ROOT.glob(pattern)):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            stack: list[object] = [payload]
            while stack:
                node = stack.pop()
                if isinstance(node, list) and node and all(
                    isinstance(r, dict) and "label" in r and "explanation" in r for r in node
                ):
                    samples += 1
                    state = _state([_pawn(1, {}), _pawn(2, {"Firefighter": 3})], alerts=node)
                    assert _fire(reflex_intents(state, fire_thaw=True)) == [], path
                elif isinstance(node, dict):
                    stack.extend(node.values())
                elif isinstance(node, list):
                    stack.extend(node)
    assert samples >= 1
