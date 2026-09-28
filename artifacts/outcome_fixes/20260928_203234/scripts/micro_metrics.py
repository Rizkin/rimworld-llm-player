"""Read-only ledger metrics for the micro-runs vs the Gate B baseline (same queries on both).

Usage: micro_metrics.py   (writes micro/MICRO_METRICS.json and MICRO_RUN_manualprio_{off,on}/SUMMARY.json)
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

sys.path.insert(0, str(C.REPO / "src"))
from rimplayer.state import FoodBand, food_band  # noqa: E402

GATE_B = C.REPO / "artifacts" / "gate_b_reliability" / "20260927_234603"
MANUAL_PRE = C.REPO / "artifacts" / "manualprio_prep" / "20260928_202324" / "SAVE.json"
FOOD_WORKS = {"Hunting", "Cooking", "Hauling", "Growing"}
SENT = {"VERIFIED_EFFECT", "SUBMITTED_UNVERIFIED", "NO_EFFECT", "GAME_REJECTED", "AMBIGUOUS_TIMEOUT",
        "TRANSPORT_FAILURE"}
SKIPPED = {"UNCHANGED", "REJECTED_PRECONDITION"}


def _args(raw: str | None) -> dict[str, Any]:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def ledger_metrics(db: Path) -> dict[str, Any]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT source, semantic, result, outcome_class, category, args_json, created_at, game_tick "
            "FROM actions ORDER BY created_at")]
        samples = [dict(r) for r in con.execute(
            "SELECT game_tick, food_days FROM dashboard_metric_samples ORDER BY id")]
        alerts = [r[0] for r in con.execute("SELECT label FROM alerts")]
    finally:
        con.close()
    m: dict[str, Any] = {"actions_total": len(rows),
                         "outcome_class": dict(Counter(str(r["outcome_class"]) for r in rows))}

    wp = [r for r in rows if r["semantic"] == "set_work_priority"]
    m["work_priority"] = {
        "rows": len(wp),
        "sent": sum(1 for r in wp if r["outcome_class"] in SENT),
        "skipped": sum(1 for r in wp if r["outcome_class"] in SKIPPED),
        "verified_effect": sum(1 for r in wp if r["outcome_class"] == "VERIFIED_EFFECT"),
        "no_effect": sum(1 for r in wp if r["outcome_class"] == "NO_EFFECT"),
        "submitted_unverified": sum(1 for r in wp if r["outcome_class"] == "SUBMITTED_UNVERIFIED"),
        "game_rejected": sum(1 for r in wp if r["outcome_class"] == "GAME_REJECTED"),
        "by_category": dict(Counter(str(r["category"]) for r in wp)),
        "by_source_outcome": dict(Counter(f"{r['source']}|{r['outcome_class']}" for r in wp)),
    }

    food = []
    for r in wp:
        body = _args(r["args_json"]).get("body") or {}
        if r["source"] == "reflexes" and body.get("work") in FOOD_WORKS and body.get("priority") == 1:
            food.append((r, int(body.get("id") or 0), str(body["work"])))
    pairs: dict[str, Counter[str]] = defaultdict(Counter)
    first_sent: dict[str, dict[str, Any]] = {}
    for r, pid, work in food:
        key = f"{pid}:{work}"
        pairs[key][str(r["outcome_class"])] += 1
        if r["outcome_class"] in SENT and key not in first_sent:
            first_sent[key] = {"outcome_class": r["outcome_class"], "category": r["category"],
                               "game_tick": r["game_tick"], "created_at": r["created_at"]}
    sends = {k: sum(v for oc, v in c.items() if oc in SENT) for k, c in pairs.items()}
    bands = [food_band(float(s["food_days"])) for s in samples if s["food_days"] is not None]
    food_alerts = sorted({a for a in alerts if a and any(t in a.lower() for t in ("food", "starv", "malnutrition"))})
    m["food"] = {
        "reflex_food_rows": len(food),
        "reflex_food_unchanged_rows": sum(1 for r, _, _ in food if r["outcome_class"] == "UNCHANGED"),
        "reflex_food_sent_rows": sum(sends.values()),
        "max_rows_per_pair": max((sum(c.values()) for c in pairs.values()), default=0),
        "max_sends_per_pair": max(sends.values(), default=0),
        "pairs": {k: dict(c) for k, c in sorted(pairs.items())},
        "first_send_per_pair": first_sent,
        "pressure_band_samples": dict(Counter(b.value if hasattr(b, "value") else str(b) for b in bands)),
        "pressure_observed_band": any(b in {FoodBand.LOW, FoodBand.CRITICAL} for b in bands),
        "food_alert_labels": food_alerts,
        "pressure_observed": bool(food) or any(b in {FoodBand.LOW, FoodBand.CRITICAL} for b in bands)
        or bool(food_alerts),
    }

    fb = [r for r in rows if r["semantic"] == "set_forbidden"]
    prod = [r for r in fb if r["source"] == "production"]
    m["forbid"] = {
        "rows": len(fb),
        "by_source_outcome": dict(Counter(f"{r['source']}|{r['outcome_class']}" for r in fb)),
        "by_category": dict(Counter(str(r["category"]) for r in fb)),
        "production_unforbid_rows": len(prod),
        "production_unforbid_unchanged": sum(1 for r in prod if r["outcome_class"] == "UNCHANGED"),
        "production_unforbid_targets": [(_args(r["args_json"]).get("body") or {}).get("thing_ids") for r in prod][:20],
        "production_unforbid_body_forbidden_values": sorted({str((_args(r["args_json"]).get("body") or {})
                                                                 .get("forbidden")) for r in prod}),
    }
    rep = Counter(f"{r['source']}|{r['semantic']}|{r['args_json']}" for r in rows)
    m["top_repeated_intents"] = [{"key": k[:220], "count": c} for k, c in rep.most_common(5)]
    m["max_repeat_same_intent"] = rep.most_common(1)[0][1] if rep else 0
    if samples:
        m["ticks_advanced"] = int(samples[-1]["game_tick"]) - int(samples[0]["game_tick"])
    return m


def manual_rank_evidence(m: dict[str, Any]) -> dict[str, Any]:
    pre = json.loads(MANUAL_PRE.read_text(encoding="utf-8"))["work_priorities_pre"]["pawns"]
    ranks = {f"{p['id']}:{w}": v for p in pre for w, v in (p.get("work_priorities") or {}).items()}
    cases = []
    for key, first in m["food"]["first_send_per_pair"].items():
        rank = ranks.get(key)
        cases.append({"pair": key, "base_save_rank": rank, "first_send": first,
                      "rank_2_4_to_1_verified": bool(rank in {2, 3, 4} and first["outcome_class"] == "VERIFIED_EFFECT")})
    ok = any(c["rank_2_4_to_1_verified"] for c in cases)
    return {"source_of_pre_rank": str(MANUAL_PRE.relative_to(C.REPO)), "cases": cases,
            "M_MANUAL_rank_raise_reads_1": "PASS" if ok else "NOT_EXERCISED",
            "note": "base-save rank is the rank at save time; the first delivered reflex write for the pair is "
                    "the first food write for it in this run (earlier writes by other emitters to the same pair "
                    "are listed under work_priority.by_source_outcome)"}


def gate_b_baseline() -> dict[str, Any]:
    closeout = json.loads((GATE_B / "GATE_B_CLOSEOUT.json").read_text(encoding="utf-8"))
    per: list[dict[str, Any]] = []
    for db in sorted(GATE_B.glob("run_*/ledger/rimplayer.sqlite3")):
        rc = db.parent.parent / "RUN_CLOSEOUT.json"
        trial = json.loads(rc.read_text(encoding="utf-8")).get("trial_index") if rc.is_file() else None
        if trial is None:
            continue
        per.append(ledger_metrics(db))
    n = len(per)

    def tot(path: tuple[str, ...]) -> int:
        s = 0
        for m in per:
            v: Any = m
            for p in path:
                v = (v or {}).get(p) if isinstance(v, dict) else None
            s += int(v or 0)
        return s

    oc: Counter[str] = Counter()
    for m in per:
        oc.update(m["outcome_class"])
    keys = ("rows", "sent", "skipped", "verified_effect", "no_effect", "submitted_unverified", "game_rejected")
    return {
        "source": "artifacts/gate_b_reliability/20260927_234603 run_*/ledger (trial runs only)",
        "runs": n,
        "closeout_outcome_class_distribution": closeout["live_runs"].get("outcome_class_distribution"),
        "outcome_class_total": dict(oc),
        "outcome_class_per_run_mean": {k: round(v / n, 1) for k, v in oc.items()} if n else {},
        "work_priority_total": {k: tot(("work_priority", k)) for k in keys},
        "work_priority_per_run_mean": {k: round(tot(("work_priority", k)) / n, 1) for k in keys} if n else {},
        "food_reflex_rows_per_run_mean": round(tot(("food", "reflex_food_rows")) / n, 1) if n else None,
        "food_reflex_unchanged_per_run_mean": round(tot(("food", "reflex_food_unchanged_rows")) / n, 1) if n else None,
        "food_max_rows_per_pair_max": max((m["food"]["max_rows_per_pair"] for m in per), default=0),
        "food_max_sends_per_pair_max": max((m["food"]["max_sends_per_pair"] for m in per), default=0),
        "production_unforbid_rows_total": tot(("forbid", "production_unforbid_rows")),
        "max_repeat_same_intent_max": max((m["max_repeat_same_intent"] for m in per), default=0),
        "max_repeat_same_intent_mean": round(sum(m["max_repeat_same_intent"] for m in per) / n, 1) if n else None,
        "ticks_advanced_mean": round(sum(int(m.get("ticks_advanced") or 0) for m in per) / n, 1) if n else None,
    }


def main() -> int:
    out: dict[str, Any] = {"schema": "OUTCOME_FIXES_MICRO_METRICS_V1", "utc": C.utc(), "gate_b": gate_b_baseline()}
    for label in ("manualprio_off", "manualprio_on"):
        run_dir = C.STAMP / "micro" / f"MICRO_RUN_{label}"
        db = run_dir / "ledger" / "rimplayer.sqlite3"
        if not db.is_file():
            out[label] = {"present": False}
            continue
        m = ledger_metrics(db)
        if label == "manualprio_on":
            m["manual_rank_evidence"] = manual_rank_evidence(m)
        rc = run_dir / "RUN_CLOSEOUT.json"
        if rc.is_file():
            r = json.loads(rc.read_text(encoding="utf-8"))
            m["run"] = {k: r.get(k) for k in ("classification", "controller", "progress", "log_counts",
                                              "game_ticking_after_controller", "engineering_closeout_outcome",
                                              "stall_incident_files", "window_samples")}
        out[label] = m
        C.write_json(run_dir / "SUMMARY.json", m)
    C.write_json(C.STAMP / "micro" / "MICRO_METRICS.json", out)
    print(json.dumps({"gate_b_runs": out["gate_b"]["runs"],
                      **{k: (out[k].get("run") or {}).get("classification") for k in ("manualprio_off", "manualprio_on")
                         if isinstance(out.get(k), dict)}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
