"""Intelligence refresh cadence manager (WAVE 2 / Agent J — J101–J113).

Rules:
- FULL_STARTUP refreshes all domains once.
- STATIC_PER_MAP (terrain/topology) only when map fingerprint changes.
- Never recommend full terrain reread every cycle.
- COMMANDER / GRAND boundaries refresh planner-facing slices.
- Events (new pawn, death, injury, research, building, shortage) select domains.
"""

from __future__ import annotations

from rimplayer.intelligence.deltas import build_signature, compute_deltas
from rimplayer.intelligence.models.persistence import (
    DeltaKind,
    IntelDomain,
    IntelligenceDeltaBatch,
    RefreshCadence,
    RefreshPlan,
    RefreshTrigger,
    SnapshotSignature,
)
from rimplayer.state import ColonyState

# Domain → default cadence (matrix-aligned).
DOMAIN_CADENCE: dict[IntelDomain, RefreshCadence] = {
    IntelDomain.WORLD: RefreshCadence.STARTUP_ONCE,
    IntelDomain.LOCAL_MAP: RefreshCadence.STATIC_PER_MAP,
    IntelDomain.MAP_RESOURCES: RefreshCadence.STRATEGIC_POLL,
    IntelDomain.WILDLIFE: RefreshCadence.STRATEGIC_POLL,
    IntelDomain.PAWNS: RefreshCadence.COMMANDER_REFRESH,
    IntelDomain.HUMAN_CAPITAL: RefreshCadence.COMMANDER_REFRESH,
    IntelDomain.COLONY_SYSTEMS: RefreshCadence.COMMANDER_REFRESH,
    IntelDomain.ECONOMY: RefreshCadence.STRATEGIC_POLL,
    IntelDomain.CONSTRUCTION: RefreshCadence.COMMANDER_REFRESH,
    IntelDomain.DEFENSE: RefreshCadence.COMMANDER_REFRESH,
    IntelDomain.DLC: RefreshCadence.STARTUP_ONCE,
    IntelDomain.CAPABILITY: RefreshCadence.COMMANDER_REFRESH,
    IntelDomain.SYNTHESIS: RefreshCadence.GRAND_REFRESH,
    IntelDomain.QUESTS: RefreshCadence.GRAND_REFRESH,
}

_EVENT_DOMAINS: dict[RefreshTrigger, frozenset[IntelDomain]] = {
    RefreshTrigger.NEW_PAWN: frozenset(
        {
            IntelDomain.PAWNS,
            IntelDomain.HUMAN_CAPITAL,
            IntelDomain.CAPABILITY,
            IntelDomain.COLONY_SYSTEMS,
            IntelDomain.ECONOMY,
        }
    ),
    RefreshTrigger.PAWN_DEATH: frozenset(
        {
            IntelDomain.PAWNS,
            IntelDomain.HUMAN_CAPITAL,
            IntelDomain.CAPABILITY,
            IntelDomain.DEFENSE,
            IntelDomain.COLONY_SYSTEMS,
            IntelDomain.ECONOMY,
            IntelDomain.SYNTHESIS,
        }
    ),
    RefreshTrigger.MAJOR_INJURY: frozenset(
        {IntelDomain.PAWNS, IntelDomain.COLONY_SYSTEMS, IntelDomain.CAPABILITY}
    ),
    RefreshTrigger.EQUIPMENT_CHANGE: frozenset(
        {IntelDomain.PAWNS, IntelDomain.DEFENSE, IntelDomain.CAPABILITY}
    ),
    RefreshTrigger.RESEARCH_CHANGE: frozenset(
        {
            IntelDomain.COLONY_SYSTEMS,
            IntelDomain.CONSTRUCTION,
            IntelDomain.ECONOMY,
            IntelDomain.SYNTHESIS,
        }
    ),
    RefreshTrigger.BUILDING_CHANGE: frozenset(
        {
            IntelDomain.CONSTRUCTION,
            IntelDomain.DEFENSE,
            IntelDomain.COLONY_SYSTEMS,
            IntelDomain.ECONOMY,
            IntelDomain.MAP_RESOURCES,
        }
    ),
    RefreshTrigger.SHORTAGE: frozenset(
        {
            IntelDomain.ECONOMY,
            IntelDomain.COLONY_SYSTEMS,
            IntelDomain.CONSTRUCTION,
            IntelDomain.SYNTHESIS,
        }
    ),
    RefreshTrigger.MAP_FINGERPRINT_CHANGE: frozenset(
        {
            IntelDomain.LOCAL_MAP,
            IntelDomain.MAP_RESOURCES,
            IntelDomain.WILDLIFE,
            IntelDomain.CONSTRUCTION,
            IntelDomain.DEFENSE,
            IntelDomain.SYNTHESIS,
        }
    ),
}

_COMMANDER_DOMAINS = frozenset(
    {
        IntelDomain.PAWNS,
        IntelDomain.HUMAN_CAPITAL,
        IntelDomain.COLONY_SYSTEMS,
        IntelDomain.ECONOMY,
        IntelDomain.CONSTRUCTION,
        IntelDomain.DEFENSE,
        IntelDomain.CAPABILITY,
        IntelDomain.MAP_RESOURCES,
        IntelDomain.WILDLIFE,
        IntelDomain.QUESTS,
    }
)

_GRAND_DOMAINS = frozenset(
    {
        IntelDomain.WORLD,
        IntelDomain.LOCAL_MAP,
        IntelDomain.MAP_RESOURCES,
        IntelDomain.HUMAN_CAPITAL,
        IntelDomain.ECONOMY,
        IntelDomain.CONSTRUCTION,
        IntelDomain.DEFENSE,
        IntelDomain.DLC,
        IntelDomain.CAPABILITY,
        IntelDomain.SYNTHESIS,
        IntelDomain.QUESTS,
    }
)

_ALL_DOMAINS = frozenset(IntelDomain)


def _triggers_from_deltas(batch: IntelligenceDeltaBatch) -> list[RefreshTrigger]:
    mapping = {
        DeltaKind.PAWN_JOINED: RefreshTrigger.NEW_PAWN,
        DeltaKind.PAWN_DIED: RefreshTrigger.PAWN_DEATH,
        DeltaKind.MAJOR_INJURY: RefreshTrigger.MAJOR_INJURY,
        DeltaKind.RESEARCH_CHANGED: RefreshTrigger.RESEARCH_CHANGE,
        DeltaKind.BUILDING_COUNT_CHANGED: RefreshTrigger.BUILDING_CHANGE,
        DeltaKind.SHORTAGE: RefreshTrigger.SHORTAGE,
        DeltaKind.MAP_CHANGED: RefreshTrigger.MAP_FINGERPRINT_CHANGE,
        DeltaKind.FOOD_BAND_CHANGED: RefreshTrigger.SHORTAGE,
        DeltaKind.WEALTH_CHANGED: RefreshTrigger.STRATEGIC_POLL,
    }
    out: list[RefreshTrigger] = []
    seen: set[RefreshTrigger] = set()
    for delta in batch.deltas:
        trigger = mapping.get(delta.kind)
        if trigger is None or trigger in seen:
            continue
        seen.add(trigger)
        out.append(trigger)
    return out


class IntelligenceRefreshManager:
    """Decides which intelligence slices to recompute (no RIMAPI calls)."""

    def __init__(self) -> None:
        self._last_signature: SnapshotSignature | None = None
        self._completed_startup = False
        self._last_map_fingerprint: str | None = None
        self._startup_once_done: set[IntelDomain] = set()

    @property
    def last_signature(self) -> SnapshotSignature | None:
        return self._last_signature

    @property
    def completed_startup(self) -> bool:
        return self._completed_startup

    def reset(self) -> None:
        self._last_signature = None
        self._completed_startup = False
        self._last_map_fingerprint = None
        self._startup_once_done.clear()

    def plan(
        self,
        state: ColonyState,
        *,
        map_fingerprint: str | None = None,
        boundary: RefreshTrigger | None = None,
        force_full_startup: bool = False,
    ) -> tuple[RefreshPlan, IntelligenceDeltaBatch]:
        """Return refresh plan + meaningful deltas for this observation."""
        signature = build_signature(state, map_fingerprint=map_fingerprint)
        deltas = compute_deltas(self._last_signature, signature)

        triggers: list[RefreshTrigger] = []
        domains: set[IntelDomain] = set()
        notes: list[str] = []

        need_startup = force_full_startup or not self._completed_startup
        if need_startup:
            triggers.append(RefreshTrigger.FULL_STARTUP)
            domains |= _ALL_DOMAINS
            notes.append("FULL_STARTUP: all domains once")

        if boundary == RefreshTrigger.COMMANDER_BOUNDARY:
            triggers.append(RefreshTrigger.COMMANDER_BOUNDARY)
            domains |= set(_COMMANDER_DOMAINS)
            notes.append("COMMANDER_BOUNDARY refresh")
        elif boundary == RefreshTrigger.GRAND_BOUNDARY:
            triggers.append(RefreshTrigger.GRAND_BOUNDARY)
            domains |= set(_GRAND_DOMAINS)
            notes.append("GRAND_BOUNDARY refresh")
        elif boundary == RefreshTrigger.STRATEGIC_POLL:
            triggers.append(RefreshTrigger.STRATEGIC_POLL)
            for domain, cadence in DOMAIN_CADENCE.items():
                if cadence == RefreshCadence.STRATEGIC_POLL:
                    domains.add(domain)
            notes.append("STRATEGIC_POLL cadence domains")

        event_triggers = _triggers_from_deltas(deltas)
        for trigger in event_triggers:
            if trigger not in triggers:
                triggers.append(trigger)
            domains |= set(_EVENT_DOMAINS.get(trigger, frozenset()))

        # STATIC_PER_MAP: terrain reread only when fingerprint changes / unknown.
        terrain_reread = False
        fp = map_fingerprint
        if IntelDomain.LOCAL_MAP in domains:
            if fp is None:
                notes.append("LOCAL_MAP requested but fingerprint UNKNOWN — no terrain reread")
                domains.discard(IntelDomain.LOCAL_MAP)
            elif self._last_map_fingerprint is not None and fp == self._last_map_fingerprint:
                if RefreshTrigger.FULL_STARTUP not in triggers:
                    domains.discard(IntelDomain.LOCAL_MAP)
                    notes.append("map fingerprint unchanged — skip terrain reread")
                else:
                    # Startup may still use cached WorldCache terrain; flag not required.
                    notes.append("FULL_STARTUP LOCAL_MAP — prefer WorldCache; no forced re-poll")
            else:
                terrain_reread = True
                domains.add(IntelDomain.LOCAL_MAP)
                domains.add(IntelDomain.MAP_RESOURCES)
                if RefreshTrigger.MAP_FINGERPRINT_CHANGE not in triggers and (
                    self._last_map_fingerprint is not None
                ):
                    triggers.append(RefreshTrigger.MAP_FINGERPRINT_CHANGE)
                notes.append("map fingerprint changed or first sight — STATIC_PER_MAP refresh")

        # STARTUP_ONCE domains: after first completion, drop unless event/boundary.
        if self._completed_startup and RefreshTrigger.FULL_STARTUP not in triggers:
            for domain in (IntelDomain.WORLD, IntelDomain.DLC):
                if domain in domains and domain in self._startup_once_done:
                    if boundary not in {
                        RefreshTrigger.GRAND_BOUNDARY,
                        RefreshTrigger.COMMANDER_BOUNDARY,
                    }:
                        # Keep only if explicit event asked (WORLD rarely event-driven).
                        if domain == IntelDomain.WORLD and boundary is None:
                            domains.discard(domain)

        plan = RefreshPlan(
            triggers=triggers,
            domains=sorted(domains, key=lambda d: d.value),
            map_fingerprint=fp,
            terrain_reread_allowed=terrain_reread,
            notes=notes,
        )
        return plan, deltas

    def commit(
        self,
        plan: RefreshPlan,
        signature: SnapshotSignature,
        *,
        mark_startup_complete: bool = True,
    ) -> None:
        """Record that a planned refresh was applied (caller persists separately)."""
        self._last_signature = signature
        if plan.map_fingerprint:
            self._last_map_fingerprint = plan.map_fingerprint
        if RefreshTrigger.FULL_STARTUP in plan.triggers and mark_startup_complete:
            self._completed_startup = True
            self._startup_once_done |= set(plan.domains)

    def observe_and_plan(
        self,
        state: ColonyState,
        *,
        map_fingerprint: str | None = None,
        boundary: RefreshTrigger | None = None,
        force_full_startup: bool = False,
        auto_commit: bool = False,
    ) -> tuple[RefreshPlan, IntelligenceDeltaBatch, SnapshotSignature]:
        plan, deltas = self.plan(
            state,
            map_fingerprint=map_fingerprint,
            boundary=boundary,
            force_full_startup=force_full_startup,
        )
        signature = build_signature(state, map_fingerprint=map_fingerprint)
        if auto_commit:
            self.commit(plan, signature)
        return plan, deltas, signature
