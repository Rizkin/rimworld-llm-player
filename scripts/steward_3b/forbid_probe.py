"""STEWARD-UNFORBID-01 live acceptance harness, run concurrently with a flag-ON controller.

Scenario (ADR-V2_1-STEWARD-UNFORBID-01 §7):
  1. wait until the controller's Steward logged RULE_ACTIVE (Day-0 plan inactive) and no Day-0 unforbid for 90 s;
  2. forbid one allowlisted, unforbidden stack near the colonists (harness write via ActionExecutor);
  3. expect the Steward to unforbid it with a VERIFIED_EFFECT fresh readback;
  4. re-forbid the same stack (simulated manual player choice);
  5. expect STEWARD_MANUAL_TOUCH and no further Steward write for that id during the observation window;
  6. restore (unforbid) the stack.
Writes are allowlisted set_forbidden through ActionExecutor only; reads are GET /api/v1/map/things and the
colonist reads of Observer.poll_fast. Every wait is bounded.

Usage: forbid_probe.py --out OUT_JSON --controller-db DB [--run-id ID] [--start-wait-s S] [--observe-s S]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import time
import traceback
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "night_run"))
import common as C  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

SOURCE = "steward_accept_probe"
RULE = "STEWARD-UNFORBID-01"
PICK_RADIUS = 30  # inside the rule's 40-cell radius so centroid drift cannot drop the target
DAY0_QUIET_S = 90.0
MIN_CONTROLLER_S = 180.0
STEWARD_WAIT_S = 300.0
MAX_TARGETS = 3
POLL_S = 5.0


def controller_rows(db: Path, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    if not db.is_file():
        return []
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def steward_rows(db: Path) -> list[dict[str, Any]]:
    return controller_rows(db, "SELECT * FROM steward_decisions WHERE rule_id = ? ORDER BY created_at", (RULE,))


def rows_for(rows: list[dict[str, Any]], thing_id: int) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        try:
            target = json.loads(r.get("target_json") or "{}")
        except json.JSONDecodeError:
            continue
        ids = target.get("thing_ids") if isinstance(target.get("thing_ids"), list) else [target.get("thing_id")]
        if thing_id in ids:
            out.append(r)
    return out


def stack(row: dict[str, Any]) -> int:
    for k in ("stack_count", "stackCount", "count", "quantity"):
        v = row.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return 1


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.intents import ActionIntent, intent
    from rimplayer.ledger import Ledger
    from rimplayer.models import ActionClass, Priority
    from rimplayer.observer import Observer
    from rimplayer.state import ColonyState
    from rimplayer.steward.unforbid import colonist_centroid, unforbid_candidate
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out_path = Path(ns.out).resolve()
    cdb = Path(ns.controller_db).resolve()
    rec: dict[str, Any] = {"schema": "STEWARD_3B_FORBID_PROBE_V1", "started_utc": C.utc(), "source": SOURCE,
                           "controller_db": str(cdb), "writes": [], "attempts": [], "result": "RUNNING"}
    t0 = time.monotonic()

    def save() -> None:
        C.write_json(out_path, rec)

    settings = get_settings()
    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await observer.refresh_readback("set_forbidden", lifecycle=True)
        return observer.state

    async def readback(item: ActionIntent) -> ColonyState | None:
        return await observer.refresh_readback(item.semantic, lifecycle=True)

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe, readback=readback)
    executor.context.run_id = ns.run_id

    async def things() -> dict[int, dict[str, Any]]:
        await observer.refresh_readback("set_forbidden", lifecycle=True)
        out: dict[int, dict[str, Any]] = {}
        for row in observer.state.things or []:
            if isinstance(row, dict):
                raw = row.get("thing_id") if row.get("thing_id") is not None else row.get("id")
                if isinstance(raw, int) and not isinstance(raw, bool):
                    out[raw] = row
        return out

    async def set_forbidden(thing_id: int, forbidden: bool, tag: str) -> dict[str, Any]:
        state = await observe()
        it = intent(source=SOURCE, priority=Priority.P7_MAINTENANCE, kind="set_forbidden", semantic="set_forbidden",
                    args={"body": {"thing_ids": [thing_id], "map_id": state.map_id or 0, "forbidden": forbidden}},
                    created_game_tick=state.game_tick, action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"{ns.run_id}:{tag}:{thing_id}:{time.time_ns()}")
        executor.last_outcome = None
        result = await executor.execute(it)
        w = {"utc": C.utc(), "tag": tag, "thing_id": thing_id, "forbidden": forbidden, "game_tick": state.game_tick,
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

    try:
        async def ready() -> bool:
            if time.monotonic() - t0 < MIN_CONTROLLER_S:
                return False
            if not any(r["event"] == "RULE_ACTIVE" for r in steward_rows(cdb)):
                return False
            recent = controller_rows(cdb, "SELECT created_at FROM actions WHERE source LIKE 'day0%' "
                                          "AND kind = 'set_forbidden' ORDER BY created_at DESC LIMIT 1")
            if recent:
                from datetime import datetime

                age = time.time() - datetime.fromisoformat(recent[0]["created_at"]).timestamp()
                return age >= DAY0_QUIET_S
            return True

        if not await wait_for(ready, ns.start_wait_s):
            rec["result"] = "STEWARD_NOT_ACTIVE"
            return 0
        rec["steward_active_utc"] = C.utc()
        tried: set[int] = set()
        for attempt in range(1, MAX_TARGETS + 1):
            state = await observe()
            centroid = colonist_centroid(state)
            rows = await things()
            picks = []
            for tid, row in rows.items():
                if tid in tried or row.get("is_forbidden") is not False:
                    continue
                cand = unforbid_candidate({**row, "is_forbidden": True}, centroid) if centroid else None
                if cand and cand[1]["distance"] <= PICK_RADIUS:
                    picks.append((-stack(row), cand[1]["distance"], tid, row))
            picks.sort()
            a: dict[str, Any] = {"attempt": attempt, "centroid": centroid, "candidates": len(picks)}
            rec["attempts"].append(a)
            if not picks:
                a["result"] = "NO_CANDIDATE"
                break
            _, dist, tid, row = picks[0]
            tried.add(tid)
            a.update({"thing_id": tid, "def_name": row.get("def_name"), "categories": row.get("categories"),
                      "stack": stack(row), "distance": dist, "position": row.get("position")})
            w = await set_forbidden(tid, True, "forbid")
            if w["outcome_class"] != "VERIFIED_EFFECT":
                a["result"] = "HARNESS_FORBID_NOT_VERIFIED"
                continue

            async def steward_unforbade(tid: int = tid) -> dict[str, Any] | None:
                hits = [r for r in rows_for(steward_rows(cdb), tid)
                        if r["event"] == "PROPOSED" and r["outcome_class"]]
                return hits[-1] if hits else None

            hit = await wait_for(steward_unforbade, STEWARD_WAIT_S)
            now = (await things()).get(tid)
            a["steward_decision"] = hit
            a["read_after_steward"] = {"present": now is not None, "is_forbidden": (now or {}).get("is_forbidden")}
            if hit is None:
                a["result"] = "VANISHED_BEFORE_STEWARD" if now is None else "STEWARD_DID_NOT_ACT"
                if now is not None and now.get("is_forbidden") is True:
                    await set_forbidden(tid, False, "restore")
                if now is None:
                    continue
                break
            a["steward_verified"] = hit.get("outcome_class") == "VERIFIED_EFFECT" and now is not None \
                and now.get("is_forbidden") is False
            proposals_before = len([r for r in rows_for(steward_rows(cdb), tid) if r["event"] == "PROPOSED"])
            w2 = await set_forbidden(tid, True, "reforbid")
            a["reforbid"] = w2

            async def manual_touch(tid: int = tid) -> dict[str, Any] | None:
                hits = [r for r in rows_for(steward_rows(cdb), tid) if r["event"] == "STEWARD_MANUAL_TOUCH"]
                return hits[-1] if hits else None

            touch = await wait_for(manual_touch, STEWARD_WAIT_S)
            a["manual_touch"] = touch
            await asyncio.sleep(ns.observe_s)
            proposed = [r for r in rows_for(steward_rows(cdb), tid) if r["event"] == "PROPOSED"]
            final = (await things()).get(tid)
            a["steward_proposals_for_id"] = {"before_reforbid": proposals_before, "after_observe": len(proposed)}
            a["read_after_observe"] = {"present": final is not None, "is_forbidden": (final or {}).get("is_forbidden")}
            a["respected_manual_forbid"] = touch is not None and len(proposed) == proposals_before and \
                (final is None or final.get("is_forbidden") is True)
            if final is not None and final.get("is_forbidden") is True:
                a["restore"] = await set_forbidden(tid, False, "restore")
            a["result"] = "ACCEPT" if a["steward_verified"] and a["respected_manual_forbid"] else "REJECT"
            break
        last = rec["attempts"][-1] if rec["attempts"] else {}
        rec["result"] = last.get("result", "NO_ATTEMPT")
    except Exception as exc:  # noqa: BLE001
        rec["result"] = "HARNESS_ERROR"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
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
    ap.add_argument("--run-id", default="steward-forbid-probe")
    ap.add_argument("--start-wait-s", type=float, default=480.0)
    ap.add_argument("--observe-s", type=float, default=150.0)
    if not os.environ.get("RIMPLAYER_DB"):
        raise SystemExit("RIMPLAYER_DB must point at the probe's own ledger")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
