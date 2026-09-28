"""Part B follow-up on the same loaded save (same Probe/step machinery, <=2 attempts each):
- forbid: first pass selected nothing (filtered on a non-existent 'Item' category; 0 mutations sent);
  pick an unforbidden Chunk* thing instead.
- work_type_toggle: ranked 3->2 read back unchanged (all enabled work types read 3, consistent with
  manual priorities off, Phase 1C U7); probe the distinct on/off capability 3->0->3.
Usage: write_probe_followup.py --save NAME
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import probe_lib as L  # noqa: E402
import write_probe as WP  # noqa: E402

TOGGLE_WORK = "Cleaning"


async def forbid_probe(s: L.Session, p: WP.Probe) -> dict[str, Any]:
    things = (await s.get("/api/v1/map/things", {"map_id": 0}))["data"] or []
    chunks = [t for t in things if isinstance(t, dict) and str(t.get("def_name", "")).startswith("Chunk")
              and t.get("is_forbidden") is False]
    if not chunks:
        return {"probe": "forbid", "classification": "SKIPPED", "reason": "no unforbidden Chunk* thing"}
    pick = chunks[0]
    tid = int(pick["thing_id"])

    async def read() -> tuple[Any, bool]:
        r = await s.get("/api/v1/map/things", {"map_id": 0})
        for t in r["data"] or []:
            if isinstance(t, dict) and t.get("thing_id") == tid:
                return t.get("is_forbidden"), True
        return "THING_NOT_FOUND", r["ok"]

    change = await p.step("forbid_change", kind="set_forbidden",
                          args={"body": {"thing_ids": [tid], "map_id": 0, "forbidden": True}}, read=read,
                          want=lambda v: v is True)
    restore = await p.step("forbid_restore", kind="set_forbidden",
                           args={"body": {"thing_ids": [tid], "map_id": 0, "forbidden": False}}, read=read,
                           want=lambda v: v is False)
    return {"probe": "forbid", "thing": {k: pick.get(k) for k in ("thing_id", "def_name", "categories", "position",
                                                                   "stack_count", "is_forbidden")},
            "readback_route": "GET /api/v1/map/things?map_id=0 -> [thing_id].is_forbidden",
            "change": change, "restore": restore, "classification": change["classification"],
            "restore_verified": restore["classification"] == "VERIFIED_EFFECT"}


async def toggle_probe(s: L.Session, p: WP.Probe, pawn_id: int) -> dict[str, Any]:
    async def read() -> tuple[Any, bool]:
        dd = await WP.detailed(s, pawn_id)
        for r in ((dd or {}).get("colonist_work_info") or {}).get("work_priorities") or []:
            if isinstance(r, dict) and r.get("work_type") == TOGGLE_WORK:
                return int(r["priority"]), True
        return None, False

    original, ok = await read()
    if not ok or not original:
        return {"probe": "work_type_toggle", "classification": "SKIPPED", "reason": f"{TOGGLE_WORK}={original}"}
    change = await p.step("work_toggle_off", kind="set_work_priority",
                          args={"body": {"id": pawn_id, "work": TOGGLE_WORK, "priority": 0}}, read=read,
                          want=lambda v: v == 0, target_pawn_ids=[pawn_id])
    restore = await p.step("work_toggle_restore", kind="set_work_priority",
                           args={"body": {"id": pawn_id, "work": TOGGLE_WORK, "priority": original}}, read=read,
                           want=lambda v: v == original, target_pawn_ids=[pawn_id])
    return {"probe": "work_type_toggle", "pawn_id": pawn_id, "work_type": TOGGLE_WORK, "original": original,
            "target": 0,
            "readback_route": "GET /api/v1/colonist/detailed?id -> colonist_work_info.work_priorities[work_type].priority",
            "change": change, "restore": restore, "classification": change["classification"],
            "restore_verified": restore["classification"] == "VERIFIED_EFFECT"}


async def main(ns: argparse.Namespace) -> int:
    first = json.loads((C.STAMP / "work" / f"WRITE_PROBE_{ns.save}.json").read_text(encoding="utf-8"))
    s = L.Session(f"writeprobe-followup-{C.STAMP.name}-{ns.save}")
    p = WP.Probe(s)
    out: dict[str, Any] = {"save": ns.save, "started_utc": C.utc(), "source": WP.SOURCE,
                           "desk_at_start": WP.desk_state(), "probes": {}}
    try:
        L.log("write_probe_followup_start", save=ns.save)
        out["probes"]["forbid"] = await forbid_probe(s, p)
        out["probes"]["work_type_toggle"] = await toggle_probe(s, p, int(first["pawn_id"]))
        out["after_snapshot"] = L.summarize(await s.snapshot(f"{ns.save}_write_followup_99_after"))
    finally:
        out["mutations_sent_by_this_script"] = s.mutations
        out["finished_utc"] = C.utc()
        C.write_json(C.STAMP / "work" / f"WRITE_PROBE_FOLLOWUP_{ns.save}.json", out)
        await s.close()
    print(json.dumps({k: {kk: v.get(kk) for kk in ("classification", "restore_verified")}
                      for k, v in out["probes"].items()}))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", required=True)
    raise SystemExit(asyncio.run(main(ap.parse_args())))
