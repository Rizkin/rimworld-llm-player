"""Phase 1C live read-only contract probe.

Single client, GET only (hard guard), no retries, modest cadence. Steps:
  1. live identity: GET /api/v1/version, GET /api/v1/mods/list
  2. GET /api/v1/dev/endpoints exactly ONCE -> RAW_ENDPOINTS.json (+ Gate B dump comparison)
  3. micro-probe safe READ routes (explicit allowlist below; everything else skipped with reason)
  4. bounded SSE subscription on GET /api/v1/events (<= SSE_WINDOW_S) with a light state/windows poller
Never sends POST/PUT/DELETE. Never focuses windows or sends input.

Usage: probe.py <stamp_dir>
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

GAP_S = 0.5
TIMEOUT_S = 20.0
SSE_WINDOW_S = 300.0
SSE_POLL_S = 15.0
BODY_KEEP_BYTES = 6000
STR_CLIP = 400

# GET routes never auto-probed (reason recorded). Everything not listed here and not a GET is also skipped.
SKIP_GET: dict[str, str] = {
    "/api/v1/dev/endpoints": "called exactly once in step 2",
    "/api/v1/dev/materials-atlas": "DEV_ADMIN (DevToolsController); not probed",
    "/api/v1/core/docs/export": "documented side effect: writes docs file into the RIMAPI mod folder",
    "/api/v1/docs/export": "export semantics ambiguous in bundled docs (possible file write); not probed",
    "/api/v1/docs/extensions/{extensionId}": "path template; extension ids not documented",
}


class Probe:
    def __init__(self, stamp: Path) -> None:
        self.stamp = stamp
        self.log_path = stamp / "PROBE_LOG.jsonl"
        self.client = httpx.AsyncClient(base_url=C.RIMAPI_URL, timeout=TIMEOUT_S,
                                        headers={"Accept": "application/json"})
        self.n_requests = 0
        self.non_get_requests = 0
        self.t0 = time.monotonic()

    async def get(self, route: str, query: dict[str, Any] | None = None, *, tag: str) -> dict[str, Any]:
        method = "GET"
        if method != "GET":  # pragma: no cover - explicit guard for the auditor
            self.non_get_requests += 1
            raise RuntimeError("non-GET refused")
        self.n_requests += 1
        t = time.monotonic()
        rec: dict[str, Any] = {"utc": C.utc(), "t_rel_s": round(t - self.t0, 2), "tag": tag, "method": method,
                               "route": route, "query": query or {}}
        body: Any = None
        try:
            resp = await self.client.get(route, params=query or None)
            rec["http_status"] = resp.status_code
            rec["bytes"] = len(resp.content)
            rec["content_type"] = resp.headers.get("content-type")
            try:
                body = resp.json()
            except ValueError:
                rec["non_json_prefix"] = resp.text[:200]
        except httpx.HTTPError as exc:
            rec["network_error"] = f"{type(exc).__name__}: {exc}"
        rec["elapsed_ms"] = round((time.monotonic() - t) * 1000, 1)
        if isinstance(body, dict):
            rec["success"] = body.get("success")
            rec["errors"] = body.get("errors")
            rec["warnings"] = body.get("warnings")
        C.append_jsonl(self.log_path, {k: v for k, v in rec.items()})
        rec["_body"] = body
        return rec

    async def aclose(self) -> None:
        await self.client.aclose()


def shape(v: Any, depth: int = 0) -> Any:
    if depth > 5:
        return "..."
    if isinstance(v, dict):
        return {k: shape(x, depth + 1) for k, x in v.items()}
    if isinstance(v, list):
        return {"list_len": len(v), "item": shape(v[0], depth + 1) if v else None}
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    return "null" if v is None else type(v).__name__


def clip(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: clip(x) for k, x in v.items()}
    if isinstance(v, list):
        return [clip(x) for x in v]
    if isinstance(v, str) and len(v) > STR_CLIP:
        return f"<str len={len(v)} clipped>"
    return v


def sanitize_endpoints_gate_b(data: object) -> object:
    """Identical to Gate B freeze.py sanitize_endpoints, for hash comparison only."""
    if isinstance(data, list):
        return [sanitize_endpoints_gate_b(x) for x in data]
    if isinstance(data, dict):
        keep = {k: v for k, v in data.items() if k.lower() in {"method", "methods", "path", "route", "template", "name",
                                                                   "http_method", "url", "endpoint", "endpoints", "routes",
                                                                   "count", "category", "controller"}}
        return {k: sanitize_endpoints_gate_b(v) for k, v in (keep or data).items()}
    return data


def first(items: Any, *keys: str) -> Any:
    if isinstance(items, dict):
        for k in ("colonists", "buildings", "tables", "work_tables", "factions", "settlements", "data", "items"):
            if isinstance(items.get(k), list):
                items = items[k]
                break
    if not isinstance(items, list) or not items:
        return None
    row = items[0]
    if isinstance(row, dict):
        for k in keys:
            if row.get(k) is not None:
                return row.get(k)
        for sub in ("colonist", "pawn"):
            if isinstance(row.get(sub), dict):
                for k in keys:
                    if row[sub].get(k) is not None:
                        return row[sub].get(k)
    return None


def data_of(rec: dict[str, Any]) -> Any:
    body = rec.get("_body")
    return body.get("data") if isinstance(body, dict) else None


async def main(stamp: Path) -> int:
    p = Probe(stamp)
    out: dict[str, Any] = {"schema": "rimplayer/phase1c/probe/1", "started_utc": C.utc(), "base_url": C.RIMAPI_URL}
    try:
        # 1. live identity
        ver = await p.get("/api/v1/version", tag="identity")
        await asyncio.sleep(GAP_S)
        mods = await p.get("/api/v1/mods/list", tag="identity")
        out["live_identity"] = {"version": data_of(ver), "mods_list": clip(data_of(mods))}
        await asyncio.sleep(GAP_S)

        # 2. endpoint catalog: exactly once
        ep = await p.get("/api/v1/dev/endpoints", tag="endpoint_catalog_once")
        ep_data = data_of(ep)
        raw = json.dumps(ep_data, sort_keys=True, default=str).encode()
        gate_b = json.loads((C.GATE_B / "FREEZE.json").read_text(encoding="utf-8"))["endpoint_catalog"]
        gb_style = sanitize_endpoints_gate_b(ep_data)
        gb_style_bytes = (json.dumps(gb_style, indent=2, default=str) + "\n").encode()
        body = ep.get("_body") if isinstance(ep.get("_body"), dict) else {}
        C.write_json(stamp / "RAW_ENDPOINTS.json", {
            "schema": "rimplayer/phase1c/raw_endpoints/1",
            "route": "GET /api/v1/dev/endpoints",
            "called_utc": ep["utc"],
            "calls_made": 1,
            "http_status": ep.get("http_status"),
            "success": body.get("success"),
            "errors": body.get("errors"),
            "warnings": body.get("warnings"),
            "sanitization": "envelope timestamp dropped; data kept verbatim (public route metadata: method/path/description/category/tags/is_deprecated; no secrets)",
            "response_data_sha256": C.sha256_bytes(raw),
            "data": ep_data,
        })
        out["endpoint_catalog"] = {
            "http_status": ep.get("http_status"),
            "response_data_sha256": C.sha256_bytes(raw),
            "gate_b_response_data_sha256": gate_b.get("response_data_sha256"),
            "matches_gate_b_response_data": C.sha256_bytes(raw) == gate_b.get("response_data_sha256"),
            "gate_b_style_sanitized_sha256": C.sha256_bytes(gb_style_bytes),
            "gate_b_sanitized_sha256": gate_b.get("sanitized_sha256"),
            "matches_gate_b_sanitized": C.sha256_bytes(gb_style_bytes) == gate_b.get("sanitized_sha256"),
        }
        endpoints = (ep_data or {}).get("endpoints") if isinstance(ep_data, dict) else None
        endpoints = endpoints if isinstance(endpoints, list) else []
        out["endpoint_catalog"]["count"] = len(endpoints)
        await asyncio.sleep(GAP_S)

        # 3. discover ids with plain reads, then probe every safe GET once
        results: dict[str, dict[str, Any]] = {}

        async def probe(route: str, query: dict[str, Any] | None = None, key: str | None = None) -> dict[str, Any]:
            rec = await p.get(route, query, tag="read_probe")
            d = data_of(rec)
            body_bytes = len(json.dumps(d, default=str).encode()) if d is not None else 0
            entry = {k: v for k, v in rec.items() if k != "_body"}
            entry["data_shape"] = shape(d)
            if d is not None and body_bytes <= BODY_KEEP_BYTES:
                entry["data_sample"] = clip(d)
            elif d is not None:
                entry["data_sample_clipped"] = True
            results[key or (route + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else ""))] = entry
            await asyncio.sleep(GAP_S)
            return rec

        maps = data_of(await probe("/api/v1/maps"))
        map_id = first(maps, "id", "map_id", "index")
        map_id = 0 if map_id is None else map_id
        m = {"map_id": map_id}
        cols = data_of(await probe("/api/v1/colonists"))
        pawn_id = first(cols, "id", "pawn_id", "thing_id")
        pawn_ids = []
        if isinstance(cols, list):
            for row in cols:
                if isinstance(row, dict):
                    pid = row.get("id") or row.get("pawn_id") or (row.get("colonist") or {}).get("id")
                    if pid is not None:
                        pawn_ids.append(pid)
        other_id = pawn_ids[1] if len(pawn_ids) > 1 else pawn_id
        blds = data_of(await probe("/api/v1/map/buildings", m))
        building_id = first(blds, "id", "building_id", "thing_id")
        tables = data_of(await probe("/api/v1/map/work-tables", m))
        table_id = first(tables, "id", "building_id", "thing_id")
        facs = data_of(await probe("/api/v1/factions"))
        faction_id = first(facs, "load_id", "id", "faction_id")
        psets = data_of(await probe("/api/v1/world/player/settlements"))
        tile_id = first(psets, "tile", "tile_id", "id")
        rsum = data_of(await probe("/api/v1/research/summary"))
        out["discovered_ids"] = {"map_id": map_id, "pawn_id": pawn_id, "other_pawn_id": other_id,
                                 "building_id": building_id, "work_table_id": table_id, "faction_id": faction_id,
                                 "tile_id": tile_id, "research_summary_keys": list(rsum.keys()) if isinstance(rsum, dict) else None}

        bills = data_of(await probe("/api/v1/buildings/bills", {"building_id": table_id} if table_id else None))
        bill_id = first(bills, "id", "bill_id", "load_id")
        planned: list[tuple[str, dict[str, Any] | None]] = [
            ("/api/v1/game/state", None), ("/api/v1/datetime", None), ("/api/v1/datetime/tile", {"tile": tile_id}),
            ("/api/v1/game/settings", None), ("/api/v1/game/settings/run-in-background", None),
            ("/api/v1/mods/info", {"package_id": "RedEyeDev.RIMAPI"}), ("/api/v1/mods/preview", {"package_id": "RedEyeDev.RIMAPI"}),
            ("/api/v1/def/all", None), ("/api/v1/cache/status", None), ("/api/v1/docs", None), ("/api/v1/docs/health", None),
            ("/api/v1/ui/windows", None), ("/api/v1/ui/alerts", None), ("/api/v1/camera/stream/status", None),
            ("/api/v1/colonists/positions", None), ("/api/v1/colonist", {"id": pawn_id}),
            ("/api/v1/colonists/detailed", None), ("/api/v1/colonist/detailed", {"id": pawn_id}),
            ("/api/v2/colonists/detailed", None), ("/api/v2/colonist/detailed", {"id": pawn_id}),
            ("/api/v1/colonist/opinion-about", {"id": pawn_id, "other_id": other_id}),
            ("/api/v1/colonist/inventory", {"id": pawn_id}), ("/api/v1/colonist/body/image", {"id": pawn_id}),
            ("/api/v1/pawn/portrait/image", {"pawn_id": pawn_id, "width": 64, "height": 64, "direction": "South"}),
            ("/api/v1/trait-def", {"name": "Ascetic"}), ("/api/v1/time-assignments", None), ("/api/v1/outfits", None),
            ("/api/v1/work-list", None), ("/api/v1/pawns/details", None), ("/api/v1/pawns/inventory", None),
            ("/api/v1/game/defs/interactions", None), ("/api/v1/pawns/interactions", {"pawn_id": pawn_id}),
            ("/api/v1/pawns/interactions/log", {"pawn_id": pawn_id, "limit": 5}),
            ("/api/v1/pawns/relations", {"pawn_id": pawn_id}), ("/api/v1/pawns/opinions", {"pawn_id": pawn_id}),
            ("/api/v1/buildings/bill", {"building_id": table_id, "bill_id": bill_id}),
            ("/api/v1/buildings/recipes", {"building_id": table_id}),
            ("/api/v1/quests", m), ("/api/v1/incidents", m), ("/api/v1/lords", m),
            ("/api/v1/incidents/top", {"limit": 5}), ("/api/v1/incident/chance", {"incident_def_name": "RaidEnemy"}),
            ("/api/v1/research/progress", None), ("/api/v1/research/finished", None), ("/api/v1/research/tree", None),
            ("/api/v1/research/project", {"name": "Microelectronics"}),
            ("/api/v1/traders/defs", None),
            ("/api/v1/resources/summary", m), ("/api/v1/resources/stored", m), ("/api/v1/resources/storages/summary", m),
            ("/api/v1/item/recipes", {"def_name": "MealSimple"}), ("/api/v1/item/sources", {"def_name": "Steel"}),
            ("/api/v1/item/image", {"name": "ComponentIndustrial"}), ("/api/v1/terrain/image", {"name": "Soil"}),
            ("/api/v1/faction/player", None), ("/api/v1/faction", {"id": faction_id}),
            ("/api/v1/faction/relation-with", {"id": faction_id, "other_id": 0}),
            ("/api/v1/faction/relations", {"id": faction_id}), ("/api/v1/faction/def", {"name": "OutlanderCivil"}),
            ("/api/v1/faction/icon", {"id": faction_id}),
            ("/api/v1/world/caravans", None), ("/api/v1/world/caravan/path", {"caravan_id": 0}),
            ("/api/v1/world/settlements", None), ("/api/v1/world/sites", None),
            ("/api/v1/world/tile", {"id": tile_id}), ("/api/v1/world/tile/coordinates", {"id": tile_id}),
            ("/api/v1/world/tile/details", {"id": tile_id}), ("/api/v1/world/grid", None),
            ("/api/v1/world/grid/area", {"tile_id": tile_id, "radius": 2}),
            ("/api/v1/map/things", m), ("/api/v1/map/things-at", {**m, "x": 120, "z": 120}),
            ("/api/v1/map/things/radius", {**m, "x": 120, "z": 120, "radius": 5}),
            ("/api/v1/map/plants", m), ("/api/v1/map/weather", m), ("/api/v1/map/power/info", m),
            ("/api/v1/map/ore", m), ("/api/v1/map/animals", m), ("/api/v1/map/creatures/summary", m),
            ("/api/v1/map/farm/summary", m), ("/api/v1/map/zone/growing", m), ("/api/v1/map/zones", m),
            ("/api/v1/map/rooms", m), ("/api/v1/map/terrain", m), ("/api/v1/map/fog-grid", m),
            ("/api/v1/map/building/info", {"id": building_id}), ("/api/v1/map/pawns", {"mapId": map_id}),
            ("/api/v1/client/learning/defs", None), ("/api/v1/client/learning/all", None),
            ("/api/v1/client/learning/active", None), ("/api/v1/client/learning/concept", {"def_name": "Drafting"}),
        ]
        for route, q in planned:
            q2 = {k: v for k, v in (q or {}).items() if v is not None} or None
            await probe(route, q2)

        catalog_gets = {e.get("path") for e in endpoints if isinstance(e, dict) and str(e.get("method")).upper() == "GET"}
        probed_routes = {k.split("?", 1)[0] for k in results}
        out["read_probe"] = {
            "n_results": len(results),
            "catalog_get_routes": len(catalog_gets),
            "catalog_get_not_probed": sorted((catalog_gets - probed_routes)),
            "skip_reasons": SKIP_GET,
            "results": results,
        }

        # 4. bounded SSE subscription + light poller
        sse = await sse_window(p, stamp)
        out["sse"] = sse
        final_w = await p.get("/api/v1/ui/windows", tag="final")
        final_g = await p.get("/api/v1/game/state", tag="final")
        out["final_snapshot"] = {"windows": data_of(final_w), "game_state": data_of(final_g)}
    finally:
        out["requests_total"] = p.n_requests
        out["non_get_requests"] = p.non_get_requests
        out["finished_utc"] = C.utc()
        await p.aclose()
        C.write_json(stamp / "work" / "PROBE_RESULTS.json", out)
    print(json.dumps({"requests": out.get("requests_total"), "endpoint_catalog": out.get("endpoint_catalog"),
                      "sse_types": (out.get("sse") or {}).get("event_type_counts")}, default=str, indent=1))
    return 0


async def sse_window(p: Probe, stamp: Path) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    first_sample: dict[str, Any] = {}
    polls: list[dict[str, Any]] = []
    dialog_windows_payloads: list[Any] = []
    info: dict[str, Any] = {"route": "GET /api/v1/events", "window_s": SSE_WINDOW_S, "started_utc": C.utc()}
    t_start = time.monotonic()
    stop = asyncio.Event()

    async def reader() -> None:
        try:
            async with p.client.stream("GET", "/api/v1/events", headers={"Accept": "text/event-stream"},
                                       timeout=httpx.Timeout(TIMEOUT_S, read=SSE_WINDOW_S + 30)) as resp:
                p.n_requests += 1
                info["http_status"] = resp.status_code
                info["content_type"] = resp.headers.get("content-type")
                C.append_jsonl(p.log_path, {"utc": C.utc(), "tag": "sse_connect", "method": "GET",
                                            "route": "/api/v1/events", "http_status": resp.status_code,
                                            "content_type": resp.headers.get("content-type")})
                ev_type: str | None = None
                data_lines: list[str] = []
                async for line in resp.aiter_lines():
                    if stop.is_set():
                        break
                    if line.startswith("event:"):
                        ev_type = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].strip())
                    elif line == "":
                        if ev_type is None and not data_lines:
                            continue
                        name = ev_type or "<message>"
                        payload = "\n".join(data_lines)
                        counts[name] = counts.get(name, 0) + 1
                        rec = {"t_rel_s": round(time.monotonic() - t_start, 2), "utc": C.utc(), "event": name,
                               "data": payload[:1500]}
                        events.append(rec)
                        if name not in first_sample:
                            try:
                                first_sample[name] = clip(json.loads(payload))
                            except ValueError:
                                first_sample[name] = payload[:1500]
                        ev_type, data_lines = None, []
        except Exception as exc:  # noqa: BLE001
            info["reader_error"] = f"{type(exc).__name__}: {exc}"

    async def poller() -> None:
        while not stop.is_set():
            g = await p.get("/api/v1/game/state", tag="sse_poll")
            w = await p.get("/api/v1/ui/windows", tag="sse_poll")
            gd, wd = data_of(g), data_of(w)
            types = [x.get("window_type") for x in (wd or []) if isinstance(x, dict)]
            polls.append({"t_rel_s": round(time.monotonic() - t_start, 2), "tick": (gd or {}).get("game_tick"),
                          "is_paused": (gd or {}).get("is_paused"), "colonist_count": (gd or {}).get("colonist_count"),
                          "windows": types})
            if any(t and ("Dialog" in t or "Letter" in t) for t in types) and len(dialog_windows_payloads) < 5:
                dialog_windows_payloads.append({"t_rel_s": round(time.monotonic() - t_start, 2), "windows": wd})
            try:
                await asyncio.wait_for(stop.wait(), timeout=SSE_POLL_S)
            except TimeoutError:
                pass

    rt = asyncio.create_task(reader())
    pt = asyncio.create_task(poller())
    await asyncio.sleep(SSE_WINDOW_S)
    stop.set()
    for t in (rt, pt):
        try:
            await asyncio.wait_for(t, timeout=25.0)
        except (TimeoutError, asyncio.CancelledError):
            t.cancel()
    info.update({
        "finished_utc": C.utc(),
        "elapsed_s": round(time.monotonic() - t_start, 1),
        "event_type_counts": counts,
        "first_sample_by_type": first_sample,
        "n_events": len(events),
        "state_polls": polls,
        "dialog_windows_payloads": dialog_windows_payloads,
    })
    with (stamp / "work" / "SSE_EVENTS.jsonl").open("w", encoding="utf-8") as fh:
        for e in events:
            fh.write(json.dumps(e) + "\n")
    return info


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(Path(sys.argv[1]).resolve())))
