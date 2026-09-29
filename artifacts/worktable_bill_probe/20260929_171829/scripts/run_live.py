"""Worktable/bill live runs: LIVE_RUN.lock -> preflight -> disposable copy -> launch/load -> TPS -> probe -> stop.

Modes (one game run each, lock held for that run only, released after the game has fully stopped):
  build  base v21_base_manualprio -> build_worktable.py (FueledStove via blueprint_place) -> save v21_base_worktable
  bill   base v21_base_worktable  -> scripts/night_run/bill_probe.py (LP-03b add/update/suspend/remove)
  meal   base v21_base_worktable  -> meal_probe.py (FOOD-THAW-02 meal-bill path, food_thaw_02_enabled ON)

Reuses scripts/night_run/ (launch_load.py, tps_probe.py, stop_rw.py, common.py). Isolated profile
BOT_DISPOSABLE_TEST only (savedatafolder runtime/rimworld_data); the base save is copied to a night_wt_*
disposable, never written. Wall-clock budget after the lock: 600 s.

Usage: run_live.py --mode build|bill|meal [--base-sha SHA]
"""

from __future__ import annotations

import argparse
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
TPS_MIN = 300.0
TARGET = "v21_base_worktable"
BASES = {"build": "v21_base_manualprio", "bill": TARGET, "meal": TARGET}


def rimworld_running() -> bool:
    return any(isinstance(p.get("pid"), int) for p in C.rimworld_processes())


def acquire_lock(task: str, rec: dict[str, Any]) -> bool:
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
            fh.write(json.dumps({"task": task, "pid": os.getpid(), "start_utc": C.utc()}))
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


def base_sha(mode: str, override: str | None) -> str | None:
    if override:
        return override
    base = BASES[mode]
    if base in C.BASE_SAVES:
        return C.BASE_SAVES[base]
    record = C.read_json(STAMP_DIR / "WORKTABLE_SAVE.json") or {}
    return record.get("sha256")


def main(ns: argparse.Namespace) -> int:
    mode = ns.mode
    run_name = f"run_{mode}_{time.strftime('%H%M%S')}"
    out = STAMP_DIR / run_name
    out.mkdir(parents=True, exist_ok=True)
    task = f"worktable_bill_probe:{mode}"
    base = BASES[mode]
    stem = f"night_wt_{mode}_{STAMP_DIR.name}"
    expected_sha = base_sha(mode, ns.base_sha)
    rec: dict[str, Any] = {"schema": "WORKTABLE_BILL_LIVE_V1", "task": task, "mode": mode, "base_save": base,
                           "base_sha256_expected": expected_sha, "started_utc": C.utc(),
                           "git_head": C.git_head(), "steps": []}
    summary = out / "LIVE_SUMMARY.json"
    if not acquire_lock(task, rec):
        rec["verdict"] = "NOT_EXERCISED_LOCK_BUSY"
        C.write_json(summary, rec)
        print(rec["verdict"], flush=True)
        return 0
    started_game = False
    t0 = time.monotonic()
    try:
        base_path = C.isolated_save_path(base)
        rec["preflight"] = {
            "rimworld_running": rimworld_running(),
            "modsconfig_order": C.modsconfig_order(),
            "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
            "prefs": C.prefs_values(),
            "prefs_exact": C.prefs_values() == C.PREFS_EXPECTED,
            "rimapi_dll_sha_ok": C.sha256_file(C.RIMAPI_DLL) == C.PINNED_RIMAPI_DLL_SHA,
            "base_save_sha_ok": bool(expected_sha) and base_path.is_file()
            and C.sha256_file(base_path) == expected_sha,
            "target_absent": mode != "build" or not any(C.SAVES.glob(f"{TARGET}*.rws")),
            "normal_profile_before": C.normal_profile_hashes()["protected_set_sha256"],
            "cpu_busy_pct": C.cpu_busy_pct(),
            "memory": C.memory_status(),
        }
        pf = rec["preflight"]
        blockers = [k for k in ("modsconfig_exact", "prefs_exact", "rimapi_dll_sha_ok", "base_save_sha_ok",
                                "target_absent") if not pf[k]]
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
        live_dir = REPO / "runtime" / "scratch_wt" / "live"
        live_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["RIMPLAYER_DB"] = str(live_dir / f"{run_name}.sqlite3")
        env["INTELLIGENCE_DB_PATH"] = str(live_dir / f"{run_name}_intel.db")
        env["AI_MODE"] = "none"
        env["NEEDLE_ENABLED"] = "false"
        env["CLOUD_ENABLED"] = "false"
        env["COUNCIL_ENABLED"] = "false"
        env["FOOD_THAW_02_ENABLED"] = "true" if mode == "meal" else "false"
        rec["food_thaw_02_enabled_env"] = env["FOOD_THAW_02_ENABLED"]
        started_game = True
        code = step("launch_load", [str(NIGHT / "launch_load.py"), "--save", stem, "--sha", str(sha),
                                    "--out", str(out / "launch.json"), "--run-id", f"wt-{mode}-launch"],
                    300, env, rec)
        if code == 0:
            step("tps_probe", [str(NIGHT / "tps_probe.py"), "--out", str(out / "tps.json"), "--window-s", "60",
                               "--run-id", f"wt-{mode}-tps"], 95, env, rec)
            remaining = BUDGET_S - (time.monotonic() - t0) - STOP_RESERVE_S
            if remaining < 40:
                rec["probe_skipped"] = "budget"
            elif mode == "build":
                build_s = max(30.0, remaining - 75.0)
                step("build_worktable", [str(SCRIPTS / "build_worktable.py"), "--out", str(out / "build.json"),
                                         "--target", TARGET, "--build-s", f"{build_s:.0f}",
                                         "--run-id", f"wt-build-{STAMP_DIR.name}"], remaining, env, rec)
            elif mode == "bill":
                step("bill_probe", [str(NIGHT / "bill_probe.py"), "--out", str(out / "bill_probe.json"),
                                    "--run-id", f"wt-bill-{run_name}"], min(150.0, remaining), env, rec)
            else:
                step("meal_probe", [str(SCRIPTS / "meal_probe.py"), "--out", str(out / "meal_probe.json"),
                                    "--run-id", f"wt-meal-{run_name}"], min(150.0, remaining), env, rec)
        step("stop_rw", [str(NIGHT / "stop_rw.py"), "--out", str(out / "stop.json"), "--probe-s", "10",
                         "--run-id", f"wt-{mode}-stop"], 125, env, rec)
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
            rec["base_save_sha_after_ok"] = C.sha256_file(C.isolated_save_path(base)) == expected_sha
            rec["modsconfig_exact_after"] = tuple(C.modsconfig_order()) == C.EXPECTED_MODS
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
        probe_file = {"build": "build.json", "bill": "bill_probe.json", "meal": "meal_probe.json"}[mode]
        probe = C.read_json(out / probe_file) or {}
        rec["probe_result"] = probe.get("result")
        if mode == "build" and probe.get("result") == "BUILT_AND_SAVED":
            save = probe.get("save") or {}
            C.write_json(STAMP_DIR / "WORKTABLE_SAVE.json", {
                "save_name": TARGET, "sha256": save.get("sha256"), "bytes": save.get("bytes"),
                "built_from": "v21_base_manualprio", "base_sha256": C.BASE_SAVES["v21_base_manualprio"],
                "run": run_name, "site": probe.get("site"), "work_table_row_raw": probe.get("work_table_row_raw"),
                "tick_before_save": probe.get("tick_before_save"), "recorded_utc": C.utc()})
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=sorted(BASES))
    ap.add_argument("--base-sha", default=None)
    raise SystemExit(main(ap.parse_args()))
