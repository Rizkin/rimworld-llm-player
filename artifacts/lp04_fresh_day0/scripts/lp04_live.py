"""LP-04 fresh-map day-0 live run with FOOD_THAW_02_ENABLED on (ADR-V2_1-FOOD-THAW-02 §12.8.1 / §13 / §14).

Launch + load a disposable copy of v21_base_manualprio (only to have a world and a seeded save config), then the
controller (lp04_controller.py) starts a NEW Crashlanded colony through the existing lifecycle start_game path and
plays day 0 under GameLoop with the food flag on. Evidence: the stockpile_create response (``zone_id`` key), the
recorded stockpile footprint, and the day-0 farm create admitted or refused visibly. Flag default untouched.

Reuses the pre-night harness (lock, launch_load, tps_probe, stop_rw). Base saves copied, never written; only the
RimWorld this run launched is ever force-stopped; disposable ``nightlp4_*`` saves deleted at the end.

Usage: lp04_live.py --out DIR
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PNC = REPO / "artifacts" / "pre_night_checks" / "20260929_185231" / "scripts" / "pnc_live.py"
spec = importlib.util.spec_from_file_location("pnc_live", PNC)
assert spec is not None and spec.loader is not None
P = importlib.util.module_from_spec(spec)
sys.modules["pnc_live"] = P
spec.loader.exec_module(P)
C = P.C
PY = sys.executable

BASE = "v21_base_manualprio"
PREFIX = "nightlp4_"
WALL_CAP_S = 25 * 60.0
CONTROLLER_S = 15 * 60.0
FLAGS = {"FOOD_THAW_02_ENABLED": "true", "NEEDLE_MEAL_BILL_ENABLED": "false", "AI_MODE": "needle",
         "NEEDLE_ENABLED": "true", "CLOUD_ENABLED": "false", "COUNCIL_ENABLED": "false",
         "COMMITMENTS_ENABLED": "false", "COMMITMENT_ACTIONS_ENABLED": "false",
         "NEEDLE_COMMITMENT_SCHEMA_ENABLED": "false", "MONITORING_ENABLED": "false", "FIRE_THAW_ENABLED": "false"}


def trace_events(out: Path) -> list[dict[str, Any]]:
    path = out / "TRACE.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def footprint_rows(db: Path) -> list[dict[str, Any]]:
    if not db.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute("SELECT * FROM zone_footprints ORDER BY seq")]
        finally:
            con.close()
    except sqlite3.Error as exc:
        return [{"read_error": str(exc)}]


def run_controller(out: Path, env: dict[str, str], budget_s: float) -> dict[str, Any]:
    so = (out / "controller_stdout.log").open("w", encoding="utf-8")
    se = (out / "controller_stderr.log").open("w", encoding="utf-8")
    cmd = [PY, "-u", str(HERE / "lp04_controller.py")]
    proc = subprocess.Popen(cmd, cwd=str(REPO), env={**env, **FLAGS, "LP4_OUT": str(out)}, stdout=so, stderr=se,
                            creationflags=C.CREATE_NO_WINDOW)
    rec: dict[str, Any] = {"pid": proc.pid, "spawn_utc": C.utc(), "budget_s": round(budget_s, 1), "flags": FLAGS}
    t = time.monotonic()
    stop = "BUDGET_REACHED"
    farm_seen_at: float | None = None
    try:
        while True:
            if proc.poll() is not None:
                stop = "CONTROLLER_EXIT"
                break
            if time.monotonic() - t >= budget_s:
                break
            ev = [e for e in trace_events(out) if e.get("event") == "execute"]
            stock = [e for e in ev if e.get("kind") == "stockpile_create"]
            farm = [e for e in ev if e.get("kind") == "growing_zone_create"]
            if stock and farm and farm_seen_at is None:
                farm_seen_at = time.monotonic()
            if farm_seen_at is not None and time.monotonic() - farm_seen_at >= 60.0:
                stop = "DAY0_ZONES_OBSERVED"
                break
            time.sleep(5.0)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=45)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=30)
                stop += "_KILLED"
        so.close()
        se.close()
    rec.update({"exit_code": proc.returncode, "stop_reason": stop, "wall_s": round(time.monotonic() - t, 1),
                "end_utc": C.utc(), "footprint_rows": footprint_rows(out / "ledger" / "rimplayer.sqlite3")})
    return rec


def main(ns: argparse.Namespace) -> int:
    out = Path(ns.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    rec: dict[str, Any] = {"task": "lp04_fresh_day0", "started_local": dt.datetime.now().isoformat(timespec="seconds"),
                           "base_save": BASE, "prefix": PREFIX, "flags": FLAGS, "git_head": C.git_head()}
    rec["static_before"] = sb = P.static_checks()
    if not (sb["modsconfig_exact"] and sb["prefs_pinned"] and sb["rimapi_dll_pinned"]
            and all(sb["base_saves_match"].values())):
        rec["verdict"] = "NOT_EXERCISED_PREFLIGHT"
        C.write_json(out / "CLOSEOUT.json", rec)
        return 1
    P.LOCK_WAIT_S = 0.0
    rec["lock"] = P.acquire_lock("lp04_fresh_day0")
    if not rec["lock"]["acquired"]:
        rec["verdict"] = "NOT_EXERCISED_LOCK_BUSY"
        C.write_json(out / "CLOSEOUT.json", rec)
        return 0
    t0 = time.monotonic()
    env = P.env_for(out, PREFIX)
    started_rw = False
    try:
        if [p for p in C.rimworld_processes() if isinstance(p.get("pid"), int)]:
            rec["verdict"] = "NOT_EXERCISED_FOREIGN_RIMWORLD"
            return 0
        name = f"{PREFIX}A"
        C.assert_disposable_name(name)
        P.delete_disposables(PREFIX)
        src = C.isolated_save_path(BASE)
        if C.sha256_file(src) != C.BASE_SAVES[BASE]:
            raise RuntimeError("base save sha changed")
        shutil.copy2(src, C.isolated_save_path(name))
        started_rw = True
        code = P.sub([PY, str(P.NIGHT / "launch_load.py"), "--save", name, "--sha", C.BASE_SAVES[BASE],
                      "--out", str(out / "LAUNCH_LOAD.json"), "--run-id", "lp04-launch"],
                     env, 300.0, out / "launch_load.log")
        launch = C.read_json(out / "LAUNCH_LOAD.json") or {}
        rec["launch_load"] = {"exit_code": code, **{k: launch.get(k) for k in ("ok", "blocker", "popen_pid",
                                                                              "elapsed_s")}}
        if code != 0 or not launch.get("ok"):
            rec["verdict"] = "NOT_EXERCISED_START_FAILURE"
            return 0
        code = P.sub([PY, str(P.NIGHT / "tps_probe.py"), "--out", str(out / "TPS_pre.json"), "--window-s", "30",
                      "--run-id", "lp04-tps", "--recheck"], env, 120.0, out / "tps_pre.log")
        tps = C.read_json(out / "TPS_pre.json") or {}
        rec["tps_pre"] = {"exit_code": code, **{k: tps.get(k) for k in ("decision", "tps", "window_s", "ticks")}}
        budget = min(CONTROLLER_S, WALL_CAP_S - (time.monotonic() - t0) - 180.0)
        rec["controller"] = run_controller(out, env, budget)
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        if started_rw:
            code = P.sub([PY, str(P.NIGHT / "stop_rw.py"), "--out", str(out / "STOP_after.json"), "--probe-s", "15",
                          "--run-id", "lp04-stop"], env, 200.0, out / "stop_after.log")
            stop = C.read_json(out / "STOP_after.json") or {}
            rec["stop_after"] = {"exit_code": code, "tps_post": (stop.get("tick_probe") or {}).get("tps")}
            from rimplayer.launcher import rimworld_pids

            if rimworld_pids():
                own = (C.read_json(out / "LAUNCH_LOAD.json") or {}).get("popen_pid")
                mine = [p for p in C.rimworld_processes() if p.get("isolated") and (own is None or p.get("pid") == own)]
                for p in mine:
                    subprocess.run(["taskkill", "/PID", str(p["pid"]), "/F"], capture_output=True, check=False)
                rec["kill_fallback"] = {"own_pid": own, "killed": [p["pid"] for p in mine]}
                time.sleep(5)
            rec["rimworld_pids_after"] = rimworld_pids()
            rec["disposables_deleted"] = P.delete_disposables(PREFIX)
        rec["lock_released"] = P.release_lock() if not rec.get("rimworld_pids_after") else False
        rec["static_after"] = sa = P.static_checks()
        rec["profile_unchanged"] = sa["normal_profile_sha"] == sb["normal_profile_sha"]
        rec["base_saves_unchanged"] = all(sa["base_saves_match"].values())
        rec["wall_s_after_lock"] = round(time.monotonic() - t0, 1)
        rec["finished_local"] = dt.datetime.now().isoformat(timespec="seconds")
        C.write_json(out / "CLOSEOUT.json", rec)
        secrets = C.secret_values()
        for p in list(out.glob("*.json")) + list(out.glob("*.jsonl")) + list(out.glob("*.log")):
            text = p.read_text(encoding="utf-8", errors="replace")
            clean = text
            for value in secrets:
                clean = clean.replace(value, "<redacted>")
            if clean != text:
                p.write_text(clean, encoding="utf-8")
        C.log(json.dumps({"stop": (rec.get("controller") or {}).get("stop_reason"),
                          "tps": (rec.get("tps_pre") or {}).get("tps"), "lock_released": rec["lock_released"],
                          "wall_s": rec["wall_s_after_lock"]}, default=str))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    raise SystemExit(main(ap.parse_args()))
