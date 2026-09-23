"""Track C — store additive columns, migration, rollback, map fingerprint."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from rimplayer.intelligence.models.common import FieldProvenance
from rimplayer.intelligence.models.persistence import (
    DeltaKind,
    DossierMeta,
    IntelDomain,
    IntelligenceDelta,
)
from rimplayer.intelligence.store import SCHEMA_VERSION, IntelligenceStore


def _v1_db(path: Path) -> None:
    """Create a minimal schema-v1 intelligence.db for migration testing."""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta(key, value) VALUES ('schema_version', '1');
        CREATE TABLE intelligence_snapshots (
            id TEXT PRIMARY KEY,
            run_id TEXT,
            timeline_id TEXT,
            game_tick INTEGER NOT NULL,
            version TEXT NOT NULL,
            map_fingerprint TEXT,
            domain TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO intelligence_snapshots(
            id, run_id, timeline_id, game_tick, version, map_fingerprint,
            domain, summary_json, created_at
        ) VALUES (
            'old1', 'run-old', 'tl-old', 100, '1', 'fp-a',
            'WORLD', '{"ok": true}', '2020-01-01T00:00:00+00:00'
        );
        """
    )
    conn.commit()
    conn.close()


def test_migration_from_v1_adds_columns(tmp_path) -> None:
    path = tmp_path / "legacy.db"
    _v1_db(path)
    store = IntelligenceStore(path)
    assert store.schema_version() == SCHEMA_VERSION
    cols = {
        row[1]
        for row in store._conn.execute("PRAGMA table_info(intelligence_snapshots)").fetchall()
    }
    assert "intelligence_snapshot_id" in cols
    assert "refresh_reason" in cols
    assert "provenance" in cols
    assert "invalidated" in cols
    # Legacy row still readable.
    snap = store.latest_snapshot("WORLD")
    assert snap is not None
    assert snap["summary"]["ok"] is True
    store.close()


def test_persist_carries_identity_and_fingerprint(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    meta = DossierMeta(
        run_id="run1",
        timeline_id="tl1",
        game_tick=500,
        map_fingerprint="fp-xyz",
        intelligence_snapshot_id="snap-1",
        refresh_reason="FULL_STARTUP",
        provenance=FieldProvenance.DERIVED,
    )
    store.persist_snapshot(meta=meta, domain="LOCAL_MAP", summary={"w": 1})
    store.persist_map_candidates(
        meta=meta,
        candidates=[{"candidate_id": "c1", "score": 1}],
    )
    cands = store.map_candidates_for_fingerprint("fp-xyz")
    assert len(cands) == 1
    assert cands[0]["candidate_id"] == "c1"
    assert cands[0]["intelligence_snapshot_id"] == "snap-1"
    snap = store.latest_snapshot("LOCAL_MAP")
    assert snap["run_id"] == "run1"
    assert snap["intelligence_snapshot_id"] == "snap-1"
    assert snap["refresh_reason"] == "FULL_STARTUP"
    store.close()


def test_rollback_invalidation_hook(tmp_path) -> None:
    store = IntelligenceStore(tmp_path / "intel.db")
    for tick in (100, 200, 300):
        meta = DossierMeta(
            run_id="run1",
            timeline_id="tl1",
            game_tick=tick,
            intelligence_snapshot_id=f"s{tick}",
            refresh_reason="EVENT_REFRESH",
        )
        store.persist_snapshot(meta=meta, domain="ECONOMY", summary={"tick": tick})
        store.persist_delta(
            meta=meta,
            delta=IntelligenceDelta(
                delta_id=f"d{tick}",
                kind=DeltaKind.WEALTH_CHANGED,
                domain=IntelDomain.ECONOMY,
                summary=f"tick {tick}",
                game_tick=tick,
            ),
        )
    n = store.invalidate_after_tick(timeline_id="tl1", after_tick=150)
    assert n >= 2
    # Latest ECONOMY should now be tick 100 (200/300 invalidated).
    snap = store.latest_snapshot("ECONOMY")
    assert snap is not None
    assert snap["game_tick"] == 100
    assert store.count_rows("strategic_deltas") == 1
    assert store.count_rows("strategic_deltas", include_invalidated=True) == 3
    store.close()
