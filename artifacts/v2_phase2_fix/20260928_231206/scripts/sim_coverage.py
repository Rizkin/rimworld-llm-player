"""Fake-clock coverage numbers (same harness as tests/unit/test_phase2_fix_monitoring_cadence.py)."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

STAMP = Path(__file__).resolve().parents[1]
REPO = STAMP.parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from rimplayer.config import Settings  # noqa: E402
from rimplayer.ledger import Ledger  # noqa: E402
from rimplayer.monitoring.metrics import monitoring_metrics  # noqa: E402
from tests.unit.test_phase2_fix_monitoring_cadence import _Harness, _run, _tick, _timeline  # noqa: E402


def measure(heartbeats: bool) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Ledger(Path(tmp) / "s.sqlite3", settings=Settings())
        try:
            harness = _Harness(ledger)
            events = _timeline(900.0)
            end = _run(harness, events, heartbeats=heartbeats)
            m = monitoring_metrics(ledger.list_monitoring_evaluations("run-f"), [], now_tick=end)
            return {
                "game_ticks": end - _tick(0),
                "coverage": m["monitoring_coverage_rate"],
                "fresh_slot_rate": m["monitoring_fresh_slot_rate"],
                "evaluations": m["evaluations"],
                "max_commitment_unchecked_ticks": harness.max_unchecked,
            }
        finally:
            ledger.close()


def main() -> None:
    out = {
        "timeline": "6 s iterations; every 3rd +24 s Needle block, every 10th +53 s; heartbeat 3 s; 368 ticks/s",
        "fast_poll_plus_heartbeat": measure(True),
        "fast_poll_only": measure(False),
    }
    (STAMP / "work" / "SIM_COVERAGE.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
