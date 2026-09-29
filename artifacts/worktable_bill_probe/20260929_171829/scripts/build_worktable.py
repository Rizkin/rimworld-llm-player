"""Build one FueledStove through the controller path on a disposable copy, then save v21_base_worktable.

Legitimate path only (no allowlist change, no new mutation, no dev mode, no spawning):
  - every write goes through rimplayer.executor.ActionExecutor with existing allowlisted semantics:
    zone_validate (POST /api/v1/builder/check-zone, read-only site check), set_work_priority,
    blueprint_place (POST /api/v1/builder/blueprint -> GenConstruct.PlaceBlueprintForBuild, a normal
    player blueprint; VERIFIED_BINARY, see EVIDENCE/il_rimapi_builder_blueprint.txt), save_game
    (rimplayer.saves.SaveManager.save, the mechanism used for v21_base_manualprio).
  - colonists haul the steel and build the stove at normal game speed (speed 3 set by tps_probe.py).
  - proof of the building = the documented read GET /api/v1/map/work-tables (row with the stove def),
    plus GET /api/v1/map/buildings.

FueledStove (Core ThingDef): 3x1, Steel 80, WorkToBuild 2000, no research prerequisite, interaction cell
(0,0,-1). The base save has 4 WoodLog (a campfire needs 20) and 1170 Steel, so the stove is the only
buildable cooking table. Construction priority is raised to 1 for colonists at 0 while building and
restored to the exact prior value before the save, so v21_base_worktable keeps manualprio's priorities.

Usage: build_worktable.py --out OUT_JSON --target v21_base_worktable [--build-s 280] [--run-id ID]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "scripts" / "night_run"))
import common as C  # noqa: E402
import logic as L  # noqa: E402

sys.path.insert(0, str(REPO / "src"))

SOURCE = "worktable_build_probe"
STOVE = "FueledStove"
WORK = "Construction"
BUILD_PRIORITY = 1
SOIL_TOKENS = ("soil", "gravel", "moss", "dirt")
MAX_SITE_CHECKS = 6


def _pos(row: Any) -> tuple[int, int] | None:
    if not isinstance(row, dict):
        return None
    p = row.get("position")
    if not isinstance(p, dict):
        p = row
    x, z = p.get("x"), p.get("z")
    if isinstance(x, int) and isinstance(z, int):
        return x, z
    return None


def _def(row: Any) -> str:
    if not isinstance(row, dict):
        return ""
    return str(row.get("def_name") or row.get("thing_def") or row.get("def") or "")


def _id(row: Any) -> int | None:
    if not isinstance(row, dict):
        return None
    for k in ("id", "thing_id", "building_id"):
        v = row.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def stove_cells(x: int, z: int) -> list[tuple[int, int]]:
    """Footprint (3x1 centred on x at rotation 0) plus the interaction cell south of the centre."""
    return [(x - 1, z), (x, z), (x + 1, z), (x, z - 1)]


def pick_sites(grid: list[list[str]], blocked: set[tuple[int, int]], centre: tuple[int, int],
               size: tuple[int, int], r_min: int = 4, r_max: int = 16) -> list[tuple[int, int]]:
    """Ring search around the colonist centre. Without a decoded grid, terrain is left to check-zone."""
    width, height = size
    cx, cz = centre
    found: list[tuple[int, int, int]] = []
    for z in range(max(2, cz - r_max), min(height - 2, cz + r_max + 1)):
        for x in range(max(2, cx - r_max), min(width - 2, cx + r_max + 1)):
            d = abs(x - cx) + abs(z - cz)
            if d < r_min or d > r_max:
                continue
            if grid and any(not any(t in grid[cz_][cx_].lower() for t in SOIL_TOKENS)
                            for cx_, cz_ in stove_cells(x, z)):
                continue
            box = {(bx, bz) for bx in range(x - 2, x + 3) for bz in range(z - 2, z + 2)}
            if box & blocked:
                continue
            found.append((d, x, z))
    found.sort()
    return [(x, z) for _, x, z in found]


def check_zone_clear(payload: Any) -> bool:
    """Clear under either shape: bundled docs {can_create, occupied_cells, out_of_bounds_cells} or the
    VERIFIED_BINARY CheckZoneResultDto {can_build, issues{terrain, ores, buildings, zones}}."""
    data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
    if not isinstance(data, dict):
        return False
    low = {str(k).lower(): v for k, v in data.items()}
    issues = low.get("issues")
    if low.get("can_build", low.get("canbuild")) is True and isinstance(issues, dict):
        return all(not v for v in issues.values())
    if low.get("can_create") is True:
        return not int(low.get("occupied_cells") or 0) and not int(low.get("out_of_bounds_cells") or 0)
    return False


def terrain_shape(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {"type": type(data).__name__}
    out: dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, list):
            out[k] = {"type": "list", "len": len(v), "head": v[:8]}
        elif isinstance(v, str):
            out[k] = {"type": "str", "len": len(v), "head": v[:40]}
        else:
            out[k] = {"type": type(v).__name__, "value": v if isinstance(v, (int, float, bool)) else None}
    return out


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.cli import _runtime
    from rimplayer.config import get_settings
    from rimplayer.farm import decode_terrain_grid, rect_is_clear, validate_growing_rect
    from rimplayer.intents import intent
    from rimplayer.models import ActionClass, Priority
    from rimplayer.work_policy import work_priority_readback

    out_path = Path(ns.out).resolve()
    rec: dict[str, Any] = {"schema": "WORKTABLE_BUILD_V1", "started_utc": C.utc(), "source": SOURCE,
                           "stove_def": STOVE, "target_save": ns.target, "writes": []}
    if not os.environ.get("RIMPLAYER_DB"):
        rec["blocker"] = "RIMPLAYER_DB not set"
        C.write_json(out_path, rec)
        return 2
    target_path = C.isolated_save_path(ns.target)
    if ns.target in C.BASE_SAVES or ns.target in C.PROTECTED_SAVES:
        rec["blocker"] = "target is an existing base/protected save"
        C.write_json(out_path, rec)
        return 2
    if target_path.exists() or any(C.SAVES.glob(f"{ns.target}*.rws")):
        rec["blocker"] = "target save already exists; never overwrite"
        C.write_json(out_path, rec)
        return 2

    settings = get_settings()
    transport, ledger, observer, executor, _lc, saves, _wd, _an = _runtime(settings)
    executor.context.run_id = ns.run_id
    executor.context.pause_allowed = False
    t_start = time.monotonic()

    async def get(route: str, query: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
        res = await transport.request("GET", route, query=query or None, timeout=timeout, max_read_retries=0,
                                      lifecycle=True, quiet_network=True)
        data = res.envelope.data if (res.ok and res.envelope) else None
        return {"route": route, "query": query or {}, "ok": bool(res.ok),
                "error": None if res.ok else (res.raw_text or "")[:300], "data": data}

    async def tick() -> int:
        g = await get("/api/v1/game/state")
        return int((g["data"] or {}).get("game_tick") or 0) if isinstance(g["data"], dict) else 0

    async def write(kind: str, args: dict[str, Any], key: str, action_class: Any) -> dict[str, Any]:
        it = intent(source=SOURCE, priority=Priority.P6_DAY0, kind=kind, semantic=kind, args=args,
                    created_game_tick=await tick(), action_class=action_class,
                    idempotency_key=f"{ns.run_id}:{key}")
        executor.last_outcome = None
        executor.last_response_data = None
        executor.last_api_error = None
        result = await executor.execute(it)
        outcome = executor.last_outcome
        row = {"utc": C.utc(), "kind": kind, "args": args, "result": result.value,
               "outcome_class": outcome.value if outcome is not None else None,
               "api_error": executor.last_api_error, "response_data": executor.last_response_data,
               "via": "ActionExecutor"}
        rec["writes"].append(row)
        return row

    async def work_tables() -> dict[str, Any]:
        wt = await get("/api/v1/map/work-tables", {"map_id": 0})
        rows = [r for r in wt["data"] if isinstance(r, dict)] if isinstance(wt["data"], list) else []
        return {"ok": wt["ok"], "error": wt["error"], "rows": rows}

    raised: list[dict[str, Any]] = []
    try:
        await observer.poll_strategic(force=True, lifecycle=True)
        await observer.world_cache.ensure(observer.state.map_id, observer.state.starting_tile)
        await observer.poll_fast(lifecycle=True)
        await observer.poll_construction(lifecycle=True)
        state = observer.state
        rec["tick_start"] = await tick()
        rec["work_tables_before"] = await work_tables()
        if any(_def(r) == STOVE for r in rec["work_tables_before"]["rows"]):
            rec["result"] = "STOVE_ALREADY_PRESENT"
            return 0

        terrain = await get("/api/v1/map/terrain", {"map_id": 0}, timeout=30.0)
        grid = decode_terrain_grid(terrain["data"])
        rec["terrain_read"] = {"ok": terrain["ok"], "error": terrain["error"], "decoded": bool(grid),
                               "shape": terrain_shape(terrain["data"])}
        maps = await get("/api/v1/maps")
        size = (0, 0)
        for m in maps["data"] if isinstance(maps["data"], list) else []:
            if isinstance(m, dict) and m.get("id", 0) == 0:
                sz = m.get("size") if isinstance(m.get("size"), dict) else m
                size = (int(sz.get("x") or sz.get("width") or 0), int(sz.get("z") or sz.get("height") or 0))
        size_source = "maps"
        if grid:
            size, size_source = (len(grid[0]), len(grid)), "terrain grid"
        elif isinstance(terrain["data"], dict) and terrain["data"].get("width") and terrain["data"].get("height"):
            size, size_source = (int(terrain["data"]["width"]), int(terrain["data"]["height"])), "terrain width/height"
        if size[0] <= 0 or size[1] <= 0:
            seen = [p for p in (_pos(r) for r in [*state.buildings, *(state.things or [])]) if p is not None]
            if seen:
                # Lower bound only: every read thing is inside the map; RIMAPI skips out-of-bounds cells.
                size = (max(p[0] for p in seen) + 1, max(p[1] for p in seen) + 1)
                size_source = "max observed thing position"
        rec["map_size"] = {"x": size[0], "z": size[1], "source": size_source,
                           "maps_row": (maps["data"] or [None])[0] if isinstance(maps["data"], list) else maps["data"]}
        if size[0] <= 0 or size[1] <= 0:
            rec["result"] = "NO_MAP_SIZE"
            return 0
        colonists = [p for p in state.living() if _pos(p) is not None]
        if not colonists:
            rec["result"] = "NO_COLONIST_POSITIONS"
            return 0
        xs = [_pos(p)[0] for p in colonists]  # type: ignore[index]
        zs = [_pos(p)[1] for p in colonists]  # type: ignore[index]
        centre = (round(sum(xs) / len(xs)), round(sum(zs) / len(zs)))
        blocked: set[tuple[int, int]] = set()
        for row in [*state.buildings, *(state.things or []), *state.pawns]:
            p = _pos(row)
            if p is not None:
                blocked.add(p)
        sites = pick_sites(grid, blocked, centre, size)
        rec["site_selection"] = {"colonist_centre": {"x": centre[0], "z": centre[1]},
                                 "blocked_cells": len(blocked), "buildings": len(state.buildings),
                                 "things": len(state.things or []), "candidates": len(sites),
                                 "terrain_filter": "decoded grid" if grid else "none (check-zone issues only)"}
        chosen: tuple[int, int] | None = None
        checks: list[dict[str, Any]] = []
        for attempt, (x, z) in enumerate(sites[:MAX_SITE_CHECKS]):
            await validate_growing_rect(executor, map_id=0, point_a={"x": x - 1, "y": 0, "z": z - 1},
                                        point_b={"x": x + 1, "y": 0, "z": z}, tick=await tick(), attempt=attempt)
            raw_check = executor.last_response_data
            clear = check_zone_clear(raw_check)
            checks.append({"x": x, "z": z,
                           "terrain": [grid[cz][cx] for cx, cz in stove_cells(x, z)] if grid else None,
                           "check_zone_raw": raw_check, "farm_rect_is_clear": rect_is_clear(
                               raw_check if isinstance(raw_check, dict) else None), "clear": clear})
            if clear:
                chosen = (x, z)
                break
        rec["site_selection"]["check_zone"] = checks
        if chosen is None:
            rec["result"] = "NO_CLEAR_SITE"
            return 0
        rec["site"] = {"x": chosen[0], "y": 0, "z": chosen[1], "rotation": 0,
                       "footprint": [{"x": a, "z": b} for a, b in stove_cells(*chosen)[:3]],
                       "interaction_cell": {"x": chosen[0], "z": chosen[1] - 1}}

        detailed = await get("/api/v1/colonists/detailed")
        rec["colonists_detailed_keys"] = sorted((detailed["data"] or [{}])[0].keys()) \
            if isinstance(detailed["data"], list) and detailed["data"] else None
        prior: list[dict[str, Any]] = []
        for p in state.living():
            pid = p.get("id") or p.get("pawn_id")
            if not isinstance(pid, int):
                continue
            prior.append({"id": pid, "name": p.get("name") or p.get("label"),
                          "construction": work_priority_readback(p, WORK)})
        rec["construction_priority_before"] = prior
        for p in prior:
            if p["construction"] == 0:
                row = await write("set_work_priority", {"body": {"id": p["id"], "work": WORK,
                                                                  "priority": BUILD_PRIORITY}},
                                  f"wp-raise:{p['id']}", ActionClass.IMMEDIATE)
                if row["result"] in {"SUCCESS", "ALREADY_SATISFIED"}:
                    raised.append(p)
        rec["construction_raised"] = [p["id"] for p in raised]

        body = {"map_id": 0, "position": {"x": chosen[0], "y": 0, "z": chosen[1]},
                "blueprint": {"width": 3, "height": 1, "floors": [],
                              "buildings": [{"def_name": STOVE, "rel_x": 0, "rel_z": 0, "rotation": 0}]}}
        bp = await write("blueprint_place", {"body": body}, "stove-blueprint", ActionClass.DESIGNATION)
        rec["blueprint"] = bp
        await observer.poll_construction(lifecycle=True)
        rec["buildings_after_blueprint"] = [r for r in observer.state.buildings if STOVE in _def(r)]
        if bp["api_error"] or bp["result"] in {"REJECTED", "ALREADY_SATISFIED", "AUTHORIZATION_REJECTED"}:
            rec["result"] = "BLUEPRINT_NOT_PLACED"
            return 0

        deadline = time.monotonic() + ns.build_s
        progress: list[dict[str, Any]] = []
        built_row: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            await asyncio.sleep(8.0)
            wt = await work_tables()
            await observer.poll_construction(lifecycle=True)
            stove_rows = [r for r in observer.state.buildings if STOVE in _def(r)]
            progress.append({"utc": C.utc(), "tick": await tick(), "work_tables_ok": wt["ok"],
                             "work_table_defs": [_def(r) for r in wt["rows"]],
                             "stove_building_rows": [{k: r.get(k) for k in ("id", "def_name", "is_blueprint",
                                                                             "position") if k in r}
                                                     for r in stove_rows]})
            built_row = next((r for r in wt["rows"] if _def(r) == STOVE), None)
            if built_row is not None:
                break
        rec["build_progress"] = progress
        rec["build_wall_s"] = round(time.monotonic() - (deadline - ns.build_s), 1)
        if built_row is None:
            rec["result"] = "NOT_BUILT_IN_BUDGET"
            return 0
        building_id = _id(built_row)
        rec["work_table_row_raw"] = built_row
        rec["work_tables_after"] = await work_tables()
        rec["building_row_raw"] = next((r for r in observer.state.buildings if _def(r) == STOVE), None)
        if building_id is not None:
            rec["recipes_read"] = await get("/api/v1/buildings/recipes", {"building_id": building_id})
            rec["bills_read"] = await get("/api/v1/buildings/bills", {"building_id": building_id})

        for p in raised:
            await write("set_work_priority", {"body": {"id": p["id"], "work": WORK, "priority": p["construction"]}},
                        f"wp-restore:{p['id']}", ActionClass.IMMEDIATE)
        restored_pending = list(raised)
        raised = []
        await observer.poll_strategic(force=True, lifecycle=True)
        rec["construction_priority_after_restore"] = [
            {"id": p["id"], "construction": work_priority_readback(observer.state.pawn(p["id"]), WORK)}
            for p in prior]
        rec["priorities_restored"] = all(
            work_priority_readback(observer.state.pawn(p["id"]), WORK) == p["construction"]
            for p in restored_pending)
        if not rec["priorities_restored"]:
            rec["result"] = "PRIORITY_RESTORE_NOT_VERIFIED"
            return 0

        if target_path.exists() or any(C.SAVES.glob(f"{ns.target}*.rws")):
            rec["result"] = "TARGET_APPEARED_REFUSING_SAVE"
            return 0
        save_tick = await tick()
        rec["tick_before_save"] = save_tick
        saved = await saves.save(executor, save_tick, ns.target, timeout=60.0)
        rec["save"] = {"via": "ActionExecutor(SaveManager.save)", "returned": saved,
                       "path": str(target_path.relative_to(REPO)) if target_path.is_file() else None}
        if saved != ns.target or not target_path.is_file():
            rec["result"] = "SAVE_NOT_VERIFIED"
            return 0
        text = target_path.read_text(encoding="utf-8", errors="replace")
        rec["save"].update({
            "sha256": C.sha256_file(target_path),
            "bytes": target_path.stat().st_size,
            "worktable_defs_in_save": L.worktable_defs_in_save(target_path.read_bytes()),
            "use_work_priorities": re.findall(r"<useWorkPriorities>(\w+)</useWorkPriorities>", text),
        })
        rec["result"] = "BUILT_AND_SAVED"
    except Exception as exc:  # noqa: BLE001
        rec["result"] = "HARNESS_ERROR"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        for p in raised:
            try:
                await write("set_work_priority", {"body": {"id": p["id"], "work": WORK,
                                                            "priority": p["construction"]}},
                            f"wp-restore-finally:{p['id']}", ActionClass.IMMEDIATE)
            except Exception as exc:  # noqa: BLE001
                rec.setdefault("restore_errors", []).append(f"{type(exc).__name__}: {exc}")
        rec["probe_wall_s"] = round(time.monotonic() - t_start, 1)
        rec["finished_utc"] = C.utc()
        C.write_json(out_path, rec)
        try:
            await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
        ledger.close()
    print(json.dumps({k: rec.get(k) for k in ("result", "site", "build_wall_s", "save")}, default=str), flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--build-s", type=float, default=280.0)
    ap.add_argument("--run-id", default="worktable-build")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
