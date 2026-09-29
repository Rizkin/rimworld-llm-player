from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.logging import get_logger

log = get_logger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ai_mode TEXT,
    code_commit TEXT,
    config_hash TEXT,
    outcome TEXT,
    extra_json TEXT
);
CREATE TABLE IF NOT EXISTS timelines (
    timeline_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    parent_timeline_id TEXT,
    created_at TEXT NOT NULL,
    save_name TEXT,
    world_seed TEXT,
    starting_tile TEXT,
    map_id INTEGER
);
CREATE TABLE IF NOT EXISTS actions (
    intent_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    map_id INTEGER,
    world_seed TEXT,
    starting_tile TEXT,
    source TEXT,
    kind TEXT,
    semantic TEXT,
    priority INTEGER,
    args_json TEXT,
    result TEXT,
    category TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_actions (
    intent_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    kind TEXT,
    semantic TEXT,
    args_json TEXT,
    created_game_tick INTEGER,
    deadline_game_tick INTEGER,
    invalidated INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS planner_decisions (
    decision_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    route TEXT,
    proposal_json TEXT,
    confidence REAL,
    result TEXT,
    created_at TEXT NOT NULL,
    invalidated INTEGER DEFAULT 0,
    trigger TEXT,
    strategy_title TEXT,
    strategy_summary TEXT,
    short_rationale TEXT,
    objectives_json TEXT,
    concerns_json TEXT,
    strategy_card_ids_json TEXT,
    rejected_json TEXT
);
CREATE TABLE IF NOT EXISTS capability_probes (
    probe_id TEXT PRIMARY KEY,
    captured_at TEXT NOT NULL,
    kind TEXT,
    payload_json TEXT
);
CREATE TABLE IF NOT EXISTS save_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    save_name TEXT,
    game_tick INTEGER,
    verified INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    extra_json TEXT
);
CREATE TABLE IF NOT EXISTS failures (
    failure_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    category TEXT NOT NULL,
    message TEXT,
    diagnostic_json TEXT,
    created_at TEXT NOT NULL,
    component TEXT,
    severity TEXT,
    exception_type TEXT,
    traceback TEXT,
    recoverable INTEGER,
    fallback_used TEXT,
    correlation_json TEXT,
    occurrence_count INTEGER DEFAULT 1,
    first_seen_at TEXT,
    last_seen_at TEXT,
    fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    map_id INTEGER,
    label TEXT NOT NULL,
    normalized_kind TEXT,
    priority TEXT,
    explanation TEXT,
    targets_json TEXT,
    first_seen_tick INTEGER,
    first_seen_day INTEGER,
    last_seen_tick INTEGER,
    cleared_tick INTEGER,
    active INTEGER DEFAULT 1,
    first_seen_wall_time TEXT,
    last_seen_wall_time TEXT,
    raw_payload_json TEXT,
    category TEXT,
    severity INTEGER,
    source_key TEXT,
    source_type TEXT,
    summary TEXT,
    fingerprint TEXT,
    lifecycle_state TEXT,
    affected_entities_json TEXT,
    metadata_json TEXT,
    actionable INTEGER DEFAULT 0,
    lethal_risk INTEGER DEFAULT 0,
    source_confidence REAL,
    occurrence_count INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_events (
    event_id TEXT PRIMARY KEY,
    alert_instance_id TEXT NOT NULL,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    wall_time TEXT NOT NULL,
    event_type TEXT NOT NULL,
    old_severity INTEGER,
    new_severity INTEGER,
    handler TEXT,
    result TEXT
);
CREATE TABLE IF NOT EXISTS strategic_memory (
    memory_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    kind TEXT,
    payload_json TEXT,
    created_at TEXT NOT NULL,
    invalidated INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS dashboard_snapshots (
    run_id TEXT PRIMARY KEY,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS controller_heartbeats (
    run_id TEXT PRIMARY KEY,
    state_hint TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dashboard_metric_samples (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    game_tick INTEGER NOT NULL,
    population INTEGER,
    food_days REAL,
    outside_temperature REAL,
    active_critical_alerts INTEGER,
    active_high_alerts INTEGER,
    combat_phase TEXT,
    power_generation REAL,
    power_demand REAL,
    power_margin REAL,
    critical_unpowered INTEGER,
    wealth REAL,
    research_project TEXT,
    research_progress REAL,
    medicine REAL,
    meal_count INTEGER,
    raw_food_count INTEGER,
    population_downed INTEGER,
    hostile_count INTEGER,
    under_attack INTEGER,
    grand_status TEXT,
    commander_status TEXT,
    needle_runtime TEXT,
    ai_mode TEXT,
    grand_latency_ms REAL,
    commander_latency_ms REAL,
    needle_latency_ms REAL,
    rag_mode TEXT,
    rag_latency_ms REAL,
    rag_selected_count INTEGER,
    loop_duration_ms REAL,
    controller_loop_ms REAL,
    intelligence_refresh_ms REAL,
    observer_poll_latency_ms REAL,
    get_count_per_min REAL,
    mutation_count_per_min REAL,
    controller_rss_mb REAL,
    dashboard_rss_mb REAL,
    sqlite_size_mb REAL,
    log_size_mb REAL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategic_epochs (
    epoch_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    start_tick INTEGER,
    start_day REAL,
    end_tick INTEGER,
    end_day REAL,
    planned_end_day REAL,
    personality_name TEXT,
    policy_vector_json TEXT,
    commander_model TEXT,
    short_rationale TEXT,
    plan_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS strategic_objectives (
    objective_id TEXT PRIMARY KEY,
    epoch_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    parent_objective_id TEXT,
    layer TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_review_requests (
    request_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    epoch_id TEXT,
    reason TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    invalidated INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS grand_strategy_cycles (
    grand_strategy_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    start_tick INTEGER NOT NULL,
    end_tick INTEGER,
    planned_end_tick INTEGER NOT NULL,
    personality TEXT,
    model TEXT,
    provider TEXT,
    dossier_hash TEXT,
    strategic_thesis TEXT,
    doctrine_json TEXT NOT NULL,
    risk_register_json TEXT,
    phase_guidance_json TEXT,
    analysis_summary TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS grand_strategy_objectives (
    objective_id TEXT NOT NULL,
    grand_strategy_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    outcome TEXT,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (grand_strategy_id, objective_id)
);
CREATE TABLE IF NOT EXISTS grand_strategy_reviews (
    review_id TEXT PRIMARY KEY,
    grand_strategy_id TEXT,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    record_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS grand_strategy_requests (
    request_id TEXT PRIMARY KEY,
    grand_strategy_id TEXT,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    reason TEXT NOT NULL,
    evidence TEXT NOT NULL,
    created_tick INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS blocking_dialog_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    day INTEGER,
    fingerprint TEXT NOT NULL,
    category TEXT,
    severity TEXT,
    title TEXT,
    body_hash TEXT,
    body_summary TEXT,
    status TEXT,
    action TEXT,
    window_type TEXT,
    first_seen_tick INTEGER,
    attempt_count INTEGER DEFAULT 0,
    escalated INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS blocking_dialog_attempts (
    attempt_id TEXT PRIMARY KEY,
    event_id TEXT,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    day INTEGER,
    fingerprint TEXT NOT NULL,
    attempt_number INTEGER,
    action TEXT,
    strategy TEXT,
    success INTEGER,
    error TEXT,
    assigned_name TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS blocking_dialog_resolutions (
    resolution_id TEXT PRIMARY KEY,
    event_id TEXT,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    day INTEGER,
    fingerprint TEXT NOT NULL,
    category TEXT,
    title TEXT,
    body_hash TEXT,
    body_summary TEXT,
    status TEXT,
    action TEXT,
    success INTEGER,
    error TEXT,
    resolved_at TEXT,
    escalated INTEGER DEFAULT 0,
    assigned_name TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS blocking_dialog_names (
    name_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    timeline_id TEXT,
    kind TEXT NOT NULL,
    assigned_name TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, fingerprint)
);
CREATE TABLE IF NOT EXISTS controller_config_requests (
    request_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    config_type TEXT NOT NULL,
    requested_value_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    applied_tick INTEGER,
    error TEXT
);
CREATE TABLE IF NOT EXISTS run_controller_config (
    run_id TEXT PRIMARY KEY,
    personality_json TEXT,
    cadence_json TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_retrievals (
    retrieval_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    layer TEXT,
    query_json TEXT,
    card_ids_json TEXT,
    source_ids_json TEXT,
    fact_count INTEGER,
    strategy_count INTEGER,
    playbook_count INTEGER,
    context_chars INTEGER,
    corpus_fingerprint TEXT,
    kb_mode TEXT,
    latency_ms REAL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rag_retrievals (
    retrieval_id TEXT PRIMARY KEY,
    run_id TEXT,
    timeline_id TEXT,
    game_tick INTEGER,
    layer TEXT,
    query_json TEXT,
    selected_ids_json TEXT,
    source_ids_json TEXT,
    component_scores_json TEXT,
    lexical_candidate_count INTEGER,
    vector_candidate_count INTEGER,
    selected_count INTEGER,
    context_chars INTEGER,
    context_injected INTEGER,
    rag_mode TEXT,
    vector_status TEXT,
    source_corpus_fingerprint TEXT,
    document_set_fingerprint TEXT,
    embedding_model_id TEXT,
    latency_ms REAL,
    deadline_ms INTEGER,
    deadline_exceeded INTEGER,
    failure_category TEXT,
    planner_output_changed_vs_shadow TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS council_cycles (
    run_id TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    material_hash TEXT NOT NULL,
    packet_hash TEXT NOT NULL,
    logical_call_id TEXT NOT NULL,
    reports_json TEXT NOT NULL,
    arbiter_json TEXT NOT NULL,
    proposal_json TEXT,
    directive_json TEXT,
    call_record_json TEXT,
    raw_response TEXT,
    usage_json TEXT,
    council_schema_version TEXT,
    arbiter_policy_version TEXT,
    compiler_policy_version TEXT,
    candidates_json TEXT,
    model_order_status TEXT,
    model_requested_order_json TEXT,
    effective_compiled_order_json TEXT,
    corrections_json TEXT,
    install_source TEXT,
    needle_strategy_source TEXT,
    needle_strategy_source_id TEXT,
    provider_metadata_json TEXT,
    timeline_id TEXT,
    observation_hash TEXT,
    game_tick INTEGER,
    game_day REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, cycle_id)
);
CREATE INDEX IF NOT EXISTS idx_council_cycles_run_tick
    ON council_cycles(run_id, game_tick);
CREATE TABLE IF NOT EXISTS commitments (
    commitment_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    directive_id TEXT NOT NULL,
    objective_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    status TEXT NOT NULL,
    created_tick INTEGER NOT NULL,
    due_tick INTEGER,
    review_tick INTEGER NOT NULL,
    last_checked_tick INTEGER NOT NULL,
    closed_tick INTEGER,
    predicate_hash TEXT NOT NULL,
    record_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_commitments_run_status ON commitments(run_id, status);
CREATE TABLE IF NOT EXISTS commitment_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    commitment_id TEXT,
    objective_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    tick INTEGER NOT NULL,
    from_status TEXT,
    to_status TEXT,
    reason TEXT,
    evidence_json TEXT,
    directive_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_commitment_events_run ON commitment_events(run_id, tick);
CREATE TABLE IF NOT EXISTS commitment_intent_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    tick INTEGER NOT NULL,
    cycle INTEGER NOT NULL,
    route TEXT,
    tool TEXT NOT NULL,
    args_json TEXT,
    verdict TEXT NOT NULL,
    link_method TEXT,
    reason TEXT,
    commitment_id TEXT,
    objective_id TEXT,
    intent_id TEXT,
    kind TEXT,
    result TEXT,
    outcome_class TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_commitment_links_run ON commitment_intent_links(run_id, commitment_id);
CREATE INDEX IF NOT EXISTS idx_commitment_links_intent ON commitment_intent_links(intent_id);
CREATE TABLE IF NOT EXISTS monitoring_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    tick INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    obligation_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    status TEXT NOT NULL,
    severity TEXT,
    source_tick INTEGER,
    staleness_ticks INTEGER,
    value_json TEXT,
    signal TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_run ON monitoring_evaluations(run_id, tick);
CREATE TABLE IF NOT EXISTS monitoring_surfacing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    tick INTEGER NOT NULL,
    consumer TEXT NOT NULL,
    available_json TEXT NOT NULL,
    surfaced_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_counters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    tick INTEGER NOT NULL,
    wall_time REAL NOT NULL,
    total INTEGER NOT NULL,
    by_route_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS zone_footprints (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    save_identity TEXT NOT NULL,
    map_id INTEGER NOT NULL,
    zone_id INTEGER NOT NULL,
    zone_type TEXT,
    x0 INTEGER NOT NULL,
    z0 INTEGER NOT NULL,
    x1 INTEGER NOT NULL,
    z1 INTEGER NOT NULL,
    created_tick INTEGER,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (save_identity, map_id, zone_id)
);
CREATE TABLE IF NOT EXISTS steward_decisions (
    decision_id TEXT PRIMARY KEY,
    run_id TEXT,
    game_tick INTEGER NOT NULL,
    rule_id TEXT NOT NULL,
    event TEXT NOT NULL,
    target_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    desired_effect TEXT NOT NULL,
    owning_commitment_id TEXT,
    intent_id TEXT,
    idempotency_key TEXT,
    result TEXT,
    outcome_class TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
"""


_ALERT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("map_id", "INTEGER"),
    ("normalized_kind", "TEXT"),
    ("active", "INTEGER DEFAULT 1"),
    ("first_seen_wall_time", "TEXT"),
    ("last_seen_wall_time", "TEXT"),
    ("raw_payload_json", "TEXT"),
    ("category", "TEXT"),
    ("severity", "INTEGER"),
    ("source_key", "TEXT"),
    ("source_type", "TEXT"),
    ("summary", "TEXT"),
    ("fingerprint", "TEXT"),
    ("lifecycle_state", "TEXT"),
    ("affected_entities_json", "TEXT"),
    ("metadata_json", "TEXT"),
    ("actionable", "INTEGER DEFAULT 0"),
    ("lethal_risk", "INTEGER DEFAULT 0"),
    ("source_confidence", "REAL"),
    ("occurrence_count", "INTEGER DEFAULT 1"),
)

_PLANNER_COLUMNS: tuple[tuple[str, str], ...] = (
    ("trigger", "TEXT"),
    ("strategy_title", "TEXT"),
    ("strategy_summary", "TEXT"),
    ("short_rationale", "TEXT"),
    ("objectives_json", "TEXT"),
    ("concerns_json", "TEXT"),
    ("strategy_card_ids_json", "TEXT"),
    ("rejected_json", "TEXT"),
    ("rag_retrieval_id", "TEXT"),
    ("rag_context_injected", "INTEGER"),
    ("rag_selected_ids_json", "TEXT"),
)

_FAILURE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("component", "TEXT"),
    ("severity", "TEXT"),
    ("exception_type", "TEXT"),
    ("traceback", "TEXT"),
    ("recoverable", "INTEGER"),
    ("fallback_used", "TEXT"),
    ("correlation_json", "TEXT"),
    ("occurrence_count", "INTEGER DEFAULT 1"),
    ("first_seen_at", "TEXT"),
    ("last_seen_at", "TEXT"),
    ("fingerprint", "TEXT"),
)

# Track F / PRE50: additive long-run metric columns. Missing stays SQL NULL.
_METRIC_SAMPLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("power_generation", "REAL"),
    ("power_demand", "REAL"),
    ("power_margin", "REAL"),
    ("critical_unpowered", "INTEGER"),
    ("wealth", "REAL"),
    ("research_project", "TEXT"),
    ("research_progress", "REAL"),
    ("medicine", "REAL"),
    ("meal_count", "INTEGER"),
    ("raw_food_count", "INTEGER"),
    ("population_downed", "INTEGER"),
    ("hostile_count", "INTEGER"),
    ("under_attack", "INTEGER"),
    ("grand_status", "TEXT"),
    ("commander_status", "TEXT"),
    ("needle_runtime", "TEXT"),
    ("ai_mode", "TEXT"),
    ("grand_latency_ms", "REAL"),
    ("commander_latency_ms", "REAL"),
    ("needle_latency_ms", "REAL"),
    ("rag_mode", "TEXT"),
    ("rag_latency_ms", "REAL"),
    ("rag_selected_count", "INTEGER"),
    ("loop_duration_ms", "REAL"),
    ("controller_loop_ms", "REAL"),
    ("intelligence_refresh_ms", "REAL"),
    ("observer_poll_latency_ms", "REAL"),
    ("get_count_per_min", "REAL"),
    ("mutation_count_per_min", "REAL"),
    ("controller_rss_mb", "REAL"),
    ("dashboard_rss_mb", "REAL"),
    ("sqlite_size_mb", "REAL"),
    ("log_size_mb", "REAL"),
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Ledger:
    def __init__(self, path: Path | None = None, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self.path = path or cfg.db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init()

    def _init(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate_alerts()
            self._migrate_planner_decisions()
            self._migrate_grand_strategy()
            self._migrate_failures()
            self._migrate_metric_samples()
            self._migrate_actions()
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.commit()

    def _migrate_alerts(self) -> None:
        """Older databases created the alerts table without the normalized columns."""
        existing = {
            str(row["name"]) for row in self._conn.execute("PRAGMA table_info(alerts)").fetchall()
        }
        for column, decl in _ALERT_COLUMNS:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE alerts ADD COLUMN {column} {decl}")

    def _migrate_planner_decisions(self) -> None:
        existing = {
            str(row["name"])
            for row in self._conn.execute("PRAGMA table_info(planner_decisions)").fetchall()
        }
        for column, decl in _PLANNER_COLUMNS:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE planner_decisions ADD COLUMN {column} {decl}")

    def _migrate_grand_strategy(self) -> None:
        existing = {
            str(row["name"]) for row in self._conn.execute("PRAGMA table_info(strategic_epochs)").fetchall()
        }
        if "grand_strategy_id" not in existing:
            self._conn.execute("ALTER TABLE strategic_epochs ADD COLUMN grand_strategy_id TEXT")

    def _migrate_failures(self) -> None:
        """Additive columns for structured FailureEvent rows. Historical SAVE_* stay readable."""
        existing = {
            str(row["name"]) for row in self._conn.execute("PRAGMA table_info(failures)").fetchall()
        }
        for column, decl in _FAILURE_COLUMNS:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE failures ADD COLUMN {column} {decl}")

    def _migrate_metric_samples(self) -> None:
        """Additive PRE50 metric columns. Older DBs keep historical rows readable."""
        existing = {
            str(row["name"])
            for row in self._conn.execute("PRAGMA table_info(dashboard_metric_samples)").fetchall()
        }
        for column, decl in _METRIC_SAMPLE_COLUMNS:
            if column not in existing:
                self._conn.execute(f"ALTER TABLE dashboard_metric_samples ADD COLUMN {column} {decl}")

    def _migrate_actions(self) -> None:
        """Additive mutation outcome label (RP2-020). Historical rows keep NULL."""
        existing = {
            str(row["name"]) for row in self._conn.execute("PRAGMA table_info(actions)").fetchall()
        }
        if "outcome_class" not in existing:
            self._conn.execute("ALTER TABLE actions ADD COLUMN outcome_class TEXT")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def start_run(self, *, ai_mode: str, extra: dict[str, Any] | None = None) -> str:
        run_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runs(run_id, started_at, ai_mode, extra_json)
                VALUES (?, ?, ?, ?)
                """,
                (run_id, _now(), ai_mode, json.dumps(extra or {})),
            )
            self._conn.commit()
        return run_id

    def start_timeline(
        self,
        run_id: str,
        *,
        parent_timeline_id: str | None = None,
        save_name: str | None = None,
        world_seed: str | None = None,
        starting_tile: str | None = None,
        map_id: int | None = None,
    ) -> str:
        timeline_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO timelines(
                    timeline_id, run_id, parent_timeline_id, created_at,
                    save_name, world_seed, starting_tile, map_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timeline_id,
                    run_id,
                    parent_timeline_id,
                    _now(),
                    save_name,
                    world_seed,
                    starting_tile,
                    map_id,
                ),
            )
            self._conn.commit()
        return timeline_id

    def record_action(
        self,
        *,
        intent_id: str,
        run_id: str | None,
        timeline_id: str | None,
        game_tick: int | None,
        map_id: int | None,
        world_seed: str | None,
        starting_tile: str | None,
        source: str,
        kind: str,
        semantic: str,
        priority: int,
        args: dict[str, Any],
        result: str,
        category: str | None = None,
        outcome_class: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO actions(
                    intent_id, run_id, timeline_id, game_tick, map_id, world_seed,
                    starting_tile, source, kind, semantic, priority, args_json,
                    result, category, created_at, outcome_class
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    intent_id,
                    run_id,
                    timeline_id,
                    game_tick,
                    map_id,
                    world_seed,
                    starting_tile,
                    source,
                    kind,
                    semantic,
                    priority,
                    json.dumps(args),
                    result,
                    category,
                    _now(),
                    outcome_class,
                ),
            )
            self._conn.commit()

    def load_zone_footprints(self, save_identity: str) -> list[dict[str, Any]]:
        """FOOD-THAW-02 zone footprints of one save identity, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT map_id, zone_id, zone_type, x0, z0, x1, z1, created_tick, source
                FROM zone_footprints WHERE save_identity = ? ORDER BY seq
                """,
                (save_identity,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_zone_footprint(self, save_identity: str, row: dict[str, Any], *, keep: int) -> None:
        """Upsert one footprint and keep only the newest ``keep`` rows of that save identity."""
        with self._lock:
            self._conn.execute(
                "DELETE FROM zone_footprints WHERE save_identity = ? AND map_id = ? AND zone_id = ?",
                (save_identity, row["map_id"], row["zone_id"]),
            )
            self._conn.execute(
                """
                INSERT INTO zone_footprints(
                    save_identity, map_id, zone_id, zone_type, x0, z0, x1, z1,
                    created_tick, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    save_identity,
                    row["map_id"],
                    row["zone_id"],
                    row.get("zone_type"),
                    row["x0"],
                    row["z0"],
                    row["x1"],
                    row["z1"],
                    row.get("created_tick"),
                    row.get("source") or "created",
                    _now(),
                ),
            )
            self._conn.execute(
                """
                DELETE FROM zone_footprints WHERE save_identity = ? AND seq NOT IN (
                    SELECT seq FROM zone_footprints WHERE save_identity = ? ORDER BY seq DESC LIMIT ?
                )
                """,
                (save_identity, save_identity, max(int(keep), 0)),
            )
            self._conn.commit()

    def delete_zone_footprint(self, save_identity: str, map_id: int, zone_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM zone_footprints WHERE save_identity = ? AND map_id = ? AND zone_id = ?",
                (save_identity, map_id, zone_id),
            )
            self._conn.commit()

    def record_steward_decision(self, row: dict[str, Any]) -> None:
        """One Phase 3B StewardDecision (or lease/stuck event); kept apart from controller actions."""
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO steward_decisions(
                    decision_id, run_id, game_tick, rule_id, event, target_json, evidence_json,
                    desired_effect, owning_commitment_id, intent_id, idempotency_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["decision_id"],
                    row.get("run_id"),
                    row["game_tick"],
                    row["rule_id"],
                    row["event"],
                    row["target_json"],
                    row["evidence_json"],
                    row["desired_effect"],
                    row.get("owning_commitment_id"),
                    row.get("intent_id"),
                    row.get("idempotency_key"),
                    _now(),
                ),
            )
            self._conn.commit()

    def update_steward_decision(self, decision_id: str, *, result: str, outcome_class: str | None) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE steward_decisions SET result = ?, outcome_class = ?, updated_at = ? WHERE decision_id = ?",
                (result, outcome_class, _now(), decision_id),
            )
            self._conn.commit()

    def steward_decisions(self, run_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if run_id is None:
                rows = self._conn.execute("SELECT * FROM steward_decisions ORDER BY game_tick, created_at").fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM steward_decisions WHERE run_id = ? ORDER BY game_tick, created_at", (run_id,)
                ).fetchall()
        return [dict(row) for row in rows]

    def add_pending(
        self,
        *,
        intent_id: str,
        run_id: str | None,
        timeline_id: str | None,
        kind: str,
        semantic: str,
        args: dict[str, Any],
        created_game_tick: int,
        deadline_game_tick: int | None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO pending_actions(
                    intent_id, run_id, timeline_id, kind, semantic, args_json,
                    created_game_tick, deadline_game_tick, invalidated, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    intent_id,
                    run_id,
                    timeline_id,
                    kind,
                    semantic,
                    json.dumps(args),
                    created_game_tick,
                    deadline_game_tick,
                    _now(),
                ),
            )
            self._conn.commit()

    def list_pending(self, timeline_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM pending_actions
                WHERE timeline_id = ? AND invalidated = 0
                """,
                (timeline_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def complete_pending(self, intent_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM pending_actions WHERE intent_id = ?", (intent_id,))
            self._conn.commit()

    def record_checkpoint(
        self,
        *,
        run_id: str,
        timeline_id: str,
        save_name: str,
        game_tick: int | None,
        verified: bool,
        extra: dict[str, Any] | None = None,
    ) -> str:
        checkpoint_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO save_checkpoints(
                    checkpoint_id, run_id, timeline_id, save_name, game_tick,
                    verified, created_at, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint_id,
                    run_id,
                    timeline_id,
                    save_name,
                    game_tick,
                    1 if verified else 0,
                    _now(),
                    json.dumps(extra or {}),
                ),
            )
            self._conn.commit()
        return checkpoint_id

    def record_failure(
        self,
        *,
        run_id: str | None,
        timeline_id: str | None,
        game_tick: int | None,
        category: str,
        message: str,
        diagnostic: dict[str, Any] | None = None,
        component: str = "lifecycle",
        severity: str = "high",
        operation: str | None = None,
        recoverable: bool | None = None,
        fallback_used: str | None = None,
    ) -> str:
        """Thin wrapper for SAVE_* and other legacy callers; fills structured columns."""
        from rimplayer.failures import build_failure_event

        event = build_failure_event(
            component=component,
            category=category,
            message=message,
            severity=severity,  # type: ignore[arg-type]
            run_id=run_id,
            timeline_id=timeline_id,
            game_tick=game_tick,
            operation=operation or category.lower(),
            recoverable=recoverable,
            fallback_used=fallback_used,
            diagnostic=diagnostic,
        )
        return self.persist_failure_event(event)

    def persist_failure_event(
        self,
        event: Any,
        *,
        dedupe_window: Any | None = None,
    ) -> str:
        """Insert or bump occurrence_count for the same fingerprint inside the window."""
        from datetime import timedelta

        window = dedupe_window if isinstance(dedupe_window, timedelta) else timedelta(minutes=15)
        correlation = {
            "action_id": getattr(event, "action_id", None),
            "intent_id": getattr(event, "intent_id", None),
            "planner_request_id": getattr(event, "planner_request_id", None),
            "epoch_id": getattr(event, "epoch_id", None),
            "grand_strategy_id": getattr(event, "grand_strategy_id", None),
            "operation": getattr(event, "operation", None),
            "route": getattr(event, "route", None),
            "model": getattr(event, "model", None),
            "provider": getattr(event, "provider", None),
        }
        correlation = {key: value for key, value in correlation.items() if value is not None}
        fingerprint = getattr(event, "fingerprint", None)
        now = getattr(event, "created_at", None) or _now()
        recoverable = getattr(event, "recoverable", None)
        recoverable_int: int | None
        if recoverable is None:
            recoverable_int = None
        else:
            recoverable_int = 1 if recoverable else 0

        with self._lock:
            if fingerprint:
                cutoff = (datetime.now(UTC) - window).isoformat()
                existing = self._conn.execute(
                    """
                    SELECT failure_id, occurrence_count, traceback, message
                    FROM failures
                    WHERE fingerprint = ?
                      AND COALESCE(last_seen_at, created_at) >= ?
                    ORDER BY COALESCE(last_seen_at, created_at) DESC
                    LIMIT 1
                    """,
                    (fingerprint, cutoff),
                ).fetchone()
                if existing is not None:
                    prior_tb = str(existing["traceback"] or "")
                    prior_msg = str(existing["message"] or "")
                    new_tb = str(getattr(event, "traceback", None) or "")
                    new_msg = str(getattr(event, "message", None) or "")
                    # Different traceback or message stays a new row.
                    if prior_tb == new_tb and prior_msg == new_msg:
                        count = int(existing["occurrence_count"] or 1) + 1
                        self._conn.execute(
                            """
                            UPDATE failures
                            SET occurrence_count = ?, last_seen_at = ?
                            WHERE failure_id = ?
                            """,
                            (count, now, existing["failure_id"]),
                        )
                        self._conn.commit()
                        return str(existing["failure_id"])

            self._conn.execute(
                """
                INSERT INTO failures(
                    failure_id, run_id, timeline_id, game_tick, category, message,
                    diagnostic_json, created_at, component, severity, exception_type,
                    traceback, recoverable, fallback_used, correlation_json,
                    occurrence_count, first_seen_at, last_seen_at, fingerprint
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.failure_id,
                    event.run_id,
                    event.timeline_id,
                    event.game_tick,
                    event.category,
                    event.message,
                    json.dumps(event.diagnostic or {}),
                    now,
                    event.component,
                    event.severity,
                    event.exception_type,
                    event.traceback,
                    recoverable_int,
                    event.fallback_used,
                    json.dumps(correlation),
                    int(getattr(event, "occurrence_count", 1) or 1),
                    getattr(event, "first_seen_at", None) or now,
                    getattr(event, "last_seen_at", None) or now,
                    fingerprint,
                ),
            )
            self._conn.commit()
        return str(event.failure_id)

    def record_planner_decision(
        self,
        *,
        run_id: str | None,
        timeline_id: str | None,
        game_tick: int | None,
        route: str,
        proposal: dict[str, Any],
        confidence: float | None,
        result: str,
        trigger: str | None = None,
        strategy_title: str | None = None,
        strategy_summary: str | None = None,
        short_rationale: str | None = None,
        objectives: list[Any] | None = None,
        concerns: list[Any] | None = None,
        strategy_card_ids: list[str] | None = None,
        rejected: list[Any] | None = None,
        rag_retrieval_id: str | None = None,
        rag_context_injected: bool | None = None,
        rag_selected_ids: list[str] | None = None,
    ) -> str:
        decision_id = str(uuid.uuid4())
        injected = None if rag_context_injected is None else int(bool(rag_context_injected))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO planner_decisions(
                    decision_id, run_id, timeline_id, game_tick, route,
                    proposal_json, confidence, result, created_at, invalidated,
                    trigger, strategy_title, strategy_summary, short_rationale,
                    objectives_json, concerns_json, strategy_card_ids_json, rejected_json,
                    rag_retrieval_id, rag_context_injected, rag_selected_ids_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    run_id,
                    timeline_id,
                    game_tick,
                    route,
                    json.dumps(proposal),
                    confidence,
                    result,
                    _now(),
                    trigger,
                    strategy_title,
                    strategy_summary,
                    short_rationale,
                    json.dumps(objectives) if objectives is not None else None,
                    json.dumps(concerns) if concerns is not None else None,
                    json.dumps(strategy_card_ids) if strategy_card_ids is not None else None,
                    json.dumps(rejected) if rejected is not None else None,
                    rag_retrieval_id,
                    injected,
                    json.dumps(rag_selected_ids) if rag_selected_ids is not None else None,
                ),
            )
            self._conn.commit()
        return decision_id

    def open_alert(
        self,
        *,
        run_id: str | None,
        timeline_id: str | None,
        label: str,
        priority: str | None,
        explanation: str | None,
        targets: list[Any],
        game_tick: int,
        day: int,
        map_id: int | None = None,
        kind: str | None = None,
        raw_payload: str | None = None,
        category: str | None = None,
        severity: int | None = None,
        source_key: str | None = None,
        source_type: str | None = None,
        summary: str | None = None,
        fingerprint: str | None = None,
        lifecycle_state: str | None = None,
        affected_entities: list[Any] | None = None,
        metadata: dict[str, Any] | None = None,
        actionable: bool = False,
        lethal_risk: bool = False,
        source_confidence: float | None = None,
        alert_id: str | None = None,
    ) -> str:
        """A live GET /ui/alerts row appeared. One row per appearance, closed by clear_alert."""
        alert_id = alert_id or str(uuid.uuid4())
        now = _now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO alerts(
                    alert_id, run_id, timeline_id, map_id, label, normalized_kind, priority,
                    explanation, targets_json, first_seen_tick, first_seen_day, last_seen_tick,
                    cleared_tick, active, first_seen_wall_time, last_seen_wall_time,
                    raw_payload_json, category, severity, source_key, source_type, summary,
                    fingerprint, lifecycle_state, affected_entities_json, metadata_json,
                    actionable, lethal_risk, source_confidence, occurrence_count, created_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?
                )
                """,
                (
                    alert_id,
                    run_id,
                    timeline_id,
                    map_id,
                    label,
                    kind,
                    priority,
                    explanation,
                    json.dumps(targets),
                    game_tick,
                    day,
                    game_tick,
                    now,
                    now,
                    raw_payload,
                    category,
                    severity,
                    source_key,
                    source_type,
                    summary,
                    fingerprint,
                    lifecycle_state or "NEW",
                    json.dumps(affected_entities or []),
                    json.dumps(metadata or {}),
                    1 if actionable else 0,
                    1 if lethal_risk else 0,
                    source_confidence,
                    now,
                ),
            )
            self._conn.commit()
        return alert_id

    def touch_alert(
        self,
        alert_id: str,
        *,
        game_tick: int,
        targets: list[Any] | None = None,
        severity: int | None = None,
        lifecycle_state: str | None = None,
    ) -> None:
        now = _now()
        with self._lock:
            if targets is None and severity is None and lifecycle_state is None:
                self._conn.execute(
                    """
                    UPDATE alerts SET last_seen_tick = ?, last_seen_wall_time = ?,
                        occurrence_count = COALESCE(occurrence_count, 1) + 1
                    WHERE alert_id = ?
                    """,
                    (game_tick, now, alert_id),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE alerts SET last_seen_tick = ?, last_seen_wall_time = ?,
                        occurrence_count = COALESCE(occurrence_count, 1) + 1,
                        targets_json = COALESCE(?, targets_json),
                        severity = COALESCE(?, severity),
                        lifecycle_state = COALESCE(?, lifecycle_state)
                    WHERE alert_id = ?
                    """,
                    (
                        game_tick,
                        now,
                        None if targets is None else json.dumps(targets),
                        severity,
                        lifecycle_state,
                        alert_id,
                    ),
                )
            self._conn.commit()

    def clear_alert(self, alert_id: str, *, game_tick: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE alerts SET cleared_tick = ?, last_seen_tick = ?, last_seen_wall_time = ?,
                active = 0, lifecycle_state = 'RESOLVED' WHERE alert_id = ?
                """,
                (game_tick, game_tick, _now(), alert_id),
            )
            self._conn.commit()

    def record_alert_event(
        self,
        *,
        alert_instance_id: str,
        run_id: str | None,
        timeline_id: str | None,
        game_tick: int,
        event_type: str,
        old_severity: int | None = None,
        new_severity: int | None = None,
        handler: str | None = None,
        result: str | None = None,
    ) -> str:
        event_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO alert_events(
                    event_id, alert_instance_id, run_id, timeline_id, game_tick, wall_time,
                    event_type, old_severity, new_severity, handler, result
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    alert_instance_id,
                    run_id,
                    timeline_id,
                    game_tick,
                    _now(),
                    event_type,
                    old_severity,
                    new_severity,
                    handler,
                    result,
                ),
            )
            self._conn.commit()
        return event_id

    def alert_history(
        self,
        run_id: str,
        limit: int = 200,
        *,
        timeline_id: str | None = None,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        clauses = ["run_id = ?"]
        params: list[Any] = [run_id]
        if timeline_id is not None:
            clauses.append("timeline_id = ?")
            params.append(timeline_id)
        if active_only:
            clauses.append("active = 1")
        params.append(limit)
        sql = f"SELECT * FROM alerts WHERE {' AND '.join(clauses)} ORDER BY first_seen_tick ASC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def alert_by_id(self, alert_instance_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM alerts WHERE alert_id = ?",
                (alert_instance_id,),
            ).fetchone()
        return None if row is None else dict(row)

    def active_alerts(
        self,
        *,
        run_id: str | None = None,
        timeline_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = ["active = 1"]
        params: list[Any] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if timeline_id is not None:
            clauses.append("timeline_id = ?")
            params.append(timeline_id)
        params.append(limit)
        sql = (
            f"SELECT * FROM alerts WHERE {' AND '.join(clauses)} "
            "ORDER BY COALESCE(severity, 0) DESC, first_seen_tick ASC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def alert_events(
        self,
        *,
        run_id: str | None = None,
        alert_instance_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if alert_instance_id is not None:
            clauses.append("alert_instance_id = ?")
            params.append(alert_instance_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM alert_events {where} ORDER BY game_tick ASC LIMIT ?",
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def deactivate_timeline_alerts(self, timeline_id: str, *, game_tick: int | None = None) -> int:
        """Abandon active alerts on a rolled-back timeline. Historical rows stay immutable."""
        tick = game_tick if game_tick is not None else 0
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE alerts SET active = 0, lifecycle_state = 'RESOLVED',
                    cleared_tick = COALESCE(cleared_tick, ?), last_seen_tick = COALESCE(last_seen_tick, ?)
                WHERE timeline_id = ? AND active = 1
                """,
                (tick, tick, timeline_id),
            )
            self._conn.commit()
            return int(cur.rowcount)

    def store_memory(
        self,
        *,
        run_id: str | None,
        timeline_id: str | None,
        kind: str,
        payload: dict[str, Any],
    ) -> str:
        memory_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO strategic_memory(
                    memory_id, run_id, timeline_id, kind, payload_json, created_at, invalidated
                ) VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (memory_id, run_id, timeline_id, kind, json.dumps(payload), _now()),
            )
            self._conn.commit()
        return memory_id

    def invalidate_future_state(self, timeline_id: str) -> None:
        """Loading an older save creates a new timeline; invalidate future controller state."""
        with self._lock:
            self._conn.execute(
                "UPDATE pending_actions SET invalidated = 1 WHERE timeline_id = ?",
                (timeline_id,),
            )
            self._conn.execute(
                "UPDATE planner_decisions SET invalidated = 1 WHERE timeline_id = ?",
                (timeline_id,),
            )
            self._conn.execute(
                "UPDATE strategic_memory SET invalidated = 1 WHERE timeline_id = ?",
                (timeline_id,),
            )
            # Future-timeline alerts must not stay active after rollback.
            self._conn.execute(
                """
                UPDATE alerts SET active = 0, lifecycle_state = 'RESOLVED',
                    cleared_tick = COALESCE(cleared_tick, last_seen_tick)
                WHERE timeline_id = ? AND active = 1
                """,
                (timeline_id,),
            )
            self._conn.commit()
        log.info("invalidated future controller state for timeline %s", timeline_id)

    def upsert_dashboard_snapshot(
        self,
        *,
        run_id: str,
        timeline_id: str | None,
        game_tick: int,
        payload: dict[str, Any],
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO dashboard_snapshots(run_id, timeline_id, game_tick, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    timeline_id = excluded.timeline_id,
                    game_tick = excluded.game_tick,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (run_id, timeline_id, game_tick, json.dumps(payload), _now()),
            )
            self._conn.commit()

    def touch_controller_heartbeat(self, run_id: str, *, state_hint: str = "LIVE") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO controller_heartbeats(run_id, state_hint, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    state_hint = excluded.state_hint,
                    updated_at = excluded.updated_at
                """,
                (run_id, state_hint, _now()),
            )
            self._conn.commit()

    def record_metric_sample_if_due(
        self,
        *,
        run_id: str,
        timeline_id: str | None,
        game_tick: int,
        population: int | None = None,
        food_days: float | None = None,
        outside_temperature: float | None = None,
        active_critical_alerts: int | None = None,
        active_high_alerts: int | None = None,
        combat_phase: str | None = None,
        power_generation: float | None = None,
        power_demand: float | None = None,
        power_margin: float | None = None,
        critical_unpowered: int | None = None,
        wealth: float | None = None,
        research_project: str | None = None,
        research_progress: float | None = None,
        medicine: float | None = None,
        meal_count: int | None = None,
        raw_food_count: int | None = None,
        population_downed: int | None = None,
        hostile_count: int | None = None,
        under_attack: int | None = None,
        grand_status: str | None = None,
        commander_status: str | None = None,
        needle_runtime: str | None = None,
        ai_mode: str | None = None,
        grand_latency_ms: float | None = None,
        commander_latency_ms: float | None = None,
        needle_latency_ms: float | None = None,
        rag_mode: str | None = None,
        rag_latency_ms: float | None = None,
        rag_selected_count: int | None = None,
        loop_duration_ms: float | None = None,
        controller_loop_ms: float | None = None,
        intelligence_refresh_ms: float | None = None,
        observer_poll_latency_ms: float | None = None,
        get_count_per_min: float | None = None,
        mutation_count_per_min: float | None = None,
        controller_rss_mb: float | None = None,
        dashboard_rss_mb: float | None = None,
        sqlite_size_mb: float | None = None,
        log_size_mb: float | None = None,
        min_gap_ticks: int = 500,
    ) -> None:
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(game_tick) AS tick FROM dashboard_metric_samples WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            last = None if row is None or row["tick"] is None else int(row["tick"])
            if last is not None and game_tick - last < min_gap_ticks:
                return
            self._conn.execute(
                """
                INSERT INTO dashboard_metric_samples(
                    run_id, timeline_id, game_tick, population, food_days, outside_temperature,
                    active_critical_alerts, active_high_alerts, combat_phase,
                    power_generation, power_demand, power_margin, critical_unpowered,
                    wealth, research_project, research_progress, medicine,
                    meal_count, raw_food_count, population_downed, hostile_count, under_attack,
                    grand_status, commander_status, needle_runtime, ai_mode,
                    grand_latency_ms, commander_latency_ms, needle_latency_ms,
                    rag_mode, rag_latency_ms, rag_selected_count,
                    loop_duration_ms, controller_loop_ms, intelligence_refresh_ms,
                    observer_poll_latency_ms,
                    get_count_per_min, mutation_count_per_min,
                    controller_rss_mb, dashboard_rss_mb, sqlite_size_mb, log_size_mb,
                    created_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?,
                    ?, ?,
                    ?, ?, ?, ?,
                    ?
                )
                """,
                (
                    run_id,
                    timeline_id,
                    game_tick,
                    population,
                    food_days,
                    outside_temperature,
                    active_critical_alerts,
                    active_high_alerts,
                    combat_phase,
                    power_generation,
                    power_demand,
                    power_margin,
                    critical_unpowered,
                    wealth,
                    research_project,
                    research_progress,
                    medicine,
                    meal_count,
                    raw_food_count,
                    population_downed,
                    hostile_count,
                    under_attack,
                    grand_status,
                    commander_status,
                    needle_runtime,
                    ai_mode,
                    grand_latency_ms,
                    commander_latency_ms,
                    needle_latency_ms,
                    rag_mode,
                    rag_latency_ms,
                    rag_selected_count,
                    loop_duration_ms,
                    controller_loop_ms if controller_loop_ms is not None else loop_duration_ms,
                    intelligence_refresh_ms,
                    observer_poll_latency_ms,
                    get_count_per_min,
                    mutation_count_per_min,
                    controller_rss_mb,
                    dashboard_rss_mb,
                    sqlite_size_mb,
                    log_size_mb,
                    _now(),
                ),
            )
            self._conn.commit()

    def recent_actions(self, timeline_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM actions WHERE timeline_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (timeline_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_epoch(
        self,
        *,
        epoch_id: str,
        run_id: str,
        timeline_id: str | None,
        start_tick: int,
        start_day: float,
        planned_end_day: float,
        personality_name: str,
        policy_vector_json: str,
        commander_model: str,
        short_rationale: str,
        plan_json: str,
        grand_strategy_id: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO strategic_epochs(
                    epoch_id, run_id, timeline_id, start_tick, start_day, planned_end_day,
                    personality_name, policy_vector_json, commander_model, short_rationale,
                    plan_json, status, created_at, grand_strategy_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
                ON CONFLICT(epoch_id) DO UPDATE SET
                    run_id = excluded.run_id,
                    timeline_id = excluded.timeline_id,
                    start_tick = excluded.start_tick,
                    start_day = excluded.start_day,
                    planned_end_day = excluded.planned_end_day,
                    personality_name = excluded.personality_name,
                    policy_vector_json = excluded.policy_vector_json,
                    commander_model = excluded.commander_model,
                    short_rationale = excluded.short_rationale,
                    plan_json = excluded.plan_json,
                    status = 'OPEN',
                    grand_strategy_id = excluded.grand_strategy_id
                """,
                (
                    epoch_id,
                    run_id,
                    timeline_id,
                    start_tick,
                    start_day,
                    planned_end_day,
                    personality_name,
                    policy_vector_json,
                    commander_model,
                    short_rationale,
                    plan_json,
                    _now(),
                    grand_strategy_id,
                ),
            )
            self._conn.commit()

    def close_epoch(
        self,
        epoch_id: str,
        *,
        end_tick: int,
        end_day: float,
        plan_json: str,
        status: str = "CLOSED",
    ) -> None:
        if status not in {"CLOSED", "INVALIDATED_BY_REGIME_CHANGE"}:
            raise ValueError(f"unsupported epoch close status {status}")
        with self._lock:
            self._conn.execute(
                """
                UPDATE strategic_epochs
                SET end_tick = ?, end_day = ?, plan_json = ?, status = ?, closed_at = ?
                WHERE epoch_id = ?
                """,
                (end_tick, end_day, plan_json, status, _now(), epoch_id),
            )
            self._conn.commit()

    def list_epochs(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM strategic_epochs
                WHERE run_id = ? AND status != 'INVALIDATED_BY_ROLLBACK'
                ORDER BY start_day
                """,
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def invalidate_epochs(self, timeline_id: str) -> int:
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE strategic_epochs
                SET status = 'INVALIDATED_BY_ROLLBACK'
                WHERE timeline_id = ? AND status != 'INVALIDATED_BY_ROLLBACK'
                """,
                (timeline_id,),
            )
            self._conn.execute(
                "UPDATE strategy_review_requests SET invalidated = 1 WHERE timeline_id = ?",
                (timeline_id,),
            )
            self._conn.commit()
            return int(cursor.rowcount)

    def upsert_objective(
        self,
        *,
        objective_id: str,
        epoch_id: str,
        run_id: str,
        timeline_id: str | None,
        parent_objective_id: str | None,
        layer: str,
        payload_json: str,
        status: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO strategic_objectives(
                    objective_id, epoch_id, run_id, timeline_id, parent_objective_id,
                    layer, payload_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(objective_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    status = excluded.status,
                    parent_objective_id = excluded.parent_objective_id
                """,
                (
                    objective_id,
                    epoch_id,
                    run_id,
                    timeline_id,
                    parent_objective_id,
                    layer,
                    payload_json,
                    status,
                    _now(),
                ),
            )
            self._conn.commit()

    def list_objectives(self, epoch_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM strategic_objectives WHERE epoch_id = ? ORDER BY created_at",
                (epoch_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_review_request(
        self,
        *,
        request_id: str,
        run_id: str,
        timeline_id: str | None,
        epoch_id: str | None,
        reason: str,
        payload_json: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO strategy_review_requests(
                    request_id, run_id, timeline_id, epoch_id, reason, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (request_id, run_id, timeline_id, epoch_id, reason, payload_json, _now()),
            )
            self._conn.commit()

    def save_grand_cycle(
        self,
        *,
        grand_strategy_id: str,
        run_id: str,
        timeline_id: str | None,
        start_tick: int,
        planned_end_tick: int,
        personality: str,
        model: str,
        provider: str,
        dossier_hash: str,
        strategic_thesis: str,
        doctrine_json: str,
        risk_register_json: str,
        phase_guidance_json: str,
        analysis_summary: str,
        status: str,
    ) -> None:
        """Insert or replace one cycle. Older cycles stay until this id is saved again."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO grand_strategy_cycles(
                    grand_strategy_id, run_id, timeline_id, start_tick, planned_end_tick,
                    personality, model, provider, dossier_hash, strategic_thesis, doctrine_json,
                    risk_register_json, phase_guidance_json, analysis_summary, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(grand_strategy_id) DO UPDATE SET
                    doctrine_json = excluded.doctrine_json,
                    status = excluded.status,
                    strategic_thesis = excluded.strategic_thesis,
                    analysis_summary = excluded.analysis_summary,
                    risk_register_json = excluded.risk_register_json,
                    phase_guidance_json = excluded.phase_guidance_json
                """,
                (
                    grand_strategy_id,
                    run_id,
                    timeline_id,
                    start_tick,
                    planned_end_tick,
                    personality,
                    model,
                    provider,
                    dossier_hash,
                    strategic_thesis,
                    doctrine_json,
                    risk_register_json,
                    phase_guidance_json,
                    analysis_summary,
                    status,
                    _now(),
                ),
            )
            self._conn.commit()

    def list_grand_cycles(self, timeline_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM grand_strategy_cycles
                WHERE timeline_id = ?
                ORDER BY start_tick
                """,
                (timeline_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_grand_objective(
        self,
        *,
        objective_id: str,
        grand_strategy_id: str,
        run_id: str,
        timeline_id: str | None,
        outcome: str,
        payload_json: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO grand_strategy_objectives(
                    objective_id, grand_strategy_id, run_id, timeline_id, outcome, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(grand_strategy_id, objective_id) DO UPDATE SET
                    outcome = excluded.outcome,
                    payload_json = excluded.payload_json
                """,
                (objective_id, grand_strategy_id, run_id, timeline_id, outcome, payload_json, _now()),
            )
            self._conn.commit()

    def save_grand_review(
        self,
        *,
        review_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str | None,
        record_json: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO grand_strategy_reviews(
                    review_id, grand_strategy_id, run_id, timeline_id, record_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (review_id, grand_strategy_id, run_id, timeline_id, record_json, _now()),
            )
            self._conn.commit()

    def save_grand_request(
        self,
        *,
        request_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str | None,
        reason: str,
        evidence: str,
        created_tick: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO grand_strategy_requests(
                    request_id, grand_strategy_id, run_id, timeline_id, reason, evidence, created_tick, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    grand_strategy_id,
                    run_id,
                    timeline_id,
                    reason,
                    evidence,
                    created_tick,
                    _now(),
                ),
            )
            self._conn.commit()

    def upsert_dialog_event(self, episode: Mapping[str, Any]) -> None:
        event_id = str(episode["event_id"])
        with self._lock:
            existing = self._conn.execute(
                "SELECT event_id FROM blocking_dialog_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO blocking_dialog_events(
                        event_id, run_id, timeline_id, game_tick, day, fingerprint, category,
                        severity, title, body_hash, body_summary, status, action, window_type,
                        first_seen_tick, attempt_count, escalated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_id,
                        episode.get("run_id"),
                        episode.get("timeline_id"),
                        episode.get("game_tick"),
                        episode.get("day"),
                        episode.get("fingerprint"),
                        episode.get("category"),
                        episode.get("severity"),
                        episode.get("title"),
                        episode.get("body_hash"),
                        episode.get("body_summary"),
                        episode.get("status"),
                        episode.get("action"),
                        episode.get("window_type"),
                        episode.get("first_seen_tick"),
                        int(episode.get("attempt_count") or 0),
                        int(episode.get("escalated") or 0),
                        _now(),
                    ),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE blocking_dialog_events
                    SET status = ?, action = ?, escalated = ?, game_tick = ?, day = ?, attempt_count = ?
                    WHERE event_id = ?
                    """,
                    (
                        episode.get("status"),
                        episode.get("action"),
                        int(episode.get("escalated") or 0),
                        episode.get("game_tick"),
                        episode.get("day"),
                        int(episode.get("attempt_count") or 0),
                        event_id,
                    ),
                )
            self._conn.commit()

    def latest_dialog_event(self, run_id: str, fingerprint: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM blocking_dialog_events
                WHERE run_id = ? AND fingerprint = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (run_id, fingerprint),
            ).fetchone()
        return _dialog_row(row)

    def insert_dialog_attempt(self, row: Mapping[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO blocking_dialog_attempts(
                    attempt_id, event_id, run_id, timeline_id, game_tick, day, fingerprint,
                    attempt_number, action, strategy, success, error, assigned_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row.get("attempt_id"),
                    row.get("event_id"),
                    row.get("run_id"),
                    row.get("timeline_id"),
                    row.get("game_tick"),
                    row.get("day"),
                    row.get("fingerprint"),
                    row.get("attempt_number"),
                    row.get("action"),
                    row.get("strategy"),
                    row.get("success"),
                    row.get("error"),
                    row.get("assigned_name"),
                    _now(),
                ),
            )
            self._conn.commit()

    def insert_dialog_resolution(self, row: Mapping[str, Any]) -> None:
        now = _now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO blocking_dialog_resolutions(
                    resolution_id, event_id, run_id, timeline_id, game_tick, day, fingerprint,
                    category, title, body_hash, body_summary, status, action, success, error,
                    resolved_at, escalated, assigned_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row.get("resolution_id"),
                    row.get("event_id"),
                    row.get("run_id"),
                    row.get("timeline_id"),
                    row.get("game_tick"),
                    row.get("day"),
                    row.get("fingerprint"),
                    row.get("category"),
                    row.get("title"),
                    row.get("body_hash"),
                    row.get("body_summary"),
                    row.get("status"),
                    row.get("action"),
                    row.get("success"),
                    row.get("error"),
                    now,
                    int(row.get("escalated") or 0),
                    row.get("assigned_name"),
                    now,
                ),
            )
            self._conn.commit()

    def assign_dialog_name(
        self,
        *,
        run_id: str,
        timeline_id: str | None,
        kind: str,
        fingerprint: str,
    ) -> str:
        prefix = {"colony": "Colony", "site": "Site", "outpost": "Outpost", "faction": "Faction"}.get(kind)
        if prefix is None:
            raise ValueError(f"unknown name kind {kind}")
        with self._lock:
            existing = self._conn.execute(
                """
                SELECT assigned_name FROM blocking_dialog_names
                WHERE run_id = ? AND fingerprint = ?
                """,
                (run_id, fingerprint),
            ).fetchone()
            if existing is not None:
                return str(existing["assigned_name"])
            used = {
                str(name_row["assigned_name"])
                for name_row in self._conn.execute(
                    "SELECT assigned_name FROM blocking_dialog_names WHERE run_id = ? AND kind = ?",
                    (run_id, kind),
                ).fetchall()
            }
            index = 1
            while f"{prefix}-{index:03d}" in used:
                index += 1
                if index > 999:
                    raise RuntimeError("dialog name space exhausted")
            assigned = f"{prefix}-{index:03d}"
            self._conn.execute(
                """
                INSERT INTO blocking_dialog_names(
                    name_id, run_id, timeline_id, kind, assigned_name, fingerprint, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), run_id, timeline_id, kind, assigned, fingerprint, _now()),
            )
            self._conn.commit()
            return assigned

    def list_dialog_events(self, run_id: str) -> list[dict[str, Any]]:
        return self._dialog_list(
            "SELECT * FROM blocking_dialog_events WHERE run_id = ? ORDER BY first_seen_tick, created_at",
            run_id,
        )

    def list_dialog_attempts(self, run_id: str) -> list[dict[str, Any]]:
        return self._dialog_list(
            "SELECT * FROM blocking_dialog_attempts WHERE run_id = ? ORDER BY created_at",
            run_id,
        )

    def list_dialog_resolutions(self, run_id: str) -> list[dict[str, Any]]:
        return self._dialog_list(
            "SELECT * FROM blocking_dialog_resolutions WHERE run_id = ? ORDER BY created_at",
            run_id,
        )

    def list_dialog_names(self, run_id: str) -> list[dict[str, Any]]:
        return self._dialog_list(
            "SELECT * FROM blocking_dialog_names WHERE run_id = ? ORDER BY created_at",
            run_id,
        )

    def enqueue_controller_config(
        self,
        *,
        request_id: str,
        run_id: str,
        config_type: str,
        requested_value: dict[str, Any],
    ) -> dict[str, Any]:
        """Dashboard writes PENDING controller-config only. GameLoop applies later."""
        created = _now()
        payload = json.dumps(requested_value, sort_keys=True)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO controller_config_requests(
                    request_id, run_id, config_type, requested_value_json,
                    created_at, status, applied_tick, error
                ) VALUES (?, ?, ?, ?, ?, 'PENDING', NULL, NULL)
                """,
                (request_id, run_id, config_type, payload, created),
            )
            self._conn.commit()
        return {
            "request_id": request_id,
            "run_id": run_id,
            "config_type": config_type,
            "requested_value_json": payload,
            "created_at": created,
            "status": "PENDING",
            "applied_tick": None,
            "error": None,
        }

    def list_pending_controller_configs(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM controller_config_requests
                WHERE run_id = ? AND status = 'PENDING'
                ORDER BY created_at ASC
                """,
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_controller_config_request(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM controller_config_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        return None if row is None else dict(row)

    def finish_controller_config(
        self,
        request_id: str,
        *,
        status: str,
        applied_tick: int | None = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE controller_config_requests
                SET status = ?, applied_tick = ?, error = ?
                WHERE request_id = ?
                """,
                (status, applied_tick, error, request_id),
            )
            self._conn.commit()

    def save_run_controller_config(
        self,
        run_id: str,
        *,
        personality: dict[str, Any] | None = None,
        cadence: dict[str, Any] | None = None,
    ) -> None:
        """Persist active personality/cadence per run so load does not silently revert."""
        with self._lock:
            existing = self._conn.execute(
                "SELECT personality_json, cadence_json FROM run_controller_config WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            personality_json = (
                json.dumps(personality, sort_keys=True)
                if personality is not None
                else (None if existing is None else existing["personality_json"])
            )
            cadence_json = (
                json.dumps(cadence, sort_keys=True)
                if cadence is not None
                else (None if existing is None else existing["cadence_json"])
            )
            self._conn.execute(
                """
                INSERT INTO run_controller_config(run_id, personality_json, cadence_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    personality_json = excluded.personality_json,
                    cadence_json = excluded.cadence_json,
                    updated_at = excluded.updated_at
                """,
                (run_id, personality_json, cadence_json, _now()),
            )
            self._conn.commit()

    def load_run_controller_config(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM run_controller_config WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        out: dict[str, Any] = {"run_id": run_id, "updated_at": row["updated_at"]}
        if row["personality_json"]:
            out["personality"] = json.loads(str(row["personality_json"]))
        if row["cadence_json"]:
            out["cadence"] = json.loads(str(row["cadence_json"]))
        return out

    def latest_pending_config(self, run_id: str, config_type: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM controller_config_requests
                WHERE run_id = ? AND config_type = ? AND status = 'PENDING'
                ORDER BY created_at DESC LIMIT 1
                """,
                (run_id, config_type),
            ).fetchone()
        return None if row is None else dict(row)

    def record_knowledge_retrieval(
        self,
        *,
        retrieval_id: str,
        run_id: str | None = None,
        timeline_id: str | None = None,
        game_tick: int | None = None,
        layer: str,
        query_json: str = "{}",
        card_ids_json: str = "[]",
        source_ids_json: str = "[]",
        fact_count: int = 0,
        strategy_count: int = 0,
        playbook_count: int = 0,
        context_chars: int = 0,
        corpus_fingerprint: str | None = None,
        kb_mode: str = "shadow",
        latency_ms: float | None = None,
    ) -> str:
        """Persist one knowledge retrieval row. Additive; never mutates RIMAPI."""
        created = _now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO knowledge_retrievals(
                    retrieval_id, run_id, timeline_id, game_tick, layer,
                    query_json, card_ids_json, source_ids_json,
                    fact_count, strategy_count, playbook_count, context_chars,
                    corpus_fingerprint, kb_mode, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    retrieval_id,
                    run_id,
                    timeline_id,
                    game_tick,
                    layer,
                    query_json,
                    card_ids_json,
                    source_ids_json,
                    fact_count,
                    strategy_count,
                    playbook_count,
                    context_chars,
                    corpus_fingerprint,
                    kb_mode,
                    latency_ms,
                    created,
                ),
            )
            self._conn.commit()
        return retrieval_id

    def knowledge_retrievals(self, run_id: str, limit: int = 200) -> list[dict[str, Any]]:
        """Return recent knowledge retrieval rows for a run (newest first)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM knowledge_retrievals
                WHERE run_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (run_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_rag_retrieval(
        self,
        *,
        retrieval_id: str,
        run_id: str | None = None,
        timeline_id: str | None = None,
        game_tick: int | None = None,
        layer: str,
        query_json: str = "{}",
        selected_ids_json: str = "[]",
        source_ids_json: str = "[]",
        component_scores_json: str = "[]",
        lexical_candidate_count: int = 0,
        vector_candidate_count: int = 0,
        selected_count: int = 0,
        context_chars: int = 0,
        context_injected: bool = False,
        rag_mode: str = "shadow",
        vector_status: str | None = None,
        source_corpus_fingerprint: str | None = None,
        document_set_fingerprint: str | None = None,
        embedding_model_id: str | None = None,
        latency_ms: float | None = None,
        deadline_ms: int | None = None,
        deadline_exceeded: bool = False,
        failure_category: str | None = None,
        planner_output_changed_vs_shadow: str = "unknown",
    ) -> str:
        """Persist one RAG retrieval. IDs/scores only — never full document text."""
        created = _now()
        changed = str(planner_output_changed_vs_shadow or "unknown").strip().lower()
        if changed not in {"unknown", "true", "false"}:
            changed = "unknown"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO rag_retrievals(
                    retrieval_id, run_id, timeline_id, game_tick, layer,
                    query_json, selected_ids_json, source_ids_json, component_scores_json,
                    lexical_candidate_count, vector_candidate_count, selected_count,
                    context_chars, context_injected, rag_mode, vector_status,
                    source_corpus_fingerprint, document_set_fingerprint, embedding_model_id,
                    latency_ms, deadline_ms, deadline_exceeded, failure_category,
                    planner_output_changed_vs_shadow, created_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    retrieval_id,
                    run_id,
                    timeline_id,
                    game_tick,
                    layer,
                    query_json,
                    selected_ids_json,
                    source_ids_json,
                    component_scores_json,
                    lexical_candidate_count,
                    vector_candidate_count,
                    selected_count,
                    context_chars,
                    int(bool(context_injected)),
                    rag_mode,
                    vector_status,
                    source_corpus_fingerprint,
                    document_set_fingerprint,
                    embedding_model_id,
                    latency_ms,
                    deadline_ms,
                    int(bool(deadline_exceeded)),
                    failure_category,
                    changed,
                    created,
                ),
            )
            self._conn.commit()
        return retrieval_id

    def rag_retrievals(self, run_id: str, limit: int = 200) -> list[dict[str, Any]]:
        """Return recent RAG retrieval rows for a run (newest first)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM rag_retrievals
                WHERE run_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (run_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def _dialog_list(self, sql: str, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, (run_id,)).fetchall()
        found: list[dict[str, Any]] = []
        for row in rows:
            parsed = _dialog_row(row)
            if parsed is not None:
                found.append(parsed)
        return found

    def save_council_cycle(
        self,
        *,
        run_id: str,
        cycle_id: str,
        snapshot_id: str,
        material_hash: str,
        packet_hash: str,
        logical_call_id: str,
        reports_json: str,
        arbiter_json: str,
        proposal_json: str | None = None,
        directive_json: str | None = None,
        call_record_json: str | None = None,
        raw_response: str | None = None,
        usage_json: str | None = None,
        council_schema_version: str | None = None,
        arbiter_policy_version: str | None = None,
        compiler_policy_version: str | None = None,
        candidates_json: str | None = None,
        model_order_status: str | None = None,
        model_requested_order_json: str | None = None,
        effective_compiled_order_json: str | None = None,
        corrections_json: str | None = None,
        install_source: str | None = None,
        needle_strategy_source: str | None = None,
        needle_strategy_source_id: str | None = None,
        provider_metadata_json: str | None = None,
        timeline_id: str | None = None,
        observation_hash: str | None = None,
        game_tick: int | None = None,
        game_day: float | None = None,
    ) -> None:
        """Upsert one council cycle row. Later NULL fields keep prior non-NULL values."""
        now = _now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO council_cycles(
                    run_id, cycle_id, snapshot_id, material_hash, packet_hash,
                    logical_call_id, reports_json, arbiter_json, proposal_json,
                    directive_json, call_record_json, raw_response, usage_json,
                    council_schema_version, arbiter_policy_version, compiler_policy_version,
                    candidates_json, model_order_status, model_requested_order_json,
                    effective_compiled_order_json, corrections_json, install_source,
                    needle_strategy_source, needle_strategy_source_id, provider_metadata_json,
                    timeline_id, observation_hash, game_tick, game_day,
                    created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?
                )
                ON CONFLICT(run_id, cycle_id) DO UPDATE SET
                    snapshot_id = excluded.snapshot_id,
                    material_hash = excluded.material_hash,
                    packet_hash = excluded.packet_hash,
                    logical_call_id = excluded.logical_call_id,
                    reports_json = excluded.reports_json,
                    arbiter_json = excluded.arbiter_json,
                    proposal_json = COALESCE(excluded.proposal_json, council_cycles.proposal_json),
                    directive_json = COALESCE(excluded.directive_json, council_cycles.directive_json),
                    call_record_json = COALESCE(
                        excluded.call_record_json, council_cycles.call_record_json
                    ),
                    raw_response = COALESCE(excluded.raw_response, council_cycles.raw_response),
                    usage_json = COALESCE(excluded.usage_json, council_cycles.usage_json),
                    council_schema_version = COALESCE(
                        excluded.council_schema_version, council_cycles.council_schema_version
                    ),
                    arbiter_policy_version = COALESCE(
                        excluded.arbiter_policy_version, council_cycles.arbiter_policy_version
                    ),
                    compiler_policy_version = COALESCE(
                        excluded.compiler_policy_version, council_cycles.compiler_policy_version
                    ),
                    candidates_json = COALESCE(
                        excluded.candidates_json, council_cycles.candidates_json
                    ),
                    model_order_status = COALESCE(
                        excluded.model_order_status, council_cycles.model_order_status
                    ),
                    model_requested_order_json = COALESCE(
                        excluded.model_requested_order_json,
                        council_cycles.model_requested_order_json
                    ),
                    effective_compiled_order_json = COALESCE(
                        excluded.effective_compiled_order_json,
                        council_cycles.effective_compiled_order_json
                    ),
                    corrections_json = COALESCE(
                        excluded.corrections_json, council_cycles.corrections_json
                    ),
                    install_source = COALESCE(
                        excluded.install_source, council_cycles.install_source
                    ),
                    needle_strategy_source = COALESCE(
                        excluded.needle_strategy_source, council_cycles.needle_strategy_source
                    ),
                    needle_strategy_source_id = COALESCE(
                        excluded.needle_strategy_source_id,
                        council_cycles.needle_strategy_source_id
                    ),
                    provider_metadata_json = COALESCE(
                        excluded.provider_metadata_json, council_cycles.provider_metadata_json
                    ),
                    timeline_id = COALESCE(excluded.timeline_id, council_cycles.timeline_id),
                    observation_hash = COALESCE(
                        excluded.observation_hash, council_cycles.observation_hash
                    ),
                    game_tick = COALESCE(excluded.game_tick, council_cycles.game_tick),
                    game_day = COALESCE(excluded.game_day, council_cycles.game_day),
                    updated_at = excluded.updated_at
                """,
                (
                    run_id,
                    cycle_id,
                    snapshot_id,
                    material_hash,
                    packet_hash,
                    logical_call_id,
                    reports_json,
                    arbiter_json,
                    proposal_json,
                    directive_json,
                    call_record_json,
                    raw_response,
                    usage_json,
                    council_schema_version,
                    arbiter_policy_version,
                    compiler_policy_version,
                    candidates_json,
                    model_order_status,
                    model_requested_order_json,
                    effective_compiled_order_json,
                    corrections_json,
                    install_source,
                    needle_strategy_source,
                    needle_strategy_source_id,
                    provider_metadata_json,
                    timeline_id,
                    observation_hash,
                    game_tick,
                    game_day,
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def get_council_cycle(self, run_id: str, cycle_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM council_cycles
                WHERE run_id = ? AND cycle_id = ?
                """,
                (run_id, cycle_id),
            ).fetchone()
        return None if row is None else dict(row)

    def latest_council_cycle(self, run_id: str) -> dict[str, Any] | None:
        """Highest game_tick, then highest cycle_id. Not insertion order."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM council_cycles
                WHERE run_id = ?
                ORDER BY game_tick DESC, cycle_id DESC
                LIMIT 1
                """,
                (run_id,),
            ).fetchone()
        return None if row is None else dict(row)

    def list_council_cycles(self, run_id: str) -> list[dict[str, Any]]:
        """Chronological: game_tick ASC, then cycle_id ASC."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM council_cycles
                WHERE run_id = ?
                ORDER BY game_tick ASC, cycle_id ASC
                """,
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def upsert_commitment(self, row: dict[str, Any]) -> None:
        now = _now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO commitments(
                    commitment_id, run_id, directive_id, objective_id, domain, status,
                    created_tick, due_tick, review_tick, last_checked_tick, closed_tick,
                    predicate_hash, record_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(commitment_id) DO UPDATE SET
                    status = excluded.status,
                    review_tick = excluded.review_tick,
                    last_checked_tick = excluded.last_checked_tick,
                    closed_tick = excluded.closed_tick,
                    record_json = excluded.record_json,
                    updated_at = excluded.updated_at
                """,
                (
                    row["commitment_id"],
                    row["run_id"],
                    row["directive_id"],
                    row["objective_id"],
                    row["domain"],
                    row["status"],
                    row["created_tick"],
                    row.get("due_tick"),
                    row["review_tick"],
                    row["last_checked_tick"],
                    row.get("closed_tick"),
                    row["predicate_hash"],
                    json.dumps(row, sort_keys=True),
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def list_commitments(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT record_json FROM commitments WHERE run_id = ? ORDER BY created_tick, commitment_id",
                (run_id,),
            ).fetchall()
        return [json.loads(str(row["record_json"])) for row in rows]

    def append_commitment_event(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO commitment_events(
                    run_id, commitment_id, objective_id, kind, tick, from_status, to_status,
                    reason, evidence_json, directive_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event["run_id"],
                    event.get("commitment_id"),
                    event["objective_id"],
                    event["kind"],
                    event["tick"],
                    event.get("from_status"),
                    event.get("to_status"),
                    event.get("reason") or "",
                    json.dumps(event.get("evidence") or {}, sort_keys=True),
                    event.get("directive_id"),
                    _now(),
                ),
            )
            self._conn.commit()

    def list_commitment_events(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM commitment_events WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        events: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["evidence"] = json.loads(str(item.pop("evidence_json") or "{}"))
            events.append(item)
        return events

    def insert_commitment_link(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO commitment_intent_links(
                    run_id, tick, cycle, route, tool, args_json, verdict, link_method, reason,
                    commitment_id, objective_id, intent_id, kind, result, outcome_class, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["run_id"],
                    row["tick"],
                    row["cycle"],
                    row.get("route") or "",
                    row["tool"],
                    json.dumps(row.get("args") or {}, sort_keys=True),
                    row["verdict"],
                    row.get("link_method") or "",
                    row.get("reason") or "",
                    row.get("commitment_id"),
                    row.get("objective_id"),
                    row.get("intent_id"),
                    row.get("kind"),
                    row.get("result"),
                    row.get("outcome_class"),
                    _now(),
                ),
            )
            self._conn.commit()

    def update_commitment_link_outcome(
        self, intent_id: str, result: str | None, outcome_class: str | None
    ) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE commitment_intent_links SET result = ?, outcome_class = ? WHERE intent_id = ?",
                (result, outcome_class, intent_id),
            )
            self._conn.commit()

    def list_commitment_links(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM commitment_intent_links WHERE run_id = ? ORDER BY id", (run_id,)
            ).fetchall()
        links: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["args"] = json.loads(str(item.pop("args_json") or "{}"))
            links.append(item)
        return links

    def action_outcome(self, intent_id: str) -> tuple[str | None, str | None] | None:
        """(result, outcome_class) of the persisted action row, or None when not recorded."""
        with self._lock:
            row = self._conn.execute(
                "SELECT result, outcome_class FROM actions WHERE intent_id = ?", (intent_id,)
            ).fetchone()
        if row is None:
            return None
        return row["result"], row["outcome_class"]

    def insert_monitoring_evaluations(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        now = _now()
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO monitoring_evaluations(
                    run_id, tick, slot, obligation_id, domain, status, severity, source_tick,
                    staleness_ticks, value_json, signal, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row["run_id"],
                        row["tick"],
                        row["slot"],
                        row["obligation_id"],
                        row["domain"],
                        row["status"],
                        row.get("severity"),
                        row.get("source_tick"),
                        row.get("staleness_ticks"),
                        json.dumps(row.get("value"), sort_keys=True),
                        row.get("signal"),
                        now,
                    )
                    for row in rows
                ],
            )
            self._conn.commit()

    def list_monitoring_evaluations(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM monitoring_evaluations WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["value"] = json.loads(str(item.pop("value_json") or "null"))
            result.append(item)
        return result

    def record_monitoring_surfacing(
        self, *, run_id: str, tick: int, consumer: str, available: list[str], surfaced: list[str]
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO monitoring_surfacing(run_id, tick, consumer, available_json, surfaced_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, tick, consumer, json.dumps(available), json.dumps(surfaced), _now()),
            )
            self._conn.commit()

    def list_monitoring_surfacing(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM monitoring_surfacing WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["available"] = json.loads(str(item.pop("available_json")))
            item["surfaced"] = json.loads(str(item.pop("surfaced_json")))
            result.append(item)
        return result

    def record_request_counters(
        self, *, run_id: str, tick: int, wall_time: float, total: int, by_route: dict[str, int]
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO request_counters(run_id, tick, wall_time, total, by_route_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, tick, wall_time, total, json.dumps(by_route, sort_keys=True), _now()),
            )
            self._conn.commit()

    def list_request_counters(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM request_counters WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["by_route"] = json.loads(str(item.pop("by_route_json")))
            result.append(item)
        return result


def _dialog_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {str(key): row[key] for key in row.keys()}
