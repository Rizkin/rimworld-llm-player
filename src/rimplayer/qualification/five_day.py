"""Phase 21 five-day qualification: 4–6 production-cadence colonies.

Requires dlc OFFLINE_PASS+ (and prior live gates). Fresh isolated colonies only.
Production cadence Grand 10d / Strategist 2d / Needle 6h (not compressed hierarchy).
max_days=5 per colony. No gameplay rerolls; every attempt is counted.
Gameplay loss is not a controller failure. No Devquick. No Gate 9B claim.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path
from typing import Any

from rimplayer.config import AiMode, Settings
from rimplayer.demo_start import newest_seeded_save, played_requested_days
from rimplayer.intents import intent
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pid,
    rimworld_pids,
)
from rimplayer.lifecycle import SimulationStalledError
from rimplayer.loop import GameLoop
from rimplayer.map_analyst import MapAnalyst
from rimplayer.models import (
    ActionClass,
    ActionResult,
    EngineeringFailure,
    GameplayOutcome,
    Priority,
)
from rimplayer.planner.cloud_preflight import hierarchy_cloud_preflight
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import _build_runtime, probe_bridge_health
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.state import pawn_need
from rimplayer.terminal import build_stall_closeout, lifecycle_incident_id
from rimplayer.tile_select import GATE4_CLIMATES, RANDOM_CLIMATES, pick_random_tiles, pick_start_tiles

PHASE_DIR = "21_qualification"
MAX_DAYS = 5
GRAND_DAYS = 10
STRATEGIST_DAYS = 2.0
NEEDLE_HOURS = 6.0
DEFAULT_PLANNED_RUNS = 6
PLAY_SPEED = 3

# Failures that stop the campaign (controller-critical). Gameplay wipe is not here.
CONTROLLER_CRITICAL = frozenset(
    {
        EngineeringFailure.CONTROLLER_CRASH.value,
        EngineeringFailure.RIMWORLD_CRASH.value,
        EngineeringFailure.RIMAPI_FAILURE.value,
        EngineeringFailure.MOD_CONFIGURATION_FAILURE.value,
        EngineeringFailure.LIFECYCLE_BLOCK.value,
        EngineeringFailure.UNHANDLED_DIALOG.value,
        EngineeringFailure.ENGINEERING_SIMULATION_STALLED.value,
        EngineeringFailure.SAVE_FAILURE.value,
        EngineeringFailure.SAVE_RECOVERY_FAILURE.value,
        "ISOLATION_REQUIRED",
        "USER_PROFILE_REFUSED",
        "LAUNCH_CONFIG",
        "CLOUD_PREFLIGHT_FAILED",
        "BRIDGE_HEALTH",
        "DUPLICATE_RIMWORLD",
        "PREPARE_FAILED",
        "START_GAME_FAILED",
        "MISSING_TILES",
        "WALL_TIMEOUT_CONTROLLER",
    }
)


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def _as_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def _rss_cpu() -> dict[str, float | None]:
    try:
        import psutil  # type: ignore[import-untyped]

        proc = psutil.Process()
        rss_mb = float(proc.memory_info().rss) / (1024.0 * 1024.0)
        cpu = float(proc.cpu_percent(interval=0.05))
        return {"rss_mb": round(rss_mb, 1), "cpu_percent": round(cpu, 1)}
    except Exception:  # noqa: BLE001 — optional metric
        return {"rss_mb": None, "cpu_percent": None}


def _avg_mood(pawns: list[Any]) -> float | None:
    values: list[float] = []
    for pawn in pawns:
        if not isinstance(pawn, dict):
            continue
        mood = pawn_need(pawn, "mood")
        if mood is not None:
            values.append(mood)
    if not values:
        return None
    return round(sum(values) / len(values), 3)


def build_assignments(
    grid: object,
    rng: random.Random,
    *,
    planned: int = DEFAULT_PLANNED_RUNS,
) -> list[dict[str, Any]]:
    """temperate/arid/cold/resource_constrained, then random #1/#2 if planned>=5/6."""
    n = max(4, min(6, planned))
    gate4 = pick_start_tiles(grid)
    assignments: list[dict[str, Any]] = []
    used: set[str] = set()
    for index, climate in enumerate(GATE4_CLIMATES):
        tile = gate4.get(climate)
        if tile is None:
            continue
        tile_id = str(tile["id"])
        used.add(tile_id)
        assignments.append(
            {
                "index": index,
                "climate": climate,
                "slot": climate,
                "tile_id": tile_id,
                "biome": tile.get("biome"),
                "temperature": tile.get("temperature"),
                "rainfall": tile.get("rainfall"),
                "hilliness": tile.get("hilliness"),
                "match": "gate4",
            }
        )
    if len(assignments) < 4:
        return assignments
    if n <= 4:
        return assignments[:n]
    random_picked = pick_random_tiles(grid, rng, climates=RANDOM_CLIMATES)
    extras = 0
    for climate, tile in random_picked.items():
        if extras >= n - 4:
            break
        tile_id = str(tile["id"])
        if tile_id in used:
            continue
        used.add(tile_id)
        extras += 1
        assignments.append(
            {
                "index": 3 + extras,
                "climate": climate,
                "slot": f"random_{extras}",
                "tile_id": tile_id,
                "biome": tile.get("biome"),
                "temperature": tile.get("temperature"),
                "rainfall": tile.get("rainfall"),
                "hilliness": tile.get("hilliness"),
                "match": "random",
            }
        )
    return assignments


def _query_action_stats(ledger: Any, run_id: str) -> dict[str, Any]:
    with ledger._lock:
        rows = ledger._conn.execute(
            "SELECT kind, result, args_json, source FROM actions WHERE run_id = ?",
            (run_id,),
        ).fetchall()
    total = len(rows)
    failures = 0
    drafts = 0
    undrafts = 0
    by_result: dict[str, int] = {}
    for row in rows:
        kind = str(row["kind"] or "")
        result = str(row["result"] or "")
        by_result[result] = by_result.get(result, 0) + 1
        if result in {
            ActionResult.REJECTED.value,
            ActionResult.FAILED_VERIFIED.value,
            ActionResult.TIMED_OUT.value,
            ActionResult.UNKNOWN_RESULT.value,
            ActionResult.CIRCUIT_OPEN.value,
        }:
            failures += 1
        if kind == "set_draft":
            try:
                args = json.loads(row["args_json"] or "{}")
            except json.JSONDecodeError:
                args = {}
            body = args.get("body") if isinstance(args, dict) else {}
            body = body if isinstance(body, dict) else {}
            if body.get("is_drafted") is True:
                drafts += 1
            elif body.get("is_drafted") is False:
                undrafts += 1
    return {
        "actions_total": total,
        "executor_failures": failures,
        "draft_posts": drafts,
        "undraft_posts": undrafts,
        "result_counts": by_result,
    }


def _query_planner_tools(ledger: Any, run_id: str) -> dict[str, Any]:
    with ledger._lock:
        rows = ledger._conn.execute(
            "SELECT proposal_json, result, rejected_json FROM planner_decisions WHERE run_id = ?",
            (run_id,),
        ).fetchall()
    offered = 0
    selected = 0
    executed = 0
    verified = 0
    for row in rows:
        try:
            proposal = json.loads(row["proposal_json"] or "{}")
        except json.JSONDecodeError:
            proposal = {}
        if not isinstance(proposal, dict):
            continue
        tools = proposal.get("proposals") or proposal.get("tools") or proposal.get("selected_tools")
        if isinstance(tools, list):
            selected += len(tools)
            offered += len(tools)
        elif proposal.get("tool"):
            selected += 1
            offered += 1
        result = str(row["result"] or "")
        if result in {
            ActionResult.SUCCESS.value,
            ActionResult.ACCEPTED_PENDING.value,
            ActionResult.ALREADY_SATISFIED.value,
            "accepted",
            "executed",
        }:
            executed += 1
        if result in {ActionResult.SUCCESS.value, "verified", ActionResult.ALREADY_SATISFIED.value}:
            verified += 1
        try:
            rejected = json.loads(row["rejected_json"] or "[]")
        except json.JSONDecodeError:
            rejected = []
        if isinstance(rejected, list):
            offered += len(rejected)
    return {
        "needle_tools_offered": offered,
        "needle_tools_selected": selected,
        "needle_tools_executed": executed,
        "needle_tools_verified": verified,
        "planner_decisions": len(rows),
    }


def _query_cloud_cost(ledger: Any, run_id: str) -> dict[str, Any]:
    with ledger._lock:
        rows = ledger._conn.execute(
            "SELECT record_json FROM grand_strategy_reviews WHERE run_id = ?",
            (run_id,),
        ).fetchall()
    costs: list[float] = []
    latencies: list[float] = []
    for row in rows:
        try:
            record = json.loads(row["record_json"] or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        cost = record.get("cost_usd")
        if isinstance(cost, int | float):
            costs.append(float(cost))
        latency = record.get("latency_ms")
        if isinstance(latency, int | float):
            latencies.append(float(latency))
    return {
        "grand_reviews": len(rows),
        "cloud_cost_usd": round(sum(costs), 6) if costs else None,
        "cloud_latency_ms_mean": round(sum(latencies) / len(latencies), 1) if latencies else None,
    }


def _save_counts(ledger: Any, run_id: str) -> dict[str, Any]:
    with ledger._lock:
        rows = ledger._conn.execute(
            "SELECT verified FROM save_checkpoints WHERE run_id = ?",
            (run_id,),
        ).fetchall()
    verified = sum(1 for row in rows if int(row["verified"] or 0) == 1)
    return {"saves_total": len(rows), "saves_verified": verified}


def classify_colony_row(row: dict[str, Any]) -> dict[str, Any]:
    """Separate gameplay outcomes from controller/engineering failures."""
    failure_class = str(row.get("failure_class") or "")
    if failure_class in CONTROLLER_CRITICAL:
        return {
            "bucket": "controller_failure",
            "outcome": failure_class,
            "failure": failure_class,
            "controller_critical": True,
            "gameplay_loss": False,
        }
    pop_end = _as_int(row.get("population_end"))
    pop_start = _as_int(row.get("population_start"))
    days_played = _as_int(row.get("days_played"))
    max_days = _as_int(row.get("max_days"), MAX_DAYS)
    controller = bool(
        row.get("controller_crash")
        or row.get("rimworld_crash")
        or row.get("unhandled_dialog")
        or row.get("save_failure")
        or (_as_int(row.get("parser_errors")) > 0 and pop_end <= 0 and days_played < max_days)
    )
    if controller:
        failure = (
            failure_class
            or (
                EngineeringFailure.CONTROLLER_CRASH.value
                if row.get("controller_crash")
                else EngineeringFailure.RIMWORLD_CRASH.value
                if row.get("rimworld_crash")
                else EngineeringFailure.RIMAPI_FAILURE.value
                if _as_int(row.get("parser_errors")) > 0
                else EngineeringFailure.OTHER_CLASSIFIED.value
            )
        )
        return {
            "bucket": "controller_failure",
            "outcome": failure,
            "failure": failure,
            "controller_critical": True,
            "gameplay_loss": False,
        }
    if pop_end <= 0:
        return {
            "bucket": "gameplay_loss",
            "outcome": GameplayOutcome.COLONY_WIPE.value,
            "failure": EngineeringFailure.COLONY_WIPE.value,
            "controller_critical": False,
            "gameplay_loss": True,
        }
    if days_played >= max_days and pop_end > 0:
        food_end = _as_float(row.get("food_end")) or 0.0
        outcome = (
            GameplayOutcome.HEALTHY_COLONY_PASS.value
            if food_end >= 1.0 and pop_end >= pop_start
            else GameplayOutcome.SURVIVAL_PASS.value
        )
        return {
            "bucket": "gameplay_pass",
            "outcome": outcome,
            "failure": None,
            "controller_critical": False,
            "gameplay_loss": False,
            "population_delta": pop_end - pop_start,
        }
    return {
        "bucket": "incomplete_attempt",
        "outcome": "INCOMPLETE",
        "failure": failure_class or None,
        "controller_critical": False,
        "gameplay_loss": False,
    }


def _five_day_report_md(summary: dict[str, Any]) -> str:
    runs_raw = summary.get("runs")
    runs: list[Any] = runs_raw if isinstance(runs_raw, list) else []
    lines = [
        "# Five-day qualification",
        "",
        f"- ok: `{str(summary.get('ok')).lower()}`",
        f"- result_level: `{summary.get('result_level')}`",
        f"- campaign_status: `{summary.get('campaign_status')}`",
        f"- failure_class: `{summary.get('failure_class')}`",
        f"- planned_runs: `{summary.get('planned_runs')}`",
        f"- completed_runs: `{summary.get('completed_runs')}`",
        f"- controller_failures: `{summary.get('controller_failures')}`",
        f"- gameplay_losses: `{summary.get('gameplay_losses')}`",
        f"- gameplay_passes: `{summary.get('gameplay_passes')}`",
        (
            f"- cadence: Grand {GRAND_DAYS}d / Strategist {STRATEGIST_DAYS}d / "
            f"Needle {NEEDLE_HOURS}h / max {MAX_DAYS}d (production, not compressed)"
        ),
        f"- ai_mode: `{summary.get('ai_mode')}`",
        f"- god_mode: `{summary.get('god_mode')}`",
        f"- devquick: `{summary.get('devquick')}`",
        "",
        "## Colonies",
        "",
    ]
    for row in runs:
        if not isinstance(row, dict):
            continue
        classification = _as_dict(row.get("classification"))
        lines.append(
            f"- `{row.get('slot')}` climate=`{row.get('climate')}` "
            f"tile=`{row.get('tile_id')}` bucket=`{classification.get('bucket')}` "
            f"outcome=`{classification.get('outcome')}` "
            f"pop={row.get('population_start')}→{row.get('population_end')} "
            f"days={row.get('days_played')}"
        )
    lines.extend(
        [
            "",
            "Gameplay loss is not a controller failure. READY_FOR_GATE_9B remains false.",
            "Next: generate FINAL_REPORT / GATE9B_READINESS (PENDING-14); do not invent readiness.",
            "",
        ]
    )
    return "\n".join(lines)


async def _prepare_world(
    observer: Any,
    life: Any,
    saves: Any,
) -> dict[str, Any]:
    await life.attach_or_cold_start()
    await life.wait_for_api()
    playable = await observer.wait_until_playable(
        timeout=15.0, lifecycle=False, raise_on_timeout=False
    )
    if not playable:
        await saves.load("rimplayer_A", life.executor)
        await life._wait_map_loaded()
    await observer.poll_fast()
    if not observer.state.world_seed:
        seeded = newest_seeded_save(saves.save_dir())
        if seeded is not None:
            observer.bind_save_config(seeded)
    await observer.poll_config()
    seed = observer.state.world_seed
    if not seed:
        return {"ok": False, "reason": "missing_world_seed"}
    grid = await observer.transport.request("GET", "/api/v1/world/grid")
    payload = grid.envelope.data if grid.envelope else None
    return {"ok": True, "world_seed": seed, "grid": payload}


async def _start_climate_colony(
    *,
    observer: Any,
    life: Any,
    executor: Any,
    world_seed: str,
    tile_id: str,
    climate: str,
) -> dict[str, Any]:
    start_result = await life.start_new_colony(world_seed=world_seed, starting_tile=tile_id)
    row: dict[str, Any] = {
        "ok": False,
        "start_result": start_result.value,
        "tile_id": tile_id,
        "climate": climate,
        "world_seed": world_seed,
    }
    if start_result != ActionResult.SUCCESS:
        row["reason"] = (
            "start_game_dialog" if start_result == ActionResult.REJECTED else "start_game_failed"
        )
        row["failure_class"] = "START_GAME_FAILED"
        return row
    state = await observer.poll_fast()
    await observer.poll_config()
    pid = rimworld_pid()
    if pid is None or not state.observation.bound_to(pid):
        row["reason"] = "stale_pid_at_baseline"
        row["failure_class"] = EngineeringFailure.RIMWORLD_CRASH.value
        return row
    if state.derived.living_colonists <= 0:
        row["reason"] = "startup_population"
        row["failure_class"] = "START_GAME_FAILED"
        return row
    await executor.execute(
        intent(
            source="qualify_five_day",
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": PLAY_SPEED}},
            created_game_tick=state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"qualify:five-day:speed:{climate}:{tile_id}:{PLAY_SPEED}",
        )
    )
    row.update(
        ok=True,
        population_start=state.derived.living_colonists,
        game_tick=state.game_tick,
        day_start=state.day,
        medicine_start=state.derived.medicine,
        food_start=state.derived.food_days,
        power_start=state.derived.power_margin,
        mood_start=_avg_mood(list(state.pawns)),
    )
    return row


async def _run_one_colony(
    *,
    settings: Settings,
    observer: Any,
    life: Any,
    ledger: Any,
    saves: Any,
    watchdog: Any,
    analyst: MapAnalyst,
    assignment: dict[str, Any],
    world_seed: str,
    phase_root: Path,
) -> dict[str, Any]:
    index = _as_int(assignment.get("index"))
    climate = str(assignment.get("climate") or "unknown")
    slot = str(assignment.get("slot") or climate)
    tile_id = str(assignment.get("tile_id") or "")
    colony_dir = phase_root / f"run_{index:02d}_{slot}"
    colony_dir.mkdir(parents=True, exist_ok=True)

    row: dict[str, Any] = {
        "ok": False,
        "index": index,
        "climate": climate,
        "slot": slot,
        "tile_id": tile_id,
        "max_days": MAX_DAYS,
        "intervals": {
            "grand_days": GRAND_DAYS,
            "strategist_days": STRATEGIST_DAYS,
            "needle_hours": NEEDLE_HOURS,
        },
        "god_mode": False,
        "devquick": False,
    }
    started = time.time()
    transport = observer.transport
    transport.reset_request_stats()
    life.executor.mutation_attempts = 0
    rss_start = _rss_cpu()

    prepared = await _start_climate_colony(
        observer=observer,
        life=life,
        executor=life.executor,
        world_seed=world_seed,
        tile_id=tile_id,
        climate=climate,
    )
    (colony_dir / "prepared.json").write_text(
        json.dumps(prepared, indent=2), encoding="utf-8"
    )
    if not prepared.get("ok"):
        row.update(prepared)
        row["elapsed_s"] = round(time.time() - started, 3)
        row["classification"] = classify_colony_row(row)
        (colony_dir / "summary.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
        return row

    loop = GameLoop(
        observer,
        life.executor,
        life,
        saves,
        ledger,
        watchdog,
        analyst,
        settings,
    )
    try:
        payload = await loop.run(max_days=MAX_DAYS)
    except SimulationStalledError as exc:
        closeout = build_stall_closeout(
            exc,
            run_id=loop.run_id,
            incident_id=lifecycle_incident_id(life),
            telemetry=dict(life.last_recovery_telemetry),
        )
        row.update(
            {
                "failure_class": closeout["run_outcome"],
                "reason": closeout["run_outcome"],
                "engineering_closeout": closeout,
                "population_start": prepared.get("population_start"),
                "population_end": observer.state.derived.living_colonists,
                "elapsed_s": round(time.time() - started, 3),
            }
        )
        row["classification"] = classify_colony_row(row)
        (colony_dir / "summary.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
        return row
    except Exception as exc:  # noqa: BLE001 — count attempt, classify controller
        row.update(
            {
                "failure_class": EngineeringFailure.CONTROLLER_CRASH.value,
                "reason": f"{type(exc).__name__}: {exc}"[:500],
                "controller_crash": True,
                "population_start": prepared.get("population_start"),
                "population_end": observer.state.derived.living_colonists,
                "elapsed_s": round(time.time() - started, 3),
            }
        )
        row["classification"] = classify_colony_row(row)
        (colony_dir / "summary.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
        return row

    (colony_dir / "loop_payload.json").write_text(
        json.dumps(payload, indent=2, default=str), encoding="utf-8"
    )

    run_id = str(payload.get("run_id") or "")
    timeline_id = str(payload.get("timeline_id") or "")
    state = observer.state
    day_start = _as_int(prepared.get("day_start"), _as_int(payload.get("start_day")))
    day_end = _as_int(payload.get("day"), state.day)
    days_played = max(0, day_end - day_start)
    if payload.get("start_day") is not None and played_requested_days(
        day=day_end, start_day=_as_int(payload.get("start_day")), max_days=MAX_DAYS
    ):
        days_played = max(days_played, MAX_DAYS)

    pop_start = _as_int(payload.get("population_start"), _as_int(prepared.get("population_start")))
    pop_end = _as_int(payload.get("population_end"), state.derived.living_colonists)
    action_stats = _query_action_stats(ledger, run_id) if run_id else {}
    tool_stats = _query_planner_tools(ledger, run_id) if run_id else {}
    cloud = _query_cloud_cost(ledger, run_id) if run_id else {}
    saves_stats = _save_counts(ledger, run_id) if run_id else {}
    grand = _as_dict(payload.get("grand_strategy"))
    epoch = _as_dict(payload.get("strategic_epochs"))
    needle = _as_dict(payload.get("needle_schedule"))
    dialogs = _as_dict(payload.get("blocking_dialogs"))
    alerts = _as_dict(payload.get("alerts"))
    rss_end = _rss_cpu()

    combat = loop.combat
    draft_flags = combat.drafted_flags() if combat is not None else {}
    pid = rimworld_pid()
    duplicate = len(rimworld_pids()) > 1

    row.update(
        {
            "ok": True,
            "run_id": run_id,
            "timeline_id": timeline_id,
            "elapsed_s": round(time.time() - started, 3),
            "population_start": pop_start,
            "population_end": pop_end,
            "deaths": max(0, pop_start - pop_end) if pop_end < pop_start else 0,
            "recruits": max(0, pop_end - pop_start) if pop_end > pop_start else 0,
            "food_start": prepared.get("food_start"),
            "food_end": payload.get("food_end", state.derived.food_days),
            "medicine_start": prepared.get("medicine_start"),
            "medicine_end": state.derived.medicine,
            "mood_start": prepared.get("mood_start"),
            "mood_end": _avg_mood(list(state.pawns)),
            "power_start": prepared.get("power_start"),
            "power_end": state.derived.power_margin,
            "days_played": days_played,
            "day_start": day_start,
            "day_end": day_end,
            "start_tick": payload.get("start_tick"),
            "end_tick": payload.get("end_tick") or state.game_tick,
            "alerts": alerts,
            "blocking_dialogs": dialogs,
            "grand_calls": _as_int(grand.get("grand_calls")),
            "grand_scheduled": _as_int(grand.get("grand_scheduled")),
            "commander_calls": _as_int(epoch.get("commander_calls")),
            "needle_real_calls": _as_int(epoch.get("real_needle_calls")),
            "needle_event_calls": _as_int(needle.get("event_calls")),
            "combat_waves": combat.wave if combat is not None else 0,
            "combat_stand_downs": combat.stand_downs if combat is not None else 0,
            "drafted_pawn_count": sum(1 for drafted in draft_flags.values() if drafted),
            "parser_errors": transport.parser_errors,
            "api_load": {
                "route_counts": dict(transport.route_counts),
                "mutation_requests": transport.mutation_requests,
                "mutation_attempts": life.executor.mutation_attempts,
                "max_concurrent_reads": transport.max_concurrent_reads,
                "parser_errors": transport.parser_errors,
            },
            "rss_start": rss_start,
            "rss_end": rss_end,
            "restarts": 0,
            "duplicate_rimworld": duplicate,
            "rimworld_pid": pid,
            "assignment": assignment,
        }
    )
    row.update(action_stats)
    row.update(tool_stats)
    row.update(cloud)
    row.update(saves_stats)

    if duplicate:
        row["failure_class"] = "DUPLICATE_RIMWORLD"
        row["ok"] = False
    elif transport.parser_errors > 0 and pop_end <= 0:
        row["failure_class"] = EngineeringFailure.RIMAPI_FAILURE.value
        row["ok"] = False
    elif pid is None:
        row["failure_class"] = EngineeringFailure.RIMWORLD_CRASH.value
        row["rimworld_crash"] = True
        row["ok"] = False

    row["classification"] = classify_colony_row(row)
    if row["classification"].get("controller_critical"):
        row["ok"] = False
        row["failure_class"] = row["classification"].get("failure") or row.get("failure_class")

    (colony_dir / "summary.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
    (colony_dir / "metrics.json").write_text(
        json.dumps(
            {
                "population_start": row.get("population_start"),
                "population_end": row.get("population_end"),
                "deaths": row.get("deaths"),
                "recruits": row.get("recruits"),
                "food": {"start": row.get("food_start"), "end": row.get("food_end")},
                "medicine": {"start": row.get("medicine_start"), "end": row.get("medicine_end")},
                "mood": {"start": row.get("mood_start"), "end": row.get("mood_end")},
                "power": {"start": row.get("power_start"), "end": row.get("power_end")},
                "alerts": alerts,
                "combat": {
                    "waves": row.get("combat_waves"),
                    "stand_downs": row.get("combat_stand_downs"),
                    "draft_posts": row.get("draft_posts"),
                    "undraft_posts": row.get("undraft_posts"),
                },
                "ai_calls": {
                    "grand": row.get("grand_calls"),
                    "commander": row.get("commander_calls"),
                    "needle_real": row.get("needle_real_calls"),
                    "needle_events": row.get("needle_event_calls"),
                },
                "needle_tools": {
                    "offered": row.get("needle_tools_offered"),
                    "selected": row.get("needle_tools_selected"),
                    "executed": row.get("needle_tools_executed"),
                    "verified": row.get("needle_tools_verified"),
                },
                "dialogs": dialogs,
                "actions_total": row.get("actions_total"),
                "executor_failures": row.get("executor_failures"),
                "cloud": {
                    "cost_usd": row.get("cloud_cost_usd"),
                    "latency_ms_mean": row.get("cloud_latency_ms_mean"),
                    "commander_latency_ms": epoch.get("last_commander_latency_ms"),
                },
                "api_load": row.get("api_load"),
                "rss_cpu": {"start": rss_start, "end": rss_end},
                "saves": saves_stats,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return row


def _campaign_verdict(runs: list[dict[str, Any]], planned: int) -> dict[str, Any]:
    completed = len(runs)
    controller = [
        row
        for row in runs
        if _as_dict(row.get("classification")).get("controller_critical")
    ]
    gameplay_losses = [
        row for row in runs if _as_dict(row.get("classification")).get("bucket") == "gameplay_loss"
    ]
    gameplay_passes = [
        row for row in runs if _as_dict(row.get("classification")).get("bucket") == "gameplay_pass"
    ]
    if controller:
        return {
            "ok": False,
            "campaign_status": "FAIL",
            "result_level": EvidenceLevel.FAIL.value,
            "failure_class": str(
                _as_dict(controller[0].get("classification")).get("failure")
                or controller[0].get("failure_class")
                or "CONTROLLER_CRITICAL"
            ),
            "completed_runs": completed,
            "controller_failures": len(controller),
            "gameplay_losses": len(gameplay_losses),
            "gameplay_passes": len(gameplay_passes),
        }
    if completed < planned:
        return {
            "ok": False,
            "campaign_status": "INCOMPLETE",
            "result_level": EvidenceLevel.FAIL.value,
            "failure_class": "INCOMPLETE",
            "completed_runs": completed,
            "controller_failures": 0,
            "gameplay_losses": len(gameplay_losses),
            "gameplay_passes": len(gameplay_passes),
        }
    return {
        "ok": True,
        "campaign_status": "PASS",
        "result_level": EvidenceLevel.E2E_PASS.value,
        "failure_class": None,
        "completed_runs": completed,
        "controller_failures": 0,
        "gameplay_losses": len(gameplay_losses),
        "gameplay_passes": len(gameplay_passes),
    }


async def run_five_day_phase_async(
    settings: Settings,
    run: QualificationRun,
    *,
    planned_runs: int = DEFAULT_PLANNED_RUNS,
    rng_seed: int | None = None,
) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    phase_root = run.phase_dir(PHASE_DIR)
    planned = max(4, min(6, planned_runs))
    seed_used = int(
        rng_seed if rng_seed is not None else random.SystemRandom().randrange(1, 2**31)
    )
    rng = random.Random(seed_used)

    phase_settings = settings.model_copy(
        update={
            "ai_mode": AiMode.HYBRID,
            "grand_strategy_days": GRAND_DAYS,
            "strategic_epoch_days": STRATEGIST_DAYS,
            "needle_interval_hours": NEEDLE_HOURS,
            "max_rimworld_relaunch_attempts": max(settings.max_rimworld_relaunch_attempts, 2),
        }
    )

    base: dict[str, Any] = {
        "ok": False,
        "result_level": EvidenceLevel.FAIL.value,
        "campaign_status": "NOT_STARTED",
        "savedata": str(savedata),
        "ai_mode": phase_settings.ai_mode.value,
        "intervals": {
            "grand_days": GRAND_DAYS,
            "strategist_days": STRATEGIST_DAYS,
            "needle_hours": NEEDLE_HOURS,
            "max_days": MAX_DAYS,
        },
        "planned_runs": planned,
        "completed_runs": 0,
        "controller_failures": 0,
        "gameplay_losses": 0,
        "gameplay_passes": 0,
        "rng_seed": seed_used,
        "god_mode": False,
        "devquick": False,
        "runs": [],
        "assignments": [],
        "failure_reasons": [],
        "failure_class": None,
    }

    def _finish(summary: dict[str, Any]) -> dict[str, Any]:
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_json(f"{PHASE_DIR}/progress.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _five_day_report_md(summary))
        return summary

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "USER_PROFILE_REFUSED"
        base["failure_reasons"] = ["USER_PROFILE_REFUSED"]
        base["campaign_status"] = "FAIL"
        return _finish(base)

    if not is_bot_disposable_session(savedata):
        base["failure_class"] = "ISOLATION_REQUIRED"
        base["failure_reasons"] = ["ISOLATION_REQUIRED"]
        base["campaign_status"] = "FAIL"
        return _finish(base)

    if phase_settings.ai_mode != AiMode.HYBRID:
        base["failure_class"] = "AI_MODE_NOT_HYBRID"
        base["failure_reasons"] = ["AI_MODE_NOT_HYBRID"]
        base["campaign_status"] = "FAIL"
        return _finish(base)

    launcher = Launcher(phase_settings)
    try:
        launcher.assert_not_user_profile(savedata)
        launcher.assert_unattended_executable()
    except (LaunchError, RuntimeError) as exc:
        base["failure_class"] = "LAUNCH_CONFIG"
        base["failure_reasons"] = [str(exc)]
        base["campaign_status"] = "FAIL"
        return _finish(base)

    try:
        preflight = await hierarchy_cloud_preflight(phase_settings)
    except Exception as Exc:  # noqa: BLE001
        preflight = {"ok": False, "reason": f"{type(Exc).__name__}: {Exc}"[:300]}
    run.write_json(f"{PHASE_DIR}/cloud_preflight.json", preflight)
    base["cloud_preflight"] = preflight
    if not preflight.get("ok"):
        base["failure_class"] = "CLOUD_PREFLIGHT_FAILED"
        base["failure_reasons"] = ["CLOUD_PREFLIGHT_FAILED"]
        base["campaign_status"] = "FAIL"
        return _finish(base)

    transport, ledger, observer, life, saves, watchdog = _build_runtime(phase_settings)
    analyst = MapAnalyst()
    life.executor.context.pause_allowed = True
    life.executor.context.diagnostic_probe = False

    progress_path = phase_root / "progress.json"
    prior_runs: list[dict[str, Any]] = []
    prior_assignments: list[dict[str, Any]] | None = None
    if progress_path.is_file():
        try:
            prior = json.loads(progress_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prior = {}
        raw_runs = prior.get("runs") if isinstance(prior, dict) else None
        if isinstance(raw_runs, list):
            prior_runs = [item for item in raw_runs if isinstance(item, dict)]
        raw_assign = prior.get("assignments") if isinstance(prior, dict) else None
        if isinstance(raw_assign, list) and len(raw_assign) >= 4:
            prior_assignments = [item for item in raw_assign if isinstance(item, dict)]

    try:
        world = await _prepare_world(observer, life, saves)
        run.write_json(f"{PHASE_DIR}/world.json", {k: v for k, v in world.items() if k != "grid"})
        if not world.get("ok"):
            base["failure_class"] = "PREPARE_FAILED"
            base["failure_reasons"] = [str(world.get("reason") or "PREPARE_FAILED")]
            base["campaign_status"] = "FAIL"
            return _finish(base)

        world_seed = str(world["world_seed"])
        grid = world.get("grid")
        assignments = prior_assignments or build_assignments(grid, rng, planned=planned)
        base["assignments"] = assignments
        run.write_json(f"{PHASE_DIR}/assignments.json", {"assignments": assignments})
        if len(assignments) < 4:
            base["failure_class"] = "MISSING_TILES"
            base["failure_reasons"] = [f"need_4_got_{len(assignments)}"]
            base["campaign_status"] = "FAIL"
            return _finish(base)
        # Cap to planned; locked assignments may be longer from a prior resume.
        assignments = assignments[:planned]

        bridge = await probe_bridge_health(transport, lifecycle=True)
        run.write_json(f"{PHASE_DIR}/bridge_health.json", bridge)
        base["bridge_health"] = bridge
        if not bridge.get("ok"):
            base["failure_class"] = "BRIDGE_HEALTH"
            base["failure_reasons"] = ["BRIDGE_HEALTH"]
            base["campaign_status"] = "FAIL"
            return _finish(base)

        runs = list(prior_runs)
        # Resume: skip already-completed indices (no rerolls of finished attempts).
        done_indices = { _as_int(item.get("index")) for item in runs }
        for assignment in assignments:
            idx = _as_int(assignment.get("index"))
            if idx in done_indices:
                continue
            if rimworld_pid() is None:
                try:
                    await life.attach_or_cold_start()
                    await life.wait_for_api()
                    base.setdefault("restarts", 0)
                    base["restarts"] = _as_int(base.get("restarts")) + 1
                except Exception as Exc:  # noqa: BLE001
                    incomplete = {
                        "ok": False,
                        "index": idx,
                        "climate": assignment.get("climate"),
                        "slot": assignment.get("slot"),
                        "tile_id": assignment.get("tile_id"),
                        "failure_class": EngineeringFailure.RIMWORLD_CRASH.value,
                        "reason": f"recovery_failed:{type(Exc).__name__}: {Exc}"[:400],
                        "rimworld_crash": True,
                        "max_days": MAX_DAYS,
                    }
                    incomplete["classification"] = classify_colony_row(incomplete)
                    runs.append(incomplete)
                    base["runs"] = runs
                    verdict = _campaign_verdict(runs, planned)
                    base.update(verdict)
                    base["failure_reasons"] = [verdict["failure_class"]]
                    return _finish(base)

            colony = await _run_one_colony(
                settings=phase_settings,
                observer=observer,
                life=life,
                ledger=ledger,
                saves=saves,
                watchdog=watchdog,
                analyst=analyst,
                assignment=assignment,
                world_seed=world_seed,
                phase_root=phase_root,
            )
            runs.append(colony)
            base["runs"] = runs
            # Persist after every attempt — no silent loss on interrupt.
            partial = {**base, **_campaign_verdict(runs, planned)}
            run.write_json(f"{PHASE_DIR}/progress.json", partial)

            if _as_dict(colony.get("classification")).get("controller_critical"):
                verdict = _campaign_verdict(runs, planned)
                base.update(verdict)
                base["failure_reasons"] = [base.get("failure_class") or "CONTROLLER_CRITICAL"]
                base["stopped_early"] = True
                base["pids"] = list(rimworld_pids())
                return _finish(base)

        verdict = _campaign_verdict(runs, planned)
        base.update(verdict)
        base["runs"] = runs
        base["pids"] = list(rimworld_pids())
        base["user_profile_path_used"] = savedata.resolve() == USER_LUDEON_CONFIG.resolve()
        base["artifact_dir"] = str(phase_root)
        if not verdict["ok"]:
            base["failure_reasons"] = [str(verdict.get("failure_class") or "FIVE_DAY_FAIL")]
        return _finish(base)
    except Exception as Exc:  # noqa: BLE001 — always write artifact
        base["failure_class"] = type(Exc).__name__
        base["failure_reasons"] = [f"{type(Exc).__name__}: {Exc}"[:500]]
        base["campaign_status"] = "FAIL"
        base["result_level"] = EvidenceLevel.FAIL.value
        return _finish(base)
    finally:
        await transport.aclose()
        ledger.close()


def run_five_day_phase(
    settings: Settings,
    run: QualificationRun,
    *,
    planned_runs: int = DEFAULT_PLANNED_RUNS,
    rng_seed: int | None = None,
) -> dict[str, Any]:
    return asyncio.run(
        run_five_day_phase_async(
            settings, run, planned_runs=planned_runs, rng_seed=rng_seed
        )
    )


def apply_five_day_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    level = str(result.get("result_level") or EvidenceLevel.FAIL.value)
    if bool(result.get("ok")):
        level = EvidenceLevel.E2E_PASS.value
    run.set_gate("five-day", level)
    status = str(result.get("campaign_status") or level)
    limitation = (
        f"status={status} completed={result.get('completed_runs')}/"
        f"{result.get('planned_runs')} controller={result.get('controller_failures')} "
        f"gameplay_loss={result.get('gameplay_losses')} "
        f"gameplay_pass={result.get('gameplay_passes')}"
    )
    if result.get("failure_class"):
        limitation = f"failure_class={result.get('failure_class')} {limitation}"
    live_observed = (
        EvidenceLevel.LIVE_OBSERVED.value
        if _as_int(result.get("completed_runs")) > 0
        else EvidenceLevel.FAIL.value
    )
    live_exercised = (
        EvidenceLevel.LIVE_EXERCISED.value
        if _as_int(result.get("completed_runs")) > 0
        else EvidenceLevel.FAIL.value
    )
    run.upsert_row(
        MatrixRow(
            feature="Live phase:five-day",
            implemented=True,
            offline=EvidenceLevel.NOT_TESTABLE.value,
            live_observed=live_observed,
            live_exercised=live_exercised,
            e2e=level if level == EvidenceLevel.E2E_PASS.value else level,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if level != EvidenceLevel.E2E_PASS.value:
        already = any(item.feature == "Live phase:five-day" for item in run.failures)
        if not already:
            record = run.add_failure(
                feature="Live phase:five-day",
                expected=(
                    f"{result.get('planned_runs')} five-day production-cadence colonies; "
                    "zero controller-critical failures"
                ),
                actual=str(result.get("failure_class") or result.get("campaign_status") or level),
                classification=str(
                    result.get("failure_class") or result.get("campaign_status") or level
                ),
                artifact=f"{PHASE_DIR}/REPORT.md",
            )
            result["failure_id"] = record.failure_id
        elif result.get("failure_id") is None and run.failures:
            for item in reversed(run.failures):
                if item.feature == "Live phase:five-day":
                    result["failure_id"] = item.failure_id
                    break
