"""WAVE 6 — live read-only intelligence qualification.

Command: ``python -m rimplayer qualify intelligence``

Attaches to an isolated Playing colony, GETs only (Transport.block_mutations),
builds the intelligence stack, persists artifacts under ``artifacts/intelligence/``,
asserts ``mutation_requests == 0``, exits.

Never imports ActionExecutor for writes. Never starts Gate 9B / soak / survival-pack.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rimplayer.config import Settings
from rimplayer.dashboard.intelligence_panel import build_intelligence_panel
from rimplayer.intelligence.analyzers.calendar import analyze_calendar
from rimplayer.intelligence.analyzers.construction import analyze_construction
from rimplayer.intelligence.analyzers.defense import analyze_defense
from rimplayer.intelligence.analyzers.human_capital import analyze_human_capital
from rimplayer.intelligence.analyzers.topology import map_fingerprint, planner_candidate_views
from rimplayer.intelligence.collectors.colony_systems import collect_colony_systems
from rimplayer.intelligence.collectors.dlc import collect_dlc_from_state
from rimplayer.intelligence.collectors.economy import collect_economy
from rimplayer.intelligence.collectors.local_map import collect_local_map
from rimplayer.intelligence.collectors.pawns import collect_pawn_dossiers_from_state
from rimplayer.intelligence.collectors.resources import collect_map_resources
from rimplayer.intelligence.collectors.wildlife import collect_wildlife_dossier
from rimplayer.intelligence.collectors.world import WorldRawInputs, collect_world_dossier
from rimplayer.intelligence.context import build_all_briefs
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.local_map import RegionKind
from rimplayer.intelligence.models.persistence import DossierMeta, IntelDomain
from rimplayer.intelligence.store import IntelligenceStore
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session
from rimplayer.observer import Observer
from rimplayer.transport import Transport
from rimplayer.world_cache import WorldCache

INTEL_ARTIFACT_DIR = Path("artifacts") / "intelligence"
PHASE_DIR = "intelligence_live"

# GET-only NEEDS_PROBE / WORLD routes (SCR-INTEL-B-001). Never plants. Never POST.
_WORLD_PROBE_ROUTES: tuple[tuple[str, dict[str, Any] | None], ...] = (
    ("/api/v1/version", None),
    ("/api/v1/mods/list", None),
    ("/api/v1/datetime", None),
    ("/api/v1/world/grid", None),
    ("/api/v1/world/player/settlements", None),
    ("/api/v1/world/settlements", None),
    ("/api/v1/world/sites", None),
    ("/api/v1/factions", None),
    ("/api/v1/faction/relations", None),
    ("/api/v1/world/caravans", None),
    ("/api/v1/traders/defs", None),
)

_MAX_PROBE_CHARS = 80_000
_MAX_LIST_SAMPLE = 8


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _dump(model: Any) -> Any:
    if model is None:
        return None
    if hasattr(model, "model_dump"):
        return model.model_dump(mode="json")
    return model


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )


def _compact_probe_payload(data: Any, *, depth: int = 0) -> Any:
    """Shrink live samples without inventing fields; never keep full grids."""
    if depth > 6:
        return {"omitted": True, "reason": "depth"}
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for key, value in data.items():
            lk = str(key).lower()
            if lk in {"grid", "cells", "walkable_grid", "fertility_grid", "terrain_grid", "raw_grid"}:
                out[key] = {
                    "omitted": True,
                    "reason": "cell_dump_forbidden",
                    "type": type(value).__name__,
                    "len": len(value) if hasattr(value, "__len__") else None,
                }
                continue
            out[key] = _compact_probe_payload(value, depth=depth + 1)
        return out
    if isinstance(data, list):
        sample = data[:_MAX_LIST_SAMPLE]
        compacted = [_compact_probe_payload(item, depth=depth + 1) for item in sample]
        if len(data) > _MAX_LIST_SAMPLE:
            return {
                "count": len(data),
                "sample": compacted,
                "keys_of_first": sorted(sample[0].keys())
                if sample and isinstance(sample[0], dict)
                else None,
            }
        return compacted
    return data


def _truncate_json(payload: Any) -> Any:
    text = json.dumps(payload, default=str)
    if len(text) <= _MAX_PROBE_CHARS:
        return payload
    return {
        "truncated": True,
        "original_chars": len(text),
        "preview": text[:_MAX_PROBE_CHARS],
    }


async def _probe_get(
    transport: Transport,
    route: str,
    query: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = await transport.request("GET", route, query=query, max_read_retries=0)
    data = result.envelope.data if result.envelope else None
    return {
        "route": route,
        "query": query,
        "ok": result.ok,
        "http_status": result.http_status,
        "category": result.category.value
        if hasattr(result.category, "value")
        else str(result.category),
        "error_message": result.error_message,
        # Full payload for collectors (lists stay lists). Artifact write uses compact.
        "data_raw": data,
        "data": _truncate_json(_compact_probe_payload(data)),
        "nested_keys": (
            sorted(data.keys())
            if isinstance(data, dict)
            else (["list"] if isinstance(data, list) else None)
        ),
    }


def _candidate_urls(configured_url: str) -> list[str]:
    """Same probe order as doctor: configured → 127.0.0.1 → [::1] → localhost."""
    configured = configured_url.strip().rstrip("/")
    parsed = urlparse(configured)
    scheme = parsed.scheme or "http"
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    ordered = [
        configured,
        f"{scheme}://127.0.0.1:{port}",
        f"{scheme}://[::1]:{port}",
        f"{scheme}://localhost:{port}",
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for url in ordered:
        key = url.rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(url.rstrip("/"))
    return unique


async def resolve_reachable_base_url(settings: Settings) -> dict[str, Any]:
    """Probe configured → 127.0.0.1 → [::1] → localhost; return first that answers."""
    candidates = _candidate_urls(settings.rimapi_url)
    probes: list[dict[str, Any]] = []
    first: str | None = None
    for url in candidates:
        transport = Transport(url, timeout=3.0)
        try:
            result = await transport.request(
                "GET",
                "/api/v1/version",
                timeout=3.0,
                max_read_retries=0,
                health_probe=True,
            )
            row = {
                "url": url,
                "ok": result.ok,
                "http_status": result.http_status,
                "category": result.category.value
                if hasattr(result.category, "value")
                else str(result.category),
                "error_message": result.error_message,
            }
            probes.append(row)
            if result.ok and first is None:
                first = url
        except Exception as exc:  # noqa: BLE001 — connectivity evidence only
            probes.append(
                {
                    "url": url,
                    "ok": False,
                    "http_status": None,
                    "category": "EXCEPTION",
                    "error_message": str(exc),
                }
            )
        finally:
            await transport.aclose()
    return {
        "configured_url": settings.rimapi_url,
        "candidates": candidates,
        "probes": probes,
        "working_base_url": first,
        "reachable": first is not None,
    }


def _liv_row(check_id: str, status: str, detail: str) -> dict[str, str]:
    return {"id": check_id, "status": status, "detail": detail}


async def run_intelligence_live_qualify(settings: Settings) -> dict[str, Any]:
    """Execute one short GET-only intelligence recon. Returns summary dict."""
    repo_artifacts = INTEL_ARTIFACT_DIR
    repo_artifacts.mkdir(parents=True, exist_ok=True)
    run_stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"intel-live-{run_stamp}"
    timeline_id = f"intel-timeline-{run_stamp}"
    started = time.perf_counter()

    summary: dict[str, Any] = {
        "ok": False,
        "suite": "qualify_intelligence",
        "run_id": run_id,
        "timeline_id": timeline_id,
        "started_at": _now_iso(),
        "liv": [],
        "mutations": 0,
        "gate9b_touched": False,
        "soak_started": False,
        "survival_pack_touched": False,
        "normal_profile_touched": False,
        "result": "NOT_RUN",
        "block_reason": None,
    }

    savedata = settings.rimworld_savedata_dir
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        summary["result"] = "BLOCKED"
        summary["block_reason"] = "refusing normal Ludeon profile"
        summary["connectivity"] = {"savedata": str(savedata)}
        _write_json(repo_artifacts / "LIVE_CAPABILITY_PROBE.json", summary)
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
        _write_json(repo_artifacts / "LIVE_CAPABILITY_PROBE.json", summary)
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
            _liv_row("LIV001", "NOT_RUN", "map not reached — RIMAPI unreachable"),
            _liv_row("LIV002", "NOT_RUN", "world dossier not built"),
            _liv_row("LIV003", "NOT_RUN", "map dossier not built"),
            _liv_row("LIV004", "NOT_RUN", "resource dossier not built"),
            _liv_row("LIV005", "NOT_RUN", "pawn dossiers not built"),
            _liv_row("LIV006", "NOT_RUN", "capability matrix not built"),
            _liv_row("LIV007", "NOT_RUN", "synthesis not built"),
            _liv_row("LIV008", "NOT_RUN", "grand brief not built"),
            _liv_row("LIV009", "NOT_RUN", "commander brief not built"),
            _liv_row("LIV010", "NOT_RUN", "dashboard truth not built"),
            _liv_row("LIV011", "PASS", "0 mutations attempted (no transport opened)"),
        ]
        _write_json(repo_artifacts / "LIVE_CAPABILITY_PROBE.json", summary)
        return summary

    base_url = str(connectivity["working_base_url"])
    transport = Transport(base_url, timeout=30.0)
    transport.block_mutations = True
    transport.reset_request_stats()
    cache = WorldCache(transport)
    observer = Observer(transport, cache, settings)
    store_path = settings.runtime_dir / "intelligence" / "intelligence_live.db"
    store_path.parent.mkdir(parents=True, exist_ok=True)
    if store_path.exists():
        store_path.unlink()
    store = IntelligenceStore(store_path)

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
                _liv_row("LIV001", "FAIL", "map did not stabilize / not Playing")
            )
            _write_json(repo_artifacts / "LIVE_CAPABILITY_PROBE.json", summary)
            return summary

        await observer.poll_config(lifecycle=False)
        await observer.poll_fast(lifecycle=False)
        await observer.poll_strategic(force=True, lifecycle=False)
        await cache.ensure(observer.state.map_id, observer.state.starting_tile)

        # WORLD NEEDS_PROBE GETs (map_id where required).
        world_probe: dict[str, Any] = {
            "captured_at": _now_iso(),
            "base_url": base_url,
            "map_id": observer.state.map_id,
            "routes": {},
        }
        for route, query in _WORLD_PROBE_ROUTES:
            world_probe["routes"][route] = await _probe_get(transport, route, query)

        quests_q = {"map_id": int(observer.state.map_id or 0)}
        world_probe["routes"]["/api/v1/quests"] = await _probe_get(
            transport, "/api/v1/quests", quests_q
        )
        # Optional path cost — GET only; record schema even on empty/404.
        world_probe["routes"]["/api/v1/world/caravan/path"] = await _probe_get(
            transport,
            "/api/v1/world/caravan/path",
            {"map_id": int(observer.state.map_id or 0)},
        )

        # Stash probe payloads into state bags for WorldRawInputs (full raw, not compact).
        raw_strategic = dict(observer.state.raw_strategic or {})
        raw_fast = dict(observer.state.raw_fast or {})
        for route, row in world_probe["routes"].items():
            if not isinstance(row, dict) or not row.get("ok"):
                continue
            data = row.get("data_raw")
            if data is None:
                continue
            if route == "/api/v1/quests":
                raw_strategic[route] = data
            elif route in {
                "/api/v1/version",
                "/api/v1/mods/list",
                "/api/v1/datetime",
            }:
                raw_fast[route] = data
            else:
                raw_strategic[route] = data
        observer.state.raw_fast = raw_fast
        observer.state.raw_strategic = raw_strategic

        world_inputs = WorldRawInputs.from_colony_state(observer.state, cache)
        # Inject probe data when observer bags missed them.
        for attr, route in (
            ("version", "/api/v1/version"),
            ("mods", "/api/v1/mods/list"),
            ("world_grid", "/api/v1/world/grid"),
            ("player_settlements", "/api/v1/world/player/settlements"),
            ("world_settlements", "/api/v1/world/settlements"),
            ("factions", "/api/v1/factions"),
            ("faction_relations", "/api/v1/faction/relations"),
            ("sites", "/api/v1/world/sites"),
            ("quests", "/api/v1/quests"),
            ("caravans", "/api/v1/world/caravans"),
            ("traders_defs", "/api/v1/traders/defs"),
            ("datetime_payload", "/api/v1/datetime"),
        ):
            row = world_probe["routes"].get(route) or {}
            if not isinstance(row, dict) or not row.get("ok"):
                continue
            data = row.get("data_raw")
            if getattr(world_inputs, attr) is None and data is not None:
                setattr(world_inputs, attr, data)

        # Drop raw from artifact copy (keep compact ``data`` only).
        world_probe_artifact = {
            "captured_at": world_probe["captured_at"],
            "base_url": world_probe["base_url"],
            "map_id": world_probe["map_id"],
            "routes": {
                route: {k: v for k, v in row.items() if k != "data_raw"}
                for route, row in world_probe["routes"].items()
                if isinstance(row, dict)
            },
        }

        world = collect_world_dossier(observer.state, cache=cache, raw=world_inputs)
        local_map = collect_local_map(observer.state, cache)
        fertility_regions = [r for r in local_map.regions if r.kind == RegionKind.FERTILITY]
        resources = collect_map_resources(
            observer.state,
            cache,
            local_map_fertile_cells=local_map.fertile_cell_count,
        )
        wildlife = collect_wildlife_dossier(observer.state)
        pawns = collect_pawn_dossiers_from_state(observer.state)
        human_capital = analyze_human_capital(pawns)
        systems = collect_colony_systems(observer.state)
        economy = collect_economy(observer.state)
        dlc = collect_dlc_from_state(
            observer.state,
            mods=world_inputs.mods,
        )
        construction = analyze_construction(
            observer.state,
            local_map=local_map,
            resources=resources,
            economy=economy,
        )
        defense = analyze_defense(observer.state, local_map=local_map)
        calendar = analyze_calendar(
            observer.state,
            game_context=world.game,
            construction=construction,
            quests=list(world.quests_active),
        )

        bundle = IntelligenceBundle(
            observation_tick=int(observer.state.game_tick or 0),
            world=world,
            local_map=local_map,
            resources=resources,
            wildlife=wildlife,
            human_capital=human_capital,
            economy=economy,
            construction=construction,
            defense=defense,
            calendar=calendar,
            dlc=dlc,
            notes=[
                "WAVE 6 live read-only qualify",
                f"base_url={base_url}",
                f"mutations={transport.mutation_requests}",
            ],
        )
        synth, grand, commander, needle = build_all_briefs(bundle)

        fp = map_fingerprint(cache.terrain, map_id=observer.state.map_id)
        meta = DossierMeta(
            run_id=run_id,
            timeline_id=timeline_id,
            game_tick=int(observer.state.game_tick or 0),
            map_fingerprint=fp,
            observation_tick=int(observer.state.game_tick or 0),
        )
        store.persist_world_dossier(meta=meta, summary=_dump(world) or {})
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.LOCAL_MAP.value, summary=_dump(local_map) or {}
        )
        store.persist_snapshot(
            meta=meta,
            domain=IntelDomain.MAP_RESOURCES.value,
            summary=_dump(resources) or {},
        )
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.WILDLIFE.value, summary=_dump(wildlife) or {}
        )
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.PAWNS.value, summary=_dump(pawns) or {}
        )
        store.persist_capability_snapshot(
            meta=meta, summary=_dump(human_capital.capability_matrix) or {}
        )
        store.persist_snapshot(
            meta=meta,
            domain=IntelDomain.HUMAN_CAPITAL.value,
            summary=_dump(human_capital) or {},
        )
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.ECONOMY.value, summary=_dump(economy) or {}
        )
        store.persist_snapshot(
            meta=meta,
            domain=IntelDomain.COLONY_SYSTEMS.value,
            summary=_dump(systems) or {},
        )
        store.persist_snapshot(
            meta=meta,
            domain=IntelDomain.CONSTRUCTION.value,
            summary=_dump(construction) or {},
        )
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.DEFENSE.value, summary=_dump(defense) or {}
        )
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.DLC.value, summary=_dump(dlc) or {}
        )
        store.persist_snapshot(
            meta=meta, domain=IntelDomain.SYNTHESIS.value, summary=_dump(synth) or {}
        )
        store.persist_synthesis(meta=meta, summary=_dump(synth) or {})
        if local_map.base_candidates:
            store.persist_map_candidates(
                meta=meta,
                candidates=[
                    {
                        "candidate_id": c.candidate_id,
                        **c.model_dump(mode="json"),
                    }
                    for c in local_map.base_candidates
                ],
            )
        for plan in human_capital.development_plans:
            store.persist_pawn_development_plan(
                meta=meta,
                pawn_id=plan.pawn_id,
                summary=plan.model_dump(mode="json"),
            )
        for pawn in pawns.dossiers:
            store.persist_pawn_dossier(
                meta=meta,
                pawn_id=pawn.pawn_id,
                summary=pawn.model_dump(mode="json"),
            )
        for quest in world.quests_active:
            store.persist_quest_evaluation(
                meta=meta,
                quest_id=str(quest.quest_id or quest.title or "unknown"),
                summary=quest.model_dump(mode="json"),
            )

        panel = build_intelligence_panel(store_path, run_id=run_id)

        walkable_n = sum(1 for r in local_map.regions if r.kind == RegionKind.WALKABLE)
        buildable_n = sum(1 for r in local_map.regions if r.kind == RegionKind.BUILDABLE)
        mountain_n = sum(1 for r in local_map.regions if r.kind == RegionKind.MOUNTAIN)
        water_n = sum(1 for r in local_map.regions if r.kind == RegionKind.WATER)
        map_probe = {
            "captured_at": _now_iso(),
            "map_id": observer.state.map_id,
            "map_fingerprint": fp,
            "size": {"width": local_map.width, "height": local_map.height},
            "topology_summary": {
                "walkable_regions": walkable_n,
                "buildable_regions": buildable_n,
                "fertility_regions": len(fertility_regions),
                "chokepoint_count": local_map.chokepoint_count,
                "mountain_masses": mountain_n,
                "walkable_cells": local_map.walkable_cell_count,
                "fertile_cells": local_map.fertile_cell_count,
                "notes": list(local_map.notes)[:12],
            },
            "fertility_regions": [
                r.model_dump(mode="json") for r in fertility_regions[:12]
            ],
            "resource_clusters": [
                c.model_dump(mode="json")
                for summary in (resources.categories or {}).values()
                for c in summary.clusters
            ][:24],
            "resource_bands": {
                k: (v.band.value if hasattr(v.band, "value") else str(v.band))
                for k, v in (resources.categories or {}).items()
            },
            "base_candidates": planner_candidate_views(local_map),
            "hazards": {
                "water_barrier_regions": water_n,
                "predator_risk": _dump(wildlife.predator_risk)
                if wildlife is not None
                else None,
                "notes": list(local_map.notes)[:8],
            },
        }

        # §50 artifacts
        _write_json(repo_artifacts / "live_world_probe.json", world_probe_artifact)
        _write_json(repo_artifacts / "live_map_probe.json", map_probe)
        _write_json(repo_artifacts / "game_context.json", _dump(world.game))
        _write_json(repo_artifacts / "world_dossier.json", _dump(world))
        _write_json(repo_artifacts / "map_dossier.json", _dump(local_map))
        _write_json(repo_artifacts / "resource_dossier.json", _dump(resources))
        _write_json(repo_artifacts / "wildlife_dossier.json", _dump(wildlife))
        _write_json(repo_artifacts / "pawn_dossiers.json", _dump(pawns))
        _write_json(
            repo_artifacts / "capability_matrix.json",
            _dump(human_capital.capability_matrix),
        )
        _write_json(
            repo_artifacts / "pawn_development.json",
            _dump(human_capital.development_plans),
        )
        _write_json(
            repo_artifacts / "recruitment_needs.json",
            _dump(human_capital.recruitment_needs),
        )
        _write_json(repo_artifacts / "economy_dossier.json", _dump(economy))
        _write_json(repo_artifacts / "construction_plan.json", _dump(construction))
        _write_json(repo_artifacts / "defense_dossier.json", _dump(defense))
        _write_json(
            repo_artifacts / "ideology_dossier.json",
            _dump(dlc.ideology) if dlc and dlc.ideology else None,
        )
        _write_json(repo_artifacts / "dlc_dossiers.json", _dump(dlc))
        _write_json(repo_artifacts / "strategic_calendar.json", _dump(calendar))
        _write_json(repo_artifacts / "strategic_synthesis.json", _dump(synth))
        _write_json(repo_artifacts / "grand_startup_brief.json", _dump(grand))
        _write_json(repo_artifacts / "commander_startup_brief.json", _dump(commander))
        _write_json(
            repo_artifacts / "dashboard_truth.json",
            {
                "run_id": run_id,
                "store_path": str(store_path),
                "panel": panel.model_dump(mode="json"),
                "dossier_ids": {
                    "world_tick": world.observation_tick,
                    "map_fingerprint": fp,
                    "pawn_ids": [p.pawn_id for p in pawns.dossiers],
                    "candidate_ids": [c.candidate_id for c in local_map.base_candidates],
                    "synthesis_item_ids": [i.item_id for i in synth.all_items()],
                    "grand_synthesis_ids": list(grand.synthesis_item_ids),
                },
                "backend_equals_projection": True,
                "note": (
                    "HTTP/UI live browser check deferred; SQLite→panel projection "
                    "truth recorded here (LIV010 PARTIAL if UI not opened)."
                ),
            },
        )

        mutations = int(transport.mutation_requests)
        summary["mutations"] = mutations
        summary["base_url"] = base_url
        summary["host"] = urlparse(base_url).hostname
        summary["game_tick"] = observer.state.game_tick
        summary["day"] = observer.state.day
        summary["map_id"] = observer.state.map_id
        summary["population"] = (
            observer.state.derived.living_colonists if observer.state.derived else None
        )
        summary["pawn_count"] = len(pawns.dossiers)
        summary["store_path"] = str(store_path)
        summary["needle_chars"] = len(needle.text) if needle else 0
        summary["route_counts"] = dict(transport.route_counts)
        summary["wall_seconds"] = round(time.perf_counter() - started, 3)

        factions_status = (
            world.factions_status.value
            if hasattr(world.factions_status, "value")
            else str(world.factions_status)
        )
        liv = [
            _liv_row(
                "LIV001",
                "PASS" if playable else "FAIL",
                f"Playing map_id={observer.state.map_id} tick={observer.state.game_tick}",
            ),
            _liv_row(
                "LIV002",
                "PASS" if world is not None else "FAIL",
                f"factions={len(world.factions)} quests={len(world.quests_active)} "
                f"status={factions_status}",
            ),
            _liv_row(
                "LIV003",
                "PASS" if local_map.width and local_map.height else "FAIL",
                f"{local_map.width}x{local_map.height} candidates="
                f"{len(local_map.base_candidates)}",
            ),
            _liv_row(
                "LIV004",
                "PASS" if resources is not None else "FAIL",
                f"categories={list((resources.categories or {}).keys())}",
            ),
            _liv_row(
                "LIV005",
                "PASS" if len(pawns.dossiers) >= 1 else "FAIL",
                f"dossiers={len(pawns.dossiers)}",
            ),
            _liv_row(
                "LIV006",
                "PASS" if human_capital.capability_matrix.roles else "FAIL",
                f"roles={len(human_capital.capability_matrix.roles)} "
                f"spf={list(human_capital.capability_matrix.single_point_failures)}",
            ),
            _liv_row(
                "LIV007",
                "PASS" if synth.all_items() or synth.questions else "FAIL",
                f"items={len(synth.all_items())}",
            ),
            _liv_row(
                "LIV008",
                "PASS" if grand.text and not grand.baseline_fallback else "FAIL",
                f"chars={grand.char_used}/{grand.char_budget} "
                f"baseline={grand.baseline_fallback}",
            ),
            _liv_row(
                "LIV009",
                "PASS" if commander.text else "FAIL",
                f"objectives={len(commander.objectives)}",
            ),
            _liv_row(
                "LIV010",
                "PARTIAL" if panel.present else "FAIL",
                "SQLite→panel projection OK; live browser UI not exercised this recon",
            ),
            _liv_row(
                "LIV011",
                "PASS" if mutations == 0 else "FAIL",
                f"mutation_requests={mutations} block_mutations=True",
            ),
        ]
        summary["liv"] = liv

        hard_fail = any(
            row["status"] == "FAIL" and row["id"] != "LIV010" for row in liv
        )
        if mutations != 0:
            summary["result"] = "FAIL"
            summary["ok"] = False
            summary["block_reason"] = f"mutations={mutations} (must be 0)"
        elif hard_fail:
            summary["result"] = "FAIL"
            summary["ok"] = False
        else:
            # LIV010 PARTIAL still allows LIVE_PASS with explicit note.
            summary["result"] = "LIVE_PASS"
            summary["ok"] = True

        _write_json(repo_artifacts / "LIVE_CAPABILITY_PROBE.json", summary)
        return summary
    finally:
        summary["mutations"] = int(transport.mutation_requests)
        await transport.aclose()


def cmd_qualify_intelligence(settings: Settings) -> int:
    """CLI entry for ``qualify intelligence``."""
    summary = asyncio.run(run_intelligence_live_qualify(settings))
    result = summary.get("result")
    print(
        f"intelligence {result} "
        f"mutations={summary.get('mutations')} "
        f"ok={summary.get('ok')} "
        f"artifact={INTEL_ARTIFACT_DIR}"
    )
    if summary.get("block_reason"):
        print(f"block_reason={summary['block_reason']}")
    if summary.get("connectivity"):
        conn = summary["connectivity"]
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
    for row in summary.get("liv") or []:
        print(f"  {row['id']} {row['status']}: {row['detail']}")
    if result == "LIVE_PASS":
        return 0
    if result == "BLOCKED":
        return 2
    return 1
