"""WorldCollector — STATIC / SLOW / EVENT world observation (P50-01 Track A).

Read-only. Never imports Transport / ActionExecutor. Never emits ActionIntent.
Callers inject raw GET payloads (or None → UNKNOWN). Topology fingerprint
caches the STATIC slice. Unsupported routes are never treated as available.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from rimplayer.intelligence.collectors.world import (
    WorldRawInputs,
    _as_list,
    _grid_rows,
    collect_factions,
    collect_geography,
    collect_quests,
    collect_settlements,
    collect_world_dossier,
)
from rimplayer.intelligence.diagnostics import INTEL_WORLD_REFRESH_FAILED
from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance, ProvenanceMap
from rimplayer.intelligence.models.world_observation import (
    UNSUPPORTED_WORLD_ROUTES,
    WorldEventSlice,
    WorldObservation,
    WorldSliceKind,
    WorldSliceProvenance,
    WorldSlowSlice,
    WorldStaticSlice,
)
from rimplayer.state import ColonyState
from rimplayer.world_cache import WorldCache

# Max concurrent slice builds (offline / injected payloads — no HTTP here).
_DEFAULT_CONCURRENCY = 3


def topology_fingerprint_from_inputs(
    raw: WorldRawInputs,
    *,
    map_id: int | None = None,
    starting_tile: str | None = None,
) -> str | None:
    """Stable fingerprint for STATIC cache keys — never embeds full cell grids."""
    rows = _grid_rows(raw.world_grid)
    if not rows and raw.player_settlements is None and starting_tile is None:
        return None
    sample_ids: list[str] = []
    for row in rows[:64]:
        tid = row.get("id")
        if tid is not None:
            sample_ids.append(str(tid))
    settlements = _as_list(raw.player_settlements) + _as_list(raw.world_settlements)
    settlement_keys = sorted(
        {
            str(s.get("tile") or s.get("tile_id") or s.get("id") or "")
            for s in settlements
            if isinstance(s, dict)
        }
        - {""}
    )
    payload = {
        "map_id": map_id,
        "starting_tile": starting_tile,
        "tile_count": len(rows) if rows else None,
        "sample_tile_ids": sample_ids[:32],
        "settlement_keys": settlement_keys[:64],
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return digest[:32]


@dataclass
class _StaticCacheEntry:
    fingerprint: str
    static: WorldStaticSlice
    provenance: WorldSliceProvenance


@dataclass
class WorldCollector:
    """Collect WorldObservation from ColonyState + injected raw inputs."""

    max_workers: int = _DEFAULT_CONCURRENCY
    _static_cache: dict[str, _StaticCacheEntry] = field(default_factory=dict, init=False)
    _cache_hits: int = field(default=0, init=False)
    _cache_misses: int = field(default=0, init=False)

    @property
    def cache_hits(self) -> int:
        return self._cache_hits

    @property
    def cache_misses(self) -> int:
        return self._cache_misses

    def clear_cache(self) -> None:
        self._static_cache.clear()
        self._cache_hits = 0
        self._cache_misses = 0

    def collect(
        self,
        state: ColonyState,
        *,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        refresh_static: bool = True,
        refresh_slow: bool = True,
        refresh_event: bool = True,
        prior: WorldObservation | None = None,
    ) -> WorldObservation:
        """Build WorldObservation. Missing slices → UNKNOWN; failures → INTEL_WORLD_REFRESH_FAILED."""
        inputs = raw or WorldRawInputs.from_colony_state(state, cache)
        tick = int(state.game_tick or 0)
        fp = topology_fingerprint_from_inputs(
            inputs,
            map_id=state.map_id,
            starting_tile=str(state.starting_tile) if state.starting_tile is not None else None,
        )

        observation = WorldObservation(
            tick=tick,
            observation_tick=tick,
            topology_fingerprint=fp,
            unsupported_routes=list(UNSUPPORTED_WORLD_ROUTES),
            notes=[
                "WorldCollector: STATIC/SLOW/EVENT; unsupported relations+caravan/path",
            ],
        )

        # Drop unsupported payloads if accidentally injected — never treat as available.
        if inputs.faction_relations is not None:
            inputs.faction_relations = None
            observation.notes.append("dropped injected /faction/relations (unsupported)")
        if inputs.caravan_path is not None:
            inputs.caravan_path = None
            observation.notes.append("dropped injected /world/caravan/path (unsupported)")

        jobs: list[tuple[str, Callable[[], tuple[Any, WorldSliceProvenance]]]] = []
        if refresh_static:
            jobs.append(
                (
                    "static",
                    lambda: self._build_static(state, inputs, fp, prior=prior),
                )
            )
        if refresh_slow:
            jobs.append(("slow", lambda: self._build_slow(inputs)))
        if refresh_event:
            jobs.append(("event", lambda: self._build_event(inputs)))

        results: dict[str, tuple[Any, WorldSliceProvenance]] = {}
        failures: list[str] = []

        if not jobs:
            if prior is not None:
                return prior.model_copy(
                    update={
                        "tick": tick,
                        "observation_tick": tick,
                        "notes": list(prior.notes) + ["no slices requested — reused prior"],
                    }
                )
            observation.overall_provenance = FieldProvenance.UNKNOWN
            observation.data_gaps.append("NO_SLICES_REQUESTED")
            return observation

        workers = max(1, min(self.max_workers, len(jobs)))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(fn): name for name, fn in jobs}
                for fut in as_completed(futures):
                    name = futures[fut]
                    try:
                        results[name] = fut.result()
                    except Exception as exc:  # noqa: BLE001 — classify, do not invent
                        failures.append(f"{name}:{type(exc).__name__}:{exc}")
        except Exception as exc:  # noqa: BLE001
            observation.refresh_failed = True
            observation.failure_code = INTEL_WORLD_REFRESH_FAILED
            observation.degraded_flags.append(INTEL_WORLD_REFRESH_FAILED)
            observation.notes.append(f"executor_failed:{exc}")
            observation.overall_provenance = FieldProvenance.UNKNOWN
            return observation

        if failures:
            observation.refresh_failed = True
            observation.failure_code = INTEL_WORLD_REFRESH_FAILED
            observation.degraded_flags.append(INTEL_WORLD_REFRESH_FAILED)
            observation.notes.extend(failures)

        # Apply results or carry prior / UNKNOWN.
        if "static" in results:
            observation.static, prov = results["static"]
            observation.slice_provenance["static"] = prov
        elif prior is not None and not refresh_static:
            observation.static = prior.static
            observation.slice_provenance["static"] = prior.slice_provenance.get(
                "static",
                WorldSliceProvenance(kind=WorldSliceKind.STATIC, status=AvailabilityStatus.UNKNOWN),
            )
        else:
            observation.slice_provenance["static"] = WorldSliceProvenance(
                kind=WorldSliceKind.STATIC,
                status=AvailabilityStatus.UNKNOWN,
                notes=["STATIC not refreshed"],
            )
            observation.data_gaps.append("STATIC=UNKNOWN")

        if "slow" in results:
            observation.slow, prov = results["slow"]
            observation.slice_provenance["slow"] = prov
        elif prior is not None and not refresh_slow:
            observation.slow = prior.slow
            observation.slice_provenance["slow"] = prior.slice_provenance.get(
                "slow",
                WorldSliceProvenance(kind=WorldSliceKind.SLOW, status=AvailabilityStatus.UNKNOWN),
            )
        else:
            observation.slice_provenance["slow"] = WorldSliceProvenance(
                kind=WorldSliceKind.SLOW,
                status=AvailabilityStatus.UNKNOWN,
                notes=["SLOW not refreshed"],
            )
            observation.data_gaps.append("SLOW=UNKNOWN")

        if "event" in results:
            observation.event, prov = results["event"]
            observation.slice_provenance["event"] = prov
        elif prior is not None and not refresh_event:
            observation.event = prior.event
            observation.slice_provenance["event"] = prior.slice_provenance.get(
                "event",
                WorldSliceProvenance(kind=WorldSliceKind.EVENT, status=AvailabilityStatus.UNKNOWN),
            )
        else:
            observation.slice_provenance["event"] = WorldSliceProvenance(
                kind=WorldSliceKind.EVENT,
                status=AvailabilityStatus.UNKNOWN,
                notes=["EVENT not refreshed"],
            )
            observation.data_gaps.append("EVENT=UNKNOWN")

        # Assemble optional WorldDossier from combined inputs (reuse existing collector).
        try:
            observation.dossier = collect_world_dossier(state, cache=cache, raw=inputs)
            if observation.dossier.data_gaps:
                observation.data_gaps.extend(observation.dossier.data_gaps)
            if observation.dossier.degraded_flags:
                observation.degraded_flags.extend(observation.dossier.degraded_flags)
        except Exception as exc:  # noqa: BLE001
            observation.refresh_failed = True
            observation.failure_code = INTEL_WORLD_REFRESH_FAILED
            observation.degraded_flags.append(INTEL_WORLD_REFRESH_FAILED)
            observation.notes.append(f"dossier_assemble_failed:{exc}")

        statuses = [
            p.status
            for p in observation.slice_provenance.values()
            if isinstance(p, WorldSliceProvenance)
        ]
        if observation.refresh_failed:
            observation.overall_provenance = FieldProvenance.UNKNOWN
        elif statuses and all(s == AvailabilityStatus.UNKNOWN for s in statuses):
            observation.overall_provenance = FieldProvenance.UNKNOWN
        elif any(s == AvailabilityStatus.UNKNOWN for s in statuses):
            observation.overall_provenance = FieldProvenance.PARTIAL
        else:
            observation.overall_provenance = FieldProvenance.PARTIAL

        return observation

    def _build_static(
        self,
        state: ColonyState,
        inputs: WorldRawInputs,
        fingerprint: str | None,
        *,
        prior: WorldObservation | None,
    ) -> tuple[WorldStaticSlice, WorldSliceProvenance]:
        if fingerprint and fingerprint in self._static_cache:
            entry = self._static_cache[fingerprint]
            self._cache_hits += 1
            prov = entry.provenance.model_copy(update={"cached": True})
            return entry.static, prov

        self._cache_misses += 1
        routes: list[str] = []
        gaps: list[str] = []
        if inputs.world_grid is not None:
            routes.append("/api/v1/world/grid")
        else:
            gaps.append("WORLD_GRID=UNKNOWN")
        if inputs.player_settlements is not None:
            routes.append("/api/v1/world/player/settlements")
        if inputs.world_settlements is not None:
            routes.append("/api/v1/world/settlements")
        if not routes and prior is None:
            prov = WorldSliceProvenance(
                kind=WorldSliceKind.STATIC,
                status=AvailabilityStatus.UNKNOWN,
                routes=[],
                topology_fingerprint=fingerprint,
                notes=gaps or ["STATIC payloads missing"],
            )
            return WorldStaticSlice(topology_fingerprint=fingerprint), prov

        geography = collect_geography(state, raw=inputs)
        player = collect_settlements(inputs.player_settlements, assume_player=True)
        world = collect_settlements(inputs.world_settlements)
        settlements = player + [
            s for s in world if s.tile_id not in {p.tile_id for p in player}
        ]
        if inputs.world_settlements is None and not player:
            settlements_status = AvailabilityStatus.UNKNOWN
        elif inputs.world_settlements is None:
            settlements_status = AvailabilityStatus.PARTIAL
        else:
            settlements_status = AvailabilityStatus.PARTIAL

        static = WorldStaticSlice(
            geography=geography,
            settlements=settlements,
            settlements_status=settlements_status,
            topology_fingerprint=fingerprint,
        )
        status = (
            AvailabilityStatus.PARTIAL
            if routes
            else AvailabilityStatus.UNKNOWN
        )
        field_prov = ProvenanceMap()
        field_prov.set(
            "geography",
            FieldProvenance.OBSERVED if geography.current_tile else FieldProvenance.UNKNOWN,
        )
        field_prov.set(
            "settlements",
            FieldProvenance.OBSERVED if settlements else FieldProvenance.UNKNOWN,
        )
        prov = WorldSliceProvenance(
            kind=WorldSliceKind.STATIC,
            status=status,
            routes=routes,
            cached=False,
            topology_fingerprint=fingerprint,
            notes=gaps,
            field_provenance=field_prov,
        )
        if fingerprint:
            self._static_cache[fingerprint] = _StaticCacheEntry(
                fingerprint=fingerprint, static=static, provenance=prov
            )
        return static, prov

    def _build_slow(
        self, inputs: WorldRawInputs
    ) -> tuple[WorldSlowSlice, WorldSliceProvenance]:
        routes: list[str] = []
        notes: list[str] = ["faction/relations unsupported — goodwill only from /factions"]
        if inputs.factions is not None:
            routes.append("/api/v1/factions")
        if inputs.sites is not None:
            routes.append("/api/v1/world/sites")

        if inputs.factions is None and inputs.sites is None:
            return (
                WorldSlowSlice(),
                WorldSliceProvenance(
                    kind=WorldSliceKind.SLOW,
                    status=AvailabilityStatus.UNKNOWN,
                    notes=["SLOW payloads missing"],
                ),
            )

        factions, factions_status, _diplomacy = collect_factions(inputs.factions, None)
        sites_rows = _as_list(inputs.sites) if inputs.sites is not None else []
        sites_status = (
            AvailabilityStatus.PARTIAL
            if inputs.sites is not None
            else AvailabilityStatus.UNKNOWN
        )
        if factions_status == AvailabilityStatus.NEEDS_PROBE:
            factions_status = AvailabilityStatus.UNKNOWN

        slice_ = WorldSlowSlice(
            factions=factions,
            factions_status=factions_status,
            sites_status=sites_status,
            sites_count=len(sites_rows) if inputs.sites is not None else None,
        )
        status = AvailabilityStatus.PARTIAL if routes else AvailabilityStatus.UNKNOWN
        return slice_, WorldSliceProvenance(
            kind=WorldSliceKind.SLOW,
            status=status,
            routes=routes,
            notes=notes,
        )

    def _build_event(
        self, inputs: WorldRawInputs
    ) -> tuple[WorldEventSlice, WorldSliceProvenance]:
        routes: list[str] = []
        if inputs.quests is not None:
            routes.append("/api/v1/quests")
        if inputs.caravans is not None:
            routes.append("/api/v1/world/caravans")
        if inputs.traders_defs is not None:
            routes.append("/api/v1/traders/defs")

        if not routes:
            return (
                WorldEventSlice(),
                WorldSliceProvenance(
                    kind=WorldSliceKind.EVENT,
                    status=AvailabilityStatus.UNKNOWN,
                    notes=["EVENT payloads missing"],
                ),
            )

        active, historical, quests_status = collect_quests(inputs.quests)
        if inputs.quests is None:
            quests_status = AvailabilityStatus.UNKNOWN
            active, historical = [], []

        caravan_rows = _as_list(inputs.caravans) if inputs.caravans is not None else []
        caravans_status = (
            AvailabilityStatus.PARTIAL
            if inputs.caravans is not None
            else AvailabilityStatus.UNKNOWN
        )
        traders_status = (
            AvailabilityStatus.PARTIAL
            if inputs.traders_defs is not None
            else AvailabilityStatus.UNKNOWN
        )
        slice_ = WorldEventSlice(
            quests_active=active,
            quests_historical=historical,
            quests_status=quests_status if inputs.quests is not None else AvailabilityStatus.UNKNOWN,
            caravans_observed=len(caravan_rows) if inputs.caravans is not None else None,
            caravans_status=caravans_status,
            traders_status=traders_status,
        )
        return slice_, WorldSliceProvenance(
            kind=WorldSliceKind.EVENT,
            status=AvailabilityStatus.PARTIAL,
            routes=routes,
            notes=["caravan/path unsupported — count only"],
        )
