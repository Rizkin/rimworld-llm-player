"""ADR-V2_1-FOOD-THAW-01 (SS-FIX-04): food reflex work-priority guard, both modes, bounded."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from rimplayer.combat import CombatDirector
from rimplayer.intents import ActionIntent
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionResult, Priority
from rimplayer.observer import flatten_colonist_rows
from rimplayer.playbooks.crashlanded import FOOD_BACKSTOP_PREFIX, CrashlandedDay0
from rimplayer.production import (
    FOOD_BLOCKED_NO_FEASIBLE_SOURCE,
    food_candidate_feasibility,
    food_priority_works_for_pawn,
)
from rimplayer.reflexes import reflex_intents
from rimplayer.state import ColonyState, compute_derived
from rimplayer.work_policy import pawn_work_priority_map

ROOT = Path(__file__).resolve().parents[2]
REPLAY = ROOT / "artifacts/dialog_thaw_probe/20260928_164121/READBACKS/write_draft_full_readbacks.json"

FOOD_ALERTS = [{"label": "Low food"}, {"label": "Need meal source"}]


def _pawn(pawn_id: int, rows: dict[str, int] | None, **extra: Any) -> dict[str, Any]:
    pawn: dict[str, Any] = {"id": pawn_id, "position": {"x": pawn_id, "z": 1}, **extra}
    if rows is not None:
        pawn["work_info"] = {
            "work_priorities": [{"work_type": k, "priority": v} for k, v in rows.items() if v > 0]
        }
    return pawn


def _state(pawns: list[dict[str, Any]], *, alerts: list[dict[str, Any]] | None = None) -> ColonyState:
    state = ColonyState(
        game_tick=100,
        pawns=pawns,
        resources={"edible_nutrition": 0.0},
        buildings=[],
        alerts=list(FOOD_ALERTS if alerts is None else alerts),
    )
    state.derived = compute_derived(state)
    return state


def _food(intents: list[ActionIntent]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for item in intents:
        if item.kind == "set_work_priority" and item.idempotency_key.startswith(FOOD_BACKSTOP_PREFIX):
            body = item.args["body"]
            out.append((int(body["id"]), str(body["work"])))
    return out


# --- §4.1 guard table -----------------------------------------------------------------------


def test_simple_mode_present_rows_satisfied_absent_capable_enabled() -> None:
    # No stove -> Hunting then Growing. All present rows read 3 (simple-equivalent).
    state = _state([_pawn(1, {"Hunting": 3, "Growing": 3}), _pawn(2, {"Hunting": 3})])
    assert food_priority_works_for_pawn(state, state.pawns[0]) == []
    assert food_priority_works_for_pawn(state, state.pawns[1]) == ["Growing"]
    assert _food(reflex_intents(state)) == [(2, "Growing")]


def test_manual_mode_raises_rank_and_skips_reads_one() -> None:
    # Pawn 2's Mining=4 proves manual mode (a colonist row other than 3).
    state = _state([_pawn(1, {"Hunting": 3, "Growing": 2}), _pawn(2, {"Hunting": 1, "Mining": 4})])
    assert food_priority_works_for_pawn(state, state.pawns[0]) == ["Hunting"]
    # Hunting already 1 -> falls through to Growing (absent -> enable), test_29 semantics.
    assert food_priority_works_for_pawn(state, state.pawns[1]) == ["Growing"]


def test_manual_mode_all_food_works_at_one_emits_nothing() -> None:
    state = _state([_pawn(1, {"Hunting": 1, "Growing": 1})])
    assert food_priority_works_for_pawn(state, state.pawns[0]) == []


def test_mode_inference_ignores_rows_without_pawn_id() -> None:
    anonymous = _pawn(0, {"Hunting": 1})
    anonymous.pop("id")
    state = _state([_pawn(1, {"Hunting": 3, "Growing": 3}), anonymous])
    # Only the identified colonist counts: all 3 -> simple -> both rows satisfied.
    assert food_priority_works_for_pawn(state, state.pawns[0]) == []


def test_refused_and_blocked_keep_precedence() -> None:
    state = _state([_pawn(1, {})])
    assert food_priority_works_for_pawn(state, state.pawns[0]) == ["Hunting"]
    assert food_priority_works_for_pawn(state, state.pawns[0], refused_works={"Hunting"}) == ["Growing"]
    incapable = _pawn(1, {}, incapabilities=["Violence", "PlantWork"])
    assert food_priority_works_for_pawn(_state([incapable]), incapable) == []


def test_absent_incapable_rejected_once_then_refused() -> None:
    state = _state([_pawn(1, {"Hunting": 3})])
    day0 = CrashlandedDay0(MapAnalyst())
    emitted: list[tuple[int, str]] = []
    for _ in range(20):
        intents = reflex_intents(state, None, day0.unavailable | day0.food_backstop)
        for item in intents:
            if item.idempotency_key.startswith(FOOD_BACKSTOP_PREFIX):
                emitted.extend(_food([item]))
                day0.note_result(item, ActionResult.REJECTED, "Cannot set priority for disabled work type")
    assert emitted == [(1, "Growing")]


# --- §4.3 bounded emissions ------------------------------------------------------------------


def _converge(rows: dict[int, dict[str, int]], mode_marker: bool, observations: int) -> dict[tuple[int, str], int]:
    """Readback updated per mode after each write: simple 1 -> reads 3, manual 1 -> reads 1."""
    counts: dict[tuple[int, str], int] = {}
    if mode_marker:
        rows[99] = {"Mining": 4}
    for _ in range(observations):
        state = _state([_pawn(pid, dict(r)) for pid, r in rows.items()])
        for pid, work in _food(reflex_intents(state)):
            counts[(pid, work)] = counts.get((pid, work), 0) + 1
            rows.setdefault(pid, {})[work] = 1 if mode_marker else 3
    return counts


def test_no_reemit_loop_simple_mode_1000_observations() -> None:
    counts = _converge({1: {"Hunting": 3}, 2: {}}, mode_marker=False, observations=1000)
    assert counts and max(counts.values()) == 1


def test_no_reemit_loop_manual_mode_1000_observations() -> None:
    counts = _converge({1: {"Hunting": 3}, 2: {"Hunting": 2}}, mode_marker=True, observations=1000)
    assert counts and max(counts.values()) == 1


@pytest.mark.parametrize("manual", [False, True])
def test_bounded_emissions_with_frozen_readback(manual: bool) -> None:
    rows = {1: {"Hunting": 3}, 2: {}}
    day0 = CrashlandedDay0(MapAnalyst())
    counts: dict[tuple[int, str], int] = {}
    for _ in range(1000):
        pawns = [_pawn(pid, dict(r)) for pid, r in rows.items()]
        if manual:
            pawns.append(_pawn(99, {"Mining": 4}))
        state = _state(pawns)
        for item in reflex_intents(state, None, day0.unavailable | day0.food_backstop):
            for pair in _food([item]):
                counts[pair] = counts.get(pair, 0) + 1
                day0.note_result(item, ActionResult.SUCCESS)
    assert counts and max(counts.values()) == 1


@pytest.mark.parametrize(
    "result", [ActionResult.DEFERRED, ActionResult.DEFERRED_PAUSED_UNKNOWN, ActionResult.CIRCUIT_OPEN]
)
def test_undelivered_results_do_not_feed_backstop(result: ActionResult) -> None:
    state = _state([_pawn(1, {})])
    day0 = CrashlandedDay0(MapAnalyst())
    (item,) = [i for i in reflex_intents(state) if i.idempotency_key.startswith(FOOD_BACKSTOP_PREFIX)]
    day0.note_result(item, result)
    assert day0.food_backstop == set()


def test_backstop_passed_by_loop_and_cleared_when_pressure_ends() -> None:
    analyst = MapAnalyst()
    combat = CombatDirector(analyst)
    day0 = CrashlandedDay0(analyst)
    pressured = _state([_pawn(1, {})])
    first = _food(collect_deterministic_intents(pressured, combat, day0, include_day0=False))
    assert first == [(1, "Hunting")]
    day0.note_result(
        next(
            i
            for i in reflex_intents(pressured)
            if i.idempotency_key == f"{FOOD_BACKSTOP_PREFIX}1:Hunting"
        ),
        ActionResult.SUCCESS,
    )
    second = _food(collect_deterministic_intents(pressured, combat, day0, include_day0=False))
    assert (1, "Hunting") not in second
    calm = ColonyState(
        game_tick=200,
        pawns=[_pawn(1, {})],
        resources={"edible_nutrition": 500.0},
        things=[{"thing_id": 5, "def_name": "MealSimple", "categories": ["FoodMeals"], "stack_count": 50}],
        alerts=[],
    )
    calm.derived = compute_derived(calm)
    collect_deterministic_intents(calm, combat, day0, include_day0=False)
    assert day0.food_backstop == set()
    third = _food(collect_deterministic_intents(pressured, combat, day0, include_day0=False))
    assert (1, "Hunting") in third


# --- §4.4 feasibility preserved --------------------------------------------------------------


def _legacy_blocked(state: ColonyState) -> bool:
    """Pre-fix predicate: some chain work not blocked and not reading exactly 1."""

    def rows(pawn: dict[str, Any]) -> dict[str, int]:
        return pawn_work_priority_map(pawn) or {}

    from rimplayer.production import (
        cooking_infrastructure_available,
        growing_labour_available,
        hunting_labour_available,
    )
    from rimplayer.work_policy import work_type_blocked

    def works(pawn: dict[str, Any]) -> list[str]:
        def ok(work: str) -> bool:
            return not work_type_blocked(pawn, work) and rows(pawn).get(work.lower()) != 1

        if cooking_infrastructure_available(state):
            chosen = [w for w in ("Cooking", "Hauling") if ok(w)]
            if chosen:
                return chosen
        if hunting_labour_available(state, pawn) and ok("Hunting"):
            return ["Hunting"]
        if growing_labour_available(state) and ok("Growing"):
            return ["Growing"]
        return []

    return not any(works(p) for p in state.living())


@pytest.mark.parametrize(
    "pawns",
    [
        [_pawn(1, {"Hunting": 3, "Growing": 3})],
        [_pawn(1, {"Hunting": 3, "Growing": 2}), _pawn(2, {"Mining": 4})],
        [_pawn(1, {})],
        [_pawn(1, {}, incapabilities=["Violence", "PlantWork"])],
    ],
    ids=["simple", "manual", "absent", "no-capable-labour"],
)
def test_feasibility_identical_to_pre_fix(pawns: list[dict[str, Any]]) -> None:
    state = _state(pawns, alerts=[*FOOD_ALERTS, {"label": "Hunter lacks suitable weapon"}])
    result = food_candidate_feasibility(state)
    legacy = _legacy_blocked(state) and not result["ordered"]
    assert result["blocked"] is legacy
    assert result["blocker"] == (FOOD_BLOCKED_NO_FEASIBLE_SOURCE if legacy else None)


def test_satisfied_work_is_not_infeasible() -> None:
    state = _state([_pawn(1, {"Hunting": 1, "Growing": 1})], alerts=[*FOOD_ALERTS])
    assert food_priority_works_for_pawn(state, state.pawns[0]) == []
    assert food_candidate_feasibility(state)["blocked"] is False


# --- intent shape ------------------------------------------------------------------------


def test_intent_shape_preserved() -> None:
    state = _state([_pawn(7, {})])
    (item,) = [i for i in reflex_intents(state) if i.idempotency_key.startswith(FOOD_BACKSTOP_PREFIX)]
    assert item.source == "reflexes"
    assert item.priority_band == Priority.P4_FIRE_STARVE_TEMP
    assert item.kind == item.semantic == "set_work_priority"
    assert item.args == {"body": {"id": 7, "work": "Hunting", "priority": 1}}
    assert item.idempotency_key == "foodcrit:7:Hunting"
    assert item.claim_ownership is False


# --- offline replay over the recorded Gate B base-save readback ------------------------------


@pytest.mark.skipif(not REPLAY.is_file(), reason="recorded readback not present")
def test_replay_base_save_no_food_write_onto_present_rows() -> None:
    before = json.loads(REPLAY.read_text(encoding="utf-8"))["before"]
    pawns = flatten_colonist_rows(before["/api/v1/colonists/detailed"])
    assert len(pawns) >= 2
    for pawn in pawns:
        assert pawn_work_priority_map(pawn), "replay pawn has no work rows"
    state = _state(pawns)
    present = {int(p["id"]): set(pawn_work_priority_map(p) or {}) for p in pawns}
    writes = _food(reflex_intents(state))
    assert all(work.lower() not in present[pid] for pid, work in writes)
    assert not any(work == "Hunting" for _, work in writes)
