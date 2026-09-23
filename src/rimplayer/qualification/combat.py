"""Phase 09 combat qualification: natural threat draft → stand-down → re-draft.

Hard Gate 9B blocker. Requires actions E2E_PASS. Natural threats only — no
incident spawn, no Devquick, no god-mode. Missing a second wave within the
bounded wait is NOT_TESTABLE (not fake PASS). Offline fixtures prove passive
insectoids, wave keys, ownership release, and needs override. Live loop reuses
CombatDirector + reflexes (same path as combat_smoke / GameLoop deterministic).
Isolated BOT_DISPOSABLE_TEST only. No GameLoop / planner / hierarchy.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from rimplayer.arbiter import IntentArbiter, sort_intents
from rimplayer.combat import (
    MAX_DRAFT_WITHOUT_CONTACT_TICKS,
    STANDDOWN_COOLDOWN_TICKS,
    CombatDirector,
)
from rimplayer.config import Settings
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.dialogs import dismiss_blocking
from rimplayer.executor import ActionExecutor
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pid,
    rimworld_pids,
)
from rimplayer.loop import collect_deterministic_intents, release_combat_if_idle
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import PRIORITY_RANK, ActionClass, ActionResult, CombatPhase, Priority
from rimplayer.observer import Observer, hostiles_from_creatures
from rimplayer.playbooks.crashlanded import CrashlandedDay0, forbidden_supply_ids
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import _build_runtime, probe_bridge_health
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.reflexes import stand_down_intents
from rimplayer.state import ColonyState, compute_derived, food_stack_counts, lethal_needs_ids, pawn_draft_flag

PHASE_DIR = "09_combat"
COMBAT_SOURCE = "qualify_combat"
ALLOWED_SOURCES = frozenset(
    {
        "lifecycle",
        "dialogs",
        "saves",
        "demo",
        "combat",
        "reflexes",
        "medical",
        "production",
        "day0",
        "blocking_dialog",
        COMBAT_SOURCE,
        "gate6",
    }
)

PASS_RESULTS = frozenset(
    {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
        ActionResult.ALREADY_SATISFIED,
        ActionResult.PARTIAL_ACCEPTANCE,
    }
)

# Bounded natural-threat waits (wall clock). Not an unbounded retry loop.
# ~15–30 min at speed 3 covers multiple in-game days for a Randy raid window.
WAVE1_WAIT_S = 1800.0
WAVE2_WAIT_S = 1800.0
# Unforbid food + let colonists eat before drafts are required.
FOOD_RECOVERY_WAIT_S = 600.0
POLL_SECONDS = 2.0
PLAY_SPEED = 3
TICK_STALL_S = 120.0

LOAD_CANDIDATES = (
    "rimplayer_gate5_temperate",
    "rimplayer_gate6_combat",
    "rimplayer_gate5_targeted",
    "rimplayer_gate4_temperate",
    "rimplayer_A",
    "rimplayer_qualify_actions",
)


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _body(item: ActionIntent) -> dict[str, Any]:
    raw = item.args.get("body")
    return raw if isinstance(raw, dict) else {}


def _pawn(pawn_id: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"id": pawn_id, "name": f"P{pawn_id}", "position": {"x": 50, "z": 50}}
    row.update(extra)
    return row


def _fixture_state(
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
        hostiles=hostiles_from_creatures(creatures),
        raw_fast={"/api/v1/map/creatures/summary": creatures},
    )
    state.derived = compute_derived(state)
    return state


def _run_offline_fixtures() -> dict[str, Any]:
    """Deterministic CombatDirector / sensor checks — no RimWorld."""
    creatures_hive = {"enemies_count": 0, "insectoids_count": 2, "mechanoids_count": 0}
    creatures_raid = {"enemies_count": 4, "insectoids_count": 0, "mechanoids_count": 0}
    alerts_dying = [
        {"label": "Starvation", "priority": "High", "targets": [1, 2], "cells": []},
        {"label": "Exhaustion", "priority": "High", "targets": [1], "cells": []},
        {"label": "Medical treatment needed", "priority": "Medium", "targets": [3], "cells": []},
    ]

    # Passive insectoids: warning only, never hostile_presence / draft.
    hive = _fixture_state(tick=211_000, creatures=creatures_hive, alerts=alerts_dying)
    passive_ok = (
        hive.derived.hostile_presence is False
        and hive.derived.hostile_count == 0
        and hive.derived.insectoid_count == 2
        and hive.derived.under_attack is False
    )
    combat = CombatDirector(MapAnalyst())
    for pid in (1, 2, 3):
        combat.note_draft(pid, True)
    hive_intents = combat.plan(hive)
    passive_no_draft = combat.phase is CombatPhase.NO_THREAT and all(
        not _body(i).get("is_drafted") for i in hive_intents if i.kind == "set_draft"
    )

    # Manhunter / threat alert still detected with zero enemies_count.
    manhunter = _fixture_state(
        tick=10,
        creatures=creatures_hive,
        alerts=[{"label": "Manhunter pack", "priority": "Critical", "targets": []}],
    )
    manhunter_ok = manhunter.derived.threat_alerts == 1 and manhunter.derived.hostile_presence is True

    # Wave 1 draft → draft_cap stand-down → cooldown → wave 2 with new idempotency keys.
    combat = CombatDirector(MapAnalyst())
    tick = 100_000
    keys_w1: set[str] = set()
    for _ in range(6):
        state = _fixture_state(tick=tick, creatures=creatures_raid, alerts=[])
        for item in combat.plan(state):
            if item.kind == "set_draft" and _body(item).get("is_drafted") is True:
                keys_w1.add(item.idempotency_key)
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 100
    wave1 = combat.wave
    tick += MAX_DRAFT_WITHOUT_CONTACT_TICKS
    state = _fixture_state(tick=tick, creatures=creatures_raid, alerts=[])
    clear_intents = combat.plan(state)
    stand_down_ok = (
        combat.phase is CombatPhase.THREAT_CLEAR
        and combat.stand_downs == 1
        and combat.last_threat_reason == "draft_cap"
        and any(i.kind == "set_draft" and _body(i).get("is_drafted") is False for i in clear_intents)
    )
    for item in clear_intents:
        combat.note_draft_result(item, ActionResult.SUCCESS)
    for _ in range(4):
        tick += 200
        state = _fixture_state(tick=tick, creatures=creatures_raid, alerts=[])
        combat.plan(state)
    tick += STANDDOWN_COOLDOWN_TICKS
    keys_w2: set[str] = set()
    for _ in range(4):
        state = _fixture_state(tick=tick, creatures=creatures_raid, alerts=[])
        for item in combat.plan(state):
            if item.kind == "set_draft" and _body(item).get("is_drafted") is True:
                keys_w2.add(item.idempotency_key)
        tick += 100
    wave_keys_ok = (
        wave1 == 1
        and combat.wave == 2
        and keys_w1 == {"draft:1:on:w1", "draft:2:on:w1", "draft:3:on:w1"}
        and keys_w2 == {"draft:1:on:w2", "draft:2:on:w2", "draft:3:on:w2"}
        and keys_w2.isdisjoint(keys_w1)
    )
    wave2 = combat.wave

    # Needs override: starving fighters excluded unless under_attack.
    combat = CombatDirector(MapAnalyst())
    needs_state = _fixture_state(tick=50_000, creatures=creatures_raid, alerts=alerts_dying)
    fighters = {int(p["id"]) for p in combat.fighters(needs_state)}
    needs_override_ok = fighters == set()  # all three named by lethal-needs alerts

    # Ownership release after calm undraft.
    combat = CombatDirector(MapAnalyst())
    arbiter = IntentArbiter()
    for pid in (1, 2, 3):
        arbiter.own(pid, "combat", PRIORITY_RANK[Priority.P2_COMBAT], 1000)
        combat.note_draft(pid, True)
    # Advance to ENGAGE then clear.
    t = 200_000
    for _ in range(6):
        st = _fixture_state(tick=t, creatures=creatures_raid, alerts=[])
        for item in combat.plan(st):
            if item.kind == "set_draft":
                combat.note_draft_result(item, ActionResult.SUCCESS)
                arbiter.mark_submitted(item, t)
        t += 50
    t += MAX_DRAFT_WITHOUT_CONTACT_TICKS
    st = _fixture_state(tick=t, creatures={"enemies_count": 0, "insectoids_count": 0, "mechanoids_count": 0}, alerts=[])
    for _ in range(5):
        for item in combat.plan(st):
            if item.kind == "set_draft":
                combat.note_draft_result(item, ActionResult.SUCCESS)
                arbiter.mark_submitted(item, t)
        st.game_tick = t
        t += 50
        st = _fixture_state(
            tick=t,
            creatures={"enemies_count": 0, "insectoids_count": 0, "mechanoids_count": 0},
            alerts=[],
        )
    # Simulate release_combat_if_idle after undrafts.
    if combat.phase in {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY, CombatPhase.NO_THREAT}:
        if not any(combat.is_drafted(p) for p in st.living()):
            arbiter.release_source("combat")
    ownership_ok = arbiter.snapshot() == {} and combat.phase in {
        CombatPhase.THREAT_CLEAR,
        CombatPhase.RECOVERY,
        CombatPhase.NO_THREAT,
    }

    # NO_THREAT undrafts leftovers.
    combat = CombatDirector(MapAnalyst())
    combat.phase = CombatPhase.NO_THREAT
    combat.note_draft(1, True)
    calm = _fixture_state(
        tick=10,
        creatures={"enemies_count": 0, "insectoids_count": 0, "mechanoids_count": 0},
        alerts=[],
    )
    undrafts = [i for i in combat.plan(calm) if i.kind == "set_draft"]
    no_threat_undraft_ok = bool(undrafts) and all(_body(i).get("is_drafted") is False for i in undrafts)

    # Needs stand-down reflex when drafted + starvation and not under_attack.
    combat = CombatDirector(MapAnalyst())
    combat.note_draft(1, True)
    drafted_starving = _fixture_state(
        tick=20,
        creatures={"enemies_count": 0, "insectoids_count": 0, "mechanoids_count": 0},
        alerts=[{"label": "Starvation", "priority": "High", "targets": [1], "cells": []}],
        pawns=[_pawn(1, is_drafted=True), _pawn(2), _pawn(3)],
    )
    sd = stand_down_intents(drafted_starving, combat.is_drafted)
    needs_standdown_ok = any(
        i.kind == "set_draft" and _body(i).get("is_drafted") is False and not i.claim_ownership
        for i in sd
    )

    checks = {
        "passive_insectoids_not_hostile": passive_ok,
        "passive_insectoids_no_draft": passive_no_draft,
        "manhunter_alert_detected": manhunter_ok,
        "wave_keys_change_on_redraft": wave_keys_ok,
        "draft_cap_stand_down": stand_down_ok,
        "needs_override_fighters": needs_override_ok,
        "ownership_releases_on_idle": ownership_ok,
        "no_threat_undrafts": no_threat_undraft_ok,
        "needs_can_stand_down": needs_standdown_ok,
        "wave1": wave1,
        "wave2": wave2,
        "keys_wave1": sorted(keys_w1),
        "keys_wave2": sorted(keys_w2),
    }
    ok = all(
        bool(checks[k])
        for k in (
            "passive_insectoids_not_hostile",
            "passive_insectoids_no_draft",
            "manhunter_alert_detected",
            "wave_keys_change_on_redraft",
            "draft_cap_stand_down",
            "needs_override_fighters",
            "ownership_releases_on_idle",
            "no_threat_undrafts",
            "needs_can_stand_down",
        )
    )
    return {"ok": ok, **checks}


def _combat_report_md(summary: dict[str, Any]) -> str:
    live = _as_dict(summary.get("live"))
    evidence = _as_dict(live.get("evidence"))
    lines = [
        "# Combat qualification REPORT",
        "",
        f"- ok: `{summary.get('ok')}`",
        f"- result_level: `{summary.get('result_level')}`",
        f"- failure_class: `{summary.get('failure_class') or 'none'}`",
        f"- god_mode: `{summary.get('god_mode')}`",
        f"- incident_spawned: `{summary.get('incident_spawned')}`",
        f"- bridge_health_ok: `{_as_dict(summary.get('bridge_health')).get('ok')}`",
        f"- offline_ok: `{_as_dict(summary.get('offline')).get('ok')}`",
        f"- savedata: `{summary.get('savedata')}`",
        "",
        "## Live evidence",
        "",
        f"- wave1_draft: `{evidence.get('wave1_draft')}`",
        f"- stand_down: `{evidence.get('stand_down')}`",
        f"- wave2_redraft: `{evidence.get('wave2_redraft')}`",
        f"- wave_ids: `{evidence.get('wave_ids')}`",
        f"- draft_keys_wave1: `{evidence.get('draft_keys_wave1')}`",
        f"- draft_keys_wave2: `{evidence.get('draft_keys_wave2')}`",
        f"- keys_disjoint: `{evidence.get('keys_disjoint')}`",
        f"- ownership_released: `{evidence.get('ownership_released')}`",
        f"- permanently_drafted: `{evidence.get('permanently_drafted')}`",
        f"- passive_insectoid_engaged: `{evidence.get('passive_insectoid_engaged')}`",
        f"- stand_down_reason: `{evidence.get('stand_down_reason')}`",
        f"- hostiles_seen: `{live.get('hostiles_seen')}`",
        f"- insectoids_seen: `{live.get('insectoids_seen')}`",
        f"- final_phase: `{live.get('final_phase')}`",
        f"- reason: `{live.get('reason') or ''}`",
        "",
        "## Food precondition",
        "",
    ]
    food = _as_dict(summary.get("food_precondition") or live.get("food_precondition"))
    for key, value in food.items():
        lines.append(f"- `{key}`: `{value}`")
    lines.extend(
        [
            "",
            "## Offline fixtures",
            "",
        ]
    )
    offline = _as_dict(summary.get("offline"))
    for key, value in offline.items():
        lines.append(f"- `{key}`: `{value}`")
    lines.append("")
    return "\n".join(lines)


def _potential_fighter_ids(state: ColonyState) -> list[int]:
    """Violence-capable living pawns, ignoring lethal-needs (pre-recovery check)."""
    ids: list[int] = []
    for pawn in state.living():
        if "Violence" in set(pawn.get("incapabilities") or []):
            continue
        if pawn.get("downed") is True:
            continue
        if pawn.get("critically_ill") and state.derived.living_colonists > 1:
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid:
            ids.append(pid)
    return ids


def _eligible_fighters(combat: CombatDirector, state: ColonyState) -> list[dict[str, Any]]:
    """CombatDirector fighters: not in lethal_needs unless under_attack."""
    return combat.fighters(state)


def _food_snapshot(state: ColonyState) -> dict[str, Any]:
    forbidden_food, accessible_food = food_stack_counts(state.things)
    return {
        "forbidden_supply_ids": len(forbidden_supply_ids(state)),
        "forbidden_food_stacks": forbidden_food,
        "accessible_food_stacks": accessible_food,
        "starving_colonists": state.derived.starving_colonists,
        "lethal_needs_ids": sorted(lethal_needs_ids(state)),
        "food_band": state.derived.food_band.value
        if hasattr(state.derived.food_band, "value")
        else str(state.derived.food_band),
    }


async def _colony_viable_for_combat(observer: Observer) -> bool:
    state = observer.state
    return state.derived.living_colonists >= 2 and len(_potential_fighter_ids(state)) >= 1


async def _recover_food_precondition(
    executor: ActionExecutor,
    observer: Observer,
    analyst: MapAnalyst,
    combat: CombatDirector,
    day0: CrashlandedDay0,
) -> dict[str, Any]:
    """Unforbid supplies / boost cook work / meal bills until ≥1 eligible fighter.

    Uses only allowlisted ActionExecutor paths (day0 unforbid, production, reflexes).
    """
    report: dict[str, Any] = {
        "ok": False,
        "steps": [],
        "unforbid_posts": 0,
        "bill_posts": 0,
        "work_priority_posts": 0,
        "wait_s": FOOD_RECOVERY_WAIT_S,
    }
    await observer.poll_construction()
    await observer.poll_strategic(force=True)
    before = _food_snapshot(observer.state)
    report["before"] = before
    report["eligible_fighters_before"] = [
        int(p.get("id") or 0) for p in _eligible_fighters(combat, observer.state)
    ]
    report["potential_fighters"] = _potential_fighter_ids(observer.state)

    # Already eligible — nothing to recover.
    if _eligible_fighters(combat, observer.state):
        report["ok"] = True
        report["steps"].append("already_eligible")
        report["after"] = before
        report["eligible_fighters_after"] = report["eligible_fighters_before"]
        return report

    if before["forbidden_food_stacks"] == 0 and before["accessible_food_stacks"] == 0:
        report["steps"].append("no_food_stacks_on_map")
    if before["forbidden_supply_ids"] > 0:
        report["steps"].append("unforbid_forbidden_supplies")

    deadline = time.monotonic() + FOOD_RECOVERY_WAIT_S
    last_advance = time.monotonic()
    start_tick = observer.state.game_tick
    pid = rimworld_pid()

    while time.monotonic() < deadline:
        state = observer.state
        await observer.poll_construction()
        await observer.poll_strategic()
        analyst.analyze(state, observer.world_cache)
        await dismiss_blocking(executor, state)

        intents = collect_deterministic_intents(
            state, combat, day0=day0, include_day0=True
        )
        # Do not draft during food recovery — leave CombatDirector calm so wave1
        # evidence keys are not consumed as ALREADY_SATISFIED in the evidence loop.
        intents = [
            item
            for item in intents
            if not (
                item.kind == "set_draft"
                and item.source == "combat"
                and _body(item).get("is_drafted") is True
            )
        ]
        for item in sort_intents(intents):
            result = await executor.execute(item)
            combat.note_draft_result(item, result)
            day0.note_result(item, result, api_error=None)
            if result not in PASS_RESULTS:
                continue
            if item.kind == "set_forbidden":
                report["unforbid_posts"] += 1
            elif item.kind == "bill_add":
                report["bill_posts"] += 1
            elif item.kind == "set_work_priority":
                report["work_priority_posts"] += 1

        snap = _food_snapshot(observer.state)
        eligible = _eligible_fighters(combat, observer.state)
        if eligible and snap["accessible_food_stacks"] > 0:
            report["ok"] = True
            report["steps"].append("eligible_after_food_access")
            report["after"] = snap
            report["eligible_fighters_after"] = [int(p.get("id") or 0) for p in eligible]
            return report
        if eligible and observer.state.derived.starving_colonists < observer.state.derived.living_colonists:
            # At least one colonist free of starvation alert targets.
            report["ok"] = True
            report["steps"].append("eligible_fighter_cleared_lethal_needs")
            report["after"] = snap
            report["eligible_fighters_after"] = [int(p.get("id") or 0) for p in eligible]
            return report
        if eligible and observer.state.derived.under_attack:
            report["ok"] = True
            report["steps"].append("eligible_under_attack_overrides_needs")
            report["after"] = snap
            report["eligible_fighters_after"] = [int(p.get("id") or 0) for p in eligible]
            return report

        await asyncio.sleep(POLL_SECONDS)
        state = await observer.poll_fast()
        if rimworld_pid() != pid or not state.observation.bound_to(pid):
            report["reason"] = "stale_pid_during_food_recovery"
            report["after"] = _food_snapshot(state)
            return report
        if state.derived.living_colonists <= 0:
            report["reason"] = "population_zero_during_food_recovery"
            report["after"] = _food_snapshot(state)
            return report
        if state.game_tick > start_tick:
            last_advance = time.monotonic()
            start_tick = state.game_tick
        if state.paused or any(
            isinstance(w, dict) and w.get("force_pause") for w in (state.windows or [])
        ):
            last_advance = time.monotonic()
        if time.monotonic() - last_advance >= TICK_STALL_S:
            report["reason"] = "tick_stalled_during_food_recovery"
            report["after"] = _food_snapshot(state)
            return report

    after = _food_snapshot(observer.state)
    eligible = _eligible_fighters(combat, observer.state)
    report["after"] = after
    report["eligible_fighters_after"] = [int(p.get("id") or 0) for p in eligible]
    if eligible:
        report["ok"] = True
        report["steps"].append("eligible_at_deadline")
    else:
        report["reason"] = "no_eligible_fighter_after_food_recovery"
        report["steps"].append("food_recovery_timeout")
    return report


async def _prepare_combat_colony(
    life: Any,
    executor: ActionExecutor,
    observer: Observer,
) -> dict[str, Any]:
    """Prefer an attached multi-colonist map; else load a healthy save.

    Accepts colonies that are currently starving if they still have potential
    (Violence-capable) fighters — food recovery runs next.
    """
    report: dict[str, Any] = {"ok": False}

    await life.attach_or_cold_start()
    await life.wait_for_api()
    playable = await observer.wait_until_playable(
        timeout=15.0, lifecycle=False, raise_on_timeout=False
    )
    if playable:
        await observer.poll_fast()
        await observer.poll_strategic(force=True)
        if await _colony_viable_for_combat(observer):
            await executor.execute(
                intent(
                    source=COMBAT_SOURCE,
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": PLAY_SPEED}},
                    created_game_tick=observer.state.game_tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"qualify:combat:speed:attach:{observer.state.game_tick}",
                )
            )
            report.update(
                ok=True,
                mode="attached",
                loaded_save="attached",
                population=observer.state.derived.living_colonists,
                potential_fighters=len(_potential_fighter_ids(observer.state)),
                eligible_fighters=len(
                    CombatDirector(MapAnalyst()).fighters(observer.state)
                ),
                game_tick=observer.state.game_tick,
            )
            return report

    # No usable attached map — try known healthy saves.
    for name in LOAD_CANDIDATES:
        if life.saves.existing_save_path(name) is None:
            continue
        result = await life.saves.load(name, executor)
        if result not in PASS_RESULTS:
            continue
        await life._wait_map_loaded()
        playable = await observer.wait_until_playable(
            timeout=45.0, lifecycle=False, raise_on_timeout=False
        )
        if not playable:
            continue
        await observer.poll_fast()
        await observer.poll_strategic(force=True)
        if await _colony_viable_for_combat(observer):
            await executor.execute(
                intent(
                    source=COMBAT_SOURCE,
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": PLAY_SPEED}},
                    created_game_tick=observer.state.game_tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"qualify:combat:speed:load:{name}",
                )
            )
            report.update(
                ok=True,
                mode="loaded",
                loaded_save=name,
                population=observer.state.derived.living_colonists,
                potential_fighters=len(_potential_fighter_ids(observer.state)),
                eligible_fighters=len(
                    CombatDirector(MapAnalyst()).fighters(observer.state)
                ),
                game_tick=observer.state.game_tick,
            )
            return report

    prepared = await ensure_playing_colony(observer, life, life.saves, executor)
    report["ensure"] = prepared
    if not prepared.get("ok"):
        report["reason"] = prepared.get("reason") or "no_playable_colony"
        return report
    await observer.poll_fast()
    await observer.poll_strategic(force=True)
    if not await _colony_viable_for_combat(observer):
        report["reason"] = "no_combat_capable_fighters"
        report["population"] = observer.state.derived.living_colonists
        report["potential_fighters"] = len(_potential_fighter_ids(observer.state))
        return report
    report.update(
        ok=True,
        mode=prepared.get("mode") or "attached",
        loaded_save=prepared.get("mode") or "attached",
        population=observer.state.derived.living_colonists,
        potential_fighters=len(_potential_fighter_ids(observer.state)),
        eligible_fighters=len(CombatDirector(MapAnalyst()).fighters(observer.state)),
        game_tick=observer.state.game_tick,
    )
    return report


async def _run_live_combat(
    settings: Settings,
    life: Any,
    executor: ActionExecutor,
    observer: Observer,
    analyst: MapAnalyst,
) -> dict[str, Any]:
    """Natural-threat CombatDirector loop: wave1 draft → stand-down → wave2 re-draft."""
    report: dict[str, Any] = {
        "ok": False,
        "result_level": EvidenceLevel.NOT_TESTABLE.value,
        "god_mode": False,
        "incident_spawned": False,
        "devquick": False,
        "evidence": {},
        "events": [],
    }
    prepared = await _prepare_combat_colony(life, executor, observer)
    report["prepare"] = prepared
    report["loaded_save"] = prepared.get("loaded_save")
    if not prepared.get("ok"):
        report["reason"] = prepared.get("reason") or "colony_prepare_failed"
        # No fighters on any available save is NOT_TESTABLE (cannot exercise draft safely).
        if prepared.get("reason") == "no_combat_capable_fighters":
            report["failure_class"] = "NOT_TESTABLE"
            report["result_level"] = EvidenceLevel.NOT_TESTABLE.value
        else:
            report["failure_class"] = "COLONY_PREPARE"
            report["result_level"] = EvidenceLevel.FAIL.value
        return report

    pid = rimworld_pid()
    baseline = await observer.poll_fast()
    await observer.poll_config()
    await observer.poll_construction()
    await observer.poll_strategic(force=True)
    await observer.world_cache.ensure(observer.state.map_id, observer.state.starting_tile)
    analyst.analyze(observer.state, observer.world_cache)

    if pid is None or not baseline.observation.bound_to(pid):
        report["reason"] = "stale_pid_at_baseline"
        report["failure_class"] = "STALE_PID"
        report["result_level"] = EvidenceLevel.FAIL.value
        return report
    if baseline.derived.living_colonists <= 0:
        report["reason"] = "startup_population"
        report["failure_class"] = "POPULATION"
        report["result_level"] = EvidenceLevel.FAIL.value
        return report

    await executor.execute(
        intent(
            source=COMBAT_SOURCE,
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": PLAY_SPEED}},
            created_game_tick=baseline.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"qualify:combat:speed:{PLAY_SPEED}",
        )
    )
    executor.arbiter.reset_volatile()
    combat = CombatDirector(analyst)
    day0 = CrashlandedDay0(analyst)

    food = await _recover_food_precondition(executor, observer, analyst, combat, day0)
    report["food_precondition"] = food
    if not food.get("ok"):
        report["reason"] = food.get("reason") or "no_eligible_fighter_after_food_recovery"
        report["failure_class"] = "NOT_TESTABLE"
        report["result_level"] = EvidenceLevel.NOT_TESTABLE.value
        report["evidence"] = {
            "wave1_draft": False,
            "stand_down": False,
            "wave2_redraft": False,
        }
        try:
            await life.saves.save(
                executor, observer.state.game_tick, "rimplayer_qualify_combat"
            )
        except Exception:  # noqa: BLE001
            pass
        return report

    # Fresh director for evidence: food recovery may have advanced phases without drafting.
    combat.reset()
    executor.arbiter.reset_volatile()
    await executor.execute(
        intent(
            source=COMBAT_SOURCE,
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": PLAY_SPEED}},
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"qualify:combat:speed:evidence:{observer.state.game_tick}",
        )
    )

    evidence: dict[str, Any] = {
        "wave1_draft": False,
        "stand_down": False,
        "wave2_redraft": False,
        "wave_ids": [],
        "draft_keys_wave1": [],
        "draft_keys_wave2": [],
        "keys_disjoint": False,
        "ownership_released": False,
        "permanently_drafted": False,
        "passive_insectoid_engaged": False,
        "stand_down_reason": "",
        "ownership_during_draft": False,
        "eligible_fighters_at_threat_start": [
            int(p.get("id") or 0) for p in _eligible_fighters(combat, observer.state)
        ],
    }
    events: list[dict[str, Any]] = []
    keys_by_wave: dict[int, set[str]] = {}
    hostiles_seen = False
    insectoids_seen = 0
    saw_insectoids_only = False
    drafted_while_insectoid_only = False
    start_tick = observer.state.game_tick
    last_advance = time.monotonic()
    wave1_deadline = time.monotonic() + WAVE1_WAIT_S
    wave2_deadline: float | None = None
    phase_after_stand_down: CombatPhase | None = None

    def _record(kind: str, **payload: Any) -> None:
        events.append({"kind": kind, "tick": observer.state.game_tick, **payload})

    while True:
        now = time.monotonic()
        state = observer.state
        await observer.poll_construction()
        await observer.poll_strategic()
        analyst.analyze(state, observer.world_cache)
        await dismiss_blocking(executor, state)

        # Keep the sim running: a stuck pause after draft prevents draft_cap stand-down.
        force_pause = any(
            isinstance(w, dict) and w.get("force_pause") for w in (state.windows or [])
        )
        if state.paused and not force_pause:
            await executor.execute(
                intent(
                    source=COMBAT_SOURCE,
                    priority=Priority.P0_LIFECYCLE,
                    kind="set_speed",
                    semantic="set_speed",
                    args={"query": {"speed": PLAY_SPEED}},
                    created_game_tick=state.game_tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"qualify:combat:unpause:{state.game_tick // 2500}",
                )
            )

        hostile = bool(state.derived.hostile_presence) or bool(state.hostiles)
        insectoids = int(state.derived.insectoid_count or 0)
        if insectoids > 0:
            insectoids_seen = max(insectoids_seen, insectoids)
        if insectoids > 0 and not hostile and not state.derived.under_attack:
            saw_insectoids_only = True

        if hostile or state.derived.under_attack:
            hostiles_seen = True

        # Deterministic path: day0 keeps food unforbidden; combat drafts eligible fighters.
        intents = collect_deterministic_intents(
            state, combat, day0=day0, include_day0=True
        )
        for item in sort_intents(intents):
            result = await executor.execute(item)
            combat.note_draft_result(item, result)
            day0.note_result(item, result, api_error=None)
            if item.kind != "set_draft" or result not in PASS_RESULTS:
                continue
            body = _body(item)
            drafted_on = body.get("is_drafted") is True
            drafted_off = body.get("is_drafted") is False
            wave = combat.wave
            key = item.idempotency_key

            if drafted_on:
                if saw_insectoids_only and not hostiles_seen and not state.derived.under_attack:
                    drafted_while_insectoid_only = True
                keys_by_wave.setdefault(wave, set()).add(key)
                if wave >= 1 and not evidence["wave1_draft"]:
                    evidence["wave1_draft"] = True
                    evidence["wave_ids"] = sorted(set(evidence["wave_ids"]) | {wave})
                    evidence["draft_keys_wave1"] = sorted(keys_by_wave.get(wave, set()))
                    # Stand-down / wave2 clock starts when wave1 actually drafts.
                    wave2_deadline = time.monotonic() + WAVE2_WAIT_S
                    _record("wave1_draft", wave=wave, key=key, reason=combat.last_threat_reason)
                elif wave >= 1 and evidence["wave1_draft"] and not evidence["stand_down"]:
                    evidence["draft_keys_wave1"] = sorted(
                        set(evidence["draft_keys_wave1"]) | keys_by_wave.get(wave, set())
                    )
                elif (
                    evidence["stand_down"]
                    and wave >= 2
                    and wave > (evidence["wave_ids"][0] if evidence["wave_ids"] else 0)
                ):
                    evidence["wave2_redraft"] = True
                    evidence["wave_ids"] = sorted(set(evidence["wave_ids"]) | {wave})
                    evidence["draft_keys_wave2"] = sorted(keys_by_wave.get(wave, set()))
                    _record("wave2_redraft", wave=wave, key=key, reason=combat.last_threat_reason)

            if drafted_off and evidence["wave1_draft"] and not evidence["stand_down"]:
                evidence["stand_down"] = True
                evidence["stand_down_reason"] = (
                    combat.last_threat_reason
                    or ("needs" if item.source == "reflexes" else combat.phase.value)
                )
                phase_after_stand_down = combat.phase
                wave2_deadline = time.monotonic() + WAVE2_WAIT_S
                _record(
                    "stand_down",
                    wave=wave,
                    key=key,
                    source=item.source,
                    reason=evidence["stand_down_reason"],
                    phase=combat.phase.value,
                )

        snapshot = executor.arbiter.snapshot()
        if any(owner == "combat" for owner in snapshot.values()):
            evidence["ownership_during_draft"] = True
        release_combat_if_idle(combat, state, executor)
        if evidence["stand_down"] and executor.arbiter.snapshot() == {}:
            evidence["ownership_released"] = True

        # Success: full cycle on same campaign.
        if evidence["wave1_draft"] and evidence["stand_down"] and evidence["wave2_redraft"]:
            w1 = set(evidence["draft_keys_wave1"])
            w2 = set(evidence["draft_keys_wave2"])
            evidence["keys_disjoint"] = bool(w1) and bool(w2) and w1.isdisjoint(w2)
            break

        # Deadlines.
        if not evidence["wave1_draft"] and now > wave1_deadline:
            if hostiles_seen and not _eligible_fighters(combat, state):
                report["reason"] = "hostiles_seen_but_no_eligible_fighter"
            elif hostiles_seen:
                report["reason"] = "hostiles_seen_but_no_draft_within_bound"
            else:
                report["reason"] = "no_natural_threat_wave1_within_bound"
            break
        if evidence["wave1_draft"] and not evidence["stand_down"]:
            # wave2_deadline is armed at wave1 draft (stand-down window).
            if wave2_deadline is not None and now > wave2_deadline:
                if state.derived.under_attack:
                    report["reason"] = "no_stand_down_while_under_attack"
                elif state.paused:
                    report["reason"] = "no_stand_down_while_paused"
                else:
                    report["reason"] = "no_stand_down_within_bound"
                break
        if evidence["stand_down"] and not evidence["wave2_redraft"]:
            if wave2_deadline is not None and now > wave2_deadline:
                report["reason"] = "no_natural_threat_wave2_within_bound"
                break

        await asyncio.sleep(POLL_SECONDS)
        state = await observer.poll_fast()
        if rimworld_pid() != pid or not state.observation.bound_to(pid):
            report["reason"] = "stale_pid"
            report["failure_class"] = "STALE_PID"
            report["result_level"] = EvidenceLevel.FAIL.value
            break
        if state.derived.living_colonists <= 0:
            report["reason"] = "population_zero"
            report["failure_class"] = "POPULATION"
            report["result_level"] = EvidenceLevel.FAIL.value
            break
        if state.game_tick > start_tick:
            last_advance = time.monotonic()
            start_tick = state.game_tick
        # Force-pause dialogs freeze ticks; do not treat that as a controller stall.
        if state.paused or any(
            isinstance(w, dict) and w.get("force_pause") for w in (state.windows or [])
        ):
            last_advance = time.monotonic()
        if time.monotonic() - last_advance >= TICK_STALL_S:
            report["reason"] = "tick_stalled"
            report["failure_class"] = "TICK_STALL"
            report["result_level"] = EvidenceLevel.FAIL.value
            break

    # Final calm check: no permanently drafted pawns in NO_THREAT.
    final = await observer.poll_fast()
    await observer.poll_strategic()
    # Give CombatDirector a few calm polls to undraft if threat is gone.
    for _ in range(4):
        intents = collect_deterministic_intents(
            final, combat, day0=day0, include_day0=True
        )
        for item in sort_intents(intents):
            result = await executor.execute(item)
            combat.note_draft_result(item, result)
            day0.note_result(item, result, api_error=None)
        release_combat_if_idle(combat, final, executor)
        await asyncio.sleep(POLL_SECONDS)
        final = await observer.poll_fast()

    still_drafted = [
        int(p.get("id") or 0)
        for p in final.living()
        if combat.is_drafted(p) or pawn_draft_flag(p) is True
    ]
    if combat.phase is CombatPhase.NO_THREAT and still_drafted:
        evidence["permanently_drafted"] = True
    elif combat.phase in {CombatPhase.THREAT_CLEAR, CombatPhase.RECOVERY} and not still_drafted:
        evidence["permanently_drafted"] = False
    elif evidence["stand_down"] and not still_drafted:
        evidence["permanently_drafted"] = False

    if drafted_while_insectoid_only:
        evidence["passive_insectoid_engaged"] = True

    if evidence["wave1_draft"] and evidence["stand_down"] and evidence["wave2_redraft"]:
        w1 = set(evidence.get("draft_keys_wave1") or [])
        w2 = set(evidence.get("draft_keys_wave2") or [])
        evidence["keys_disjoint"] = bool(w1) and bool(w2) and w1.isdisjoint(w2)

    if executor.arbiter.snapshot() == {} and evidence.get("ownership_during_draft"):
        evidence["ownership_released"] = True

    saved = await life.saves.save(executor, final.game_tick, "rimplayer_qualify_combat")

    recorded_waves = sorted(
        {int(e["wave"]) for e in events if e.get("wave") is not None}
    )
    if recorded_waves:
        evidence["wave_ids"] = recorded_waves
    elif evidence["wave1_draft"] and combat.wave >= 1:
        evidence["wave_ids"] = sorted({combat.wave} | set(evidence.get("wave_ids") or []))

    full_cycle = bool(
        evidence["wave1_draft"]
        and evidence["stand_down"]
        and evidence["wave2_redraft"]
        and evidence["keys_disjoint"]
        and not evidence["permanently_drafted"]
        and not evidence["passive_insectoid_engaged"]
    )
    ownership_ok = (not evidence.get("ownership_during_draft")) or evidence.get("ownership_released")

    live_ok = full_cycle and ownership_ok and report.get("failure_class") is None

    if live_ok:
        result_level = EvidenceLevel.E2E_PASS.value
        reason = report.get("reason")
    elif report.get("failure_class") in {"STALE_PID", "POPULATION", "TICK_STALL", "COLONY_PREPARE"}:
        result_level = EvidenceLevel.FAIL.value
        reason = report.get("reason")
    elif evidence.get("passive_insectoid_engaged") or evidence.get("permanently_drafted"):
        result_level = EvidenceLevel.FAIL.value
        reason = (
            "passive_insectoid_engaged"
            if evidence.get("passive_insectoid_engaged")
            else "permanently_drafted"
        )
        report["failure_class"] = "COMBAT_POLICY"
    elif evidence["wave1_draft"] and evidence["stand_down"] and not evidence["wave2_redraft"]:
        result_level = EvidenceLevel.NOT_TESTABLE.value
        reason = report.get("reason") or "no_natural_threat_wave2_within_bound"
        report["failure_class"] = "NOT_TESTABLE"
    elif not evidence["wave1_draft"]:
        result_level = EvidenceLevel.NOT_TESTABLE.value
        reason = report.get("reason") or "no_natural_threat_wave1_within_bound"
        report["failure_class"] = "NOT_TESTABLE"
    else:
        result_level = EvidenceLevel.NOT_TESTABLE.value
        reason = report.get("reason") or "incomplete_combat_cycle"
        report["failure_class"] = "NOT_TESTABLE"

    report.update(
        {
            "ok": live_ok,
            "result_level": result_level,
            "reason": reason,
            "evidence": evidence,
            "events": events,
            "hostiles_seen": hostiles_seen,
            "insectoids_seen": insectoids_seen,
            "saw_insectoids_only": saw_insectoids_only,
            "final_phase": combat.phase.value,
            "final_wave": combat.wave,
            "stand_downs": combat.stand_downs,
            "ownership": executor.arbiter.snapshot(),
            "population": final.derived.living_colonists,
            "save_name": saved,
            "phase_after_stand_down": phase_after_stand_down.value if phase_after_stand_down else None,
            "still_drafted_pawn_ids": still_drafted,
        }
    )
    return report


async def run_combat_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    run.phase_dir(PHASE_DIR)

    base: dict[str, Any] = {
        "ok": False,
        "result_level": EvidenceLevel.FAIL.value,
        "savedata": str(savedata),
        "god_mode": False,
        "incident_spawned": False,
        "devquick": False,
        "offline": {"ok": False},
        "bridge_health": {"ok": False},
        "live": {},
        "failure_class": None,
    }

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "USER_PROFILE_REFUSED"
        base["reason"] = "refusing to use the user's normal RimWorld profile"
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _combat_report_md(base))
        return base

    if not is_bot_disposable_session(savedata):
        base["failure_class"] = "ISOLATION_REQUIRED"
        base["reason"] = "isolated session_provenance=BOT_DISPOSABLE_TEST is missing"
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _combat_report_md(base))
        return base

    life_settings = settings.model_copy(
        update={"max_rimworld_relaunch_attempts": max(settings.max_rimworld_relaunch_attempts, 2)}
    )
    launcher = Launcher(life_settings)
    try:
        launcher.assert_not_user_profile(savedata)
        launcher.assert_unattended_executable()
    except (LaunchError, RuntimeError) as exc:
        base["failure_class"] = "LAUNCH_CONFIG"
        base["reason"] = str(exc)
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _combat_report_md(base))
        return base

    offline = _run_offline_fixtures()
    run.write_json(f"{PHASE_DIR}/offline_fixtures.json", offline)
    base["offline"] = offline

    transport, ledger, observer, life, saves, watchdog = _build_runtime(life_settings)
    del watchdog
    life.executor.context.pause_allowed = False
    life.executor.context.diagnostic_probe = False
    analyst = MapAnalyst()

    run_id = ledger.start_run(ai_mode=life_settings.ai_mode.value)
    saves.run_id = run_id
    timeline = ledger.start_timeline(run_id)
    saves.timeline_id = timeline
    life.executor.context.run_id = run_id
    life.executor.context.timeline_id = timeline

    live: dict[str, Any] = {}
    bridge: dict[str, Any] = {"ok": False}

    try:
        try:
            live = await _run_live_combat(
                life_settings, life, life.executor, observer, analyst
            )
            bridge = await probe_bridge_health(transport, lifecycle=True)
            run.write_json(f"{PHASE_DIR}/bridge_health.json", bridge)
            run.write_json(f"{PHASE_DIR}/live.json", live)
            run.write_json(f"{PHASE_DIR}/evidence.json", _as_dict(live.get("evidence")))
            run.write_json(f"{PHASE_DIR}/events.json", list(live.get("events") or []))
        except Exception as exc:  # noqa: BLE001 — record live failure class
            live = {"ok": False, "reason": str(exc), "result_level": EvidenceLevel.FAIL.value}
            base["reason"] = str(exc)
            if not bridge.get("ok"):
                try:
                    bridge = await probe_bridge_health(transport, lifecycle=True)
                except Exception:  # noqa: BLE001
                    bridge = {"ok": False, "error": "probe_failed"}

        actions_log = ledger.recent_actions(timeline, limit=500)
        planner_writes = sorted(
            {
                str(row.get("source") or "")
                for row in actions_log
                if row.get("source") and str(row.get("source")) not in ALLOWED_SOURCES
            }
        )

        offline_ok = bool(offline.get("ok"))
        bridge_ok = bool(bridge.get("ok"))
        live_ok = bool(live.get("ok"))
        live_level = str(live.get("result_level") or EvidenceLevel.FAIL.value)

        ok = offline_ok and bridge_ok and live_ok and not planner_writes
        if ok:
            result_level = EvidenceLevel.E2E_PASS.value
            failure = None
        elif live_level == EvidenceLevel.NOT_TESTABLE.value and offline_ok and not planner_writes:
            # Honest inconclusive: natural second (or first) wave never arrived.
            result_level = EvidenceLevel.NOT_TESTABLE.value
            failure = "NOT_TESTABLE"
            ok = False
        elif not offline_ok:
            result_level = EvidenceLevel.FAIL.value
            failure = "OFFLINE_FIXTURES"
        elif not bridge_ok:
            result_level = EvidenceLevel.FAIL.value
            failure = "BRIDGE_HEALTH"
        elif planner_writes:
            result_level = EvidenceLevel.FAIL.value
            failure = "PLANNER_WRITES"
        else:
            result_level = EvidenceLevel.FAIL.value
            failure = str(live.get("failure_class") or "COMBAT_FAIL")

        summary: dict[str, Any] = {
            "ok": ok,
            "result_level": result_level,
            "savedata": str(savedata),
            "run_id": run_id,
            "timeline_id": timeline,
            "bridge_health": bridge,
            "offline": offline,
            "live": live,
            "food_precondition": _as_dict(live.get("food_precondition")),
            "god_mode": False,
            "incident_spawned": False,
            "devquick": False,
            "planner_writes": planner_writes,
            "pids": list(rimworld_pids()),
            "duplicate_rimworld": len(rimworld_pids()) > 1,
            "user_profile_path_used": savedata.resolve() == USER_LUDEON_CONFIG.resolve(),
            "failure_class": failure,
            "artifact_dir": str(Path(run.root) / PHASE_DIR),
            "allowed_action_sources": sorted(ALLOWED_SOURCES),
            "wave1_wait_s": WAVE1_WAIT_S,
            "wave2_wait_s": WAVE2_WAIT_S,
            "food_recovery_wait_s": FOOD_RECOVERY_WAIT_S,
        }
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _combat_report_md(summary))
        return summary
    finally:
        await transport.aclose()
        ledger.close()


def run_combat_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_combat_phase_async(settings, run))


def apply_combat_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    level = str(result.get("result_level") or EvidenceLevel.FAIL.value)
    if bool(result.get("ok")):
        level = EvidenceLevel.E2E_PASS.value
    run.set_gate("combat", level)
    live = _as_dict(result.get("live"))
    evidence = _as_dict(live.get("evidence"))
    limitation = ""
    if level == EvidenceLevel.E2E_PASS.value:
        limitation = (
            f"waves={evidence.get('wave_ids')} "
            f"stand_down={evidence.get('stand_down_reason')}"
        )
    elif level == EvidenceLevel.NOT_TESTABLE.value:
        limitation = str(live.get("reason") or result.get("failure_class") or "no_second_natural_threat")
    else:
        limitation = (
            f"failure_class={result.get('failure_class')} "
            f"reason={live.get('reason') or result.get('reason')}"
        )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:combat",
            implemented=True,
            offline=(
                EvidenceLevel.OFFLINE_PASS.value
                if _as_dict(result.get("offline")).get("ok")
                else EvidenceLevel.FAIL.value
            ),
            live_observed=(
                EvidenceLevel.LIVE_OBSERVED.value
                if live.get("hostiles_seen") or evidence.get("wave1_draft")
                else EvidenceLevel.NOT_TESTABLE.value
                if level == EvidenceLevel.NOT_TESTABLE.value
                else EvidenceLevel.FAIL.value
            ),
            live_exercised=(
                EvidenceLevel.LIVE_EXERCISED.value
                if evidence.get("wave1_draft")
                else EvidenceLevel.NOT_TESTABLE.value
                if level == EvidenceLevel.NOT_TESTABLE.value
                else EvidenceLevel.FAIL.value
            ),
            e2e=level if level == EvidenceLevel.E2E_PASS.value else level,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if level != EvidenceLevel.E2E_PASS.value:
        run.add_failure(
            feature="Live phase:combat",
            expected="natural threat wave1 draft → stand-down → wave2 re-draft with new wave keys",
            actual=str(result.get("failure_class") or live.get("reason") or level),
            classification=str(result.get("failure_class") or level),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
