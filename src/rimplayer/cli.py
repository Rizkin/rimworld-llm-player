from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rimplayer.arbiter import IntentArbiter
from rimplayer.bind_facts import bind_facts_from_probes, load_bind_facts, persist_bind_facts
from rimplayer.capabilities import (
    discover_readonly,
    extract_version,
)
from rimplayer.capability_catalog import write_catalogue
from rimplayer.config import AiMode, Settings, get_settings, reset_settings
from rimplayer.diagnostic.stages import STAGE_NAMES as DIAGNOSE_STAGES
from rimplayer.executor import ActionExecutor, ExecutorContext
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
from rimplayer.lifecycle import Lifecycle, LifecycleError
from rimplayer.logging import get_logger, setup_logging
from rimplayer.loop import GameLoop
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import ActionClass, ActionResult, Priority, SessionProvenance
from rimplayer.observer import Observer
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

    sub.add_parser("doctor", help="read-only connectivity and environment check")

    probe = sub.add_parser("probe", help="RIMAPI discovery")
    probe.add_argument("--live-write", action="store_true")
    probe.add_argument("--resume", action="store_true")

    sub.add_parser("observe", help="observer-only poll").add_argument(
        "--save",
        dest="save_name",
        default=None,
        help="checkpoint save name for XML seed/difficulty (never latest-save)",
    )

    smoke = sub.add_parser("smoke")
    smoke.add_argument(
        "suite",
        choices=[
            "lifecycle",
            "observer",
            "replay",
            "day0",
            "combat",
            "planner",
            "cloud",
            "hybrid",
            "regression",
            "random",
            "hierarchy",
        ],
    )
    smoke.add_argument("--cycles", type=int, default=3)
    smoke.add_argument("--days", type=int, default=1)
    smoke.add_argument(
        "--climates",
        nargs="+",
        choices=["temperate", "arid", "cold", "resource_constrained"],
        default=None,
        help="Gate 4 Day-0 climates. Default is temperate only.",
    )
    smoke.add_argument(
        "--tile",
        default=None,
        help="day0 suite: replay one specific start tile from the loaded world (autopilot on).",
    )

    peval = sub.add_parser("planner-eval")
    peval.add_argument("target", choices=["needle", "cloud", "compare"])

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
        help="full = preflight + reconcile + offline repo, then NOT_RUN stubs; or a single stage",
    )
    diagnose.add_argument(
        "--resume",
        action="store_true",
        help="resume LATEST incomplete diagnostic run instead of creating a new timestamp",
    )

    latency = sub.add_parser("latency", help="offline model latency benchmarks; does not call RIMAPI")
    latency_sub = latency.add_subparsers(dest="latency_command", required=True)
    latency_needle = latency_sub.add_parser("needle", help="real Needle 3 latency distribution")
    latency_needle.add_argument("--requests", type=int, default=500)
    latency_needle.add_argument("--warmup", type=int, default=20)
    latency_needle.add_argument("--seed", type=int, default=42)

    latency_openrouter = latency_sub.add_parser("openrouter", help="Commander OpenRouter latency distribution")
    latency_openrouter.add_argument("--requests", type=int, default=300)
    latency_openrouter.add_argument("--warmup", type=int, default=20)
    latency_openrouter.add_argument("--seed", type=int, default=42)
    latency_openrouter.add_argument("--max-cost-usd", type=float, default=5.0)

    latency_depth = latency_sub.add_parser(
        "needle-depth",
        help="paired Needle 3 20-layer vs 16-layer benchmark; does not call RIMAPI",
    )
    latency_depth.add_argument("--layers", type=int, nargs="+", default=[20, 16])
    latency_depth.add_argument("--cases", type=int, default=100)
    latency_depth.add_argument("--warmup", type=int, default=20)
    latency_depth.add_argument("--seed", type=int, default=42)
    latency_depth.add_argument("--dump-quality", action=argparse.BooleanOptionalAction, default=True)
    latency_depth.add_argument("--realistic-repeats", type=int, default=1)

    latency_opt = latency_sub.add_parser(
        "needle-opt",
        help="Needle 16L + compact context optimization bench; does not call RIMAPI",
    )
    latency_opt.add_argument("--cases", type=int, default=100)
    latency_opt.add_argument("--warmup", type=int, default=20)
    latency_opt.add_argument("--seed", type=int, default=42)

    caps = sub.add_parser("capabilities", help="classify the live endpoint dump; does not call RIMAPI")
    caps_sub = caps.add_subparsers(dest="capabilities_command", required=True)
    caps_sub.add_parser("discover", help="write action/observation catalogues from the endpoint dump")
    certify = caps_sub.add_parser("certify", help="record certification status; does not POST")
    certify.add_argument("--safe-only", action="store_true")

    kb = sub.add_parser("kb", help="knowledge corpus status/validate/compile/query/smoke; read-only")
    from rimplayer.knowledge.cli import register_kb_subcommands

    register_kb_subcommands(kb)

    rag = sub.add_parser("rag", help="hybrid RAG status/compile/query/eval/smoke; read-only")
    from rimplayer.knowledge.rag.cli import register_rag_subcommands

    register_rag_subcommands(rag)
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

    executor = ActionExecutor(transport, ledger, arbiter, verifier, observe)
    launcher = Launcher(settings)
    saves = SaveManager(ledger, settings)
    lifecycle = Lifecycle(transport, observer, executor, launcher, saves, settings)
    watchdog = Watchdog(launcher, observer, transport)
    analyst = MapAnalyst()
    return transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst


def _mod_active(mods: object, tokens: tuple[str, ...]) -> bool:
    blob = json.dumps(mods or {}).lower()
    return any(token in blob for token in tokens)


def doctor_rimapi_candidate_urls(configured_url: str) -> list[str]:
    """Probe order: configured RIMAPI_URL, then 127.0.0.1, [::1], localhost.

    Duplicates are skipped. The configured URL is never rewritten.
    """
    configured = configured_url.strip().rstrip("/")
    parsed = urlparse(configured)
    scheme = parsed.scheme or "http"
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    ordered = [
        configured,
        f"{scheme}://127.0.0.1:{port}",
        f"{scheme}://[::1]:{port}",
        f"{scheme}://localhost:{port}",
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for url in ordered:
        key = url.rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(url.rstrip("/"))
    return unique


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


async def cmd_doctor(settings: Settings) -> int:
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
    if payload["rimapi_status"] != "reachable":
        return 2
    if payload["harmony"] != "active" or payload["rimapi_mod"] != "active":
        return 2
    return 0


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
    executor = ActionExecutor(transport, ledger, arbiter, verifier, observe, context)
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
                    "body": {
                        "map_id": map_id,
                        "point_a": ga,
                        "point_b": gb,
                        "plant_def": "Plant_Potato",
                        "name": "probe_farm",
                    }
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
    except Exception:
        log.exception("controller crash")
        return 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_planner_eval(settings: Settings, target: str) -> int:
    from rimplayer.planner.eval import evaluate_needle, write_eval_artifacts

    out_dir = settings.artifacts_dir / "planner_eval"
    if target != "needle":
        payload = {"target": target, "ok": False, "reason": "not_this_gate", "live": False}
        print(json.dumps(payload, indent=2))
        return 0
    summary = await evaluate_needle(settings)
    write_eval_artifacts(summary, out_dir)
    printable = {key: value for key, value in summary.items() if key != "rows"}
    print(json.dumps(printable, indent=2, default=str))
    return 0 if summary.get("ok") else 2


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
    settings.ai_mode = AiMode.NONE
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = BenchmarkRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run(runs=runs, random_tiles=True, register_only=register_only)
        run_id = ledger.start_run(ai_mode=AiMode.NONE.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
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


async def cmd_smoke_observer(settings: Settings, days: int = 1) -> int:
    from rimplayer.observer_day import ObserverDayRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke observer: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "observer_day", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NONE
    transport, ledger, observer, executor, lifecycle, saves, _, _ = _runtime(settings)
    try:
        runner = ObserverDayRunner(observer, lifecycle, executor, saves, settings)
        report = await runner.run(days=max(1, days))
        run_id = ledger.start_run(ai_mode=AiMode.NONE.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "observer_day.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_replay(settings: Settings) -> int:
    from rimplayer.replay import ReplayRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke replay: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "replay", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NONE
    transport, ledger, observer, executor, lifecycle, saves, _, _ = _runtime(settings)
    try:
        runner = ReplayRunner(observer, lifecycle, executor, saves, ledger, settings)
        report = await runner.run()
        if report.get("run_id") is None:
            report["run_id"] = ledger.start_run(ai_mode=AiMode.NONE.value)
        write_run_report(str(report["run_id"]), report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "replay.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_day0(
    settings: Settings,
    days: int = 1,
    climates: tuple[str, ...] | None = None,
    tile: str | None = None,
) -> int:
    from rimplayer.day0_start import Day0StartRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke day0: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "day0", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NONE
    autopilot = days >= 3 or tile is not None
    chosen = climates or (("temperate", "arid", "cold") if autopilot else ("temperate",))
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = Day0StartRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        run_id = ledger.start_run(ai_mode=AiMode.NONE.value)
        runner.run_id = run_id
        executor.context.run_id = run_id
        report = await runner.run(
            days=max(1, days), climates=chosen, autopilot=autopilot, tile_id=tile
        )
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        if tile is not None:
            artifact = f"targeted_{tile}.json"
        else:
            artifact = "gate5.json" if autopilot else "day0.json"
        live_path = settings.artifacts_dir / "rimapi_live" / artifact
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_combat(settings: Settings) -> int:
    from rimplayer.combat_smoke import CombatSmokeRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke combat: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "combat", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NONE
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = CombatSmokeRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run()
        run_id = ledger.start_run(ai_mode=AiMode.NONE.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "combat.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_planner(settings: Settings) -> int:
    from rimplayer.planner_smoke import PlannerSmokeRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke planner: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "planner", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NEEDLE
    settings.cloud_enabled = False
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = PlannerSmokeRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run()
        run_id = ledger.start_run(ai_mode=AiMode.NEEDLE.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "planner.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_cloud(settings: Settings) -> int:
    from rimplayer.cloud_smoke import CloudSmokeRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke cloud: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "cloud", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.CLOUD
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = CloudSmokeRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run()
        run_id = ledger.start_run(ai_mode=AiMode.CLOUD.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "cloud.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_hybrid(settings: Settings) -> int:
    from rimplayer.hybrid_smoke import HybridSmokeRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke hybrid: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "hybrid", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.HYBRID
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = HybridSmokeRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run()
        run_id = ledger.start_run(ai_mode=AiMode.HYBRID.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "hybrid.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_regression(settings: Settings) -> int:
    from rimplayer.regression_smoke import RegressionSmokeRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke regression: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "regression", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NONE
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = RegressionSmokeRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run()
        run_id = ledger.start_run(ai_mode=AiMode.NONE.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "regression.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_random(settings: Settings) -> int:
    from rimplayer.random_smoke import RandomSmokeRunner

    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke random: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(json.dumps({"suite": "random", "ok": False, "reason": str(exc)}, indent=2))
        return 2
    settings.ai_mode = AiMode.NONE
    transport, ledger, observer, executor, lifecycle, saves, _, analyst = _runtime(settings)
    try:
        runner = RandomSmokeRunner(observer, lifecycle, executor, saves, ledger, analyst, settings)
        report = await runner.run()
        run_id = ledger.start_run(ai_mode=AiMode.NONE.value)
        report["run_id"] = run_id
        write_run_report(run_id, report, settings)
        live_path = settings.artifacts_dir / "rimapi_live" / "random.json"
        live_path.parent.mkdir(parents=True, exist_ok=True)
        live_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report, indent=2, default=str))
        return 0 if report.get("ok") else 2
    finally:
        await transport.aclose()
        ledger.close()


async def cmd_smoke_hierarchy(settings: Settings) -> int:
    """Bounded all-layer acceptance harness. Always writes its run artifact."""
    from uuid import uuid4

    from rimplayer.demo_start import ensure_playing_colony
    from rimplayer.planner.cloud_preflight import hierarchy_cloud_preflight
    from rimplayer.qualification.hierarchy import (
        _evaluate,
        is_disqualified_pass_evidence,
        smoke_rag_settings,
    )

    # Force smoke RAG: Grand/Commander SHADOW, Needle OFF, vector OFF (not .env).
    settings = settings.model_copy(update=smoke_rag_settings())

    artifact_run_id = str(uuid4())
    artifact: dict[str, Any] = {
        "run_id": artifact_run_id,
        "timeline_id": None,
        "start_tick": None,
        "end_tick": None,
        "intervals": {"grand_days": 2, "strategist_days": 1, "needle_hours": 6},
        "grand_boundaries": [],
        "grand_start": 0,
        "grand_completed": 0,
        "grand_provider_success": False,
        "grand_fallbacks": 0,
        "strategist_boundaries": [],
        "strategist_start": 0,
        "strategist_completed": 0,
        "strategist_provider_success": False,
        "strategist_fallbacks": 0,
        "schema_repairs": {"attempted": 0, "failed": 0},
        "needle_runtime": None,
        "needle_scheduled_calls": 0,
        "needle_event_calls": 0,
        "needle_complete_calls": 0,
        "needle_real_calls": 0,
        "needle_fallback_calls": 0,
        "needle_empty_calls": 0,
        "needle_escalation_calls": 0,
        "needle_coalesced_calls": 0,
        "shared_expected": 1,
        "shared_completed": 0,
        "pause": 0,
        "resume": 0,
        "dialogs": {},
        "unknown": 0,
        "alerts": {},
        "actions": {},
        "planner_decisions": 0,
        "rag_grand_rows": 0,
        "rag_commander_rows": 0,
        "ok": False,
        "failure_reasons": [],
    }
    path = settings.artifacts_dir / "rimapi_live" / f"hierarchy_smoke_{artifact_run_id}.json"
    parts: tuple[Any, ...] | None = None
    try:
        if settings.ai_mode == AiMode.NONE:
            artifact["failure_reasons"].append("ALL_LAYER_SMOKE_INVALID_CONFIGURATION")
            return 2
        preflight = await hierarchy_cloud_preflight(settings)
        artifact["cloud_preflight"] = preflight
        if not preflight.get("ok"):
            artifact["failure_reasons"].append("ALL_LAYER_SMOKE_CLOUD_PREFLIGHT_FAILED")
            return 2
        parts = _runtime(settings)
        transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = parts
        executor.context.pause_allowed = True
        prepared = await ensure_playing_colony(
            observer,
            lifecycle,
            saves,
            executor,
            force_new=True,
        )
        artifact["prepared"] = prepared
        if not prepared.get("ok"):
            artifact["failure_reasons"].append(str(prepared.get("reason") or "prepare_failed"))
            return 2
        loop = GameLoop(observer, executor, lifecycle, saves, ledger, watchdog, analyst, settings)
        payload = await loop.run(max_days=3)
        artifact_run_id = str(payload.get("run_id") or artifact_run_id)
        if is_disqualified_pass_evidence(artifact_run_id):
            artifact["failure_reasons"].append("HISTORICAL_FAIL_RUN_NOT_PASS_EVIDENCE")
            artifact["run_id"] = artifact_run_id
            return 2
        artifact.update(
            run_id=artifact_run_id,
            timeline_id=payload.get("timeline_id"),
            start_tick=payload.get("start_tick"),
            end_tick=payload.get("end_tick"),
            dialogs=payload.get("blocking_dialogs") or {},
            alerts=payload.get("alerts") or {},
        )
        epoch = payload.get("strategic_epochs") or {}
        grand = payload.get("grand_strategy") or {}
        needle = payload.get("needle_schedule") or {}
        artifact.update(
            grand_start=grand.get("grand_calls", 0),
            grand_completed=grand.get("grand_scheduled", 0) + grand.get("grand_event", 0),
            grand_provider_success=grand.get("status_label") == "ACTIVE",
            grand_fallbacks=grand.get("failures", 0),
            strategist_start=epoch.get("epochs_started", 0),
            strategist_completed=epoch.get("epochs_completed", 0),
            strategist_provider_success=epoch.get("commander_status") == "OK",
            strategist_fallbacks=epoch.get("commander_failures", 0),
            needle_runtime=epoch.get("needle_runtime"),
            needle_scheduled_calls=needle.get("scheduled_calls", 0),
            needle_event_calls=needle.get("event_calls", 0),
            needle_complete_calls=epoch.get("real_needle_calls", 0)
            + epoch.get("heuristic_fallback_calls", 0),
            needle_real_calls=epoch.get("real_needle_calls", 0),
            needle_fallback_calls=epoch.get("heuristic_fallback_calls", 0),
            needle_empty_calls=epoch.get("needle_empty_calls", 0),
            needle_escalation_calls=epoch.get("needle_escalations", 0),
            needle_coalesced_calls=needle.get("coalesced_events", 0),
            pause=grand.get("pause_calls", 0),
            resume=grand.get("resume_calls", 0),
        )
        artifact["schema_repairs"] = {
            "attempted": epoch.get("schema_repair_attempted", 0),
            "failed": epoch.get("schema_repair_failed", 0),
        }
        planner_decisions = 0
        rag_grand_rows = 0
        rag_commander_rows = 0
        rag_needle_injected = 0
        row = ledger._conn.execute(
            "SELECT COUNT(*) AS n FROM planner_decisions WHERE run_id = ?",
            (artifact_run_id,),
        ).fetchone()
        planner_decisions = int(row["n"]) if row is not None else 0
        for rag_row in ledger.rag_retrievals(artifact_run_id, limit=500):
            layer = str(rag_row.get("layer") or "").lower()
            mode = str(rag_row.get("rag_mode") or "").lower()
            injected = int(rag_row.get("context_injected") or 0)
            if layer == "grand" and mode == "shadow":
                rag_grand_rows += 1
            elif layer == "commander" and mode == "shadow":
                rag_commander_rows += 1
            elif layer == "needle" and injected:
                rag_needle_injected += 1
        artifact.update(
            planner_decisions=planner_decisions,
            rag_grand_rows=rag_grand_rows,
            rag_commander_rows=rag_commander_rows,
        )
        start_tick = payload.get("start_tick")
        end_tick = payload.get("end_tick")
        ok, reasons, metrics = _evaluate(
            ai_mode=settings.ai_mode.value,
            grand=grand if isinstance(grand, dict) else {},
            epoch=epoch if isinstance(epoch, dict) else {},
            needle=needle if isinstance(needle, dict) else {},
            dialogs=artifact["dialogs"] if isinstance(artifact["dialogs"], dict) else {},
            grand_real=1 if artifact.get("grand_provider_success") else 0,
            commander_real=1 if artifact.get("strategist_provider_success") else 0,
            start_tick=int(start_tick) if start_tick is not None else None,
            end_tick=int(end_tick) if end_tick is not None else None,
            planner_decisions=planner_decisions,
            run_id=artifact_run_id,
            rag_grand_rows=rag_grand_rows,
            rag_commander_rows=rag_commander_rows,
            rag_needle_injected=rag_needle_injected,
        )
        artifact["metrics"] = metrics
        artifact["failure_reasons"] = list(reasons)
        if artifact["needle_complete_calls"] < 1 and "NEEDLE_NOT_CALLED" not in artifact["failure_reasons"]:
            artifact["failure_reasons"].append("NEEDLE_NOT_CALLED")
        artifact["shared_completed"] = metrics.get("shared_boundaries_completed", 0)
        artifact["ok"] = bool(ok) and not artifact["failure_reasons"]
        if not ok:
            for reason in reasons:
                if reason not in artifact["failure_reasons"]:
                    artifact["failure_reasons"].append(reason)
            artifact["ok"] = False
        return 0 if artifact["ok"] else 2
    except Exception as exc:
        log.exception("hierarchy smoke failed")
        artifact["failure_reasons"].append(f"{type(exc).__name__}: {exc}"[:500])
        return 2
    finally:
        final_path = settings.artifacts_dir / "rimapi_live" / f"hierarchy_smoke_{artifact_run_id}.json"
        final_path.parent.mkdir(parents=True, exist_ok=True)
        final_path.write_text(json.dumps(artifact, indent=2, default=str), encoding="utf-8")
        if final_path != path and path.exists():
            path.unlink()
        if parts is not None:
            await parts[0].aclose()
            parts[1].close()


async def cmd_smoke(
    settings: Settings,
    suite: str,
    cycles: int = 3,
    days: int = 1,
    climates: tuple[str, ...] | None = None,
    tile: str | None = None,
) -> int:
    if suite == "observer":
        return await cmd_smoke_observer(settings, days)
    if suite == "replay":
        return await cmd_smoke_replay(settings)
    if suite == "day0":
        return await cmd_smoke_day0(settings, days, climates, tile=tile)
    if suite == "combat":
        return await cmd_smoke_combat(settings)
    if suite == "planner":
        return await cmd_smoke_planner(settings)
    if suite == "cloud":
        return await cmd_smoke_cloud(settings)
    if suite == "hybrid":
        return await cmd_smoke_hybrid(settings)
    if suite == "regression":
        return await cmd_smoke_regression(settings)
    if suite == "random":
        return await cmd_smoke_random(settings)
    if suite == "hierarchy":
        from rimplayer.qualification.hierarchy import smoke_rag_settings

        smoke_settings = settings.model_copy(
            update={
                "ai_mode": AiMode.HYBRID,
                "grand_strategy_days": 2,
                "strategic_epoch_days": 1.0,
                "needle_interval_hours": 6.0,
                **smoke_rag_settings(),
            }
        )
        return await cmd_smoke_hierarchy(smoke_settings)
    if suite != "lifecycle":
        print(json.dumps({"suite": suite, "status": "not_this_gate", "live": False}))
        return 0
    savedata = settings.isolated_savedata_dir()
    if not is_bot_disposable_session(savedata):
        print("refusing smoke lifecycle: isolated session_provenance=BOT_DISPOSABLE_TEST is missing")
        return 2
    requested = max(1, cycles)
    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        print(
            json.dumps(
                {
                    "suite": suite,
                    "requested_cycles": requested,
                    "completed_cycles": 0,
                    "successful_cycles": 0,
                    "ok": False,
                    "reason": str(exc),
                },
                indent=2,
                default=str,
            )
        )
        return 2
    transport, ledger, _, executor, lifecycle, saves, _, _ = _runtime(settings)
    run_id = ledger.start_run(ai_mode=settings.ai_mode.value)
    saves.run_id = run_id
    timeline = ledger.start_timeline(run_id)
    saves.timeline_id = timeline
    executor.context.run_id = run_id
    executor.context.timeline_id = timeline
    reports: list[dict[str, object]] = []
    try:
        for index in range(requested):
            try:
                report = await lifecycle.run_gate1_cycle(cycle=index + 1)
            except (LifecycleError, LaunchError) as exc:
                report = {"cycle": index + 1, "ok": False, "reason": str(exc)}
            reports.append(report)
            if not report.get("ok"):
                break
        completed = len(reports)
        successful = sum(1 for item in reports if item.get("ok"))
        configuration_accepted = bool(reports) and all(
            item.get("configuration_accepted") for item in reports
        )
        summary = {
            "suite": suite,
            "requested_cycles": requested,
            "completed_cycles": completed,
            "successful_cycles": successful,
            "ok": requested == completed == successful,
            "configuration_accepted": configuration_accepted,
            "cycles": reports,
        }
        print(json.dumps(summary, indent=2, default=str))
        return 0 if summary["ok"] else 2
    finally:
        await transport.aclose()
        ledger.close()


def cmd_latency(settings: Settings, ns: argparse.Namespace) -> int:
    if ns.warmup < 0:
        print("warmup must be >= 0", flush=True)
        return 2
    if ns.latency_command == "needle":
        if ns.requests <= 0 or ns.requests % 5 != 0:
            print("requests must be a positive multiple of 5", flush=True)
            return 2
        from rimplayer.latency.runner import run_needle_benchmark

        return run_needle_benchmark(
            settings,
            requests=ns.requests,
            warmup=ns.warmup,
            seed=ns.seed,
        )
    if ns.latency_command == "openrouter":
        if ns.requests <= 0 or ns.requests % 10 != 0:
            print("requests must be a positive multiple of 10", flush=True)
            return 2
        if ns.max_cost_usd <= 0:
            print("max-cost-usd must be positive", flush=True)
            return 2
        from rimplayer.latency.openrouter_runner import run_openrouter_benchmark

        return asyncio.run(
            run_openrouter_benchmark(
                settings,
                requests=ns.requests,
                warmup=ns.warmup,
                seed=ns.seed,
                max_cost_usd=ns.max_cost_usd,
            )
        )
    if ns.latency_command == "needle-depth":
        if ns.cases <= 0:
            print("cases must be positive", flush=True)
            return 2
        if ns.realistic_repeats <= 0:
            print("realistic-repeats must be positive", flush=True)
            return 2
        from rimplayer.latency.depth import run_needle_depth_benchmark

        return run_needle_depth_benchmark(
            settings,
            layers=[int(item) for item in ns.layers],
            cases=ns.cases,
            warmup=ns.warmup,
            seed=ns.seed,
            dump_quality=bool(ns.dump_quality),
            realistic_repeats=ns.realistic_repeats,
        )
    if ns.latency_command == "needle-opt":
        if ns.cases <= 0:
            print("cases must be positive", flush=True)
            return 2
        from rimplayer.latency.optimization import run_needle_optimization_benchmark

        return run_needle_optimization_benchmark(
            settings,
            cases=ns.cases,
            warmup=ns.warmup,
            seed=ns.seed,
        )
    print("unknown latency command", flush=True)
    return 2


def cmd_capabilities(settings: Settings, capabilities_command: str, ns: argparse.Namespace) -> int:
    """Classify the saved live endpoint dump. Never calls RIMAPI and never POSTs."""
    if capabilities_command == "certify" and not getattr(ns, "safe_only", False):
        log.error("capabilities certify refuses to run without --safe-only")
        return 2
    dump = settings.artifacts_dir / "rimapi_live" / "endpoints.json"
    if not dump.is_file():
        log.error("endpoint dump missing: %s", dump)
        return 2
    catalogue = write_catalogue(
        settings.artifacts_dir,
        dump,
        matrix_path=Path("CAPABILITY_MATRIX.md"),
    )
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
        return asyncio.run(cmd_doctor(settings))
    if ns.command == "probe":
        return asyncio.run(cmd_probe(settings, ns.live_write, ns.resume))
    if ns.command == "observe":
        return asyncio.run(cmd_observe(settings, ns.save_name))
    if ns.command == "smoke":
        return asyncio.run(
            cmd_smoke(
                settings,
                ns.suite,
                ns.cycles,
                ns.days,
                tuple(ns.climates) if ns.climates else None,
                tile=getattr(ns, "tile", None),
            )
        )
    if ns.command == "planner-eval":
        return asyncio.run(cmd_planner_eval(settings, ns.target))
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
    if ns.command == "latency":
        return cmd_latency(settings, ns)
    if ns.command == "capabilities":
        return cmd_capabilities(settings, ns.capabilities_command, ns)
    if ns.command == "kb":
        from rimplayer.knowledge.cli import cmd_kb

        return cmd_kb(ns, settings)
    if ns.command == "rag":
        from rimplayer.knowledge.rag.cli import cmd_rag

        return cmd_rag(ns, settings)
    parser.error("unknown command")
    return 2
