"""Where did the Phase 2 live run miss 2500-tick monitoring slots? Joins evaluations with loop/log timing."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

STAMP = Path(__file__).resolve().parents[1]
REPO = STAMP.parents[2]
RUN = REPO / "artifacts" / "v2_phase2" / "20260928_215715" / "micro" / "MICRO_RUN_phase2_on"
DB = RUN / "ledger" / "rimplayer.sqlite3"
LOG = RUN / "rimplayer_log_slice.txt"
OUT = STAMP / "work" / "MONITORING_GAP_ANALYSIS.json"


def main() -> int:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5.0)
    rows = con.execute(
        "SELECT DISTINCT tick FROM monitoring_evaluations WHERE obligation_id='fire.alert' ORDER BY tick"
    ).fetchall()
    counters = con.execute("SELECT tick, wall_time, total, by_route_json FROM request_counters ORDER BY tick").fetchall()
    con.close()
    ticks = [int(r[0]) for r in rows]
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    missed_by_gap = Counter()
    for gap in gaps:
        missed_by_gap[min(gap // 2500, 10)] += 1
    # log timing: dashboard lines "dN tNNN" and planning/council markers
    pat = re.compile(r"^(\S+ \S+) INFO rimplayer\.loop d\d+ t(\d+) ")
    dash: list[tuple[float, int]] = []
    events: list[tuple[float, str]] = []
    for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pat.match(line)
        ts = line[:23]
        try:
            wall = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S,%f").timestamp()
        except ValueError:
            continue
        if m:
            dash.append((wall, int(m.group(2))))
        elif "operational planning" in line:
            events.append((wall, "needle"))
        elif "council" in line.lower():
            events.append((wall, "council"))
    big = []
    for (w0, t0), (w1, t1) in zip(dash, dash[1:]):
        if t1 - t0 > 2500:
            cause = [name for (we, name) in events if w0 <= we <= w1]
            big.append({"wall_s": round(w1 - w0, 1), "ticks": t1 - t0, "during": cause})
    cause_counts = Counter(tuple(item["during"]) or ("none",) for item in big)
    fast_by_counter = []
    for prev, cur in zip(counters, counters[1:]):
        routes_prev = json.loads(prev[3] or "{}")
        routes_cur = json.loads(cur[3] or "{}")
        key = "/api/v1/game/state"
        fast_by_counter.append(int(routes_cur.get(key, 0)) - int(routes_prev.get(key, 0)))
    result = {
        "source": str(DB.relative_to(REPO)),
        "fire_alert_evaluation_ticks": len(ticks),
        "tick_gap_between_evaluations": {
            "min": min(gaps),
            "median": sorted(gaps)[len(gaps) // 2],
            "max": max(gaps),
            "histogram_slots_skipped(gap//2500)": dict(sorted(missed_by_gap.items())),
        },
        "dashboard_iterations": len(dash),
        "dashboard_iteration_wall_s_median": sorted(round(b[0] - a[0], 2) for a, b in zip(dash, dash[1:]))[
            len(dash) // 2
        ],
        "dashboard_iteration_ticks_median": sorted(b[1] - a[1] for a, b in zip(dash, dash[1:]))[len(dash) // 2],
        "iterations_advancing_more_than_2500_ticks": len(big),
        "big_gap_causes": {"+".join(k): v for k, v in cause_counts.items()},
        "big_gap_examples": big[:12],
        "game_state_fast_polls_between_monitoring_passes": {
            "samples": len(fast_by_counter),
            "min": min(fast_by_counter) if fast_by_counter else None,
            "median": sorted(fast_by_counter)[len(fast_by_counter) // 2] if fast_by_counter else None,
            "max": max(fast_by_counter) if fast_by_counter else None,
        },
    }
    OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
