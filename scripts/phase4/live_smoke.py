"""Phase 4 live smoke (plan §17): one short controller run with strategic_digest_enabled + scene_graph_enabled.

Reuses the night-run harness: runtime/LIVE_RUN.lock of the data tree (atomic create, 60-s poll, stale rule) ->
global checks -> fresh disposable copy of v21_base_manualprio -> launch+load (isolated BOT_DISPOSABLE_TEST
profile, exact ModsConfig, prefs) -> TPS recheck -> controller for --run-min -> clean stop with tick probe ->
global checks -> delete disposable -> release the lock. All RIMAPI writes happen in the controller subprocess
through ActionExecutor; this script only reads the run ledger and logs afterwards.

Run from the data root with code from this checkout::

    $env:RIMPLAYER_DATA_ROOT='D:\\Rim_worldplayer'; python <code>/scripts/phase4/live_smoke.py --out <dir>
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "steward_3b"))
sys.path.insert(0, str(HERE.parent / "night_run"))
import common as C  # noqa: E402
import livelock  # noqa: E402
import run_night as RN  # noqa: E402

BASE = "v21_base_manualprio"
FLAGS = {
    **{name: "true" for name in RN.DEFAULT_COMMITMENT_FLAGS.split(",")},
    "strategic_digest_enabled": "true",
    "scene_graph_enabled": "true",
}
LOCK_WAIT_S = 90 * 60.0
FORBIDDEN_TEXT = (re.compile(r"/api/"), re.compile(r"\(\s*-?\d+\s*,\s*-?\d+\s*(,\s*-?\d+\s*)?\)"))


def _rows(conn: sqlite3.Connection, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    try:
        return list(conn.execute(sql, args))
    except sqlite3.Error:
        return []


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in _texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in _texts(v)]
    return []


def harvest(run_dir: Path) -> dict[str, Any]:
    db = run_dir / "ledger" / "rimplayer.sqlite3"
    out: dict[str, Any] = {}
    if db.is_file():
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            s = _rows(conn, "SELECT game_tick, created_at, population, food_days FROM dashboard_metric_samples "
                            "ORDER BY game_tick")
            if len(s) >= 2:
                from datetime import datetime

                wall = (datetime.fromisoformat(s[-1]["created_at"]) - datetime.fromisoformat(s[0]["created_at"]))
                dticks = int(s[-1]["game_tick"]) - int(s[0]["game_tick"])
                out.update({"tick_start": s[0]["game_tick"], "tick_end": s[-1]["game_tick"], "dticks": dticks,
                            "game_days": round(dticks / 60000.0, 3),
                            "tps_in_run": round(dticks / wall.total_seconds(), 1) if wall.total_seconds() > 0 else None,
                            "pop_start": s[0]["population"], "pop_end": s[-1]["population"]})
            planner = _rows(conn, "SELECT route, result FROM planner_decisions")
            out["planner_decisions_by_route"] = dict(Counter(r["route"] for r in planner))
            cycles = _rows(conn, "SELECT cycle_id, call_record_json, usage_json, install_source FROM council_cycles "
                                 "ORDER BY rowid")
            council: list[dict[str, Any]] = []
            for row in cycles:
                record = json.loads(row["call_record_json"] or "{}")
                request = (record.get("sanitized_request") or {})
                messages = json.loads(request["text"]).get("messages", []) if isinstance(request.get("text"), str) \
                    else request.get("messages", [])
                system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
                user_raw = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
                try:
                    user = json.loads(user_raw) if user_raw else {}
                except json.JSONDecodeError:
                    user = {}
                digest = user.get("strategic_digest")
                scene = user.get("scene_relations")
                leaks = [t for t in _texts(digest) + _texts(scene) if any(p.search(t) for p in FORBIDDEN_TEXT)]
                council.append({
                    "cycle_id": row["cycle_id"], "install_source": row["install_source"],
                    "provider_called": bool(messages), "outcome": record.get("outcome"),
                    "failure_class": record.get("failure_class"),
                    "has_strategic_digest": digest is not None,
                    "digest_bytes": len(json.dumps(digest, separators=(",", ":"), ensure_ascii=False).encode())
                    if digest is not None else None,
                    "digest_safety": (digest or {}).get("safety"),
                    "scene_relations": scene,
                    "context_addendum_in_system": "strategic_digest (when present)" in system,
                    "user_bytes": len(user_raw.encode()), "forbidden_text_hits": leaks,
                    "input_tokens": (json.loads(row["usage_json"] or "{}") or {}).get("input_tokens"),
                })
            out["council_cycles"] = council
            out["model_calls"] = {
                "council_provider_calls": sum(1 for c in council if c["provider_called"]),
                "needle_decisions": out["planner_decisions_by_route"].get("needle", 0),
            }
            out["model_calls"]["total"] = sum(out["model_calls"].values())
            actions = _rows(conn, "SELECT source, outcome_class FROM actions")
            out["actions_by_source"] = dict(Counter(r["source"] for r in actions))
            out["outcomes"] = dict(Counter(r["outcome_class"] or "NONE" for r in actions))
        finally:
            conn.close()
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                     for p in (run_dir / "controller_stdout.log", run_dir / "controller_stderr.log") if p.is_file())
    out["log_phase4_enabled"] = [ln[-200:] for ln in text.splitlines() if "phase4 context enabled" in ln][:2]
    council_lines = [ln for ln in text.splitlines() if "phase4 council context" in ln]
    needle_lines = [ln for ln in text.splitlines() if "phase4 needle sections" in ln]
    out["log_phase4_council"] = [ln[-160:] for ln in council_lines[:5]]
    out["log_phase4_needle_count"] = len(needle_lines)
    out["log_phase4_needle_states"] = dict(Counter(
        re.sub(r"kept:\d+", "kept", " ".join(ln.split("phase4 needle sections", 1)[1].split()[:2]))
        for ln in needle_lines))
    out["log_phase4_needle_sample"] = [ln[-160:] for ln in needle_lines[:3]]
    out["log_errors"] = sum(1 for ln in text.splitlines() if "digest build failed" in ln or "scene graph build failed"
                            in ln)
    out["tracebacks"] = text.count("Traceback (most recent call last)")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-min", type=float, default=8.0)
    ns = ap.parse_args()
    if ns.run_min > 10.0:
        raise SystemExit("live smoke is capped at 10 minutes")
    out = Path(ns.out).resolve()
    run_dir = out / "smoke"
    run_dir.mkdir(parents=True, exist_ok=True)
    task = f"phase4_live_smoke:{out.name}"
    if not livelock.acquire(C.REPO, task, max_wait_s=LOCK_WAIT_S, log=C.log):
        C.write_json(out / "SMOKE.json", {"verdict": "NOT_STARTED", "reason": "lock busy", "utc": C.utc()})
        return 4
    rec: dict[str, Any] = {"schema": "RIMPLAYER_V2_1_PHASE4_SMOKE_V1", "flags": FLAGS, "base_save": BASE,
                           "run_min": ns.run_min, "started_utc": C.utc(), "code": str(C.CODE),
                           "data_root": str(C.REPO)}
    try:
        foreign = livelock.rimworld_pids()
        if foreign:
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = f"RimWorld already running (pids {foreign}); not started by this task"
        else:
            night = RN.Night(argparse.Namespace(out=str(out), dry_run=False, steps=None, total_budget_min=60,
                                                force_time=True, commitment_flags=RN.DEFAULT_COMMITMENT_FLAGS,
                                                bill_save=None))
            night.baseline = night.capture_baseline()
            rec["code_sha"] = C.git_head()
            run_s = ns.run_min * 60.0
            try:
                rec.update(night.controller_session(
                    1, run_dir, base=BASE, base_sha=C.BASE_SAVES[BASE], prefix="nightp4_", flags=FLAGS, run_s=run_s,
                    step_deadline=time.monotonic() + RN.LAUNCH_TIMEOUT_S + 180.0 + run_s + RN.POST_RUN_RESERVE_S
                    + RN.GRACE_S))
            except RN.NightAbort as exc:
                rec["classification"] = "GLOBAL_CHECK_ABORT"
                rec["abort"] = {"verdict": exc.verdict, "reason": exc.reason}
    finally:
        rec["finished_utc"] = C.utc()
        rec["lock_released"] = livelock.release(C.REPO, log=C.log)
        rec["phase4"] = harvest(run_dir)
        C.write_json(run_dir / "RUN_RECORD.json", rec)
    p4 = rec["phase4"]
    council = p4.get("council_cycles") or []
    ok = (
        rec.get("classification") in {"COMPLETED", "COMPLETED_BUDGET"}
        and bool(p4.get("log_phase4_enabled"))
        and any(c["has_strategic_digest"] and c["scene_relations"] is not None and c["context_addendum_in_system"]
                for c in council if c["provider_called"])
        and not any(c["forbidden_text_hits"] for c in council)
        and p4.get("log_phase4_needle_count", 0) > 0
        and p4.get("log_errors", 1) == 0
        and (p4.get("model_calls") or {}).get("total", 99) <= 30
    )
    verdict = {
        "verdict": "PASS" if ok else "FAIL", "classification": rec.get("classification"),
        "tps": {"pre_recheck": (rec.get("tps_pre") or {}).get("tps"), "post_probe": rec.get("tps_post"),
                "in_run": p4.get("tps_in_run")},
        "game_days": p4.get("game_days"), "model_calls": p4.get("model_calls"),
        "run_spend_usd": rec.get("run_spend_usd"), "lock_released": rec["lock_released"],
        "run_record": str(run_dir / "RUN_RECORD.json"),
    }
    C.write_json(out / "SMOKE.json", verdict)
    C.log(f"PHASE4_SMOKE {json.dumps(verdict)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
