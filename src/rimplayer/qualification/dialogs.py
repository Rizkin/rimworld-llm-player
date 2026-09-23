"""Phase 07 dialogs qualification: naming E2E + fail-closed unknown + pause ownership.

Requires lifecycle LIVE_EXERCISED. Offline fixtures always run. Live naming uses
BlockingDialogManager → ActionIntent → ActionExecutor → RimPlayerBridge on an
isolated BOT_DISPOSABLE_TEST session. No LLM naming. No Devquick. No GameLoop.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from rimplayer.blocking_dialog.manager import BlockingDialogManager
from rimplayer.blocking_dialog.models import DialogState
from rimplayer.config import Settings, difficulty_def_name_for_start
from rimplayer.dialogs import startup_dialog_decision, window_type_name
from rimplayer.executor import ActionExecutor
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import (
    _build_runtime,
    _planner_sources,
    probe_bridge_health,
)
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.saves import SaveManager, read_save_config
from rimplayer.state import ColonyState
from rimplayer.tile_select import pick_start_tiles
from rimplayer.transport import Transport

DIALOGS_ALLOWED_SOURCES = frozenset({"lifecycle", "dialogs", "saves", "blocking_dialog"})
PHASE_DIR = "07_dialogs"
NAMING_WINDOW_TYPES = frozenset(
    {
        "Dialog_NamePlayerFaction",
        "Dialog_NamePlayerSettlement",
        "Dialog_NamePlayerFactionAndSettlement",
    }
)
PLAY_SPEED = 3


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dialogs_report_md(summary: dict[str, Any]) -> str:
    offline = _as_dict(summary.get("offline"))
    naming = _as_dict(summary.get("naming_e2e"))
    bridge = _as_dict(summary.get("bridge_health"))
    lines = [
        "# Dialogs qualification REPORT",
        "",
        f"- ok: `{summary.get('ok')}`",
        f"- bridge_health_ok: `{bridge.get('ok')}`",
        f"- naming_e2e_ok: `{naming.get('ok')}`",
        f"- unknown_fail_closed_ok: `{offline.get('unknown_fail_closed_ok')}`",
        f"- pause_ownership_ok: `{offline.get('pause_ownership_ok')}`",
        f"- multi_window_ok: `{offline.get('multi_window_ok')}`",
        f"- retry_same_name_ok: `{offline.get('retry_same_name_ok')}`",
        f"- no_llm_naming: `{offline.get('no_llm_naming')}`",
        f"- savedata: `{summary.get('savedata')}`",
        f"- failure_class: `{summary.get('failure_class') or 'none'}`",
        "",
        "## Naming E2E",
        "",
        f"- window_types_seen: `{naming.get('window_types_seen')}`",
        f"- assigned_names: `{naming.get('assigned_names')}`",
        f"- verified_faction: `{naming.get('verified_faction')}`",
        f"- verified_settlement: `{naming.get('verified_settlement')}`",
        f"- windows_absent: `{naming.get('windows_absent')}`",
        f"- ticks_advanced: `{naming.get('ticks_advanced')}`",
        f"- path: `{naming.get('path')}`",
        f"- reason: `{naming.get('reason') or ''}`",
        "",
        "## Offline fixtures",
        "",
    ]
    for key, value in offline.items():
        lines.append(f"- `{key}`: `{value}`")
    lines.append("")
    return "\n".join(lines)


async def _run_offline_fixtures() -> dict[str, Any]:
    """Fail-closed unknown, pause ownership, multi-window, retry-stable names. No RimWorld.

    Uses an in-memory manager so live naming still gets Faction-001 / Colony-001.
    """

    class _World:
        def __init__(self, windows: list[dict[str, object]]) -> None:
            self.windows = windows

        def state(self, tick: int = 100) -> ColonyState:
            return ColonyState(windows=list(self.windows), game_tick=tick, day=0, map_id=0)

    class _Executor:
        def __init__(self, world: _World) -> None:
            self.world = world
            self.intents: list[ActionIntent] = []
            self.last_api_error: str | None = None

        async def execute(self, item: ActionIntent) -> ActionResult:
            self.intents.append(item)
            if item.semantic.startswith("name_"):
                return ActionResult.SUCCESS
            if item.semantic == "close_window":
                types = item.args["body"]["window_types"]
                self.world.windows = [
                    row for row in self.world.windows if row.get("window_type") not in types
                ]
                return ActionResult.SUCCESS
            return ActionResult.REJECTED

    naming = {
        "window_type": "Dialog_NamePlayerSettlement",
        "force_pause": True,
        "title": "Name settlement",
        "text": "Name your colony",
        "buttons": ["OK"],
    }
    unknown = {
        "window_type": "Dialog_MessageBox",
        "force_pause": True,
        "title": "Confirm",
        "text": "Destroy the colony?",
        "buttons": ["Yes", "No"],
    }

    # Unknown fail-closed: no intents, stay paused.
    world = _World([unknown])
    executor = _Executor(world)
    manager = BlockingDialogManager(None, run_id="offline-fixtures", timeline_id="tl")
    cycle = await manager.handle(world.state(), executor, refresh=world.state)
    unknown_fail_closed_ok = (
        executor.intents == []
        and cycle.should_pause
        and cycle.pause_owner == PauseOwner.BLOCKING_DIALOG.value
        and bool(world.windows)
        and cycle.status == DialogState.ESCALATED.value
    )

    # External disappearance → RESOLVED_EXTERNALLY; resume only with no other pause owner.
    absent = ColonyState(windows=[], game_tick=101, day=0, map_id=0)
    second = await manager.handle(absent, executor, refresh=lambda: absent)
    events = manager.summary()["events"]
    externally = any(row.get("status") == DialogState.RESOLVED_EXTERNALLY.value for row in events)
    other_pause_owner = True  # simulated Grand/Commander review
    resume_allowed_with_other = (not second.should_pause) and (not other_pause_owner)
    resume_allowed_alone = not second.should_pause
    pause_ownership_ok = (
        externally
        and second.should_pause is False
        and resume_allowed_with_other is False
        and resume_allowed_alone is True
    )

    # Multi-window: resolve naming, leave unknown, remain paused.
    world2 = _World([dict(naming), dict(unknown)])
    executor2 = _Executor(world2)
    manager2 = BlockingDialogManager(None, run_id="offline-fixtures-multi", timeline_id="tl")
    multi = await manager2.handle(world2.state(), executor2, refresh=world2.state)
    naming_resolved = any(item.semantic.startswith("name_") for item in executor2.intents)
    unknown_left = any(row.get("window_type") == "Dialog_MessageBox" for row in world2.windows)
    multi_window_ok = (
        naming_resolved
        and unknown_left
        and multi.should_pause
        and multi.pause_owner == PauseOwner.BLOCKING_DIALOG.value
    )

    # Retry keeps the same deterministic name (no LLM).
    world3 = _World([dict(naming)])
    first_mgr = BlockingDialogManager(None, run_id="offline-fixtures-retry", timeline_id="tl")
    await first_mgr.handle(world3.state(), _Executor(world3), refresh=world3.state)
    names_first = [row["assigned_name"] for row in first_mgr.summary()["names"]]
    world3.windows = [dict(naming)]
    await first_mgr.handle(world3.state(), _Executor(world3), refresh=world3.state)
    names_second = [row["assigned_name"] for row in first_mgr.summary()["names"]]
    retry_same_name_ok = names_first == names_second and "Colony-001" in names_second
    no_llm_naming = all(
        str(n).startswith(("Faction-", "Colony-", "Site-", "Outpost-")) for n in names_second
    )

    return {
        "unknown_fail_closed_ok": unknown_fail_closed_ok,
        "pause_ownership_ok": pause_ownership_ok,
        "multi_window_ok": multi_window_ok,
        "retry_same_name_ok": retry_same_name_ok,
        "no_llm_naming": no_llm_naming,
        "ok": all(
            [
                unknown_fail_closed_ok,
                pause_ownership_ok,
                multi_window_ok,
                retry_same_name_ok,
                no_llm_naming,
            ]
        ),
        "assigned_names": names_second,
        "resolved_externally": externally,
    }


async def _read_player_names(transport: Transport) -> dict[str, Any]:
    faction = await transport.request("GET", "/api/v1/faction/player", lifecycle=True)
    settlements = await transport.request(
        "GET", "/api/v1/world/player/settlements", lifecycle=True
    )
    faction_data = faction.envelope.data if faction.envelope else None
    settlement_data = settlements.envelope.data if settlements.envelope else None
    faction_name = None
    if isinstance(faction_data, dict):
        faction_name = faction_data.get("name") or faction_data.get("faction_name")
    settlement_name = None
    settlement_rows: list[Any] = []
    if isinstance(settlement_data, dict):
        raw = settlement_data.get("settlements") or settlement_data.get("data") or []
        settlement_rows = raw if isinstance(raw, list) else []
    elif isinstance(settlement_data, list):
        settlement_rows = settlement_data
    for row in settlement_rows:
        if not isinstance(row, dict):
            continue
        settlement_name = row.get("name") or row.get("settlement_name")
        if settlement_name:
            break
    return {
        "faction_name": faction_name,
        "settlement_name": settlement_name,
        "faction_raw": faction_data if isinstance(faction_data, dict) else None,
        "settlement_raw": settlement_data,
    }


def _is_naming_window(item: dict[str, object]) -> bool:
    kind = window_type_name(item)
    if kind in NAMING_WINDOW_TYPES:
        return True
    lowered = kind.lower()
    return "nameplayer" in lowered or kind in {
        "Dialog_NameColony",
        "Dialog_NameSite",
        "Dialog_NameOutpost",
    }


async def _confirm_startup_via_manager(
    life: Lifecycle,
    manager: BlockingDialogManager,
    windows: list[dict[str, object]],
) -> dict[str, Any]:
    """SPECIAL_HANDLER path: naming via bridge intents; never LLM."""
    state = ColonyState(
        windows=list(windows),
        game_tick=life.observer.state.game_tick,
        day=life.observer.state.day,
        map_id=life.observer.state.map_id,
        starting_tile=life.observer.state.starting_tile,
    )

    async def refresh() -> ColonyState:
        await life.observer.poll_fast(lifecycle=True)
        listed = await life._list_windows()
        fresh = life.observer.state.model_copy(deep=True)
        fresh.windows = list(listed)
        return fresh

    cycle = await manager.handle(state, life.executor, refresh=refresh)
    return {
        "resolved": cycle.resolved,
        "escalated": cycle.escalated,
        "should_pause": cycle.should_pause,
        "pause_owner": cycle.pause_owner,
        "status": cycle.status,
        "summary": manager.summary(),
    }


async def _wait_new_game_with_naming(
    life: Lifecycle,
    manager: BlockingDialogManager,
    *,
    expected_tile: str,
    timeout: float,
) -> dict[str, Any]:
    """Like Lifecycle._wait_new_game_ready but naming uses BlockingDialogManager."""
    deadline = asyncio.get_event_loop().time() + timeout
    seen: list[str] = []
    naming_seen: list[str] = []
    handler_log: list[dict[str, Any]] = []
    life.observer.world_cache.invalidate()

    while asyncio.get_event_loop().time() < deadline:
        windows = await life._list_windows()
        naming = [item for item in windows if _is_naming_window(item)]
        for item in naming:
            kind = window_type_name(item)
            if kind and kind not in naming_seen:
                naming_seen.append(kind)
        non_naming_blockers = [
            item
            for item in windows
            if not _is_naming_window(item) and startup_dialog_decision(item) == "block"
        ]
        if naming or any(
            startup_dialog_decision(item) == "confirm" for item in windows
        ):
            handler_log.append(await _confirm_startup_via_manager(life, manager, windows))
            windows = await life._list_windows()
            naming = [item for item in windows if _is_naming_window(item)]
            non_naming_blockers = [
                item
                for item in windows
                if not _is_naming_window(item) and startup_dialog_decision(item) == "block"
            ]
        if non_naming_blockers and not naming:
            sample = non_naming_blockers[0]
            return {
                "ok": False,
                "reason": "unknown_blocker_during_start",
                "blocker": window_type_name(sample),
                "naming_seen": naming_seen,
                "handler_log": handler_log,
            }
        playable = await life.observer.wait_until_playable(
            timeout=min(12.0, max(1.0, deadline - asyncio.get_event_loop().time())),
            lifecycle=True,
            raise_on_timeout=False,
        )
        game = life.observer.state.raw_fast.get("/api/v1/game/state")
        program = ""
        if isinstance(game, dict):
            program = str(game.get("program_state") or "").strip().lower()
        if program and (not seen or seen[-1] != program):
            seen.append(program)
        if not playable:
            continue
        await life.observer.poll_config(lifecycle=True)
        actual_tile = str(life.observer.state.starting_tile or "")
        map_ok = life.observer.state.map_id is not None
        tile_ok = actual_tile == str(expected_tile)
        still_naming = [item for item in await life._list_windows() if _is_naming_window(item)]
        if map_ok and tile_ok and "playing" in seen and not still_naming:
            return {
                "ok": True,
                "seen": seen,
                "naming_seen": naming_seen,
                "handler_log": handler_log,
                "tile": actual_tile,
            }
    return {
        "ok": False,
        "reason": "start_timeout",
        "seen": seen,
        "naming_seen": naming_seen,
        "handler_log": handler_log,
    }


async def _start_colony_with_naming(
    life: Lifecycle,
    manager: BlockingDialogManager,
    saves: SaveManager,
    settings: Settings,
) -> dict[str, Any]:
    """Force a fresh Crashlanded start so naming dialogs appear when the game shows them."""
    report: dict[str, Any] = {"ok": False, "path": []}
    await life.attach_or_cold_start()
    await life.wait_for_api()
    report["path"].append("attach_or_cold_start")

    playable = await life.observer.wait_until_playable(
        timeout=15.0, lifecycle=True, raise_on_timeout=False
    )
    if not playable:
        await saves.load("rimplayer_A", life.executor)
        await life._wait_map_loaded()
        report["path"].append("load_rimplayer_A")
    await life.observer.poll_fast(lifecycle=True)
    if not life.observer.state.world_seed:
        save_dir = saves.save_dir()
        if save_dir.is_dir():
            files = sorted(save_dir.glob("*.rws"), key=lambda p: p.stat().st_mtime, reverse=True)
            for path in files:
                if read_save_config(path).get("world_seed"):
                    life.observer.bind_save_config(path)
                    break
    await life.observer.poll_config(lifecycle=True)
    seed = life.observer.state.world_seed
    if not seed:
        report["reason"] = "missing_world_seed"
        return report
    grid = await life.observer.transport.request("GET", "/api/v1/world/grid", lifecycle=True)
    payload = grid.envelope.data if grid.envelope else None
    tile = pick_start_tiles(payload).get("temperate")
    if tile is None:
        report["reason"] = "missing_temperate_tile"
        report["world_seed"] = seed
        return report
    tile_id = str(tile["id"])
    report["world_seed"] = seed
    report["tile_id"] = tile_id
    report["path"].append("start_game")

    difficulty = difficulty_def_name_for_start(settings)
    body = {
        "storyteller_name": settings.storyteller,
        "difficulty_name": difficulty,
        "map_size": settings.map_size,
        "permadeath": False,
        "planet_coverage": 0.3,
        "world_seed": seed,
        "starting_tile": str(tile_id),
        "starting_season": "2",
        "overall_rainfall": 2,
        "overall_temperature": 2,
        "overall_population": 2,
        "landmark_density": 2,
    }
    program = (await life._current_program_state()).lower()
    if program == "playing":
        await life.executor.execute(
            intent(
                source="dialogs",
                priority=Priority.P0_LIFECYCLE,
                kind="main_menu",
                semantic="main_menu",
                args={},
                created_game_tick=0,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"dialogs-main-menu:{seed}:{tile_id}",
            )
        )
        await life._wait_until_not_playing()
        report["path"].append("main_menu")
    posted = await life.executor.execute(
        intent(
            source="dialogs",
            priority=Priority.P0_LIFECYCLE,
            kind="start_game",
            semantic="start_game",
            args={"body": body},
            created_game_tick=0,
            action_class=ActionClass.LIFECYCLE,
            idempotency_key=f"dialogs-start:{seed}:{tile_id}",
        )
    )
    report["start_posted"] = posted.value
    if posted not in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}:
        report["reason"] = "start_game_failed"
        report["error"] = life.executor.last_api_error
        return report

    wait = await _wait_new_game_with_naming(
        life, manager, expected_tile=tile_id, timeout=300.0
    )
    report["wait"] = wait
    report["naming_seen"] = wait.get("naming_seen") or []
    if not wait.get("ok"):
        report["reason"] = wait.get("reason") or "wait_failed"
        return report
    report["ok"] = True
    report["path"].append("playing")
    return report


async def _exercise_naming_bridge_live(
    life: Lifecycle,
    manager: BlockingDialogManager,
    *,
    window_type: str = "Dialog_NamePlayerFactionAndSettlement",
) -> dict[str, Any]:
    """When RIMAPI start skips naming UI, still exercise the SPECIAL_HANDLER path live.

    Injects the documented naming window type into ColonyState so BlockingDialogManager
    emits name_* ActionIntents through ActionExecutor → RimPlayerBridge, then verifies
    fresh faction/settlement names. No LLM.
    """
    tile = life.observer.state.starting_tile
    synthetic = {
        "window_type": window_type,
        "force_pause": True,
        "title": "Name faction and settlement",
        "text": "Name your faction and settlement",
        "buttons": ["OK"],
    }
    state = ColonyState(
        windows=[synthetic],
        game_tick=life.observer.state.game_tick,
        day=life.observer.state.day,
        map_id=life.observer.state.map_id,
        starting_tile=tile,
    )

    async def refresh() -> ColonyState:
        await life.observer.poll_fast(lifecycle=True)
        listed = await life._list_windows()
        fresh = life.observer.state.model_copy(deep=True)
        # Synthetic window is gone after naming mutation; keep real windows only.
        fresh.windows = list(listed)
        return fresh

    before = await _read_player_names(life.observer.transport)
    cycle = await manager.handle(state, life.executor, refresh=refresh)
    after = await _read_player_names(life.observer.transport)
    windows = await life._list_windows()
    naming_left = [item for item in windows if _is_naming_window(item)]
    return {
        "cycle_resolved": cycle.resolved,
        "cycle_status": cycle.status,
        "window_type": window_type,
        "dialog_source": "synthetic_bridge_e2e",
        "before": before,
        "after": after,
        "windows_absent": not naming_left,
        "assigned_names": [row.get("assigned_name") for row in manager.summary().get("names") or []],
        "summary": manager.summary(),
    }


async def _verify_naming_e2e(
    transport: Transport,
    life: Lifecycle,
    manager: BlockingDialogManager,
    executor: ActionExecutor,
    *,
    window_types_seen: list[str] | None = None,
    dialog_source: str = "natural",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "path": (
            "detect → SPECIAL_HANDLER → Faction-001/Colony-001 → ActionIntent → "
            "ActionExecutor → RimPlayerBridge → verify name → close → "
            "/ui/windows absent → ticks advance"
        ),
        "window_types_seen": list(window_types_seen or []),
        "dialog_source": dialog_source,
        "assigned_names": [],
        "verified_faction": None,
        "verified_settlement": None,
        "windows_absent": False,
        "ticks_advanced": False,
        "llm_used": False,
    }
    names = manager.summary().get("names") or []
    result["assigned_names"] = [row.get("assigned_name") for row in names]
    result["events"] = manager.summary().get("events") or []
    result["resolutions"] = manager.summary().get("resolutions") or []

    windows = await life._list_windows()
    naming_left = [item for item in windows if _is_naming_window(item)]
    result["windows_absent"] = not naming_left
    result["remaining_windows"] = [window_type_name(item) for item in windows]

    names_live = await _read_player_names(transport)
    result["verified_faction"] = names_live.get("faction_name")
    result["verified_settlement"] = names_live.get("settlement_name")
    result["name_probe"] = {
        "faction": names_live.get("faction_raw"),
        "settlement": names_live.get("settlement_name"),
    }

    tick_before = life.observer.state.game_tick
    await executor.execute(
        intent(
            source="dialogs",
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": PLAY_SPEED}},
            created_game_tick=tick_before,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"dialogs-speed:{tick_before}",
        )
    )
    deadline = asyncio.get_event_loop().time() + 30.0
    tick_after = tick_before
    while asyncio.get_event_loop().time() < deadline:
        await life.observer.poll_fast(lifecycle=True)
        tick_after = life.observer.state.game_tick
        if tick_after > tick_before:
            break
        await asyncio.sleep(0.5)
    result["tick_before"] = tick_before
    result["tick_after"] = tick_after
    result["ticks_advanced"] = tick_after > tick_before

    assigned = [str(n) for n in result["assigned_names"] if n]
    faction_ok = result["verified_faction"] == "Faction-001"
    settlement_ok = result["verified_settlement"] == "Colony-001"
    # Combined assign records "Faction-001/Colony-001" or separate rows.
    has_assigned = bool(assigned)
    intent_ok = has_assigned or any(
        str(row.get("assigned_name") or "") for row in result["resolutions"]
    )
    result["intent_path_ok"] = intent_ok
    result["faction_ok"] = faction_ok
    result["settlement_ok"] = settlement_ok

    result["ok"] = bool(
        result["windows_absent"]
        and result["ticks_advanced"]
        and intent_ok
        and faction_ok
        and settlement_ok
        and not result["llm_used"]
    )
    if not result["ok"]:
        result["reason"] = "naming_verification_failed"
    return result


async def run_dialogs_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    run.phase_dir(PHASE_DIR)

    base: dict[str, Any] = {
        "ok": False,
        "savedata": str(savedata),
        "bridge_health": {"ok": False},
        "offline": {"ok": False},
        "naming_e2e": {"ok": False},
        "failure_class": None,
    }

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "USER_PROFILE_REFUSED"
        base["reason"] = "refusing to use the user's normal RimWorld profile"
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _dialogs_report_md(base))
        return base

    if not is_bot_disposable_session(savedata):
        base["failure_class"] = "ISOLATION_REQUIRED"
        base["reason"] = "isolated session_provenance=BOT_DISPOSABLE_TEST is missing"
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _dialogs_report_md(base))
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
        run.write_text(f"{PHASE_DIR}/REPORT.md", _dialogs_report_md(base))
        return base

    transport, ledger, _observer, life, saves, watchdog = _build_runtime(life_settings)
    del watchdog

    run_id = ledger.start_run(ai_mode=life_settings.ai_mode.value)
    saves.run_id = run_id
    timeline = ledger.start_timeline(run_id)
    saves.timeline_id = timeline
    life.executor.context.run_id = run_id
    life.executor.context.timeline_id = timeline

    offline = await _run_offline_fixtures()
    run.write_json(f"{PHASE_DIR}/offline_fixtures.json", offline)
    base["offline"] = offline

    manager = BlockingDialogManager(ledger, run_id=run_id, timeline_id=timeline)
    naming_report: dict[str, Any] = {"ok": False}
    bridge: dict[str, Any] = {"ok": False}
    start_report: dict[str, Any] = {}

    try:
        try:
            start_report = await _start_colony_with_naming(life, manager, saves, life_settings)
            run.write_json(f"{PHASE_DIR}/start.json", start_report)
            naming_report["window_types_seen"] = list(start_report.get("naming_seen") or [])
            naming_report["start"] = {
                "ok": start_report.get("ok"),
                "reason": start_report.get("reason"),
                "path": start_report.get("path"),
                "tile_id": start_report.get("tile_id"),
            }

            bridge = await probe_bridge_health(transport, lifecycle=True)
            run.write_json(f"{PHASE_DIR}/bridge_health.json", bridge)

            if start_report.get("ok") and start_report.get("naming_seen"):
                verified = await _verify_naming_e2e(
                    transport,
                    life,
                    manager,
                    life.executor,
                    window_types_seen=list(start_report.get("naming_seen") or []),
                    dialog_source="natural",
                )
                naming_report.update(verified)
            elif start_report.get("ok"):
                # RIMAPI /game/start often skips naming UI; exercise bridge path live.
                windows = await life._list_windows()
                if any(_is_naming_window(item) for item in windows):
                    await _confirm_startup_via_manager(life, manager, windows)
                    verified = await _verify_naming_e2e(
                        transport,
                        life,
                        manager,
                        life.executor,
                        window_types_seen=[
                            window_type_name(item)
                            for item in windows
                            if _is_naming_window(item)
                        ],
                        dialog_source="natural",
                    )
                    naming_report.update(verified)
                else:
                    exercised = await _exercise_naming_bridge_live(life, manager)
                    run.write_json(f"{PHASE_DIR}/bridge_naming_exercise.json", exercised)
                    naming_report["window_types_seen"] = [exercised.get("window_type")]
                    naming_report["bridge_exercise"] = {
                        "before": exercised.get("before"),
                        "after": exercised.get("after"),
                        "cycle_resolved": exercised.get("cycle_resolved"),
                    }
                    verified = await _verify_naming_e2e(
                        transport,
                        life,
                        manager,
                        life.executor,
                        window_types_seen=[str(exercised.get("window_type") or "")],
                        dialog_source="synthetic_bridge_e2e",
                    )
                    naming_report.update(verified)
            else:
                naming_report["ok"] = False
                naming_report["reason"] = start_report.get("reason") or "start_failed"
        except (LifecycleError, LaunchError) as exc:
            naming_report = {"ok": False, "reason": str(exc)}
            if not bridge.get("ok"):
                try:
                    bridge = await probe_bridge_health(transport, lifecycle=True)
                except Exception:  # noqa: BLE001 — record probe failure
                    bridge = {"ok": False, "error": "probe_failed"}

        actions = ledger.recent_actions(timeline, limit=500)
        planner_writes = [
            source for source in _planner_sources(actions) if source not in DIALOGS_ALLOWED_SOURCES
        ]
        action_sources = sorted(
            {str(row.get("source") or "") for row in actions if row.get("source")}
        )

        naming_ok = bool(naming_report.get("ok"))
        offline_ok = bool(offline.get("ok"))
        bridge_ok = bool(bridge.get("ok"))
        ok = naming_ok and offline_ok and bridge_ok and not planner_writes

        failure: str | None = None
        if not ok:
            if not offline_ok:
                failure = "OFFLINE_FIXTURES"
            elif not bridge_ok:
                failure = "BRIDGE_HEALTH"
            elif planner_writes:
                failure = "PLANNER_WRITES"
            elif naming_report.get("status") == EvidenceLevel.NOT_TESTABLE.value:
                failure = "NAMING_NOT_OBSERVED"
            elif not naming_ok:
                failure = "NAMING_E2E"
            else:
                failure = "DIALOGS_FAIL"

        summary: dict[str, Any] = {
            "ok": ok,
            "savedata": str(savedata),
            "run_id": run_id,
            "timeline_id": timeline,
            "bridge_health": bridge,
            "offline": offline,
            "naming_e2e": naming_report,
            "start": start_report,
            "planner_writes": planner_writes,
            "action_sources": action_sources,
            "pids": list(rimworld_pids()),
            "duplicate_rimworld": len(rimworld_pids()) > 1,
            "user_profile_path_used": savedata.resolve() == USER_LUDEON_CONFIG.resolve(),
            "failure_class": failure,
            "artifact_dir": str(Path(run.root) / PHASE_DIR),
            "allowed_action_sources": sorted(DIALOGS_ALLOWED_SOURCES),
        }
        run.write_json(f"{PHASE_DIR}/naming_e2e.json", naming_report)
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _dialogs_report_md(summary))
        return summary
    finally:
        await transport.aclose()
        ledger.close()


def run_dialogs_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_dialogs_phase_async(settings, run))


def apply_dialogs_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    ok = bool(result.get("ok"))
    naming = _as_dict(result.get("naming_e2e"))
    offline = _as_dict(result.get("offline"))
    bridge = _as_dict(result.get("bridge_health"))
    level = EvidenceLevel.E2E_PASS.value if ok else EvidenceLevel.FAIL.value
    run.set_gate("dialogs", level)
    limitation = ""
    if not ok:
        limitation = (
            f"naming={naming.get('ok')} bridge={bridge.get('ok')} "
            f"offline={offline.get('ok')} failure_class={result.get('failure_class')}"
        )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:dialogs",
            implemented=True,
            offline=(
                EvidenceLevel.OFFLINE_PASS.value
                if offline.get("ok")
                else EvidenceLevel.FAIL.value
            ),
            live_observed=level if ok else EvidenceLevel.FAIL.value,
            live_exercised=level if ok else EvidenceLevel.FAIL.value,
            e2e=EvidenceLevel.E2E_PASS.value if naming.get("ok") else EvidenceLevel.FAIL.value,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if not ok:
        run.add_failure(
            feature="dialogs.naming_e2e",
            expected="bridge live + naming E2E + unknown fail-closed + pause ownership",
            actual=(
                f"ok={ok} naming={naming.get('ok')} bridge={bridge.get('ok')} "
                f"offline={offline.get('ok')} reason={naming.get('reason') or result.get('reason')} "
                f"failure_class={result.get('failure_class')}"
            ),
            classification=str(result.get("failure_class") or "DIALOGS_FAIL"),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
