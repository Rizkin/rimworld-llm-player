"""Commitments-act live micro-run (hands-off, ~30 min, commitments + monitoring + commitment actions ON).

Copied from artifacts/v2_phase2_fix/20260928_231206/scripts/micro_runner.py (same CLI/settings as the
Phase 2 fix live run; label, save prefix, schema and the extra COMMITMENT_ACTIONS_ENABLED flag differ):
global checks -> stop RimWorld -> fresh disposable copy of v21_base_manualprio -> launch+load ->
production controller `python -u -m rimplayer run --hybrid-ai --max-days 50` (same CLI as Gate B) with
COUNCIL_ENABLED/COMMITMENTS_ENABLED/MONITORING_ENABLED/COMMITMENT_ACTIONS_ENABLED=true in the process
env only (.env untouched)
-> harvest -> stop -> RUN_CLOSEOUT.json. Per-run ledger and save prefix. No RIMAPI requests from this
process while the controller runs (cost watch reads the run SQLite only). No focus/foreground calls.
Kill: provider spend > $2.00 -> terminate controller (flags stay OFF in committed config).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

sys.path.insert(0, str(C.REPO / "src"))

SCRIPTS = C.STAMP / "scripts"
PY = sys.executable
RUN_BUDGET_S = 1800.0
GRACE_S = 300.0
LAUNCH_TIMEOUT_S = 700.0
STOP_TIMEOUT_S = 180.0
MONITOR_S = 15.0
NO_PROGRESS_S = 180.0
COST_CAP_USD = 2.00
CONTROLLER_CMD = [PY, "-u", "-m", "rimplayer", "run", "--hybrid-ai", "--max-days", "50"]
PHASE2_ENV = {
    "COUNCIL_ENABLED": "true",
    "COMMITMENTS_ENABLED": "true",
    "MONITORING_ENABLED": "true",
    "COMMITMENT_ACTIONS_ENABLED": "true",
}
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
CREATE_NO_WINDOW = 0x08000000
CLOSEOUT_ROOT = C.REPO / "artifacts" / "run_closeout"
STALL_ROOTS = [C.REPO / "artifacts" / "stall_incidents", C.REPO / "runtime" / "stall_incidents"]
RIM_LOG = C.REPO / "runtime" / "logs" / "rimplayer.log"
LABEL, BASE, PREFIX = "commitments_act_on", "v21_base_manualprio", "cact_"
LOG_PATTERNS = {
    "paused_unknown": re.compile(r"paused_unknown", re.I),
    "blocking_dialog": re.compile(r"BLOCKING_DIALOG", re.I),
    "focus_calls": re.compile(r"focus_rimworld_window|SetForegroundWindow|foregrounded|focus rimworld", re.I),
    "stall_candidate": re.compile(r"stall candidate|STALL_CANDIDATE", re.I),
    "engineering_terminal": re.compile(r"engineering terminal|ENGINEERING_SIMULATION_STALLED", re.I),
    "controller_crash": re.compile(r"controller crash", re.I),
    "traceback": re.compile(r"Traceback \(most recent call last\)"),
    "commitments_enabled": re.compile(r"typed commitments enabled"),
    "commitment_actions_enabled": re.compile(r"typed commitments enabled actions=True"),
    "commitment_action_failures": re.compile(
        r"commitment (target build|proposal validation|link record|needle cycle bookkeeping|outcome bookkeeping) failed"
    ),
    "monitoring_enabled": re.compile(r"monitoring scheduler enabled"),
    "commitments_materialized": re.compile(r"commitments materialized"),
    "commitment_failures": re.compile(r"commitment (context build|materialization|monitor) failed"),
    "monitoring_failures": re.compile(r"monitoring (pass|surfacing record) failed"),
    "council_truncated": re.compile(r"Council reply truncated"),
    "observer_callback_failures": re.compile(r"(heartbeat tick|fast poll) callback failed"),
}


def log(msg: str) -> None:
    print(f"{C.utc()} {msg}", flush=True)


def iso_to_epoch(s: str | None) -> float | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp()
    except ValueError:
        return None


def rim_pids() -> list[int]:
    from rimplayer.launcher import rimworld_pids

    return rimworld_pids()


def win_meta() -> dict[str, Any]:
    try:
        from rimplayer.stall_incident import find_rimworld_window_meta

        m = find_rimworld_window_meta()
        return {"iconic": m.is_iconic, "foreground": m.is_foreground}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def spend(db: Path) -> dict[str, Any]:
    from rimplayer.openrouter_budget import durable_spend_usd

    try:
        return durable_spend_usd(db)
    except sqlite3.Error as exc:
        return {"error": str(exc), "tracked_spend": 0.0, "calls": 0}


class Halt(RuntimeError):
    pass


class Micro:
    def __init__(self) -> None:
        before = json.loads((C.STAMP / "work" / "GUARD_BEFORE.json").read_text(encoding="utf-8"))
        self.profile_sha = before["normal_profile"]["protected_set_sha256"]
        self.env_sha = before["env_sha256"]
        self.src_tree = before["src_tree_hash"]
        self.head = before["git_head"]
        self.secrets = C.secret_values()

    def global_checks(self, tag: str) -> dict[str, Any]:
        rec = {
            "utc": C.utc(), "tag": tag,
            "profile_unchanged": C.normal_profile_hashes()["protected_set_sha256"] == self.profile_sha,
            "env_unchanged": C.env_sha256() == self.env_sha,
            "src_tree_unchanged": C.src_tree_hash() == self.src_tree,
            "git_head_unchanged": C.git_head() == self.head,
            "rimapi_dll_pinned": C.sha256_file(C.RIMAPI_DIR / "1.5" / "Assemblies" / "RIMAPI.dll")
            == C.PINNED_RIMAPI_DLL_SHA,
            "base_saves_match": all(C.sha256_file(C.SAVES / f"{b}.rws") == s for b, s in C.BASE_SAVES.items()),
            "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
        }
        C.append_jsonl(C.STAMP / "micro" / "GLOBAL_CHECKS.jsonl", rec)
        bad = [k for k, v in rec.items() if v is False]
        if bad:
            raise Halt(f"GLOBAL_CHECK_FAILED {tag}: {bad}")
        return rec

    def run_env(self, run_dir: Path) -> dict[str, str]:
        env = os.environ.copy()
        for k in ("RIMPLAYER_DB", "INTELLIGENCE_DB_PATH", "RIMPLAYER_SAVE_PREFIX", *PHASE2_ENV):
            env.pop(k, None)
        (run_dir / "ledger").mkdir(parents=True, exist_ok=True)
        env["PYTHONUNBUFFERED"] = "1"
        env["RIMPLAYER_DB"] = str(run_dir / "ledger" / "rimplayer.sqlite3")
        env["INTELLIGENCE_DB_PATH"] = str(run_dir / "ledger" / "intelligence.db")
        env["RIMPLAYER_SAVE_PREFIX"] = PREFIX
        return env

    def sub(self, args: list[str], env: dict[str, str], timeout: float, out: Path) -> tuple[int | None, str]:
        with out.open("w", encoding="utf-8") as fh:
            try:
                p = subprocess.run(args, cwd=str(C.REPO), env=env, stdout=fh, stderr=subprocess.STDOUT,
                                   timeout=timeout, creationflags=CREATE_NO_WINDOW)
                code: int | None = p.returncode
            except subprocess.TimeoutExpired:
                code = None
        return code, out.read_text(encoding="utf-8", errors="replace")[-4000:]

    def stop_rimworld(self, run_dir: Path, env: dict[str, str], tag: str) -> dict[str, Any]:
        out_json = run_dir / f"STOP_{tag}.json"
        code, _tail = self.sub([PY, str(SCRIPTS / "stop_rw.py"), str(out_json)], env, STOP_TIMEOUT_S,
                               run_dir / f"stop_{tag}.log")
        rec: dict[str, Any] = {"exit_code": code}
        if out_json.is_file():
            rec.update(json.loads(out_json.read_text(encoding="utf-8")))
        if rim_pids():
            subprocess.run(["taskkill", "/IM", "RimWorldWin64.exe", "/F"], capture_output=True, check=False)
            time.sleep(5)
            rec["harness_taskkill_fallback"] = True
            rec["pids_after_fallback"] = rim_pids()
        return rec

    def new_files(self, roots: list[Path], since: float, pattern: str) -> list[Path]:
        found: list[Path] = []
        for root in roots:
            if not root.is_dir():
                continue
            for p in root.rglob(pattern):
                try:
                    if p.stat().st_mtime >= since - 2:
                        found.append(p)
                except OSError:
                    continue
        return found

    def progress(self, db: Path, ctrl_end_epoch: float) -> dict[str, Any]:
        m: dict[str, Any] = {"present": db.is_file()}
        if not db.is_file():
            return m
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        try:
            rows = con.execute("SELECT game_tick, created_at FROM dashboard_metric_samples ORDER BY id").fetchall()
            m["dashboard_samples"] = len(rows)
            if rows:
                m["first_tick"], m["last_tick"] = rows[0][0], rows[-1][0]
                m["ticks_advanced"] = int(rows[-1][0]) - int(rows[0][0])
                last_ep = iso_to_epoch(rows[-1][1])
                m["no_progress_s_at_end"] = None if last_ep is None else round(ctrl_end_epoch - last_ep, 1)
            m["actions"] = con.execute("SELECT COUNT(*) FROM actions").fetchone()[0]
        finally:
            con.close()
        return m

    def log_slice(self, run_dir: Path, offset: int) -> dict[str, int]:
        texts: list[str] = []
        if RIM_LOG.is_file():
            size = RIM_LOG.stat().st_size
            with RIM_LOG.open("rb") as fh:
                fh.seek(offset if size >= offset else 0)
                data = fh.read()
            (run_dir / "rimplayer_log_slice.txt").write_bytes(data)
            texts.append(data.decode("utf-8", errors="replace"))
        for name in ("controller_stdout.log", "controller_stderr.log"):
            p = run_dir / name
            if p.is_file():
                texts.append(p.read_text(encoding="utf-8", errors="replace"))
        blob = "\n".join(texts)
        return {k: len(p.findall(blob)) for k, p in LOG_PATTERNS.items()}

    def one_run(self) -> dict[str, Any]:
        run_dir = C.STAMP / "micro" / f"MICRO_RUN_{LABEL}"
        run_dir.mkdir(parents=True, exist_ok=True)
        base_sha = C.BASE_SAVES[BASE]
        save_name = f"{PREFIX}A"
        env = self.run_env(run_dir)
        db = run_dir / "ledger" / "rimplayer.sqlite3"
        rec: dict[str, Any] = {"schema": "V2_COMMITMENTS_ACT_MICRO_RUN_V1", "label": LABEL, "base_save": BASE,
                               "base_save_sha256": base_sha, "save_prefix": PREFIX, "disposable_save": save_name,
                               "controller_cmd": " ".join(CONTROLLER_CMD[1:]), "controller_env_flags": PHASE2_ENV,
                               "run_budget_s": RUN_BUDGET_S, "cost_cap_usd": COST_CAP_USD,
                               "started_utc": C.utc(), "harness_focus_calls": 0,
                               "harness_rimapi_requests_during_controller": 0}
        rec["global_checks_before"] = self.global_checks(f"{LABEL}_before")
        rec["stop_before"] = self.stop_rimworld(run_dir, env, "before")
        if rim_pids():
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = "RimWorld could not be stopped"
            return rec
        for old in C.SAVES.glob(f"{PREFIX}*.rws"):
            old.unlink()
        dst = C.SAVES / f"{save_name}.rws"
        shutil.copy2(C.SAVES / f"{BASE}.rws", dst)
        rec["disposable_save_sha256_at_copy"] = C.sha256_file(dst)
        if rec["disposable_save_sha256_at_copy"] != base_sha:
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = "disposable save copy sha mismatch"
            return rec
        t_launch = time.monotonic()
        code, tail = self.sub([PY, str(SCRIPTS / "launch_load.py"), "--save", save_name, "--sha", base_sha,
                               "--out", str(run_dir / "LAUNCH_LOAD.json")], env, LAUNCH_TIMEOUT_S,
                              run_dir / "launch_load.log")
        launch: dict[str, Any] = {}
        if (run_dir / "LAUNCH_LOAD.json").is_file():
            launch = json.loads((run_dir / "LAUNCH_LOAD.json").read_text(encoding="utf-8"))
        rec["launch_load"] = {"exit_code": code, "wall_s": round(time.monotonic() - t_launch, 1),
                              **{k: launch.get(k) for k in ("ok", "blocker", "popen_pid", "load_result",
                                                            "load_to_playable_s", "post_load_state",
                                                            "prefs_values_after_load", "modsconfig_order_exact",
                                                            "rimapi_version", "focus_calls")}}
        if tuple(C.modsconfig_order()) != C.EXPECTED_MODS:
            raise Halt("ISOLATED_MODSCONFIG_DRIFT")
        if code != 0 or not launch.get("ok"):
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = launch.get("blocker") or f"launch_load exit={code}"
            rec["launch_log_tail"] = tail[-1500:]
            return rec

        spend_before = spend(db)
        rec["spend_before_controller"] = spend_before
        ctrl_env = {**env, **PHASE2_ENV}
        log_offset = RIM_LOG.stat().st_size if RIM_LOG.is_file() else 0
        ctrl_start_epoch = time.time()
        t_ctrl = time.monotonic()
        with (run_dir / "controller_stdout.log").open("w", encoding="utf-8") as so, \
                (run_dir / "controller_stderr.log").open("w", encoding="utf-8") as se:
            proc = subprocess.Popen(CONTROLLER_CMD, cwd=str(C.REPO), env=ctrl_env, stdout=so, stderr=se,
                                    creationflags=CREATE_NO_WINDOW)
        rec["controller"] = {"pid": proc.pid, "spawn_utc": C.utc()}
        C.write_json(run_dir / "RUN_CONTEXT.json", rec)
        stop_reason = "CONTROLLER_EXIT"
        iconic = foreground = samples = 0
        max_spend = 0.0
        while True:
            el = time.monotonic() - t_ctrl
            if proc.poll() is not None:
                break
            cur = spend(db)
            run_spend = float(cur.get("tracked_spend") or 0.0) - float(spend_before.get("tracked_spend") or 0.0)
            max_spend = max(max_spend, run_spend)
            if run_spend > COST_CAP_USD:
                stop_reason = "KILL_COST_CAP"
                log(f"KILL cost cap spend={run_spend:.4f}")
            if el >= RUN_BUDGET_S or stop_reason == "KILL_COST_CAP":
                if stop_reason != "KILL_COST_CAP":
                    stop_reason = "BUDGET_REACHED"
                proc.terminate()
                try:
                    proc.wait(timeout=GRACE_S)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    stop_reason += "_KILLED_AFTER_GRACE"
                    proc.wait(timeout=60)
                break
            w = win_meta()
            samples += 1
            iconic += 1 if w.get("iconic") else 0
            foreground += 1 if w.get("foreground") else 0
            if samples % 20 == 0:
                log(f"t={el:.0f}s spend={run_spend:.4f} calls={cur.get('calls')}")
            time.sleep(MONITOR_S)
        ctrl_end_epoch = time.time()
        rec["controller"].update({"exit_code": proc.returncode, "stop_reason": stop_reason,
                                  "wall_s": round(time.monotonic() - t_ctrl, 1), "end_utc": C.utc()})
        rec["window_samples"] = {"n": samples, "iconic": iconic, "foreground": foreground}
        rec["spend_after_controller"] = spend(db)
        rec["max_run_spend_usd_observed"] = round(max_spend, 6)
        closeouts = sorted(self.new_files([CLOSEOUT_ROOT], ctrl_start_epoch, "*_ENGINEERING_CLOSEOUT.json"))
        closeout: dict[str, Any] | None = None
        (run_dir / "run_closeout").mkdir(exist_ok=True)
        for c in closeouts:
            shutil.copy2(c, run_dir / "run_closeout" / c.name)
            try:
                closeout = json.loads(c.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        rec["engineering_closeout_outcome"] = (closeout or {}).get("run_outcome")
        rec["stall_incident_files"] = [str(p) for p in self.new_files(STALL_ROOTS, ctrl_start_epoch, "INCIDENT.json")]
        rec["progress"] = self.progress(db, ctrl_end_epoch)
        rec["log_counts"] = self.log_slice(run_dir, log_offset)
        rec["stop_after"] = self.stop_rimworld(run_dir, env, "after")
        ticking_after = bool((rec["stop_after"].get("tick_probe") or {}).get("advancing"))
        nps = rec["progress"].get("no_progress_s_at_end")
        outcome = rec["engineering_closeout_outcome"]
        if stop_reason.startswith("KILL_COST_CAP"):
            cls = "KILLED_COST_CAP"
        elif outcome == "ENGINEERING_SIMULATION_STALLED":
            cls = "ENGINEERING_STALL"
        elif outcome == "UNHANDLED_DIALOG":
            cls = "BLOCKING_DIALOG_TERMINAL"
        elif proc.returncode == 0 and stop_reason == "CONTROLLER_EXIT":
            cls = "COMPLETED"
        elif stop_reason.startswith("BUDGET_REACHED"):
            stale = nps is None or nps > NO_PROGRESS_S
            cls = "ENGINEERING_STALL" if (stale and not ticking_after) else "COMPLETED_BUDGET"
        else:
            cls = "CONTROLLER_CRASH"
        rec["classification"] = cls
        rec["game_ticking_after_controller"] = ticking_after
        rec["global_checks_after"] = self.global_checks(f"{LABEL}_after")
        slot_files = sorted(C.SAVES.glob(f"{PREFIX}*.rws"))
        rec["disposable_saves_at_end"] = {p.name: C.sha256_file(p) for p in slot_files}
        if cls != "ENGINEERING_STALL":
            for p in slot_files:
                p.unlink()
            rec["disposable_saves_deleted"] = True
        hits = C.scan_for_secrets(run_dir, self.secrets)
        rec["secret_hits"] = len(hits)
        if hits:
            raise Halt(f"SECRET_IN_ARTIFACTS {hits}")
        return rec

    def main(self) -> int:
        k32 = ctypes.windll.kernel32
        k32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        out = C.STAMP / "micro" / f"MICRO_RUN_{LABEL}" / "RUN_CLOSEOUT.json"
        try:
            log(f"micro run {LABEL} begin")
            try:
                rec = self.one_run()
            except Halt as h:
                rec = {"label": LABEL, "classification": "HALTED", "halt": str(h)}
                log(f"HALT {h}")
                C.write_json(out, rec)
                return 3
            except Exception as exc:  # noqa: BLE001
                rec = {"label": LABEL, "classification": "HARNESS_ERROR", "error": f"{type(exc).__name__}: {exc}",
                       "traceback": traceback.format_exc()}
            rec["finished_utc"] = C.utc()
            C.write_json(out, rec)
            log(f"micro run {LABEL} -> {rec.get('classification')}")
        finally:
            if rim_pids():
                env = os.environ.copy()
                end = C.STAMP / "micro" / "end"
                end.mkdir(parents=True, exist_ok=True)
                env["RIMPLAYER_DB"] = str(end / "end_ledger.sqlite3")
                self.stop_rimworld(end, env, "end")
            k32.SetThreadExecutionState(ES_CONTINUOUS)
            log(f"micro runner end pids={rim_pids()}")
        return 0


if __name__ == "__main__":
    os.chdir(C.REPO)
    raise SystemExit(Micro().main())
