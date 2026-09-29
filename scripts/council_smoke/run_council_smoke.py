"""Phase 5 Council live smoke: typed domain-sectioned Council (and optionally pull detail) with flags ON.

One controller run on a fresh disposable copy of ``v21_base_manualprio`` (ADR-V2_1-HIERARCHY-THAW-07 §9):
take ``runtime/LIVE_RUN.lock`` (atomic, 60-s poll, bounded) -> global checks -> launch+load -> 20-s TPS
recheck -> controller ``run --local-ai`` for ``--run-min`` (hands-off) -> stop RimWorld (tick probe) ->
global checks -> delete disposable -> release the lock -> read-only harvest of the Council ledger rows.

``--local-ai`` keeps the Needle planner local, so the Guardian Council synthesis is the only paid model
caller (Council replaces Grand Strategy / Commander when ``COUNCIL_ENABLED``). The run is killed if the
durable OpenRouter spend passes ``--spend-cap-usd``. Every Council provider call is appended to the
Phase 5 ``CALL_LEDGER.jsonl`` after the run; the smoke refuses to start if the ledger cannot absorb the
worst case. All RIMAPI writes happen in subprocesses through ActionExecutor.

    $env:RIMPLAYER_DATA_ROOT='D:\\Rim_worldplayer'
    python scripts/council_smoke/run_council_smoke.py --out artifacts/phase5_council/live_smoke/<ts> --pull
"""

from __future__ import annotations

import argparse
import json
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
import run_steward as RS  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

from rimplayer.council.ablation import CallLedger, scrub_secrets  # noqa: E402

BASE = "v21_base_manualprio"
PHASE5_FLAGS = ("council_typed_domains_enabled", "council_pull_detail_enabled")
LEDGER = C.REPO / "artifacts" / "phase5_council" / "CALL_LEDGER.jsonl"
MAX_CALLS_PER_CYCLE = 2


class SmokeNight(RN.Night):
    def capture_worktable_save(self, step_id: int, step_dir: Path, prefix: str) -> dict[str, Any] | None:
        return None

    def env_for(self, step_dir: Path, prefix: str, flags: dict[str, str] | None = None) -> dict[str, str]:
        env = super().env_for(step_dir, prefix, flags)
        for k in PHASE5_FLAGS:
            env.pop(k.upper(), None)
        return env


def smoke_flags(pull: bool) -> dict[str, str]:
    return {
        "council_enabled": "true",
        "commitments_enabled": "true",
        "monitoring_enabled": "true",
        "commitment_actions_enabled": "false",
        "needle_commitment_schema_enabled": "false",
        "council_typed_domains_enabled": "true",
        "council_pull_detail_enabled": "true" if pull else "false",
    }


def _q(conn: sqlite3.Connection, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    try:
        return list(conn.execute(sql, args))
    except sqlite3.Error:
        return []


def _json(text: str | None) -> Any:
    try:
        return json.loads(text) if text else None
    except json.JSONDecodeError:
        return None


def council_harvest(db: Path) -> dict[str, Any]:
    if not db.is_file():
        return {"error": "no controller ledger"}
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cycles = []
        for row in _q(conn, "SELECT cycle_id, snapshot_id, call_record_json, install_source FROM council_cycles "
                            "ORDER BY rowid"):
            rec = _json(row["call_record_json"]) or {}
            product = rec.get("product_result") or {}
            cycles.append({
                "cycle_id": row["cycle_id"],
                "install_source": row["install_source"],
                "outcome": rec.get("outcome"),
                "failure_class": rec.get("failure_class"),
                "model": rec.get("model"),
                "input_tokens": rec.get("input_tokens"),
                "output_tokens": rec.get("output_tokens"),
                "reported_cost_usd": rec.get("reported_cost_usd"),
                "latency_ms": rec.get("latency_ms"),
                "reused_persisted_response": rec.get("reused_persisted_response"),
                "mode": product.get("mode"),
                "digest_source": product.get("digest_source"),
                "detail_requests": product.get("detail_requests"),
                "provider_calls": product.get("provider_calls") or [],
                "typed": product.get("typed"),
                "commitment_objective_ids": product.get("commitment_objective_ids"),
                "commitment_rejections": product.get("commitment_rejections"),
                "commitments_required_missing": product.get("commitments_required_missing"),
            })
        commitments = _q(conn, "SELECT objective_id, domain, status FROM commitments ORDER BY created_tick")
    finally:
        conn.close()
    paid = [c for cyc in cycles for c in cyc["provider_calls"] if not c.get("reused_persisted_response")]
    return {
        "council_cycles": cycles,
        "council_cycles_total": len(cycles),
        "typed_cycles": sum(1 for c in cycles if c["typed"] is not None or c["mode"] in {"push", "pull"}),
        "paid_provider_calls": len(paid),
        "digest_sources": dict(Counter(str(c["digest_source"]) for c in cycles)),
        "detail_reads": sum(len(c["detail_requests"] or []) for c in cycles),
        "commitments": [dict(r) for r in commitments],
        "commitments_by_status": dict(Counter(r["status"] for r in commitments)),
    }


def log_tracebacks(run_dir: Path) -> dict[str, Any]:
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                     for p in (run_dir / "controller_stdout.log", run_dir / "controller_stderr.log") if p.is_file())
    lines = text.splitlines()
    return {
        "traceback": sum(1 for ln in lines if "Traceback (most recent call last)" in ln),
        "typed_ignored_warning": any("council_typed_domains_enabled ignored" in ln for ln in lines),
        "pull_ignored_warning": any("council_pull_detail_enabled ignored" in ln for ln in lines),
        "council_mode_line": any("council mode enabled" in ln for ln in lines),
    }


def ledger_calls(harvest: dict[str, Any], run_label: str) -> int:
    ledger = CallLedger(LEDGER, cap=40)
    n = 0
    for cyc in harvest.get("council_cycles") or []:
        for call in cyc["provider_calls"]:
            if call.get("reused_persisted_response"):
                continue
            ledger.record_completed(
                sent={"run": run_label, "arm": "live_smoke", "case_id": cyc["cycle_id"], "repeat": 0,
                      "call_kind": call.get("kind"), "purpose": "phase5 live smoke (controller Council call)"},
                done={"outcome": cyc["outcome"] or "unknown", "response_model": cyc["model"],
                      "input_tokens": call.get("input_tokens"), "output_tokens": call.get("output_tokens"),
                      "reported_cost_usd": call.get("reported_cost_usd"), "latency_ms": call.get("latency_ms")},
            )
            n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-min", type=float, default=12.0)
    ap.add_argument("--pull", action="store_true")
    ap.add_argument("--max-cycles", type=int, default=6, help="worst-case Council cycles reserved against the cap")
    ap.add_argument("--spend-cap-usd", type=float, default=0.008)
    ap.add_argument("--lock-wait-min", type=float, default=90.0)
    ns = ap.parse_args()
    out = Path(ns.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    worst = ns.max_cycles * (MAX_CALLS_PER_CYCLE if ns.pull else 1)
    remaining = CallLedger(LEDGER, cap=40).remaining()
    if worst > remaining:
        C.log(f"SMOKE_REFUSED worst-case calls {worst} > ledger remaining {remaining}")
        return 3
    RN.CONTROLLER_CMD = [RN.PY, "-u", "-m", "rimplayer", "run", "--local-ai", "--max-days", "50"]
    RN.COST_CAP_USD = ns.spend_cap_usd
    flags = smoke_flags(ns.pull)
    label = "pull" if ns.pull else "push"
    run_dir = out / label
    run_dir.mkdir(parents=True, exist_ok=True)
    task = f"phase5:council_smoke:{out.name}:{label}"
    if not livelock.acquire(C.REPO, task, max_wait_s=ns.lock_wait_min * 60.0, log=C.log):
        return 4
    rec: dict[str, Any] = {"schema": "PHASE5_COUNCIL_SMOKE_V1", "label": label, "flags": flags, "base_save": BASE,
                           "controller_cmd": " ".join(RN.CONTROLLER_CMD[1:]), "spend_cap_usd": ns.spend_cap_usd,
                           "started_utc": C.utc(), "code": str(C.CODE), "data_root": str(C.REPO)}
    try:
        foreign = livelock.rimworld_pids()
        if foreign:
            rec["classification"] = "START_FAILURE"
            rec["start_failure_reason"] = f"RimWorld already running (pids {foreign}); not started by this task"
        else:
            night = SmokeNight(argparse.Namespace(
                out=str(out), dry_run=False, steps=None, total_budget_min=24 * 60, force_time=True,
                commitment_flags=RN.DEFAULT_COMMITMENT_FLAGS, bill_save=None))
            night.baseline = night.capture_baseline()
            run_s = ns.run_min * 60.0
            try:
                rec.update(night.controller_session(
                    1, run_dir, base=BASE, base_sha=C.BASE_SAVES[BASE], prefix="nightp5smoke", flags=flags,
                    run_s=run_s, step_deadline=time.monotonic() + RN.LAUNCH_TIMEOUT_S + 180.0 + run_s
                    + RN.POST_RUN_RESERVE_S + RN.GRACE_S))
            except RN.NightAbort as exc:
                rec["classification"] = "GLOBAL_CHECK_ABORT"
                rec["abort"] = {"verdict": exc.verdict, "reason": exc.reason}
    finally:
        rec["finished_utc"] = C.utc()
        rec["lock_released"] = livelock.release(C.REPO, log=C.log)
        db = run_dir / "ledger" / "rimplayer.sqlite3"
        rec["metrics"] = RS.harvest(db, run_dir)
        rec["council"] = council_harvest(db)
        rec["logs"] = log_tracebacks(run_dir)
        rec["call_ledger_rows_added"] = ledger_calls(rec["council"], f"live_smoke_{out.name}_{label}")
        rec["tps_summary"] = {"pre_recheck": (rec.get("tps_pre") or {}).get("tps"), "post_probe": rec.get("tps_post"),
                              "in_run": rec["metrics"].get("tps_in_run")}
        C.write_json(run_dir / "RUN_RECORD.json", scrub_secrets(rec))
        rec["redactions"] = RS.redact_dir(run_dir)
        C.write_json(run_dir / "RUN_RECORD.json", scrub_secrets(rec))
    council = rec["council"]
    summary = {
        "label": label, "classification": rec.get("classification"), "tps": rec["tps_summary"],
        "council_cycles": council.get("council_cycles_total"),
        "paid_provider_calls": council.get("paid_provider_calls"),
        "digest_sources": council.get("digest_sources"), "detail_reads": council.get("detail_reads"),
        "commitments_by_status": council.get("commitments_by_status"), "logs": rec["logs"],
        "lock_released": rec["lock_released"],
    }
    C.write_json(out / "SMOKE_SUMMARY.json", summary)
    C.log(f"SMOKE {json.dumps(summary, default=str)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
