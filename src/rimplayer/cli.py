from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from rimplayer.arbiter import IntentArbiter
from rimplayer.bind_facts import bind_facts_from_probes, load_bind_facts, persist_bind_facts
from rimplayer.capabilities import (
    discover_readonly,
    extract_version,
)
from rimplayer.capability_catalog import write_catalogue
from rimplayer.config import AiMode, Settings, get_settings, reset_settings
from rimplayer.config import rimapi_candidate_urls as doctor_rimapi_candidate_urls
from rimplayer.diagnostic.stages import STAGE_NAMES as DIAGNOSE_STAGES
from rimplayer.executor import ActionExecutor, ExecutorContext
from rimplayer.food_thaw import growing_zone_body, set_food_thaw_02_enabled
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import (
    Launcher,
    LaunchError,
    ensure_run_in_background_prelaunch,
    focus_rimworld_window,
    is_bot_disposable_session,
    rimworld_process_running,
    unfocus_rimworld_window,
    validate_rimworld_executable,
    windows_compat_runas_admin,
)
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, SimulationStalledError
from rimplayer.logging import get_logger, setup_logging
from rimplayer.loop import GameLoop
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, Priority, SessionProvenance
from rimplayer.observer import Observer
from rimplayer.planner.semantic_registry import (
    meal_bill_effective,
    meal_bill_requested,
    set_meal_bill_trigger_food_days,
    set_needle_meal_bill_enabled,
)
from rimplayer.playbooks.crashlanded import _shelter_blueprint
from rimplayer.reporting import write_run_report
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import Verifier
from rimplayer.watchdog import Watchdog
from rimplayer.world_cache import WorldCache
from rimplayer.write_probe import (
    classify_run_in_background_verify,
    empty_write_capabilities,
    enabled_work_type,
    getter_enabled,
    load_write_capabilities,
    persist_write_capabilities,
    status_for_action,
    step_done,
    unfocused_probe_record,
    write_probe_path,
)

log = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rimplayer")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="read-only connectivity and environment check")
    doctor.add_argument(
        "--bundle",
        action="store_true",
        help="also write ACTIVE_DIAGNOSTIC DEBUG_BUNDLE.json under artifacts/diagnostic/<timestamp>/",
    )

    probe = sub.add_parser("probe", help="RIMAPI discovery")
    probe.add_argument("--live-write", action="store_true")
    probe.add_argument("--resume", action="store_true")

    sub.add_parser("observe", help="observer-only poll").add_argument(
        "--save",
        dest="save_name",
        default=None,
        help="checkpoint save name for XML seed/difficulty (never latest-save)",
    )



    run = sub.add_parser("run")
    run.add_argument("--no-ai", action="store_true")
    run.add_argument("--local-ai", action="store_true")
    run.add_argument("--cloud-ai", action="store_true")
    run.add_argument("--hybrid-ai", action="store_true")
    run.add_argument("--ai-mode", choices=[item.value for item in AiMode], default=None)
    run.add_argument("--max-days", type=int, default=None)
    run.add_argument("--strategic-epoch-days", type=int, default=None)
    run.add_argument("--needle-interval-hours", type=float, default=None)
    run.add_argument(
        "--grand-strategy-days",
        type=int,
        nargs="?",
        const=10,
        default=None,
        help="Enable the Grand Strategist. Omit the number for the 10-day production cadence.",
    )

    bench = sub.add_parser("benchmark")
    bench.add_argument("--runs", type=int, required=True)
    bench.add_argument("--random-tiles", action="store_true")
    bench.add_argument(
        "--register-only",
        action="store_true",
        help="Gate 9B/9C: lock rng + stratified tiles + SERIES metadata; do not run attempts",
    )

    report = sub.add_parser("report")
    report.add_argument("run_id")

    dash = sub.add_parser("dashboard", help="read-only local command center; does not call RIMAPI")
    dash.add_argument("--port", type=int, default=8787)

    dash_check = sub.add_parser(
        "dashboard-check",
        help="read-only SQLite truth vs DashboardProjection",
    )
    dash_check.add_argument(
        "--run-id",
        "--run",
        dest="run_id",
        default=None,
        help="specific run id (default: latest); --run is an alias",
    )
    dash_check.add_argument(
        "--controller-db",
        default=None,
        help="controller SQLite path (default: settings.db_path())",
    )

    qualify = sub.add_parser(
        "qualify",
        help="pre-Gate-9B qualification campaign; resumable and gated",
    )
    qualify.add_argument(
        "phase",
        choices=[
            "full",
            "offline",
            "environment",
            "cloud",
            "lifecycle",
            "dialogs",
            "actions",
            "combat",
            "hierarchy",
            "dashboard",
            "faults",
            "dlc",
            "five-day",
            "report",
            "scenario",
            "soak",
            "intelligence",
            "intelligence-runtime",
            "pre50",
        ],
    )
    qualify.add_argument(
        "scenario_name",
        nargs="?",
        default=None,
        choices=[
            "raid",
            "medical",
            "fire",
            "food",
            "combat-waves",
            "temperature",
            "power",
            "survival-pack",
            "survival-open",
            "temperature-safe",
        ],
        help=(
            "required when phase=scenario; raid/medical/fire, survival-pack "
            "(food|combat-waves|temperature|power), survival-open "
            "(food|temperature|power only; combat frozen), or temperature-safe "
            "(P004 shelter fixture Goto)"
        ),
    )
    qualify.add_argument(
        "--resume",
        action="store_true",
        help="resume the newest incomplete qualification run instead of creating a new timestamp",
    )
    qualify.add_argument(
        "--ai-mode",
        choices=[item.value for item in AiMode],
        default=None,
        help="override AI_MODE for this qualify run (CLI > .env > code default)",
    )
    qualify.add_argument(
        "--repair",
        action="store_true",
        help="environment phase only: sync isolated ModsConfig, dirs, and bridge DLL",
    )
    qualify.add_argument(
        "--days",
        type=int,
        default=None,
        help="soak target elapsed days (default 50 → 3_000_000 ticks); soak phase only",
    )
    qualify.add_argument(
        "--live",
        action="store_true",
        help=(
            "soak only: attempt live run (requires PRE50_READY + soak50_lock); "
            "default is offline harness self-check"
        ),
    )


    diagnose = sub.add_parser(
        "diagnose",
        help="full-system diagnostic campaign; resumable; does not overwrite qualification/",
    )
    diagnose.add_argument(
        "stage",
        choices=["full", *DIAGNOSE_STAGES],
        help=(
            "full = preflight + reconcile + offline repo, then NOT_RUN stubs; "
            "bundle = ACTIVE_DIAGNOSTIC bounded DEBUG_BUNDLE.json; or a single stage"
        ),
    )
    diagnose.add_argument(
        "--resume",
        action="store_true",
        help="resume LATEST incomplete diagnostic run instead of creating a new timestamp",
    )


    caps = sub.add_parser("capabilities", help="classify the live endpoint dump; does not call RIMAPI")
    caps_sub = caps.add_subparsers(dest="capabilities_command", required=True)
    caps_sub.add_parser("discover", help="write action/observation catalogues from the endpoint dump")
    certify = caps_sub.add_parser("certify", help="record certification status; does not POST")
    certify.add_argument("--safe-only", action="store_true")


    return parser


def _apply_run_flags(ns: argparse.Namespace, settings: Settings) -> Settings:
    if ns.command == "run":
        if ns.ai_mode is not None:
            settings.ai_mode = AiMode(ns.ai_mode)
        elif ns.no_ai:
            settings.ai_mode = AiMode.NONE
        elif ns.local_ai:
            settings.ai_mode = AiMode.NEEDLE
        elif ns.cloud_ai:
            settings.ai_mode = AiMode.CLOUD
        elif ns.hybrid_ai:
            settings.ai_mode = AiMode.HYBRID
        if ns.strategic_epoch_days is not None:
            settings.strategic_epoch_days = ns.strategic_epoch_days
        if ns.needle_interval_hours is not None:
            settings.needle_interval_hours = ns.needle_interval_hours
        if getattr(ns, "grand_strategy_days", None) is not None:
            settings.grand_strategy_days = ns.grand_strategy_days
            if settings.strategic_epoch_days is None:
                from rimplayer.grand_strategy.cadence import DEFAULT_COMMANDER_EPOCH_DAYS

                settings.strategic_epoch_days = min(
                    DEFAULT_COMMANDER_EPOCH_DAYS,
                    float(ns.grand_strategy_days),
                )
    elif ns.command == "qualify" and getattr(ns, "ai_mode", None) is not None:
        settings.ai_mode = AiMode(ns.ai_mode)
    return settings


def _runtime(
    settings: Settings,
) -> tuple[Transport, Ledger, Observer, ActionExecutor, Lifecycle, SaveManager, Watchdog, MapAnalyst]:
    set_food_thaw_02_enabled(settings.food_thaw_02_enabled)
    set_needle_meal_bill_enabled(settings.needle_meal_bill_enabled)
    set_meal_bill_trigger_food_days(settings.needle_meal_bill_trigger_food_days)
    if meal_bill_requested(settings) and not meal_bill_effective(settings):
        log.warning("needle_meal_bill_enabled ignored: needs food_thaw_02_enabled")
    if settings.council_typed_domains_enabled and not (settings.council_enabled and settings.commitments_enabled):
        log.warning("council_typed_domains_enabled ignored: needs council_enabled and commitments_enabled")
    if settings.council_pull_detail_enabled and not settings.council_typed_domains_enabled:
        log.warning("council_pull_detail_enabled ignored: needs council_typed_domains_enabled")
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    arbiter = IntentArbiter()
    verifier = Verifier()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        if observer.paused and not lifecycle:
            return observer.state
        await observer.poll_fast(lifecycle=lifecycle)
        await observer.poll_construction(lifecycle=lifecycle)
        return observer.state

    async def readback(item: ActionIntent) -> ColonyState | None:
        return await observer.refresh_readback(item.semantic, query=item.args.get("query"))

    executor = ActionExecutor(transport, ledger, arbiter, verifier, observe, readback=readback)
    launcher = Launcher(settings)
    saves = SaveManager(ledger, settings)
    lifecycle = Lifecycle(transport, observer, executor, launcher, saves, settings)
    watchdog = Watchdog(launcher, observer, transport)
    analyst = MapAnalyst()
    return transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst


def _mod_active(mods: object, tokens: tuple[str, ...]) -> bool:
    blob = json.dumps(mods or {}).lower()
    return any(token in blob for token in tokens)


def format_doctor_report(payload: dict[str, Any]) -> str:
    first = payload.get("rimapi_first_reachable_url") or "(none)"
    lines = [
        f"RimWorld: {payload['rimworld_status']}",
        f"RimWorld version: {payload['rimworld_version']}",
        f"RIMAPI: {payload['rimapi_status']}",
        f"RIMAPI URL: {payload['rimapi_url']}",
        f"RIMAPI first reachable: {first}",
        f"Harmony: {payload['harmony']}",
        f"RIMAPI mod: {payload['rimapi_mod']}",
        f"savedatafolder: {payload['savedatafolder']}",
        f"executable: {payload['executable']}",
    ]
    if payload.get("windows_runas_admin"):
        lines.append(
            "unattended configuration failure: Windows RUNASADMIN is set; "
            "disable 'Run this program as an administrator'"
        )
        lines.append("unattended_config_ok: False")
    elif payload.get("windows_runas_admin") is not None:
        lines.append(f"Windows RUNASADMIN: {payload['windows_runas_admin']}")
        lines.append("unattended_config_ok: True")
    if "rimworld_focused" in payload:
        lines.append(f"RimWorld window focused: {payload['rimworld_focused']}")
    for attempt in payload.get("rimapi_url_probes") or []:
        detail = attempt.get("category") or "unknown"
        status = attempt.get("http_status")
        if status is not None:
            detail = f"{detail} http={status}"
        error = attempt.get("error")
        if error:
            detail = f"{detail}: {error}"
        lines.append(f"RIMAPI probe {attempt.get('url')}: {detail}")
    if payload.get("error"):
        lines.append(f"error: {payload['error']}")
    return "\n".join(lines)


def _probe_attempt(url: str, result: Any) -> dict[str, Any]:
    return {
        "url": url,
        "ok": bool(result.ok),
        "http_status": result.http_status,
        "category": str(result.category),
        "error": result.error_message,
    }


async def probe_doctor_rimapi_urls(
    configured_url: str,
    *,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """Probe candidate URLs in order. Never mutates configuration."""
    attempts: list[dict[str, Any]] = []
    first_reachable: str | None = None
    version_result = None
    for url in doctor_rimapi_candidate_urls(configured_url):
        transport = Transport(url, timeout=timeout)
        try:
            result = await transport.request(
                "GET",
                "/api/v1/version",
                timeout=timeout,
                max_read_retries=0,
            )
        finally:
            await transport.aclose()
        attempts.append(_probe_attempt(url, result))
        if result.ok:
            first_reachable = url
            version_result = result
            break
    return {
        "configured_url": configured_url.rstrip("/"),
        "first_reachable_url": first_reachable,
        "attempts": attempts,
        "version_result": version_result,
    }


async def cmd_doctor(settings: Settings, *, write_bundle: bool = False) -> int:
    configured_url = settings.rimapi_url.rstrip("/")
    payload: dict[str, Any] = {
        "rimworld_status": "not running",
        "rimworld_version": settings.rimworld_version,
        "rimapi_status": "unreachable",
        "rimapi_url": configured_url,
        "rimapi_first_reachable_url": None,
        "rimapi_url_probes": [],
        "harmony": "unknown",
        "rimapi_mod": "unknown",
        "savedatafolder": str(settings.isolated_savedata_dir()),
        "executable": settings.rimworld_executable,
        "error": None,
    }
    try:
        exe = validate_rimworld_executable(settings)
        payload["executable"] = str(exe)
        payload["windows_runas_admin"] = windows_compat_runas_admin(exe)
        payload["unattended_config_ok"] = not payload["windows_runas_admin"]
    except LaunchError as exc:
        payload["error"] = str(exc)
        print(format_doctor_report(payload))
        print(json.dumps(payload, indent=2, default=str))
        if write_bundle:
            _doctor_write_bundle(settings)
        return 2
    if rimworld_process_running():
        payload["rimworld_status"] = "running"
    facts_before = load_bind_facts(settings)
    if facts_before.get("unfocused_api_safe") is True:
        payload["rimworld_focused"] = False
    else:
        payload["rimworld_focused"] = focus_rimworld_window()
        if payload["rimworld_focused"]:
            await asyncio.sleep(2.0)
    scan = await probe_doctor_rimapi_urls(configured_url, timeout=3.0)
    payload["rimapi_url_probes"] = scan["attempts"]
    payload["rimapi_first_reachable_url"] = scan["first_reachable_url"]
    payload["rimapi_url"] = configured_url
    facts = bind_facts_from_probes(
        configured_url,
        scan["attempts"],
        scan["first_reachable_url"],
        previous=load_bind_facts(settings),
    )
    persist_bind_facts(facts, settings)
    payload["bind_facts"] = facts
    version = scan["version_result"]
    reachable_url = scan["first_reachable_url"]
    if version is not None and version.ok and reachable_url is not None:
        if reachable_url.rstrip("/").lower() == configured_url.lower():
            payload["rimapi_status"] = "reachable"
        else:
            payload["rimapi_status"] = "alternate_reachable"
        payload["rimworld_status"] = "running"
        info = extract_version(version.envelope.data if version.envelope else None)
        payload["rimworld_version"] = info.rimworld_version or settings.rimworld_version
        payload["rimapi_version"] = info.rimapi_version
        payload["version_raw"] = version.envelope.data if version.envelope else None
        mods_transport = Transport(reachable_url, timeout=3.0)
        try:
            mods = await mods_transport.request(
                "GET", "/api/v1/mods/list", timeout=3.0, max_read_retries=0
            )
        finally:
            await mods_transport.aclose()
        mods_data = mods.envelope.data if mods.envelope else None
        payload["harmony"] = (
            "active" if _mod_active(mods_data, ("harmony", "brrainz.harmony")) else "inactive"
        )
        payload["rimapi_mod"] = (
            "active"
            if _mod_active(mods_data, ("rimapi", "ilyachichkov.rimapi", "redeyedev.rimapi"))
            else "inactive"
        )
        payload["mods_raw"] = mods_data
    print(format_doctor_report(payload))
    print(json.dumps({k: v for k, v in payload.items() if k != "mods_raw"}, indent=2, default=str))
    if write_bundle:
        _doctor_write_bundle(settings)
    if payload["rimapi_status"] != "reachable":
        return 2
    if payload["harmony"] != "active" or payload["rimapi_mod"] != "active":
        return 2
    return 0


def _doctor_write_bundle(settings: Settings) -> None:
    """Write bounded DEBUG_BUNDLE via the shared diagnose harness (ACTIVE_DIAGNOSTIC)."""
    from rimplayer.diagnostic.bundle import format_bundle_summary, write_debug_bundle
    from rimplayer.diagnostic.run import create_run, diagnostic_root, write_latest_pointer

    artifacts_dir = settings.artifacts_dir
    if not artifacts_dir.is_absolute():
        artifacts_dir = (Path.cwd() / artifacts_dir).resolve()
    else:
        artifacts_dir = artifacts_dir.resolve()
    run = create_run(artifacts_dir)
    payload = write_debug_bundle(run, settings, probe_rimapi=True)
    write_latest_pointer(artifacts_dir, run)
    print(format_bundle_summary(payload))
    print(
        json.dumps(
            {
                "stage": "bundle",
                "status": "PASS",
                "path": str((run.root / "DEBUG_BUNDLE.json").resolve()),
                "diagnostic_root": str(diagnostic_root(artifacts_dir)),
            },
            indent=2,
        )
    )


async def cmd_probe(settings: Settings, live_write: bool, resume: bool = False) -> int:
    transport = Transport(settings.rimapi_url)
    try:
        if live_write:
            savedata = settings.isolated_savedata_dir()
            if not is_bot_disposable_session(savedata):
                print(
                    "refusing live-write: isolated session_provenance=BOT_DISPOSABLE_TEST is missing"
                )
                return 2
            focus_rimworld_window()
            await asyncio.sleep(2.0)
            version = await transport.request(
                "GET",
                "/api/v1/version",
                timeout=5.0,
                max_read_retries=0,
                health_probe=True,
            )
            if not version.ok:
                print("RIMAPI unreachable; refusing live-write probe")
                return 2
            payload = await _live_write_probe(settings, transport, resume=resume)
            print(json.dumps(payload, indent=2, default=str))
            return 0
        captured = await discover_readonly(transport, settings)
        reachable = bool(captured.get("readonly_summary", {}).get("reachable"))
        print(json.dumps(captured.get("readonly_summary"), indent=2, default=str))
        return 0 if reachable else 2
    finally:
        await transport.aclose()


def _pawn_xz(pawn: dict[str, Any]) -> tuple[int, int]:
    pos = pawn.get("position") or pawn.get("pos") or {}
    if not isinstance(pos, dict):
        return 0, 0
    return int(pos.get("x") or 0), int(pos.get("z") or 0)


def _offset_rect(
    x: int, z: int, dx: int, dz: int, size: int
) -> tuple[dict[str, int], dict[str, int]]:
    return (
        {"x": x + dx, "y": 0, "z": z + dz},
        {"x": x + dx + size, "y": 0, "z": z + dz + size},
    )


def _diag_intent(semantic: str) -> ActionIntent:
    return intent(
        source="probe",
        priority=Priority.P0_LIFECYCLE,
        kind=semantic,
        semantic=semantic,
        args={},
        created_game_tick=0,
        idempotency_key=f"probe:{semantic}",
    )


def _mutation_accepted(result: ActionResult) -> bool:
    return result in {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
        ActionResult.ALREADY_SATISFIED,
        ActionResult.PARTIAL_ACCEPTANCE,
    }


async def _read_run_in_background(transport: Transport) -> tuple[bool, bool | None]:
    getter = await transport.request(
        "GET",
        "/api/v1/game/settings/run-in-background",
        timeout=5.0,
        max_read_retries=0,
    )
    if not getter.ok:
        return False, None
    return True, getter_enabled(getter.envelope.data if getter.envelope else None)


async def _enable_and_verify_background(
    settings: Settings,
    transport: Transport,
    executor: ActionExecutor,
    record: Callable[[str, dict[str, Any]], Awaitable[None]],
    mark_wedge: Callable[[str, bool | None], Awaitable[None]],
    caps: dict[str, Any],
    *,
    resume: bool,
    cache_disabled: bool,
) -> bool:
    """GET setting, POST true, flush cache, GET again. Cached GET false is not FAIL."""
    if resume and step_done(caps.get("run_in_background")) and step_done(
        caps.get("unfocused_api_safe")
    ):
        return bool((caps.get("unfocused_api_safe") or {}).get("unfocused_api_safe"))
    before_ok, getter_before = await _read_run_in_background(transport)
    if transport.queue_health.suspected_wedged():
        await mark_wedge("run_in_background_getter_before", None)
        return False
    post_accepted = False
    post_result: str | None = None
    if not (resume and step_done(caps.get("run_in_background"))):
        result = await executor.execute(
            intent(
                source="probe",
                priority=Priority.P0_LIFECYCLE,
                kind="run_in_background",
                semantic="run_in_background",
                args={"body": True},
                created_game_tick=0,
                idempotency_key="probe:run-in-background",
            )
        )
        post_accepted = _mutation_accepted(result)
        post_result = result.value
        if transport.queue_health.suspected_wedged():
            await record(
                "run_in_background",
                {
                    "status": status_for_action(result),
                    "result": result.value,
                    "body": True,
                    "getter_before": getter_before,
                    "getter_before_ok": before_ok,
                },
            )
            await mark_wedge("run_in_background", None)
            return False
    else:
        previous = caps.get("run_in_background") or {}
        post_accepted = str((previous or {}).get("result") or "") in {
            "SUCCESS",
            "ACCEPTED_PENDING",
            "ALREADY_SATISFIED",
            "PARTIAL_ACCEPTANCE",
        } or step_done(previous)
        post_result = str((previous or {}).get("result") or "") or None
    cache_clear = await executor.execute(_diag_intent("cache_clear"))
    cache_flushed = cache_disabled or _mutation_accepted(cache_clear)
    if transport.queue_health.suspected_wedged():
        await mark_wedge("cache_clear", None)
        return False
    after_ok, getter_after = await _read_run_in_background(transport)
    if transport.queue_health.suspected_wedged():
        await mark_wedge("run_in_background_getter_after", None)
        return False
    status = classify_run_in_background_verify(
        post_accepted=post_accepted,
        getter_after=getter_after if after_ok else None,
        cache_flushed=cache_flushed,
    )
    entry: dict[str, Any] = {
        "status": status,
        "result": post_result,
        "body": True,
        "getter_before": getter_before,
        "getter_before_ok": before_ok,
        "getter_ok": after_ok,
        "run_in_background": getter_after is True,
        "cache_flushed": cache_flushed,
        "cache_clear": cache_clear.value,
        "cache_disabled": cache_disabled,
    }
    if status == "FALLBACK_PREFS":
        prefs = ensure_run_in_background_prelaunch(settings.isolated_savedata_dir())
        entry["prefs_fallback"] = prefs
        entry["restart_required"] = True
        executor.context.selected_fallbacks["run_in_background"] = "prefs"
    await record("run_in_background", entry)
    if status != "PASS":
        return False
    unfocused = unfocus_rimworld_window()
    samples: list[bool] = []
    for _ in range(4):
        await asyncio.sleep(10.0)
        version = await transport.request(
            "GET",
            "/api/v1/version",
            timeout=5.0,
            max_read_retries=0,
        )
        samples.append(bool(version.ok))
        if not version.ok:
            if transport.queue_health.suspected_wedged():
                await mark_wedge("unfocused_api_safe", None)
            break
    probe = unfocused_probe_record(samples)
    probe["unfocused_attempted"] = unfocused
    await record("unfocused_api_safe", probe)
    facts = load_bind_facts(settings)
    facts["run_in_background"] = True
    facts["unfocused_api_safe"] = bool(probe.get("unfocused_api_safe"))
    persist_bind_facts(facts, settings)
    return bool(probe.get("unfocused_api_safe"))


async def _live_write_probe(
    settings: Settings, transport: Transport, *, resume: bool = False
) -> dict[str, Any]:
    ledger = Ledger(settings.db_path(), settings)
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    arbiter = IntentArbiter()
    verifier = Verifier()

    async def observe_cached() -> ColonyState:
        return ColonyState()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        if observer.paused and not lifecycle:
            return observer.state
        await observer.poll_fast(lifecycle=lifecycle)
        await observer.poll_construction(lifecycle=lifecycle)
        return observer.state

    context = ExecutorContext(pause_allowed=False, diagnostic_probe=True)
    bootstrap_executor = ActionExecutor(
        transport, ledger, arbiter, verifier, observe_cached, context
    )
    async def readback(item: ActionIntent) -> ColonyState | None:
        return await observer.refresh_readback(item.semantic, query=item.args.get("query"))

    executor = ActionExecutor(
        transport, ledger, arbiter, verifier, observe, context, readback=readback
    )
    launcher = Launcher(settings)
    session = launcher.create_session(SessionProvenance.BOT_DISPOSABLE_TEST)
    print(f"session_provenance={session.provenance.value}")
    if not session.is_disposable:
        raise RuntimeError("write probes require BOT_DISPOSABLE_TEST")
    path = write_probe_path(settings.artifacts_dir)
    caps = load_write_capabilities(path) if resume else empty_write_capabilities()
    persist_write_capabilities(path, caps)
    wedged = False

    async def record(name: str, entry: dict[str, Any]) -> None:
        caps[name] = entry
        persist_write_capabilities(path, caps)

    async def mark_wedge(name: str, paused: bool | None = None) -> None:
        nonlocal wedged
        wedged = True
        caps["_wedge"] = {
            "last_step": name,
            "last_method": transport.queue_health.last_method,
            "last_route": transport.queue_health.last_route,
            "last_was_mutation": transport.queue_health.last_was_mutation,
            "game_paused": paused,
        }
        persist_write_capabilities(path, caps)

    cache_disabled = False

    async def restore_cache() -> None:
        if not cache_disabled:
            return
        if transport.queue_health.suspected_wedged():
            return
        await bootstrap_executor.execute(_diag_intent("cache_enable"))

    disable = await bootstrap_executor.execute(_diag_intent("cache_disable"))
    cache_disabled = _mutation_accepted(disable)
    if not cache_disabled and not transport.queue_health.suspected_wedged():
        cache_status = await transport.request(
            "GET", "/api/v1/cache/status", timeout=5.0, max_read_retries=0
        )
        cache_data = cache_status.envelope.data if cache_status.envelope else None
        if isinstance(cache_data, dict) and cache_data.get("enabled") is False:
            cache_disabled = True
    if transport.queue_health.suspected_wedged():
        await mark_wedge("cache_disable", None)
        return caps

    if not await _enable_and_verify_background(
        settings,
        transport,
        bootstrap_executor,
        record,
        mark_wedge,
        caps,
        resume=resume,
        cache_disabled=cache_disabled,
    ):
        await restore_cache()
        return caps

    state = await observer.poll_fast()
    if transport.queue_health.suspected_wedged():
        await mark_wedge("poll_fast_after_unfocused", state.paused)
        return caps

    async def one(name: str, item: Any) -> None:
        nonlocal wedged
        if wedged or (resume and step_done(caps.get(name))):
            return
        before = await observer.poll_fast()
        result = await executor.execute(item)
        entry: dict[str, Any] = {
            "status": status_for_action(result),
            "result": result.value,
            "tick": before.game_tick,
        }
        if executor.last_api_error:
            entry["api_error"] = executor.last_api_error
        await record(name, entry)
        if transport.queue_health.suspected_wedged():
            await mark_wedge(name, before.paused)

    if not wedged and not (resume and step_done(caps.get("speed"))):
        await one(
            "speed",
            intent(
                source="probe",
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": 1}},
                created_game_tick=state.game_tick,
            ),
        )
    pawn = next((p for p in state.living()), None)
    pawn_id = int((pawn or {}).get("id") or 0)
    if pawn_id:
        await one(
            "draft",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="set_draft",
                semantic="set_draft",
                args={"body": {"pawn_id": pawn_id, "is_drafted": True}},
                created_game_tick=state.game_tick,
                target_pawn_ids=[pawn_id],
            ),
        )
        await one(
            "undraft",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="set_draft",
                semantic="set_draft",
                args={"body": {"pawn_id": pawn_id, "is_drafted": False}},
                created_game_tick=state.game_tick,
                target_pawn_ids=[pawn_id],
                idempotency_key="probe-undraft",
            ),
        )
        work_name = "Hauling"
        detailed = await transport.request(
            "GET", "/api/v2/colonists/detailed", timeout=8.0, max_read_retries=0
        )
        live_work = enabled_work_type(
            detailed.envelope.data if detailed.envelope else None, pawn_id
        )
        if live_work:
            work_name = live_work
        await one(
            "work_priority",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="set_work_priority",
                semantic="set_work_priority",
                args={"body": {"id": pawn_id, "work": work_name, "priority": 1}},
                created_game_tick=state.game_tick,
                target_pawn_ids=[pawn_id],
            ),
        )
        if not wedged and not (resume and step_done(caps.get("work_priority_effectiveness"))):
            after = await observer.poll_fast()
            wp = caps.get("work_priority") or {}
            await record(
                "work_priority_effectiveness",
                {
                    "status": "PASS" if wp.get("status") in {"PASS", "ALREADY_SATISFIED"} else "FAIL",
                    "tick": after.game_tick,
                },
            )
        px, pz = _pawn_xz(pawn or {})
        map_id = int(state.map_id or 0)
        if pawn_id:
            await one(
                "goto",
                intent(
                    source="probe",
                    priority=Priority.P7_MAINTENANCE,
                    kind="goto",
                    semantic="goto",
                    args={
                        "body": {
                            "pawn_id": pawn_id,
                            "job_def": "Goto",
                            "target_position": {"x": px + 1, "y": 0, "z": pz},
                        }
                    },
                    created_game_tick=state.game_tick,
                    target_pawn_ids=[pawn_id],
                ),
            )
        a, b = _offset_rect(px, pz, 4, 1, 2)
        await one(
            "stockpile",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="stockpile_create",
                semantic="stockpile_create",
                args={"body": {"map_id": map_id, "point_a": a, "point_b": b, "name": "probe_stockpile"}},
                created_game_tick=state.game_tick,
                action_class=ActionClass.DESIGNATION,
                idempotency_key="probe:stockpile",
            ),
        )
        ga, gb = _offset_rect(px, pz, -6, 1, 2)
        await one(
            "growing",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="growing_zone_create",
                semantic="growing_zone_create",
                args={
                    "body": growing_zone_body(
                        map_id=map_id,
                        point_a=ga,
                        point_b=gb,
                        plant_def="Plant_Potato",
                        name="probe_farm",
                    )
                },
                created_game_tick=state.game_tick,
                action_class=ActionClass.DESIGNATION,
                idempotency_key="probe:growing",
            ),
        )
        ha, hb = _offset_rect(px, pz, 1, 6, 2)
        await one(
            "tree_harvest",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="tree_harvest",
                semantic="tree_harvest",
                args={"body": {"map_id": map_id, "type": "harvest", "point_a": ha, "point_b": hb}},
                created_game_tick=state.game_tick,
                action_class=ActionClass.DESIGNATION,
                idempotency_key="probe:harvest",
            ),
        )
        ba, _bb = _offset_rect(px, pz, 8, -2, 1)
        await one(
            "blueprint",
            intent(
                source="probe",
                priority=Priority.P7_MAINTENANCE,
                kind="blueprint_place",
                semantic="blueprint_place",
                args={
                    "body": {
                        "map_id": map_id,
                        "position": ba,
                        "blueprint": _shelter_blueprint(),
                    }
                },
                created_game_tick=state.game_tick,
                action_class=ActionClass.LONG_RUNNING,
                idempotency_key="probe:blueprint",
            ),
        )
        if state.derived.bleeding_count > 0:
            patient = next(
                (p for p in state.living() if p.get("downed") or p.get("bleeding")),
                pawn,
            )
            patient_id = int((patient or {}).get("id") or pawn_id)
            await one(
                "medical",
                intent(
                    source="probe",
                    priority=Priority.P3_MEDICAL,
                    kind="medical_tend",
                    semantic="medical_tend",
                    args={"body": {"patient_pawn_id": patient_id, "doctor_pawn_id": pawn_id}},
                    created_game_tick=state.game_tick,
                    target_pawn_ids=[patient_id, pawn_id],
                ),
            )
        stove = next(
            (
                b
                for b in state.buildings
                if "stove" in str(b.get("def_name", "")).lower()
            ),
            None,
        )
        if stove:
            await one(
                "bills",
                intent(
                    source="probe",
                    priority=Priority.P7_MAINTENANCE,
                    kind="bill_add",
                    semantic="bill_add",
                    args={
                        "body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
                    },
                    created_game_tick=state.game_tick,
                    idempotency_key="probe:bill",
                ),
            )
    if not wedged and not (resume and step_done(caps.get("save_load"))):
        await one(
            "save_load",
            intent(
                source="probe",
                priority=Priority.P0_LIFECYCLE,
                kind="save_game",
                semantic="save_game",
                args={"body": {"file_name": "rimplayer_probe_A"}},
                created_game_tick=state.game_tick,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key="probe:save",
            ),
        )
    if not wedged and not (resume and step_done(caps.get("pause"))):
        pause_probe = await _pause_safety(executor, observer)
        await record("pause", pause_probe)
        context.pause_allowed = bool(pause_probe.get("safe"))
    if not wedged and not (resume and step_done(caps.get("sse"))):
        await record(
            "sse",
            {
                "status": "SKIPPED",
                "reason": "GET /api/v1/events is a streaming hold; not used for Gate 0B health",
            },
        )
    if caps.get("equip") == {"status": "NOT_RUN"}:
        caps["equip"] = {"status": "NOT_RUN", "selected_mode": None}
        persist_write_capabilities(path, caps)
    if not wedged:
        await restore_cache()
    return caps


async def _pause_safety(executor: ActionExecutor, observer: Observer) -> dict[str, Any]:
    executor.context.pause_allowed = True
    before = await observer.poll_fast()
    paused = await executor.execute(
        intent(
            source="probe",
            priority=Priority.P0_LIFECYCLE,
            kind="pause",
            semantic="pause",
            args={"query": {"speed": 0}},
            created_game_tick=before.game_tick,
            idempotency_key="probe-pause",
        )
    )
    read = await observer.poll_fast()
    restore = await executor.execute(
        intent(
            source="probe",
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": 1}},
            created_game_tick=read.game_tick,
            idempotency_key="probe-unpause",
        )
    )
    safe = paused in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING} and restore in {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
    }
    return {
        "status": "PASS" if safe else "FAIL",
        "safe": safe,
        "value": safe,
        "set_pause": paused.value,
        "read_while_paused": "ok",
        "restore": restore.value,
        "tick": before.game_tick,
    }


async def cmd_observe(settings: Settings, save_name: str | None = None) -> int:
    transport, ledger, observer, *_ = _runtime(settings)
    try:
        if save_name:
            path = settings.isolated_savedata_dir() / "Saves" / f"{save_name}.rws"
            observer.bind_save_config(path)
        fast = await observer.poll_fast()
        await observer.poll_config()
        strategic = await observer.poll_strategic(force=True)
        print(json.dumps(
            {
                "tick": fast.game_tick,
                "day": fast.day,
                "population": fast.derived.living_colonists,
                "food_days": strategic.derived.food_days,
                "storyteller": strategic.storyteller,
                "difficulty": strategic.difficulty,
                "difficulty_source": strategic.difficulty_source,
                "world_seed": strategic.world_seed,
                "world_seed_source": strategic.world_seed_source,
                "tile": strategic.starting_tile,
                "map_id": strategic.map_id,
                "map_seed": strategic.map_seed,
            },
            indent=2,
        ))
        return 0
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_run(settings: Settings, max_days: int | None) -> int:
    from rimplayer.demo_start import ensure_playing_colony

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing run: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "run", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    parts = _runtime(settings)
    transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = parts
    if settings.strategic_epoch_days or settings.grand_strategy_days:
        executor.context.pause_allowed = True
    loop = GameLoop(observer, executor, lifecycle, saves, ledger, watchdog, analyst, settings)
    try:
        prepared = await ensure_playing_colony(observer, lifecycle, saves, executor)
        if not prepared.get("ok"):
            print(json.dumps(prepared, indent=2, default=str))
            return 2
        payload = await loop.run(max_days=max_days)
        payload["prepared"] = prepared
        demo_path = settings.artifacts_dir / "rimapi_live" / "ai_demo_2day.json"
        demo_path.parent.mkdir(parents=True, exist_ok=True)
        demo_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        print(json.dumps(payload, indent=2, default=str))
        return 0
    except SimulationStalledError as exc:
        return _stall_terminal(settings, exc, run_id=loop.run_id, lifecycle=lifecycle)
    except Exception:
        log.exception("controller crash")
        return 2
    finally:
        await transport.aclose()
        ledger.close()


def _stall_terminal(
    settings: Settings, exc: SimulationStalledError, *, run_id: str | None, lifecycle: object
) -> int:
    from rimplayer.terminal import (
        build_stall_closeout,
        lifecycle_incident_id,
        write_stall_closeout,
    )

    payload = build_stall_closeout(
        exc,
        run_id=run_id,
        incident_id=lifecycle_incident_id(lifecycle),
        telemetry=dict(getattr(lifecycle, "last_recovery_telemetry", {}) or {}),
    )
    path = write_stall_closeout(settings.artifacts_dir, payload)
    payload["closeout_path"] = str(path)
    log.error(
        "engineering terminal run_outcome=%s subreason=%s stage=%s incident=%s",
        payload["run_outcome"],
        payload["subreason"],
        payload["deadline_stage"],
        payload["incident_id"],
    )
    print(json.dumps(payload, indent=2, default=str))
    return int(payload["exit_code"])



async def cmd_benchmark(
    settings: Settings, runs: int, random_tiles: bool, *, register_only: bool = False
) -> int:
    from rimplayer.benchmark_runner import GATE9B_N, GATE9C_MIN_N, BenchmarkRunner

    # Gate 9B = exactly 12; Gate 9C = 30+. Do not invent other N values.
    if runs != GATE9B_N and runs < GATE9C_MIN_N:
        print(
            json.dumps(
                {
                    "suite": "benchmark",
                    "ok": False,
                    "reason": "n_must_be_12_gate9b_or_at_least_30_gate9c",
                    "n": runs,
                    "gate9b_n": GATE9B_N,
                    "gate9c_min_n": GATE9C_MIN_N,
                },
                indent=2,
            )
        )
        return 2
    if not random_tiles:
        print(
            json.dumps(
                {"suite": "benchmark", "ok": False, "reason": "random_tiles_required"},
                indent=2,
            )
        )
        return 2
    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing benchmark: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "benchmark", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    # Gate 9B consumes ordinary production Settings. Do not force AiMode.NONE.
    if settings.ai_mode == AiMode.NONE:
        print(
            json.dumps(
                {
                    "suite": "benchmark",
                    "ok": False,
                    "reason": "production_ai_mode_is_none",
                    "ai_mode": settings.ai_mode.value,
                    "READY_FOR_GATE9B": False,
                },
                indent=2,
            )
        )
        return 2
    transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = _runtime(settings)
    try:
        runner = BenchmarkRunner(
            observer,
            lifecycle,
            executor,
            saves,
            ledger,
            analyst,
            settings,
            watchdog=watchdog,
        )
        report = await runner.run(runs=runs, random_tiles=True, register_only=register_only)
        # Prefer last attempt run_id; series report is not a single GameLoop run.
        runs_rows = report.get("runs") if isinstance(report.get("runs"), list) else []
        last_run_id = None
        for row in reversed(runs_rows):
            if isinstance(row, dict) and row.get("run_id"):
                last_run_id = str(row["run_id"])
                break
        report_id = last_run_id or str(report.get("run_id") or "benchmark-series")
        report["run_id"] = report_id
        write_run_report(report_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "benchmark.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


def cmd_report(run_id: str, settings: Settings) -> int:
    from rimplayer.alerts.summaries import report_alert_stats
    from rimplayer.dashboard.app import ensure_schema
    from rimplayer.dashboard.projection import DashboardProjection, diary
    from rimplayer.dashboard.repository import DashboardRepository
    from rimplayer.ledger import Ledger

    ensure_schema(settings.db_path())
    view = DashboardProjection(DashboardRepository(settings.db_path()))
    if view.repository.run(run_id) is not None:
        print(diary(view.build(run_id)))
        ledger = Ledger(settings.db_path())
        try:
            stats = report_alert_stats(ledger.alert_history(run_id, limit=500))
        finally:
            ledger.close()
        print("alert_stats:")
        print(json.dumps(stats, indent=2))
        return 0
    path = settings.artifacts_dir / "runs" / run_id / "report.json"
    if not path.exists():
        print(f"missing report {path}")
        return 2
    print(path.read_text(encoding="utf-8"))
    return 0


def cmd_dashboard(settings: Settings, port: int) -> int:
    import uvicorn

    from rimplayer.dashboard.app import create_app
    from rimplayer.dashboard.intelligence_panel import default_intelligence_db_path

    if port < 1 or port > 65535:
        print("dashboard port must be between 1 and 65535")
        return 2
    ledger = settings.db_path()
    intel = default_intelligence_db_path(ledger)
    uvicorn.run(
        create_app(ledger, intelligence_db_path=intel),
        host="127.0.0.1",
        port=port,
        log_level="info",
    )
    return 0



def cmd_capabilities(settings: Settings, capabilities_command: str, ns: argparse.Namespace) -> int:
    """Classify the saved live endpoint dump. Never calls RIMAPI and never POSTs."""
    if capabilities_command == "certify" and not getattr(ns, "safe_only", False):
        log.error("capabilities certify refuses to run without --safe-only")
        return 2
    dump = settings.artifacts_dir / "rimapi_live" / "endpoints.json"
    if not dump.is_file():
        log.error("endpoint dump missing: %s", dump)
        return 2
    # Matrix lands under artifacts/capabilities/ (not a root living tracker).
    catalogue = write_catalogue(settings.artifacts_dir, dump)
    counts = catalogue["class_counts"]
    log.info(
        "capabilities %s dump_rows=%s classes=%s player_actions=%s",
        capabilities_command,
        catalogue["endpoint_rows_in_dump"],
        counts,
        len(catalogue["player_actions"]),
    )
    if capabilities_command == "certify":
        from rimplayer.capability_catalog import evidence_certification

        cert = evidence_certification(catalogue, settings.artifacts_dir)
        target = settings.artifacts_dir / "capabilities" / "certification.json"
        target.write_text(json.dumps(cert, indent=2), encoding="utf-8")
        observed = sum(1 for row in cert["actions"] if row["status"] == "OBSERVED")
        log.info(
            "certify --safe-only wrote %s OBSERVED and the rest NOT_TESTABLE; no colony was mutated",
            observed,
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv)
    reset_settings()
    settings = get_settings()
    setup_logging(settings)
    configured_ai_mode = settings.ai_mode
    settings = _apply_run_flags(ns, settings)
    if ns.command == "doctor":
        return asyncio.run(cmd_doctor(settings, write_bundle=bool(getattr(ns, "bundle", False))))
    if ns.command == "probe":
        return asyncio.run(cmd_probe(settings, ns.live_write, ns.resume))
    if ns.command == "observe":
        return asyncio.run(cmd_observe(settings, ns.save_name))
    if ns.command == "run":
        return asyncio.run(cmd_run(settings, ns.max_days))
    if ns.command == "benchmark":
        return asyncio.run(
            cmd_benchmark(
                settings,
                ns.runs,
                ns.random_tiles,
                register_only=bool(getattr(ns, "register_only", False)),
            )
        )
    if ns.command == "report":
        return cmd_report(ns.run_id, settings)
    if ns.command == "dashboard":
        return cmd_dashboard(settings, ns.port)
    if ns.command == "dashboard-check":
        from pathlib import Path

        from rimplayer.dashboard.check import run_dashboard_check

        controller_db = (
            Path(ns.controller_db) if getattr(ns, "controller_db", None) else settings.db_path()
        )
        code, report = run_dashboard_check(
            settings.db_path(),
            controller_db_path=controller_db,
            run_id=getattr(ns, "run_id", None),
        )
        print(json.dumps(report, indent=2, default=str))
        if not report.get("ok"):
            truth_raw = report.get("truth")
            truth: dict[str, Any] = truth_raw if isinstance(truth_raw, dict) else {}
            mismatches = truth.get("mismatches") or []
            health = truth.get("data_health")
            status = health.get("status") if isinstance(health, dict) else None
            print(f"ERROR dashboard-check status={status} mismatches={mismatches}")
        return code
    if ns.command == "qualify":
        from rimplayer.qualification.commands import cmd_qualify

        return cmd_qualify(
            settings,
            ns.phase,
            resume=bool(getattr(ns, "resume", False)),
            repair=bool(getattr(ns, "repair", False)),
            configured_ai_mode=configured_ai_mode,
            scenario_name=getattr(ns, "scenario_name", None),
            days=getattr(ns, "days", None),
            live=bool(getattr(ns, "live", False)),
        )
    if ns.command == "diagnose":
        from rimplayer.diagnostic.commands import cmd_diagnose

        return cmd_diagnose(
            settings,
            ns.stage,
            resume=bool(getattr(ns, "resume", False)),
        )
    if ns.command == "capabilities":
        return cmd_capabilities(settings, ns.capabilities_command, ns)
    parser.error("unknown command")
    return 2
