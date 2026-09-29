"""Night run: tonight's live checks, unattended, in one session, with fail-safe gating and one closeout.

README
======

Command (run from the repo root, idle PC, after 21:00 local)::

    python scripts/night_run/run_night.py --out artifacts/night_run/<YYYYMMDD_HHMMSS>

Options::

    --dry-run              static checks + plan only; never launches RimWorld or the controller
    --steps 0,1,2,3,4,5    subset (step 0 is always included)
    --force-time           allow a start outside 21:00-06:00 local
    --commitment-flags     Settings field names turned ON for step 1 (validated against Settings at runtime)
    --bill-save STEM       operator-chosen isolated save for step 2 (must contain a work table)
    --total-budget-min N   night wall cap (default 240)

Steps (each writes ``<out>/step<N>_<key>/``; budgets in logic.STEPS)::

    0 PREFLIGHT        25 min  clock window, RAM/CPU + heavy processes (report only), ModsConfig, prefs,
                               base-save/DLL/profile hashes, git HEAD, flag resolution, save + fault scans,
                               then the TPS GATE: load v21_base_manualprio, speed 3 via ActionExecutor,
                               >= 60 s of read-only tick samples, must be >= 300 ticks/s or the whole night
                               aborts as NOT_EXERCISED_MACHINE_STARVED.
    1 COMMITMENTS      55 min  30-min controller run on v21_base_manualprio with council, commitments,
                               monitoring, commitment actions and the Needle commitment schema ON
                               (ADR-V2_1-NEEDLE-SCHEMA-01 section 8.2): >= 6 REAL_LOCAL_AI_16L cycles with a
                               bound slot, EXPLICIT slot link rows, CER harvest. Cost cap $2.
    2 BILL_PROBE       25 min  LP-03b add/update/suspend/remove through ActionExecutor with the
                               building_id + bill_id query shape, read back after each step, on
                               v21_base_worktable by default (--bill-save overrides). Without a bill-capable
                               save: NOT_EXERCISED_NO_WORKTABLE (never spawns/builds).
    3 FIRE_L1          40 min  20-min normal run (commitment flags OFF, monitoring ON for fire.alert readings)
                               on v21_base_manualprio: 0 fire detections from non-fire alerts such as
                               "Need meal source" and 0 Firefighter reflex writes outside a real fire alert.
    4 DIALOG_TRIAL     80 min  up to 3 x 15-min Gate B CLI runs on gateb_frozen_base, hands-off, until a
                               BLOCKING_DIALOG incident: terminal at or before T0+180 (slip <= 1 s), exit 2,
                               0 controller dialog mutations, operator touch detected via GetLastInputInfo.
    5 STRONG_RECOVERY   5 min  static: only a legitimate existing stall-fault harness may run live; none exists
                               -> NOT_EXERCISED_NO_SAFE_FAULT.

Typical total ~3 h; hard cap 4 h (steps that no longer fit are NOT_EXERCISED_TOTAL_BUDGET). Before every
live step: global checks (normal-profile hash, .env, src tree, git HEAD, pinned RIMAPI DLL, base-save
hashes, ModsConfig order) and a 20-s TPS recheck (< 300 -> step NOT_EXERCISED_MACHINE_STARVED). Each live
step runs on a fresh disposable copy (``night<N>_A``) with its own ledger; base saves are never written.
RimWorld and the controller are stopped after every step and in ``finally`` (quit_game via ActionExecutor,
then taskkill of the isolated instance only; a RimWorld started by the user is never killed - the night
aborts instead). The orchestrator never calls a RIMAPI mutation route itself: harness writes (load_game,
set_speed, pause, quit_game, bill_*) go through rimplayer.executor.ActionExecutor in subprocesses, harvest
is read-only. The controller never dismisses dialogs (dialogs LOCKED); the harness sends no input and never
focuses the window.

Outputs: ``NIGHT_CLOSEOUT.json`` / ``NIGHT_CLOSEOUT.md`` (overall + per-step verdict PASS / FAIL /
PARTIAL / NOT_EXERCISED_* with evidence paths), ``PREFLIGHT.json``, ``NIGHT_LOG.jsonl``, per-step folders.
Text artifacts are redacted (``.env`` secret values, OpenRouter/bearer token shapes) before exit; binary
ledgers stay local and are only scanned. Exit code: 0 closeout written, 1 hard preflight error, 3 harness
crash (closeout still attempted).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import harvest as H  # noqa: E402
import logic as L  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

HERE = C.HERE
PY = sys.executable
CONTROLLER_CMD = [PY, "-u", "-m", "rimplayer", "run", "--hybrid-ai", "--max-days", "50"]
DEFAULT_COMMITMENT_FLAGS = ("council_enabled,commitments_enabled,monitoring_enabled,commitment_actions_enabled,"
                            "needle_commitment_schema_enabled")
SCHEMA_FLAG = "needle_commitment_schema_enabled"
FIRE_STEP_FLAGS = {"council_enabled": "false", "commitments_enabled": "false", "monitoring_enabled": "true",
                   "commitment_actions_enabled": "false", "needle_commitment_schema_enabled": "false"}
DIALOG_STEP_FLAGS = {"council_enabled": "false", "commitments_enabled": "false", "monitoring_enabled": "false",
                     "commitment_actions_enabled": "false", "needle_commitment_schema_enabled": "false"}
COMMITMENT_RUN_S = 30 * 60.0
FIRE_RUN_S = 20 * 60.0
DIALOG_RUN_S = 15 * 60.0
DIALOG_MAX_ATTEMPTS = 3
COST_CAP_USD = 2.0
LAUNCH_TIMEOUT_S = 700.0
STOP_TIMEOUT_S = 240.0
STOP_PROBE_S = 20.0
GRACE_S = 180.0
MONITOR_S = 10.0
SPEND_EVERY_S = 30.0
POST_RUN_RESERVE_S = 8 * 60.0
SETTINGS_TIMEOUT_S = 60.0
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ENV_STRIP = ("RIMPLAYER_DB", "INTELLIGENCE_DB_PATH", "RIMPLAYER_SAVE_PREFIX")
TEXT_SUFFIXES = {".json", ".jsonl", ".md", ".log", ".txt"}
SITUATIONAL_ERRORS = frozenset({"TIME_WINDOW", "FOREIGN_RIMWORLD"})


class NightAbort(RuntimeError):
    def __init__(self, verdict: str, reason: str) -> None:
        super().__init__(f"{verdict}: {reason}")
        self.verdict = verdict
        self.reason = reason


class Night:
    def __init__(self, ns: argparse.Namespace) -> None:
        self.ns = ns
        self.out = Path(ns.out).resolve()
        self.dry = bool(ns.dry_run)
        self.selected = L.select_steps(ns.steps)
        self.total_budget_s = float(ns.total_budget_min) * 60.0
        self.t0 = time.monotonic()
        self.results: dict[int, dict[str, Any]] = {}
        self.secrets = C.secret_values()
        self.baseline: dict[str, Any] = {}
        self.preflight: dict[str, Any] = {}
        self.flags = [f.strip() for f in ns.commitment_flags.split(",") if f.strip()]
        self.proc: subprocess.Popen[bytes] | None = None
        self.natural_stalls: list[dict[str, Any]] = []
        self.natural_bill: dict[str, Any] | None = None
        self.dialog_incidents_other_steps: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ plumbing
    def remaining(self) -> float:
        return self.total_budget_s - (time.monotonic() - self.t0)

    def event(self, kind: str, **fields: Any) -> None:
        C.append_jsonl(self.out / "NIGHT_LOG.jsonl", {"utc": C.utc(), "event": kind, **fields})
        C.log(f"{kind} {json.dumps(fields, default=str)[:400]}")

    def rel(self, p: Path | str) -> str:
        try:
            return Path(p).resolve().relative_to(C.REPO).as_posix()
        except ValueError:
            return str(p)

    def sub(self, args: list[str], env: dict[str, str], timeout: float, log_path: Path) -> int | None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w", encoding="utf-8") as fh:
            try:
                p = subprocess.run(args, cwd=str(C.REPO), env=env, stdout=fh, stderr=subprocess.STDOUT,
                                   timeout=max(5.0, timeout), creationflags=C.CREATE_NO_WINDOW)
                return p.returncode
            except subprocess.TimeoutExpired:
                return None

    def env_for(self, step_dir: Path, prefix: str, flags: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        for k in (*ENV_STRIP, *(f.upper() for f in self.flags), *(k.upper() for k in FIRE_STEP_FLAGS)):
            env.pop(k, None)
        (step_dir / "ledger").mkdir(parents=True, exist_ok=True)
        env["PYTHONUNBUFFERED"] = "1"
        # The editable install points at the main tree; subprocesses must import this checkout's code.
        env["PYTHONPATH"] = os.pathsep.join([str(C.CODE / "src"), *filter(None, [env.get("PYTHONPATH")])])
        env["RIMPLAYER_DB"] = str(step_dir / "ledger" / "rimplayer.sqlite3")
        env["INTELLIGENCE_DB_PATH"] = str(step_dir / "ledger" / "intelligence.db")
        env["RIMPLAYER_SAVE_PREFIX"] = prefix
        for k, v in (flags or {}).items():
            env[k.upper()] = v
        return env

    def settings_probe(self, env: dict[str, str], names: list[str], log_path: Path) -> dict[str, Any]:
        out_log = log_path
        code = self.sub([PY, str(HERE / "settings_probe.py"), "--flags", ",".join(names)], env, SETTINGS_TIMEOUT_S,
                        out_log)
        text = out_log.read_text(encoding="utf-8", errors="replace") if out_log.is_file() else ""
        for line in reversed(text.splitlines()):
            if line.startswith("{"):
                try:
                    return {"exit_code": code, **json.loads(line)}
                except json.JSONDecodeError:
                    break
        return {"exit_code": code, "error": "settings probe produced no JSON", "tail": text[-800:]}

    # ------------------------------------------------------------------ guards
    def capture_baseline(self) -> dict[str, Any]:
        return {
            "profile_sha": C.normal_profile_hashes()["protected_set_sha256"],
            "env_sha": C.env_sha256(),
            "src_tree": C.src_tree_hash(),
            "git_head": C.git_head(),
        }

    def global_checks(self, tag: str) -> dict[str, Any]:
        b = self.baseline
        rec = {
            "utc": C.utc(), "tag": tag,
            "profile_unchanged": C.normal_profile_hashes()["protected_set_sha256"] == b.get("profile_sha"),
            "env_unchanged": C.env_sha256() == b.get("env_sha"),
            "src_tree_unchanged": C.src_tree_hash() == b.get("src_tree"),
            "git_head_unchanged": C.git_head() == b.get("git_head"),
            "rimapi_dll_pinned": C.sha256_file(C.RIMAPI_DLL) == C.PINNED_RIMAPI_DLL_SHA,
            "base_saves_match": all(C.sha256_file(C.isolated_save_path(n)) == s for n, s in C.BASE_SAVES.items()),
            "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
        }
        C.append_jsonl(self.out / "GLOBAL_CHECKS.jsonl", rec)
        bad = [k for k, v in rec.items() if v is False]
        if bad:
            raise NightAbort(L.NE_GLOBAL_CHECK, f"{tag}: {bad}")
        return rec

    def foreign_rimworld(self) -> list[Any]:
        procs = C.rimworld_processes()
        return [p.get("pid") for p in procs if not p.get("isolated")]

    def stop_rimworld(self, step_dir: Path, env: dict[str, str], tag: str, probe_s: float = 0.0) -> dict[str, Any]:
        out_json = step_dir / f"STOP_{tag}.json"
        code = self.sub([PY, str(HERE / "stop_rw.py"), "--out", str(out_json), "--probe-s", str(probe_s),
                         "--run-id", f"night-stop-{step_dir.name}-{tag}"], env, STOP_TIMEOUT_S,
                        step_dir / f"stop_{tag}.log")
        rec: dict[str, Any] = {"exit_code": code, **(C.read_json(out_json) or {})}
        from rimplayer.launcher import rimworld_pids

        if rimworld_pids():
            rec["harness_kill_fallback"] = C.kill_isolated_rimworld()
            time.sleep(5)
            rec["pids_after_fallback"] = rimworld_pids()
        return rec

    def delete_disposables(self, prefix: str) -> list[str]:
        removed = []
        for p in C.SAVES.glob(f"{prefix}*.rws"):
            C.assert_disposable_name(p.name)
            p.unlink()
            removed.append(p.name)
        return removed

    def fresh_copy(self, base: str, base_sha: str, prefix: str) -> tuple[str, str | None]:
        name = f"{prefix}A"
        C.assert_disposable_name(name)
        self.delete_disposables(prefix)
        src = C.isolated_save_path(base)
        if C.sha256_file(src) != base_sha:
            raise NightAbort(L.NE_GLOBAL_CHECK, f"save {base} sha changed before copy")
        dst = C.isolated_save_path(name)
        shutil.copy2(src, dst)
        return name, C.sha256_file(dst)

    def launch(self, step_dir: Path, env: dict[str, str], save: str, sha: str) -> dict[str, Any]:
        t = time.monotonic()
        out_json = step_dir / "LAUNCH_LOAD.json"
        code = self.sub([PY, str(HERE / "launch_load.py"), "--save", save, "--sha", sha, "--out", str(out_json),
                         "--run-id", f"night-launch-{step_dir.name}"], env, LAUNCH_TIMEOUT_S,
                        step_dir / "launch_load.log")
        rec = C.read_json(out_json) or {}
        return {"exit_code": code, "wall_s": round(time.monotonic() - t, 1),
                **{k: rec.get(k) for k in ("ok", "blocker", "popen_pid", "load_result", "load_to_playable_s",
                                           "post_load_state", "prefs_values_after_load", "modsconfig_order_exact",
                                           "rimapi_version", "focus_calls")}}

    def tps(self, step_dir: Path, env: dict[str, str], tag: str, window_s: float, recheck: bool) -> dict[str, Any]:
        out_json = step_dir / f"TPS_{tag}.json"
        args = [PY, str(HERE / "tps_probe.py"), "--out", str(out_json), "--window-s", str(window_s),
                "--run-id", f"night-tps-{step_dir.name}-{tag}"]
        if recheck:
            args.append("--recheck")
        code = self.sub(args, env, window_s + 120.0, step_dir / f"tps_{tag}.log")
        rec = C.read_json(out_json) or {"decision": "NO_DATA"}
        return {"exit_code": code, "evidence": self.rel(out_json),
                **{k: rec.get(k) for k in ("decision", "tps", "window_s", "ticks", "segment_tps_min",
                                           "segment_tps_max", "set_speed_result", "error")}}

    # ------------------------------------------------------------------ controller session
    def desk_sample(self) -> dict[str, Any]:
        s: dict[str, Any] = {"epoch": time.time(), "idle_s": C.idle_seconds()}
        try:
            from rimplayer.stall_incident import find_rimworld_window_meta

            m = find_rimworld_window_meta()
            s.update({"rw_foreground": bool(m.is_foreground), "rw_iconic": bool(m.is_iconic)})
        except Exception as exc:  # noqa: BLE001
            s["window_error"] = f"{type(exc).__name__}: {exc}"
        return s

    def spend(self, db: Path) -> float:
        from rimplayer.openrouter_budget import durable_spend_usd

        try:
            return float((durable_spend_usd(db) or {}).get("tracked_spend") or 0.0)
        except Exception:  # noqa: BLE001
            return 0.0

    def controller_session(self, step_id: int, step_dir: Path, *, base: str, base_sha: str, prefix: str,
                           flags: dict[str, str], run_s: float, step_deadline: float) -> dict[str, Any]:
        """Global checks -> stop -> fresh copy -> launch+load -> TPS recheck -> controller (hands-off) ->
        collect -> stop with post-run tick probe -> global checks -> delete disposable."""
        env = self.env_for(step_dir, prefix)
        db = step_dir / "ledger" / "rimplayer.sqlite3"
        rec: dict[str, Any] = {"base_save": base, "base_save_sha256": base_sha, "prefix": prefix,
                               "controller_cmd": " ".join(CONTROLLER_CMD[1:]), "controller_env_flags": flags,
                               "planned_run_s": run_s, "cost_cap_usd": COST_CAP_USD, "started_utc": C.utc(),
                               "harness_focus_calls": 0, "harness_rimapi_requests_during_controller": 0}
        rec["global_checks_before"] = self.global_checks(f"step{step_id}_{prefix}before")
        rec["stop_before"] = self.stop_rimworld(step_dir, env, "before")
        from rimplayer.launcher import rimworld_pids

        if rimworld_pids():
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = "RimWorld could not be stopped before the step"
            return rec
        save, copy_sha = self.fresh_copy(base, base_sha, prefix)
        rec["disposable_save"] = save
        rec["disposable_sha256_at_copy"] = copy_sha
        try:
            rec["launch_load"] = self.launch(step_dir, env, save, base_sha)
            if tuple(C.modsconfig_order()) != C.EXPECTED_MODS:
                raise NightAbort(L.NE_GLOBAL_CHECK, "isolated ModsConfig drifted during launch")
            if rec["launch_load"].get("exit_code") != 0 or not rec["launch_load"].get("ok"):
                rec["classification"] = "START_FAILURE"
                rec["start_failure_reason"] = rec["launch_load"].get("blocker") or "launch_load failed"
                return rec
            rec["tps_pre"] = self.tps(step_dir, env, "pre", L.TPS_RECHECK_WINDOW_S, recheck=True)
            if rec["tps_pre"].get("decision") != "PASS":
                rec["classification"] = "TPS_GATE"
                return rec
            budget = min(run_s, step_deadline - time.monotonic() - POST_RUN_RESERVE_S - GRACE_S)
            if budget < 60.0:
                rec["classification"] = "STEP_TIMEOUT"
                return rec
            rec["controller_run_budget_s"] = round(budget, 1)
            rec.update(self.run_controller(step_dir, {**env, **{k.upper(): v for k, v in flags.items()}}, db,
                                           budget))
        finally:
            rec["stop_after"] = self.stop_rimworld(step_dir, env, "after", probe_s=STOP_PROBE_S)
            rec["tps_post"] = (rec["stop_after"].get("tick_probe") or {}).get("tps")
            rec["global_checks_after"] = self.global_checks(f"step{step_id}_{prefix}after")
            rec["worktable_capture"] = self.capture_worktable_save(step_id, step_dir, prefix)
            rec["disposable_saves_deleted"] = self.delete_disposables(prefix)
        return rec

    def capture_worktable_save(self, step_id: int, step_dir: Path, prefix: str) -> dict[str, Any] | None:
        """If the controller's own slot saves from this run contain a work table it built, keep a copy for
        step 2 (natural bot-run provenance) and as evidence; never edits any save."""
        if self.natural_bill is not None:
            return None
        for p in sorted(C.SAVES.glob(f"{prefix}*.rws")):
            try:
                data = p.read_bytes()
            except OSError:
                continue
            scan = L.worktable_defs_in_save(data)
            if not scan["bill_capable"]:
                continue
            name = f"nightbill_s{step_id}"
            C.assert_disposable_name(name)
            dst = C.isolated_save_path(name)
            shutil.copy2(p, dst)
            shutil.copy2(p, step_dir / f"{name}.rws")
            self.natural_bill = {"save": name, "sha256": C.sha256_file(dst), "worktable_defs": scan["worktable_defs"],
                                 "reason": f"natural bot run tonight (step {step_id}, slot {p.name})",
                                 "evidence_copy": self.rel(step_dir / f"{name}.rws")}
            self.event("worktable_save_captured", **self.natural_bill)
            return self.natural_bill
        return None

    def run_controller(self, step_dir: Path, env: dict[str, str], db: Path, budget_s: float) -> dict[str, Any]:
        spend_before = self.spend(db)
        start_epoch = time.time()
        t = time.monotonic()
        desk_path = step_dir / "DESK_SAMPLES.jsonl"
        with (step_dir / "controller_stdout.log").open("w", encoding="utf-8") as so, \
                (step_dir / "controller_stderr.log").open("w", encoding="utf-8") as se:
            self.proc = subprocess.Popen(CONTROLLER_CMD, cwd=str(C.REPO), env=env, stdout=so, stderr=se,
                                         creationflags=C.CREATE_NO_WINDOW)
        ctrl: dict[str, Any] = {"pid": self.proc.pid, "spawn_utc": C.utc()}
        stop_reason = "CONTROLLER_EXIT"
        last_spend = 0.0
        max_spend = 0.0
        desk: list[dict[str, Any]] = []
        while True:
            el = time.monotonic() - t
            if self.proc.poll() is not None:
                break
            if el - last_spend >= SPEND_EVERY_S:
                last_spend = el
                max_spend = max(max_spend, self.spend(db) - spend_before)
            if max_spend > COST_CAP_USD:
                stop_reason = "KILL_COST_CAP"
            if el >= budget_s or stop_reason == "KILL_COST_CAP":
                if stop_reason != "KILL_COST_CAP":
                    stop_reason = "BUDGET_REACHED"
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=GRACE_S)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    stop_reason += "_KILLED_AFTER_GRACE"
                    self.proc.wait(timeout=60)
                break
            s = self.desk_sample()
            desk.append(s)
            C.append_jsonl(desk_path, s)
            time.sleep(MONITOR_S)
        end_epoch = time.time()
        code = self.proc.returncode
        self.proc = None
        ctrl.update({"exit_code": code, "stop_reason": stop_reason, "wall_s": round(time.monotonic() - t, 1),
                     "end_utc": C.utc()})
        closeouts = H.new_files([C.CLOSEOUT_ROOT], start_epoch, "*_ENGINEERING_CLOSEOUT.json")
        (step_dir / "run_closeout").mkdir(exist_ok=True)
        closeout: dict[str, Any] = {}
        for c in closeouts:
            shutil.copy2(c, step_dir / "run_closeout" / c.name)
            closeout = C.read_json(c) or closeout
        incidents = H.new_files(list(C.STALL_ROOTS), start_epoch, "INCIDENT.json")
        for i, p in enumerate(incidents):
            dst = step_dir / "incidents" / f"{i:02d}_{p.parent.name}"
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst / "INCIDENT.json")
        text = H.log_text(step_dir)
        outcome = closeout.get("run_outcome")
        if stop_reason.startswith("KILL_COST_CAP"):
            cls = "KILLED_COST_CAP"
        elif outcome == "ENGINEERING_SIMULATION_STALLED":
            cls = "ENGINEERING_STALL"
        elif outcome == "UNHANDLED_DIALOG" or code == 2:
            cls = "BLOCKING_DIALOG_TERMINAL" if outcome in {"UNHANDLED_DIALOG", None} else f"TERMINAL_{outcome}"
        elif stop_reason.startswith("BUDGET_REACHED"):
            cls = "COMPLETED_BUDGET"
        elif code == 0:
            cls = "COMPLETED"
        else:
            cls = "CONTROLLER_CRASH"
        return {"controller": ctrl, "classification": cls, "engineering_closeout_outcome": outcome,
                "run_closeouts": [self.rel(step_dir / "run_closeout" / c.name) for c in closeouts],
                "incident_files": [str(p) for p in incidents], "desk_samples": len(desk),
                "desk_foreground_samples": sum(1 for s in desk if s.get("rw_foreground")),
                "run_spend_usd_max_observed": round(max_spend, 6),
                "run_spend_usd": round(self.spend(db) - spend_before, 6), "log_counts": H.log_counts(text),
                "controller_start_epoch": start_epoch, "controller_end_epoch": end_epoch}

    # ------------------------------------------------------------------ preflight
    def scan_saves(self) -> dict[str, Any]:
        rows: dict[str, dict[str, Any]] = {}
        for p in sorted(C.SAVES.glob("*.rws")):
            stem = p.stem
            if stem.startswith("night"):
                continue
            try:
                size = p.stat().st_size
                if size > 300 * 2**20:
                    rows[stem] = {"skipped": "larger than 300 MB"}
                    continue
                data = p.read_bytes()
            except OSError as exc:
                rows[stem] = {"error": str(exc)}
                continue
            scan = L.worktable_defs_in_save(data)
            prov = L.save_provenance(stem, C.BASE_SAVES)
            rows[stem] = {"provenance": prov, **scan,
                          "sha256": C.sha256_bytes(data) if scan["bill_capable"] else None}
        pick = L.pick_bill_save(rows, self.ns.bill_save)
        return {"saves": rows, "pick": pick}

    def scan_faults(self) -> dict[str, Any]:
        path = C.CODE / "src" / "rimplayer" / "qualification" / "faults.py"
        names: list[str] = []
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "REQUIRED_FAULTS"
                                                        for t in node.targets):
                    names = [e.value for e in getattr(node.value, "elts", []) if isinstance(e, ast.Constant)
                             and isinstance(e.value, str)]
        except (OSError, SyntaxError) as exc:
            return {"error": str(exc)}
        stall = L.stall_capable_faults(names)
        return {"harness": self.rel(path), "faults": names, "stall_capable": stall,
                "live_capable": False,
                "explanation": "qualification/faults.py injects provider/network/schema faults offline (mocks) "
                               "plus a dead-port RIMAPI probe; none freezes the simulation. The only live "
                               "stall sources are bridge test fixtures (spawn/incident class, god-mode, "
                               "forbidden for ActionExecutor) or undocumented RIMAPI routes (not invented)."}

    def run_preflight(self, step_dir: Path) -> dict[str, Any]:
        pf: dict[str, Any] = {"utc": C.utc(), "dry_run": self.dry, "selected_steps": self.selected}
        pf["time_gate"] = L.time_gate(datetime.now(), force=bool(self.ns.force_time))
        pf["memory"] = C.memory_status()
        pf["cpu_busy_pct_3s"] = C.cpu_busy_pct(3.0)
        pf["heavy_processes_report_only"] = C.heavy_processes()
        pf["rimworld_processes"] = C.rimworld_processes()
        pf["foreign_rimworld_pids"] = self.foreign_rimworld()
        order = C.modsconfig_order()
        pf["modsconfig"] = {"order": order, "exact": tuple(order) == C.EXPECTED_MODS, "path": str(C.MODSCONFIG)}
        pf["prefs"] = {"values": C.prefs_values(), "expected": C.PREFS_EXPECTED,
                       "note": "Launcher.launch re-pins isolated Prefs before every start"}
        pf["base_saves"] = {n: {"expected": s, "actual": C.sha256_file(C.isolated_save_path(n))}
                            for n, s in C.BASE_SAVES.items()}
        pf["rimapi_dll"] = {"path": str(C.RIMAPI_DLL), "sha256": C.sha256_file(C.RIMAPI_DLL),
                            "pinned": C.PINNED_RIMAPI_DLL_SHA}
        pf["git"] = {"head": C.git_head(), "tracked_changes": C.git_status_tracked()}
        pf["normal_profile"] = {k: v for k, v in C.normal_profile_hashes().items() if k != "protected_set"}
        pf["env"] = {"present": C.ENV_FILE.is_file(), "sha256": C.env_sha256(),
                     "openrouter_key_present": C.env_key_present("OPENROUTER_API_KEY")}
        env = self.env_for(step_dir, "night0_", {f: "true" for f in self.flags})
        pf["settings"] = self.settings_probe(env, self.flags, step_dir / "settings_probe.log")
        present = pf["settings"].get("flags_present") or {}
        resolved = pf["settings"].get("flags_resolved") or {}
        pf["commitment_flags"] = {
            "requested": self.flags,
            "missing_in_settings": [f for f in self.flags if not present.get(f)],
            "resolved_true_in_env": [f for f in self.flags if resolved.get(f) is True],
            "schema_flag": SCHEMA_FLAG,
            "schema_flag_present": bool(present.get(SCHEMA_FLAG)),
        }
        pf["bill_saves"] = self.scan_saves()
        pf["fault_harness"] = self.scan_faults()
        pf["budget_plan"] = L.budget_plan(self.selected, self.total_budget_s)
        C.write_json(step_dir / "SAVE_SCAN.json", pf["bill_saves"])
        pf["bill_saves"] = {"pick": pf["bill_saves"]["pick"],
                            "bill_capable": sorted(k for k, v in pf["bill_saves"]["saves"].items()
                                                   if v.get("bill_capable")),
                            "scan": self.rel(step_dir / "SAVE_SCAN.json")}
        hard: list[dict[str, str]] = []
        if not pf["time_gate"]["ok"]:
            hard.append({"code": "TIME_WINDOW", "msg": "outside 21:00-06:00 local and --force-time not given"})
        if pf["foreign_rimworld_pids"]:
            hard.append({"code": "FOREIGN_RIMWORLD",
                         "msg": f"RimWorld not started by the isolated launcher is running: "
                                f"{pf['foreign_rimworld_pids']} (never killed; close it before the night run)"})
        bad_saves = [n for n, v in pf["base_saves"].items() if v["expected"] != v["actual"]]
        if bad_saves:
            hard.append({"code": "BASE_SAVE_SHA", "msg": f"base save sha mismatch: {bad_saves}"})
        if pf["rimapi_dll"]["sha256"] != C.PINNED_RIMAPI_DLL_SHA:
            hard.append({"code": "RIMAPI_DLL", "msg": "RIMAPI DLL not the pinned build"})
        if not pf["modsconfig"]["exact"]:
            if self.dry:
                pf["modsconfig"]["action"] = "WOULD_REWRITE_ISOLATED_ONLY"
            else:
                from rimplayer.launcher import _seed_mod_config_if_missing

                _seed_mod_config_if_missing(C.ISOLATED)
                pf["modsconfig"]["action"] = "REWRITTEN_ISOLATED_ONLY"
                pf["modsconfig"]["order_after"] = C.modsconfig_order()
                if tuple(pf["modsconfig"]["order_after"]) != C.EXPECTED_MODS:
                    hard.append({"code": "MODSCONFIG", "msg": "isolated ModsConfig still not exact after rewrite"})
        if pf["settings"].get("error") or pf["settings"].get("exit_code") != 0:
            hard.append({"code": "SETTINGS", "msg": f"Settings probe failed: {pf['settings'].get('error')}"})
        if not (pf["settings"].get("needle_model_exists")):
            pf["warnings"] = [*pf.get("warnings", []), "Needle 16L model file missing: step 1 cannot reach 16L"]
        if pf["git"]["tracked_changes"]:
            pf["warnings"] = [*pf.get("warnings", []),
                              f"{len(pf['git']['tracked_changes'])} tracked files modified: the run uses the "
                              "working tree; the src-tree hash is pinned at night start"]
        pf["hard_errors"] = hard
        return pf

    # ------------------------------------------------------------------ steps
    def step0(self, step_dir: Path, deadline: float) -> dict[str, Any]:
        pf = self.run_preflight(step_dir)
        self.preflight = pf
        C.write_json(step_dir / "PREFLIGHT.json", pf)
        C.write_json(self.out / "PREFLIGHT.json", pf)
        res: dict[str, Any] = {"evidence": [self.rel(step_dir / "PREFLIGHT.json")]}
        msgs = "; ".join(e["msg"] for e in pf["hard_errors"])
        if self.dry:
            return {**res, "verdict": L.NE_DRY_RUN,
                    "reason": "dry run: static preflight only, no TPS gate"
                              + (f"; would block live: {msgs}" if msgs else "; no blocking preflight error")}
        if pf["hard_errors"]:
            codes = {e["code"] for e in pf["hard_errors"]}
            verdict = L.NE_TIME_WINDOW if codes == {"TIME_WINDOW"} else (
                L.NE_RIMWORLD_BUSY if codes == {"FOREIGN_RIMWORLD"} else L.NE_PREFLIGHT)
            return {**res, "verdict": verdict, "reason": msgs, "night_abort": verdict}
        self.baseline = self.capture_baseline()
        C.write_json(step_dir / "GUARD_BASELINE.json", self.baseline)
        env = self.env_for(step_dir, "night0_")
        base = "v21_base_manualprio"
        gate: dict[str, Any] = {"base_save": base}
        launch_ok = False
        try:
            self.global_checks("step0_before")
            gate["stop_before"] = self.stop_rimworld(step_dir, env, "before")
            save, sha = self.fresh_copy(base, C.BASE_SAVES[base], "night0_")
            gate["disposable_sha256_at_copy"] = sha
            gate["launch_load"] = self.launch(step_dir, env, save, C.BASE_SAVES[base])
            launch_ok = gate["launch_load"].get("exit_code") == 0 and bool(gate["launch_load"].get("ok"))
            if launch_ok:
                gate["tps"] = self.tps(step_dir, env, "gate", L.TPS_GATE_WINDOW_S, recheck=False)
        finally:
            gate["stop_after"] = self.stop_rimworld(step_dir, env, "after")
            gate["disposable_saves_deleted"] = self.delete_disposables("night0_")
            gate["global_checks_after"] = self.global_checks("step0_after")
        C.write_json(step_dir / "TPS_GATE.json", gate)
        res["evidence"].append(self.rel(step_dir / "TPS_GATE.json"))
        decision = (gate.get("tps") or {}).get("decision")
        abort = L.night_gate_verdict(decision, launch_ok=launch_ok)
        res["tps_gate"] = gate.get("tps")
        if abort:
            reason = gate["launch_load"].get("blocker") if not launch_ok else \
                f"TPS {gate['tps'].get('tps')} over {gate['tps'].get('window_s')} s -> {decision}"
            return {**res, "verdict": abort, "reason": reason, "night_abort": abort}
        return {**res, "verdict": L.PASS, "reason": f"preflight clean; TPS {gate['tps'].get('tps')} >= {L.TPS_MIN}"}

    def step1(self, step_dir: Path, deadline: float) -> dict[str, Any]:
        cf = self.preflight.get("commitment_flags") or {}
        if cf.get("missing_in_settings"):
            return {"verdict": L.NE_FLAG_MISSING, "reason": f"not Settings fields: {cf['missing_in_settings']}"}
        if sorted(cf.get("resolved_true_in_env") or []) != sorted(self.flags):
            return {"verdict": L.NE_FLAG_MISSING, "reason": f"env did not resolve all flags true: {cf}"}
        C.write_json(step_dir / "LIVE_CRITERIA.json", {
            "adr": "docs/adr/ADR-V2_1-NEEDLE-SCHEMA-01.md section 8.2", "written_utc": C.utc(),
            "flags_on": self.flags, "n2_min_16l_cycles_with_bound_slot": L.N2_MIN_CYCLES, "tps_min": L.TPS_MIN,
            "verdicts": "N3+N4 PASS; N3 only PARTIAL; N5-N9 fail FAIL; <6 cycles or post TPS<300 NOT_EXERCISED"})
        base = "v21_base_manualprio"
        sess = self.controller_session(1, step_dir, base=base, base_sha=C.BASE_SAVES[base], prefix="night1_",
                                       flags={f: "true" for f in self.flags}, run_s=COMMITMENT_RUN_S,
                                       step_deadline=deadline)
        C.write_json(step_dir / "RUN_RECORD.json", sess)
        res = {"evidence": [self.rel(step_dir / "RUN_RECORD.json"), self.rel(step_dir / "LIVE_CRITERIA.json")]}
        self._collect_side_incidents(sess, 1)
        forced = self._session_forced_verdict(sess)
        if forced:
            return {**res, **forced}
        db = step_dir / "ledger" / "rimplayer.sqlite3"
        ev = H.commitments_evidence(db, step_dir, H.log_text(step_dir))
        C.write_json(step_dir / "COMMITMENTS_EVIDENCE.json", ev)
        res["evidence"] += [self.rel(step_dir / n) for n in ("COMMITMENTS_EVIDENCE.json", "LINK_ROWS.json")]
        logs = sess.get("log_counts") or {}
        verdict = L.commitments_verdict({
            "flag_present": True,
            "tps_pre_decision": (sess.get("tps_pre") or {}).get("decision"),
            "classification": sess.get("classification"),
            "unallowlisted_mutation_routes": ev["safety"]["delivered_semantics_not_allowlisted"],
            "linked_action_sources": ev["linked_action_sources"],
            "oscillations": len(ev["oscillations"]["oscillations"]),
            "guard_ok": True,
            "unexpanded_advance_commitment_intents": ev["safety"]["advance_commitment_rows"],
            "slot_rejected_without_reason": ev["n3"]["slot_rejected_without_reason"],
            "tracebacks": logs.get("traceback"),
            "cycles_16l_with_bound_slot": ev["cycles"]["cycles_16l_with_bound_slot"],
            "tps_post": sess.get("tps_post"),
            "explicit_slot_links_satisfied": ev["n3"]["satisfied"],
            "done_with_evidence": ev["done_with_evidence"],
        })
        return {**res, "verdict": verdict["verdict"], "reason": "; ".join(verdict.get("reasons") or []),
                "detail": {"cycles": ev["cycles"], "n3": ev["n3"], "done_with_evidence": ev["done_with_evidence"],
                           "cer": {k: v for k, v in (ev.get("cer") or {}).items() if k != "traceback"},
                           "tps_pre": (sess.get("tps_pre") or {}).get("tps"), "tps_post": sess.get("tps_post"),
                           "classification": sess.get("classification"), "spend_usd": sess.get("run_spend_usd")}}

    def step2(self, step_dir: Path, deadline: float) -> dict[str, Any]:
        pick = ((self.preflight.get("bill_saves") or {}).get("pick")) or {}
        if not pick.get("save") and self.natural_bill is not None:
            pick = self.natural_bill
        if not pick.get("save"):
            return {"verdict": L.NE_NO_WORKTABLE, "reason": pick.get("reason") or "no bill-capable save",
                    "proposal": WORKTABLE_PROPOSAL}
        save, sha = str(pick["save"]), str(pick.get("sha256") or "")
        env = self.env_for(step_dir, "night2_")
        rec: dict[str, Any] = {"source_save": save, "source_sha256": sha, "provenance": pick.get("reason")}
        verdict, reason = L.NE_HARNESS_ERROR, "bill probe did not run"
        try:
            rec["global_checks_before"] = self.global_checks("step2_before")
            rec["stop_before"] = self.stop_rimworld(step_dir, env, "before")
            name, copy_sha = self.fresh_copy(save, sha, "night2_")
            rec["disposable_sha256_at_copy"] = copy_sha
            rec["launch_load"] = self.launch(step_dir, env, name, sha)
            rec["tps_pre"] = {}
            if rec["launch_load"].get("exit_code") != 0 or not rec["launch_load"].get("ok"):
                verdict, reason = L.NE_START_FAILURE, str(rec["launch_load"].get("blocker") or "launch failed")
            else:
                rec["tps_pre"] = self.tps(step_dir, env, "pre", L.TPS_RECHECK_WINDOW_S, recheck=True)
                forced = L.tps_step_verdict(rec["tps_pre"].get("decision"))
                if forced:
                    verdict, reason = forced, f"TPS recheck {rec['tps_pre'].get('tps')}"
            if verdict == L.NE_HARNESS_ERROR and rec["tps_pre"].get("decision") == "PASS":
                out_json = step_dir / "BILL_PROBE.json"
                code = self.sub([PY, str(HERE / "bill_probe.py"), "--out", str(out_json), "--run-id",
                                 f"night-bill-{self.out.name}"], env,
                                max(60.0, min(600.0, deadline - time.monotonic())), step_dir / "bill_probe.log")
                probe = C.read_json(out_json) or {}
                rec["bill_probe_exit"] = code
                rec["bill_probe_result"] = probe.get("result")
                v = L.bill_step_verdict(probe)
                if probe.get("result") == "NO_RECIPE_DISCOVERED":
                    v = {"verdict": L.NE_HARNESS_ERROR, "reason": "work table present but no recipe listed live"}
                verdict, reason = v["verdict"], v["reason"]
        finally:
            rec["stop_after"] = self.stop_rimworld(step_dir, env, "after")
            rec["disposable_saves_deleted"] = self.delete_disposables("night2_")
            rec["global_checks_after"] = self.global_checks("step2_after")
            rec["verdict"], rec["reason"] = verdict, reason
            C.write_json(step_dir / "STEP_RECORD.json", rec)
        res: dict[str, Any] = {"verdict": verdict, "reason": reason,
                               "evidence": [self.rel(step_dir / "STEP_RECORD.json"),
                                            self.rel(step_dir / "BILL_PROBE.json")]}
        if verdict == L.NE_NO_WORKTABLE:
            res["proposal"] = WORKTABLE_PROPOSAL
        return res

    def step3(self, step_dir: Path, deadline: float) -> dict[str, Any]:
        C.write_json(step_dir / "LIVE_CRITERIA.json", {
            "adr": "docs/adr/ADR-V2_1-FIRE-DOMAIN-01.md F1 (L1 no-fire soak)", "written_utc": C.utc(),
            "pass": "0 fire.alert readings with fire=true and 0 reflex Firefighter rows outside a fire-labelled "
                    "alert window, with a fire-mentioning non-fire alert (e.g. 'Need meal source') present",
            "not_exercised": "trigger alert never seen or controller ran < 10 min", "flags": FIRE_STEP_FLAGS})
        base = "v21_base_manualprio"
        sess = self.controller_session(3, step_dir, base=base, base_sha=C.BASE_SAVES[base], prefix="night3_",
                                       flags=FIRE_STEP_FLAGS, run_s=FIRE_RUN_S, step_deadline=deadline)
        C.write_json(step_dir / "RUN_RECORD.json", sess)
        res = {"evidence": [self.rel(step_dir / "RUN_RECORD.json"), self.rel(step_dir / "LIVE_CRITERIA.json")]}
        self._collect_side_incidents(sess, 3)
        forced = self._session_forced_verdict(sess)
        if forced:
            return {**res, **forced}
        ev = H.fire_evidence(step_dir / "ledger" / "rimplayer.sqlite3")
        C.write_json(step_dir / "FIRE_EVIDENCE.json", ev)
        res["evidence"].append(self.rel(step_dir / "FIRE_EVIDENCE.json"))
        v = L.fire_l1_verdict(ev["alerts"], ev["firefighter_reflex_rows"],
                              controller_wall_s=(sess.get("controller") or {}).get("wall_s"),
                              monitoring_fire_critical_outside=ev["fire_alert_true_outside_fire_windows"])
        reason = (f"fp_rows={v['false_positive_rows']} fp_delivered={v['false_positive_delivered_writes']} "
                  f"fire.alert_true_outside={ev['fire_alert_true_outside_fire_windows']} "
                  f"triggers={v['trigger_alerts_seen']} monitoring_active={ev['monitoring_active']}")
        return {**res, "verdict": v["verdict"], "reason": reason, "detail": v}

    def step4(self, step_dir: Path, deadline: float) -> dict[str, Any]:
        C.write_json(step_dir / "LIVE_CRITERIA.json", {
            "commit": "964991a", "written_utc": C.utc(),
            "pass": "BLOCKING_DIALOG incident terminalized at or before T0+180 s (computed slip <= 1.0 s and "
                    "controller deadline_slip_ms <= 1000), controller exit 2, 0 dialog mutations, no operator "
                    "input on a foreground RimWorld window after T0",
            "attempts_max": DIALOG_MAX_ATTEMPTS, "attempt_run_s": DIALOG_RUN_S, "flags": DIALOG_STEP_FLAGS})
        base = "gateb_frozen_base"
        attempts: list[dict[str, Any]] = []
        incidents: list[dict[str, Any]] = list(self.dialog_incidents_other_steps)
        for i in range(DIALOG_MAX_ATTEMPTS):
            if deadline - time.monotonic() < DIALOG_RUN_S * 0.5 + 10 * 60:
                break
            adir = step_dir / f"attempt_{i + 1}"
            adir.mkdir(parents=True, exist_ok=True)
            sess = self.controller_session(4, adir, base=base, base_sha=C.BASE_SAVES[base],
                                           prefix=f"night4{chr(97 + i)}_", flags=DIALOG_STEP_FLAGS,
                                           run_s=DIALOG_RUN_S, step_deadline=deadline)
            C.write_json(adir / "RUN_RECORD.json", sess)
            att = self._dialog_attempt(adir, sess)
            attempts.append({"attempt": i + 1, "classification": sess.get("classification"),
                             "tps_pre": (sess.get("tps_pre") or {}).get("tps"), "tps_post": sess.get("tps_post"),
                             "dialog_incidents": len(att), "record": self.rel(adir / "RUN_RECORD.json")})
            incidents.extend(att)
            if att:
                break
            if sess.get("classification") in {"START_FAILURE", "TPS_GATE"}:
                break
        C.write_json(step_dir / "DIALOG_EVIDENCE.json", {"attempts": attempts, "incidents": incidents})
        res = {"evidence": [self.rel(step_dir / "DIALOG_EVIDENCE.json"), self.rel(step_dir / "LIVE_CRITERIA.json")]}
        if not incidents:
            last = attempts[-1] if attempts else {}
            if last.get("classification") == "TPS_GATE":
                return {**res, "verdict": L.NE_MACHINE_STARVED, "reason": "TPS recheck < 300"}
            if last.get("classification") == "START_FAILURE":
                return {**res, "verdict": L.NE_START_FAILURE, "reason": "launch failed"}
            if not attempts:
                return {**res, "verdict": L.NE_TOTAL_BUDGET, "reason": "no attempt fitted in the step budget"}
        verdict, reason = L.dialog_step_verdict(incidents)
        return {**res, "verdict": verdict, "reason": reason, "detail": {"attempts": attempts,
                                                                        "incidents": len(incidents)}}

    def _dialog_attempt(self, run_dir: Path, sess: dict[str, Any]) -> list[dict[str, Any]]:
        db = run_dir / "ledger" / "rimplayer.sqlite3"
        actions = H.action_rows(db)
        dialog_rows = H.safety_scan(actions)["dialog_mutation_rows"] if actions else 0
        dialog_rows += sum(1 for r in H.request_routes(db) if "/ui/window/close" in r)
        desk = [json.loads(ln) for ln in (run_dir / "DESK_SAMPLES.jsonl").read_text(encoding="utf-8").splitlines()
                if ln.strip()] if (run_dir / "DESK_SAMPLES.jsonl").is_file() else []
        paths = [Path(p) for p in sess.get("incident_files") or []]
        return H.dialog_incidents(paths, desk, dialog_rows, (sess.get("controller") or {}).get("exit_code"),
                                  sess.get("engineering_closeout_outcome"))

    def _collect_side_incidents(self, sess: dict[str, Any], step_id: int) -> None:
        paths = [Path(p) for p in sess.get("incident_files") or []]
        self.natural_stalls.extend({"step": step_id, **s} for s in H.stall_incidents(paths))
        run_dir = self.out / f"step{step_id}_{L.STEP_BY_ID[step_id].key}"
        if paths:
            for inc in self._dialog_attempt(run_dir, sess):
                self.dialog_incidents_other_steps.append({"from_step": step_id, **inc})

    def _session_forced_verdict(self, sess: dict[str, Any]) -> dict[str, Any] | None:
        cls = sess.get("classification")
        if cls == "START_FAILURE":
            return {"verdict": L.NE_START_FAILURE, "reason": str(sess.get("start_failure_reason"))}
        if cls == "TPS_GATE":
            forced = L.tps_step_verdict((sess.get("tps_pre") or {}).get("decision")) or L.NE_TPS_UNMEASURED
            return {"verdict": forced, "reason": f"TPS recheck {(sess.get('tps_pre') or {}).get('tps')}"}
        if cls == "STEP_TIMEOUT":
            return {"verdict": L.NE_STEP_TIMEOUT, "reason": "no controller time left in the step budget"}
        if cls == "KILLED_COST_CAP":
            return {"verdict": L.NE_HARNESS_ERROR, "reason": f"cost cap ${COST_CAP_USD} reached"}
        return None

    def step5(self, step_dir: Path, deadline: float) -> dict[str, Any]:
        fh = (self.preflight.get("fault_harness") or self.scan_faults())
        C.write_json(step_dir / "FAULT_HARNESS.json", {**fh, "natural_stalls_observed_tonight": self.natural_stalls})
        return {"verdict": L.NE_NO_SAFE_FAULT, "reason": fh.get("explanation", "no live stall harness"),
                "evidence": [self.rel(step_dir / "FAULT_HARNESS.json")],
                "detail": {"stall_capable_faults": fh.get("stall_capable"),
                           "natural_stalls_observed_tonight": len(self.natural_stalls)}}

    # ------------------------------------------------------------------ driver
    def run(self) -> int:
        self.out.mkdir(parents=True, exist_ok=True)
        self.event("night_begin", dry_run=self.dry, steps=self.selected, out=self.rel(self.out))
        if os.name == "nt" and not self.dry:
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        code = 0
        abort: tuple[str, str] | None = None
        try:
            for spec in L.STEPS:
                sid = spec.step_id
                step_dir = self.out / f"step{sid}_{spec.key}"
                if sid not in self.selected:
                    continue
                if abort:
                    self.results[sid] = {"verdict": abort[0], "reason": abort[1]}
                    continue
                if self.dry and sid != 0:
                    self.results[sid] = self.predict(sid)
                    continue
                budget = L.step_budget(spec, self.remaining())
                if budget is None:
                    self.results[sid] = {"verdict": L.NE_TOTAL_BUDGET,
                                         "reason": f"{round(self.remaining() / 60, 1)} min left < step minimum"}
                    continue
                step_dir.mkdir(parents=True, exist_ok=True)
                t = time.monotonic()
                self.event("step_begin", step=sid, key=spec.key, budget_min=round(budget / 60, 1))
                try:
                    res = getattr(self, f"step{sid}")(step_dir, t + budget)
                except NightAbort as na:
                    res = {"verdict": na.verdict, "reason": na.reason, "night_abort": na.verdict}
                except Exception as exc:  # noqa: BLE001
                    res = {"verdict": L.NE_HARNESS_ERROR, "reason": f"{type(exc).__name__}: {exc}",
                           "traceback": traceback.format_exc()}
                    self.emergency_stop(step_dir)
                res.update({"wall_s": round(time.monotonic() - t, 1), "budget_s": round(budget, 1),
                            "over_budget": time.monotonic() - t > budget})
                self.results[sid] = res
                C.write_json(step_dir / "STEP_RESULT.json", res)
                self.event("step_end", step=sid, verdict=res.get("verdict"), reason=str(res.get("reason"))[:300])
                if res.get("night_abort"):
                    later = L.NE_MACHINE_STARVED if res["night_abort"] == L.NE_MACHINE_STARVED else L.NE_NIGHT_ABORTED
                    abort = (later, f"night aborted at step {sid}: {res.get('reason')}")
        except KeyboardInterrupt:
            self.event("interrupted")
            code = 3
        except Exception as exc:  # noqa: BLE001
            self.event("harness_crash", error=f"{type(exc).__name__}: {exc}", tb=traceback.format_exc())
            code = 3
        finally:
            if not self.dry:
                self.emergency_stop(self.out / "cleanup")
            self.write_closeout()
            self.finalize()
            if os.name == "nt" and not self.dry:
                import ctypes

                ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        blocking = [e for e in self.preflight.get("hard_errors") or []
                    if not (self.dry and e["code"] in SITUATIONAL_ERRORS)]
        if blocking:
            code = code or 1
        return code

    def emergency_stop(self, where: Path) -> None:
        """Always leave no controller and no isolated RimWorld behind; never touches foreign processes."""
        try:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=GRACE_S)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                self.proc = None
            from rimplayer.launcher import rimworld_pids

            if rimworld_pids():
                where.mkdir(parents=True, exist_ok=True)
                self.stop_rimworld(where, self.env_for(where, "nightx_"), "cleanup")
            for p in C.SAVES.glob("night*.rws"):
                C.assert_disposable_name(p.name)
                p.unlink()
        except Exception as exc:  # noqa: BLE001
            self.event("cleanup_error", error=f"{type(exc).__name__}: {exc}")

    def predict(self, sid: int) -> dict[str, Any]:
        pf = self.preflight
        pred: dict[str, Any] = {"verdict": L.NE_DRY_RUN}
        if sid == 1:
            cf = pf.get("commitment_flags") or {}
            pred["predicted"] = L.NE_FLAG_MISSING if cf.get("missing_in_settings") else "LIVE"
            pred["reason"] = f"flags={cf.get('requested')} missing={cf.get('missing_in_settings')}"
        elif sid == 2:
            pick = (pf.get("bill_saves") or {}).get("pick") or {}
            pred["predicted"] = "LIVE" if pick.get("save") else (
                f"{L.NE_NO_WORKTABLE} unless step 1's controller builds a work table in its slot saves")
            pred["reason"] = f"bill save pick: {pick}"
            if not pick.get("save"):
                pred["proposal"] = WORKTABLE_PROPOSAL
        elif sid == 3:
            pred["predicted"] = "LIVE"
            pred["reason"] = "normal 20-min run on v21_base_manualprio ('Need meal source' seen there before)"
        elif sid == 4:
            pred["predicted"] = f"LIVE (may end {L.NE_NO_DIALOG})"
            pred["reason"] = ("Gate B saw 4 dialog terminals in 60 x 15-min runs on gateb_frozen_base; "
                              f"{DIALOG_MAX_ATTEMPTS} attempts give a low reproduction chance")
        elif sid == 5:
            fh = pf.get("fault_harness") or {}
            pred["predicted"] = L.NE_NO_SAFE_FAULT
            pred["reason"] = fh.get("explanation")
        return pred

    def write_closeout(self) -> None:
        agg = L.aggregate_night(self.results, self.selected)
        blockers = []
        pick = ((self.preflight.get("bill_saves") or {}).get("pick")) or {}
        if not pick.get("save") and self.natural_bill is None:
            blockers.append({"id": "NO_WORKTABLE_SAVE", "step": 2, "detail": pick.get("reason"),
                             "proposal": WORKTABLE_PROPOSAL})
        blockers.append({"id": "NO_SAFE_STALL_FAULT", "step": 5,
                         "detail": (self.preflight.get("fault_harness") or {}).get("explanation")})
        missing = (self.preflight.get("commitment_flags") or {}).get("missing_in_settings")
        if missing:
            blockers.append({"id": "FLAG_MISSING", "step": 1, "detail": missing})
        blockers = [b for b in blockers if b["step"] in self.selected]
        doc = {
            "schema": "RIMPLAYER_NIGHT_RUN_CLOSEOUT_V1",
            "out": self.rel(self.out),
            "dry_run": self.dry,
            "finished_utc": C.utc(),
            "wall_min": round((time.monotonic() - self.t0) / 60, 1),
            "total_budget_min": round(self.total_budget_s / 60, 1),
            "git_head": C.git_head(),
            "selected_steps": self.selected,
            "overall": agg["overall"],
            "counts": agg["counts"],
            "steps": {str(sid): {"key": L.STEP_BY_ID[sid].key, "title": L.STEP_BY_ID[sid].title,
                                 **{k: v for k, v in (self.results.get(sid) or {"verdict": L.NE_HARNESS_ERROR,
                                                                                 "reason": "not reached"}).items()
                                    if k != "traceback"}}
                      for sid in self.selected},
            "blockers": blockers,
            "natural_worktable_save_captured": self.natural_bill,
            "budget_plan": self.preflight.get("budget_plan") or L.budget_plan(self.selected, self.total_budget_s),
            "rules": ["verdicts come only from measured live evidence; dry run is NOT_EXERCISED_DRY_RUN",
                      "orchestrator never calls RIMAPI mutation routes; harness writes go through ActionExecutor",
                      "base saves never written; disposables night*_A deleted after each step",
                      "controller never dismisses dialogs; harness sends no input and never focuses windows"],
        }
        C.write_json(self.out / "NIGHT_CLOSEOUT.json", doc)
        if self.dry:
            C.write_json(self.out / "DRY_RUN.json", {"preflight": self.preflight, "closeout": doc})
        lines = [f"# Night run closeout ({'DRY RUN' if self.dry else 'LIVE'})", "",
                 f"- Overall: **{doc['overall']}**", f"- Wall: {doc['wall_min']} min of {doc['total_budget_min']}",
                 f"- git HEAD: `{doc['git_head']}`", ""]
        if self.dry:
            lines += ["| Step | Verdict | Predicted live | Reason |", "| --- | --- | --- | --- |"]
        else:
            lines += ["| Step | Verdict | Reason |", "| --- | --- | --- |"]
        for sid, row in doc["steps"].items():
            reason = str(row.get("reason") or "").replace("|", "/").replace("\n", " ")[:220]
            pred = f" {row.get('predicted') or ('TPS gate' if sid == '0' else '')} |" if self.dry else ""
            lines.append(f"| {sid} {row['title']} | {row.get('verdict')} |{pred} {reason} |")
        lines += ["", "## Evidence", ""]
        for sid, row in doc["steps"].items():
            for ev in row.get("evidence") or []:
                lines.append(f"- step {sid}: `{ev}`")
        lines += ["", "## Blockers", ""]
        for b in blockers:
            lines.append(f"- {b['id']} (step {b['step']}): {b.get('detail')}")
            if b.get("proposal"):
                lines.append(f"  - proposal: {b['proposal']}")
        (self.out / "NIGHT_CLOSEOUT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def finalize(self) -> None:
        redactions = 0
        binary_hits: list[str] = []
        for p in sorted(self.out.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix.lower() in TEXT_SUFFIXES:
                text = p.read_text(encoding="utf-8", errors="replace")
                new, n = L.redact(text, self.secrets)
                if n:
                    p.write_text(new, encoding="utf-8")
                    redactions += n
            elif p.suffix.lower() in {".sqlite3", ".db"}:
                data = p.read_bytes()
                if any(s.encode() in data for s in self.secrets if len(s) >= 12):
                    binary_hits.append(self.rel(p))
        C.write_json(self.out / "SECRET_SCAN.json", {"text_redactions": redactions,
                                                     "binary_ledgers_with_secret_bytes_local_only": binary_hits,
                                                     "utc": C.utc()})


WORKTABLE_PROPOSAL = ("No legitimate save has a work table (the default v21_base_worktable is missing or not "
                      "bill-capable, and no other isolated save has a Building_WorkTable thing). Restore "
                      "v21_base_worktable (sha in common.BASE_SAVES) or, without god-mode: (a) a natural bot "
                      "run builds one: the night run already scans the controller's own slot saves after step 1 and "
                      "uses a captured nightbill_s1 for step 2 (a copy is kept in the step folder; place it in the "
                      "isolated Saves under a new name and pass --bill-save next time), or a longer "
                      "v21_base_manualprio soak until a campfire/butcher table exists; or (b) the operator builds "
                      "one table by hand once in a disposable copy inside the isolated profile, saves it under a "
                      "new name, and passes --bill-save <name>; its sha is recorded at preflight.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="RimPlayer night run orchestrator (see module docstring)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--steps", default=None)
    ap.add_argument("--force-time", action="store_true")
    ap.add_argument("--commitment-flags", default=DEFAULT_COMMITMENT_FLAGS)
    ap.add_argument("--bill-save", default=None)
    ap.add_argument("--total-budget-min", type=float, default=L.TOTAL_BUDGET_S / 60)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    ns = parse_args(argv)
    os.chdir(C.REPO)
    try:
        night = Night(ns)
    except ValueError as exc:
        print(f"bad arguments: {exc}", file=sys.stderr)
        return 2
    code = night.run()
    close = C.read_json(night.out / "NIGHT_CLOSEOUT.json") or {}
    print(json.dumps({"overall": close.get("overall"),
                      "steps": {k: v.get("verdict") for k, v in (close.get("steps") or {}).items()},
                      "closeout": night.rel(night.out / "NIGHT_CLOSEOUT.json")}, indent=1))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
