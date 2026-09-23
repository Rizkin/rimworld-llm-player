"""Track D — delta engine: required kinds, no hunger noise, since-epoch query."""

from __future__ import annotations

from rimplayer.intelligence.deltas import build_signature, compute_deltas
from rimplayer.intelligence.fixtures_runtime import T1_STARTUP, T3_NEW_PAWN, build_scenario
from rimplayer.intelligence.models.persistence import DeltaKind, DossierMeta
from rimplayer.intelligence.store import IntelligenceStore
from rimplayer.models import FoodBand


def test_hunger_alone_produces_no_deltas() -> None:
    t1 = build_scenario(T1_STARTUP)
    prev = build_signature(t1["state"], map_fingerprint="fp-map-A")
    state = t1["state"].model_copy(deep=True)
    state.game_tick = int(state.game_tick or 0) + 10
    for p in state.pawns:
        p["needs"] = {"food": 0.01, "rest": 0.01, "comfort": 0.01, "joy": 0.01}
    cur = build_signature(state, map_fingerprint="fp-map-A")
    batch = compute_deltas(prev, cur)
    assert batch.deltas == []
    assert "hunger_tick" in batch.ignored_noise


def test_required_delta_kinds_emitted() -> None:
    t1 = build_scenario(T1_STARTUP)
    prev = build_signature(t1["state"], map_fingerprint="fp-map-A")
    t3 = build_scenario(T3_NEW_PAWN)
    state = t3["state"].model_copy(deep=True)
    # Force several kinds.
    state.derived.food_band = FoodBand.CRITICAL
    state.derived.food_days = 0.5
    state.buildings = list(state.buildings) + [{"id": 99, "def": "Wall"}]
    state.research = {"current": "Gunsmithing"}
    state.raw_fast = {"colony_wealth": 5000.0}
    cur = build_signature(state, map_fingerprint="fp-map-B")
    batch = compute_deltas(prev, cur)
    kinds = {d.kind for d in batch.deltas}
    assert DeltaKind.PAWN_JOINED in kinds
    assert DeltaKind.BUILDING_COUNT_CHANGED in kinds
    assert DeltaKind.RESEARCH_CHANGED in kinds
    assert DeltaKind.MAP_CHANGED in kinds
    assert DeltaKind.FOOD_BAND_CHANGED in kinds or DeltaKind.SHORTAGE in kinds
    assert DeltaKind.WEALTH_CHANGED in kinds


def test_deltas_since_epoch_query(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    t1 = build_scenario(T1_STARTUP)
    prev = build_signature(t1["state"], map_fingerprint="fp-map-A")
    t3 = build_scenario(T3_NEW_PAWN)
    cur = build_signature(t3["state"], map_fingerprint="fp-map-A")
    batch = compute_deltas(
        prev,
        cur,
        meta=DossierMeta(run_id="r", timeline_id="tl", game_tick=cur.game_tick),
    )
    store.persist_delta_batch(batch)
    since = store.deltas_since(since_tick=0, run_id="r", timeline_id="tl")
    assert len(since) == len(batch.deltas)
    assert all(row["game_tick"] > 0 for row in since)
    store.close()
