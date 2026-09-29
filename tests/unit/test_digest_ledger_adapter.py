"""Offline ledger adapter: point-in-time reconstruction used by the Phase 4 corpus."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from rimplayer.digest.corpus import inputs_from_ledger, open_ledger, safety_event_ticks

SCHEMA = """
create table dashboard_metric_samples (run_id text, game_tick int, population int, food_days real, medicine real,
  meal_count int, raw_food_count int, power_generation real, power_margin real, critical_unpowered int,
  hostile_count int, under_attack int, population_downed int, outside_temperature real, research_project text,
  wealth real);
create table alerts (run_id text, normalized_kind text, severity int, label text, first_seen_tick int,
  cleared_tick int);
create table commitments (commitment_id text, run_id text, objective_id text, domain text, status text,
  created_tick int, due_tick int, closed_tick int);
create table commitment_events (id integer primary key, commitment_id text, tick int, to_status text);
"""


def _ledger(tmp_path: Path) -> Path:
    path = tmp_path / "rimplayer.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executemany(
        "insert into dashboard_metric_samples (run_id, game_tick, population, food_days, hostile_count, "
        "under_attack, population_downed) values (?,?,?,?,?,?,?)",
        [("r", 1000, 3, 5.0, 0, 0, 0), ("r", 20000, 3, 0.5, 4, 1, 1)],
    )
    conn.executemany(
        "insert into alerts values (?,?,?,?,?,?)",
        [
            ("r", "FIRE_ACTIVE", 60, "Fire!", 19000, 21000),
            ("r", "STARVATION", 60, "Starvation", 5000, 6000),
            ("other", "RAID", 60, "Raid", 19000, None),
        ],
    )
    conn.execute("insert into commitments values ('c1','r','food.stock_days','FOOD','EXPIRED',10000,30000,25000)")
    conn.executemany(
        "insert into commitment_events (commitment_id, tick, to_status) values (?,?,?)",
        [("c1", 10000, "PLANNED"), ("c1", 12000, "ACTIVE"), ("c1", 25000, "EXPIRED")],
    )
    conn.commit()
    conn.close()
    return path


def test_point_in_time_inputs(tmp_path: Path) -> None:
    conn = open_ledger(_ledger(tmp_path))
    inputs = inputs_from_ledger(conn, 20000, run_id="r")
    assert {a.kind for a in inputs.alerts} == {"FIRE_ACTIVE"}
    assert inputs.scalars.hostile_count == 4 and inputs.scalars.under_attack is True
    assert [(c.status, c.closed_tick) for c in inputs.commitments] == [("ACTIVE", None)]
    assert [s.tick for s in inputs.history] == [1000, 20000]
    later = inputs_from_ledger(conn, 26000, run_id="r")
    assert later.commitments[0].status == "EXPIRED"
    assert later.alerts == []


def test_stale_sample_is_unobserved(tmp_path: Path) -> None:
    conn = open_ledger(_ledger(tmp_path))
    inputs = inputs_from_ledger(conn, 10000, run_id="r")
    assert inputs.scalars.hostile_count is None and inputs.scalars.food_days is None
    assert "metric_sample" in inputs.missing_sources


def test_safety_event_ticks(tmp_path: Path) -> None:
    conn = open_ledger(_ledger(tmp_path))
    events = safety_event_ticks(conn)
    tags = {tag for _, tag, _ in events}
    assert {"alert:FIRE_ACTIVE", "alert:STARVATION", "alert:RAID", "hostiles_peak", "downed_peak"} <= tags
