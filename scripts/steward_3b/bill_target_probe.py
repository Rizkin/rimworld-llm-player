"""STEWARD-BILLS-02 live mechanism harness, run concurrently with a flag-ON controller.

On the pinned build no controller path creates the Forever meal bill in the default configuration (Day-0 matches
the stove on ``def_name`` while live ``/map/buildings`` rows carry ``def``; the FOOD-THAW-02 Needle path is
flag-gated). This harness therefore stands in for the creator:
  1. add a CookMealSimple ``Forever`` bill on the meal work table (harness write via ActionExecutor);
  2. expect the Steward to propose ``bill_update`` TargetCount/N and the executor to classify it VERIFIED_EFFECT
     from the fresh ``/buildings/bills`` readback; read the bill back independently;
  3. re-target the bill to another count (simulated player edit);
  4. expect STEWARD_MANUAL_TOUCH and no further Steward write for that bill during the observation window;
  5. delete the harness bill (restore).
Writes are allowlisted bill_add / bill_update / bill_delete through ActionExecutor; reads are GET
/api/v1/map/work-tables and /api/v1/buildings/bills. Every wait is bounded.

Usage: bill_target_probe.py --out OUT_JSON --controller-db DB [--run-id ID] [--observe-s S]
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "night_run"))
import common as C  # noqa: E402
from forbid_probe import controller_rows  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

SOURCE = "steward_accept_probe"
RULE = "STEWARD-BILLS-02"
MIN_CONTROLLER_S = 150.0
STEWARD_WAIT_S = 300.0
POLL_S = 5.0
PLAYER_EDIT_DELTA = 3


def rule_rows(db: Path, bill_id: int) -> list[dict[str, Any]]:
    out = []
    for r in controller_rows(db, "SELECT * FROM steward_decisions WHERE rule_id = ? ORDER BY created_at", (RULE,)):
        try:
            target = json.loads(r.get("target_json") or "{}")
        except json.JSONDecodeError:
            continue
        if target.get("bill_id") == bill_id:
            out.append(r)
    return out


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.food_thaw import MEAL_BILL_RECIPE, MEAL_BILL_TABLE_DEFS
    from rimplayer.intents import ActionIntent, intent
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority
    from rimplayer.observer import Observer
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    cdb = Path(ns.controller_db).resolve()
    rec: dict[str, Any] = {"schema": "STEWARD_3B_BILL_TARGET_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "controller_db": str(cdb), "writes": [], "result": "RUNNING"}
    t0 = time.monotonic()

    def save() -> None:
        C.write_json(out_path, rec)

    settings = get_settings()
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        return observer.state

    async def readback(item: ActionIntent) -> ColonyState | None:
        return await observer.refresh_readback(item.semantic, lifecycle=True, query=item.args.get("query"))

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe, readback=readback)
    executor.context.run_id = ns.run_id

    async def get(route: str, query: dict[str, Any]) -> Any:
        res = await transport.request("GET", route, query=query, timeout=10.0, max_read_retries=0, lifecycle=True,
                                      quiet_network=True)
        return res.envelope.data if (res.ok and res.envelope) else None

    async def meal_bills(building_id: int) -> list[dict[str, Any]]:
        rows = await get("/api/v1/buildings/bills", {"building_id": building_id})
        return [r for r in rows if isinstance(r, dict) and r.get("recipe_def_name") == MEAL_BILL_RECIPE] \
            if isinstance(rows, list) else []

    async def execute(kind: str, args: dict[str, Any], tag: str) -> dict[str, Any]:
        state = await observe()
        it = intent(source=SOURCE, priority=Priority.P7_MAINTENANCE, kind=kind, semantic=kind, args=args,
                    created_game_tick=state.game_tick, action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"{ns.run_id}:{tag}:{time.time_ns()}")
        executor.last_outcome = None
        result = await executor.execute(it)
        w = {"utc": C.utc(), "tag": tag, "kind": kind, "args": args, "game_tick": state.game_tick,
             "result": result.value, "outcome_class": executor.last_outcome.value if executor.last_outcome else None,
             "api_error": executor.last_api_error}
        rec["writes"].append(w)
        save()
        return w

    async def wait_for(pred, timeout_s: float) -> Any:  # type: ignore[no-untyped-def]
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            got = await pred()
            if got:
                return got
            await asyncio.sleep(POLL_S)
        return None

    bill_id: int | None = None
    building_id: int | None = None
    try:
        await asyncio.sleep(max(0.0, MIN_CONTROLLER_S - (time.monotonic() - t0)))
        tables = await get("/api/v1/map/work-tables", {"map_id": 0})
        rows = [t for t in tables if isinstance(t, dict) and t.get("thing_def") in MEAL_BILL_TABLE_DEFS] \
            if isinstance(tables, list) else []
        rows.sort(key=lambda t: MEAL_BILL_TABLE_DEFS.index(str(t["thing_def"])))
        rec["meal_tables"] = rows
        if not rows or not isinstance(rows[0].get("id"), int):
            rec["result"] = "NO_MEAL_TABLE"
            return 0
        building_id = int(rows[0]["id"])
        before = await meal_bills(building_id)
        rec["meal_bills_before"] = before
        if before:
            rec["result"] = "PREEXISTING_MEAL_BILL"
            return 0
        add = await execute("bill_add", {"query": {"building_id": building_id},
                                         "body": {"recipe_def_name": MEAL_BILL_RECIPE, "repeat_mode": "Forever"}},
                            "add_forever")
        after = await meal_bills(building_id)
        rec["meal_bills_after_add"] = after
        if not after:
            rec["result"] = "HARNESS_ADD_NOT_OBSERVED"
            return 0
        bill_id = int(after[0]["load_id"])
        rec["bill"] = {"building_id": building_id, "bill_id": bill_id, "add": add}

        async def steward_wrote() -> dict[str, Any] | None:
            hits = [r for r in rule_rows(cdb, bill_id) if r["event"] == "PROPOSED" and r["outcome_class"]]
            return hits[-1] if hits else None

        hit = await wait_for(steward_wrote, STEWARD_WAIT_S)
        rec["steward_decision"] = hit
        read = next((b for b in await meal_bills(building_id) if b.get("load_id") == bill_id), None)
        rec["read_after_steward"] = read
        if hit is None:
            rec["result"] = "STEWARD_DID_NOT_ACT"
            return 0
        desired = json.loads(hit.get("evidence_json") or "{}").get("living_colonists")
        rec["steward_verified"] = bool(
            hit.get("outcome_class") == "VERIFIED_EFFECT" and read is not None
            and read.get("repeat_mode") == "TargetCount" and isinstance(read.get("target_count"), int)
        )
        rec["living_colonists_at_write"] = desired
        proposals_before = len([r for r in rule_rows(cdb, bill_id) if r["event"] == "PROPOSED"])
        edit_target = int((read or {}).get("target_count") or 4) + PLAYER_EDIT_DELTA
        rec["player_edit"] = await execute(
            "bill_update", {"query": {"building_id": building_id, "bill_id": bill_id},
                            "body": {"repeat_mode": "TargetCount", "target_count": edit_target}}, "player_edit")

        async def manual_touch() -> dict[str, Any] | None:
            hits = [r for r in rule_rows(cdb, bill_id) if r["event"] == "STEWARD_MANUAL_TOUCH"]
            return hits[-1] if hits else None

        touch = await wait_for(manual_touch, STEWARD_WAIT_S)
        rec["manual_touch"] = touch
        await asyncio.sleep(ns.observe_s)
        proposals_after = len([r for r in rule_rows(cdb, bill_id) if r["event"] == "PROPOSED"])
        final = next((b for b in await meal_bills(building_id) if b.get("load_id") == bill_id), None)
        rec["read_after_observe"] = final
        rec["steward_proposals"] = {"before_edit": proposals_before, "after_observe": proposals_after}
        rec["respected_player_edit"] = bool(touch is not None and proposals_after == proposals_before
                                            and final is not None and final.get("target_count") == edit_target)
        rec["result"] = "ACCEPT" if rec["steward_verified"] and rec["respected_player_edit"] else "REJECT"
    except Exception as exc:  # noqa: BLE001
        rec["result"] = "HARNESS_ERROR"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        try:
            if bill_id is not None and building_id is not None:
                rec["restore"] = await execute("bill_delete", {"query": {"building_id": building_id,
                                                                         "bill_id": bill_id}, "body": {}}, "restore")
                rec["meal_bills_after_restore"] = await meal_bills(building_id)
        except Exception as exc:  # noqa: BLE001
            rec["restore_error"] = f"{type(exc).__name__}: {exc}"
        rec["finished_utc"] = C.utc()
        rec["wall_s"] = round(time.monotonic() - t0, 1)
        save()
        try:
            await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
        ledger.close()
    print(json.dumps({"result": rec["result"]}), flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--controller-db", required=True)
    ap.add_argument("--run-id", default="steward-bill-probe")
    ap.add_argument("--observe-s", type=float, default=150.0)
    if not os.environ.get("RIMPLAYER_DB"):
        raise SystemExit("RIMPLAYER_DB must point at the probe's own ledger")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
