"""Qualify module for ``intelligence-runtime`` (P50-01).

Offline: T0–T6 + fake-loop self-check (no RIMAPI).
Live (Phase 3): BOT_DISPOSABLE_TEST attach, GameLoop-equivalent IntelligenceRuntime
hooks on a Playing colony, forced Commander + Grand refresh, intel DB rows readable,
``mutation_requests == 0``. Never survival-pack / Gate 9B / soak. Combat FROZEN.

  python -m rimplayer qualify intelligence-runtime
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rimplayer.config import Settings, get_settings
from rimplayer.dashboard.intelligence_panel import build_intelligence_panel
from rimplayer.intelligence.adapters import brief_identity_dict
from rimplayer.intelligence.collectors.world import WorldRawInputs
from rimplayer.intelligence.fixtures_runtime import (
    T0_EMPTY,
    T1_STARTUP,
    T2_STRATEGIC,
    T3_NEW_PAWN,
    T4_COMMANDER,
    T5_GRAND,
    T6_MAP_CHANGE,
    build_scenario,
    run_fake_loop_cycles,
)
from rimplayer.intelligence.runtime import IntelligenceRuntime
from rimplayer.intelligence.store import IntelligenceStore
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session
from rimplayer.observer import Observer
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache

ARTIFACT_DIR = Path("artifacts") / "pre50" / "intelligence_runtime"

# GET-only WORLD bag fillers (same set as WAVE 6 live intel). Never POST.
_WORLD_GET_ROUTES: tuple[tuple[str, dict[str, Any] | None], ...] = (
    ("/api/v1/version", None),
    ("/api/v1/mods/list", None),
    ("/api/v1/datetime", None),
    ("/api/v1/world/grid", None),
    ("/api/v1/world/player/settlements", None),
    ("/api/v1/world/settlements", None),
    ("/api/v1/world/sites", None),
    ("/api/v1/factions", None),
    ("/api/v1/world/caravans", None),
    ("/api/v1/traders/defs", None),
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )


def _liv_row(check_id: str, status: str, detail: str) -> dict[str, str]:
    return {"id": check_id, "status": status, "detail": detail}


def _map_fingerprint(state: Any, cache: WorldCache | None) -> str | None:
    if cache is not None:
        topo = getattr(cache, "topology_fingerprint", None) or getattr(
            cache, "fingerprint", None
        )
        if isinstance(topo, str) and topo.strip():
            return topo.strip()
    map_id = getattr(state, "map_id", None)
    tile = getattr(state, "starting_tile", None)
    if map_id is None and not tile:
        return None
    return f"{map_id}:{tile or ''}"


def run_offline_selfcheck(
    *,
    artifact_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """T0–T6 + fake-loop self-check. Returns summary dict (ok=True/False)."""
    out_dir = artifact_dir or ARTIFACT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    store_path = db_path or (out_dir / "intelligence_runtime_selfcheck.db")
    if store_path.exists():
        store_path.unlink()

    store = IntelligenceStore(store_path)
    runtime = IntelligenceRuntime(
        store, run_id="p50-01-offline", timeline_id="tl-offline"
    )
    checks: list[dict[str, str]] = []

    try:
        scenarios = [
            ("T0", T0_EMPTY, "on_startup_playing"),
            ("T1", T1_STARTUP, "on_startup_playing"),
            ("T2", T2_STRATEGIC, "on_strategic_poll"),
            ("T3", T3_NEW_PAWN, "on_event"),
            ("T4", T4_COMMANDER, "before_commander"),
            ("T5", T5_GRAND, "before_grand"),
            ("T6", T6_MAP_CHANGE, "on_startup_playing"),
        ]
        for label, name, hook in scenarios:
            built = build_scenario(name)
            state = built["state"]
            raw = built["raw"]
            fp = built["map_fingerprint"]
            if hook == "on_startup_playing":
                result = runtime.on_startup_playing(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            elif hook == "on_strategic_poll":
                result = runtime.on_strategic_poll(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            elif hook == "before_commander":
                result = runtime.before_commander(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            elif hook == "before_grand":
                result = runtime.before_grand(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            else:
                from rimplayer.intelligence.models.persistence import RefreshTrigger

                result = runtime.on_event(
                    state,
                    [RefreshTrigger.NEW_PAWN],
                    raw=raw,
                    map_fingerprint=fp,
                    bundle=built.get("bundle"),
                )
            status = "PASS" if result.intelligence_snapshot_id else "FAIL"
            checks.append(
                {
                    "id": label,
                    "status": status,
                    "detail": (
                        f"class={result.refresh_class} "
                        f"domains={len(result.plan.domains)} "
                        f"rows={result.rows_written}"
                    ),
                }
            )

        loop = run_fake_loop_cycles(runtime, cycles=12)
        checks.append(
            {
                "id": "FAKE_LOOP",
                "status": "PASS" if loop["ok"] else "FAIL",
                "detail": (
                    f"cycles={loop['cycles']} deltas={loop['delta_count']} "
                    f"rows={loop['rows_written']}"
                ),
            }
        )

        grand = runtime.grand_brief(planner_tick=10_000_000)
        commander = runtime.commander_brief(planner_tick=10_000_000)
        checks.append(
            {
                "id": "BRIEFS",
                "status": "PASS" if grand.intelligence_snapshot_id else "FAIL",
                "detail": json.dumps(
                    {
                        "grand": brief_identity_dict(grand),
                        "commander": brief_identity_dict(commander),
                    },
                    default=str,
                )[:240],
            }
        )

        schema_ok = store.schema_version() >= 2
        checks.append(
            {
                "id": "SCHEMA_V2",
                "status": "PASS" if schema_ok else "FAIL",
                "detail": f"schema_version={store.schema_version()}",
            }
        )

        hard_fail = any(c["status"] == "FAIL" for c in checks)
        summary: dict[str, Any] = {
            "ok": not hard_fail,
            "suite": "qualify_intelligence_runtime",
            "mode": "OFFLINE_SELFCHECK",
            "started_at": _now(),
            "store_path": str(store_path),
            "checks": checks,
            "perf": runtime.perf.snapshot(),
            "live_rimapi": False,
            "mutations": 0,
            "gate9b_touched": False,
            "result": "OFFLINE_PASS" if not hard_fail else "OFFLINE_FAIL",
        }
        _write_json(out_dir / "OFFLINE_SELFCHECK.json", summary)
        return summary
    finally:
        store.close()


async def run_live_intelligence_runtime_qualify(settings: Settings) -> dict[str, Any]:
    """Live Phase 3: GameLoop-equivalent intel hooks, 0 mutations, minutes-scale."""
    from rimplayer.qualification.intelligence import resolve_reachable_base_url

    out_dir = ARTIFACT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    run_stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"p50-01-live-{run_stamp}"
    timeline_id = f"p50-01-tl-{run_stamp}"
    started = time.perf_counter()

    summary: dict[str, Any] = {
        "ok": False,
        "suite": "qualify_intelligence_runtime",
        "mode": "LIVE",
        "run_id": run_id,
        "timeline_id": timeline_id,
        "started_at": _now(),
        "liv": [],
        "mutations": 0,
        "intelligence_mutations": 0,
        "gate9b_touched": False,
        "soak_started": False,
        "survival_pack_touched": False,
        "combat_touched": False,
        "normal_profile_touched": False,
        "gameloop_path": "IntelligenceRuntime hooks identical to loop.py SCR-P50-01",
        "result": "NOT_RUN",
        "block_reason": None,
    }

    savedata = settings.rimworld_savedata_dir
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        summary["result"] = "BLOCKED"
        summary["block_reason"] = "refusing normal Ludeon profile"
        summary["connectivity"] = {"savedata": str(savedata)}
        _write_json(out_dir / "LIVE_RUNTIME_QUALIFY.json", summary)
        return summary

    bot_ok = is_bot_disposable_session(savedata)
    summary["bot_disposable"] = bot_ok
    summary["savedata"] = str(savedata.resolve())
    if not bot_ok:
        summary["result"] = "BLOCKED"
        summary["block_reason"] = (
            "isolated session_provenance=BOT_DISPOSABLE_TEST missing under "
            f"{savedata}"
        )
        _write_json(out_dir / "LIVE_RUNTIME_QUALIFY.json", summary)
        return summary

    connectivity = await resolve_reachable_base_url(settings)
    summary["connectivity"] = connectivity
    if not connectivity.get("reachable"):
        summary["result"] = "BLOCKED"
        summary["block_reason"] = (
            "RIMAPI unreachable on all candidates "
            f"(configured={settings.rimapi_url})"
        )
        summary["liv"] = [
            _liv_row("RT001", "NOT_RUN", "Playing map not reached — RIMAPI unreachable"),
            _liv_row("RT002", "NOT_RUN", "startup intelligence not persisted"),
            _liv_row("RT003", "NOT_RUN", "Commander refresh not run"),
            _liv_row("RT004", "NOT_RUN", "Grand refresh not run"),
            _liv_row("RT005", "NOT_RUN", "intel DB / dashboard panel not read"),
            _liv_row("RT006", "PASS", "0 mutations attempted (no transport opened)"),
        ]
        _write_json(out_dir / "LIVE_RUNTIME_QUALIFY.json", summary)
        return summary

    base_url = str(connectivity["working_base_url"])
    transport = Transport(base_url, timeout=30.0)
    transport.block_mutations = True
    transport.reset_request_stats()
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)

    # Dedicated live DB under artifacts (never overwrite production intelligence.db).
    store_path = out_dir / f"intelligence_runtime_live_{run_stamp}.db"
    if store_path.exists():
        store_path.unlink()
    store = IntelligenceStore(store_path)
    runtime = IntelligenceRuntime(store, run_id=run_id, timeline_id=timeline_id)

    hook_results: dict[str, Any] = {}

    try:
        playable = await observer.wait_until_playable(
            timeout=30.0,
            lifecycle=False,
            raise_on_timeout=False,
        )
        if not playable:
            summary["result"] = "BLOCKED"
            summary["block_reason"] = (
                "RimWorld reachable but not Playing with a home map within 30s"
            )
            summary["liv"].append(
                _liv_row("RT001", "FAIL", "map did not stabilize / not Playing")
            )
            summary["mutations"] = int(transport.mutation_requests)
            _write_json(out_dir / "LIVE_RUNTIME_QUALIFY.json", summary)
            return summary

        await observer.poll_config(lifecycle=False)
        await observer.poll_fast(lifecycle=False)
        await observer.poll_strategic(force=True, lifecycle=False)
        await cache.ensure(observer.state.map_id, observer.state.starting_tile)

        # Fill WORLD bags with GET-only probes (Observer strategic set is map-local).
        world_probe: dict[str, Any] = {
            "captured_at": _now(),
            "base_url": base_url,
            "map_id": observer.state.map_id,
            "routes": {},
        }
        raw_strategic = dict(observer.state.raw_strategic or {})
        raw_fast = dict(observer.state.raw_fast or {})
        for route, query in _WORLD_GET_ROUTES:
            result = await transport.request(
                "GET", route, query=query, max_read_retries=0
            )
            data = result.envelope.data if result.envelope else None
            world_probe["routes"][route] = {
                "ok": result.ok,
                "http_status": result.http_status,
                "category": (
                    result.category.value
                    if hasattr(result.category, "value")
                    else str(result.category)
                ),
            }
            if result.ok and data is not None:
                if route in {
                    "/api/v1/version",
                    "/api/v1/mods/list",
                    "/api/v1/datetime",
                }:
                    raw_fast[route] = data
                else:
                    raw_strategic[route] = data
        quests = await transport.request(
            "GET",
            "/api/v1/quests",
            query={"map_id": int(observer.state.map_id or 0)},
            max_read_retries=0,
        )
        world_probe["routes"]["/api/v1/quests"] = {
            "ok": quests.ok,
            "http_status": quests.http_status,
        }
        if quests.ok and quests.envelope and quests.envelope.data is not None:
            raw_strategic["/api/v1/quests"] = quests.envelope.data
        observer.state.raw_fast = raw_fast
        observer.state.raw_strategic = raw_strategic

        state = observer.state
        fp = _map_fingerprint(state, cache)
        raw = WorldRawInputs.from_colony_state(state, cache)
        # GameLoop SCR-P50-01 sequence: startup → strategic poll → forced Commander → Grand.
        startup = runtime.on_startup_playing(
            state, cache=cache, raw=raw, map_fingerprint=fp
        )
        if startup.world is not None:
            state.world = startup.world
            observer.state.world = startup.world
        hook_results["startup"] = {
            "refresh_class": str(startup.refresh_class),
            "snapshot_id": startup.intelligence_snapshot_id,
            "rows_written": startup.rows_written,
            "elapsed_ms": startup.elapsed_ms,
            "notes": list(startup.notes)[:8],
        }

        await observer.poll_strategic(force=True, lifecycle=False)
        state = observer.state
        raw = WorldRawInputs.from_colony_state(state, cache)
        strategic = runtime.on_strategic_poll(
            state, cache=cache, raw=raw, map_fingerprint=fp
        )
        if strategic.world is not None:
            state.world = strategic.world
            observer.state.world = strategic.world
        hook_results["strategic_poll"] = {
            "refresh_class": str(strategic.refresh_class),
            "snapshot_id": strategic.intelligence_snapshot_id,
            "rows_written": strategic.rows_written,
            "elapsed_ms": strategic.elapsed_ms,
        }

        commander = runtime.before_commander(
            state, cache=cache, raw=raw, map_fingerprint=fp
        )
        if commander.world is not None:
            state.world = commander.world
            observer.state.world = commander.world
        runtime.mark_epoch(int(state.game_tick or 0))
        hook_results["commander"] = {
            "refresh_class": str(commander.refresh_class),
            "snapshot_id": commander.intelligence_snapshot_id,
            "rows_written": commander.rows_written,
            "elapsed_ms": commander.elapsed_ms,
        }

        grand = runtime.before_grand(
            state, cache=cache, raw=raw, map_fingerprint=fp
        )
        if grand.world is not None:
            state.world = grand.world
            observer.state.world = grand.world
        hook_results["grand"] = {
            "refresh_class": str(grand.refresh_class),
            "snapshot_id": grand.intelligence_snapshot_id,
            "rows_written": grand.rows_written,
            "elapsed_ms": grand.elapsed_ms,
        }

        planner_tick = int(state.game_tick or 0) + 1
        grand_brief = runtime.grand_brief(planner_tick=planner_tick)
        commander_brief = runtime.commander_brief(planner_tick=planner_tick)

        snap_rows = store.count_rows("intelligence_snapshots")
        world_rows = store.count_rows("world_dossiers")
        synth_rows = store.count_rows("strategic_synthesis")
        delta_rows = store.count_rows("strategic_deltas")
        panel = build_intelligence_panel(store_path, run_id=run_id)

        mutations = int(transport.mutation_requests)
        summary["mutations"] = mutations
        summary["intelligence_mutations"] = mutations
        summary["base_url"] = base_url
        summary["host"] = urlparse(base_url).hostname
        summary["game_tick"] = state.game_tick
        summary["day"] = state.day
        summary["map_id"] = state.map_id
        summary["population"] = (
            state.derived.living_colonists if state.derived else None
        )
        summary["store_path"] = str(store_path)
        summary["hook_results"] = hook_results
        summary["row_counts"] = {
            "intelligence_snapshots": snap_rows,
            "world_dossiers": world_rows,
            "strategic_synthesis": synth_rows,
            "strategic_deltas": delta_rows,
        }
        summary["briefs"] = {
            "grand": brief_identity_dict(grand_brief),
            "commander": brief_identity_dict(commander_brief),
        }
        summary["panel"] = {
            "present": bool(panel.present),
            "status": getattr(panel, "status", None),
            "store_reachable": getattr(panel, "store_reachable", None),
        }
        summary["world_probe"] = world_probe
        summary["route_counts"] = dict(transport.route_counts)
        summary["wall_seconds"] = round(time.perf_counter() - started, 3)
        summary["perf"] = runtime.perf.snapshot()

        world_loaded = state.world is not None or world_rows > 0
        liv = [
            _liv_row(
                "RT001",
                "PASS" if playable and int(state.game_tick or 0) > 0 else "FAIL",
                (
                    f"Playing map_id={state.map_id} tick={state.game_tick} "
                    f"pop={summary['population']} world_loaded={world_loaded}"
                ),
            ),
            _liv_row(
                "RT002",
                "PASS"
                if startup.intelligence_snapshot_id and snap_rows > 0
                else "FAIL",
                (
                    f"startup snapshot={startup.intelligence_snapshot_id} "
                    f"rows_written={startup.rows_written} "
                    f"snapshots_table={snap_rows}"
                ),
            ),
            _liv_row(
                "RT003",
                "PASS" if commander.intelligence_snapshot_id else "FAIL",
                (
                    f"forced COMMANDER_REFRESH snapshot="
                    f"{commander.intelligence_snapshot_id} "
                    f"rows={commander.rows_written}"
                ),
            ),
            _liv_row(
                "RT004",
                "PASS" if grand.intelligence_snapshot_id else "FAIL",
                (
                    f"forced GRAND_REFRESH snapshot={grand.intelligence_snapshot_id} "
                    f"rows={grand.rows_written}"
                ),
            ),
            _liv_row(
                "RT005",
                "PASS" if panel.present and snap_rows > 0 else "FAIL",
                (
                    f"panel.present={panel.present} status={panel.status} "
                    f"snapshots={snap_rows} world={world_rows} "
                    f"synth={synth_rows} deltas={delta_rows}"
                ),
            ),
            _liv_row(
                "RT006",
                "PASS" if mutations == 0 else "FAIL",
                f"mutation_requests={mutations} block_mutations=True "
                f"intelligence_mutations={mutations}",
            ),
        ]
        summary["liv"] = liv

        hard_fail = any(row["status"] == "FAIL" for row in liv)
        if mutations != 0:
            summary["result"] = "FAIL"
            summary["ok"] = False
            summary["block_reason"] = f"mutations={mutations} (must be 0)"
        elif hard_fail:
            summary["result"] = "FAIL"
            summary["ok"] = False
        else:
            summary["result"] = "LIVE_PASS"
            summary["ok"] = True

        _write_json(out_dir / "LIVE_RUNTIME_QUALIFY.json", summary)
        _write_json(out_dir / "LIVE_WORLD_PROBE.json", world_probe)
        _write_json(
            out_dir / "LIVE_HOOK_RESULTS.json",
            {
                "run_id": run_id,
                "timeline_id": timeline_id,
                "hooks": hook_results,
                "briefs": summary["briefs"],
                "row_counts": summary["row_counts"],
            },
        )
        return summary
    finally:
        summary["mutations"] = int(transport.mutation_requests)
        summary["intelligence_mutations"] = int(transport.mutation_requests)
        store.close()
        await transport.aclose()


def write_p50_01_report(
    *,
    offline: dict[str, Any] | None,
    live: dict[str, Any],
) -> Path:
    """Write/update P50_01_REPORT.md with offline + live sections."""
    path = ARTIFACT_DIR / "P50_01_REPORT.md"
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    offline_result = (offline or {}).get("result", "see OFFLINE_SELFCHECK.json")
    live_result = live.get("result", "NOT_RUN")
    liv_lines = "\n".join(
        f"| {row.get('id')} | {row.get('status')} | {row.get('detail')} |"
        for row in (live.get("liv") or [])
    )
    conn = live.get("connectivity") or {}
    probes = "\n".join(
        f"- `{p.get('url')}`: ok={p.get('ok')} status={p.get('http_status')} "
        f"err={p.get('error_message') or ''}"
        for p in (conn.get("probes") or [])
    )
    body = f"""# P50-01 Intelligence Runtime Report

**Lane:** P50-01 INTELLIGENCE-RUNTIME  
**Updated:** {_now()}  
**Combat:** FROZEN (untouched)  
**Gate 9B / soak / survival-pack:** untouched

## Offline

- Result: `{offline_result}`
- Artifact: `artifacts/pre50/intelligence_runtime/OFFLINE_SELFCHECK.json`
- Focused tests: see Phase 2 offline gate / `P50_01_OFFLINE_REPORT.md`

## Live (Phase 3 step 1)

| Field | Value |
| --- | --- |
| result | `{live_result}` |
| ok | `{live.get("ok")}` |
| isolation | BOT_DISPOSABLE_TEST=`{live.get("bot_disposable")}` |
| savedata | `{live.get("savedata")}` |
| RIMAPI working | `{conn.get("working_base_url")}` |
| configured | `{conn.get("configured_url")}` |
| game_tick | `{live.get("game_tick")}` |
| map_id | `{live.get("map_id")}` |
| population | `{live.get("population")}` |
| mutations | **`{live.get("mutations")}`** (must be 0) |
| intelligence_mutations | **`{live.get("intelligence_mutations")}`** |
| wall_seconds | `{live.get("wall_seconds")}` |
| store_path | `{live.get("store_path")}` |
| gameloop_path | `{live.get("gameloop_path")}` |
| block_reason | `{live.get("block_reason")}` |

### Connectivity probes

{probes or "_none_"}

### Live checks

| ID | Status | Detail |
| --- | --- | --- |
{liv_lines or "| — | — | no checks |"}

### Hook results

```json
{json.dumps(live.get("hook_results") or {{}}, indent=2, default=str)}
```

### Row counts

```json
{json.dumps(live.get("row_counts") or {{}}, indent=2, default=str)}
```

### Freeze evidence

- Machine summary: `artifacts/pre50/intelligence_runtime/LIVE_RUNTIME_QUALIFY.json`
- World probe: `artifacts/pre50/intelligence_runtime/LIVE_WORLD_PROBE.json`
- Hooks: `artifacts/pre50/intelligence_runtime/LIVE_HOOK_RESULTS.json`
- FROZEN key: `p50.P50_01` → `{live_result if live_result == "LIVE_PASS" else "LIVE_FAIL / BLOCKED — see evidence"}`

## Explicit non-goals this step

- No P50-03 microchecks / survival-pack
- No P50-04 browser
- No P50-05 / soak / Gate 9B
- Combat remains FROZEN
"""
    path.write_text(body, encoding="utf-8")
    return path


def cmd_qualify_intelligence_runtime(settings: Settings | None = None) -> int:
    """CLI entry for ``qualify intelligence-runtime`` (live Phase 3 primary)."""
    cfg = settings or get_settings()
    offline: dict[str, Any] | None = None
    offline_path = ARTIFACT_DIR / "OFFLINE_SELFCHECK.json"
    if offline_path.is_file():
        try:
            offline = json.loads(offline_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            offline = None

    live = asyncio.run(run_live_intelligence_runtime_qualify(cfg))
    report = write_p50_01_report(offline=offline, live=live)
    result = live.get("result")
    print(
        f"intelligence-runtime {result} "
        f"mutations={live.get('mutations')} "
        f"ok={live.get('ok')} "
        f"artifact={ARTIFACT_DIR} "
        f"report={report}"
    )
    if live.get("block_reason"):
        print(f"block_reason={live['block_reason']}")
    if live.get("connectivity"):
        conn = live["connectivity"]
        print(
            f"rimapi reachable={conn.get('reachable')} "
            f"working={conn.get('working_base_url')}"
        )
        for probe in conn.get("probes") or []:
            print(
                f"  probe {probe.get('url')}: ok={probe.get('ok')} "
                f"status={probe.get('http_status')} "
                f"err={probe.get('error_message') or ''}"
            )
    for row in live.get("liv") or []:
        print(f"  {row['id']} {row['status']}: {row['detail']}")
    if result == "LIVE_PASS":
        return 0
    if result == "BLOCKED":
        return 2
    return 1
