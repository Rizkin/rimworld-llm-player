"""Controller process for the zone-footprint attach check: the pre-night zone_meal controller (real
``cli.main run --local-ai`` with its expand_crops TEST SETUP injection and read-only traces) plus read-only
traces of ``ZoneFootprints.sync`` / ``record`` / ``_drop`` (identity, reload count, persisted rect).

Env: PNC_OUT (evidence dir, TRACE.jsonl), ZFA_PHASE (A|B), PNC_INJECT_MAX.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
ZMC = REPO / "artifacts" / "pre_night_checks" / "20260929_185231" / "scripts" / "zone_meal_controller.py"
sys.path.insert(0, str(REPO / "src"))

spec = importlib.util.spec_from_file_location("zone_meal_controller", ZMC)
assert spec is not None and spec.loader is not None
zmc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(zmc)

from rimplayer.food_thaw import ZoneFootprints  # noqa: E402

PHASE = os.environ.get("ZFA_PHASE", "?")
_real_sync = ZoneFootprints.sync
_real_record = ZoneFootprints.record
_real_drop = ZoneFootprints._drop


def _sync(self: ZoneFootprints, identity: str | None) -> None:
    before = (self.identity, self._loaded)
    _real_sync(self, identity)
    if before != (self.identity, self._loaded):
        zmc.trace("footprints_sync", phase=PHASE, identity=identity, loaded=self._loaded,
                  store=self._store is not None, reload_count=self.last_reload_count, size=len(self),
                  rects={f"{k[0]}:{k[1]}": list(v.rect) for k, v in self._rects.items()})


def _record(self: ZoneFootprints, map_id: int, zone_id: int, rect: Any, **kw: Any) -> None:
    _real_record(self, map_id, zone_id, rect, **kw)
    zmc.trace("footprints_record", phase=PHASE, identity=self.identity, store=self._store is not None,
              map_id=map_id, zone_id=zone_id, rect=list(rect), **{k: v for k, v in kw.items()})


def _drop(self: ZoneFootprints, key: tuple[int, int], reason: str) -> None:
    _real_drop(self, key, reason)
    zmc.trace("footprints_drop", phase=PHASE, identity=self.identity, key=list(key), reason=reason)


ZoneFootprints.sync = _sync  # type: ignore[method-assign]
ZoneFootprints.record = _record  # type: ignore[method-assign]
ZoneFootprints._drop = _drop  # type: ignore[method-assign]

if __name__ == "__main__":
    from rimplayer.cli import main

    argv = ["run", "--local-ai", "--max-days", "50", "--needle-interval-hours", zmc.INTERVAL_H]
    zmc.trace("start", phase=PHASE, argv=argv, inject_max=zmc.INJECT_MAX)
    raise SystemExit(main(argv))
