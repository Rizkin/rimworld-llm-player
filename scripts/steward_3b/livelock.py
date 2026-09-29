"""Shared ``runtime/LIVE_RUN.lock`` of the data tree (O_CREAT|O_EXCL), held for one live run or merge.

Stale only when older than 60 min AND no RimWorldWin64 process runs. Busy: poll every 60 s, bounded.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

STALE_S = 60 * 60.0
POLL_S = 60.0


def rimworld_pids() -> list[int]:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq RimWorldWin64.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, check=False).stdout
    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower().startswith("rimworldwin64"):
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    return pids


def lock_path(data_root: Path) -> Path:
    return data_root / "runtime" / "LIVE_RUN.lock"


def acquire(data_root: Path, task: str, *, max_wait_s: float, log=print) -> bool:
    lock = lock_path(data_root)
    deadline = time.monotonic() + max_wait_s
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
                holder = lock.read_text(encoding="utf-8", errors="replace")[:300]
            except OSError:
                continue
            if age > STALE_S and not rimworld_pids():
                log(f"LOCK_STALE removing (age {age:.0f}s, no RimWorld): {holder}")
                lock.unlink(missing_ok=True)
                continue
            if time.monotonic() >= deadline:
                log(f"LOCK_BUSY giving up after {max_wait_s:.0f}s: {holder}")
                return False
            log(f"LOCK_BUSY waiting {POLL_S:.0f}s: {holder}")
            time.sleep(POLL_S)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"task": task, "pid": os.getpid(), "start": datetime.now().isoformat(timespec="seconds")}, fh)
        log(f"LOCK_ACQUIRED task={task} pid={os.getpid()}")
        return True


def release(data_root: Path, *, log=print) -> bool:
    """Delete the lock only if this process holds it and RimWorld has fully stopped."""
    lock = lock_path(data_root)
    try:
        holder = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if holder.get("pid") != os.getpid():
        log(f"LOCK_NOT_OURS {holder}")
        return False
    for _ in range(60):
        if not rimworld_pids():
            break
        time.sleep(5)
    if rimworld_pids():
        log("LOCK_KEPT RimWorld still running")
        return False
    lock.unlink(missing_ok=True)
    log("LOCK_RELEASED")
    return True
