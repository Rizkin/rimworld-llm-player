"""Series 2 regression fixtures: drafted colonists starving beside food while a passive hive
keeps insectoids_count > 0. Reproduces ERROR_LOG C-1..C-6 and asserts the patched behaviour."""

from __future__ import annotations

from typing import Any

from rimplayer.arbiter import IntentArbiter
from rimplayer.combat import (
    MAX_DRAFT_WITHOUT_CONTACT_TICKS,
    STANDDOWN_COOLDOWN_TICKS,
    CombatDirector,
)
from rimplayer.intents import ActionIntent
from rimplayer.loop import collect_deterministic_intents
from rimplayer.map_analyst import MapAnalyst
from rimplayer.medical import medical_intents
from rimplayer.models import ActionResult, CombatPhase, Priority
from rimplayer.observer import hostiles_from_creatures, merge_pawn_rows
from rimplayer.reflexes import reflex_intents, stand_down_intents
from rimplayer.state import ColonyState, compute_derived

# Live 2026-09-21 series 2 attempt 1 (tile 112216, ~tick 211k): 2 insectoids somewhere on the
# map, nobody fighting, alerts screaming, ~40 unforbidden MealSurvivalPack stacks.
_CREATURES_PASSIVE_HIVE = {"enemies_count": 0, "insectoids_count": 2, "mechanoids_count": 0}
_CREATURES_RAID = {"enemies_count": 4, "insectoids_count": 0, "mechanoids_count": 0}
_ALERTS_DYING = [
    {"label": "Starvation", "priority": "High", "targets": [1, 2], "cells": []},
    {"label": "Exhaustion", "priority": "High", "targets": [1], "cells": []},
    {"label": "Medical treatment needed", "priority": "Medium", "targets": [3], "cells": []},
    {"label": "Colonist left unburied", "priority": "Medium", "targets": [], "cells": []},
]
_MEALS = [
    {"id": 900 + i, "def_name": "MealSurvivalPack", "categories": ["FoodMeals"], "is_forbidden": False}
    for i in range(12)
]


def _pawn(pawn_id: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"id": pawn_id, "name": f"P{pawn_id}", "position": {"x": 50, "z": 50}}
    row.update(extra)
    return row


def _state(
    *,
    tick: int,
    creatures: dict[str, int],
    alerts: list[dict[str, Any]],
    pawns: list[dict[str, Any]] | None = None,
) -> ColonyState:
    state = ColonyState(
        game_tick=tick,
        day=tick // 60000,
        map_id=0,
        pawns=pawns or [_pawn(1), _pawn(2), _pawn(3)],
        alerts=alerts,
        things=list(_MEALS),
        hostiles=hostiles_from_creatures(creatures),
        raw_fast={"/api/v1/map/creatures/summary": creatures},
    )
    state.derived = compute_derived(state)
    return state


def _body(item: ActionIntent) -> dict[str, Any]:
    body = item.args.get("body")
    return body if isinstance(body, dict) else {}


def test_c1_passive_insectoids_are_a_warning_not_hostile_presence() -> None:
    state = _state(tick=211_000, creatures=_CREATURES_PASSIVE_HIVE, alerts=_ALERTS_DYING)
    assert state.hostiles == []
    assert state.derived.hostile_presence is False
    assert state.derived.hostile_count == 0
    assert state.derived.insectoid_count == 2
    assert state.derived.under_attack is False
    assert state.derived.lethal_needs_pawns == 3
    assert state.derived.starving_colonists == 2
    raid = _state(tick=211_000, creatures=_CREATURES_RAID, alerts=[])
    assert raid.derived.hostile_presence is True
    assert raid.derived.hostile_count == 4


def test_c1_threat_alert_counts_as_hostile_evidence() -> None:
    state = _state(
        tick=10,
        creatures=_CREATURES_PASSIVE_HIVE,
        alerts=[{"label": "Manhunter pack", "priority": "Critical", "targets": []}],
    )
    assert state.derived.threat_alerts == 1
    assert state.derived.hostile_presence is True


def test_c2_director_never_drafts_for_passive_hive_and_undrafts_stale_pawns() -> None:
    combat = CombatDirector(MapAnalyst())
    # Pretend attempt 1 had already drafted everyone before the fix.
    for pid in (1, 2, 3):
        combat.note_draft(pid, True)
    state = _state(tick=211_000, creatures=_CREATURES_PASSIVE_HIVE, alerts=_ALERTS_DYING)
    intents = combat.plan(state)
    assert combat.phase is CombatPhase.NO_THREAT
    undrafts = [i for i in intents if i.kind == "set_draft"]
    assert {_body(i)["pawn_id"] for i in undrafts} == {1, 2, 3}
    assert all(_body(i)["is_drafted"] is False for i in undrafts)
    for item in undrafts:
        combat.note_draft_result(item, ActionResult.SUCCESS)
    assert combat.plan(state) == []


def test_c2_c3_draft_cap_stands_down_and_next_wave_uses_new_keys() -> None:
    combat = CombatDirector(MapAnalyst())
    tick = 100_000
    keys_wave1: set[str] = set()
    phases: list[CombatPhase] = []
    for _ in range(6):
        state = _state(tick=tick, creatures=_CREATURES_RAID, alerts=[])
        for item in combat.plan(state):
            if item.kind == "set_draft":
                keys_wave1.add(item.idempotency_key)
                combat.note_draft_result(item, ActionResult.SUCCESS)
        phases.append(combat.phase)
        tick += 100
    assert CombatPhase.ENGAGE in phases
    assert combat.wave == 1
    assert keys_wave1 == {"draft:1:on:w1", "draft:2:on:w1", "draft:3:on:w1"}
    # Enemies remain on the map but nobody is hit for an hour: stand down.
    tick += MAX_DRAFT_WITHOUT_CONTACT_TICKS
    state = _state(tick=tick, creatures=_CREATURES_RAID, alerts=[])
    intents = combat.plan(state)
    assert combat.phase is CombatPhase.THREAT_CLEAR
    assert combat.stand_downs == 1
    assert combat.last_threat_reason == "draft_cap"
    undraft_keys = {i.idempotency_key for i in intents if i.kind == "set_draft"}
    assert undraft_keys == {"draft:1:off:w1", "draft:2:off:w1", "draft:3:off:w1"}
    for item in intents:
        combat.note_draft_result(item, ActionResult.SUCCESS)
    # The same count-only signal cannot re-draft during the cooldown.
    for _ in range(4):
        tick += 200
        state = _state(tick=tick, creatures=_CREATURES_RAID, alerts=[])
        assert all(i.kind != "set_draft" or _body(i)["is_drafted"] is False for i in combat.plan(state))
    assert combat.phase in {CombatPhase.RECOVERY, CombatPhase.NO_THREAT}
    # After the cooldown a new wave starts with fresh idempotency keys.
    tick += STANDDOWN_COOLDOWN_TICKS
    keys_wave2: set[str] = set()
    for _ in range(4):
        state = _state(tick=tick, creatures=_CREATURES_RAID, alerts=[])
        for item in combat.plan(state):
            if item.kind == "set_draft" and _body(item)["is_drafted"]:
                keys_wave2.add(item.idempotency_key)
        tick += 100
    assert combat.wave == 2
    assert keys_wave2 == {"draft:1:on:w2", "draft:2:on:w2", "draft:3:on:w2"}
    assert keys_wave2.isdisjoint(keys_wave1)


def test_c2_fresh_wounds_override_cooldown_and_keep_fighters() -> None:
    combat = CombatDirector(MapAnalyst())
    combat._standdown_until = 10_000
    wounded = _pawn(1, colonist_medical_info={"hediffs": [{"def_name": "Bite", "age_ticks": 100, "bleed_rate": 0.2}]})
    state = _state(
        tick=5_000,
        creatures=_CREATURES_PASSIVE_HIVE,
        alerts=_ALERTS_DYING,
        pawns=[wounded, _pawn(2), _pawn(3)],
    )
    assert state.derived.under_attack is True
    assert combat.threat(state) == (True, "wounds")
    # Starving pawns are not excused while someone is actually being bitten.
    assert {int(p["id"]) for p in combat.fighters(state)} == {1, 2, 3}
    assert stand_down_intents(state, lambda _p: True) == []


class _FakeCache:
    dimensions = {"width": 250, "height": 250}
    tile: dict[str, object] | None = None
    fertility: object = None
    terrain: object = None
    defs: object = None


def test_c2_rally_cell_is_frozen_per_wave() -> None:
    analyst = MapAnalyst()
    combat = CombatDirector(analyst)
    tick = 1000
    cells: list[tuple[int, int]] = []
    for step in range(5):
        pawns = [_pawn(1, position={"x": 50 + step * 5, "z": 50}), _pawn(2, position={"x": 50 + step * 5, "z": 52})]
        state = _state(tick=tick, creatures=_CREATURES_RAID, alerts=[], pawns=pawns)
        analyst.analyze(state, _FakeCache())  # type: ignore[arg-type]
        for item in combat.plan(state):
            if item.kind == "goto":
                pos = _body(item)["target_position"]
                cells.append((int(pos["x"]), int(pos["z"])))
            combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100
    assert cells, "expected rally gotos in RALLY/ENGAGE"
    assert len(set(cells)) == 1
    assert combat._rally_cell is not None


def test_c4_c14_stand_down_frees_pawn_from_combat_ownership() -> None:
    arbiter = IntentArbiter()
    combat = CombatDirector(MapAnalyst())
    tick = 211_000
    for pid in (1, 2, 3):
        combat.note_draft(pid, True)
        arbiter.own(pid, "combat", 2, tick - 50)
    state = _state(tick=tick, creatures=_CREATURES_PASSIVE_HIVE, alerts=_ALERTS_DYING)
    intents = reflex_intents(state, combat.is_drafted)
    standdown = [i for i in intents if i.source == "reflexes" and i.kind == "set_draft"]
    assert {_body(i)["pawn_id"] for i in standdown} == {1, 2, 3}
    for item in standdown:
        assert item.priority == 1
        assert item.claim_ownership is False
        assert _body(item)["is_drafted"] is False
        # Combat (P2) may not defer a P1 emergency.
        assert arbiter.decide(item, tick) is None
        arbiter.mark_submitted(item, tick)
        combat.note_draft_result(item, ActionResult.SUCCESS)
    assert arbiter.snapshot() == {}
    # Now a P3 tend for the wounded pawn is no longer deferred.
    # Patient must carry bleed/downed/needs_tending — letter alone is not enough.
    wounded = _state(
        tick=tick,
        creatures=_CREATURES_PASSIVE_HIVE,
        alerts=_ALERTS_DYING,
        pawns=[_pawn(1), _pawn(2), _pawn(3, needs_tending=True)],
    )
    medical = medical_intents(wounded, combat.is_drafted)
    tend = [i for i in medical if i.kind == "medical_tend"]
    assert tend and _body(tend[0])["patient_pawn_id"] == 3
    assert arbiter.decide(tend[0], tick) is None


def test_c14_no_stand_down_for_undrafted_pawns_and_repost_is_tick_scoped() -> None:
    state = _state(tick=211_000, creatures=_CREATURES_PASSIVE_HIVE, alerts=_ALERTS_DYING)
    assert stand_down_intents(state, lambda _p: False) == []
    first = stand_down_intents(state, lambda _p: True)
    later = stand_down_intents(
        _state(tick=211_000 + 700, creatures=_CREATURES_PASSIVE_HIVE, alerts=_ALERTS_DYING), lambda _p: True
    )
    assert {i.idempotency_key for i in first}.isdisjoint({i.idempotency_key for i in later})


def test_c14_rescue_alert_releases_every_drafted_colonist() -> None:
    alerts = [{"label": "Colonist needs rescue", "priority": "Critical", "targets": [3], "cells": []}]
    pawns = [_pawn(1), _pawn(2), _pawn(3, downed=True)]
    state = _state(tick=5000, creatures=_CREATURES_PASSIVE_HIVE, alerts=alerts, pawns=pawns)
    intents = stand_down_intents(state, lambda p: int(p["id"]) in {1, 2})
    assert {_body(i)["pawn_id"] for i in intents} == {1, 2}


def test_c3_arbiter_idempotency_and_ownership_expire() -> None:
    arbiter = IntentArbiter(idempotency_ttl_ticks=1000, ownership_ttl_ticks=500)
    combat = CombatDirector(MapAnalyst())
    state = _state(tick=0, creatures=_CREATURES_RAID, alerts=[])
    for _ in range(3):
        combat.plan(state)
    draft = [i for i in combat.plan(state) if i.kind == "set_draft"][0]
    arbiter.mark_submitted(draft, 0)
    assert arbiter.decide(draft, 10) is ActionResult.ALREADY_SATISFIED
    assert arbiter.owner_of(_body(draft)["pawn_id"]) == "combat"
    assert arbiter.decide(draft, 600) is ActionResult.ALREADY_SATISFIED
    assert arbiter.owner_of(_body(draft)["pawn_id"]) is None
    assert arbiter.decide(draft, 1001) is None
    arbiter.mark_submitted(draft, 1001)
    assert arbiter.forget_prefix("draft:") == 1
    assert arbiter.decide(draft, 1002) is None


def test_c5_medical_uses_hediffs_alert_targets_and_undrafts_first() -> None:
    bleeding = _pawn(3, colonist_medical_info={"hediffs": [{"def_name": "Cut", "age_ticks": 9000, "bleed_rate": 0.4}]})
    doctor = _pawn(2, skills={"Medicine": {"level": 6}})
    state = _state(
        tick=20_000,
        creatures=_CREATURES_PASSIVE_HIVE,
        alerts=[{"label": "Medical treatment needed", "priority": "Medium", "targets": [3], "cells": []}],
        pawns=[_pawn(1), doctor, bleeding],
    )
    assert state.derived.hostile_presence is False
    intents = medical_intents(state, lambda p: int(p["id"]) in {2, 3})
    kinds = [(i.kind, _body(i).get("pawn_id") or _body(i).get("patient_pawn_id")) for i in intents]
    assert kinds[:2] == [("set_draft", 2), ("set_draft", 3)]
    tend = [i for i in intents if i.kind == "medical_tend"][0]
    assert _body(tend) == {"patient_pawn_id": 3, "doctor_pawn_id": 2}
    assert tend.target_pawn_ids == [3]
    assert all(i.priority == 3 for i in intents)
    assert all(i.claim_ownership is False for i in intents if i.kind == "set_draft")


def test_c5_medical_only_pauses_while_under_attack() -> None:
    fresh_bite = _pawn(3, colonist_medical_info={"hediffs": [{"def_name": "Bite", "age_ticks": 50, "bleed_rate": 0.4}]})
    state = _state(tick=20_000, creatures=_CREATURES_RAID, alerts=[], pawns=[_pawn(1), _pawn(2), fresh_bite])
    assert state.derived.under_attack is True
    assert medical_intents(state) == []
    old_cut = _pawn(3, colonist_medical_info={"hediffs": [{"def_name": "Cut", "age_ticks": 9000, "bleed_rate": 0.4}]})
    state = _state(tick=20_000, creatures=_CREATURES_RAID, alerts=[], pawns=[_pawn(1), _pawn(2), old_cut])
    assert state.derived.hostile_presence is True
    assert [i.kind for i in medical_intents(state)] == ["medical_tend"]


def test_c5_doctor_falls_back_to_any_able_pawn_when_skills_missing() -> None:
    bleeding = _pawn(3, bleeding=True)
    state = _state(tick=20_000, creatures=_CREATURES_PASSIVE_HIVE, alerts=[], pawns=[_pawn(1), _pawn(2), bleeding])
    tend = [i for i in medical_intents(state) if i.kind == "medical_tend"][0]
    assert _body(tend)["patient_pawn_id"] == 3
    assert _body(tend)["doctor_pawn_id"] in {1, 2}


def test_c6_fast_rows_keep_detailed_fields() -> None:
    detailed = [
        {
            "id": 1,
            "skills": {"Medicine": {"level": 5}},
            "position": {"x": 1, "z": 1},
            "colonist_medical_info": {"hediffs": []},
        },
        {"id": 2, "skills": {"Medicine": {"level": 1}}, "position": {"x": 2, "z": 2}},
    ]
    fast = [{"id": 1, "position": {"x": 9, "z": 9}, "current_job": "Goto"}, {"id": 4, "position": {"x": 0, "z": 0}}]
    merged = merge_pawn_rows(fast, detailed)
    assert merged[0]["position"] == {"x": 9, "z": 9}
    assert merged[0]["skills"]["Medicine"]["level"] == 5
    assert merged[0]["current_job"] == "Goto"
    assert merged[1] == {"id": 4, "position": {"x": 0, "z": 0}}
    assert merge_pawn_rows([], detailed) == detailed
    assert merge_pawn_rows(fast, []) == fast


def test_series2_cycle_emits_p1_stand_down_before_anything_else() -> None:
    combat = CombatDirector(MapAnalyst())
    for pid in (1, 2, 3):
        combat.note_draft(pid, True)
    state = _state(tick=211_000, creatures=_CREATURES_PASSIVE_HIVE, alerts=_ALERTS_DYING)
    intents = collect_deterministic_intents(state, combat, None, include_day0=False)
    ordered = sorted(intents, key=lambda i: (i.priority, i.created_game_tick))
    assert ordered[0].priority == 1
    assert ordered[0].kind == "set_draft" and _body(ordered[0])["is_drafted"] is False
    bands = {i.priority_band for i in intents}
    assert Priority.P1_LETHAL in bands
    assert not any(i.kind == "set_draft" and _body(i)["is_drafted"] for i in intents)
