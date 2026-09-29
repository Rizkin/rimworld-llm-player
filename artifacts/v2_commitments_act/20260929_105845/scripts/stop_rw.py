"""Stop isolated RimWorld (copied from dialog_thaw_probe scripts/stop_rw.py; stamp-local ledger only).

Mirrors production LifecycleManager._stop_rimworld: quit_game via ActionExecutor
(allowlisted POST /api/v1/game/quit), bounded wait for exit, then Launcher.terminate
(taskkill of the disposable instance). Never touches windows or the normal profile.
Usage: stop_rw.py <out_json>
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("RIMPLAYER_DB", str(Path(__file__).resolve().parents[1] / "ledger" / "rimplayer.sqlite3"))
Path(os.environ["RIMPLAYER_DB"]).parent.mkdir(parents=True, exist_ok=True)

QUIT_WAIT_S = 90.0
PROBE_GAP_S = 6.0


def _utc() -> str:
    return datetime.now(UTC).isoformat()


async def main(out_path: Path) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.intents import intent
    from rimplayer.launcher import IsolatedSession, Launcher, rimworld_pids
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority, SessionProvenance
    from rimplayer.observer import Observer
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    settings = get_settings()
    t0 = time.monotonic()
    rec: dict[str, Any] = {"started_utc": _utc(), "pids_before": rimworld_pids(), "focus_calls": 0}
    if not rec["pids_before"]:
        rec["result"] = "NOT_RUNNING"
        out_path.write_text(json.dumps(rec, indent=2, default=str) + "\n", encoding="utf-8")
        return 0
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe)
    executor.context.run_id = f"outcomefix-stop-{out_path.stem}"
    try:
        res = await transport.request("GET", "/api/v1/version", timeout=5.0, max_read_retries=0,
                                      health_probe=True, lifecycle=True, quiet_network=True)
        rec["rimapi_reachable"] = bool(res.ok)
        if res.ok:
            try:
                tick = 0
                probe: dict[str, Any] = {}
                for i in (1, 2):
                    g = await transport.request("GET", "/api/v1/game/state", timeout=5.0, max_read_retries=0,
                                                lifecycle=True, quiet_network=True)
                    gd = g.envelope.data if (g.ok and g.envelope) else None
                    probe[f"s{i}"] = {"utc": _utc(), "ok": bool(g.ok),
                                      "tick": (gd or {}).get("game_tick") if isinstance(gd, dict) else None,
                                      "paused": (gd or {}).get("is_paused") if isinstance(gd, dict) else None,
                                      "program_state": (gd or {}).get("program_state") if isinstance(gd, dict) else None}
                    if i == 1:
                        await asyncio.sleep(PROBE_GAP_S)
                t1, t2 = probe["s1"].get("tick"), probe["s2"].get("tick")
                probe["advancing"] = bool(isinstance(t1, int) and isinstance(t2, int) and t2 > t1)
                rec["tick_probe"] = probe
                try:
                    await observer.poll_fast(lifecycle=True)
                    tick = int(observer.state.game_tick or 0)
                except Exception:  # noqa: BLE001
                    pass
                result = await asyncio.wait_for(executor.execute(intent(
                    source="outcomefix_harness_stop",
                    priority=Priority.P0_LIFECYCLE,
                    kind="quit_game",
                    semantic="quit_game",
                    args={"body": {}},
                    created_game_tick=tick,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"outcomefix-quit:{out_path.parent.name}:{time.time_ns()}",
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
        Launcher(settings).terminate(IsolatedSession(settings.isolated_savedata_dir(), SessionProvenance.BOT_DISPOSABLE_TEST))
        end = time.monotonic() + 30.0
        while time.monotonic() < end and rimworld_pids():
            await asyncio.sleep(1.0)
        rec["terminated_via"] = "Launcher.terminate(taskkill)"
    rec["pids_after"] = rimworld_pids()
    rec["result"] = "STOPPED" if not rec["pids_after"] else "STILL_RUNNING"
    rec["elapsed_s"] = round(time.monotonic() - t0, 1)
    rec["finished_utc"] = _utc()
    out_path.write_text(json.dumps(rec, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: rec.get(k) for k in ("result", "quit_result", "exited_gracefully", "elapsed_s")}), flush=True)
    return 0 if rec["result"] in {"STOPPED", "NOT_RUNNING"} else 3


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(Path(sys.argv[1]).resolve())))
