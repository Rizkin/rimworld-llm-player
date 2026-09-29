"""ADR-V2_1-HIERARCHY-THAW-05 live check: real Needle 3 chooses (or not) the meal-bill tool.

Per cycle, the controller's own planning pipeline runs on a fresh live read:
  observer poll -> planner.router.build_observation -> planner.router.run_route (AiMode.NEEDLE, real
  CactusNeedleRuntime, cloud disabled) -> validators -> capability_router.
The probe never tells Needle what to pick: system prompt, catalogue and context are exactly what the flag-ON
controller builds (no extra prompt text). When Needle proposes increase_meal_production and it validates,
the router's bill_add intent is executed through rimplayer.executor.ActionExecutor (the Cooking labour
intents it also returns are recorded, not sent). Proposals for other tools are recorded, never executed.

Steps after a meal proposal:
  A  bill_add through ActionExecutor, fresh GET /buildings/bills?building_id readback by load_id.
  B  same idempotency key, fresh arbiter: ALREADY_SATISFIED, no POST.
  C  one more planning read: retrieval strips the tool (meal_bill_present), validator rejects it.
If Needle never proposes it within the cycle budget: NOT_EXERCISED_MODEL_DID_NOT_CHOOSE.

Usage: needle_meal_probe.py --out OUT_JSON [--run-id ID] [--cycles N] [--gap-s S] [--budget-s S]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "scripts" / "night_run"))
import common as C  # noqa: E402

sys.path.insert(0, str(REPO / "src"))

SOURCE = "planner:needle"
MEAL = "increase_meal_production"


class _NoCloud:
    async def decide(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("cloud must not be called (AI_MODE=needle, CLOUD_ENABLED=false)")


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import AiMode, get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.food_thaw import (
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
    from rimplayer.planner.needle import NeedlePlanner, load_needle_runtime
    from rimplayer.planner.router import build_observation, proposals_to_intents, run_route
    from rimplayer.planner.semantic_registry import (
        meal_bill_tool_exposed,
        set_needle_meal_bill_enabled,
    )
    from rimplayer.planner.state import PlannerDecision
    from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
    from rimplayer.planner.validators import validate_decision
    from rimplayer.state import ColonyState
    from rimplayer.strategy.needle_runtime import runtime_status_label
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    t0 = time.monotonic()
    rec: dict[str, Any] = {"schema": "NEEDLE_MEAL_UNHIDE_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "posts_sent": 0, "cycles": [], "steps": {}}
    if not os.environ.get("RIMPLAYER_DB"):
        rec["blocker"] = "RIMPLAYER_DB not set"
        C.write_json(out_path, rec)
        return 2
    settings = get_settings()
    # Same process switches cli._runtime applies for every controller command.
    set_food_thaw_02_enabled(settings.food_thaw_02_enabled)
    set_needle_meal_bill_enabled(settings.needle_meal_bill_enabled)
    rec["flags"] = {"food_thaw_02_enabled": food_thaw_02_enabled(),
                    "needle_meal_bill_enabled": settings.needle_meal_bill_enabled,
                    "meal_bill_tool_exposed": meal_bill_tool_exposed(),
                    "ai_mode": str(settings.ai_mode), "needle_enabled": settings.needle_enabled,
                    "cloud_enabled": settings.cloud_enabled}
    if not meal_bill_tool_exposed() or settings.ai_mode != AiMode.NEEDLE or settings.cloud_enabled:
        rec["blocker"] = "flags not as required (meal tool exposed, AI_MODE=needle, CLOUD_ENABLED=false)"
        C.write_json(out_path, rec)
        return 2

    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)
    verifier = Verifier()

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        return observer.state

    async def readback(item: ActionIntent) -> ColonyState | None:
        return await observer.refresh_readback(item.semantic, query=item.args.get("query"), lifecycle=True)

    executor = ActionExecutor(transport, ledger, IntentArbiter(), verifier, observe, readback=readback)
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
        return {"intent_id": item.intent_id, "idempotency_key": item.idempotency_key, "source": item.source,
                "priority": int(item.priority), "args": item.args, "result": result.value,
                "outcome_class": outcome.value if outcome is not None else None,
                "api_error": executor.last_api_error, "response_data": executor.last_response_data,
                "post_sent": sent, "verifier_identity": verifier._identity_by_intent.get(item.intent_id)}

    async def fresh_state() -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await observer.poll_strategic(force=True, lifecycle=True)
        return observer.state.model_copy(deep=True)

    try:
        runtime = load_needle_runtime(settings, ledger=ledger, run_id=ns.run_id)
        meta = runtime.runtime_metadata() if runtime is not None and hasattr(runtime, "runtime_metadata") else {}
        rec["needle_runtime"] = meta
        rec["runtime_status"] = runtime_status_label(runtime) if runtime is not None else "UNAVAILABLE"
        planner = NeedlePlanner(runtime, generation=settings.needle_generation,
                                context_max_chars=settings.needle_context_max_chars,
                                context_target_chars=settings.needle_context_target_chars,
                                ledger=ledger, run_id=ns.run_id)
        chosen: Any = None
        snapshot: ColonyState | None = None
        for index in range(ns.cycles):
            if time.monotonic() - t0 > ns.budget_s:
                rec["cycles_stopped"] = "budget"
                break
            snapshot = await fresh_state()
            raw = snapshot.raw_strategic if isinstance(snapshot.raw_strategic, dict) else {}
            obs = build_observation(snapshot, [], [])
            decision, route, needle_decision = await run_route(obs, snapshot, settings, planner, _NoCloud())  # type: ignore[arg-type]
            issues = validate_decision(PlannerDecision(proposals=list(decision.proposals)), snapshot,
                                       candidate_tools=list(decision.raw.get("retrieved_tools") or []))
            nd_raw = (needle_decision.raw if needle_decision is not None else {}) or {}
            names = list(nd_raw.get("retrieved_tools") or [])
            cycle = {
                "cycle": index, "utc": C.utc(), "game_tick": snapshot.game_tick,
                "food_days": snapshot.derived.food_days, "population": snapshot.derived.living_colonists,
                "work_tables": raw.get(WORK_TABLES_ROUTE), "selected_table_id": select_meal_bill_table(snapshot),
                "meal_bill_present": meal_bill_present(snapshot), "route": route,
                "retrieval_domain": nd_raw.get("retrieval_domain"), "retrieved_tools": names,
                "retrieval_stripped": nd_raw.get("retrieval_stripped"), "meal_tool_presented": MEAL in names,
                "runtime_status": nd_raw.get("runtime_status"), "latency_ms": nd_raw.get("latency_ms"),
                "needle_payload": nd_raw.get("payload"),
                "proposals": [p.model_dump(mode="json") for p in decision.proposals],
                "validation_issues": issues, "escalation_reason": decision.escalation_reason,
            }
            rec["cycles"].append(cycle)
            C.write_json(out_path, rec)
            meal = next((p for p in decision.proposals if p.tool == MEAL), None)
            if meal is not None and not [i for i in issues if MEAL in i or i.startswith("meal_bill")]:
                chosen = meal
                break
            await asyncio.sleep(ns.gap_s)

        rec["needle_chose_meal_tool"] = chosen is not None
        if chosen is None or snapshot is None:
            rec["result"] = "NOT_EXERCISED_MODEL_DID_NOT_CHOOSE"
            return 0

        intents = proposals_to_intents([chosen], snapshot, SOURCE)
        rec["routed_intents"] = [{"kind": i.kind, "args": i.args, "idempotency_key": i.idempotency_key,
                                  "source": i.source, "sent": i.kind == "bill_add"} for i in intents]
        bill = next((i for i in intents if i.kind == "bill_add"), None)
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
        rec["steps"]["A_needle_bill_add"] = step_a

        executor.arbiter = IntentArbiter()
        again = bill.model_copy(update={"intent_id": f"{bill.intent_id}-again"})
        rec["steps"]["B_same_key"] = await run(again)

        fresh = await fresh_state()
        obs = build_observation(fresh, [], [])
        retrieval = retrieve_semantic_tools(obs, colony=fresh)
        rec["steps"]["C_after_bill"] = {
            "meal_bill_present": meal_bill_present(fresh),
            "retrieval_domain": retrieval.domain,
            "meal_tool_in_candidates": MEAL in retrieval.names,
            "meal_tool_stripped": [s for s in retrieval.stripped if s.startswith(MEAL)],
            "validator_issues": validate_decision(PlannerDecision(proposals=[chosen]), fresh),
            "router_intents": [i.kind for i in proposals_to_intents([chosen], fresh, SOURCE)],
        }
        a, b, c = rec["steps"]["A_needle_bill_add"], rec["steps"]["B_same_key"], rec["steps"]["C_after_bill"]
        rec["checks"] = {
            "runtime_real_16l": rec["runtime_status"] == "REAL_LOCAL_AI_16L",
            "catalogue_sha256": (rec.get("needle_runtime") or {}).get("catalogue_sha256"),
            "needle_proposed_meal_tool": True,
            "model_args_empty": chosen.args == {},
            "controller_selected_table": table_id == select_meal_bill_table(snapshot),
            "wire_recipe_cookmealsimple": (bill.args.get("body") or {}).get("recipe_def_name") == "CookMealSimple",
            "A_post_sent": a["post_sent"],
            "A_success_verified": a["result"] == "SUCCESS" and a["outcome_class"] == "VERIFIED_EFFECT",
            "A_load_id_in_readback": a["load_id_in_readback"],
            "B_already_satisfied_no_post": b["result"] == "ALREADY_SATISFIED" and not b["post_sent"],
            "C_tool_withdrawn": c["meal_bill_present"] is True and not c["meal_tool_in_candidates"]
            and c["router_intents"] == [],
        }
        rec["result"] = "SEQUENCE_DONE"
    except Exception as exc:  # noqa: BLE001
        rec["result"] = "HARNESS_ERROR"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        rec["finished_utc"] = C.utc()
        rec["elapsed_s"] = round(time.monotonic() - t0, 1)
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
    ap.add_argument("--run-id", default="needle-meal-unhide")
    ap.add_argument("--cycles", type=int, default=8)
    ap.add_argument("--gap-s", type=float, default=10.0)
    ap.add_argument("--budget-s", type=float, default=170.0)
    raise SystemExit(asyncio.run(main(ap.parse_args())))
