"""ADR-V2_1-EQUIP-THAW-01 (SS-FIX-05): hunting-equip unforbids only provably forbiddable rows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from rimplayer.playbooks.crashlanded import forbiddable_unforbid_target, nearest_weapon_id
from rimplayer.production import _hunting_equip_intents
from rimplayer.state import ColonyState, compute_derived

ROOT = Path(__file__).resolve().parents[2]
CHUNK_PROBE = ROOT / "artifacts/dialog_thaw_probe/20260928_164121/work/WRITE_PROBE_FOLLOWUP_dialogprobe_W.json"


def _row(
    thing_id: object,
    def_name: str = "Gun_Revolver",
    forbidden: object = True,
    cats: list[str] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "thing_id": thing_id,
        "def_name": def_name,
        "categories": ["WeaponsRanged"] if cats is None else cats,
        "position": {"x": 10, "y": 0, "z": 10},
        "stack_count": 1,
    }
    if forbidden is not _MISSING:
        row["is_forbidden"] = forbidden
    return row


_MISSING = object()


def _state(things: list[dict[str, Any]], **extra: Any) -> ColonyState:
    state = ColonyState(
        game_tick=500,
        map_id=0,
        pawns=[
            {"id": 11, "position": {"x": 12, "z": 12}},
            {"id": 12, "position": {"x": 13, "z": 12}},
        ],
        things=things,
        alerts=[{"label": "Hunter lacks suitable weapon", "targets": [11]}],
        **extra,
    )
    state.derived = compute_derived(state)
    return state


def _unforbids(state: ColonyState) -> list[dict[str, Any]]:
    return [i.args["body"] for i in _hunting_equip_intents(state, 500) if i.kind == "set_forbidden"]


# --- predicate ------------------------------------------------------------------------------


def test_forbidden_weapon_row_included() -> None:
    assert forbiddable_unforbid_target(_row(101)) == 101
    assert forbiddable_unforbid_target({"id": 7, "is_forbidden": True, "categories": []}) == 7


@pytest.mark.parametrize("flag", [False, None, "true", 1, _MISSING])
def test_not_strictly_forbidden_excluded(flag: object) -> None:
    assert forbiddable_unforbid_target(_row(101, forbidden=flag)) is None


@pytest.mark.parametrize(
    "cats",
    [["Chunks"], ["StoneChunks"], ["Corpses"], ["CorpsesHumanlike"], ["WeaponsRanged", "Chunks"]],
)
def test_never_forbid_categories_excluded(cats: list[str]) -> None:
    assert forbiddable_unforbid_target(_row(101, cats=cats)) is None


@pytest.mark.parametrize("ident", ["101", 0, -3, 1.5, True, None])
def test_invalid_ids_excluded(ident: object) -> None:
    assert forbiddable_unforbid_target(_row(ident)) is None


def test_non_dict_and_bad_categories_excluded() -> None:
    assert forbiddable_unforbid_target(None) is None
    assert forbiddable_unforbid_target({"thing_id": 5, "is_forbidden": True, "categories": "Chunks"}) is None


# --- intent emission ------------------------------------------------------------------------


def test_emits_only_forbidden_false_max_three_deduped() -> None:
    things = [
        _row(1),
        _row(1),
        _row(2, "Gun_BoltActionRifle"),
        _row(3, "Bow_Short"),
        _row(4, "MeleeWeapon_Knife"),
        _row(5, "Gun_Revolver", forbidden=False),
        _row(6, "Gun_Revolver", cats=["Chunks"]),
        _row(7, "Gun_Revolver", cats=["Corpses"]),
    ]
    (body,) = _unforbids(_state(things))
    assert body == {"thing_ids": [1, 2, 3], "map_id": 0, "forbidden": False}


def test_no_intent_when_nothing_qualifies() -> None:
    things = [_row(5, forbidden=False), _row("9"), _row(8, cats=["Corpses"]), _row(10, forbidden="true")]
    assert _unforbids(_state(things)) == []


def test_stored_summary_rows_never_targets() -> None:
    stored = {"stored": {"weapons": [_row(77)]}, "weapons": [_row(78)]}
    assert _unforbids(_state([], resources=stored)) == []


def test_idempotency_key_stable_across_observations() -> None:
    things = [_row(1), _row(2)]
    keys = {
        i.idempotency_key
        for _ in range(5)
        for i in _hunting_equip_intents(_state(things), 500)
        if i.kind == "set_forbidden"
    }
    assert keys == {"food-weapon-unforbid:1,2"}


def test_intent_shape_unchanged() -> None:
    (item,) = [i for i in _hunting_equip_intents(_state([_row(1)]), 500) if i.kind == "set_forbidden"]
    assert item.source == "production"
    assert item.semantic == "set_forbidden"
    assert item.action_class.value == "IMMEDIATE"
    assert item.claim_ownership is False


def test_equip_intents_unchanged() -> None:
    things = [_row(1), _row(2, forbidden=False), _row(3, cats=["Chunks"])]
    state = _state(things)
    equips = [i for i in _hunting_equip_intents(state, 500) if i.kind == "equip"]
    expected = nearest_weapon_id(state, state.pawn(11) or {})
    assert expected == 2
    assert [(i.args["body"]["pawn_id"], i.args["body"]["target_thing_id"]) for i in equips] == [(11, 2)]
    assert equips[0].idempotency_key == "food-hunt-equip:11:2"


# --- offline replay ---------------------------------------------------------------------------


def test_replay_gate_b_production_targets_pass() -> None:
    for thing_id, def_name in ((46001, "Gun_BoltActionRifle"), (46002, "Gun_Revolver")):
        assert forbiddable_unforbid_target(_row(thing_id, def_name)) == thing_id


@pytest.mark.skipif(not CHUNK_PROBE.is_file(), reason="recorded probe not present")
def test_replay_phase_1c_chunk_target_fails() -> None:
    row = json.loads(CHUNK_PROBE.read_text(encoding="utf-8"))["probes"]["forbid"]["thing"]
    assert row["def_name"] == "ChunkMechanoidSlag"
    assert forbiddable_unforbid_target(row) is None
    assert forbiddable_unforbid_target({**row, "is_forbidden": True}) is None
