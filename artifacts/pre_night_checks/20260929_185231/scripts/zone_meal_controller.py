"""RUN 1 controller process: the real ``python -m rimplayer run --local-ai`` (cli.main -> cmd_run -> GameLoop.run).

Test seams (all in this process, none change controller code on disk):

* ``rimplayer.loop.graph_plan`` is wrapped. The real planner (real Needle 16L, retrieval, validators) runs
  unchanged and its output is recorded first. Then, TEST SETUP ONLY, one ``expand_crops`` semantic proposal
  (``crop_bias=rice``, the tool's only argument) is appended to ``final_proposals`` on planning cycles until
  the first controller check-zone was sent, plus exactly one more cycle (cooldown probe). Everything
  downstream is GameLoop: accept -> capability_router._expand_crops (farm_A / farm_B) -> sort ->
  GrowingZoneCheckGate.prepare -> ActionExecutor -> note_result. No prompt text is changed.
* ``CactusNeedleRuntime.generate`` is wrapped read-only to capture the exact prompt text (evidence for
  "tool in the prompt, no ids / DefNames").
* ``ActionExecutor.execute`` is wrapped to take read-only GET /map/zones and /map/buildings snapshots right
  before and after every ``food-check-zone:`` zone_validate and every expand_crops growing_zone_create.
* ``GrowingZoneCheckGate._decide`` is wrapped to record each gate decision with its game tick.

Env: PNC_OUT (evidence dir), PNC_INJECT_MAX (default 4), PNC_NEEDLE_INTERVAL_HOURS (default 2).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))

OUT = Path(os.environ["PNC_OUT"]).resolve()
INJECT_MAX = int(os.environ.get("PNC_INJECT_MAX", "4"))
INTERVAL_H = os.environ.get("PNC_NEEDLE_INTERVAL_HOURS", "2")
TRACE = OUT / "TRACE.jsonl"


def utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def trace(event: str, /, **payload: Any) -> None:
    try:
        with TRACE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": utc(), "event": event, **payload}, default=str) + "\n")
    except Exception as exc:  # noqa: BLE001 - evidence capture must never break the controller
        print(f"TRACE_ERROR {type(exc).__name__}: {exc}", flush=True)


import rimplayer.loop as loopmod  # noqa: E402
from rimplayer.executor import ActionExecutor  # noqa: E402
from rimplayer.farm import GrowingZoneCheckGate  # noqa: E402
from rimplayer.food_thaw import expand_crops_create  # noqa: E402
from rimplayer.planner import needle as needle_mod  # noqa: E402
from rimplayer.planner.state import SemanticProposal  # noqa: E402

_state: dict[str, Any] = {"plan_calls": 0, "injected": 0, "checks_sent": 0, "post_check_injections": 0,
                          "last_tick": None}


def _rect(cells: list[dict[str, Any]] | None) -> list[int] | None:
    if not cells:
        return None
    xs = [int(c["x"]) for c in cells]
    zs = [int(c["z"]) for c in cells]
    return [min(xs), min(zs), max(xs), max(zs)]


_real_plan = loopmod.graph_plan


async def _plan(obs: Any, snapshot: Any, settings: Any, needle: Any, cloud: Any, **kw: Any) -> Any:
    gs = await _real_plan(obs, snapshot, settings, needle, cloud, **kw)
    _state["plan_calls"] += 1
    try:
        rec = _plan_record(gs, snapshot)
    except Exception as exc:  # noqa: BLE001
        rec = {"call": _state["plan_calls"], "record_error": f"{type(exc).__name__}: {exc}"}
    inject = False
    if _state["checks_sent"] == 0 and _state["injected"] < INJECT_MAX:
        inject = True
    elif _state["checks_sent"] > 0 and _state["post_check_injections"] < 1:
        inject = True
        _state["post_check_injections"] += 1
    if inject:
        _state["injected"] += 1
        injected = SemanticProposal(tool="expand_crops", args={"crop_bias": "rice"},
                                    rationale="TEST_SETUP_INJECTION pre-night check-zone rerun")
        gs = gs.model_copy(update={"final_proposals": [*gs.final_proposals, injected]})
        rec["test_injection"] = injected.model_dump(mode="json")
    trace("plan", **rec)
    return gs


def _plan_record(gs: Any, snapshot: Any) -> dict[str, Any]:
    nd = gs.needle_proposal
    raw = (nd.raw if nd is not None else {}) or {}
    return {
        "call": _state["plan_calls"], "tick": snapshot.game_tick,
        "model_final_proposals": [p.model_dump(mode="json") for p in gs.final_proposals],
        "needle_proposals": [p.model_dump(mode="json") for p in (nd.proposals if nd is not None else [])],
        "retrieved_tools": raw.get("retrieved_tools"), "retrieval_domain": raw.get("retrieval_domain"),
        "meal_tool": raw.get("meal_tool"), "runtime_status": raw.get("runtime_status"),
        "validation_results": list(gs.validation_results),
        "farm_candidates": [{"name": c.name, "valid": c.valid, "reasons": list(c.reasons), "rect": _rect(c.cells),
                             "cells": len(c.cells or [])}
                            for c in snapshot.candidates if c.name.startswith("farm")],
        "zones": [{k: z.get(k) for k in ("id", "type", "label", "cells_count")} for z in snapshot.zones or []],
    }


loopmod.graph_plan = _plan

_real_generate = needle_mod.CactusNeedleRuntime.generate


async def _generate(self: Any, prompt: str) -> dict[str, Any]:
    out = await _real_generate(self, prompt)
    trace("needle_prompt", prompt=prompt, output=out)
    return out


needle_mod.CactusNeedleRuntime.generate = _generate  # type: ignore[method-assign]

_real_execute = ActionExecutor.execute
SEED_SYNC = os.environ.get("PNC_SEED_SYNC") == "1"
SEED_WAIT_S = 45.0


async def _seed_handshake(item: Any) -> None:
    """RUN 1c TEST SETUP: before the first controller check-zone POST, ask the harness process to put a small
    stockpile inside this exact rectangle (harness ActionExecutor, allowlisted stockpile_create), then continue.
    The controller does no write while it waits; the check-zone and everything after it are unchanged."""
    import asyncio

    _state["seed_requested"] = True
    body = (item.args or {}).get("body")
    req, done = OUT / "SEED_REQUEST.json", OUT / "SEED_DONE.json"
    req.write_text(json.dumps({"utc": utc(), "check_key": item.idempotency_key, "body": body}), encoding="utf-8")
    t0 = time.monotonic()
    while time.monotonic() - t0 < SEED_WAIT_S and not done.is_file():
        await asyncio.sleep(0.5)
    trace("seed_handshake", check_key=item.idempotency_key, body=body, done=done.is_file(),
          waited_s=round(time.monotonic() - t0, 1))


async def _snap(executor: ActionExecutor) -> dict[str, Any]:
    try:
        return await _snap_inner(executor)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


async def _snap_inner(executor: ActionExecutor) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, route in (("zones", "/api/v1/map/zones"), ("buildings", "/api/v1/map/buildings")):
        t0 = time.monotonic()
        res = await executor.transport.request("GET", route, query={"map_id": 0}, timeout=15.0, max_read_retries=0,
                                               quiet_network=True)
        data = res.envelope.data if (res.ok and res.envelope) else None
        rows = data if isinstance(data, list) else (data or {}).get("zones") if isinstance(data, dict) else None
        if name == "zones":
            out["zones"] = [{k: z.get(k) for k in ("id", "type", "label", "cells_count")}
                            for z in rows or [] if isinstance(z, dict)] if rows is not None else None
        else:
            out["buildings_count"] = len(data) if isinstance(data, list) else None
        out[f"{name}_ok"] = bool(res.ok)
        out[f"{name}_elapsed_s"] = round(time.monotonic() - t0, 2)
    return out


async def _execute(self: ActionExecutor, item: Any) -> Any:
    watched = (item.kind == "zone_validate" and str(item.idempotency_key).startswith("food-check-zone:")) or (
        expand_crops_create(item))
    if not watched:
        return await _real_execute(self, item)
    if SEED_SYNC and item.kind == "zone_validate" and not _state.get("seed_requested"):
        await _seed_handshake(item)
    before = await _snap(self)
    result = await _real_execute(self, item)
    after = await _snap(self)
    if item.kind == "zone_validate":
        _state["checks_sent"] += 1
    outcome = getattr(self, "last_outcome", None)
    trace("execute", kind=item.kind, intent_id=item.intent_id, idempotency_key=item.idempotency_key,
          created_game_tick=item.created_game_tick, body=(item.args or {}).get("body"), result=result.value,
          outcome_class=outcome.value if outcome is not None else None,
          category=getattr(self, "last_category", None), api_error=getattr(self, "last_api_error", None),
          response_data=getattr(self, "last_response_data", None), before=before, after=after)
    return result


ActionExecutor.execute = _execute  # type: ignore[method-assign]

_real_decide = GrowingZoneCheckGate._decide


def _decide(self: GrowingZoneCheckGate, decision: str, item: Any) -> None:
    _real_decide(self, decision, item)
    trace("gate", decision=decision, idempotency_key=item.idempotency_key, intent_id=item.intent_id,
          tick=self.state.game_tick, checks=self.checks, created=self.created, identity=self.identity)


GrowingZoneCheckGate._decide = _decide  # type: ignore[method-assign]

if __name__ == "__main__":
    from rimplayer.cli import main

    trace("start", argv=["run", "--local-ai", "--max-days", "50", "--needle-interval-hours", INTERVAL_H],
          inject_max=INJECT_MAX)
    raise SystemExit(main(["run", "--local-ai", "--max-days", "50", "--needle-interval-hours", INTERVAL_H]))
