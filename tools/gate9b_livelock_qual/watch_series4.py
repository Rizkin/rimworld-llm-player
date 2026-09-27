"""Watch Series-4 benchmark + WebUI; write SERIES_STATUS every ~45s."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.benchmark import load_progress  # noqa: E402
from rimplayer.benchmark_runner import GATE9B_SERIES  # noqa: E402
from rimplayer.config import get_settings  # noqa: E402


def _status(url: str) -> int | None:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return int(resp.status)
    except Exception:
        return None


def main() -> int:
    stamp_file = ROOT / "artifacts" / "gate9b_run_02" / "LATEST_SERIES4_STAMP.txt"
    if not stamp_file.is_file():
        print("no LATEST_SERIES4_STAMP.txt")
        return 2
    stamp = stamp_file.read_text(encoding="utf-8").strip()
    art = ROOT / "artifacts" / "gate9b_run_02" / stamp
    pid_meta = json.loads((art / "BENCHMARK_PID.json").read_text(encoding="utf-8"))
    pid = int(pid_meta["pid"])
    settings = get_settings()
    watcher_path = art / "UI_WATCHER.jsonl"
    status_path = art / "SERIES_STATUS.json"

    while True:
        alive = True
        try:
            import psutil  # type: ignore

            alive = psutil.pid_exists(pid)
        except Exception:
            # Fallback: Windows tasklist
            import subprocess

            out = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}"], text=True, errors="replace"
            )
            alive = str(pid) in out

        progress = load_progress(settings, series=GATE9B_SERIES) or {}
        live = _status("http://127.0.0.1:8787/api/dashboard/live")
        council = _status("http://127.0.0.1:8787/api/dashboard/council")
        root = _status("http://127.0.0.1:8787/")
        row = {
            "at": datetime.now(UTC).isoformat(),
            "benchmark_pid": pid,
            "benchmark_alive": alive,
            "live_status": live,
            "council_status": council,
            "root_status": root,
            "attempts": progress.get("attempts"),
            "n": progress.get("n"),
            "in_flight": progress.get("in_flight"),
            "ok": progress.get("ok"),
            "reason": progress.get("reason"),
            "outcomes": {
                "healthy": progress.get("HEALTHY_COLONY_PASS_rate"),
                "survival": progress.get("SURVIVAL_PASS_rate"),
                "wipe": progress.get("COLONY_WIPE_rate"),
                "engineering": progress.get("engineering_failure_rate"),
            },
            "runs_completed": len(progress.get("runs") or [])
            if isinstance(progress.get("runs"), list)
            else 0,
            "state": "RUNNING" if alive else "STOPPED",
        }
        status_path.write_text(json.dumps(row, indent=2, default=str), encoding="utf-8")
        with watcher_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")
        print(json.dumps(row, default=str))
        if not alive:
            # Final summary
            summary = {
                "GATE9B_SERIES": 4,
                "stamp": stamp,
                "progress": progress,
                "final_status": row,
                "series3_lock_sha_expected": "257fb005ca0236a211b7a762af969f8dedc106f0c282c077dfd30d8099809ba3",
            }
            (art / "SUMMARY.json").write_text(
                json.dumps(summary, indent=2, default=str), encoding="utf-8"
            )
            return 0
        time.sleep(45)


if __name__ == "__main__":
    raise SystemExit(main())
