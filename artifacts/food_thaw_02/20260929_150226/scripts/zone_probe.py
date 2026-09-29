"""FOOD-THAW-02 LP-01/LP-02 live probe: growing_zone_create with food_thaw_02_enabled ON, then readback.

Every write goes through rimplayer.executor.ActionExecutor with the allowlisted growing_zone_create
semantic only. The rectangle comes from the controller's own path: MapAnalyst candidates ->
planner.capability_router._expand_crops (the real Commander emitter), never an invented coordinate.
Reads: GET /api/v1/map/zones, /api/v1/map/zone/growing, /api/v1/map/work-tables, /api/v1/map/farm/summary.

Steps
  A  expand_crops intent (flag ON): POST, record the raw response shape, verifier identity, readback.
  B  same idempotency key again: must be ALREADY_SATISFIED by identity with no POST.
  C  new key, same rectangle: RIMAPI must refuse ("No free cells") -> REJECTED, visible.
  D  flag-OFF precheck of a new-key intent on the live zones (HEAD bug demo, classification only, no POST).

Usage: zone_probe.py --out OUT_JSON [--run-id ID]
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

SOURCE = "food_thaw_02_live"


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.food_thaw import food_thaw_02_enabled, growing_zone_ids, set_food_thaw_02_enabled
    from rimplayer.intents import ActionIntent
    from rimplayer.ledger import Ledger
    from rimplayer.map_analyst import MapAnalyst
    from rimplayer.observer import Observer
    from rimplayer.planner import capability_router
    from rimplayer.planner.state import SemanticProposal
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    rec: dict[str, Any] = {"schema": "FOOD_THAW_02_ZONE_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "focus_calls": 0, "posts_sent": 0, "steps": {}}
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
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    verifier = Verifier()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await observer.poll_construction(lifecycle=True)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), verifier, observe)
    executor.context.run_id = ns.run_id
    executor.context.pause_allowed = True

    async def get(route: str, query: dict[str, Any] | None = None) -> dict[str, Any]:
        res = await transport.request("GET", route, query=query or None, timeout=10.0, max_read_retries=0,
                                      lifecycle=True, quiet_network=True)
        data = res.envelope.data if (res.ok and res.envelope) else None
        return {"route": route, "query": query or {}, "ok": bool(res.ok),
                "error": None if res.ok else (res.raw_text or "")[:300], "data": data}

    async def zones() -> list[dict[str, Any]]:
        z = await get("/api/v1/map/zones", {"map_id": 0})
        data = z["data"] if isinstance(z["data"], dict) else {}
        return [r for r in (data.get("zones") or []) if isinstance(r, dict)]

    async def run(item: ActionIntent) -> dict[str, Any]:
        executor.last_outcome = None
        calls_before = rec["posts_sent"]
        result = await executor.execute(item)
        sent = executor.last_response_data is not None or executor.last_api_error is not None
        if sent:
            rec["posts_sent"] = calls_before + 1
        outcome = executor.last_outcome
        return {"intent_id": item.intent_id, "idempotency_key": item.idempotency_key, "args": item.args,
                "result": result.value, "outcome_class": outcome.value if outcome is not None else None,
                "api_error": executor.last_api_error, "response_data": executor.last_response_data,
                "post_sent": sent, "verifier_identity": verifier._identity_by_intent.get(item.intent_id)}

    try:
        # No pause: DESIGNATION writes are refused into an unowned pause (executor._paused_unknown_blocks).
        await observer.poll_strategic(force=True, lifecycle=True)
        await cache.ensure(observer.state.map_id, observer.state.starting_tile)
        state = await observe()
        MapAnalyst().analyze(state, cache)
        rec["zones_before"] = await zones()
        wt = await get("/api/v1/map/work-tables", {"map_id": 0})
        rec["work_tables"] = {"ok": wt["ok"], "error": wt["error"],
                              "rows": wt["data"][:10] if isinstance(wt["data"], list) else wt["data"]}
        rec["farm_candidates"] = [{"name": c.name, "valid": c.valid, "cells": len(c.cells or [])}
                                  for c in state.candidates if c.name.startswith("farm")]
        routed = capability_router.route_semantic_proposal(
            SemanticProposal(tool="expand_crops", args={"crop_bias": "rice"}), state, SOURCE)
        gz = next((i for i in routed if i.kind == "growing_zone_create"), None)
        if gz is None:
            rec["result"] = "NO_FARM_CANDIDATE"
            return 0
        rec["wire_body"] = gz.args["body"]

        step_a = await run(gz)
        after_zones = await zones()
        step_a["zones_after"] = after_zones
        zone_id = step_a["verifier_identity"]
        if isinstance(zone_id, int):
            step_a["zone_growing_read"] = await get("/api/v1/map/zone/growing", {"map_id": 0, "zone_id": zone_id})
        step_a["new_growing_ids"] = sorted(
            set(growing_zone_ids(ColonyState(zones=after_zones)))
            - set(growing_zone_ids(ColonyState(zones=rec["zones_before"])))
        )
        farm = await get("/api/v1/map/farm/summary", {"map_id": 0})
        step_a["farm_summary"] = farm["data"] if farm["ok"] else farm["error"]
        rec["steps"]["A_create"] = step_a

        # Fresh arbiter so its idempotency-key dedupe does not mask the verifier's identity precheck.
        executor.arbiter = IntentArbiter()
        again = gz.model_copy(update={"intent_id": f"{gz.intent_id}-again"})
        rec["steps"]["B_same_key"] = await run(again)

        other_key = gz.model_copy(update={"intent_id": f"{gz.intent_id}-newkey",
                                          "idempotency_key": f"{gz.idempotency_key}:overlap"})
        rec["steps"]["C_overlap_new_key"] = await run(other_key)
        rec["zones_final"] = await zones()

        set_food_thaw_02_enabled(False)
        live = ColonyState(zones=rec["zones_final"])
        probe_intent = gz.model_copy(update={"intent_id": f"{gz.intent_id}-off",
                                             "idempotency_key": "food_thaw_02:off-demo"})
        rec["steps"]["D_flag_off_precheck"] = {
            "classification": Verifier().classify_acceptance(probe_intent, live, live).value,
            "note": "HEAD behaviour: any Zone_Growing satisfies a new-key request (no POST sent)",
        }
        set_food_thaw_02_enabled(True)
        a, b, c = rec["steps"]["A_create"], rec["steps"]["B_same_key"], rec["steps"]["C_overlap_new_key"]
        rec["checks"] = {
            "A_post_sent": a["post_sent"],
            "A_response_is_growing_zone_dto": isinstance(a["response_data"], dict)
            and isinstance((a["response_data"] or {}).get("zone"), dict),
            "A_identity_from_response": isinstance(a["verifier_identity"], int),
            "A_identity_in_readback": a["verifier_identity"] in growing_zone_ids(ColonyState(zones=a["zones_after"])),
            "A_success_verified": a["result"] == "SUCCESS" and a["outcome_class"] == "VERIFIED_EFFECT",
            "A_name_not_sent": "name" not in (rec["wire_body"] or {}),
            "B_already_satisfied_no_post": b["result"] == "ALREADY_SATISFIED" and not b["post_sent"],
            "C_overlap_rejected_visible": c["result"] == "REJECTED" and bool(c["api_error"]),
            "D_head_bug_reproduced": rec["steps"]["D_flag_off_precheck"]["classification"] == "ALREADY_SATISFIED",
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
    ap.add_argument("--run-id", default="food-thaw-02-zone")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
