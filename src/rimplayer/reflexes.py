from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rimplayer.alert_kinds import AlertKind
from rimplayer.alerts import lethal_needs_targets
from rimplayer.intents import ActionIntent, intent
from rimplayer.models import Priority
from rimplayer.playbooks.crashlanded import FOOD_BACKSTOP_PREFIX
from rimplayer.production import food_pressure_active, food_priority_works_for_pawn
from rimplayer.state import ColonyState
from rimplayer.temperature_safety import temperature_safety_intents
from rimplayer.work_policy import (
    infer_work_priority_mode,
    work_priority_already_effective,
    work_priority_readback,
    work_type_blocked,
)

DraftedFn = Callable[[dict[str, Any]], bool]

# A stand-down is re-posted at most once per this many ticks per pawn while the alert persists.
STANDDOWN_REPOST_TICKS = 600


def stand_down_intents(state: ColonyState, is_drafted: DraftedFn) -> list[ActionIntent]:
    """P1: a drafted pawn that is starving, exhausted, untreated or downed leaves combat.

    Same alert, different priority by context: Starvation is P4 work-priority business until the
    starving pawn is drafted and nobody is actually hitting us; then it is a lethal emergency.
    The intent frees the pawn from combat ownership (claim_ownership=False) so food, rest and
    medical intents can reach it. While under attack (fresh wounds) nobody stands down.
    """
    intents: list[ActionIntent] = []
    if state.derived.under_attack:
        return intents
    needs = lethal_needs_targets(state)
    if not needs:
        return intents
    tick = state.game_tick
    living = state.living()
    rescue_needed = any(
        AlertKind.RESCUE_REQUIRED.value in kinds or AlertKind.COLONIST_DOWNED.value in kinds
        for kinds in needs.values()
    )
    to_undraft: dict[int, str] = {}
    for pawn_id, kinds in needs.items():
        pawn = state.pawn(pawn_id)
        if pawn is None or not is_drafted(pawn):
            continue
        to_undraft[pawn_id] = kinds[0]
    if rescue_needed:
        # Someone is down; every drafted colonist not under fire is released so one can rescue.
        for pawn in living:
            pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
            if pawn_id and pawn_id not in to_undraft and is_drafted(pawn):
                to_undraft[pawn_id] = AlertKind.COLONIST_DOWNED.value
    for pawn_id, kind in to_undraft.items():
        intents.append(
            intent(
                source="reflexes",
                priority=Priority.P1_LETHAL,
                kind="set_draft",
                semantic="set_draft",
                args={"body": {"pawn_id": pawn_id, "is_drafted": False}},
                created_game_tick=tick,
                target_pawn_ids=[pawn_id],
                idempotency_key=f"standdown:{pawn_id}:{kind}:{tick // STANDDOWN_REPOST_TICKS}",
                claim_ownership=False,
            )
        )
    return intents


def _work_blocked(pawn: dict[str, Any], work: str) -> bool:
    """Never emit set_work_priority for disabled / incapable work types (CTRL-001)."""
    return work_type_blocked(pawn, work)


def reflex_intents(
    state: ColonyState,
    is_drafted: DraftedFn | None = None,
    blocked: set[str] | None = None,
    *,
    fire_thaw: bool = False,
) -> list[ActionIntent]:
    intents: list[ActionIntent] = []
    tick = state.game_tick
    refused = blocked or set()
    if is_drafted is not None:
        intents.extend(stand_down_intents(state, is_drafted))
    if state.derived.fire_emergency:
        fire_mode = infer_work_priority_mode(state.living()) if fire_thaw else None
        for pawn in state.living():
            pawn_id = int(pawn.get("id") or pawn.get("pawn_id") or 0)
            if not pawn_id or _work_blocked(pawn, "Firefighter") or f"work:{pawn_id}:Firefighter" in refused:
                continue
            key = f"firefight:{pawn_id}"
            if fire_mode is not None:
                # ADR-V2_1-FIRE-DOMAIN-01 §4.3 back-stop, then the §4.2 mode-aware readback guard.
                if key in refused:
                    continue
                current = work_priority_readback(pawn, "Firefighter")
                if current is not None and work_priority_already_effective(current, 1, fire_mode):
                    continue
            intents.append(
                intent(
                    source="reflexes",
                    priority=Priority.P4_FIRE_STARVE_TEMP,
                    kind="set_work_priority",
                    semantic="set_work_priority",
                    args={"body": {"id": pawn_id, "work": "Firefighter", "priority": 1}},
                    created_game_tick=tick,
                    target_pawn_ids=[pawn_id],
                    idempotency_key=key,
                    # §4.4: a standing work setting must not defer weaker intents on the pawn.
                    claim_ownership=fire_mode is None,
                )
            )
    if state.derived.temperature_emergency:
        for item in temperature_safety_intents(state):
            if item.kind == "set_work_priority":
                body = (item.args or {}).get("body") if isinstance(item.args, dict) else {}
                work = str((body or {}).get("work") or "")
                pawn_id = int((body or {}).get("id") or 0)
                if pawn_id and work and f"work:{pawn_id}:{work}" in refused:
                    continue
            intents.append(item)
    # Match production food_pressure_active: CRITICAL/LOW or Low-food alert while
    # derived band stays STABLE (resource nutrition can disagree with stored stacks).
    # Candidate filter: cook(+haul) → hunt → grow; skip paths that cannot produce food.
    if food_pressure_active(state):
        for pawn in state.living():
            pawn_id = int(pawn.get("id") or 0)
            if not pawn_id:
                continue
            prefix = f"work:{pawn_id}:"
            refused_works = {key[len(prefix) :] for key in refused if key.startswith(prefix)}
            # ADR-V2_1-FOOD-THAW-01 §4.3 back-stop: one food write per pair per episode.
            backstop = f"{FOOD_BACKSTOP_PREFIX}{pawn_id}:"
            refused_works |= {key[len(backstop) :] for key in refused if key.startswith(backstop)}
            for work in food_priority_works_for_pawn(state, pawn, refused_works=refused_works):
                intents.append(
                    intent(
                        source="reflexes",
                        priority=Priority.P4_FIRE_STARVE_TEMP,
                        kind="set_work_priority",
                        semantic="set_work_priority",
                        args={"body": {"id": pawn_id, "work": work, "priority": 1}},
                        created_game_tick=tick,
                        target_pawn_ids=[pawn_id],
                        idempotency_key=f"{FOOD_BACKSTOP_PREFIX}{pawn_id}:{work}",
                        claim_ownership=False,
                    )
                )
    return intents
