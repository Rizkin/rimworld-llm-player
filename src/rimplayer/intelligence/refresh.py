"""Intelligence refresh cadence manager (WAVE 2 / P50-01 Track B).

Refresh classes: FULL_STARTUP / FAST_DEPENDENCY / COMMANDER_REFRESH /
GRAND_REFRESH / EVENT_REFRESH. Dependency graph expands requested domains.
Coalescing/dedup merges same-class requests within a cycle.
"""

from __future__ import annotations

from rimplayer.intelligence.deltas import build_signature, compute_deltas
from rimplayer.intelligence.models.persistence import (
    DeltaKind,
    IntelDomain,
    IntelligenceDeltaBatch,
    RefreshCadence,
    RefreshClass,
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

# If A refreshes, also refresh dependents (closed under expansion).
DOMAIN_DEPENDENTS: dict[IntelDomain, frozenset[IntelDomain]] = {
    IntelDomain.PAWNS: frozenset(
        {IntelDomain.HUMAN_CAPITAL, IntelDomain.CAPABILITY, IntelDomain.COLONY_SYSTEMS}
    ),
    IntelDomain.HUMAN_CAPITAL: frozenset({IntelDomain.CAPABILITY, IntelDomain.SYNTHESIS}),
    IntelDomain.LOCAL_MAP: frozenset(
        {
            IntelDomain.MAP_RESOURCES,
            IntelDomain.CONSTRUCTION,
            IntelDomain.DEFENSE,
            IntelDomain.WILDLIFE,
        }
    ),
    IntelDomain.MAP_RESOURCES: frozenset({IntelDomain.ECONOMY, IntelDomain.CONSTRUCTION}),
    IntelDomain.ECONOMY: frozenset({IntelDomain.SYNTHESIS, IntelDomain.CONSTRUCTION}),
    IntelDomain.WORLD: frozenset({IntelDomain.QUESTS, IntelDomain.SYNTHESIS}),
    IntelDomain.QUESTS: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.COLONY_SYSTEMS: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.CONSTRUCTION: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.DEFENSE: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.DLC: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.WILDLIFE: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.CAPABILITY: frozenset({IntelDomain.SYNTHESIS}),
    IntelDomain.SYNTHESIS: frozenset(),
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
    RefreshTrigger.FOOD_DANGER: frozenset(
        {
            IntelDomain.ECONOMY,
            IntelDomain.COLONY_SYSTEMS,
            IntelDomain.SYNTHESIS,
        }
    ),
    RefreshTrigger.QUEST_CHANGE: frozenset(
        {IntelDomain.QUESTS, IntelDomain.WORLD, IntelDomain.SYNTHESIS}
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

_FAST_DEPENDENCY_SEED = frozenset(
    {
        IntelDomain.PAWNS,
        IntelDomain.COLONY_SYSTEMS,
        IntelDomain.ECONOMY,
    }
)

_ALL_DOMAINS = frozenset(IntelDomain)

_CLASS_FROM_BOUNDARY: dict[RefreshTrigger, RefreshClass] = {
    RefreshTrigger.FULL_STARTUP: RefreshClass.FULL_STARTUP,
    RefreshTrigger.COMMANDER_BOUNDARY: RefreshClass.COMMANDER_REFRESH,
    RefreshTrigger.GRAND_BOUNDARY: RefreshClass.GRAND_REFRESH,
    RefreshTrigger.STRATEGIC_POLL: RefreshClass.FAST_DEPENDENCY,
}


def expand_dependencies(domains: set[IntelDomain]) -> set[IntelDomain]:
    """Close domain set under DOMAIN_DEPENDENTS."""
    out = set(domains)
    changed = True
    while changed:
        changed = False
        for domain in list(out):
            deps = DOMAIN_DEPENDENTS.get(domain, frozenset())
            for dep in deps:
                if dep not in out:
                    out.add(dep)
                    changed = True
    return out


def _triggers_from_deltas(batch: IntelligenceDeltaBatch) -> list[RefreshTrigger]:
    mapping = {
        DeltaKind.PAWN_JOINED: RefreshTrigger.NEW_PAWN,
        DeltaKind.PAWN_DIED: RefreshTrigger.PAWN_DEATH,
        DeltaKind.MAJOR_INJURY: RefreshTrigger.MAJOR_INJURY,
        DeltaKind.RESEARCH_CHANGED: RefreshTrigger.RESEARCH_CHANGE,
        DeltaKind.BUILDING_COUNT_CHANGED: RefreshTrigger.BUILDING_CHANGE,
        DeltaKind.SHORTAGE: RefreshTrigger.SHORTAGE,
        DeltaKind.MAP_CHANGED: RefreshTrigger.MAP_FINGERPRINT_CHANGE,
        DeltaKind.FOOD_BAND_CHANGED: RefreshTrigger.FOOD_DANGER,
        DeltaKind.WEALTH_CHANGED: RefreshTrigger.STRATEGIC_POLL,
        DeltaKind.QUEST_CHANGED: RefreshTrigger.QUEST_CHANGE,
        DeltaKind.CAPABILITY_CHANGED: RefreshTrigger.NEW_PAWN,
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


def _resolve_refresh_class(
    triggers: list[RefreshTrigger],
    *,
    boundary: RefreshTrigger | None,
) -> RefreshClass:
    if RefreshTrigger.FULL_STARTUP in triggers:
        return RefreshClass.FULL_STARTUP
    if boundary == RefreshTrigger.GRAND_BOUNDARY or RefreshTrigger.GRAND_BOUNDARY in triggers:
        return RefreshClass.GRAND_REFRESH
    if (
        boundary == RefreshTrigger.COMMANDER_BOUNDARY
        or RefreshTrigger.COMMANDER_BOUNDARY in triggers
    ):
        return RefreshClass.COMMANDER_REFRESH
    eventish = {
        RefreshTrigger.NEW_PAWN,
        RefreshTrigger.PAWN_DEATH,
        RefreshTrigger.MAJOR_INJURY,
        RefreshTrigger.EQUIPMENT_CHANGE,
        RefreshTrigger.RESEARCH_CHANGE,
        RefreshTrigger.BUILDING_CHANGE,
        RefreshTrigger.SHORTAGE,
        RefreshTrigger.FOOD_DANGER,
        RefreshTrigger.QUEST_CHANGE,
        RefreshTrigger.MAP_FINGERPRINT_CHANGE,
    }
    if any(t in eventish for t in triggers):
        return RefreshClass.EVENT_REFRESH
    return RefreshClass.FAST_DEPENDENCY


class IntelligenceRefreshManager:
    """Decides which intelligence slices to recompute (no RIMAPI calls)."""

    def __init__(self) -> None:
        self._last_signature: SnapshotSignature | None = None
        self._completed_startup = False
        self._last_map_fingerprint: str | None = None
        self._startup_once_done: set[IntelDomain] = set()
        self._pending_domains: set[IntelDomain] = set()
        self._pending_triggers: list[RefreshTrigger] = []
        self._pending_class: RefreshClass | None = None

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
        self._pending_domains.clear()
        self._pending_triggers.clear()
        self._pending_class = None

    def plan(
        self,
        state: ColonyState,
        *,
        map_fingerprint: str | None = None,
        boundary: RefreshTrigger | None = None,
        force_full_startup: bool = False,
        refresh_class: RefreshClass | None = None,
        extra_triggers: list[RefreshTrigger] | None = None,
    ) -> tuple[RefreshPlan, IntelligenceDeltaBatch]:
        """Return refresh plan + meaningful deltas for this observation."""
        signature = build_signature(state, map_fingerprint=map_fingerprint)
        deltas = compute_deltas(self._last_signature, signature)

        triggers: list[RefreshTrigger] = []
        domains: set[IntelDomain] = set()
        notes: list[str] = []
        coalesced = False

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
            domains |= set(_FAST_DEPENDENCY_SEED)
            notes.append("STRATEGIC_POLL / FAST_DEPENDENCY cadence domains")

        if refresh_class == RefreshClass.FAST_DEPENDENCY and not need_startup:
            domains |= set(_FAST_DEPENDENCY_SEED)
            if RefreshTrigger.STRATEGIC_POLL not in triggers:
                triggers.append(RefreshTrigger.STRATEGIC_POLL)
            notes.append("explicit FAST_DEPENDENCY class")
        elif refresh_class == RefreshClass.COMMANDER_REFRESH and not need_startup:
            domains |= set(_COMMANDER_DOMAINS)
            if RefreshTrigger.COMMANDER_BOUNDARY not in triggers:
                triggers.append(RefreshTrigger.COMMANDER_BOUNDARY)
        elif refresh_class == RefreshClass.GRAND_REFRESH and not need_startup:
            domains |= set(_GRAND_DOMAINS)
            if RefreshTrigger.GRAND_BOUNDARY not in triggers:
                triggers.append(RefreshTrigger.GRAND_BOUNDARY)
        elif refresh_class == RefreshClass.FULL_STARTUP:
            domains |= _ALL_DOMAINS
            if RefreshTrigger.FULL_STARTUP not in triggers:
                triggers.append(RefreshTrigger.FULL_STARTUP)

        event_triggers = _triggers_from_deltas(deltas)
        for trigger in event_triggers:
            if trigger not in triggers:
                triggers.append(trigger)
            domains |= set(_EVENT_DOMAINS.get(trigger, frozenset()))

        for trigger in extra_triggers or []:
            if trigger not in triggers:
                triggers.append(trigger)
            domains |= set(_EVENT_DOMAINS.get(trigger, frozenset()))

        # Coalesce pending same-cycle requests.
        if self._pending_domains:
            before = set(domains)
            domains |= self._pending_domains
            for t in self._pending_triggers:
                if t not in triggers:
                    triggers.append(t)
            coalesced = domains != before or bool(self._pending_triggers)
            if coalesced:
                notes.append("coalesced pending refresh domains/triggers")
            self._pending_domains.clear()
            self._pending_triggers.clear()
            self._pending_class = None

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
                        if domain == IntelDomain.WORLD and boundary is None:
                            domains.discard(domain)

        before_expand = set(domains)
        domains = expand_dependencies(domains)
        if domains != before_expand:
            notes.append(
                "dependency expansion +"
                + ",".join(sorted(d.value for d in (domains - before_expand)))
            )

        # Dedup domain list (set) + trigger list.
        deduped_triggers: list[RefreshTrigger] = []
        seen_t: set[RefreshTrigger] = set()
        for t in triggers:
            if t in seen_t:
                continue
            seen_t.add(t)
            deduped_triggers.append(t)

        resolved_class = refresh_class or _resolve_refresh_class(
            deduped_triggers, boundary=boundary
        )

        plan = RefreshPlan(
            refresh_class=resolved_class,
            triggers=deduped_triggers,
            domains=sorted(domains, key=lambda d: d.value),
            map_fingerprint=fp,
            terrain_reread_allowed=terrain_reread,
            coalesced=coalesced,
            notes=notes,
        )
        return plan, deltas

    def enqueue(self, domains: set[IntelDomain], triggers: list[RefreshTrigger]) -> None:
        """Queue domains/triggers for coalescing into the next plan() call."""
        self._pending_domains |= domains
        for t in triggers:
            if t not in self._pending_triggers:
                self._pending_triggers.append(t)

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
        refresh_class: RefreshClass | None = None,
        extra_triggers: list[RefreshTrigger] | None = None,
        auto_commit: bool = False,
    ) -> tuple[RefreshPlan, IntelligenceDeltaBatch, SnapshotSignature]:
        plan, deltas = self.plan(
            state,
            map_fingerprint=map_fingerprint,
            boundary=boundary,
            force_full_startup=force_full_startup,
            refresh_class=refresh_class,
            extra_triggers=extra_triggers,
        )
        signature = build_signature(state, map_fingerprint=map_fingerprint)
        if auto_commit:
            self.commit(plan, signature)
        return plan, deltas, signature
