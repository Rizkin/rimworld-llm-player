"""Read-only Gate B ledger scan for silent-success mutations.

Opens every run ledger read-only (sqlite URI mode=ro) and replays per-run mutation streams
against the Gate B starting state (gateb_frozen_base.rws; same SHA-256 as dialogprobe_W.rws,
so the write-probe baseline readback is the Gate B baseline).

Replay rules (binary-verified game semantics, see EVIDENCE/il_game_*.txt):
  * Pawn_WorkSettings.GetPriority returns 3 for any stored value > 0 when
    PlaySettings.useWorkPriorities is false (the Gate B profile; all readable rows are 3).
    CacheWorkGiversInOrder orders by GetPriority. So a positive write onto an already-positive
    work type is behaviorally inert; 0 -> positive enables; positive -> 0 disables.
  * RIMAPI GetWorkPriorities omits rows with GetPriority <= 0, so baseline rows present == stored > 0.
  * Pawn_DraftController.set_Drafted returns immediately when value == current.
  * CompForbiddable.set_Forbidden returns immediately when value == current.
"""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3
from pathlib import Path
from typing import Any

DELIVERED = {"SUCCESS", "ACCEPTED_PENDING", "FAILED_VERIFIED", "ALREADY_SATISFIED_SENT"}

SOURCE_CLASS = {
    "reflexes": "Reflex",
    "planner:needle": "Needle",
    "production": "production_module",
    "medical": "medical_module",
    "combat": "combat_module",
    "day0": "lifecycle_playbook",
    "epoch": "lifecycle_epoch",
    "saves": "harness_lifecycle",
    "gateb_harness_stop": "harness_lifecycle",
    "lifecycle": "lifecycle",
    "demo": "other",
}


def source_class(src: str | None) -> str:
    if not src:
        return "unknown"
    if src in SOURCE_CLASS:
        return SOURCE_CLASS[src]
    if src.startswith("planner:"):
        return "planner:" + src.split(":", 1)[1]
    if "council" in src:
        return "Council"
    return src


def load_baseline(path: Path) -> dict[int, set[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    before = data["before"]
    out: dict[int, set[str]] = {}
    for row in before.get("/api/v1/colonists/detailed") or []:
        pawn = row.get("colonist") or {}
        pid = int(pawn.get("id") or 0)
        rows = (row.get("colonist_work_info") or {}).get("work_priorities") or []
        out[pid] = {r["work_type"] for r in rows if int(r.get("priority") or 0) > 0}
    return out


def body_of(args_json: str | None) -> dict[str, Any]:
    try:
        args = json.loads(args_json or "{}")
    except json.JSONDecodeError:
        return {}
    body = args.get("body") if isinstance(args, dict) else None
    return body if isinstance(body, dict) else {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateb", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    gateb = Path(a.gateb)
    baseline = load_baseline(Path(a.baseline))
    ledgers = sorted(gateb.glob("run_*/ledger/rimplayer.sqlite3"))

    total = 0
    by_sem = collections.Counter()
    by_sem_src = collections.defaultdict(collections.Counter)
    by_sem_outcome = collections.defaultdict(collections.Counter)
    by_sem_result = collections.defaultdict(collections.Counter)
    outcome_all = collections.Counter()
    failures = collections.Counter()
    no_effect_loop_rows: list[dict[str, Any]] = []
    repeat_same_args = collections.Counter()

    wp = {
        "delivered": 0,
        "rejected_or_not_sent": 0,
        "effective_enable": 0,
        "effective_disable": 0,
        "inert_rank_on_active": 0,
        "inert_zero_on_inactive": 0,
        "unknown_pawn": 0,
        "by_priority": collections.Counter(),
        "by_work": collections.Counter(),
        "inert_by_source": collections.Counter(),
        "effective_by_source": collections.Counter(),
        "inert_by_work": collections.Counter(),
        "inert_by_source_work": collections.Counter(),
        "effective_by_work": collections.Counter(),
        "rejected_by_work": collections.Counter(),
        "result_by_work": collections.defaultdict(collections.Counter),
    }
    draft = {
        "delivered": 0,
        "effective": 0,
        "inert_same_value": 0,
        "by_value": collections.Counter(),
        "by_source": collections.Counter(),
        "inert_by_source": collections.Counter(),
    }
    forbid = {
        "delivered": 0,
        "thing_submissions": 0,
        "repeat_same_thing_value": 0,
        "first_seen_thing_value": 0,
        "by_value": collections.Counter(),
        "by_source": collections.Counter(),
    }
    runs_meta = []

    for db in ledgers:
        run = db.parent.parent.name
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        rows = con.execute(
            "select source, kind, semantic, args_json, result, outcome_class, created_at, game_tick "
            "from actions order by created_at"
        ).fetchall()
        for cat, msg, diag in con.execute("select category, message, diagnostic_json from failures"):
            failures[cat] += 1
            if cat == "ACTION_NO_EFFECT_LOOP":
                no_effect_loop_rows.append({"run": run, "message": msg, "diagnostic": diag})
        con.close()
        runs_meta.append({"run": run, "actions": len(rows)})

        state = {pid: set(works) for pid, works in baseline.items()}
        drafted: dict[int, bool] = {pid: False for pid in baseline}
        forbid_state: dict[int, bool] = {}
        last_args: dict[str, str] = {}

        for src, kind, sem, args_json, result, oc, _created, _tick in rows:
            sem = sem or kind or "?"
            total += 1
            by_sem[sem] += 1
            by_sem_src[sem][source_class(src)] += 1
            by_sem_outcome[sem][oc or "NULL"] += 1
            by_sem_result[sem][result or "NULL"] += 1
            outcome_all[oc or "NULL"] += 1
            key = f"{sem}"
            if last_args.get(key) == args_json:
                repeat_same_args[sem] += 1
            last_args[key] = args_json or ""

            body = body_of(args_json)
            delivered = oc in {"SUBMITTED_UNVERIFIED", "VERIFIED_EFFECT", "NO_EFFECT", "AMBIGUOUS_TIMEOUT"}
            if sem == "set_work_priority":
                work = str(body.get("work") or "")
                prio = int(body.get("priority") or 0)
                pid = int(body.get("id") or 0)
                wp["by_priority"][prio] += 1
                wp["by_work"][work] += 1
                wp["result_by_work"][work][f"{result}/{oc}"] += 1
                if not delivered:
                    wp["rejected_or_not_sent"] += 1
                    wp["rejected_by_work"][work] += 1
                    continue
                wp["delivered"] += 1
                if pid not in state:
                    wp["unknown_pawn"] += 1
                    continue
                active = work in state[pid]
                if prio > 0 and active:
                    wp["inert_rank_on_active"] += 1
                    wp["inert_by_source"][source_class(src)] += 1
                    wp["inert_by_work"][work] += 1
                    wp["inert_by_source_work"][f"{source_class(src)}|{work}"] += 1
                elif prio > 0:
                    wp["effective_enable"] += 1
                    wp["effective_by_source"][source_class(src)] += 1
                    wp["effective_by_work"][work] += 1
                    state[pid].add(work)
                elif active:
                    wp["effective_disable"] += 1
                    wp["effective_by_source"][source_class(src)] += 1
                    wp["effective_by_work"][work] += 1
                    state[pid].discard(work)
                else:
                    wp["inert_zero_on_inactive"] += 1
                    wp["inert_by_source"][source_class(src)] += 1
                    wp["inert_by_work"][work] += 1
            elif sem == "set_draft":
                if not delivered:
                    continue
                pid = int(body.get("pawn_id") or 0)
                val = bool(body.get("is_drafted"))
                draft["delivered"] += 1
                draft["by_value"][str(val)] += 1
                draft["by_source"][source_class(src)] += 1
                if drafted.get(pid) == val:
                    draft["inert_same_value"] += 1
                    draft["inert_by_source"][source_class(src)] += 1
                else:
                    draft["effective"] += 1
                    drafted[pid] = val
            elif sem == "set_forbidden":
                if not delivered:
                    continue
                forbid["delivered"] += 1
                val = bool(body.get("forbidden"))
                forbid["by_value"][str(val)] += 1
                forbid["by_source"][source_class(src)] += 1
                for tid in body.get("thing_ids") or []:
                    forbid["thing_submissions"] += 1
                    if forbid_state.get(int(tid)) == val:
                        forbid["repeat_same_thing_value"] += 1
                    else:
                        forbid["first_seen_thing_value"] += 1
                        forbid_state[int(tid)] = val

    def plain(obj: Any) -> Any:
        if isinstance(obj, collections.Counter):
            return dict(obj.most_common())
        if isinstance(obj, dict):
            return {k: plain(v) for k, v in obj.items()}
        return obj

    per_semantic = {
        sem: {
            "count": n,
            "share_of_all_actions": round(n / total, 4) if total else 0,
            "sources": dict(by_sem_src[sem].most_common()),
            "outcome_class": dict(by_sem_outcome[sem].most_common()),
            "result": dict(by_sem_result[sem].most_common()),
            "consecutive_identical_args_repeats": repeat_same_args[sem],
        }
        for sem, n in by_sem.most_common()
    }
    out = {
        "schema": "RIMPLAYER_SILENT_SUCCESS_LEDGER_SCAN_V1",
        "gate_b_dir": str(gateb),
        "ledgers": len(ledgers),
        "total_actions": total,
        "outcome_class_all": dict(outcome_all.most_common()),
        "failures_by_category": dict(failures.most_common()),
        "action_no_effect_loop_rows": len(no_effect_loop_rows),
        "action_no_effect_loop_samples": no_effect_loop_rows[:5],
        "baseline_active_work_types": {str(k): sorted(v) for k, v in baseline.items()},
        "per_semantic": per_semantic,
        "work_priority_replay": plain(wp),
        "draft_replay": plain(draft),
        "forbid_replay": plain(forbid),
        "runs": runs_meta,
    }
    Path(a.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("ledgers", "total_actions", "outcome_class_all", "failures_by_category", "action_no_effect_loop_rows")}, indent=1))
    print("per_semantic:")
    for sem, row in per_semantic.items():
        print(f"  {sem:<28} {row['count']:>6} {row['sources']} {row['outcome_class']}")
    print("work_priority_replay:", json.dumps({k: v for k, v in plain(wp).items() if k != 'result_by_work'}, indent=1))
    print("draft_replay:", json.dumps(plain(draft)))
    print("forbid_replay:", json.dumps(plain(forbid)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
