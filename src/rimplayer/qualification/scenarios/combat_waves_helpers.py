"""Helpers for combat-waves scenario (detection, draft keys, calm check)."""

from __future__ import annotations

from typing import Any

from rimplayer.combat import CombatDirector
from rimplayer.models import CombatPhase
from rimplayer.state import ColonyState, pawn_draft_flag

_CALM_PHASES = {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}


def threat_detected(state: ColonyState) -> bool:
    """Manhunter-aware: enemies_count may stay 0; alerts / wounds still count."""
    derived = state.derived
    return bool(
        derived.hostile_presence
        or derived.hostile_count > 0
        or derived.under_attack
        or derived.threat_alerts > 0
        or derived.fresh_wounds > 0
    )


def drafted_colonist_ids(state: ColonyState) -> list[int]:
    return [
        int(p.get("id") or 0)
        for p in (state.pawns or [])
        if isinstance(p, dict) and pawn_draft_flag(p) is True and int(p.get("id") or 0) > 0
    ]


def draft_on_keys_for_wave(combat: CombatDirector, state: ColonyState) -> list[str]:
    """Expected production draft-on idempotency keys for the current combat wave."""
    wave = int(combat.wave or 0)
    if wave <= 0:
        return []
    keys: list[str] = []
    for pawn in state.living():
        pawn_id = int(pawn.get("id") or 0)
        if not pawn_id:
            continue
        if combat.is_drafted(pawn) or pawn_draft_flag(pawn) is True:
            keys.append(f"draft:{pawn_id}:on:w{wave}")
    return sorted(set(keys))


def active_hostiles_present(state: ColonyState) -> bool:
    """Real hostiles for stand-down: enemies or fresh wounds, not lingering letters alone.

    Manhunter/raid alert letters often persist after clear-manhunters. Detection still uses
    ``threat_detected`` (alerts count); calm ignores letters once animals/wounds are gone.
    """
    derived = state.derived
    return bool(
        derived.hostile_count > 0 or derived.under_attack or derived.fresh_wounds > 0
    )


def colony_is_calm(state: ColonyState, combat: CombatDirector) -> bool:
    """Production stand-down complete: no active hostiles, calm phase, nobody drafted."""
    drafted = drafted_colonist_ids(state)
    # Prefer CombatDirector overlay when live GET omits is_drafted.
    overlay_drafted = [
        pid for pid, flag in combat.drafted_flags().items() if flag and pid > 0
    ]
    # After clear-manhunters the director latches sticky letters/pre-clear wounds; those
    # must not keep WAITING_FOR_RECOVERY open. Live map enemies still block calm.
    if combat.sticky_threat_suppressed():
        hostiles_block = state.derived.hostile_count > 0
    else:
        hostiles_block = active_hostiles_present(state)
    return (
        not hostiles_block
        and state.combat_phase in _CALM_PHASES
        and not drafted
        and not overlay_drafted
    )


def keys_disjoint(wave1: list[str], wave2: list[str]) -> bool:
    return bool(wave2) and set(wave1).isdisjoint(set(wave2))


def manhunter_animal_ids(raw_animals: Any) -> dict[str, list[Any]]:
    """Extract candidate ids from /map/animals rows flagged manhunter (if present)."""
    rows: list[dict[str, Any]] = []
    if isinstance(raw_animals, list):
        rows = [r for r in raw_animals if isinstance(r, dict)]
    elif isinstance(raw_animals, dict):
        nested = raw_animals.get("animals") or raw_animals.get("data") or []
        if isinstance(nested, list):
            rows = [r for r in nested if isinstance(r, dict)]
    thing_ids: list[str] = []
    pawn_ids: list[int] = []
    for row in rows:
        if row.get("manhunter") is not True and row.get("mental_state") not in {
            "Manhunter",
            "ManhunterPermanent",
            "MentalState_Manhunter",
        }:
            # Also accept dangerous manhunter-like flags when explicitly true.
            if row.get("is_manhunter") is not True:
                continue
        tid = row.get("thing_id") or row.get("ThingID") or row.get("id_string")
        if isinstance(tid, str) and tid:
            thing_ids.append(tid)
        pid = row.get("id") or row.get("pawn_id") or row.get("thing_id_number")
        try:
            if pid is not None and int(pid) > 0:
                pawn_ids.append(int(pid))
        except (TypeError, ValueError):
            pass
    return {"pawn_thing_ids": thing_ids, "pawn_ids": pawn_ids}


def production_draft_accepted(controller: dict[str, Any]) -> bool:
    return bool(
        controller.get("draft_from_production")
        or controller.get("production_response")
    )


def empty_wave_controller() -> dict[str, Any]:
    return {
        "hostile_observed": False,
        "observer_hostile": False,
        "alerts_threat": False,
        "combat_director_engaged": False,
        "action_intents": [],
        "executor_results": [],
        "executor_routes": [],
        "draft_from_production": False,
        "harness_drafted": False,
        "incident_trigger_via_executor": False,
        "forbidden_route_via_executor": False,
        "production_response": False,
        "combat_action_count": 0,
        "wave1_draft": False,
        "wave1_stand_down": False,
        "wave2_redraft": False,
        "wave2_stand_down": False,
        "draft_keys_wave1": [],
        "draft_keys_wave2": [],
        "keys_disjoint": False,
        "detect_ticks_wave1": None,
        "response_ticks_wave1": None,
        "recovery_ticks_wave1": None,
        "detect_ticks_wave2": None,
        "response_ticks_wave2": None,
        "recovery_ticks_wave2": None,
        "c11_breaker_split": True,
    }
