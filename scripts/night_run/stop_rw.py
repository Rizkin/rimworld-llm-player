"""Stop isolated RimWorld, optionally after a read-only tick-rate probe.

Adapted from artifacts/v2_commitments_act/20260929_105845/scripts/stop_rw.py. Mirrors production
LifecycleManager._stop_rimworld: quit_game via ActionExecutor (allowlisted POST /api/v1/game/quit), bounded
wait for exit, then taskkill of PIDs whose command line proves they are the isolated instance only
(a RimWorld started by the user is never killed). The probe samples GET /api/v1/game/state and changes
nothing (it measures the game as the controller left it).

Usage: stop_rw.py --out OUT_JSON [--probe-s 20] [--run-id ID]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import logic as L  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

QUIT_WAIT_S = 90.0
SAMPLE_GAP_S = 5.0


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.intents import intent
    from rimplayer.launcher import rimworld_pids
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority
    from rimplayer.observer import Observer
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    settings = get_settings()
    t0 = time.monotonic()
    rec: dict[str, Any] = {"started_utc": C.utc(), "pids_before": rimworld_pids(), "focus_calls": 0}
    if not rec["pids_before"]:
        rec["result"] = "NOT_RUNNING"
        C.write_json(out_path, rec)
        return 0
    if not os.environ.get("RIMPLAYER_DB"):
        rec["result"] = "REFUSED_NO_LEDGER"
        C.write_json(out_path, rec)
        return 3
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe)
    executor.context.run_id = ns.run_id
    try:
        res = await transport.request("GET", "/api/v1/version", timeout=5.0, max_read_retries=0,
                                      health_probe=True, lifecycle=True, quiet_network=True)
        rec["rimapi_reachable"] = bool(res.ok)
        if res.ok:
            samples: list[tuple[float, int | None]] = []
            raw: list[dict[str, Any]] = []
            n = max(2, int(ns.probe_s // SAMPLE_GAP_S) + 1)
            for i in range(n):
                g = await transport.request("GET", "/api/v1/game/state", timeout=5.0, max_read_retries=0,
                                            lifecycle=True, quiet_network=True)
                t = time.monotonic()
                gd = g.envelope.data if (g.ok and g.envelope) else None
                tick = gd.get("game_tick") if isinstance(gd, dict) else None
                samples.append((t, tick if isinstance(tick, int) else None))
                raw.append({"utc": C.utc(), "ok": bool(g.ok), "tick": tick,
                            "paused": gd.get("is_paused") if isinstance(gd, dict) else None,
                            "speed": gd.get("speed") if isinstance(gd, dict) else None})
                if i < n - 1:
                    await asyncio.sleep(SAMPLE_GAP_S)
            probe = L.tps_measure(samples)
            probe["samples_raw"] = raw
            probe["advancing"] = bool(probe.get("ticks") and probe["ticks"] > 0)
            rec["tick_probe"] = probe
            try:
                await observer.poll_fast(lifecycle=True)
                tick0 = int(observer.state.game_tick or 0)
            except Exception:  # noqa: BLE001
                tick0 = 0
            try:
                result = await asyncio.wait_for(executor.execute(intent(
                    source="night_run_harness_stop",
                    priority=Priority.P0_LIFECYCLE,
                    kind="quit_game",
                    semantic="quit_game",
                    args={"body": {}},
                    created_game_tick=tick0,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"nightrun-quit:{out_path.stem}:{time.time_ns()}",
                )), timeout=30.0)
                rec["quit_result"] = result.value
            except Exception as exc:  # noqa: BLE001
                rec["quit_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
        ledger.close()
    deadline = time.monotonic() + QUIT_WAIT_S
    while time.monotonic() < deadline and rimworld_pids():
        await asyncio.sleep(1.0)
    rec["exited_gracefully"] = not rimworld_pids()
    if not rec["exited_gracefully"]:
        rec["kill"] = C.kill_isolated_rimworld()
        end = time.monotonic() + 30.0
        while time.monotonic() < end and rimworld_pids():
            await asyncio.sleep(1.0)
    rec["pids_after"] = rimworld_pids()
    rec["result"] = "STOPPED" if not rec["pids_after"] else "STILL_RUNNING"
    rec["elapsed_s"] = round(time.monotonic() - t0, 1)
    rec["finished_utc"] = C.utc()
    C.write_json(out_path, rec)
    print(json.dumps({k: rec.get(k) for k in ("result", "quit_result", "exited_gracefully", "elapsed_s")}),
          flush=True)
    return 0 if rec["result"] in {"STOPPED", "NOT_RUNNING"} else 3


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--probe-s", type=float, default=6.0)
    ap.add_argument("--run-id", default="night-stop")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
