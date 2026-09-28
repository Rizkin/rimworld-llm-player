"""LP-01 (unforbid/forbid one Leather_Pig stack) + research readback shape + LP-03 (bill routes, record only).

Runs against the loaded disposable save outcomefix_LP (copy of gateb_frozen_base). All writes via
ActionExecutor (allowlisted semantics only: pause, set_forbidden, bill_update, bill_suspend,
bill_delete). The game is paused first so colonists cannot haul the unforbidden stack between steps.
Usage: lp_probe.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import probe_lib as L  # noqa: E402

SOURCE = "outcomefix_live_probe"
GATE_B_DAY0_LEATHER = (20487, 20488, 20489, 20490, 20491, 20492, 20493)
OUT = C.STAMP / "live" / "LP_RESULTS.json"


async def forbidden_map(s: L.Session) -> tuple[dict[int, Any], list[dict[str, Any]], bool]:
    r = await s.get("/api/v1/map/things", {"map_id": 0})
    rows = [t for t in (r["data"] or []) if isinstance(t, dict)]
    return {int(t["thing_id"]): t.get("is_forbidden") for t in rows if isinstance(t.get("thing_id"), int)}, rows, r["ok"]


def diff_maps(a: dict[int, Any], b: dict[int, Any], skip: int | None) -> dict[str, Any]:
    changed = {k: [a.get(k), b.get(k)] for k in set(a) | set(b) if k != skip and a.get(k) != b.get(k)}
    return {"changed_count": len(changed), "changed": dict(list(changed.items())[:20]),
            "added": sorted(k for k in b if k not in a)[:20], "removed": sorted(k for k in a if k not in b)[:20]}


async def lp01(s: L.Session, out: dict[str, Any], tag: str = "lp01") -> dict[str, Any]:
    m0, rows0, ok0 = await forbidden_map(s)
    C.write_json(L.READBACKS / f"{tag}_things_before.json", rows0)
    leather = [t for t in rows0 if t.get("def_name") == "Leather_Pig" and t.get("is_forbidden") is True
               and isinstance(t.get("thing_id"), int)]
    pref = [t for t in leather if t["thing_id"] in GATE_B_DAY0_LEATHER]
    pick = (pref or leather or [None])[0]
    rec: dict[str, Any] = {"things_read_ok": ok0, "forbidden_leather_candidates": [t["thing_id"] for t in leather]}
    if pick is None:
        rec["classification"] = "INCONCLUSIVE"
        rec["reason"] = "no forbidden Leather_Pig stack in live things"
        return rec
    tid = int(pick["thing_id"])
    rec["target"] = {k: pick.get(k) for k in ("thing_id", "def_name", "label", "categories", "position",
                                              "stack_count", "is_forbidden")}
    steps = []
    prev = m0
    for name, flag in (("unforbid", False), ("forbid", True)):
        m = await s.execute(source=SOURCE, kind="set_forbidden",
                            args={"body": {"thing_ids": [tid], "map_id": 0, "forbidden": flag}}, key=f"{tag}-{name}")
        await asyncio.sleep(0.5)
        now, rows, ok = await forbidden_map(s)
        C.write_json(L.READBACKS / f"{tag}_things_after_{name}.json", rows)
        seen = now.get(tid, "THING_NOT_FOUND")
        steps.append({
            "step": name, "requested_forbidden": flag, "mutation": m,
            "harness_readback_is_forbidden": seen, "harness_read_ok": ok,
            "harness_transition_observed": seen is flag,
            "executor_verified_effect": m["outcome_class"] == "VERIFIED_EFFECT",
            "other_things_diff_vs_previous": diff_maps(prev, now, tid),
        })
        prev = now
    final_diff = diff_maps(m0, prev, None)
    rec["steps"] = steps
    rec["final_vs_initial_all_things"] = final_diff
    both = all(st["harness_transition_observed"] and st["executor_verified_effect"] for st in steps)
    others_clean = all(st["other_things_diff_vs_previous"]["changed_count"] == 0 for st in steps)
    rec["save_state_restored"] = final_diff["changed_count"] == 0
    rec["no_other_thing_changed"] = others_clean
    if both and others_clean and rec["save_state_restored"]:
        rec["classification"] = "PASS"
    elif any(st["harness_readback_is_forbidden"] == "THING_NOT_FOUND" for st in steps):
        rec["classification"] = "INCONCLUSIVE"
    else:
        rec["classification"] = "FAIL"
    return rec


async def research_shape(s: L.Session) -> dict[str, Any]:
    r = await s.get("/api/v1/research/progress")
    data = r["data"]
    return {"route": "GET /api/v1/research/progress", "ok": r["ok"],
            "keys": sorted(data) if isinstance(data, dict) else None,
            "name": data.get("name") if isinstance(data, dict) else None, "raw": data}


async def lp03(s: L.Session) -> dict[str, Any]:
    tables_r = await s.get("/api/v1/map/work-tables", {"map_id": 0})
    tables = [t for t in (tables_r["data"] or []) if isinstance(t, dict)] if isinstance(tables_r["data"], list) else []
    rec: dict[str, Any] = {"work_tables_read_ok": tables_r["ok"], "work_tables_error": tables_r["error"],
                           "work_tables": [{k: t.get(k) for k in ("id", "thing_id", "def_name", "label")} for t in tables]}
    building_id = None
    bill = None
    bills_before: list[Any] = []
    for t in tables:
        bid = t.get("id") or t.get("thing_id")
        if not isinstance(bid, int):
            continue
        b = await s.get("/api/v1/buildings/bills", {"building_id": bid})
        rows = b["data"] if isinstance(b["data"], list) else []
        bills_before.append({"building_id": bid, "ok": b["ok"], "error": b["error"], "bills": rows})
        if building_id is None:
            building_id = bid
        if bill is None and rows and isinstance(rows[0], dict):
            bill, building_id = rows[0], bid
    rec["bills_before"] = bills_before
    load_id = None
    if bill is not None:
        for key in ("load_id", "id", "bill_id"):
            if isinstance(bill.get(key), int):
                load_id = bill[key]
                break
    rec["target_building_id"] = building_id
    rec["target_bill"] = bill
    rec["load_id_source"] = "live bill row" if load_id is not None else "sentinel (no bill on map)"
    if load_id is None:
        load_id = 1
    rec["load_id_sent"] = load_id

    async def bills_now() -> Any:
        if building_id is None:
            return None
        b = await s.get("/api/v1/buildings/bills", {"building_id": building_id})
        return {"ok": b["ok"], "error": b["error"], "bills": b["data"]}

    steps = []
    for name, kind, args in (
        ("bill_update", "bill_update", {"body": {"load_id": load_id, "repeat_count": 1}}),
        ("bill_suspend", "bill_suspend", {"body": {"load_id": load_id, "suspended": True}}),
        ("bill_delete", "bill_delete", {"query": {"load_id": load_id}, "body": {}}),
    ):
        m = await s.execute(source=SOURCE, kind=kind, args=args, key=f"lp03-{name}")
        await asyncio.sleep(0.5)
        steps.append({"step": name, "mutation": m, "readback": await bills_now()})
    rec["steps"] = steps
    rec["classification"] = "RECORDED"
    return rec


async def primed_lp01() -> int:
    """Re-run LP-01 once with the observer primed by one strategic poll (production loop condition:
    state.things exists before the first write). Game is already paused by the first pass."""
    s = L.Session(f"outcomefix-lp01primed-{C.STAMP.name}")
    out: dict[str, Any] = {"schema": "OUTCOME_FIXES_LP01_PRIMED_V1", "save": "outcomefix_LP", "source": SOURCE,
                           "started_utc": C.utc(),
                           "why": "first pass: executor before-state had no things snapshot (observer never "
                                  "strategic-polled) -> effect_before None -> SUBMITTED_UNVERIFIED on unforbid"}
    try:
        out["game_before"] = await s.game()
        state = await s.observer.poll_strategic(force=True, lifecycle=True)
        out["primed_things_rows"] = len(state.things or [])
        out["LP-01"] = await lp01(s, out, "lp01primed")
        out["game_end"] = await s.game()
    finally:
        out["mutations_sent_by_this_script"] = s.mutations
        out["finished_utc"] = C.utc()
        C.write_json(C.STAMP / "live" / "LP01_PRIMED_RESULTS.json", out)
        await s.close()
    print(json.dumps({"LP-01": out.get("LP-01", {}).get("classification")}))
    return 0


async def main() -> int:
    if "--primed-lp01" in sys.argv:
        return await primed_lp01()
    s = L.Session(f"outcomefix-lp-{C.STAMP.name}")
    s.executor.context.pause_allowed = True
    out: dict[str, Any] = {"schema": "OUTCOME_FIXES_LP_RESULTS_V1", "save": "outcomefix_LP", "source": SOURCE,
                           "started_utc": C.utc()}
    try:
        out["game_before"] = await s.game()
        out["pause"] = await s.execute(source=SOURCE, kind="pause", args={"query": {"speed": 0}}, key="pause")
        await asyncio.sleep(1.0)
        out["game_after_pause"] = await s.game()
        for name, coro in (("LP-01", lp01(s, out)), ("research_progress_shape", research_shape(s)), ("LP-03", lp03(s))):
            try:
                out[name] = await coro
            except Exception as exc:  # noqa: BLE001
                import traceback

                out[name] = {"classification": "HARNESS_ERROR", "error": f"{type(exc).__name__}: {exc}",
                             "traceback": traceback.format_exc()}
            C.write_json(OUT, out)
        out["game_end"] = await s.game()
    finally:
        out["mutations_sent_by_this_script"] = s.mutations
        out["finished_utc"] = C.utc()
        C.write_json(OUT, out)
        await s.close()
    print(json.dumps({k: (v.get("classification") if isinstance(v, dict) else v)
                      for k, v in out.items() if k in {"LP-01", "LP-03", "research_progress_shape"}}, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
