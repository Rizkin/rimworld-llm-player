"""Read-only verdict for a fire run folder (FIRE-DOMAIN-01 §13.3 guard write path).

Sources: controller ledger (actions, alerts), SETUP_LOWER.json, IGNITE.json, LIVE_SAMPLES.jsonl,
controller_stdout.log, CLOSEOUT.json. The ledger has no idempotency-key column: the reflex write is
identified by source ``reflexes`` + body ``{id, work: Firefighter, priority: 1}`` (key ``firefight:<id>``).
Writes FIRE_VERDICT.json.

Usage: fire_verdict.py RUN_DIR
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

TPS_MIN = 300.0
LOWER_TO = 3


def rows(db: Path, sql: str) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql).fetchall()]
    finally:
        con.close()


def body_of(row: dict[str, Any]) -> dict[str, Any]:
    try:
        args = json.loads(row.get("args_json") or "{}")
    except json.JSONDecodeError:
        return {}
    body = args.get("body") if isinstance(args, dict) else None
    return body if isinstance(body, dict) else {}


def jl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(run: Path) -> dict[str, Any]:
    db = run / "ledger" / "rimplayer.sqlite3"
    closeout = json.loads((run / "CLOSEOUT.json").read_text(encoding="utf-8"))
    lower = json.loads((run / "SETUP_LOWER.json").read_text(encoding="utf-8")) if (
        run / "SETUP_LOWER.json").is_file() else {}
    ignite = json.loads((run / "IGNITE.json").read_text(encoding="utf-8")) if (run / "IGNITE.json").is_file() else {}
    samples = jl(run / "LIVE_SAMPLES.jsonl")
    log = (run / "controller_stdout.log").read_text(encoding="utf-8", errors="replace") if (
        run / "controller_stdout.log").is_file() else ""
    actions = rows(db, "SELECT * FROM actions ORDER BY game_tick, created_at")
    alerts = rows(db, "SELECT label, normalized_kind, category, first_seen_tick, last_seen_tick, cleared_tick, active "
                      "FROM alerts ORDER BY first_seen_tick")
    pid = lower.get("pawn_id")
    fire_alerts = [a for a in alerts if "fire" in str(a.get("label") or "").lower()
                   or "FIRE" in str(a.get("normalized_kind") or "") or "FIRE" in str(a.get("category") or "")]
    ff_rows = []
    for a in actions:
        b = body_of(a)
        if a["kind"] == "set_work_priority" and b.get("work") == "Firefighter":
            ff_rows.append({"game_tick": a["game_tick"], "source": a["source"], "priority": a["priority"],
                            "pawn": b.get("id"), "value": b.get("priority"), "result": a["result"],
                            "category": a["category"], "outcome_class": a["outcome_class"],
                            "created_at": a["created_at"]})
    reflex_ff = [r for r in ff_rows if r["source"] == "reflexes"]
    reflex_ff_pawn = [r for r in reflex_ff if r["pawn"] == pid]
    written = [r for r in reflex_ff_pawn if r["result"] == "SUCCESS"]
    first_write_tick = written[0]["game_tick"] if written else None
    fire_samples = [s for s in samples if s.get("phase") in {"fire", "after"}]
    counts = [s.get("fire_count") for s in fire_samples]
    fire_seen = any(isinstance(c, int) and c > 0 for c in counts)
    first_zero_after_fire = None
    seen = False
    for s in fire_samples:
        c = s.get("fire_count")
        if isinstance(c, int) and c > 0:
            seen = True
        elif seen and c == 0:
            first_zero_after_fire = s
            break
    beat = []
    for s in fire_samples:
        for p in s.get("pawns") or []:
            job = str(p.get("job") or "")
            if "beatfire" in job.lower() or "extinguish" in job.lower():
                beat.append({"elapsed_s": s.get("elapsed_s"), "tick": s.get("tick"), "pawn": p.get("id"),
                             "job": job, "ff": p.get("firefighter")})
    ff_track = [{"elapsed_s": s.get("elapsed_s"), "phase": s.get("phase"), "tick": s.get("tick"),
                 "ff": next((p.get("firefighter") for p in s.get("pawns") or [] if p.get("id") == pid), None),
                 "fire_count": s.get("fire_count")} for s in samples]
    # claim_ownership=False: no P5-P8 intent on the pawn deferred for ownership after the reflex write.
    deferred_after = [
        {"game_tick": a["game_tick"], "source": a["source"], "kind": a["kind"], "priority": a["priority"],
         "result": a["result"], "category": a["category"], "body": body_of(a)}
        for a in actions if first_write_tick is not None and a["game_tick"] >= first_write_tick
        and str(a["result"]).startswith("DEFERRED") and body_of(a).get("id") in {pid, None}]
    p5_p8_after = [
        {"game_tick": a["game_tick"], "source": a["source"], "kind": a["kind"], "priority": a["priority"],
         "result": a["result"], "category": a["category"], "body": body_of(a)}
        for a in actions if first_write_tick is not None and a["game_tick"] >= first_write_tick
        and str(a["priority"]) in {"5", "6", "7", "8", "P5", "P6", "P7", "P8"} or (
            first_write_tick is not None and a["game_tick"] >= first_write_tick
            and re.match(r"P[5-8]", str(a["priority"] or "")))]
    fire_log = [ln for ln in log.splitlines() if re.search(r"fire|Firefighter|firefight", ln, re.I)][:60]
    tps = (closeout.get("tps_pre") or {}).get("tps")
    checks = {
        "setup_lower_success": lower.get("result") == "SUCCESS",
        "setup_readback_3": any(p.get("id") == pid and p.get("firefighter") == LOWER_TO
                                for p in lower.get("readback_after") or []),
        "hold_stayed_3": bool((closeout.get("controller") or {}).get("setup", {}).get("hold_readbacks"))
        and all(v == LOWER_TO for v in closeout["controller"]["setup"]["hold_readbacks"]),
        "ignited": bool(ignite.get("ignited")),
        "controller_saw_fire_alert": bool(fire_alerts),
        "reflex_ff1_once_for_pawn": len(written) == 1,
        "no_second_reflex_write_same_episode": len(written) <= 1,
        "fire_seen": fire_seen,
        "fire_out": first_zero_after_fire is not None,
        "colonist_beat_fire": bool(beat),
        "no_ownership_deferral_after_write": not deferred_after,
    }
    required = ("setup_lower_success", "hold_stayed_3", "ignited", "controller_saw_fire_alert",
                "reflex_ff1_once_for_pawn", "fire_out", "colonist_beat_fire")
    verdict = "PASS" if all(checks[k] for k in required) else "FAIL_OR_NOT_EXERCISED"
    summary = {"run": run.name, "verdict": verdict, "tps_pre": tps,
               "tps_post": (closeout.get("stop_after") or {}).get("tps_post"),
               "weak_evidence_low_tps": not isinstance(tps, (int, float)) or tps < TPS_MIN,
               "stop_reason": (closeout.get("controller") or {}).get("stop_reason"), "checks": checks,
               "lowered_pawn": pid, "ff_rows": ff_rows, "reflex_ff_rows_for_pawn": reflex_ff_pawn,
               "fire_alerts": fire_alerts, "beat_fire_samples": beat[:20], "ff_track": ff_track,
               "first_zero_after_fire": {k: first_zero_after_fire.get(k) for k in ("elapsed_s", "tick")}
               if first_zero_after_fire else None,
               "deferred_after_write": deferred_after, "p5_p8_rows_after_write": p5_p8_after[:40],
               "ignite": {k: ignite.get(k) for k in ("ignited", "cell", "kind", "target", "guard", "save", "utc")},
               "fire_log": fire_log, "lock_released": closeout.get("lock_released"),
               "rimworld_pids_after": closeout.get("rimworld_pids_after"),
               "base_saves_unchanged": closeout.get("base_saves_unchanged"),
               "profile_unchanged": closeout.get("profile_unchanged"),
               "disposables_deleted": closeout.get("disposables_deleted")}
    (run / "FIRE_VERDICT.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return summary


if __name__ == "__main__":
    s = main(Path(sys.argv[1]).resolve())
    print(json.dumps({k: s[k] for k in ("verdict", "tps_pre", "stop_reason", "checks", "lowered_pawn",
                                         "reflex_ff_rows_for_pawn", "first_zero_after_fire")}, indent=1,
                     default=str))
    print(json.dumps({"fire_alerts": s["fire_alerts"], "beat": s["beat_fire_samples"][:5],
                      "deferred_after": s["deferred_after_write"], "ff_rows": s["ff_rows"]}, indent=1, default=str))
