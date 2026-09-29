"""Sliver-zone fix live run: LIVE_RUN.lock -> preflight -> launch/load disposable -> TPS -> sliver probe -> stop.

Adapted from artifacts/food_thaw_02/20260929_150226/scripts/run_live.py; reuses scripts/night_run/
(launch_load.py, tps_probe.py, stop_rw.py, common.py). Isolated profile BOT_DISPOSABLE_TEST only
(savedatafolder runtime/rimworld_data); the base save is copied, never written. Wall-clock budget for
everything after the lock: 600 s. The lock is removed only after the game has stopped. Only the
RimWorld process this run launched is ever force-stopped.

Usage: run_live.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[4]
NIGHT = REPO / "scripts" / "night_run"
sys.path.insert(0, str(NIGHT))
import common as C  # noqa: E402

TASK = "sliver_zone_fix_OQ1"
LOCK = REPO / "runtime" / "LIVE_RUN.lock"
LOCK_POLL_S = 60.0
LOCK_WAIT_MAX_S = 40 * 60.0
LOCK_STALE_S = 30 * 60.0
BUDGET_S = 600.0
BASE = "v21_base_manualprio"
STEM = f"night_sliver_{OUT.name}"
TPS_MIN = 300.0
CORE_CHECKS = ("flag_on", "zones_read_ok", "valid_farm_candidates_admissible", "recorded_farm_A_not_valid",
               "B_refused_locally", "B_no_post", "no_sliver_zone", "new_zone_meets_rect_minimum",
               "new_zones_only_from_router")


def rimworld_running() -> bool:
    return any(isinstance(p.get("pid"), int) for p in C.rimworld_processes())


def acquire_lock(rec: dict[str, Any]) -> bool:
    waited = 0.0
    polls: list[dict[str, Any]] = []
    while True:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - LOCK.stat().st_mtime
                holder = LOCK.read_text(encoding="utf-8", errors="replace")[:300]
            except OSError:
                time.sleep(1.0)
                waited += 1.0
                if waited >= LOCK_WAIT_MAX_S:
                    rec["lock_polls"] = polls
                    return False
                continue
            running = rimworld_running()
            polls.append({"utc": C.utc(), "age_s": round(age), "holder": holder, "rimworld_running": running})
            if age > LOCK_STALE_S and not running:
                polls[-1]["action"] = "stale_lock_removed"
                try:
                    LOCK.unlink()
                except OSError:
                    pass
                continue
            if waited >= LOCK_WAIT_MAX_S:
                rec["lock_polls"] = polls
                return False
            time.sleep(LOCK_POLL_S)
            waited += LOCK_POLL_S
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"task": TASK, "pid": os.getpid(), "start_utc": C.utc()}))
        rec["lock_polls"] = polls
        rec["lock_waited_s"] = waited
        return True


def step(name: str, args: list[str], timeout: float, env: dict[str, str], rec: dict[str, Any]) -> int | None:
    t0 = time.monotonic()
    try:
        cp = subprocess.run([sys.executable, *args], cwd=str(REPO), env=env, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout, check=False)
        code: int | None = cp.returncode
        tail = (cp.stdout or "")[-1500:] + (cp.stderr or "")[-1500:]
    except subprocess.TimeoutExpired:
        code, tail = None, "TIMEOUT"
    rec["steps"].append({"step": name, "exit": code, "elapsed_s": round(time.monotonic() - t0, 1),
                         "tail": tail})
    return code


def own_pid() -> int | None:
    launch = C.read_json(OUT / "launch.json") or {}
    pid = launch.get("popen_pid")
    return pid if isinstance(pid, int) else None


def kill_own(pid: int | None) -> dict[str, Any]:
    """Force-stop only the RimWorld this run launched (isolated command line and matching pid)."""
    procs = C.rimworld_processes()
    mine = [p for p in procs if p.get("pid") == pid and p.get("isolated")]
    for p in mine:
        subprocess.run(["taskkill", "/PID", str(p["pid"]), "/F"], capture_output=True, check=False)
    return {"own_pid": pid, "killed": [p["pid"] for p in mine],
            "left_alone": [p.get("pid") for p in procs if p not in mine]}


def redact(path: Path, secrets: list[str]) -> None:
    if not path.is_file() or not secrets:
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    clean = text
    for value in secrets:
        clean = clean.replace(value, "<redacted>")
    if clean != text:
        path.write_text(clean, encoding="utf-8")


def main() -> int:
    rec: dict[str, Any] = {"schema": "SLIVER_ZONE_FIX_LIVE_V1", "task": TASK, "started_utc": C.utc(),
                           "git_head": C.git_head(), "steps": []}
    summary = OUT / "LIVE_SUMMARY.json"
    if not acquire_lock(rec):
        rec["verdict"] = "NOT_EXERCISED_LOCK_BUSY"
        C.write_json(summary, rec)
        print(rec["verdict"], flush=True)
        return 0
    started_game = False
    try:
        rec["preflight"] = {
            "rimworld_running": rimworld_running(),
            "modsconfig_order": C.modsconfig_order(),
            "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
            "prefs": C.prefs_values(),
            "prefs_exact": C.prefs_values() == C.PREFS_EXPECTED,
            "rimapi_dll_sha_ok": C.sha256_file(C.RIMAPI_DLL) == C.PINNED_RIMAPI_DLL_SHA,
            "base_save_sha_ok": C.sha256_file(C.isolated_save_path(BASE)) == C.BASE_SAVES[BASE],
            "normal_profile_before": C.normal_profile_hashes()["protected_set_sha256"],
            "cpu_busy_pct": C.cpu_busy_pct(),
            "memory": C.memory_status(),
        }
        pf = rec["preflight"]
        blockers = [k for k in ("modsconfig_exact", "prefs_exact", "rimapi_dll_sha_ok", "base_save_sha_ok")
                    if not pf[k]]
        if pf["rimworld_running"]:
            blockers.append("rimworld_already_running")
        if blockers:
            rec["verdict"] = "BLOCKED_PREFLIGHT"
            rec["blockers"] = blockers
            return 0
        C.assert_disposable_name(STEM)
        dst = C.isolated_save_path(STEM)
        shutil.copy2(C.isolated_save_path(BASE), dst)
        sha = C.sha256_file(dst)
        rec["disposable_save"] = {"stem": STEM, "sha256": sha}
        live_dir = REPO / "runtime" / "scratch_sliver" / "live"
        live_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["RIMPLAYER_DB"] = str(live_dir / f"{OUT.name}.sqlite3")
        env["FOOD_THAW_02_ENABLED"] = "true"
        t0 = time.monotonic()
        rec["launch_monotonic_budget_s"] = BUDGET_S
        started_game = True
        code = step("launch_load", [str(NIGHT / "launch_load.py"), "--save", STEM, "--sha", str(sha),
                                    "--out", str(OUT / "launch.json"), "--run-id", "sliver-launch"], 300, env, rec)
        if code == 0:
            step("tps_probe", [str(NIGHT / "tps_probe.py"), "--out", str(OUT / "tps.json"), "--window-s", "60",
                               "--run-id", "sliver-tps"], 95, env, rec)
            remaining = BUDGET_S - (time.monotonic() - t0) - 130
            if remaining > 30:
                step("sliver_probe", [str(OUT / "scripts" / "sliver_probe.py"), "--out",
                                      str(OUT / "sliver_probe.json"), "--run-id", "sliver-probe"],
                     min(90.0, remaining), env, rec)
            else:
                rec["sliver_probe_skipped"] = "budget"
        step("stop_rw", [str(NIGHT / "stop_rw.py"), "--out", str(OUT / "stop.json"), "--probe-s", "10",
                         "--run-id", "sliver-stop"], 125, env, rec)
        rec["elapsed_after_lock_s"] = round(time.monotonic() - t0, 1)
    finally:
        if started_game and rimworld_running():
            rec["final_kill"] = kill_own(own_pid())
            time.sleep(5)
        rec["rimworld_running_at_end"] = rimworld_running()
        if not started_game or not rec["rimworld_running_at_end"]:
            try:
                LOCK.unlink()
                rec["lock_released"] = True
            except OSError as exc:
                rec["lock_released"] = f"{type(exc).__name__}: {exc}"
        else:
            rec["lock_released"] = False
        try:
            rec["normal_profile_after"] = C.normal_profile_hashes()["protected_set_sha256"]
            rec["base_save_sha_after_ok"] = C.sha256_file(C.isolated_save_path(BASE)) == C.BASE_SAVES[BASE]
            rec["modsconfig_exact_after"] = tuple(C.modsconfig_order()) == C.EXPECTED_MODS
            rec["prefs_exact_after"] = C.prefs_values() == C.PREFS_EXPECTED
            dst = C.isolated_save_path(STEM)
            if dst.is_file():
                C.assert_disposable_name(STEM)
                dst.unlink()
                rec["disposable_save_deleted"] = True
        except Exception as exc:  # noqa: BLE001
            rec["post_error"] = f"{type(exc).__name__}: {exc}"
        tps = C.read_json(OUT / "tps.json") or {}
        stop = C.read_json(OUT / "stop.json") or {}
        probe = C.read_json(OUT / "sliver_probe.json") or {}
        rec["tps"] = tps.get("tps")
        rec["tps_decision"] = tps.get("decision")
        rec["tps_at_stop"] = (stop.get("tick_probe") or {}).get("tps")
        rec["probe_checks"] = probe.get("checks")
        if "verdict" not in rec:
            checks = probe.get("checks") or {}
            if not checks:
                rec["verdict"] = "NOT_EXERCISED"
            elif not all(checks.get(k) for k in CORE_CHECKS):
                rec["verdict"] = "FAIL"
            elif not isinstance(rec["tps"], (int, float)) or rec["tps"] < TPS_MIN:
                rec["verdict"] = "PARTIAL_WEAK_EVIDENCE_LOW_TPS"
            else:
                rec["verdict"] = "PASS"
        rec["finished_utc"] = C.utc()
        C.write_json(summary, rec)
        secrets = C.secret_values()
        for p in OUT.glob("*.json"):
            redact(p, secrets)
    print(json.dumps({k: rec.get(k) for k in ("verdict", "tps", "tps_at_stop", "probe_checks", "lock_released")},
                     default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
