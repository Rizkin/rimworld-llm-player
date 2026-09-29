"""FOOD-THAW-02 OQ-1 live probe: no sliver growing zone with food_thaw_02_enabled ON.

Every write goes through rimplayer.executor.ActionExecutor (allowlisted growing_zone_create only). The
rectangles come from the controller's own paths: MapAnalyst candidates -> planner.capability_router
._expand_crops (the real Commander emitter), plus the exact farm_A wire body the controller emitted in
artifacts/food_thaw_02/20260929_150226 (the rectangle that produced the 22-cell sliver). No invented
coordinates. Reads: GET /api/v1/map/zones only.

Steps
  A  analyse + expand_crops (flag ON): record every farm candidate; execute whatever the router emits.
  B  the recorded sliver rectangle under a new key: must be refused locally (no POST).
  C  /map/zones readback: no new zone below the minimum; every new zone has >= the minimum free cells.

Usage: sliver_probe.py --out OUT_JSON [--run-id ID]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "scripts" / "night_run"))
import common as C  # noqa: E402

sys.path.insert(0, str(REPO / "src"))

SOURCE = "sliver_zone_fix_live"
RECORDED_PROBE = REPO / "artifacts" / "food_thaw_02" / "20260929_150226" / "zone_probe.json"


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.food_thaw import (
        GROWING_ZONE_MIN_FREE_CELLS,
        GROWING_ZONE_REFUSAL,
        ZONE_FOOTPRINTS,
        food_thaw_02_enabled,
        growing_rect_admissible,
        min_free_cells,
        rect_area,
        rect_from_points,
        set_food_thaw_02_enabled,
        zone_occupancy,
    )
    from rimplayer.intents import ActionIntent, intent
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority
    from rimplayer.map_analyst import MapAnalyst
    from rimplayer.observer import Observer
    from rimplayer.planner import capability_router
    from rimplayer.planner.state import SemanticProposal
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    rec: dict[str, Any] = {"schema": "SLIVER_ZONE_FIX_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "focus_calls": 0, "mutations_sent": [], "steps": {}}
    if not os.environ.get("RIMPLAYER_DB"):
        rec["blocker"] = "RIMPLAYER_DB not set"
        C.write_json(out_path, rec)
        return 2
    settings = get_settings()
    set_food_thaw_02_enabled(settings.food_thaw_02_enabled)
    rec["food_thaw_02_enabled"] = food_thaw_02_enabled()
    if not rec["food_thaw_02_enabled"]:
        rec["blocker"] = "FOOD_THAW_02_ENABLED not true in the probe environment"
        C.write_json(out_path, rec)
        return 2

    class CountingTransport(Transport):
        async def request(self, method: str, route: str, **kwargs: Any) -> Any:
            if method.upper() != "GET":
                rec["mutations_sent"].append({"method": method, "route": route, "body": kwargs.get("json_body")})
            return await super().request(method, route, **kwargs)

    transport = CountingTransport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    verifier = Verifier()
    ZONE_FOOTPRINTS.clear()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await observer.poll_construction(lifecycle=True)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), verifier, observe)
    executor.context.run_id = ns.run_id
    executor.context.pause_allowed = True

    async def zones() -> dict[str, Any]:
        res = await transport.request("GET", "/api/v1/map/zones", query={"map_id": 0}, timeout=10.0,
                                      max_read_retries=0, lifecycle=True, quiet_network=True)
        data = res.envelope.data if (res.ok and res.envelope) else None
        rows = data.get("zones") if isinstance(data, dict) else None
        return {"ok": bool(res.ok) and isinstance(rows, list),
                "rows": [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []}

    async def run(item: ActionIntent) -> dict[str, Any]:
        sent_before = len(rec["mutations_sent"])
        result = await executor.execute(item)
        outcome = executor.last_outcome
        return {"intent_id": item.intent_id, "idempotency_key": item.idempotency_key, "args": item.args,
                "result": result.value, "outcome_class": outcome.value if outcome is not None else None,
                "category": executor.last_category, "api_error": executor.last_api_error,
                "response_data": executor.last_response_data,
                "post_sent": len(rec["mutations_sent"]) > sent_before}

    def rect_of(cells: list[dict[str, Any]]) -> list[int] | None:
        if not cells:
            return None
        xs = [int(c["x"]) for c in cells]
        zs = [int(c["z"]) for c in cells]
        return [min(xs), min(zs), max(xs), max(zs)]

    try:
        await observer.poll_strategic(force=True, lifecycle=True)
        await cache.ensure(observer.state.map_id, observer.state.starting_tile)
        state = await observe()
        before = await zones()
        rec["zones_before"] = before
        state.zones = [dict(z) for z in before["rows"]] if before["ok"] else state.zones
        occupancy = zone_occupancy(state)
        rec["occupancy_before"] = {"known_footprints": occupancy[0], "unplaced_cells": occupancy[1]}
        MapAnalyst().analyze(state, cache)
        farms = []
        for c in state.candidates:
            if not c.name.startswith("farm"):
                continue
            rect = rect_of(c.cells or [])
            admissible = None
            if rect is not None:
                ok, free, need = growing_rect_admissible((rect[0], rect[1], rect[2], rect[3]), occupancy)
                admissible = {"ok": ok, "free_lower_bound": free, "required": need}
            farms.append({"name": c.name, "valid": c.valid, "cells": len(c.cells or []), "rect": rect,
                          "reasons": c.reasons, "admissible": admissible})
        rec["farm_candidates"] = farms

        routed = capability_router.route_semantic_proposal(
            SemanticProposal(tool="expand_crops", args={"crop_bias": "rice"}), state, SOURCE)
        gz = next((i for i in routed if i.kind == "growing_zone_create"), None)
        step_a: dict[str, Any] = {"router_growing_intent": gz is not None}
        if gz is not None:
            step_a["wire_body"] = gz.args["body"]
            step_a.update(await run(gz))
        rec["steps"]["A_expand_crops"] = step_a

        recorded = json.loads(RECORDED_PROBE.read_text(encoding="utf-8"))
        sliver_body = dict(recorded["wire_body"])
        sliver = intent(source=SOURCE, priority=Priority.P8_STRATEGIC, kind="growing_zone_create",
                        semantic="growing_zone_create", args={"body": sliver_body},
                        created_game_tick=state.game_tick, action_class=ActionClass.DESIGNATION,
                        idempotency_key="sliver-fix:recorded-farm_A")
        executor.arbiter = IntentArbiter()
        rec["steps"]["B_recorded_sliver_rect"] = await run(sliver)

        after = await zones()
        rec["zones_after"] = after
        before_ids = {z.get("id") for z in before["rows"]}
        new_zones = [z for z in after["rows"] if z.get("id") not in before_ids]
        rec["new_zones"] = new_zones
        created_rect = rect_from_points((step_a.get("wire_body") or {}).get("point_a"),
                                        (step_a.get("wire_body") or {}).get("point_b"))
        created_need = min_free_cells(rect_area(created_rect)) if created_rect else None
        b = rec["steps"]["B_recorded_sliver_rect"]
        valid_farms = [f for f in farms if f["valid"]]
        rec["checks"] = {
            "flag_on": rec["food_thaw_02_enabled"],
            "zones_read_ok": before["ok"] and after["ok"],
            "valid_farm_candidates_admissible": all((f["admissible"] or {}).get("ok") for f in valid_farms),
            "recorded_farm_A_not_valid": not any(f["valid"] and f["rect"] == [125, 122, 132, 129] for f in farms),
            "B_refused_locally": b["result"] == "REJECTED" and b["category"] == GROWING_ZONE_REFUSAL,
            "B_no_post": not b["post_sent"],
            "no_sliver_zone": all(int(z.get("cells_count") or 0) >= GROWING_ZONE_MIN_FREE_CELLS for z in new_zones),
            "new_zone_meets_rect_minimum": all(
                created_need is not None and int(z.get("cells_count") or 0) >= created_need for z in new_zones),
            "new_zones_only_from_router": len(new_zones) <= (1 if step_a.get("post_sent") else 0),
        }
        rec["result"] = "SEQUENCE_DONE"
    except Exception as exc:  # noqa: BLE001
        rec["result"] = "HARNESS_ERROR"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        rec["finished_utc"] = C.utc()
        C.write_json(out_path, rec)
        try:
            await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
        ledger.close()
    print(json.dumps({"result": rec.get("result"), "checks": rec.get("checks")}, default=str), flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-id", default="sliver-zone-fix")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
