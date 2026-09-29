"""FOOD-THAW-02 default-ON blockers live probe (flag ON): persisted zone footprints + check-zone shape.

Every write goes through rimplayer.executor.ActionExecutor: allowlisted ``zone_validate`` (POST
/builder/check-zone, read-only per the IL in ../EVIDENCE/il_builderservice_checkzone.txt) and
``growing_zone_create`` from the real Commander emitter (planner.capability_router._expand_crops over
MapAnalyst candidates). Reads: /maps, settlements, /map/zones, /map/buildings, /map/terrain.

Phase ``create`` (controller process 1)
  1  identity + zones before; analyse (conservative bound, unknown zones).
  2  survey check-zone over the colonist neighbourhood via farm.validate_growing_rect: raw shape, per-cell
     zone rows, rect_is_clear, footprints surveyed + persisted; zones/buildings unchanged (read-only).
  3  re-analyse, refine the chosen farm through farm.refine_farm_candidate (check-zone), route
     expand_crops, execute: admitted rectangle -> full-size zone; footprint persisted.
Phase ``reload`` (controller process 2, same SQLite = controller restart, game untouched)
  4  footprints reloaded + reconciled before any write; second admission decision uses them
     (with vs. without the persisted footprints); analyst on the terrain-grid-available path (OQ-7);
     route + execute the next farm if one is admitted.

Usage: ffb_probe.py --phase create|reload --out OUT_JSON [--run-id ID]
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

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "scripts" / "night_run"))
import common as C  # noqa: E402

sys.path.insert(0, str(REPO / "src"))

SOURCE = "food_flag_blockers_live"
# run1 used 24: the window (z 72..120) missed the base save's zones at z 123..130 (read-only save parse,
# runtime/scratch_ffb/zone_cells_peek.py), so no zone rows were captured. 36 covers them.
SURVEY_HALF = 36
ZONE_ROWS_KEPT = 12


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.farm import decode_terrain_grid, rect_is_clear, refine_farm_candidate, validate_growing_rect
    from rimplayer.food_thaw import (
        GROWING_ZONE_REFUSAL,
        ZONE_FOOTPRINTS,
        check_zone_evidence_count,
        check_zone_result,
        exact_zoned_cells,
        food_thaw_02_enabled,
        growing_rect_admissible,
        growing_rect_refusal,
        rect_area,
        rect_from_points,
        save_identity,
        set_food_thaw_02_enabled,
        zone_occupancy,
    )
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
    rec: dict[str, Any] = {"schema": "FOOD_FLAG_BLOCKERS_PROBE_V1", "phase": ns.phase, "started_utc": C.utc(),
                           "source": SOURCE, "pid": os.getpid(), "mutations_sent": [], "steps": {}}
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

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        await observer.poll_fast(lifecycle=True)
        await observer.poll_construction(lifecycle=True)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe)
    executor.context.run_id = ns.run_id
    executor.context.pause_allowed = True

    def db_rows() -> list[dict[str, Any]]:
        con = sqlite3.connect(str(settings.db_path()))
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute("SELECT * FROM zone_footprints ORDER BY seq").fetchall()]
        finally:
            con.close()

    async def raw_get(route: str, query: dict[str, Any] | None, timeout: float | None) -> dict[str, Any]:
        t0 = time.monotonic()
        res = await transport.request("GET", route, query=query, timeout=timeout, max_read_retries=0,
                                      lifecycle=True, quiet_network=True)
        return {"category": str(res.category.value if hasattr(res.category, "value") else res.category),
                "ok": bool(res.ok), "elapsed_s": round(time.monotonic() - t0, 2), "error": res.error_message,
                "data": res.envelope.data if res.envelope else None}

    def zone_rows(state: ColonyState) -> list[dict[str, Any]]:
        return [dict(z) for z in state.zones or []]

    def rect_of(cells: list[dict[str, Any]]) -> tuple[int, int, int, int] | None:
        if not cells:
            return None
        xs = [int(c["x"]) for c in cells]
        zs = [int(c["z"]) for c in cells]
        return min(xs), min(zs), max(xs), max(zs)

    def farms_of(state: ColonyState) -> list[dict[str, Any]]:
        out = []
        occupancy = zone_occupancy(state)
        for c in state.candidates:
            if not c.name.startswith("farm"):
                continue
            rect = rect_of(c.cells or [])
            adm = None
            if rect is not None:
                exact = exact_zoned_cells(state, rect)
                ok, free, need = growing_rect_admissible(rect, occupancy, exact)
                adm = {"ok": ok, "free": free, "required": need, "exact_zoned": exact}
            out.append({"name": c.name, "valid": c.valid, "rect": rect, "cells": len(c.cells or []),
                        "reasons": c.reasons, "admissible": adm})
        return out

    def occupancy_rec(state: ColonyState) -> dict[str, Any]:
        rects, unplaced = zone_occupancy(state)
        return {"identity": save_identity(state), "applicable": {str(k): list(v) for k, v in
                ZONE_FOOTPRINTS.applicable(state, state.map_id or 0).items()},
                "footprint_rects": [list(r) for r in rects], "unplaced_cells": unplaced,
                "dropped": list(ZONE_FOOTPRINTS.last_dropped)}

    def analyse(state: ColonyState, terrain_override: Any = None) -> list[dict[str, Any]]:
        saved = cache.terrain
        if terrain_override is not None:
            cache.terrain = terrain_override
        try:
            MapAnalyst().analyze(state, cache)
        finally:
            cache.terrain = saved
        return farms_of(state)

    async def execute(item: Any) -> dict[str, Any]:
        sent_before = len(rec["mutations_sent"])
        result = await executor.execute(item)
        outcome = executor.last_outcome
        return {"intent_id": item.intent_id, "idempotency_key": item.idempotency_key, "args": item.args,
                "result": result.value, "outcome_class": outcome.value if outcome is not None else None,
                "category": executor.last_category, "api_error": executor.last_api_error,
                "response_data": executor.last_response_data,
                "post_sent": len(rec["mutations_sent"]) > sent_before}

    async def route_and_create(state: ColonyState, label: str) -> dict[str, Any]:
        routed = capability_router.route_semantic_proposal(
            SemanticProposal(tool="expand_crops", args={"crop_bias": "rice"}), state, SOURCE)
        gz = next((i for i in routed if i.kind == "growing_zone_create"), None)
        step: dict[str, Any] = {"router_growing_intent": gz is not None}
        if gz is None:
            return step
        body = gz.args["body"]
        rect = rect_from_points(body.get("point_a"), body.get("point_b"))
        step["wire_body"] = body
        step["rect_area"] = rect_area(rect) if rect else None
        before_ids = {z.get("id") for z in state.zones or []}
        step.update(await execute(gz))
        after = await observe()
        new = [dict(z) for z in after.zones or [] if z.get("id") not in before_ids]
        step["new_zones"] = new
        step["full_size"] = bool(new) and rect is not None and all(
            z.get("cells_count") == rect_area(rect) for z in new)
        step["footprint_recorded"] = [
            {"zone_id": z.get("id"), "footprint": list(fp.rect) if fp else None,
             "zone_type": fp.zone_type if fp else None, "source": fp.source if fp else None}
            for z in new for fp in [ZONE_FOOTPRINTS.get(after.map_id or 0, int(z.get("id")))]]
        rec["steps"][label] = step
        return step

    try:
        await observer.poll_config(lifecycle=True)
        await observer.poll_strategic(force=True, lifecycle=True)
        await cache.ensure(observer.state.map_id, observer.state.starting_tile)
        state = await observe()
        rec["identity"] = save_identity(state)
        rec["map_seed"] = state.map_seed
        rec["starting_tile"] = state.starting_tile
        rec["game_tick_start"] = state.game_tick
        rec["zones_read_failed"] = state.zones_read_failed
        rec["zones_before"] = zone_rows(state)
        cache_grid = decode_terrain_grid(cache.terrain)
        terrain_default = await raw_get("/api/v1/map/terrain", {"map_id": state.map_id or 0}, None)
        terrain_long = await raw_get("/api/v1/map/terrain", {"map_id": state.map_id or 0}, 60.0)
        long_grid = decode_terrain_grid(terrain_long["data"])
        # sliver/zone probes called cache.ensure before any /maps read (map_id None -> no map_id query).
        terrain_no_map = await raw_get("/api/v1/map/terrain", None, None)
        rec["terrain_oq7_no_map_id"] = {
            **{k: terrain_no_map[k] for k in ("category", "ok", "elapsed_s", "error")},
            "data_type": type(terrain_no_map["data"]).__name__,
            "decoded_rows": len(decode_terrain_grid(terrain_no_map["data"])),
        }
        rec["terrain_oq7"] = {
            "cache_terrain_type": type(cache.terrain).__name__,
            "cache_terrain_keys": sorted(cache.terrain)[:12] if isinstance(cache.terrain, dict) else None,
            "cache_decoded_rows": len(cache_grid),
            "direct_default_timeout": {k: terrain_default[k] for k in ("category", "ok", "elapsed_s", "error")},
            "direct_default_decoded_rows": len(decode_terrain_grid(terrain_default["data"])),
            "direct_60s": {k: terrain_long[k] for k in ("category", "ok", "elapsed_s", "error")},
            "direct_60s_decoded_rows": len(long_grid),
            "cache_dimensions": cache.dimensions,
        }
        grid_terrain = terrain_long["data"] if long_grid and not cache_grid else None

        if ns.phase == "create":
            rec["footprints_at_start"] = {"memory": len(ZONE_FOOTPRINTS), "db_rows": db_rows()}
            rec["occupancy_initial"] = occupancy_rec(state)
            rec["farms_initial"] = analyse(state)
            pawns = state.living()
            xs = [int((p.get("position") or {}).get("x") or 0) for p in pawns]
            zs = [int((p.get("position") or {}).get("z") or 0) for p in pawns]
            cx, cz = (sum(xs) // len(xs), sum(zs) // len(zs)) if pawns else (125, 125)
            a = {"x": cx - SURVEY_HALF, "y": 0, "z": cz - SURVEY_HALF}
            b = {"x": cx + SURVEY_HALF, "y": 0, "z": cz + SURVEY_HALF}
            zones_pre = zone_rows(state)
            buildings_pre = len(state.buildings or [])
            data = await validate_growing_rect(executor, map_id=state.map_id or 0, point_a=a, point_b=b,
                                               tick=state.game_tick, attempt=0)
            raw = executor.last_response_data
            parsed = check_zone_result(raw)
            state = await observe()
            zone_issue_rows = (raw or {}).get("issues", {}).get("zones", []) if isinstance(raw, dict) else []
            by_label: dict[str, int] = {}
            for row in zone_issue_rows:
                if isinstance(row, dict):
                    by_label[str(row.get("label"))] = by_label.get(str(row.get("label")), 0) + 1
            rec["steps"]["survey_check_zone"] = {
                "rect": [a["x"], a["z"], b["x"], b["z"]],
                "result": executor.last_outcome.value if executor.last_outcome else None,
                "raw_top_keys": sorted(raw) if isinstance(raw, dict) else type(raw).__name__,
                "raw_issue_keys": sorted(raw.get("issues") or {}) if isinstance(raw, dict) else None,
                "can_build": raw.get("can_build") if isinstance(raw, dict) else None,
                "issue_counts": {k: len(v) for k, v in ((raw or {}).get("issues") or {}).items()}
                if isinstance(raw, dict) else None,
                "zone_issue_row_keys": sorted(zone_issue_rows[0]) if zone_issue_rows else None,
                "zone_issue_rows_sample": zone_issue_rows[:ZONE_ROWS_KEPT],
                "zone_issue_cells_by_label": by_label,
                "terrain_issue_sample": ((raw or {}).get("issues") or {}).get("terrain", [])[:3]
                if isinstance(raw, dict) else None,
                "building_issue_sample": ((raw or {}).get("issues") or {}).get("buildings", [])[:3]
                if isinstance(raw, dict) else None,
                "ore_issue_sample": ((raw or {}).get("issues") or {}).get("ores", [])[:3]
                if isinstance(raw, dict) else None,
                "parsed_ok": parsed is not None,
                "rect_is_clear": rect_is_clear(data),
                "zones_unchanged": zone_rows(state) == zones_pre,
                "buildings_count_unchanged": len(state.buildings or []) == buildings_pre,
                "evidence_count": check_zone_evidence_count(),
                "footprints_after": {str(k): list(v) for k, v in ZONE_FOOTPRINTS.for_map(state.map_id or 0).items()},
                "db_rows_after": db_rows(),
            }
            C.write_json(EVIDENCE_SHAPE_PATH(out_path), {"route": "POST /api/v1/builder/check-zone",
                                                      "request_rect": [a["x"], a["z"], b["x"], b["z"]],
                                                      "response_data": raw})
            rec["occupancy_after_survey"] = occupancy_rec(state)
            rec["farms_after_survey"] = analyse(state)
            chosen = next((c for c in state.candidates if c.name.startswith("farm") and c.valid and c.cells), None)
            if chosen is not None:
                refined = await refine_farm_candidate(executor, chosen, map_id=state.map_id or 0,
                                                      tick=state.game_tick)
                rec["steps"]["refine_chosen"] = {"name": chosen.name, "rect_before": rect_of(chosen.cells),
                                                 "valid_after": refined.valid, "reasons_after": refined.reasons,
                                                 "rect_after": rect_of(refined.cells or []),
                                                 "check_zone_data": executor.last_response_data}
                state = await observe()
                state.candidates = [refined if c.name == refined.name else c for c in state.candidates]
            await route_and_create(state, "create_farm")
            state = await observe()
            rec["occupancy_end"] = occupancy_rec(state)
            rec["db_rows_end"] = db_rows()
        else:
            rec["footprints_at_start"] = {"memory": len(ZONE_FOOTPRINTS), "db_rows": db_rows()}
            occ = occupancy_rec(state)
            occ["reloaded_rows"] = ZONE_FOOTPRINTS.last_reload_count
            rec["occupancy_reloaded"] = occ
            rec["farms_with_persisted"] = analyse(state)
            rec["farms_with_persisted_grid"] = analyse(state, grid_terrain) if grid_terrain is not None else None
            created = C.read_json(Path(ns.create_json)) if ns.create_json else None
            created_body = ((created or {}).get("steps", {}).get("create_farm") or {}).get("wire_body")
            decisions: dict[str, Any] = {}
            if created_body:
                decisions["created_rect_again"] = growing_rect_refusal(state, created_body)
            grid_farm = next((f for f in (rec["farms_with_persisted_grid"] or rec["farms_with_persisted"])
                              if f["valid"]), None)
            if grid_farm is not None:
                body = {"map_id": state.map_id or 0,
                        "point_a": {"x": grid_farm["rect"][0], "y": 0, "z": grid_farm["rect"][1]},
                        "point_b": {"x": grid_farm["rect"][2], "y": 0, "z": grid_farm["rect"][3]},
                        "plant_def": "Plant_Rice"}
                decisions["next_farm_with_persisted"] = growing_rect_refusal(state, body)
                decisions["next_farm_body"] = body
            store = ledger
            snapshot = {"identity": ZONE_FOOTPRINTS.identity}
            ZONE_FOOTPRINTS.clear()
            cf_rects, cf_unplaced = zone_occupancy(state)
            decisions["without_persisted"] = {"footprint_rects": [list(r) for r in cf_rects],
                                              "unplaced_cells": cf_unplaced}
            if created_body:
                decisions["without_persisted"]["created_rect_again"] = growing_rect_refusal(state, created_body)
            if "next_farm_body" in decisions:
                decisions["without_persisted"]["next_farm"] = growing_rect_refusal(state, decisions["next_farm_body"])
            decisions["refusal_code"] = GROWING_ZONE_REFUSAL
            ZONE_FOOTPRINTS.attach_store(store)
            ZONE_FOOTPRINTS.sync(snapshot["identity"])
            decisions["restored_rows"] = ZONE_FOOTPRINTS.last_reload_count
            rec["second_admission"] = decisions
            if rec["farms_with_persisted_grid"] is not None:
                analyse(state, grid_terrain)
            else:
                analyse(state)
            await route_and_create(state, "second_farm")
            state = await observe()
            rec["occupancy_end"] = occupancy_rec(state)
            rec["db_rows_end"] = db_rows()
        rec["zones_after"] = zone_rows(state)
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
    print(json.dumps({"phase": ns.phase, "result": rec.get("result"), "error": rec.get("error")}, default=str),
          flush=True)
    return 0


def EVIDENCE_SHAPE_PATH(out_path: Path) -> Path:  # noqa: N802
    return out_path.parent / "EVIDENCE" / "check_zone_live_response.json"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=("create", "reload"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--create-json", default=None)
    ap.add_argument("--run-id", default="food-flag-blockers")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
