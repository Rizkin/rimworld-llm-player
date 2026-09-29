"""Phase 3B Steward live runs: per-chore acceptance and the Steward OFF/ON ablation (sequential, resumable).

Modes::

    accept-unforbid   one controller run, STEWARD_UNFORBID_ENABLED only, with forbid_probe.py concurrently
    accept-bills      one controller run, STEWARD_BILLS_ENABLED only (Day-0 adds the Forever meal bill)
    ablation          next runs of the frozen OFF/ON pair schedule in --out (FREEZE.json + runs.jsonl)

Every run: take runtime/LIVE_RUN.lock of the data tree (atomic create; 60-s poll; bounded wait) -> global
checks -> fresh disposable copy of v21_base_worktable -> launch+load -> 20-s TPS recheck (>= 300) ->
controller for --run-min (hands-off) -> read-only bills snapshot -> stop RimWorld (tick probe) -> global
checks -> delete disposable -> release the lock. RUN_RECORD.json per run; ablation appends runs.jsonl and
rewrites INTERIM.json. All RIMAPI writes happen in subprocesses through ActionExecutor (the controller,
launch/stop helpers and the acceptance probe); this orchestrator only reads its ledgers.

Code comes from this checkout (PYTHONPATH); data (.env, runtime/, saves, artifacts) from RIMPLAYER_DATA_ROOT
(default: this checkout). Run it from the data root, e.g.::

    $env:RIMPLAYER_DATA_ROOT='D:\\Rim_worldplayer'; python <code>/scripts/steward_3b/run_steward.py \\
        --mode ablation --out artifacts/steward_ablation/<EXP_ID> --max-runs 6 --deadline-min 300
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "night_run"))
import ablation_stats as S  # noqa: E402
import common as C  # noqa: E402
import livelock  # noqa: E402
import logic as L  # noqa: E402
import run_night as RN  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

BASE = "v21_base_worktable"
BASE_SHA = C.BASE_SAVES[BASE]
STEWARD_FLAGS = ("steward_unforbid_enabled", "steward_bills_enabled")
MODE_FLAGS = {
    "accept-unforbid": {"steward_unforbid_enabled": "true", "steward_bills_enabled": "false"},
    "accept-bills": {"steward_unforbid_enabled": "false", "steward_bills_enabled": "true"},
}
ARM_FLAGS = {
    S.ARM_OFF: {"steward_unforbid_enabled": "false", "steward_bills_enabled": "false"},
    S.ARM_ON: {"steward_unforbid_enabled": "true", "steward_bills_enabled": "true"},
}
LOCK_WAIT_S = 45 * 60.0
TPS_RETRY_SETTLE_S = 30.0
WEAK_TPS_FLOOR = 30.0
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


def hold_awake(on: bool) -> None:
    """Keep system + display awake while live work runs (a sleeping display throttles RimWorld to ~46 TPS)."""
    if sys.platform != "win32":
        return
    import ctypes

    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else ES_CONTINUOUS
    ctypes.windll.kernel32.SetThreadExecutionState(flags)
RUN_OVERHEAD_S = 12 * 60.0
SECRETISH = ("key", "token", "secret", "password")
LLM_SOURCES = ("needle", "commander", "planner", "council", "grand")


class StewardNight(RN.Night):
    """Night controller session with Steward flags, an optional concurrent probe and a bills snapshot."""

    probe_args: list[str] | None = None
    allow_weak_tps: bool = False

    def capture_worktable_save(self, step_id: int, step_dir: Path, prefix: str) -> dict[str, Any] | None:
        return None

    def tps(self, step_dir: Path, env: dict[str, str], tag: str, window_s: float, recheck: bool) -> dict[str, Any]:
        """Pre-run gate: one bounded re-measure after a settle, so a single post-load hitch is not 'starved'."""
        first = super().tps(step_dir, env, tag, window_s, recheck)
        if tag != "pre" or first.get("decision") == "PASS":
            return first
        time.sleep(TPS_RETRY_SETTLE_S)
        second = {**super().tps(step_dir, env, f"{tag}_retry", window_s, recheck), "first_attempt": first}
        if self.allow_weak_tps and second.get("decision") != "PASS" and (second.get("tps") or 0) >= WEAK_TPS_FLOOR:
            # Acceptance only: exercise the mechanism anyway; every verdict is labeled weak evidence.
            return {**second, "decision": "PASS", "weak_tps_override": True,
                    "original_decision": second.get("decision")}
        return second

    def env_for(self, step_dir: Path, prefix: str, flags: dict[str, str] | None = None) -> dict[str, str]:
        env = super().env_for(step_dir, prefix, flags)
        for k in STEWARD_FLAGS:
            env.pop(k.upper(), None)
        return env

    def run_controller(self, step_dir: Path, env: dict[str, str], db: Path, budget_s: float) -> dict[str, Any]:
        probe = None
        if self.probe_args is not None:
            penv = dict(env)
            (step_dir / "probe").mkdir(parents=True, exist_ok=True)
            penv["RIMPLAYER_DB"] = str(step_dir / "probe" / "probe.sqlite3")
            penv["INTELLIGENCE_DB_PATH"] = str(step_dir / "probe" / "intelligence.db")
            for k in STEWARD_FLAGS:
                penv.pop(k.upper(), None)
            log = (step_dir / "forbid_probe.log").open("w", encoding="utf-8")
            args = [RN.PY, str(HERE / "forbid_probe.py"), "--out", str(step_dir / "FORBID_PROBE.json"),
                    "--controller-db", str(db), "--run-id", f"steward-probe-{step_dir.name}", *self.probe_args]
            probe = subprocess.Popen(args, cwd=str(C.REPO), env=penv, stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=C.CREATE_NO_WINDOW)
        try:
            res = super().run_controller(step_dir, env, db, budget_s)
        finally:
            if probe is not None:
                try:
                    probe.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    probe.terminate()
                    try:
                        probe.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        probe.kill()
        if probe is not None:
            res["forbid_probe"] = {"exit_code": probe.returncode, **(C.read_json(step_dir / "FORBID_PROBE.json") or {})}
        code = self.sub([RN.PY, str(HERE / "bills_read.py"), "--out", str(step_dir / "BILLS_AFTER.json")], env, 120.0,
                        step_dir / "bills_read.log")
        res["bills_after"] = {"exit_code": code, **(C.read_json(step_dir / "BILLS_AFTER.json") or {})}
        return res


def night_for(out: Path, probe_args: list[str] | None = None, *, allow_weak_tps: bool = False) -> StewardNight:
    ns = argparse.Namespace(out=str(out), dry_run=False, steps=None, total_budget_min=24 * 60, force_time=True,
                            commitment_flags=RN.DEFAULT_COMMITMENT_FLAGS, bill_save=None)
    night = StewardNight(ns)
    night.probe_args = probe_args
    night.allow_weak_tps = allow_weak_tps
    return night


# ---------------------------------------------------------------------- freeze record (§23.1)
def _sha_files(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.relative_to(C.CODE).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def freeze_fields() -> dict[str, Any]:
    from rimplayer.config import get_settings

    settings = get_settings().model_dump(mode="json")
    public = {k: v for k, v in settings.items() if not any(s in k.lower() for s in SECRETISH)
              and k not in STEWARD_FLAGS}
    src = C.CODE / "src" / "rimplayer"
    return {
        "code_sha": C.git_head(),
        "src_tree_sha256": C.src_tree_hash(),
        "config_sha256": hashlib.sha256(json.dumps(public, sort_keys=True, default=str).encode()).hexdigest(),
        "env_file_sha256": C.env_sha256(),
        "rimapi_dll_sha256": C.sha256_file(C.RIMAPI_DLL),
        "endpoint_catalog_sha256": _sha_files([src / "capability_catalog.py", src / "authorization.py"]),
        "prompt_schema_sha256": _sha_files([p for p in src.rglob("*.py") if "prompt" in p.name or "schema" in p.name]),
        "models": {k: v for k, v in public.items() if "model" in k.lower() and isinstance(v, str)},
    }


FROZEN_KEYS = ("code_sha", "src_tree_sha256", "config_sha256", "env_file_sha256", "rimapi_dll_sha256",
               "endpoint_catalog_sha256", "prompt_schema_sha256")


def freeze_violation(freeze: dict[str, Any], now: dict[str, Any]) -> str | None:
    bad = [k for k in FROZEN_KEYS if freeze.get(k) != now.get(k)]
    return ",".join(bad) if bad else None


# ---------------------------------------------------------------------- harvest (read-only)
def _q(conn: sqlite3.Connection, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    try:
        return list(conn.execute(sql, args))
    except sqlite3.Error:
        return []


def _epoch(s: str | None) -> float | None:
    try:
        return datetime.fromisoformat(s).timestamp() if s else None
    except ValueError:
        return None


def harvest(db: Path, run_dir: Path) -> dict[str, Any]:
    if not db.is_file():
        return {"error": "no controller ledger"}
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        runs = _q(conn, "SELECT run_id, COUNT(*) n FROM dashboard_metric_samples GROUP BY run_id ORDER BY n DESC")
        run_id = runs[0]["run_id"] if runs else None
        s = _q(conn, "SELECT * FROM dashboard_metric_samples WHERE run_id = ? ORDER BY game_tick", (run_id,))
        m: dict[str, Any] = {"run_id": run_id, "samples": len(s)}
        if len(s) >= 2:
            first, last = s[0], s[-1]
            dticks = int(last["game_tick"]) - int(first["game_tick"])
            wall = (_epoch(last["created_at"]) or 0) - (_epoch(first["created_at"]) or 0)
            pops = [r["population"] for r in s if r["population"] is not None]
            m.update({
                "tick_start": first["game_tick"], "tick_end": last["game_tick"], "dticks": dticks,
                "game_days": round(dticks / 60000.0, 3),
                "tps_in_run": round(dticks / wall, 1) if wall > 0 else None,
                "pop_start": first["population"], "pop_end": last["population"], "pop_min": min(pops, default=None),
                "downed_end": last["population_downed"],
                "food_days_start": first["food_days"], "food_days_end": last["food_days"],
                "food_colonist_days_end": round(float(last["food_days"] or 0) * int(last["population"] or 0), 3),
                "meals_start": first["meal_count"], "meals_end": last["meal_count"],
                "raw_food_end": last["raw_food_count"],
                "wealth_start": first["wealth"], "wealth_end": last["wealth"],
                "wealth_delta": round(float(last["wealth"] or 0) - float(first["wealth"] or 0), 1),
            })
        planner = _q(conn, "SELECT COUNT(*) c FROM planner_decisions WHERE run_id = ?", (run_id,))
        m["planner_decisions"] = planner[0]["c"] if planner else 0
        if m.get("game_days"):
            m["planner_decisions_per_day"] = round(m["planner_decisions"] / m["game_days"], 3)
        actions = _q(conn, "SELECT source, kind, args_json, result, outcome_class FROM actions WHERE run_id = ?",
                     (run_id,))
        m["actions_by_source"] = dict(Counter(r["source"] for r in actions))
        m["outcomes"] = dict(Counter(r["outcome_class"] or "NONE" for r in actions))
        m["no_effect_actions"] = sum(1 for r in actions if r["outcome_class"] == "NO_EFFECT")
        m["controller_no_effect_actions"] = sum(1 for r in actions if r["outcome_class"] == "NO_EFFECT"
                                                and r["source"] != "steward")
        llm = Counter((r["source"], r["kind"], r["args_json"]) for r in actions
                      if any(t in (r["source"] or "").lower() for t in LLM_SOURCES))
        m["llm_actions"] = sum(llm.values())
        m["repetitive_llm_actions"] = sum(n - 1 for n in llm.values() if n > 1)
        sd = _q(conn, "SELECT rule_id, event, result, outcome_class FROM steward_decisions WHERE run_id = ?",
                (run_id,))
        m["steward_events"] = dict(Counter(f"{r['rule_id']}:{r['event']}" for r in sd))
        m["steward_outcomes"] = dict(Counter(f"{r['rule_id']}:{r['outcome_class'] or r['result'] or 'PENDING'}"
                                             for r in sd if r["event"] == "PROPOSED"))
        m["steward_actions"] = sum(1 for r in actions if r["source"] == "steward")
    finally:
        conn.close()
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                     for p in (run_dir / "controller_stdout.log", run_dir / "controller_stderr.log") if p.is_file())
    summaries = [ln for ln in text.splitlines() if "steward summary" in ln]
    m["steward_summary_last"] = summaries[-1][-600:] if summaries else None
    return m


def redact_dir(run_dir: Path) -> int:
    secrets = C.secret_values()
    n = 0
    for p in run_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in RN.TEXT_SUFFIXES:
            text = p.read_text(encoding="utf-8", errors="replace")
            new, k = L.redact(text, secrets)
            if k:
                p.write_text(new, encoding="utf-8")
                n += k
    return n


# ---------------------------------------------------------------------- one run
def one_run(out: Path, label: str, step_id: int, flags: dict[str, str], run_s: float,
            probe_args: list[str] | None, lock_wait_s: float, *, allow_weak_tps: bool = False
            ) -> dict[str, Any] | None:
    run_dir = out / label
    run_dir.mkdir(parents=True, exist_ok=True)
    task = f"steward_3b:{out.name}:{label}"
    if not livelock.acquire(C.REPO, task, max_wait_s=lock_wait_s, log=C.log):
        return None
    rec: dict[str, Any] = {"schema": "STEWARD_3B_RUN_V1", "label": label, "flags": flags, "base_save": BASE,
                           "started_utc": C.utc(), "code": str(C.CODE), "data_root": str(C.REPO),
                           "allow_weak_tps": allow_weak_tps, "idle_s_at_start": C.idle_seconds()}
    hold_awake(True)
    try:
        foreign = livelock.rimworld_pids()
        if foreign:
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = f"RimWorld already running (pids {foreign}); not started by this task"
            return rec
        night = night_for(out, probe_args, allow_weak_tps=allow_weak_tps)
        night.baseline = night.capture_baseline()
        rec["freeze_now"] = freeze_fields()
        prefix = f"nightsw{label.replace('_', '').lower()}"
        try:
            rec.update(night.controller_session(step_id, run_dir, base=BASE, base_sha=BASE_SHA, prefix=prefix,
                                                flags=flags, run_s=run_s,
                                                step_deadline=time.monotonic() + RN.LAUNCH_TIMEOUT_S + 180.0
                                                + run_s + RN.POST_RUN_RESERVE_S + RN.GRACE_S))
        except RN.NightAbort as exc:
            rec["classification"] = "GLOBAL_CHECK_ABORT"
            rec["abort"] = {"verdict": exc.verdict, "reason": exc.reason}
    finally:
        hold_awake(False)
        rec["finished_utc"] = C.utc()
        rec["lock_released"] = livelock.release(C.REPO, log=C.log)
        rec["metrics"] = harvest(run_dir / "ledger" / "rimplayer.sqlite3", run_dir)
        tps = [(rec.get("tps_pre") or {}).get("tps"), rec.get("tps_post"), rec["metrics"].get("tps_in_run")]
        rec["tps_summary"] = {"pre_recheck": tps[0], "post_probe": tps[1], "in_run": tps[2],
                              "weak_evidence": any(isinstance(t, int | float) and t < S.WEAK_TPS for t in tps)}
        C.write_json(run_dir / "RUN_RECORD.json", rec)
        rec["redactions"] = redact_dir(run_dir)
        C.write_json(run_dir / "RUN_RECORD.json", rec)
    return rec


# ---------------------------------------------------------------------- acceptance verdicts
def bills_verdict(rec: dict[str, Any]) -> dict[str, Any]:
    m = rec.get("metrics") or {}
    outcomes = m.get("steward_outcomes") or {}
    verified = outcomes.get("STEWARD-BILLS-02:VERIFIED_EFFECT", 0)
    rows = [b for t in (rec.get("bills_after") or {}).get("tables") or [] for b in (t.get("bills") or [])
            if isinstance(b, dict) and b.get("recipe_def_name") == "CookMealSimple"]
    target_rows = [b for b in rows if str(b.get("repeat_mode") or "").lower().startswith("targetcount")
                   or b.get("repeat_mode") in {"TargetCount", "Do until you have X"}]
    ok = verified >= 1 and bool(target_rows) and rec.get("classification") in S.COMPLETED_CLASSES
    return {"verdict": "PASS" if ok else "FAIL", "steward_verified_writes": verified,
            "final_meal_bills": rows, "final_targetcount_rows": len(target_rows),
            "no_effect": outcomes.get("STEWARD-BILLS-02:NO_EFFECT", 0)}


def unforbid_verdict(rec: dict[str, Any]) -> dict[str, Any]:
    probe = rec.get("forbid_probe") or {}
    m = rec.get("metrics") or {}
    ok = probe.get("result") == "ACCEPT" and rec.get("classification") in S.COMPLETED_CLASSES
    return {"verdict": "PASS" if ok else "FAIL", "probe_result": probe.get("result"),
            "attempts": probe.get("attempts"), "steward_events": m.get("steward_events"),
            "steward_outcomes": m.get("steward_outcomes")}


def run_accept(ns: argparse.Namespace) -> int:
    out = Path(ns.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    probe_args = ["--start-wait-s", "480", "--observe-s", "150"] if ns.mode == "accept-unforbid" else None
    rec = one_run(out, ns.mode.replace("-", "_"), 1, MODE_FLAGS[ns.mode], ns.run_min * 60.0, probe_args,
                  ns.lock_wait_min * 60.0, allow_weak_tps=ns.allow_weak_tps)
    if rec is None:
        C.log("ACCEPT_NOT_STARTED lock busy")
        return 4
    verdict = unforbid_verdict(rec) if ns.mode == "accept-unforbid" else bills_verdict(rec)
    if verdict["verdict"] == "PASS" and (rec.get("tps_summary") or {}).get("weak_evidence"):
        verdict["verdict"] = "PASS_WEAK_TPS"
    verdict.update({"mode": ns.mode, "classification": rec.get("classification"), "tps": rec.get("tps_summary"),
                    "run_record": str(out / ns.mode.replace("-", "_") / "RUN_RECORD.json")})
    C.write_json(out / "ACCEPTANCE.json", verdict)
    C.log(f"ACCEPTANCE {json.dumps({k: verdict.get(k) for k in ('mode', 'verdict', 'classification', 'tps')})}")
    return 0


# ---------------------------------------------------------------------- ablation
def load_records(out: Path) -> list[dict[str, Any]]:
    path = out / "runs.jsonl"
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def write_interim(out: Path, records: list[dict[str, Any]], target: int) -> dict[str, Any]:
    summary = S.interim(records, target)
    summary["utc"] = C.utc()
    C.write_json(out / "INTERIM.json", summary)
    return summary


def run_ablation(ns: argparse.Namespace) -> int:
    out = Path(ns.out).resolve()
    freeze = C.read_json(out / "FREEZE.json")
    if not freeze:
        C.log("NO_FREEZE: write FREEZE.json with --init-freeze first")
        return 2
    target = int(freeze["target_pairs"])
    t_end = time.monotonic() + ns.deadline_min * 60.0
    started = 0
    not_started = 0
    run_s = float(freeze["run_min"]) * 60.0
    while started < ns.max_runs and not_started < ns.max_not_started:
        if not_started:
            wait = min(ns.retry_wait_min * 60.0, max(0.0, t_end - time.monotonic() - run_s - RUN_OVERHEAD_S))
            C.log(f"ABLATION_RETRY_WAIT {wait:.0f}s after {not_started} not-started attempt(s)")
            time.sleep(wait)
        records = load_records(out)
        slot = S.next_slot(records, target)
        if slot is None:
            C.log("ABLATION_SCHEDULE_COMPLETE")
            break
        if time.monotonic() + run_s + RUN_OVERHEAD_S > t_end:
            C.log("ABLATION_DEADLINE no time for another run")
            break
        violation = freeze_violation(freeze, freeze_fields())
        if violation:
            C.write_json(out / "FREEZE_VIOLATION.json", {"utc": C.utc(), "fields": violation})
            C.log(f"FREEZE_VIOLATION {violation}; stop (new experiment id required)")
            return 5
        pair, arm, attempt = slot
        label = f"p{pair:02d}_{arm.lower()}_a{attempt}"
        C.log(f"ABLATION_RUN {label}")
        rec = one_run(out, label, len(records) + 1, ARM_FLAGS[arm], run_s, None, ns.lock_wait_min * 60.0)
        if rec is None:
            not_started += 1
            C.log("ABLATION_LOCK_BUSY")
            continue
        rec.update({"pair": pair, "arm": arm, "attempt": attempt})
        if "controller" not in rec and rec.get("classification") != "GLOBAL_CHECK_ABORT":
            # Never reached the controller (foreign RimWorld, launch/TPS gate): not an observation, slot kept.
            not_started += 1
            C.append_jsonl(out / "not_started.jsonl", {k: rec.get(k) for k in (
                "label", "classification", "start_failure_reason", "tps_summary", "started_utc", "lock_released")})
            C.log(f"ABLATION_NOT_STARTED {label} {rec.get('classification')}")
            try:
                (out / label).rename(out / f"{label}_notstarted_{int(time.time())}")
            except OSError:
                pass
            if not rec.get("lock_released"):
                return 6
            continue
        started += 1
        not_started = 0
        rec["freeze_violation"] = freeze_violation(freeze, rec.get("freeze_now") or {})
        rec["censored"] = S.censor_reason(rec)
        C.write_json(out / label / "RUN_RECORD.json", rec)
        C.append_jsonl(out / "runs.jsonl", {k: rec.get(k) for k in (
            "label", "pair", "arm", "attempt", "flags", "classification", "censored", "freeze_violation",
            "started_utc", "finished_utc", "tps_summary", "metrics", "run_spend_usd", "lock_released")})
        summary = write_interim(out, load_records(out), target)
        C.log(f"ABLATION_INTERIM pairs={summary['complete_pairs']}/{target} runs={summary['runs_total']} "
              f"censored={summary['engineering_censored_total']}")
        if rec.get("classification") == "GLOBAL_CHECK_ABORT" or not rec.get("lock_released"):
            C.log("ABLATION_SAFETY_STOP")
            return 6
    write_interim(out, load_records(out), target)
    return 0


def init_freeze(ns: argparse.Namespace) -> int:
    out = Path(ns.out).resolve()
    if (out / "FREEZE.json").exists():
        C.log("FREEZE_EXISTS refusing to overwrite")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    freeze = {
        "schema": "STEWARD_3B_ABLATION_FREEZE_V1", "experiment_id": out.name, "utc": C.utc(), **freeze_fields(),
        "scenario": {"base_save": BASE, "base_save_sha256": BASE_SHA,
                     "seed_note": "RimWorld RNG is not controllable through RIMAPI; every run starts from a fresh "
                                  "copy of the same frozen save; pairs run back-to-back with ABBA arm order."},
        "arms": ARM_FLAGS, "run_min": ns.run_min, "target_pairs": ns.target_pairs,
        "stop_rule": "Fixed N: stop when target_pairs uncensored OFF/ON pairs exist. No efficacy stopping or tuning; "
                     "safety stop on any global-check abort, lock anomaly or freeze violation (new experiment id).",
        "censoring": "classification not COMPLETED*, horizon < 150k ticks, or freeze violation; colony wipe is a "
                     "gameplay loss. A censored slot is re-run once; censored twice -> pair excluded.",
        "primary": ns.primary,
    }
    C.write_json(out / "FREEZE.json", freeze)
    C.log(f"FREEZE_WRITTEN {out / 'FREEZE.json'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["accept-unforbid", "accept-bills", "ablation", "init-freeze",
                                                      "interim"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-min", type=float, default=15.0)
    ap.add_argument("--max-runs", type=int, default=1)
    ap.add_argument("--deadline-min", type=float, default=60.0)
    ap.add_argument("--lock-wait-min", type=float, default=LOCK_WAIT_S / 60.0)
    ap.add_argument("--target-pairs", type=int, default=0)
    ap.add_argument("--primary", default="")
    ap.add_argument("--allow-weak-tps", action="store_true", help="acceptance only; verdicts labeled weak")
    ap.add_argument("--max-not-started", type=int, default=2)
    ap.add_argument("--retry-wait-min", type=float, default=20.0)
    ns = ap.parse_args()
    if ns.allow_weak_tps and ns.mode not in MODE_FLAGS:
        ap.error("--allow-weak-tps is for acceptance modes only")
    if ns.mode == "init-freeze":
        return init_freeze(ns)
    if ns.mode == "ablation":
        return run_ablation(ns)
    if ns.mode == "interim":
        out = Path(ns.out).resolve()
        freeze = C.read_json(out / "FREEZE.json") or {}
        print(json.dumps(write_interim(out, load_records(out), int(freeze.get("target_pairs") or 0)), indent=2))
        return 0
    return run_accept(ns)


if __name__ == "__main__":
    raise SystemExit(main())
