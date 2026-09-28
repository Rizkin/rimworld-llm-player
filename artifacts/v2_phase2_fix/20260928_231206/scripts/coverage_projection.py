"""Project 2500-tick slot coverage of the Phase 2 live run if monitoring ran on every fast poll.

Inputs: dashboard iteration (wall, tick) points and Needle/Council markers from the Phase 2 log slice,
plus the measured fast polls per iteration (request_counters). Needle/Council calls are awaited inline,
so an iteration that contains one is modelled as polls in its first/last NORMAL_ITER_S seconds and a
poll-free window in between. Ticks are interpolated linearly in wall time inside an iteration.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

STAMP = Path(__file__).resolve().parents[1]
REPO = STAMP.parents[2]
LOG = REPO / "artifacts" / "v2_phase2" / "20260928_215715" / "micro" / "MICRO_RUN_phase2_on" / "rimplayer_log_slice.txt"
OUT = STAMP / "work" / "COVERAGE_PROJECTION.json"
CADENCE = 2500
POLLS_PER_ITER = 6
NORMAL_ITER_S = 5.9


def parse() -> tuple[list[tuple[float, int]], list[tuple[float, str]]]:
    pat = re.compile(r"^(\S+ \S+) INFO rimplayer\.loop d\d+ t(\d+) ")
    dash: list[tuple[float, int]] = []
    events: list[tuple[float, str]] = []
    for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            wall = datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S,%f").timestamp()
        except ValueError:
            continue
        m = pat.match(line)
        if m:
            dash.append((wall, int(m.group(2))))
        elif "operational planning" in line:
            events.append((wall, "needle"))
        elif "rimplayer.council" in line:
            events.append((wall, "council"))
    return dash, events


def coverage(ticks: list[int], end_tick: int) -> float:
    slots = {t // CADENCE for t in ticks}
    first = min(slots)
    expected = end_tick // CADENCE - first + 1
    return round(len(slots) / expected, 4)


def main() -> int:
    dash, events = parse()
    loop_ticks = [t for _, t in dash]
    fast_ticks: list[int] = []
    for (w0, t0), (w1, t1) in zip(dash, dash[1:]):
        span_w = max(w1 - w0, 1e-6)
        blocked = any(w0 <= we <= w1 for we, _ in events) and span_w > NORMAL_ITER_S
        if blocked:
            half = NORMAL_ITER_S / 2
            points = [w0 + half * i / (POLLS_PER_ITER // 2) for i in range(POLLS_PER_ITER // 2)]
            points += [w1 - half + half * i / (POLLS_PER_ITER // 2) for i in range(POLLS_PER_ITER // 2)]
        else:
            points = [w0 + span_w * i / POLLS_PER_ITER for i in range(POLLS_PER_ITER)]
        for p in points:
            fast_ticks.append(int(t0 + (t1 - t0) * (p - w0) / span_w))
    fast_ticks.append(dash[-1][1])
    end = dash[-1][1]
    result = {
        "model": __doc__.strip(),
        "iterations": len(dash),
        "coverage_2500_loop_hook_projected": coverage(loop_ticks, end),
        "coverage_2500_loop_hook_measured_live": 0.6306,
        "coverage_2500_fast_poll_hook_projected": coverage(fast_ticks, end),
        "blocked_iterations": sum(
            1
            for (w0, _), (w1, _) in zip(dash, dash[1:])
            if any(w0 <= we <= w1 for we, _ in events) and (w1 - w0) > NORMAL_ITER_S
        ),
    }
    OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
