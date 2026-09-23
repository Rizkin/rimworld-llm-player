"""Focused WAVE 2 Agent J tests: persistence / refresh / deltas (offline)."""

from __future__ import annotations

import ast
from pathlib import Path

from rimplayer.intelligence.deltas import build_signature, compute_deltas
from rimplayer.intelligence.diagnostics import INTEL_FAILURE_CLASSES, INTEL_PERSIST_FAILED
from rimplayer.intelligence.models.persistence import (
    DeltaKind,
    DossierMeta,
    IntelDomain,
    IntelligenceDelta,
    RefreshTrigger,
)
from rimplayer.intelligence.refresh import IntelligenceRefreshManager
from rimplayer.intelligence.store import SCHEMA_VERSION, IntelligenceStore
from rimplayer.models import FoodBand
from rimplayer.state import ColonyState, DerivedMetrics, compute_derived

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"


def _imports_forbidden(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    banned = {
        "rimplayer.executor",
        "rimplayer.transport",
        "rimplayer.authorization",
        "rimplayer.ledger",
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in banned or any(alias.name.startswith(f"{b}.") for b in banned):
                    found.append(alias.name)
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module in banned or any(node.module.startswith(f"{b}.") for b in banned):
                found.append(node.module)
            if node.module == "rimplayer" and any(
                a.name in {"executor", "transport", "authorization", "ledger"} for a in node.names
            ):
                found.append(f"rimplayer.{next(a.name for a in node.names)}")
    return found


def test_agent_j_modules_do_not_import_mutation_or_ledger() -> None:
    offenders: list[str] = []
    owned = (
        ROOT / "store.py",
        ROOT / "refresh.py",
        ROOT / "deltas.py",
        ROOT / "diagnostics.py",
        ROOT / "models" / "persistence.py",
    )
    for path in owned:
        for hit in _imports_forbidden(path):
            offenders.append(f"{path.relative_to(ROOT)}:{hit}")
    assert offenders == []


def _state(*, pawns: list[dict], tick: int = 1000, **kwargs: object) -> ColonyState:
    state = ColonyState(
        game_tick=tick,
        pawns=pawns,
        buildings=list(kwargs.get("buildings") or []),  # type: ignore[arg-type]
        research=dict(kwargs.get("research") or {}),  # type: ignore[arg-type]
        resources=dict(kwargs.get("resources") or {}),  # type: ignore[arg-type]
        raw_fast=dict(kwargs.get("raw_fast") or {}),  # type: ignore[arg-type]
    )
    if "food_band" in kwargs or "food_days" in kwargs or "medicine" in kwargs:
        state.derived = DerivedMetrics(
            living_colonists=len(state.living()),
            food_band=kwargs.get("food_band", FoodBand.STABLE),  # type: ignore[arg-type]
            food_days=float(kwargs.get("food_days", 10.0)),  # type: ignore[arg-type]
            medicine=float(kwargs.get("medicine", 5.0)),  # type: ignore[arg-type]
            bleeding_count=int(kwargs.get("bleeding_count", 0)),  # type: ignore[arg-type]
        )
    else:
        state.derived = compute_derived(state)
    return state


def test_full_startup_then_skip_terrain_on_stable_fingerprint() -> None:
    mgr = IntelligenceRefreshManager()
    state = _state(pawns=[{"id": 1, "name": "A"}], tick=10)
    plan1, deltas1, sig1 = mgr.observe_and_plan(
        state, map_fingerprint="fp-aaa", force_full_startup=True, auto_commit=True
    )
    assert RefreshTrigger.FULL_STARTUP in plan1.triggers
    assert IntelDomain.LOCAL_MAP in plan1.domains
    assert deltas1.deltas == []

    plan2, _, _ = mgr.observe_and_plan(state, map_fingerprint="fp-aaa", auto_commit=True)
    assert RefreshTrigger.FULL_STARTUP not in plan2.triggers
    assert IntelDomain.LOCAL_MAP not in plan2.domains
    assert plan2.terrain_reread_allowed is False
    assert sig1.map_fingerprint == "fp-aaa"


def test_map_fingerprint_change_allows_terrain_reread() -> None:
    mgr = IntelligenceRefreshManager()
    state = _state(pawns=[{"id": 1}], tick=1)
    mgr.observe_and_plan(state, map_fingerprint="fp-1", force_full_startup=True, auto_commit=True)
    plan, deltas, _ = mgr.observe_and_plan(state, map_fingerprint="fp-2", auto_commit=True)
    assert plan.terrain_reread_allowed is True
    assert IntelDomain.LOCAL_MAP in plan.domains
    assert any(d.kind == DeltaKind.MAP_CHANGED for d in deltas.deltas)


def test_pawn_join_and_death_deltas_trigger_domains() -> None:
    mgr = IntelligenceRefreshManager()
    s1 = _state(pawns=[{"id": 1}, {"id": 2}], tick=100)
    mgr.observe_and_plan(s1, map_fingerprint="fp", force_full_startup=True, auto_commit=True)
    s2 = _state(pawns=[{"id": 1}, {"id": 3}], tick=200)
    plan, deltas, _ = mgr.observe_and_plan(s2, map_fingerprint="fp", auto_commit=True)
    kinds = {d.kind for d in deltas.deltas}
    assert DeltaKind.PAWN_DIED in kinds
    assert DeltaKind.PAWN_JOINED in kinds
    assert RefreshTrigger.NEW_PAWN in plan.triggers
    assert RefreshTrigger.PAWN_DEATH in plan.triggers
    assert IntelDomain.HUMAN_CAPITAL in plan.domains
    assert IntelDomain.CAPABILITY in plan.domains


def test_hunger_noise_does_not_emit_delta() -> None:
    prev = build_signature(_state(pawns=[{"id": 1, "needs": {"hunger": 0.9}}], tick=1))
    cur = build_signature(_state(pawns=[{"id": 1, "needs": {"hunger": 0.1}}], tick=2))
    batch = compute_deltas(prev, cur)
    assert batch.deltas == []
    assert "hunger_tick" in batch.ignored_noise


def test_commander_and_grand_boundaries() -> None:
    mgr = IntelligenceRefreshManager()
    state = _state(pawns=[{"id": 1}], tick=5)
    mgr.observe_and_plan(state, map_fingerprint="fp", force_full_startup=True, auto_commit=True)
    cmd, _, _ = mgr.observe_and_plan(
        state, map_fingerprint="fp", boundary=RefreshTrigger.COMMANDER_BOUNDARY
    )
    assert RefreshTrigger.COMMANDER_BOUNDARY in cmd.triggers
    assert IntelDomain.PAWNS in cmd.domains
    # P50-01 dependency graph expands SYNTHESIS from commander domain set.
    assert IntelDomain.SYNTHESIS in cmd.domains

    grand, _, _ = mgr.observe_and_plan(
        state, map_fingerprint="fp", boundary=RefreshTrigger.GRAND_BOUNDARY
    )
    assert RefreshTrigger.GRAND_BOUNDARY in grand.triggers
    assert IntelDomain.SYNTHESIS in grand.domains
    assert IntelDomain.WORLD in grand.domains


def test_store_persists_summaries_not_cell_grids(tmp_path: Path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    assert store.schema_version() == SCHEMA_VERSION
    meta = DossierMeta(
        run_id="run-1",
        timeline_id="tl-1",
        game_tick=42,
        version="1",
        map_fingerprint="fp-xyz",
    )
    store.persist_snapshot(
        meta=meta,
        domain="ECONOMY",
        summary={
            "wealth": {"current": {"value": 1200.0}},
            "cells": [1, 2, 3],
            "grid": {"huge": True},
        },
    )
    latest = store.latest_snapshot("ECONOMY")
    assert latest is not None
    assert latest["summary"].get("wealth", {}).get("current", {}).get("value") == 1200.0
    assert "cells" not in latest["summary"]
    assert "grid" not in latest["summary"]
    assert store.latest_wealth() == 1200.0

    store.persist_map_candidates(
        meta=meta,
        candidates=[
            {
                "candidate_id": "base_0",
                "reasons": ["open field"],
                "cells": [{"x": 1, "z": 2}] * 50,
            }
        ],
    )
    cands = store.map_candidates_for_fingerprint("fp-xyz")
    assert len(cands) == 1
    assert cands[0]["candidate_id"] == "base_0"
    assert "cells" not in cands[0]

    store.persist_map_candidates(
        meta=meta.model_copy(update={"game_tick": 99}),
        candidates=[{"candidate_id": "base_0", "reasons": ["updated"]}],
    )
    cands2 = store.map_candidates_for_fingerprint("fp-xyz")
    assert len(cands2) == 1
    assert cands2[0]["reasons"] == ["updated"]
    assert cands2[0]["game_tick"] == 99

    delta = IntelligenceDelta(
        delta_id="d1",
        kind=DeltaKind.WEALTH_CHANGED,
        domain=IntelDomain.ECONOMY,
        summary="wealth up",
        game_tick=42,
    )
    store.persist_delta(meta=meta, delta=delta)
    assert store.count_rows("strategic_deltas") == 1
    store.close()


def test_intel_failure_classes_documented() -> None:
    assert INTEL_PERSIST_FAILED in INTEL_FAILURE_CLASSES
    assert all(c.startswith("INTEL_") for c in INTEL_FAILURE_CLASSES)


def test_models_package_exports_wave1_and_persistence() -> None:
    from rimplayer.intelligence.models import (
        LocalMapDossier,
        RefreshPlan,
        ResourceDossier,
        WildlifeDossier,
    )

    assert LocalMapDossier is not None
    assert ResourceDossier is not None
    assert WildlifeDossier is not None
    assert RefreshPlan is not None


def test_shortage_and_wealth_deltas() -> None:
    s_prev = _state(
        pawns=[{"id": 1}],
        tick=1,
        food_days=5.0,
        food_band=FoodBand.STABLE,
        medicine=5.0,
        raw_fast={"colony_wealth": 1000.0},
    )
    s_cur = _state(
        pawns=[{"id": 1}],
        tick=2,
        food_days=1.0,
        food_band=FoodBand.CRITICAL,
        medicine=0.0,
        raw_fast={"colony_wealth": 1200.0},
    )
    prev = build_signature(s_prev)
    cur = build_signature(s_cur)
    batch = compute_deltas(prev, cur)
    kinds = {d.kind for d in batch.deltas}
    assert DeltaKind.FOOD_BAND_CHANGED in kinds
    assert DeltaKind.SHORTAGE in kinds
    assert DeltaKind.WEALTH_CHANGED in kinds
