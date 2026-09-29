"""ADR-V2_1-FIRE-DOMAIN-01 §7.2 live runs L1 (no fire) and L2 (real fire), each <= 10 min wall.

Reuses scripts/night_run (commit 864ccf9): common.py guards/hashes, launch_load.py (isolated
BOT_DISPOSABLE_TEST launch + load_game via ActionExecutor), tps_probe.py (set_speed via ActionExecutor,
read-only tick samples), stop_rw.py (quit_game via ActionExecutor, then taskkill of the isolated instance
only), harvest.py (read-only ledger extraction).

The controller is ``python -m rimplayer run --no-ai`` with FIRE_THAW_ENABLED=true and MONITORING_ENABLED=true
(council / commitments / Needle schema OFF). It is the only writer through ActionExecutor.

L2 ignition is OPERATOR TEST SETUP ONLY (ADR §12.2): one POST to the RimPlayerBridge test-only route
/api/extensions/rimplayer-test/fire from this script, never through ActionExecutor, never visible to Needle
or cloud models. It is refused unless the isolated session is BOT_DISPOSABLE_TEST, the URL is loopback and
the save is a night* disposable copy. No extinguish call is ever made; the fire must go out by colonists.

During the controller run this script only reads: GET /api/v1/ui/alerts, GET /api/v1/colonists and the
test-only GET rimplayer-test/fires list (fire count), every SAMPLE_S seconds.

Usage: fire_live.py --mode L1|L2 --out DIR
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
NIGHT = REPO / "scripts" / "night_run"
sys.path.insert(0, str(NIGHT))
sys.path.insert(0, str(REPO / "src"))
import common as C  # noqa: E402
import harvest as H  # noqa: E402
import logic as L  # noqa: E402

PY = sys.executable
BASE = "v21_base_manualprio"
LOCK = REPO / "runtime" / "LIVE_RUN.lock"
LOCK_POLL_S = 60.0
LOCK_WAIT_S = 30 * 60.0
LOCK_STALE_S = 20 * 60.0
WALL_CAP_S = 600.0
STOP_RESERVE_S = 150.0
LAUNCH_TIMEOUT_S = 300.0
TPS_WINDOW_S = 30.0
CONTROLLER_GRACE_S = 60.0
SAMPLE_S = 10.0
FIRE_SAMPLE_S = 2.0
L2_WARMUP_S = 45.0
L2_OUT_CONFIRM = 2
FIRE_ROUTE = "/api/extensions/rimplayer-test/fire"
FIRES_ROUTE = "/api/extensions/rimplayer-test/fires"
HEALTH_ROUTE = "/api/extensions/rimplayer-test/health"
PLANTS_ROUTE = "/api/v1/map/plants"
PLANTS_TIMEOUT_S = 60.0
PLANT_MIN_R = 2
PLANT_MAX_R = 12
# Attempt 2 (grass, size 0.5) burned out in < 800 ticks, before any colonist reacted. CLI can override.
FIRE_SIZE = 0.5
PREFER = "grass"
FLAGS = {
    "FIRE_THAW_ENABLED": "true",
    "MONITORING_ENABLED": "true",
    "COUNCIL_ENABLED": "false",
    "COMMITMENTS_ENABLED": "false",
    "COMMITMENT_ACTIONS_ENABLED": "false",
    "NEEDLE_COMMITMENT_SCHEMA_ENABLED": "false",
}
CONTROLLER_CMD = [PY, "-u", "-m", "rimplayer", "run", "--no-ai", "--max-days", "50"]
ENV_STRIP = ("RIMPLAYER_DB", "INTELLIGENCE_DB_PATH", "RIMPLAYER_SAVE_PREFIX", *FLAGS)


def log(msg: str) -> None:
    C.log(msg)


# ---------------------------------------------------------------- live lock
def acquire_lock(task: str) -> dict[str, Any]:
    t0 = time.monotonic()
    polls = 0
    while True:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            age = time.time() - LOCK.stat().st_mtime if LOCK.exists() else 0.0
            rw = [p for p in C.rimworld_processes() if isinstance(p.get("pid"), int)]
            if age > LOCK_STALE_S and not rw:
                holder = LOCK.read_text(encoding="utf-8", errors="replace") if LOCK.exists() else ""
                LOCK.unlink(missing_ok=True)
                log(f"stale lock removed age_s={age:.0f} holder={holder[:200]!r}")
                continue
            if time.monotonic() - t0 >= LOCK_WAIT_S:
                return {"acquired": False, "polls": polls, "waited_s": round(time.monotonic() - t0, 1)}
            polls += 1
            log(f"LIVE_RUN.lock busy (age {age:.0f}s); poll {polls}")
            time.sleep(LOCK_POLL_S)
            continue
        body = json.dumps({"task": task, "pid": os.getpid(), "start_utc": C.utc()})
        os.write(fd, body.encode())
        os.close(fd)
        return {"acquired": True, "polls": polls, "waited_s": round(time.monotonic() - t0, 1), "body": body}


def release_lock() -> bool:
    try:
        data = json.loads(LOCK.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if data.get("pid") != os.getpid():
        return False
    LOCK.unlink(missing_ok=True)
    return True


# ---------------------------------------------------------------- helpers
def sub(args: list[str], env: dict[str, str], timeout: float, log_path: Path) -> int | None:
    with log_path.open("w", encoding="utf-8") as fh:
        try:
            return subprocess.run(args, cwd=str(REPO), env=env, stdout=fh, stderr=subprocess.STDOUT,
                                  timeout=max(5.0, timeout), creationflags=C.CREATE_NO_WINDOW).returncode
        except subprocess.TimeoutExpired:
            return None


def env_for(out: Path, prefix: str) -> dict[str, str]:
    env = os.environ.copy()
    for k in ENV_STRIP:
        env.pop(k, None)
    (out / "ledger").mkdir(parents=True, exist_ok=True)
    env["PYTHONUNBUFFERED"] = "1"
    env["RIMPLAYER_DB"] = str(out / "ledger" / "rimplayer.sqlite3")
    env["INTELLIGENCE_DB_PATH"] = str(out / "ledger" / "intelligence.db")
    env["RIMPLAYER_SAVE_PREFIX"] = prefix
    return env


def static_checks() -> dict[str, Any]:
    return {
        "modsconfig_order": C.modsconfig_order(),
        "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
        "prefs": C.prefs_values(),
        "prefs_pinned": C.prefs_values() == C.PREFS_EXPECTED,
        "rimapi_dll_pinned": C.sha256_file(C.RIMAPI_DLL) == C.PINNED_RIMAPI_DLL_SHA,
        "base_saves_match": {n: C.sha256_file(C.isolated_save_path(n)) == s for n, s in C.BASE_SAVES.items()},
        "normal_profile_sha": C.normal_profile_hashes()["protected_set_sha256"],
        "git_head": C.git_head(),
        "git_status_tracked": C.git_status_tracked(),
        "src_tree": C.src_tree_hash(),
    }


def delete_disposables(prefix: str) -> list[str]:
    removed = []
    for p in C.SAVES.glob(f"{prefix}*.rws"):
        C.assert_disposable_name(p.name)
        p.unlink()
        removed.append(p.name)
    return removed


# ---------------------------------------------------------------- live reads / operator ignition
class Harness:
    def __init__(self) -> None:
        from rimplayer.config import get_settings
        from rimplayer.transport import Transport

        self.settings = get_settings()
        self.transport = Transport(self.settings.rimapi_url)

    async def close(self) -> None:
        await self.transport.aclose()

    async def get(self, route: str, query: dict[str, Any] | None = None, timeout: float = 8.0) -> Any:
        res = await self.transport.request("GET", route, query=query, timeout=timeout, max_read_retries=0,
                                           quiet_network=True)
        return res.envelope.data if (res.ok and res.envelope) else {"_error": res.error_message,
                                                                    "_status": res.http_status}

    def guard(self) -> dict[str, Any]:
        from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session
        from rimplayer.qualification.scenarios.guards import is_loopback_url

        savedata = self.settings.isolated_savedata_dir()
        rec = {
            "isolated_ne_user_profile": savedata.resolve() != USER_LUDEON_CONFIG.resolve(),
            "bot_disposable_session": bool(is_bot_disposable_session(savedata)),
            "loopback": is_loopback_url(self.settings.rimapi_url),
        }
        rec["ok"] = all(rec.values())
        return rec

    async def sample(self) -> dict[str, Any]:
        from rimplayer.observer import flatten_colonist_rows
        from rimplayer.qualification.scenarios.fire_helpers import current_job_label
        from rimplayer.work_policy import work_priority_readback

        alerts = await self.get("/api/v1/ui/alerts")
        fires = await self.get(FIRES_ROUTE, {"map_id": 0})
        state = await self.get("/api/v1/game/state")
        colonists = await self.get("/api/v1/colonists/detailed")
        pawns: list[dict[str, Any]] = []
        for flat in flatten_colonist_rows(colonists):
            work = flat.get("colonist_work_info") or flat.get("work_info")
            job = current_job_label(flat) or (current_job_label(work) if isinstance(work, dict) else None)
            pawns.append({"id": flat.get("id") or flat.get("pawn_id"), "job": job,
                          "firefighter": work_priority_readback(flat, "Firefighter")})
        return {
            "utc": C.utc(),
            "tick": state.get("game_tick") if isinstance(state, dict) else None,
            "paused": state.get("is_paused") if isinstance(state, dict) else None,
            "speed": state.get("speed") if isinstance(state, dict) else None,
            "alerts": alerts if isinstance(alerts, list) else alerts,
            "fire_count": fires.get("fire_count") if isinstance(fires, dict) else None,
            "fires": (fires.get("fires") or [])[:20] if isinstance(fires, dict) else fires,
            "pawns": pawns,
        }

    async def probe_plants(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One read-only plant dump in test setup, before the controller starts (it never polls /map/plants).

        Attempt 1 lit bare soil: no fuel, the fire died within one 2 s sample and nobody fought it.
        """
        t = time.monotonic()
        raw = await self.get(PLANTS_ROUTE, {"map_id": 0}, timeout=PLANTS_TIMEOUT_S)
        rows: Any = raw
        if isinstance(raw, dict):
            rows = raw.get("plants") or raw.get("things") or raw.get("items") or []
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        rec = {"route": PLANTS_ROUTE, "elapsed_s": round(time.monotonic() - t, 1), "rows": len(rows),
               "error": raw.get("_error") if isinstance(raw, dict) else None,
               "row_keys": sorted(rows[0].keys()) if rows else [],
               "row_sample": {k: v for k, v in rows[0].items() if len(str(v)) < 120} if rows else None}
        return rec, rows

    async def ignite(self, out: Path, save: str, plant_rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Operator test setup (ADR §12.2). Never ActionExecutor; never visible to any model."""
        from rimplayer.observer import Observer
        from rimplayer.qualification.scenarios.dto import FireIgniteRequest
        from rimplayer.qualification.scenarios.fire_helpers import (
            _building_cells,
            _cell_from_pos,
            _colony_centroid,
            _hazard_cells,
            _pawn_cells,
            _zone_cells,
            pick_safe_fire_cell,
        )
        from rimplayer.world_cache import WorldCache

        rec: dict[str, Any] = {"log_tag": "TEST_SCENARIO_SETUP", "via_action_executor": False,
                               "route": FIRE_ROUTE, "guard": self.guard(), "save": save}
        if not rec["guard"]["ok"] or not save.startswith("night"):
            rec["refused"] = "guard failed"
            return rec
        rec["health"] = await self.get(HEALTH_ROUTE)
        rec["fires_before"] = await self.get(FIRES_ROUTE, {"map_id": 0})
        observer = Observer(self.transport, WorldCache(self.transport), self.settings)
        await observer.poll_fast()
        await observer.poll_strategic()
        st = observer.state
        plant_def: dict[tuple[int, int], str] = {}
        for row in plant_rows:
            cell = _cell_from_pos(row)
            if cell:
                plant_def[cell] = str(row.get("def_name") or row.get("defName") or row.get("def") or "")
        center = _colony_centroid(st.pawns)
        blocked = (_pawn_cells(st.pawns) | _building_cells(st.buildings) | _zone_cells(st.zones)
                   | _hazard_cells(st.things))

        order = ("tree", "", "grass") if PREFER == "tree" else ("grass", "", "tree")

        def plant_rank(cell: tuple[int, int]) -> tuple[int, int]:
            name = plant_def[cell].lower()
            cls = 0 if order[0] in name else (2 if order[2] in name else 1)
            dist = max(abs(cell[0] - center[0]), abs(cell[1] - center[1])) if center else 99
            return cls, dist

        cands: list[dict[str, Any]] = []
        if center is not None:
            near = [c for c in plant_def if c not in blocked
                    and PLANT_MIN_R <= max(abs(c[0] - center[0]), abs(c[1] - center[1])) <= PLANT_MAX_R]
            cands = [{"x": c[0], "z": c[1], "plant": plant_def[c]} for c in sorted(near, key=plant_rank)]
        rec["plant_cells_known"] = len(plant_def)
        rec["plant_candidates"] = len(cands)
        if not cands:
            safe = pick_safe_fire_cell(terrain=None, pawns=st.pawns, things=st.things, zones=st.zones,
                                       buildings=st.buildings)
            rec["safe_cell"] = {k: safe.get(k) for k in ("ok", "center", "candidates_considered", "reason")}
            cands = list(safe.get("candidates") or [])
        attempts = []
        for cand in cands[:8]:
            req = FireIgniteRequest(x=int(cand["x"]), z=int(cand["z"]), map_id=0, size=FIRE_SIZE)
            res = await self.transport.request("POST", FIRE_ROUTE, json_body=req.to_rimapi_body(), timeout=10.0)
            data = res.envelope.data if res.envelope else None
            attempts.append({"body": req.to_rimapi_body(), "ok": res.ok, "http_status": res.http_status,
                             "error": res.error_message, "response": data,
                             "plant": plant_def.get((int(cand["x"]), int(cand["z"])))})
            if res.ok:
                break
        rec["attempts"] = attempts
        rec["ignited"] = any(a["ok"] for a in attempts)
        rec["utc"] = C.utc()
        C.write_json(out / "IGNITE.json", rec)
        return rec


# ---------------------------------------------------------------- controller
def probe_plants() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    async def go() -> tuple[dict[str, Any], list[dict[str, Any]]]:
        harness = Harness()
        try:
            return await harness.probe_plants()
        finally:
            await harness.close()

    return asyncio.run(go())


def run_controller(out: Path, env: dict[str, str], budget_s: float, mode: str,
                   plant_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    samples_path = out / "LIVE_SAMPLES.jsonl"
    so = (out / "controller_stdout.log").open("w", encoding="utf-8")
    se = (out / "controller_stderr.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(CONTROLLER_CMD, cwd=str(REPO), env={**env, **FLAGS}, stdout=so, stderr=se,
                            creationflags=C.CREATE_NO_WINDOW)
    rec: dict[str, Any] = {"pid": proc.pid, "spawn_utc": C.utc(), "cmd": " ".join(CONTROLLER_CMD[1:]),
                           "flags": FLAGS, "budget_s": round(budget_s, 1)}
    t = time.monotonic()
    stop_reason = "BUDGET_REACHED"
    ignite: dict[str, Any] | None = None
    fire_seen = False
    out_streak = 0
    samples = 0

    async def loop() -> None:
        nonlocal stop_reason, ignite, fire_seen, out_streak, samples
        harness = Harness()
        try:
            while True:
                el = time.monotonic() - t
                if proc.poll() is not None:
                    stop_reason = "CONTROLLER_EXIT"
                    return
                if el >= budget_s:
                    return
                if mode == "L2" and ignite is None and el >= L2_WARMUP_S:
                    ignite = await harness.ignite(out, env["RIMPLAYER_SAVE_PREFIX"] + "A", plant_rows or [])
                    if not ignite.get("ignited"):
                        stop_reason = "IGNITE_FAILED"
                        return
                s = await harness.sample()
                s["elapsed_s"] = round(el, 1)
                C.append_jsonl(samples_path, s)
                samples += 1
                count = s.get("fire_count")
                if mode == "L2" and ignite is not None:
                    if isinstance(count, int) and count > 0:
                        fire_seen = True
                        out_streak = 0
                    elif fire_seen and count == 0:
                        out_streak += 1
                        if out_streak >= L2_OUT_CONFIRM:
                            stop_reason = "FIRE_OUT_CONFIRMED"
                            return
                # Around a fire the game runs ~390 ticks/s; sample densely so the alert is not missed.
                await asyncio.sleep(FIRE_SAMPLE_S if ignite is not None else SAMPLE_S)
        finally:
            await harness.close()

    try:
        asyncio.run(loop())
    except Exception as exc:  # noqa: BLE001
        rec["harness_error"] = f"{type(exc).__name__}: {exc}"
        rec["harness_traceback"] = traceback.format_exc()
        stop_reason = "HARNESS_ERROR"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=CONTROLLER_GRACE_S)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=30)
                stop_reason += "_KILLED"
        so.close()
        se.close()
    rec.update({"exit_code": proc.returncode, "stop_reason": stop_reason, "wall_s": round(time.monotonic() - t, 1),
                "end_utc": C.utc(), "samples": samples, "ignite": ignite})
    return rec


# ---------------------------------------------------------------- evidence
def harvest(out: Path, mode: str, ctrl: dict[str, Any]) -> dict[str, Any]:
    db = out / "ledger" / "rimplayer.sqlite3"
    ev = H.fire_evidence(db)
    actions = H.action_rows(db)
    ff_rows = [r for r in actions if str(r.get("idempotency_key") or "").startswith("firefight:")
               or (r.get("source") == "reflexes" and str((r.get("body") or {}).get("work")) == "Firefighter")]
    ff_ticks = {int((r.get("body") or {}).get("id") or 0): int(r.get("game_tick") or 0) for r in ff_rows}
    deferred_p5_p8 = [
        {k: r.get(k) for k in ("game_tick", "source", "semantic", "priority", "result")}
        | {"pawn": (r.get("body") or {}).get("id")}
        for r in actions
        if r.get("result") == "DEFERRED" and isinstance(r.get("priority"), int) and 5 <= r["priority"] <= 8
    ]
    in_fire_window = [d for d in deferred_p5_p8
                      if d.get("pawn") in ff_ticks and 0 <= int(d.get("game_tick") or 0) - ff_ticks[d["pawn"]] <= 2500]
    per_pair: dict[str, int] = {}
    for r in ff_rows:
        key = str((r.get("body") or {}).get("id"))
        if r.get("result") not in {"DEFERRED", "DEFERRED_PAUSED_UNKNOWN", "CIRCUIT_OPEN", "CAPABILITY_MISSING"}:
            per_pair[key] = per_pair.get(key, 0) + 1
    safety = H.safety_scan(actions)
    routes = H.request_routes(db)
    text = H.log_text(out)
    samples = [json.loads(line) for line in (out / "LIVE_SAMPLES.jsonl").read_text(encoding="utf-8").splitlines()
               if line.strip()] if (out / "LIVE_SAMPLES.jsonl").is_file() else []
    fire_labels: dict[str, dict[str, Any]] = {}
    from rimplayer.alerts.models import AlertKind
    from rimplayer.alerts.normalizer import classify_label

    for s in samples:
        for a in s.get("alerts") or []:
            if isinstance(a, dict) and classify_label(str(a.get("label") or "")) is AlertKind.FIRE_ACTIVE:
                fire_labels.setdefault(str(a.get("label")), {"first_tick": s.get("tick"), "row": a})
    from rimplayer.state import ColonyState, compute_derived

    derived_true_ticks = [
        s.get("tick") for s in samples
        if compute_derived(ColonyState(game_tick=int(s.get("tick") or 0),
                                       alerts=s["alerts"] if isinstance(s.get("alerts"), list) else [])
                           ).fire_emergency
    ]
    tick_pts = [(float(s["elapsed_s"]), int(s["tick"])) for s in samples if isinstance(s.get("tick"), int)]
    in_run_tps = (round((tick_pts[-1][1] - tick_pts[0][1]) / (tick_pts[-1][0] - tick_pts[0][0]), 1)
                  if len(tick_pts) >= 2 and tick_pts[-1][0] > tick_pts[0][0] else None)
    ledger_fire_alerts = [a for a in (ev.get("alerts") or []) if str(a.get("normalized_kind")) in L.FIRE_ALERT_KINDS]
    all_labels = sorted({str(a.get("label")) for s in samples for a in (s.get("alerts") or []) if isinstance(a, dict)})
    jobs = sorted({str(p.get("job")) for s in samples for p in (s.get("pawns") or []) if p.get("job")})
    counts = [s.get("fire_count") for s in samples]
    return {
        "ledger_fire_evidence": ev,
        "firefighter_rows": [{k: r.get(k) for k in ("game_tick", "source", "semantic", "priority", "result",
                                                     "outcome_class")} | {"body": r.get("body")} for r in ff_rows],
        "firefighter_delivered_per_pawn": per_pair,
        "deferred_p5_p8_total": len(deferred_p5_p8),
        "deferred_p5_p8_within_2500_ticks_of_fire_write_same_pawn": in_fire_window,
        "safety_scan": safety,
        "controller_request_routes": routes,
        "controller_used_test_routes": [r for r in routes if "rimplayer-test" in r],
        "log_counts": H.log_counts(text),
        "fire_thaw_flag_log": "fire_thaw" in text.lower(),
        "live_alert_labels_seen": all_labels,
        "live_fire_alert_labels": fire_labels,
        "live_fire_counts": counts,
        "live_derived_fire_true_samples": len(derived_true_ticks),
        "live_derived_fire_true_ticks": derived_true_ticks[:50],
        "ledger_fire_alerts": ledger_fire_alerts,
        "in_run_tps_from_samples": in_run_tps,
        "live_jobs_seen": jobs,
        "samples": len(samples),
        "tick_first": samples[0].get("tick") if samples else None,
        "tick_last": samples[-1].get("tick") if samples else None,
    }


def verdict(mode: str, rec: dict[str, Any]) -> dict[str, Any]:
    ev = rec.get("evidence") or {}
    tps = rec.get("tps_pre", {}).get("tps")
    reasons: list[str] = []
    ctrl = rec.get("controller") or {}
    fev = ev.get("ledger_fire_evidence") or {}
    starved = not isinstance(tps, (int, float)) or tps < L.TPS_MIN
    per_pawn = ev.get("firefighter_delivered_per_pawn") or {}
    f4 = all(v <= 1 for v in per_pawn.values())
    f5 = not ev.get("deferred_p5_p8_within_2500_ticks_of_fire_write_same_pawn")
    f7 = (not (ev.get("safety_scan") or {}).get("delivered_semantics_not_allowlisted")
          and not ev.get("controller_used_test_routes") and rec.get("profile_unchanged") is True)
    if mode == "L1":
        outside = int(fev.get("fire_alert_true_outside_fire_windows") or 0)
        l1 = L.fire_l1_verdict(fev.get("alerts") or [], fev.get("firefighter_reflex_rows") or [],
                               controller_wall_s=ctrl.get("wall_s"), monitoring_fire_critical_outside=outside,
                               min_wall_s=240.0)
        crit = {"F1": l1["verdict"], "F4": f4, "F5": f5, "F7": f7,
                "need_meal_source_seen": "Need meal source" in (ev.get("live_alert_labels_seen") or []),
                "monitoring_readings": fev.get("fire_alert_readings")}
        base = l1["verdict"]
        if base == L.PASS and not (f4 and f5 and f7):
            base = L.FAIL
        reasons.append(f"fire_l1={l1['verdict']}")
    else:
        ign = (ctrl.get("ignite") or {})
        counts = [c for c in (ev.get("live_fire_counts") or []) if isinstance(c, int)]
        fire_seen = any(c > 0 for c in counts)
        fire_out = fire_seen and counts[-1] == 0 and ctrl.get("stop_reason", "").startswith("FIRE_OUT")
        flag_true = bool(ev.get("live_derived_fire_true_samples")) or bool(ev.get("ledger_fire_alerts"))
        firefight_jobs = [j for j in ev.get("live_jobs_seen") or [] if any(
            t in j.lower() for t in ("beatfire", "extinguish", "firefight"))]
        # A fire that self-extinguishes (no fuel) proves nothing about the colony: PASS also needs the
        # controller to have observed the fire and a colonist firefighting job while it burned.
        controller_saw_fire = bool(ev.get("ledger_fire_alerts"))
        crit = {"ignited": bool(ign.get("ignited")), "fire_seen": fire_seen, "F2_fire_alert_or_flag": flag_true,
                "controller_observed_fire": controller_saw_fire, "F6_fire_out": fire_out,
                "firefighting_jobs_seen": firefight_jobs, "F4": f4, "F5": f5, "F7": f7,
                "harness_extinguish_calls": 0}
        if not ign.get("ignited"):
            base = "NOT_EXERCISED_NO_IGNITER"
        elif not (f4 and f5 and f7):
            base = L.FAIL
        elif fire_out and flag_true and controller_saw_fire and firefight_jobs:
            base = L.PASS
        elif fire_out and not firefight_jobs:
            base = "PARTIAL_FIRE_OUT_UNFOUGHT"
            reasons.append("fire went out with no colonist firefighting job observed (burned out / no fuel)")
        elif not fire_out:
            base = L.FAIL
            reasons.append("fire still burning at end of budget")
        else:
            base = "PARTIAL"
        if fire_out and not controller_saw_fire:
            reasons.append("controller never recorded a fire-labelled alert")
    if starved and base == L.PASS:
        base = "PARTIAL_MACHINE_STARVED"
        reasons.append(f"tps {tps} < {L.TPS_MIN}: weak evidence")
    elif starved:
        reasons.append(f"tps {tps} < {L.TPS_MIN}")
    return {"verdict": base, "criteria": crit, "tps_pre": tps, "tps_post": rec.get("tps_post"), "reasons": reasons}


# ---------------------------------------------------------------- main
def main(ns: argparse.Namespace) -> int:
    mode = ns.mode
    out = Path(ns.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    prefix = f"nightfire{mode}_"
    rec: dict[str, Any] = {"mode": mode, "started_utc": C.utc(), "wall_cap_s": WALL_CAP_S, "base_save": BASE,
                           "base_save_sha256": C.BASE_SAVES[BASE], "prefix": prefix}
    C.write_json(out / "LIVE_CRITERIA.json", {
        "adr": "docs/adr/ADR-V2_1-FIRE-DOMAIN-01.md §6 / §7.2", "mode": mode, "written_utc": C.utc(),
        "flags": FLAGS, "controller_cmd": " ".join(CONTROLLER_CMD[1:]),
        "ignite": {"prefer": PREFER, "fire_size": FIRE_SIZE, "fire_sample_s": FIRE_SAMPLE_S,
                   "plant_r": [PLANT_MIN_R, PLANT_MAX_R]},
        "pass": ("F1 (0 fire.alert true and 0 firefight rows without a fire-labelled alert), F4, F5, F7"
                 if mode == "L1" else
                 "ignited by operator test route on a plant (fuel) cell; F2 fire-labelled alert/flag; controller "
                 "ledger records the fire alert; a colonist firefighting job observed; F6 fire count reaches 0 "
                 "with no harness extinguish; F4, F5, F7"),
        "tps_rule": "tps_pre < 300 => weak evidence, never PASS",
        "wall_cap_s": WALL_CAP_S,
    })
    rec["static_before"] = static_checks()
    sb = rec["static_before"]
    if not (sb["modsconfig_exact"] and sb["prefs_pinned"] and sb["rimapi_dll_pinned"]
            and all(sb["base_saves_match"].values())):
        rec["verdict"] = {"verdict": "NOT_EXERCISED_PREFLIGHT", "reasons": ["static checks failed"]}
        C.write_json(out / "CLOSEOUT.json", rec)
        return 1
    rec["lock"] = acquire_lock(f"fire_thaw_{mode}")
    if not rec["lock"]["acquired"]:
        rec["verdict"] = {"verdict": "NOT_EXERCISED_LOCK_BUSY", "reasons": [json.dumps(rec["lock"])]}
        C.write_json(out / "CLOSEOUT.json", rec)
        return 0
    env = env_for(out, prefix)
    started_rw = False
    try:
        foreign = [p for p in C.rimworld_processes() if isinstance(p.get("pid"), int)]
        if foreign:
            rec["verdict"] = {"verdict": "NOT_EXERCISED_FOREIGN_RIMWORLD", "reasons": [json.dumps(foreign)]}
            return 0
        name = f"{prefix}A"
        C.assert_disposable_name(name)
        delete_disposables(prefix)
        src = C.isolated_save_path(BASE)
        if C.sha256_file(src) != C.BASE_SAVES[BASE]:
            raise RuntimeError("base save sha changed")
        shutil.copy2(src, C.isolated_save_path(name))
        rec["disposable_save"] = name
        started_rw = True
        code = sub([PY, str(NIGHT / "launch_load.py"), "--save", name, "--sha", C.BASE_SAVES[BASE],
                    "--out", str(out / "LAUNCH_LOAD.json"), "--run-id", f"firethaw-{mode}-launch"],
                   env, LAUNCH_TIMEOUT_S, out / "launch_load.log")
        rec["launch_load"] = {"exit_code": code, **(C.read_json(out / "LAUNCH_LOAD.json") or {})}
        if code != 0 or not rec["launch_load"].get("ok"):
            rec["verdict"] = {"verdict": "NOT_EXERCISED_START_FAILURE",
                              "reasons": [str(rec["launch_load"].get("blocker"))]}
            return 0
        if tuple(C.modsconfig_order()) != C.EXPECTED_MODS:
            raise RuntimeError("isolated ModsConfig drifted during launch")
        code = sub([PY, str(NIGHT / "tps_probe.py"), "--out", str(out / "TPS_pre.json"), "--window-s",
                    str(TPS_WINDOW_S), "--run-id", f"firethaw-{mode}-tps", "--recheck"],
                   env, TPS_WINDOW_S + 90.0, out / "tps_pre.log")
        tps_rec = C.read_json(out / "TPS_pre.json") or {}
        rec["tps_pre"] = {"exit_code": code, **{k: tps_rec.get(k) for k in ("decision", "tps", "window_s", "ticks",
                                                                             "segment_tps_min", "segment_tps_max",
                                                                             "set_speed_result")}}
        budget = WALL_CAP_S - (time.monotonic() - t0) - STOP_RESERVE_S
        if budget < 120.0:
            rec["verdict"] = {"verdict": "NOT_EXERCISED_WALL_BUDGET", "reasons": [f"budget {budget:.0f}s"]}
            return 0
        plant_rows: list[dict[str, Any]] = []
        if mode == "L2":
            rec["plants_probe"], plant_rows = probe_plants()
            budget = WALL_CAP_S - (time.monotonic() - t0) - STOP_RESERVE_S
            if budget < 120.0:
                rec["verdict"] = {"verdict": "NOT_EXERCISED_WALL_BUDGET", "reasons": [f"budget {budget:.0f}s"]}
                return 0
        rec["controller"] = run_controller(out, env, budget, mode, plant_rows)
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        if started_rw:
            code = sub([PY, str(NIGHT / "stop_rw.py"), "--out", str(out / "STOP_after.json"), "--probe-s", "20",
                        "--run-id", f"firethaw-{mode}-stop"], env, 240.0, out / "stop_after.log")
            rec["stop_after"] = {"exit_code": code, **(C.read_json(out / "STOP_after.json") or {})}
            rec["tps_post"] = ((rec["stop_after"].get("tick_probe") or {}).get("tps"))
            from rimplayer.launcher import rimworld_pids

            if rimworld_pids():
                rec["kill_fallback"] = C.kill_isolated_rimworld()
                time.sleep(5)
            rec["rimworld_pids_after"] = rimworld_pids()
            rec["disposables_deleted"] = delete_disposables(prefix)
        rec["lock_released"] = release_lock() if not rec.get("rimworld_pids_after") else False
        rec["static_after"] = static_checks()
        rec["profile_unchanged"] = rec["static_after"]["normal_profile_sha"] == sb["normal_profile_sha"]
        rec["base_saves_unchanged"] = all(rec["static_after"]["base_saves_match"].values())
        rec["wall_s"] = round(time.monotonic() - t0, 1)
        if "controller" in rec:
            try:
                rec["evidence"] = harvest(out, mode, rec["controller"])
            except Exception as exc:  # noqa: BLE001
                rec["harvest_error"] = f"{type(exc).__name__}: {exc}"
                rec["harvest_traceback"] = traceback.format_exc()
            if "verdict" not in rec:
                rec["verdict"] = verdict(mode, rec)
        rec["finished_utc"] = C.utc()
        C.write_json(out / "CLOSEOUT.json", rec)
        log(json.dumps({"mode": mode, "verdict": rec.get("verdict"), "wall_s": rec.get("wall_s")}, default=str)[:3000])
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["L1", "L2"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rejudge", action="store_true", help="recompute the verdict of an existing CLOSEOUT.json")
    ap.add_argument("--prefer", choices=["grass", "tree"], default=PREFER)
    ap.add_argument("--fire-size", type=float, default=FIRE_SIZE)
    ap.add_argument("--fire-sample-s", type=float, default=FIRE_SAMPLE_S)
    ap.add_argument("--min-r", type=int, default=PLANT_MIN_R)
    ap.add_argument("--max-r", type=int, default=PLANT_MAX_R)
    args = ap.parse_args()
    PLANT_MIN_R = max(args.min_r, 2)
    PLANT_MAX_R = min(max(args.max_r, PLANT_MIN_R), 25)
    PREFER = args.prefer
    FIRE_SIZE = min(max(args.fire_size, 0.1), 1.0)
    FIRE_SAMPLE_S = max(args.fire_sample_s, 0.5)
    if args.rejudge:
        path = Path(args.out).resolve() / "CLOSEOUT.json"
        closeout = json.loads(path.read_text(encoding="utf-8"))
        closeout.setdefault("verdict_original", closeout.get("verdict"))
        closeout["verdict"] = verdict(args.mode, closeout)
        closeout["rejudged_utc"] = C.utc()
        C.write_json(path, closeout)
        log(json.dumps(closeout["verdict"], default=str))
        raise SystemExit(0)
    raise SystemExit(main(args))
