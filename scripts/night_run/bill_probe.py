"""LP-03b bill probe: add -> update -> suspend -> remove on one live work table, read back after each.

Adapted from artifacts/outcome_fixes/20260928_203234/scripts/lp_probe.py (LP-03) with the query shape of
commit 5216293 (bill target = building_id + bill_id in the query string; see
artifacts/bill_dto_fix/20260929_141421/). Every write goes through rimplayer.executor.ActionExecutor with
allowlisted semantics only (pause, bill_add, bill_update, bill_suspend, bill_delete); reads are GETs on the
documented routes /api/v1/map/work-tables, /api/v1/buildings/recipes, /api/v1/buildings/bills and
/api/v1/buildings/bill. The recipe is taken from the building's own live recipe list (never guessed).
The game is paused first so pawns cannot start the bill between steps. Never spawns or builds anything:
with no work table on the map the probe records NO_WORKTABLE and sends no bill write.

Usage: bill_probe.py --out OUT_JSON [--run-id ID]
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

sys.path.insert(0, str(C.REPO / "src"))

SOURCE = "night_run_bill_probe"
ADD_REPEAT_COUNT = 1
UPDATE_REPEAT_COUNT = 2
# Taken only when the building's own live recipe list contains it; also the FOOD-THAW-02 meal-bill recipe.
PREFERRED_RECIPE = "CookMealSimple"


def _int_of(row: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for k in keys:
        if isinstance(row.get(k), int):
            return int(row[k])
    return None


def _str_of(row: Any, keys: tuple[str, ...]) -> str | None:
    if isinstance(row, str):
        return row
    if not isinstance(row, dict):
        return None
    for k in keys:
        if isinstance(row.get(k), str) and row[k]:
            return str(row[k])
    return None


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.intents import ActionIntent, intent
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority
    from rimplayer.observer import Observer
    from rimplayer.state import ColonyState
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    rec: dict[str, Any] = {"schema": "NIGHT_RUN_BILL_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "focus_calls": 0, "mutations_sent": 0, "steps": []}
    if not os.environ.get("RIMPLAYER_DB"):
        rec["blocker"] = "RIMPLAYER_DB not set"
        C.write_json(out_path, rec)
        return 2
    settings = get_settings()
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def refresh_bills() -> None:
        """Same reads and building_id tagging as Observer.poll_strategic, without the other strategic routes."""
        tables = await transport.request("GET", "/api/v1/map/work-tables", query={"map_id": 0}, lifecycle=True)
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

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await refresh_bills()
        return observer.state

    async def readback(item: ActionIntent) -> ColonyState | None:
        return await observer.refresh_readback(item.semantic, query=item.args.get("query"))

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe, readback=readback)
    executor.context.run_id = ns.run_id
    executor.context.pause_allowed = True

    async def get(route: str, query: dict[str, Any] | None = None) -> dict[str, Any]:
        res = await transport.request("GET", route, query=query or None, timeout=10.0, max_read_retries=0,
                                      lifecycle=True, quiet_network=True)
        data = res.envelope.data if (res.ok and res.envelope) else None
        return {"route": route, "query": query or {}, "ok": bool(res.ok),
                "error": None if res.ok else (res.raw_text or "")[:300], "data": data}

    async def tick() -> int:
        g = await get("/api/v1/game/state")
        return int((g["data"] or {}).get("game_tick") or 0) if isinstance(g["data"], dict) else 0

    async def execute(kind: str, args: dict[str, Any], key: str) -> dict[str, Any]:
        it = intent(source=SOURCE, priority=Priority.P0_LIFECYCLE, kind=kind, semantic=kind, args=args,
                    created_game_tick=await tick(), action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"{ns.run_id}:{key}:{time.time_ns()}")
        executor.last_outcome = None
        executor.last_response_data = None
        result = await executor.execute(it)
        rec["mutations_sent"] += 1
        outcome = executor.last_outcome
        return {"intent_id": it.intent_id, "kind": kind, "args": args, "result": result.value,
                "outcome_class": outcome.value if outcome is not None else None,
                "api_error": executor.last_api_error, "response_data": executor.last_response_data}

    async def bills(building_id: int) -> dict[str, Any]:
        b = await get("/api/v1/buildings/bills", {"building_id": building_id})
        rows = [r for r in (b["data"] or []) if isinstance(r, dict)] if isinstance(b["data"], list) else []
        return {"ok": b["ok"], "error": b["error"], "rows": rows}

    async def bill(building_id: int, bill_id: int) -> dict[str, Any]:
        b = await get("/api/v1/buildings/bill", {"building_id": building_id, "bill_id": bill_id})
        return {"ok": b["ok"], "error": b["error"], "data": b["data"]}

    try:
        rec["pause"] = await execute("pause", {"query": {"speed": 0}}, "pause")
        await asyncio.sleep(1.0)
        tables_r = await get("/api/v1/map/work-tables", {"map_id": 0})
        tables = [t for t in (tables_r["data"] or []) if isinstance(t, dict)] \
            if isinstance(tables_r["data"], list) else []
        rec["work_tables_read"] = {"ok": tables_r["ok"], "error": tables_r["error"], "count": len(tables),
                                   "rows": tables[:20]}
        building_id = None
        recipes_seen: list[dict[str, Any]] = []
        recipe = None
        for t in tables:
            bid = _int_of(t, ("id", "thing_id", "building_id"))
            if bid is None:
                continue
            r = await get("/api/v1/buildings/recipes", {"building_id": bid})
            rows = r["data"] if isinstance(r["data"], list) else []
            names = sorted({n for n in (_str_of(x, ("def_name", "defName", "recipe_def_name", "name"))
                                        for x in rows) if n})
            recipes_seen.append({"building_id": bid, "ok": r["ok"], "error": r["error"], "count": len(rows),
                                 "def_names": names[:30], "sample_row": rows[0] if rows else None})
            if names and building_id is None:
                building_id = bid
                recipe = PREFERRED_RECIPE if PREFERRED_RECIPE in names else names[0]
        rec["recipes_read"] = recipes_seen
        rec["building_id"] = building_id
        rec["recipe_def_name"] = recipe
        if building_id is None or recipe is None:
            rec["result"] = "NO_WORKTABLE" if not tables else "NO_RECIPE_DISCOVERED"
            return 0
        before = await bills(building_id)
        rec["bills_before"] = before
        before_ids = {_int_of(r, ("load_id", "id", "bill_id")) for r in before["rows"]}

        add = await execute("bill_add", {"query": {"building_id": building_id},
                                         "body": {"recipe_def_name": recipe, "repeat_mode": "RepeatCount",
                                                  "repeat_count": ADD_REPEAT_COUNT, "suspended": False}}, "add")
        await asyncio.sleep(0.5)
        after_add = await bills(building_id)
        new_rows = [r for r in after_add["rows"] if _int_of(r, ("load_id", "id", "bill_id")) not in before_ids
                    and _str_of(r, ("recipe_def_name", "def_name")) == recipe]
        bill_id = _int_of(new_rows[0], ("load_id", "id", "bill_id")) if new_rows else None
        rec["steps"].append({"step": "bill_add", **add, "readback": after_add, "new_bill_id": bill_id,
                             "readback_transition_observed": bill_id is not None})
        if bill_id is None:
            rec["result"] = "ADD_NOT_OBSERVED"
            return 0
        target = {"building_id": building_id, "bill_id": bill_id}

        upd = await execute("bill_update", {"query": target, "body": {"repeat_mode": "RepeatCount",
                                                                      "repeat_count": UPDATE_REPEAT_COUNT}}, "update")
        await asyncio.sleep(0.5)
        after_upd = await bills(building_id)
        row = next((r for r in after_upd["rows"] if _int_of(r, ("load_id", "id", "bill_id")) == bill_id), None)
        rec["steps"].append({"step": "bill_update", **upd, "readback": row,
                             "readback_transition_observed": bool(row and row.get("repeat_count")
                                                                  == UPDATE_REPEAT_COUNT)})

        sus = await execute("bill_suspend", {"query": target, "body": {"suspended": True}}, "suspend")
        await asyncio.sleep(0.5)
        one = await bill(building_id, bill_id)
        data = one["data"] if isinstance(one["data"], dict) else {}
        rec["steps"].append({"step": "bill_suspend", **sus, "readback": one,
                             "readback_transition_observed": data.get("suspended") is True})

        rem = await execute("bill_delete", {"query": target, "body": {}}, "remove")
        await asyncio.sleep(0.5)
        after_rem = await bills(building_id)
        gone = all(_int_of(r, ("load_id", "id", "bill_id")) != bill_id for r in after_rem["rows"])
        rec["steps"].append({"step": "bill_delete", **rem, "readback": after_rem,
                             "readback_transition_observed": bool(after_rem["ok"] and gone)})
        after_ids = {_int_of(r, ("load_id", "id", "bill_id")) for r in after_rem["rows"]}
        rec["restored"] = bool(after_rem["ok"] and after_ids == before_ids)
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
    print(json.dumps({k: rec.get(k) for k in ("result", "building_id", "recipe_def_name", "restored")}), flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-id", default="night-bill")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
