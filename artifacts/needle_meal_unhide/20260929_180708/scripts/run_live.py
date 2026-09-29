"""HIERARCHY-THAW-05 live run: LIVE_RUN.lock -> preflight -> disposable copy -> launch/load -> TPS -> probe -> stop.

Adapted from artifacts/worktable_bill_probe/20260929_171829/scripts/run_live.py (same lock protocol, preflight,
disposable copy and stop). Reuses scripts/night_run/ (launch_load.py, tps_probe.py, stop_rw.py, common.py).
Isolated profile BOT_DISPOSABLE_TEST only (savedatafolder runtime/rimworld_data); base v21_base_worktable is
copied to a night_nm_* disposable, never written. Wall-clock budget after the lock: 600 s.

Controller env for the probe: FOOD_THAW_02_ENABLED=true, NEEDLE_MEAL_BILL_ENABLED=true, AI_MODE=needle,
NEEDLE_ENABLED=true, CLOUD_ENABLED=false, COUNCIL_ENABLED=false; the Needle tool-index sidecar goes to a
scratch path so the production sidecar is not rewritten.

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

SCRIPTS = Path(__file__).resolve().parent
STAMP_DIR = SCRIPTS.parent
REPO = Path(__file__).resolve().parents[4]
NIGHT = REPO / "scripts" / "night_run"
sys.path.insert(0, str(NIGHT))
import common as C  # noqa: E402

LOCK = REPO / "runtime" / "LIVE_RUN.lock"
LOCK_POLL_S = 60.0
LOCK_WAIT_MAX_S = 40 * 60.0
LOCK_STALE_S = 30 * 60.0
BUDGET_S = 600.0
STOP_RESERVE_S = 100.0
BASE = "v21_base_worktable"
TASK = "needle_meal_unhide:HIERARCHY-THAW-05"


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
            print(f"lock busy age={round(age)}s rimworld_running={running}", flush=True)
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
    rec["steps"].append({"step": name, "exit": code, "elapsed_s": round(time.monotonic() - t0, 1), "tail": tail})
    print(f"step {name} exit={code}", flush=True)
    return code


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
    run_name = f"run_{time.strftime('%H%M%S')}"
    out = STAMP_DIR / run_name
    out.mkdir(parents=True, exist_ok=True)
    stem = f"night_nm_{STAMP_DIR.name}"
    expected_sha = C.BASE_SAVES[BASE]
    base_path = C.isolated_save_path(BASE)
    rec: dict[str, Any] = {"schema": "NEEDLE_MEAL_UNHIDE_LIVE_V1", "task": TASK, "base_save": BASE,
                           "base_sha256_expected": expected_sha, "started_utc": C.utc(), "git_head": C.git_head(),
                           "src_tree_sha256": C.src_tree_hash(), "steps": []}
    rec["base_sha256_before_lock"] = C.sha256_file(base_path)
    summary = out / "LIVE_SUMMARY.json"
    if not acquire_lock(rec):
        rec["verdict"] = "NOT_EXERCISED_LOCK_BUSY"
        C.write_json(summary, rec)
        print(rec["verdict"], flush=True)
        return 0
    started_game = False
    t0 = time.monotonic()
    try:
        rec["preflight"] = {
            "rimworld_running": rimworld_running(),
            "modsconfig_order": C.modsconfig_order(),
            "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
            "prefs": C.prefs_values(),
            "prefs_exact": C.prefs_values() == C.PREFS_EXPECTED,
            "rimapi_dll_sha_ok": C.sha256_file(C.RIMAPI_DLL) == C.PINNED_RIMAPI_DLL_SHA,
            "base_save_sha_ok": base_path.is_file() and C.sha256_file(base_path) == expected_sha,
            "normal_profile_before": C.normal_profile_hashes()["protected_set_sha256"],
            "cpu_busy_pct": C.cpu_busy_pct(),
            "memory": C.memory_status(),
        }
        pf = rec["preflight"]
        blockers = [k for k in ("modsconfig_exact", "prefs_exact", "rimapi_dll_sha_ok", "base_save_sha_ok") if not pf[k]]
        if pf["rimworld_running"]:
            blockers.append("rimworld_already_running")
        if blockers:
            rec["verdict"] = "BLOCKED_PREFLIGHT"
            rec["blockers"] = blockers
            return 0
        C.assert_disposable_name(stem)
        dst = C.isolated_save_path(stem)
        shutil.copy2(base_path, dst)
        sha = C.sha256_file(dst)
        rec["disposable_save"] = {"stem": stem, "sha256": sha}
        live_dir = REPO / "runtime" / "scratch_meal" / "live"
        live_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["RIMPLAYER_DB"] = str(live_dir / f"{run_name}.sqlite3")
        env["INTELLIGENCE_DB_PATH"] = str(live_dir / f"{run_name}_intel.db")
        env["AI_MODE"] = "needle"
        env["NEEDLE_ENABLED"] = "true"
        env["CLOUD_ENABLED"] = "false"
        env["COUNCIL_ENABLED"] = "false"
        env["FOOD_THAW_02_ENABLED"] = "true"
        env["NEEDLE_MEAL_BILL_ENABLED"] = "true"
        env["NEEDLE_TOOL_INDEX_PATH"] = str(live_dir / f"{run_name}_tools.idx")
        rec["controller_env"] = {k: env[k] for k in ("AI_MODE", "NEEDLE_ENABLED", "CLOUD_ENABLED", "COUNCIL_ENABLED",
                                                     "FOOD_THAW_02_ENABLED", "NEEDLE_MEAL_BILL_ENABLED")}
        started_game = True
        code = step("launch_load", [str(NIGHT / "launch_load.py"), "--save", stem, "--sha", str(sha),
                                    "--out", str(out / "launch.json"), "--run-id", "nm-launch"], 300, env, rec)
        if code == 0:
            step("tps_probe", [str(NIGHT / "tps_probe.py"), "--out", str(out / "tps.json"), "--window-s", "60",
                               "--run-id", "nm-tps"], 95, env, rec)
            remaining = BUDGET_S - (time.monotonic() - t0) - STOP_RESERVE_S
            if remaining < 60:
                rec["probe_skipped"] = "budget"
            else:
                probe_budget = min(200.0, remaining - 30.0)
                step("needle_meal_probe", [str(SCRIPTS / "needle_meal_probe.py"), "--out",
                                           str(out / "needle_meal_probe.json"), "--run-id", f"nm-{run_name}",
                                           "--budget-s", f"{probe_budget - 40:.0f}"], probe_budget, env, rec)
        step("stop_rw", [str(NIGHT / "stop_rw.py"), "--out", str(out / "stop.json"), "--probe-s", "10",
                         "--run-id", "nm-stop"], 125, env, rec)
    finally:
        if started_game and rimworld_running():
            rec["final_kill"] = C.kill_isolated_rimworld()
            time.sleep(5)
        rec["rimworld_running_at_end"] = rimworld_running()
        rec["elapsed_after_lock_s"] = round(time.monotonic() - t0, 1)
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
            rec["normal_profile_unchanged"] = rec["normal_profile_after"] == (rec.get("preflight") or {}).get(
                "normal_profile_before")
            rec["base_sha256_after"] = C.sha256_file(base_path)
            rec["base_save_sha_after_ok"] = rec["base_sha256_after"] == expected_sha
            rec["modsconfig_exact_after"] = tuple(C.modsconfig_order()) == C.EXPECTED_MODS
            rec["prefs_exact_after"] = C.prefs_values() == C.PREFS_EXPECTED
            dst = C.isolated_save_path(stem)
            if dst.is_file():
                C.assert_disposable_name(stem)
                dst.unlink()
                rec["disposable_save_deleted"] = True
        except Exception as exc:  # noqa: BLE001
            rec["post_error"] = f"{type(exc).__name__}: {exc}"
        tps = C.read_json(out / "tps.json") or {}
        stop = C.read_json(out / "stop.json") or {}
        rec["tps"] = tps.get("tps")
        rec["tps_decision"] = tps.get("decision")
        rec["tps_at_stop"] = (stop.get("tick_probe") or {}).get("tps")
        probe = C.read_json(out / "needle_meal_probe.json") or {}
        rec["probe_result"] = probe.get("result")
        rec["probe_checks"] = probe.get("checks")
        if "verdict" not in rec:
            rec["verdict"] = rec["probe_result"] or "NOT_EXERCISED"
        rec["finished_utc"] = C.utc()
        C.write_json(summary, rec)
        secrets = C.secret_values()
        for p in out.glob("*.json"):
            redact(p, secrets)
    print(json.dumps({k: rec.get(k) for k in ("verdict", "tps", "tps_at_stop", "elapsed_after_lock_s",
                                              "lock_released", "probe_result")}, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
