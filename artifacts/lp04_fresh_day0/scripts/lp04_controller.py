"""LP-04 controller process: the real ``cli.main run --local-ai`` (cmd_run -> ensure_playing_colony -> GameLoop.run)
on a FRESH colony, FOOD_THAW_02_ENABLED on.

Test seams (this process only; no controller code on disk changes):

* ``demo_start.should_start_new_colony`` returns True on its first call, so ``ensure_playing_colony`` takes its
  existing new-colony branch (world seed from the loaded save's config, temperate tile from ``/world/grid``,
  ``Lifecycle.start_new_colony`` -> allowlisted ``start_game`` through ActionExecutor). No dev mode, no spawning.
* ``ActionExecutor.execute`` is wrapped read-only to trace every stockpile_create / growing_zone_create /
  zone_validate with result, outcome, category, API error and the raw response data.
* ``ZoneFootprints.record`` / ``_drop`` / ``sync`` are traced (identity, persisted rects).

Env: LP4_OUT (evidence dir, TRACE.jsonl).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
OUT = Path(os.environ["LP4_OUT"]).resolve()
TRACE = OUT / "TRACE.jsonl"
WATCHED = {"stockpile_create", "growing_zone_create", "zone_validate", "start_game"}


def trace(event: str, /, **payload: Any) -> None:
    try:
        with TRACE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event,
                                 **payload}, default=str) + "\n")
    except Exception as exc:  # noqa: BLE001 - evidence capture must never break the controller
        print(f"TRACE_ERROR {type(exc).__name__}: {exc}", flush=True)


import rimplayer.demo_start as demo_start  # noqa: E402
from rimplayer.executor import ActionExecutor  # noqa: E402
from rimplayer.food_thaw import ZoneFootprints  # noqa: E402

_calls = {"n": 0}
_real_should = demo_start.should_start_new_colony


def _should(*, playable: bool, living_colonists: int) -> bool:
    _calls["n"] += 1
    real = _real_should(playable=playable, living_colonists=living_colonists)
    forced = _calls["n"] == 1
    trace("should_start_new_colony", call=_calls["n"], playable=playable, living=living_colonists, real=real,
          returned=True if forced else real)
    return True if forced else real


demo_start.should_start_new_colony = _should

_real_execute = ActionExecutor.execute


async def _execute(self: ActionExecutor, item: Any) -> Any:
    result = await _real_execute(self, item)
    if item.kind in WATCHED:
        outcome = getattr(self, "last_outcome", None)
        trace("execute", kind=item.kind, source=item.source, intent_id=item.intent_id,
              idempotency_key=item.idempotency_key, created_game_tick=item.created_game_tick,
              body=(item.args or {}).get("body"), result=result.value,
              outcome_class=outcome.value if outcome is not None else None,
              category=getattr(self, "last_category", None), api_error=getattr(self, "last_api_error", None),
              response_data=getattr(self, "last_response_data", None))
    return result


ActionExecutor.execute = _execute  # type: ignore[method-assign]

_real_sync = ZoneFootprints.sync
_real_record = ZoneFootprints.record
_real_drop = ZoneFootprints._drop


def _sync(self: ZoneFootprints, identity: str | None) -> None:
    before = (self.identity, self._loaded)
    _real_sync(self, identity)
    if before != (self.identity, self._loaded):
        trace("footprints_sync", identity=identity, loaded=self._loaded, store=self._store is not None,
              reload_count=self.last_reload_count, size=len(self))


def _record(self: ZoneFootprints, map_id: int, zone_id: int, rect: Any, **kw: Any) -> None:
    _real_record(self, map_id, zone_id, rect, **kw)
    trace("footprints_record", identity=self.identity, store=self._store is not None, map_id=map_id,
          zone_id=zone_id, rect=list(rect), **kw)


def _drop(self: ZoneFootprints, key: tuple[int, int], reason: str) -> None:
    _real_drop(self, key, reason)
    trace("footprints_drop", identity=self.identity, key=list(key), reason=reason)


ZoneFootprints.sync = _sync  # type: ignore[method-assign]
ZoneFootprints.record = _record  # type: ignore[method-assign]
ZoneFootprints._drop = _drop  # type: ignore[method-assign]

if __name__ == "__main__":
    from rimplayer.cli import main

    argv = ["run", "--local-ai", "--max-days", "50"]
    trace("start", argv=argv)
    raise SystemExit(main(argv))
