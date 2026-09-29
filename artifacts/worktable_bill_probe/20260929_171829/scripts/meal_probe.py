"""FOOD-THAW-02 meal-bill path, live, with food_thaw_02_enabled ON (commit c3d4fd8).

The bill_add intent comes from the controller's own emitter, planner.capability_router._increase_meal_production
(which calls _meal_bill_intents -> food_thaw.select_meal_bill_table on the controller's strategic read). The
Needle meal-bill tools stay HIDDEN: route_semantic_proposal("increase_meal_production") must still return [].
Only the bill_add intent is executed, through rimplayer.executor.ActionExecutor; the Cooking labour intents
the emitter also returns are recorded, not sent. No RIMAPI mutation endpoint is called outside the executor.

Steps
  A  controller bill_add (building_id from the selector, recipe CookMealSimple): POST, response shape,
     verifier identity (load_id), readback GET /api/v1/buildings/bills?building_id.
  B  same idempotency key again, fresh arbiter: ALREADY_SATISFIED by per-building identity, no POST.
  C  fresh strategic read: the emitter no longer proposes a meal bill (meal_bill_present True).
  D  local authorization with the flag ON refuses a non-CookMealSimple recipe (no transport involved).

Usage: meal_probe.py --out OUT_JSON [--run-id ID]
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

SOURCE = "food_thaw_02_meal_live"


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.authorization import AuthorizationError, authorize
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.food_thaw import (
        MEAL_BILL_RECIPE,
        WORK_TABLES_ROUTE,
        bill_load_id,
        food_thaw_02_enabled,
        meal_bill_present,
        select_meal_bill_table,
        set_food_thaw_02_enabled,
    )
    from rimplayer.intents import ActionIntent
    from rimplayer.ledger import Ledger
    from rimplayer.observer import Observer
    from rimplayer.planner import capability_router
    from rimplayer.planner.semantic_registry import get_tool
    from rimplayer.planner.state import SemanticProposal
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    rec: dict[str, Any] = {"schema": "FOOD_THAW_02_MEAL_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "posts_sent": 0, "steps": {}}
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
    observer = Observer(transport, WorldCache(transport), settings)
    verifier = Verifier()

    async def refresh_bills() -> None:
        """Same reads and building_id tagging as Observer.poll_strategic, without the other strategic routes."""
        tables = await transport.request("GET", WORK_TABLES_ROUTE, query={"map_id": 0}, lifecycle=True)
        data = tables.envelope.data if tables.envelope else None
        if not isinstance(data, list):
            return
        rows: list[dict[str, Any]] = []
        for table in data:
            building_id = table.get("id") if isinstance(table, dict) else None
            if building_id is None:
                continue
            billed = await transport.request("GET", "/api/v1/buildings/bills", query={"building_id": building_id},
                                             lifecycle=True)
            listed = billed.envelope.data if billed.envelope else None
            if isinstance(listed, list):
                rows.extend({**b, "building_id": building_id} for b in listed if isinstance(b, dict))
        observer.state.bills = rows
        raw = dict(observer.state.raw_strategic or {})
        raw[WORK_TABLES_ROUTE] = data
        observer.state.raw_strategic = raw

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await refresh_bills()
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

    async def run(item: ActionIntent) -> dict[str, Any]:
        executor.last_outcome = None
        executor.last_response_data = None
        executor.last_api_error = None
        result = await executor.execute(item)
        sent = executor.last_response_data is not None or executor.last_api_error is not None
        if sent:
            rec["posts_sent"] += 1
        outcome = executor.last_outcome
        return {"intent_id": item.intent_id, "idempotency_key": item.idempotency_key, "args": item.args,
                "result": result.value, "outcome_class": outcome.value if outcome is not None else None,
                "api_error": executor.last_api_error, "response_data": executor.last_response_data,
                "post_sent": sent, "verifier_identity": verifier._identity_by_intent.get(item.intent_id)}

    try:
        await observer.poll_strategic(force=True, lifecycle=True)
        state = observer.state
        raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
        rec["work_tables_read"] = raw.get(WORK_TABLES_ROUTE)
        rec["bills_before"] = list(state.bills)
        rec["selected_table_id"] = select_meal_bill_table(state)
        rec["meal_bill_present_before"] = meal_bill_present(state)
        spec = get_tool("increase_meal_production")
        rec["needle_tool_hidden"] = {
            "spec_routed": None if spec is None else spec.routed,
            "route_semantic_proposal_returned": [
                i.kind for i in capability_router.route_semantic_proposal(
                    SemanticProposal(tool="increase_meal_production", args={}), state, SOURCE)],
        }
        emitted = capability_router._increase_meal_production(state, SOURCE)
        rec["controller_emitted"] = [{"kind": i.kind, "args": i.args, "idempotency_key": i.idempotency_key,
                                      "sent": i.kind == "bill_add"} for i in emitted]
        bill = next((i for i in emitted if i.kind == "bill_add"), None)
        if bill is None:
            rec["result"] = "NO_MEAL_BILL_INTENT"
            return 0
        table_id = int(bill.args["query"]["building_id"])

        step_a = await run(bill)
        after = await get("/api/v1/buildings/bills", {"building_id": table_id})
        rows = [r for r in after["data"] if isinstance(r, dict)] if isinstance(after["data"], list) else []
        load_id = bill_load_id(step_a["response_data"])
        step_a["bills_readback"] = {"ok": after["ok"], "error": after["error"], "rows": rows}
        step_a["response_load_id"] = load_id
        step_a["load_id_in_readback"] = load_id is not None and any(r.get("load_id") == load_id for r in rows)
        if load_id is not None:
            step_a["single_bill_read"] = await get("/api/v1/buildings/bill",
                                                   {"building_id": table_id, "bill_id": load_id})
        rec["steps"]["A_controller_bill_add"] = step_a

        executor.arbiter = IntentArbiter()
        again = bill.model_copy(update={"intent_id": f"{bill.intent_id}-again"})
        rec["steps"]["B_same_key"] = await run(again)

        await observer.poll_strategic(force=True, lifecycle=True)
        fresh = observer.state
        rec["steps"]["C_emitter_after_bill"] = {
            "meal_bill_present": meal_bill_present(fresh),
            "meal_bill_intents": [i.args for i in capability_router._meal_bill_intents(fresh, SOURCE)],
            "bills_tagged": [b for b in fresh.bills if b.get("building_id") == table_id],
        }

        try:
            authorize("POST", "/api/v1/buildings/bills/add", semantic="bill_add",
                      body={"recipe_def_name": "CookMealFine", "repeat_mode": "Forever"},
                      query={"building_id": table_id}, source=SOURCE)
            rec["steps"]["D_local_refusal"] = {"refused": False}
        except AuthorizationError as exc:
            rec["steps"]["D_local_refusal"] = {"refused": True, "error": str(exc)[:300]}

        a, b = rec["steps"]["A_controller_bill_add"], rec["steps"]["B_same_key"]
        c, d = rec["steps"]["C_emitter_after_bill"], rec["steps"]["D_local_refusal"]
        rec["checks"] = {
            "needle_tool_still_hidden": rec["needle_tool_hidden"]["route_semantic_proposal_returned"] == [],
            "selector_picked_table": rec["selected_table_id"] == table_id,
            "wire_recipe_cookmealsimple": (bill.args.get("body") or {}).get("recipe_def_name") == MEAL_BILL_RECIPE,
            "A_post_sent": a["post_sent"],
            "A_identity_from_response": isinstance(a["verifier_identity"], int)
            and a["verifier_identity"] == a["response_load_id"],
            "A_load_id_in_readback": a["load_id_in_readback"],
            "A_success_verified": a["result"] == "SUCCESS" and a["outcome_class"] == "VERIFIED_EFFECT",
            "B_already_satisfied_no_post": b["result"] == "ALREADY_SATISFIED" and not b["post_sent"],
            "C_no_duplicate_emit": c["meal_bill_present"] is True and c["meal_bill_intents"] == [],
            "D_non_meal_recipe_refused_locally": d["refused"] is True,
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
    ap.add_argument("--run-id", default="food-thaw-02-meal")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
