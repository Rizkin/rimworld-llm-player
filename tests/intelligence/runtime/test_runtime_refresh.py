"""Track B — IntelligenceRuntime + refresh classes / dependency graph."""

from __future__ import annotations

from rimplayer.intelligence.fixtures_runtime import (
    T1_STARTUP,
    T3_NEW_PAWN,
    T4_COMMANDER,
    T5_GRAND,
    build_scenario,
)
from rimplayer.intelligence.models.persistence import IntelDomain, RefreshClass, RefreshTrigger
from rimplayer.intelligence.refresh import (
    DOMAIN_DEPENDENTS,
    IntelligenceRefreshManager,
    expand_dependencies,
)
from rimplayer.intelligence.runtime import IntelligenceRuntime
from rimplayer.intelligence.store import IntelligenceStore


def test_dependency_graph_expands_pawns() -> None:
    expanded = expand_dependencies({IntelDomain.PAWNS})
    assert IntelDomain.HUMAN_CAPITAL in expanded
    assert IntelDomain.CAPABILITY in expanded
    assert IntelDomain.SYNTHESIS in expanded  # transitive via HUMAN_CAPITAL
    assert IntelDomain.PAWNS in DOMAIN_DEPENDENTS


def test_refresh_classes_on_hooks(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    runtime = IntelligenceRuntime(store, run_id="r1", timeline_id="t1")
    t1 = build_scenario(T1_STARTUP)
    r = runtime.on_startup_playing(
        t1["state"], raw=t1["raw"], map_fingerprint=t1["map_fingerprint"], bundle=t1["bundle"]
    )
    assert r.refresh_class == RefreshClass.FULL_STARTUP
    assert IntelDomain.WORLD in r.plan.domains

    t4 = build_scenario(T4_COMMANDER)
    r2 = runtime.before_commander(
        t4["state"], raw=t4["raw"], map_fingerprint=t4["map_fingerprint"], bundle=t4["bundle"]
    )
    assert r2.refresh_class == RefreshClass.COMMANDER_REFRESH

    t5 = build_scenario(T5_GRAND)
    r3 = runtime.before_grand(
        t5["state"], raw=t5["raw"], map_fingerprint=t5["map_fingerprint"], bundle=t5["bundle"]
    )
    assert r3.refresh_class == RefreshClass.GRAND_REFRESH
    store.close()


def test_event_triggers_and_coalesce(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    mgr = IntelligenceRefreshManager()
    t1 = build_scenario(T1_STARTUP)
    plan, deltas, sig = mgr.observe_and_plan(
        t1["state"], map_fingerprint="fp-map-A", force_full_startup=True, auto_commit=True
    )
    assert RefreshTrigger.FULL_STARTUP in plan.triggers

    t3 = build_scenario(T3_NEW_PAWN)
    mgr.enqueue({IntelDomain.ECONOMY}, [RefreshTrigger.SHORTAGE])
    plan2, deltas2, _ = mgr.observe_and_plan(
        t3["state"], map_fingerprint="fp-map-A", extra_triggers=[RefreshTrigger.NEW_PAWN]
    )
    assert plan2.coalesced is True
    assert IntelDomain.ECONOMY in plan2.domains
    kinds = {d.kind.value for d in deltas2.deltas}
    assert "PAWN_JOINED" in kinds
    store.close()


def test_runtime_persists_snapshot_ids(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    runtime = IntelligenceRuntime(store, run_id="r1", timeline_id="t1")
    t1 = build_scenario(T1_STARTUP)
    result = runtime.on_startup_playing(
        t1["state"], raw=t1["raw"], map_fingerprint=t1["map_fingerprint"], bundle=t1["bundle"]
    )
    assert result.intelligence_snapshot_id
    snap = store.latest_snapshot("WORLD") or store.latest_snapshot("SYNTHESIS")
    assert snap is not None
    assert snap.get("intelligence_snapshot_id")
    store.close()
