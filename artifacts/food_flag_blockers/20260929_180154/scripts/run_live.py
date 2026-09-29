"""Food-flag blockers live run: LIVE_RUN.lock -> preflight -> launch/load disposable -> TPS -> probe create
-> probe reload (fresh process = controller restart) -> stop.

Adapted from artifacts/sliver_zone_fix/20260929_171928/scripts/run_live.py; reuses scripts/night_run/
(launch_load.py, tps_probe.py, stop_rw.py, common.py). Isolated profile BOT_DISPOSABLE_TEST only
(savedatafolder runtime/rimworld_data); the base save is copied, never written. Wall-clock budget for
everything after the lock: 600 s. The lock is removed only after the game has stopped. Only the RimWorld
process this run launched is ever force-stopped.

Usage: run_live.py [--base v21_base_worktable|v21_base_manualprio] [--tag run1]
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

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[4]
NIGHT = REPO / "scripts" / "night_run"
sys.path.insert(0, str(NIGHT))
import common as C  # noqa: E402

TASK = "food_flag_blockers_default_on"
LOCK = REPO / "runtime" / "LIVE_RUN.lock"
LOCK_POLL_S = 60.0
LOCK_WAIT_MAX_S = 40 * 60.0
LOCK_STALE_S = 30 * 60.0
BUDGET_S = 600.0
TPS_MIN = 300.0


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
            print(json.dumps({"lock_busy": polls[-1]}), flush=True)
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
    print(json.dumps({"step": name, "exit": code, "elapsed_s": rec["steps"][-1]["elapsed_s"]}), flush=True)
    return code


def own_pid(out: Path) -> int | None:
    launch = C.read_json(out / "launch.json") or {}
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


def verdicts(create: dict[str, Any], reload_: dict[str, Any], tps: Any) -> dict[str, str]:
    weak = not isinstance(tps, (int, float)) or tps < TPS_MIN
    out: dict[str, str] = {}
    created = (create.get("steps") or {}).get("create_farm") or {}
    new_ids = [z.get("id") for z in created.get("new_zones") or []]
    occ = reload_.get("occupancy_reloaded") or {}
    reloaded_ids = {int(k) for k in (occ.get("applicable") or {})}
    second = reload_.get("second_admission") or {}
    a_ok = bool(new_ids) and set(new_ids) <= reloaded_ids and (occ.get("reloaded_rows") or 0) > 0 and (
        second.get("created_rect_again") == second.get("refusal_code"))
    survey = (create.get("steps") or {}).get("survey_check_zone") or {}
    b_ok = bool(survey.get("parsed_ok")) and survey.get("zones_unchanged") is True and bool(
        (create.get("steps") or {}).get("refine_chosen", {}).get("valid_after"))
    c_ok = bool(created.get("full_size")) and created.get("result") == "SUCCESS"
    without = second.get("without_persisted") or {}
    a2_ok = "next_farm_body" in second and second.get("next_farm_with_persisted") is None and (
        without.get("next_farm") == second.get("refusal_code"))
    b2_ok = bool(survey.get("zone_issue_row_keys")) and bool(survey.get("footprints_after"))
    second_farm = (reload_.get("steps") or {}).get("second_farm") or {}
    c2_ok = bool(second_farm.get("full_size")) and second_farm.get("result") == "SUCCESS"
    for key, ok, ran in (("a_footprint_reload", a_ok, bool(reload_)), ("b_check_zone_shape", b_ok, bool(survey)),
                         ("c_full_size_zone", c_ok, bool(created)),
                         ("a2_second_admission_decided_by_persisted", a2_ok, bool(second)),
                         ("b2_zone_rows_captured_and_surveyed", b2_ok, bool(survey)),
                         ("c2_second_farm_full_size", c2_ok, bool(second_farm))):
        if not ran:
            out[key] = "NOT_EXERCISED"
        elif not ok:
            out[key] = "FAIL"
        else:
            out[key] = "PARTIAL_WEAK_EVIDENCE_LOW_TPS" if weak else "PASS"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="v21_base_worktable")
    ap.add_argument("--tag", default="run1")
    ns = ap.parse_args()
    out = ROOT / ns.tag
    out.mkdir(parents=True, exist_ok=True)
    (out / "EVIDENCE").mkdir(exist_ok=True)
    base = ns.base
    stem = f"night_ffb_{ROOT.name}_{ns.tag}"
    rec: dict[str, Any] = {"schema": "FOOD_FLAG_BLOCKERS_LIVE_V1", "task": TASK, "base": base, "tag": ns.tag,
                           "started_utc": C.utc(), "git_head": C.git_head(), "steps": []}
    summary = out / "LIVE_SUMMARY.json"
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
            "base_save_sha_before": C.sha256_file(C.isolated_save_path(base)),
            "base_save_sha_ok": C.sha256_file(C.isolated_save_path(base)) == C.BASE_SAVES[base],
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
        C.assert_disposable_name(stem)
        dst = C.isolated_save_path(stem)
        shutil.copy2(C.isolated_save_path(base), dst)
        sha = C.sha256_file(dst)
        rec["disposable_save"] = {"stem": stem, "sha256": sha}
        live_dir = REPO / "runtime" / "scratch_ffb" / "live"
        live_dir.mkdir(parents=True, exist_ok=True)
        db = live_dir / f"{ROOT.name}_{ns.tag}.sqlite3"
        if db.exists():
            db.unlink()
        env = dict(os.environ)
        env["RIMPLAYER_DB"] = str(db)
        env["FOOD_THAW_02_ENABLED"] = "true"
        t0 = time.monotonic()
        rec["launch_monotonic_budget_s"] = BUDGET_S
        started_game = True
        probe = ROOT / "scripts" / "ffb_probe.py"
        code = step("launch_load", [str(NIGHT / "launch_load.py"), "--save", stem, "--sha", str(sha),
                                    "--out", str(out / "launch.json"), "--run-id", "ffb-launch"], 300, env, rec)
        if code == 0:
            step("tps_probe", [str(NIGHT / "tps_probe.py"), "--out", str(out / "tps.json"), "--window-s", "60",
                               "--run-id", "ffb-tps"], 95, env, rec)
            remaining = BUDGET_S - (time.monotonic() - t0) - 130
            if remaining > 60:
                step("probe_create", [str(probe), "--phase", "create", "--out", str(out / "probe_create.json"),
                                      "--run-id", "ffb-controller-1"], min(120.0, remaining / 2), env, rec)
                remaining = BUDGET_S - (time.monotonic() - t0) - 130
                if remaining > 30:
                    step("probe_reload", [str(probe), "--phase", "reload", "--out", str(out / "probe_reload.json"),
                                          "--create-json", str(out / "probe_create.json"),
                                          "--run-id", "ffb-controller-2"], min(120.0, remaining), env, rec)
                else:
                    rec["probe_reload_skipped"] = "budget"
            else:
                rec["probe_skipped"] = "budget"
        step("stop_rw", [str(NIGHT / "stop_rw.py"), "--out", str(out / "stop.json"), "--probe-s", "10",
                         "--run-id", "ffb-stop"], 125, env, rec)
        rec["elapsed_after_lock_s"] = round(time.monotonic() - t0, 1)
    finally:
        if started_game and rimworld_running():
            rec["final_kill"] = kill_own(own_pid(out))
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
            rec["base_save_sha_after"] = C.sha256_file(C.isolated_save_path(base))
            rec["base_save_sha_after_ok"] = rec["base_save_sha_after"] == C.BASE_SAVES[base]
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
        create = C.read_json(out / "probe_create.json") or {}
        reload_ = C.read_json(out / "probe_reload.json") or {}
        rec["tps"] = tps.get("tps")
        rec["tps_decision"] = tps.get("decision")
        rec["tps_at_stop"] = (stop.get("tick_probe") or {}).get("tps")
        if "verdict" not in rec:
            rec["verdicts"] = verdicts(create, reload_, rec["tps"])
            vals = set(rec["verdicts"].values())
            rec["verdict"] = "PASS" if vals == {"PASS"} else "FAIL" if "FAIL" in vals else "PARTIAL"
        rec["finished_utc"] = C.utc()
        C.write_json(summary, rec)
        secrets = C.secret_values()
        for p in list(out.glob("*.json")) + list((out / "EVIDENCE").glob("*.json")):
            redact(p, secrets)
    print(json.dumps({k: rec.get(k) for k in ("verdict", "verdicts", "tps", "tps_at_stop", "lock_released")},
                     default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
