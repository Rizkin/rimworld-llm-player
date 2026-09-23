"""IntelligenceRuntime facade (P50-01 Track B).

Explicit loop hooks — wiring into GameLoop is integrator SCR only:
  on_startup_playing / on_strategic_poll / before_commander / before_grand

Never mutates RIMAPI. Builds WorldObservation, plans refresh classes via
dependency graph, persists additive store rows, emits deltas, exposes briefs.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from rimplayer.intelligence.adapters import (
    IntelligenceSnapshotRef,
    commander_brief_for,
    grand_brief_for,
    snapshot_ref_from_parts,
)
from rimplayer.intelligence.analyzers.synthesis import synthesize
from rimplayer.intelligence.collectors.world import WorldRawInputs
from rimplayer.intelligence.collectors.world_observation import WorldCollector
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.persistence import (
    DossierMeta,
    IntelDomain,
    IntelligenceDeltaBatch,
    RefreshClass,
    RefreshPlan,
    RefreshTrigger,
)
from rimplayer.intelligence.models.synthesis import StrategicSynthesis
from rimplayer.intelligence.models.world_observation import WorldObservation
from rimplayer.intelligence.perf import IntelligencePerfCounters, timed_domain
from rimplayer.intelligence.refresh import IntelligenceRefreshManager
from rimplayer.intelligence.store import IntelligenceStore
from rimplayer.state import ColonyState
from rimplayer.world_cache import WorldCache


@dataclass
class RuntimeRefreshResult:
    """Outcome of one IntelligenceRuntime hook invocation."""

    refresh_class: RefreshClass | None
    plan: RefreshPlan
    deltas: IntelligenceDeltaBatch
    world: WorldObservation | None
    bundle: IntelligenceBundle | None
    synthesis: StrategicSynthesis | None
    intelligence_snapshot_id: str
    strategic_synthesis_id: str | None
    rows_written: int
    elapsed_ms: float
    notes: list[str] = field(default_factory=list)

    def snapshot_ref(self) -> IntelligenceSnapshotRef:
        tick = 0
        if self.deltas.meta is not None:
            tick = int(self.deltas.meta.game_tick or 0)
        elif self.world is not None:
            tick = int(self.world.tick or 0)
        obs = tick
        if self.bundle is not None:
            obs = int(self.bundle.observation_tick or tick)
        elif self.world is not None:
            obs = int(self.world.observation_tick or tick)
        reason = None
        if self.refresh_class is not None:
            reason = self.refresh_class.value
        elif self.plan.refresh_class is not None:
            reason = self.plan.refresh_class.value
        return snapshot_ref_from_parts(
            intelligence_snapshot_id=self.intelligence_snapshot_id,
            strategic_synthesis_id=self.strategic_synthesis_id,
            observation_tick=obs,
            game_tick=tick,
            bundle=self.bundle,
            synthesis=self.synthesis,
            refresh_reason=reason,
            run_id=self.deltas.meta.run_id if self.deltas.meta else None,
            timeline_id=self.deltas.meta.timeline_id if self.deltas.meta else None,
        )


class IntelligenceRuntime:
    """Production facade for intelligence refresh + persistence + briefs."""

    def __init__(
        self,
        store: IntelligenceStore,
        *,
        run_id: str | None = None,
        timeline_id: str | None = None,
        world_collector: WorldCollector | None = None,
        refresh_manager: IntelligenceRefreshManager | None = None,
    ) -> None:
        self.store = store
        self.run_id = run_id
        self.timeline_id = timeline_id
        self.world_collector = world_collector or WorldCollector()
        self.refresh = refresh_manager or IntelligenceRefreshManager()
        self.perf = IntelligencePerfCounters()
        self._last_world: WorldObservation | None = None
        self._last_bundle: IntelligenceBundle | None = None
        self._last_synthesis: StrategicSynthesis | None = None
        self._last_snapshot_id: str | None = None
        self._last_synthesis_id: str | None = None
        self._last_epoch_tick: int = 0

    @property
    def last_world(self) -> WorldObservation | None:
        return self._last_world

    @property
    def last_bundle(self) -> IntelligenceBundle | None:
        return self._last_bundle

    @property
    def last_snapshot_id(self) -> str | None:
        return self._last_snapshot_id

    def on_startup_playing(
        self,
        state: ColonyState,
        *,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        map_fingerprint: str | None = None,
        bundle: IntelligenceBundle | None = None,
    ) -> RuntimeRefreshResult:
        return self._run(
            state,
            refresh_class=RefreshClass.FULL_STARTUP,
            boundary=RefreshTrigger.FULL_STARTUP,
            force_full_startup=True,
            cache=cache,
            raw=raw,
            map_fingerprint=map_fingerprint,
            bundle=bundle,
            refresh_world_static=True,
            refresh_world_slow=True,
            refresh_world_event=True,
        )

    def on_strategic_poll(
        self,
        state: ColonyState,
        *,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        map_fingerprint: str | None = None,
        bundle: IntelligenceBundle | None = None,
    ) -> RuntimeRefreshResult:
        return self._run(
            state,
            refresh_class=RefreshClass.FAST_DEPENDENCY,
            boundary=RefreshTrigger.STRATEGIC_POLL,
            cache=cache,
            raw=raw,
            map_fingerprint=map_fingerprint,
            bundle=bundle,
            refresh_world_static=False,
            refresh_world_slow=False,
            refresh_world_event=True,
        )

    def before_commander(
        self,
        state: ColonyState,
        *,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        map_fingerprint: str | None = None,
        bundle: IntelligenceBundle | None = None,
    ) -> RuntimeRefreshResult:
        return self._run(
            state,
            refresh_class=RefreshClass.COMMANDER_REFRESH,
            boundary=RefreshTrigger.COMMANDER_BOUNDARY,
            cache=cache,
            raw=raw,
            map_fingerprint=map_fingerprint,
            bundle=bundle,
            refresh_world_static=False,
            refresh_world_slow=True,
            refresh_world_event=True,
        )

    def before_grand(
        self,
        state: ColonyState,
        *,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        map_fingerprint: str | None = None,
        bundle: IntelligenceBundle | None = None,
    ) -> RuntimeRefreshResult:
        return self._run(
            state,
            refresh_class=RefreshClass.GRAND_REFRESH,
            boundary=RefreshTrigger.GRAND_BOUNDARY,
            cache=cache,
            raw=raw,
            map_fingerprint=map_fingerprint,
            bundle=bundle,
            refresh_world_static=True,
            refresh_world_slow=True,
            refresh_world_event=True,
        )

    def on_event(
        self,
        state: ColonyState,
        triggers: list[RefreshTrigger],
        *,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        map_fingerprint: str | None = None,
        bundle: IntelligenceBundle | None = None,
    ) -> RuntimeRefreshResult:
        return self._run(
            state,
            refresh_class=RefreshClass.EVENT_REFRESH,
            boundary=None,
            extra_triggers=triggers,
            cache=cache,
            raw=raw,
            map_fingerprint=map_fingerprint,
            bundle=bundle,
            refresh_world_static=RefreshTrigger.MAP_FINGERPRINT_CHANGE in triggers,
            refresh_world_slow=RefreshTrigger.QUEST_CHANGE in triggers,
            refresh_world_event=True,
        )

    def grand_brief(self, *, planner_tick: int | None = None) -> Any:
        ref = self._current_ref()
        return grand_brief_for(ref, planner_tick=planner_tick)

    def commander_brief(self, *, planner_tick: int | None = None) -> Any:
        ref = self._current_ref()
        return commander_brief_for(ref, planner_tick=planner_tick)

    def deltas_since_last_epoch(self) -> list[dict[str, Any]]:
        return self.store.deltas_since(
            since_tick=self._last_epoch_tick,
            run_id=self.run_id,
            timeline_id=self.timeline_id,
        )

    def mark_epoch(self, game_tick: int) -> None:
        self._last_epoch_tick = int(game_tick)

    def invalidate_rollback(self, *, after_tick: int) -> int:
        """Hook for save rollback — marks future intel rows invalidated."""
        if not self.timeline_id:
            return 0
        return self.store.invalidate_after_tick(
            timeline_id=self.timeline_id, after_tick=after_tick
        )

    def _current_ref(self) -> IntelligenceSnapshotRef:
        snap_id = self._last_snapshot_id or str(uuid.uuid4())
        return snapshot_ref_from_parts(
            intelligence_snapshot_id=snap_id,
            strategic_synthesis_id=self._last_synthesis_id,
            observation_tick=int(
                self._last_bundle.observation_tick if self._last_bundle else 0
            ),
            game_tick=int(self._last_world.tick if self._last_world else 0),
            bundle=self._last_bundle,
            synthesis=self._last_synthesis,
            run_id=self.run_id,
            timeline_id=self.timeline_id,
        )

    def _run(
        self,
        state: ColonyState,
        *,
        refresh_class: RefreshClass,
        boundary: RefreshTrigger | None,
        force_full_startup: bool = False,
        extra_triggers: list[RefreshTrigger] | None = None,
        cache: WorldCache | None = None,
        raw: WorldRawInputs | None = None,
        map_fingerprint: str | None = None,
        bundle: IntelligenceBundle | None = None,
        refresh_world_static: bool = False,
        refresh_world_slow: bool = False,
        refresh_world_event: bool = False,
    ) -> RuntimeRefreshResult:
        started = time.perf_counter()
        notes: list[str] = []
        rows = 0
        snapshot_id = self.store.new_snapshot_id()

        plan, deltas, signature = self.refresh.observe_and_plan(
            state,
            map_fingerprint=map_fingerprint,
            boundary=boundary,
            force_full_startup=force_full_startup,
            refresh_class=refresh_class,
            extra_triggers=extra_triggers,
            auto_commit=False,
        )
        plan.refresh_class = refresh_class

        # World observation (STATIC/SLOW/EVENT) when WORLD domain or hooks request it.
        world: WorldObservation | None = self._last_world
        need_world = IntelDomain.WORLD in plan.domains or any(
            (refresh_world_static, refresh_world_slow, refresh_world_event)
        )
        if need_world:
            with timed_domain(self.perf, "WORLD"):
                world = self.world_collector.collect(
                    state,
                    cache=cache,
                    raw=raw,
                    refresh_static=refresh_world_static
                    or IntelDomain.WORLD in plan.domains,
                    refresh_slow=refresh_world_slow
                    or IntelDomain.WORLD in plan.domains,
                    refresh_event=refresh_world_event
                    or IntelDomain.QUESTS in plan.domains,
                    prior=self._last_world,
                )
            self.perf.record_cache(hit=self.world_collector.cache_hits > 0)
            # Sync cache counters from collector for this cycle.
            notes.append(
                f"world_cache hits={self.world_collector.cache_hits} "
                f"misses={self.world_collector.cache_misses}"
            )
            if world.refresh_failed:
                notes.append(f"world_refresh_failed={world.failure_code}")

        # Bundle: prefer caller-injected (analyzers live elsewhere); else wrap world.
        tick = int(state.game_tick or 0)
        if bundle is None:
            bundle = IntelligenceBundle(
                observation_tick=tick,
                world=world.dossier if world else None,
                recent_delta_labels=[d.summary for d in deltas.deltas[:8]],
                notes=["IntelligenceRuntime offline/injected bundle"],
            )
        else:
            # Ensure world dossier attached when available.
            if world and world.dossier is not None and bundle.world is None:
                bundle = bundle.model_copy(update={"world": world.dossier})
            if deltas.deltas and not bundle.recent_delta_labels:
                bundle = bundle.model_copy(
                    update={"recent_delta_labels": [d.summary for d in deltas.deltas[:8]]}
                )

        with timed_domain(self.perf, "SYNTHESIS"):
            synthesis = synthesize(bundle) if bundle is not None else StrategicSynthesis(
                notes=["empty"], degraded_domains=["ALL"]
            )

        meta = DossierMeta(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            game_tick=tick,
            map_fingerprint=map_fingerprint or (world.topology_fingerprint if world else None),
            observation_tick=tick,
            intelligence_snapshot_id=snapshot_id,
            refresh_reason=refresh_class.value,
            provenance=FieldProvenance.DERIVED,
            schema_version=2,
        )
        deltas.meta = meta

        # Persist domains present on the plan (summaries only — no cell grids).
        for domain in plan.domains:
            with timed_domain(self.perf, domain.value):
                summary = self._domain_summary(domain, bundle, world, synthesis, deltas)
                if summary is None:
                    continue
                if domain == IntelDomain.SYNTHESIS:
                    sid = self.store.persist_synthesis(meta=meta, summary=summary)
                    self._last_synthesis_id = sid
                    rows += 1
                elif domain == IntelDomain.WORLD and world is not None:
                    self.store.persist_world_dossier(
                        meta=meta,
                        summary=world.model_dump(mode="json"),
                    )
                    rows += 1
                self.store.persist_snapshot(
                    meta=meta, domain=domain.value, summary=summary
                )
                rows += 1

        if deltas.deltas:
            ids = self.store.persist_delta_batch(deltas)
            rows += len(ids)

        # Map candidates by fingerprint when LOCAL_MAP present on injected bundle.
        if (
            bundle.local_map is not None
            and meta.map_fingerprint
            and IntelDomain.LOCAL_MAP in plan.domains
        ):
            cands = [
                {"candidate_id": c.candidate_id, **c.model_dump(mode="json")}
                for c in bundle.local_map.base_candidates
            ]
            if cands:
                ids = self.store.persist_map_candidates(meta=meta, candidates=cands)
                rows += len(ids)

        self.refresh.commit(plan, signature)
        self.perf.record_rows(rows)
        self.perf.refresh_cycles += 1
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self.perf.last_refresh_ms = elapsed_ms

        self._last_world = world
        self._last_bundle = bundle
        self._last_synthesis = synthesis
        self._last_snapshot_id = snapshot_id

        return RuntimeRefreshResult(
            refresh_class=refresh_class,
            plan=plan,
            deltas=deltas,
            world=world,
            bundle=bundle,
            synthesis=synthesis,
            intelligence_snapshot_id=snapshot_id,
            strategic_synthesis_id=self._last_synthesis_id,
            rows_written=rows,
            elapsed_ms=elapsed_ms,
            notes=notes,
        )

    @staticmethod
    def _domain_summary(
        domain: IntelDomain,
        bundle: IntelligenceBundle | None,
        world: WorldObservation | None,
        synthesis: StrategicSynthesis,
        deltas: IntelligenceDeltaBatch,
    ) -> dict[str, Any] | None:
        if bundle is None:
            return {"status": "UNKNOWN", "domain": domain.value}
        mapping: dict[IntelDomain, Any] = {
            IntelDomain.WORLD: world.model_dump(mode="json") if world else (
                bundle.world.model_dump(mode="json") if bundle.world else None
            ),
            IntelDomain.LOCAL_MAP: bundle.local_map.model_dump(mode="json")
            if bundle.local_map
            else None,
            IntelDomain.MAP_RESOURCES: bundle.resources.model_dump(mode="json")
            if bundle.resources
            else None,
            IntelDomain.WILDLIFE: bundle.wildlife.model_dump(mode="json")
            if bundle.wildlife
            else None,
            IntelDomain.HUMAN_CAPITAL: bundle.human_capital.model_dump(mode="json")
            if bundle.human_capital
            else None,
            IntelDomain.ECONOMY: bundle.economy.model_dump(mode="json")
            if bundle.economy
            else None,
            IntelDomain.CONSTRUCTION: bundle.construction.model_dump(mode="json")
            if bundle.construction
            else None,
            IntelDomain.DEFENSE: bundle.defense.model_dump(mode="json")
            if bundle.defense
            else None,
            IntelDomain.DLC: bundle.dlc.model_dump(mode="json") if bundle.dlc else None,
            IntelDomain.QUESTS: {
                "active": [q.model_dump(mode="json") for q in (world.event.quests_active if world else [])],
                "status": world.event.quests_status.value if world else "UNKNOWN",
            }
            if world
            else None,
            IntelDomain.SYNTHESIS: synthesis.model_dump(mode="json"),
            IntelDomain.PAWNS: {
                "labels": bundle.recent_delta_labels[:8],
                "note": "pawn dossiers via separate persist when provided",
            },
            IntelDomain.COLONY_SYSTEMS: {
                "food_band": None,
                "delta_kinds": [d.kind.value for d in deltas.deltas],
            },
            IntelDomain.CAPABILITY: (
                bundle.human_capital.capability_matrix.model_dump(mode="json")
                if bundle.human_capital
                else None
            ),
        }
        summary = mapping.get(domain)
        if summary is None:
            return {"status": "UNKNOWN", "domain": domain.value}
        if isinstance(summary, dict):
            return summary
        return {"value": summary}
