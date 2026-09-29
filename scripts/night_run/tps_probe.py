"""TPS gate: unpause at speed 3 through ActionExecutor, then sample ticks/s read-only.

The only mutation is the allowlisted ``set_speed`` (POST /api/v1/game/speed, semantics set_speed) issued
through rimplayer.executor.ActionExecutor, the same intent shape day0_start uses. Sampling is plain
GET /api/v1/game/state. RimWorld speed 3 targets 360 ticks/s, so >= 300 means the machine keeps up.

Usage: tps_probe.py --out OUT_JSON --window-s 75 [--run-id ID] [--no-speed]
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

sys.path.insert(0, str(C.REPO / "src"))

SAMPLE_GAP_S = 5.0
SETTLE_S = 3.0
PLAY_SPEED = 3


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.intents import intent
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority
    from rimplayer.observer import Observer
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    rec: dict[str, Any] = {"started_utc": C.utc(), "requested_window_s": ns.window_s, "play_speed": PLAY_SPEED,
                           "min_tps": L.TPS_MIN, "focus_calls": 0}
    if not os.environ.get("RIMPLAYER_DB"):
        rec["decision"] = "NO_DATA"
        rec["blocker"] = "RIMPLAYER_DB not set"
        C.write_json(out_path, rec)
        return 2
    settings = get_settings()
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe)
    executor.context.run_id = ns.run_id
    samples: list[tuple[float, int | None]] = []
    raw: list[dict[str, Any]] = []
    try:
        if not ns.no_speed:
            await observer.poll_fast(lifecycle=True)
            tick0 = int(observer.state.game_tick or 0)
            result = await asyncio.wait_for(executor.execute(intent(
                source="night_run_tps_gate",
                priority=Priority.P0_LIFECYCLE,
                kind="set_speed",
                semantic="set_speed",
                args={"query": {"speed": PLAY_SPEED}},
                created_game_tick=tick0,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"nightrun-tps:{ns.run_id}:{time.time_ns()}",
            )), timeout=30.0)
            rec["set_speed_result"] = result.value
            rec["set_speed_api_error"] = executor.last_api_error
            await asyncio.sleep(SETTLE_S)
        n = max(2, int(ns.window_s // SAMPLE_GAP_S) + 1)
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
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
        ledger.close()
    min_window = 0.9 * float(ns.window_s) if ns.recheck else L.TPS_GATE_MIN_WINDOW_S
    rec.update(L.tps_gate_decision(samples, min_window_s=min_window))
    rec["samples_raw"] = raw
    rec["finished_utc"] = C.utc()
    C.write_json(out_path, rec)
    print(json.dumps({k: rec.get(k) for k in ("decision", "tps", "window_s", "set_speed_result")}), flush=True)
    return 0 if rec.get("decision") == "PASS" else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--window-s", type=float, default=L.TPS_GATE_WINDOW_S)
    ap.add_argument("--run-id", default="night-tps")
    ap.add_argument("--recheck", action="store_true", help="short pre-step recheck window")
    ap.add_argument("--no-speed", action="store_true", help="measure only, no set_speed")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
