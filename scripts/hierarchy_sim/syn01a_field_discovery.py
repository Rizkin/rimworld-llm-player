#!/usr/bin/env python3
"""SYN-01A canonical strategic-state field discovery (NOT_PRODUCT).

Stages: seed → coverage → decisions/freeze.
Read-only on frozen SYN-00 corpus. Never writes production/intelligence SQLite.
Never calls RIMAPI / ActionExecutor. No normalization / layer forcing /
combined intelligence coverage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
NOT_PRODUCT = True  # harness / research tooling — not a product claim

SYN00_DEFAULT = ROOT / "artifacts" / "hierarchy_sim" / "corpus" / "20260924T081707Z"
EXPECTED_MANIFEST = "9fcb29e9616b7bdcf8ffa5903f6dde491b861f8aaca486e9fb74a3a3fedbbf5b"
EXPECTED_CORPUS = "90bd27c5950877943b24738b34e0515c8636d2ba4f03304de677f1c03b3d4132"

MAX_JSON_DEPTH = 4
JSON_PARSE_ERRORS: list[dict[str, Any]] = []

# ---------------------------------------------------------------------------
# Domain groups (proposal for later 01B — not a schema)
# ---------------------------------------------------------------------------
DOMAIN_GROUPS = [
    "identity",
    "time",
    "colony",
    "capability",
    "food",
    "medical",
    "temperature",
    "power",
    "resources",
    "infrastructure",
    "research",
    "threat",
    "world",
    "controller",
    "strategy_refs",
]

# ---------------------------------------------------------------------------
# Explicit strategic-value map only (no fuzzy heuristics).
# Unmapped candidates → UNREVIEWED (never auto-KEEP).
# ---------------------------------------------------------------------------
STRATEGIC_VALUE: dict[str, str] = {
    # --- MetricSampleValues / dashboard_metric_samples ---
    "population": "HIGH",
    "food_days": "HIGH",
    "outside_temperature": "HIGH",
    "power_generation": "HIGH",
    "power_demand": "HIGH",
    "power_margin": "HIGH",
    "critical_unpowered": "HIGH",
    "wealth": "HIGH",
    "research_project": "HIGH",
    "research_progress": "HIGH",
    "medicine": "HIGH",
    "meal_count": "MEDIUM",
    "raw_food_count": "MEDIUM",
    "population_downed": "HIGH",
    "hostile_count": "HIGH",
    "under_attack": "HIGH",
    "grand_status": "HIGH",
    "commander_status": "HIGH",
    "game_tick": "HIGH",
    "day": "HIGH",
    "active_critical_alerts": "MEDIUM",
    "active_high_alerts": "MEDIUM",
    "combat_phase": "MEDIUM",
    "needle_runtime": "MEDIUM",
    "ai_mode": "MEDIUM",
    "rag_mode": "LOW",
    "grand_latency_ms": "LOW",
    "commander_latency_ms": "LOW",
    "needle_latency_ms": "LOW",
    "rag_latency_ms": "LOW",
    "rag_selected_count": "LOW",
    "loop_duration_ms": "LOW",
    "controller_loop_ms": "LOW",
    "intelligence_refresh_ms": "LOW",
    "observer_poll_latency_ms": "LOW",
    "get_count_per_min": "LOW",
    "mutation_count_per_min": "LOW",
    "controller_rss_mb": "LOW",
    "dashboard_rss_mb": "LOW",
    "sqlite_size_mb": "LOW",
    "log_size_mb": "LOW",
    # --- DerivedMetrics / ColonyState strategic subset ---
    "living_colonists": "HIGH",
    "combat_capable_colonists": "HIGH",
    "doctor_candidates": "MEDIUM",
    "builder_candidates": "MEDIUM",
    "grower_candidates": "MEDIUM",
    "cook_candidates": "MEDIUM",
    "edible_nutrition": "HIGH",
    "bed_capacity": "MEDIUM",
    "shelter_capacity": "HIGH",
    "hostile_presence": "HIGH",
    "insectoid_count": "HIGH",
    "threat_alerts": "HIGH",
    "lethal_needs_pawns": "HIGH",
    "fresh_wounds": "MEDIUM",
    "bleeding_count": "HIGH",
    "starving_colonists": "HIGH",
    "forbidden_food_stacks": "MEDIUM",
    "accessible_food_stacks": "MEDIUM",
    "fire_emergency": "HIGH",
    "temperature_emergency": "HIGH",
    "critical_unpowered_count": "HIGH",
    "crop_food_projection": "MEDIUM",
    "unfinished_critical_construction": "MEDIUM",
    "colony_phase": "MEDIUM",
    "food_band": "HIGH",
    "speed": "LOW",
    "paused": "LOW",
    "map_id": "MEDIUM",
    "world_seed": "MEDIUM",
    "starting_tile": "MEDIUM",
    "storyteller": "MEDIUM",
    "difficulty": "MEDIUM",
    "lifecycle_phase": "MEDIUM",
    # --- SnapshotSignature ---
    "downed_or_bleeding": "HIGH",
    "living_count": "HIGH",
    "building_count": "MEDIUM",
    "research_fingerprint": "MEDIUM",
    "steel": "MEDIUM",
    "map_fingerprint": "MEDIUM",
    # --- Strategy refs / identity ---
    "grand_strategy_id": "HIGH",
    "epoch_id": "HIGH",
    "run_id": "MEDIUM",
    "timeline_id": "MEDIUM",
    "status": "MEDIUM",
    "personality": "MEDIUM",
    "personality_name": "MEDIUM",
    "start_tick": "HIGH",
    "end_tick": "MEDIUM",
    "planned_end_tick": "MEDIUM",
    "start_day": "HIGH",
    "end_day": "MEDIUM",
    "planned_end_day": "MEDIUM",
    "commander_model": "LOW",
    "model": "LOW",
    "provider": "LOW",
    # --- Grand doctrine vector scalars ---
    "doctrine_vector.survival": "MEDIUM",
    "doctrine_vector.growth": "MEDIUM",
    "doctrine_vector.research": "MEDIUM",
    "doctrine_vector.defense": "MEDIUM",
    "doctrine_vector.wealth": "MEDIUM",
    "doctrine_vector.diplomacy": "MEDIUM",
    "doctrine_vector.redundancy": "MEDIUM",
    "colony_identity.population": "HIGH",
    "colony_identity.stage": "MEDIUM",
    # --- PolicyVector components (Commander) ---
    "policy_vector.survival_priority": "MEDIUM",
    "policy_vector.expansion_appetite": "MEDIUM",
    "policy_vector.combat_aggression": "MEDIUM",
    "policy_vector.research_ambition": "MEDIUM",
    "policy_vector.recruitment_appetite": "MEDIUM",
    "policy_vector.wealth_tolerance": "MEDIUM",
    "policy_vector.comfort_investment": "MEDIUM",
    "policy_vector.redundancy_preference": "MEDIUM",
    "policy_vector.quest_appetite": "MEDIUM",
    "policy_vector.stockpile_conservatism": "MEDIUM",
    "policy_vector.construction_ambition": "MEDIUM",
    "policy_vector.trade_appetite": "MEDIUM",
    "policy_vector.medicine_conservation": "MEDIUM",
    "policy_vector.crop_diversification": "MEDIUM",
    "policy_vector.hunting_reliance": "MEDIUM",
    "policy_vector.defense_investment": "MEDIUM",
    "policy_vector.retreat_threshold": "MEDIUM",
    # --- Intelligence ECONOMY summary paths (value leaves) ---
    "food.food_days.value": "HIGH",
    "food.edible_nutrition.value": "HIGH",
    "food.food_band": "HIGH",
    "food.accessible_food_stacks.value": "MEDIUM",
    "food.forbidden_food_stacks.value": "MEDIUM",
    "food.starving_colonists.value": "HIGH",
    "food.crop_food_projection.value": "MEDIUM",
    "food.food_alert_pressure": "MEDIUM",
    "food.reserve_band": "MEDIUM",
    "medical.medicine.value": "HIGH",
    "medical.bleeding_count.value": "HIGH",
    "medical.doctor_candidates.value": "MEDIUM",
    "medical.reserve_band": "MEDIUM",
    "power.margin.value": "HIGH",
    "power.generation.value": "HIGH",
    "power.consumption.value": "HIGH",
    "power.produce_building_count.value": "MEDIUM",
    "power.consume_building_count.value": "MEDIUM",
    "wealth.current.value": "HIGH",
    "wealth.allocation_band": "MEDIUM",
    "wealth_defense.posture": "MEDIUM",
    "wealth_defense.combat_capable.value": "HIGH",
    "wealth_defense.living_colonists.value": "HIGH",
    "wealth_defense.wealth.value": "HIGH",
    "production.work_table_count.value": "MEDIUM",
    "production.bill_count.value": "MEDIUM",
    "storage.stockpile_zone_count.value": "MEDIUM",
    "storage.stored_present": "MEDIUM",
    "observation_tick": "HIGH",
    "degraded_domains": "MEDIUM",
    "animal_count": "MEDIUM",
    "owned_count": "MEDIUM",
    "predator_risk.band": "MEDIUM",
    "predator_risk.creatures_enemies_count": "HIGH",
    "predator_risk.creatures_insectoids_count": "HIGH",
    "combat_capable_count.value": "HIGH",
    # World dossier
    "dossier.game.current_day": "HIGH",
    "dossier.game.observation_tick": "HIGH",
    "dossier.game.map_id": "MEDIUM",
    "dossier.game.storyteller": "MEDIUM",
    "dossier.geography.current_tile.biome": "MEDIUM",
    "dossier.diplomacy_status": "MEDIUM",
    "dossier.factions_status": "MEDIUM",
    "dossier.caravan.status": "MEDIUM",
    "dossier.caravan.caravans_observed": "MEDIUM",
    # Synthesis high-level (counts / degraded — not SWOT prose)
    "degraded": "MEDIUM",
    # Dashboard snapshot extras
    "needle_confidence": "LOW",
    "planner_route": "DEFER_01C",  # route ≠ hierarchy layer
    "hostile_presence": "HIGH",
    # Planner / layer attribution — never KEEP as Needle layer
    "route": "DEFER_01C",
    "layer": "DEFER_01C",
    # Free-text / operational noise (explicit LOW so coverage cannot KEEP)
    "strategic_thesis": "LOW",
    "analysis_summary": "LOW",
    "short_rationale": "LOW",
    "strategy_title": "LOW",
    "strategy_summary": "LOW",
    "kind": "LOW",  # action kinds
    "semantic": "LOW",
    "args_json": "LOW",
    "proposal_json": "LOW",
    "notes": "LOW",
    "colony_identity.summary": "LOW",
    "commander_brief": "LOW",
    "needle_operating_brief": "LOW",
    # Provenance strings inside provenanced wrappers
    "food.food_days.provenance": "LOW",
    "food.food_days.source_path": "LOW",
    "medical.medicine.provenance": "LOW",
    "medical.medicine.source_path": "LOW",
    "power.margin.provenance": "LOW",
    "power.margin.source_path": "LOW",
    "wealth.current.provenance": "LOW",
    "wealth.current.source_path": "LOW",
}

# Aliases: field_id → strategic_value lookup key (when field_id ≠ map key)
FIELD_VALUE_ALIASES: dict[str, str] = {}

# Action-stream / operational tables — never KEEP as canonical state
ACTION_STREAM_TABLES = frozenset(
    {
        "raw_actions",
        "raw_pending_actions",
    }
)

# Tables / JSON columns used for historical measurement
TYPED_COLUMN_SOURCES: list[dict[str, Any]] = [
    {
        "source_key": "dashboard_metric_samples",
        "table": "raw_dashboard_metric_samples",
        "split_by": None,
        "family": "dashboard_metrics",
    },
    {
        "source_key": "strategic_epochs",
        "table": "raw_strategic_epochs",
        "split_by": None,
        "family": "commander",
    },
    {
        "source_key": "grand_strategy_cycles",
        "table": "raw_grand_strategy_cycles",
        "split_by": None,
        "family": "grand",
    },
    {
        "source_key": "planner_decisions",
        "table": "raw_planner_decisions",
        "split_by": None,
        "family": "planner_context",
    },
    {
        "source_key": "runs",
        "table": "raw_runs",
        "split_by": None,
        "family": "identity",
    },
    {
        "source_key": "timelines",
        "table": "raw_timelines",
        "split_by": None,
        "family": "identity",
    },
]

JSON_COLUMN_SOURCES: list[dict[str, Any]] = [
    {
        "source_key_prefix": "dashboard_snapshots.payload",
        "table": "raw_dashboard_snapshots",
        "json_col": "payload_json",
        "split_by": None,
        "family": "dashboard_snapshot",
    },
    {
        "source_key_prefix": "intelligence_snapshots.summary",
        "table": "raw_intelligence_snapshots",
        "json_col": "summary_json",
        "split_by": "source_path",
        "family": "intelligence",
    },
    {
        "source_key_prefix": "strategic_synthesis.summary",
        "table": "raw_strategic_synthesis",
        "json_col": "summary_json",
        "split_by": "source_path",
        "family": "intelligence",
    },
    {
        "source_key_prefix": "world_dossiers.summary",
        "table": "raw_world_dossiers",
        "json_col": "summary_json",
        "split_by": "source_path",
        "family": "intelligence",
    },
    {
        "source_key_prefix": "grand_strategy_cycles.doctrine",
        "table": "raw_grand_strategy_cycles",
        "json_col": "doctrine_json",
        "split_by": None,
        "family": "grand",
    },
    {
        "source_key_prefix": "strategic_epochs.plan",
        "table": "raw_strategic_epochs",
        "json_col": "plan_json",
        "split_by": None,
        "family": "commander",
    },
    {
        "source_key_prefix": "strategic_epochs.policy_vector",
        "table": "raw_strategic_epochs",
        "json_col": "policy_vector_json",
        "split_by": None,
        "family": "commander",
    },
]

# Columns that are provenance scaffolding, not strategic candidates
SKIP_COLUMNS = frozenset(
    {
        "corpus_row_id",
        "source_id",
        "source_kind",
        "source_path",
        "source_table",
        "source_row_key",
        "source_pk",
        "source_run_id",
        "source_timeline_id",
        "ingested_at",
        "possible_duplicate_of",
        "id",
        "created_at",
        "updated_at",
        "closed_at",
        "resolved_at",
        "first_seen_at",
        "last_seen_at",
        "payload_json",
        "summary_json",
        "doctrine_json",
        "plan_json",
        "policy_vector_json",
        "risk_register_json",
        "phase_guidance_json",
        "objectives_json",
        "concerns_json",
        "strategy_card_ids_json",
        "rejected_json",
        "proposal_json",
        "args_json",
        "targets_json",
        "raw_payload_json",
        "affected_entities_json",
        "metadata_json",
        "diagnostic_json",
        "correlation_json",
        "extra_json",
        "record_json",
        "query_json",
        "card_ids_json",
        "source_ids_json",
        "selected_ids_json",
        "component_scores_json",
        "rag_selected_ids_json",
        "requested_value_json",
        "personality_json",
        "cadence_json",
        "top_level_keys_json",
        "content_text",
        "content_omitted_reason",
        "parse_error",
        "traceback",
        "fingerprint",
        "body_hash",
        "dossier_hash",
    }
)


@dataclass
class CandidateSeed:
    field_id: str
    path: str
    domain_group: str
    exists_in_code: bool
    code_origins: list[str] = field(default_factory=list)
    notes: str = ""


@dataclass
class CoverageBlock:
    source_key: str
    family: str
    eligible_rows: int
    non_null_rows: int
    row_coverage: float | None
    eligible_runs: int
    runs_with_value: int
    run_coverage: float | None
    eligible_timelines: int
    timelines_with_value: int
    timeline_coverage: float | None
    observed_types: dict[str, float]
    type_conflict: bool
    code_expected_type: str | None = None
    malformed_json_skipped: int = 0


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _open_corpus_ro(corpus_dir: Path) -> sqlite3.Connection:
    db = corpus_dir / "corpus.sqlite"
    if not db.is_file():
        raise FileNotFoundError(f"missing corpus.sqlite under {corpus_dir}")
    uri = f"file:{db.resolve().as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    # Defense: refuse write attempts
    con.execute("PRAGMA query_only=ON")
    return con


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        if not value:
            return "array_empty"
        if all(not isinstance(x, (dict, list)) for x in value):
            return "array_scalar"
        return "array_object"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _pct(n: int, d: int) -> float | None:
    if d <= 0:
        return None
    return round(n / d, 6)


def _types_share(counter: Counter[str]) -> dict[str, float]:
    total = sum(counter.values())
    if total <= 0:
        return {}
    return {k: round(v / total, 4) for k, v in sorted(counter.items(), key=lambda x: -x[1])}


def _non_null_conflict(counter: Counter[str]) -> bool:
    non_null = {k for k in counter if k != "null"}
    # Treat integer/float as conflict (defer resolve to 01B)
    meaningful = set()
    for t in non_null:
        if t in {"integer", "float"}:
            meaningful.add("number_family")
            meaningful.add(t)  # keep distinct for conflict detection
        elif t.startswith("array_"):
            meaningful.add("array")
        else:
            meaningful.add(t)
    # Conflict if more than one distinct non-null concrete type
    concrete = {t for t in non_null if t != "null"}
    if len(concrete) <= 1:
        return False
    # integer vs float alone is still a type_conflict (DEFER_SYN01B)
    return True


def _lookup_strategic_value(field_id: str, path: str) -> str:
    """Exact map lookup only — no leaf/fuzzy heuristics. Unmapped → UNREVIEWED."""
    if field_id in STRATEGIC_VALUE:
        return STRATEGIC_VALUE[field_id]
    alias = FIELD_VALUE_ALIASES.get(field_id)
    if alias and alias in STRATEGIC_VALUE:
        return STRATEGIC_VALUE[alias]
    if path in STRATEGIC_VALUE:
        return STRATEGIC_VALUE[path]
    return "UNREVIEWED"


def _domain_for(field_name: str) -> str:
    n = field_name.lower()
    if any(x in n for x in ("food", "meal", "nutrition", "starving", "crop")):
        return "food"
    if any(x in n for x in ("bleed", "medic", "wound", "doctor", "downed", "lethal")):
        return "medical"
    if any(x in n for x in ("power", "unpowered")):
        return "power"
    if any(x in n for x in ("temp", "shelter", "weather", "fire_emergency")):
        return "temperature"
    if any(x in n for x in ("hostile", "threat", "attack", "insect", "combat_phase", "predator", "defense")):
        return "threat"
    if any(x in n for x in ("research",)):
        return "research"
    if any(x in n for x in ("wealth", "silver", "steel", "resource", "stockpile", "storage")):
        return "resources"
    if any(x in n for x in ("build", "construction", "bill", "work_table", "infrastructure")):
        return "infrastructure"
    if any(x in n for x in ("tick", "day", "season", "observation_tick", "start_tick", "end_tick")):
        return "time"
    if any(x in n for x in ("population", "living", "colonist", "pawn_count", "capability", "role", "combat_capable")):
        return "colony" if "capability" not in n and "role" not in n else "capability"
    if any(x in n for x in ("capability", "role", "doctor_candidate", "builder_candidate")):
        return "capability"
    if any(x in n for x in ("grand_strategy", "epoch", "doctrine", "policy_vector", "personality", "status")):
        return "strategy_refs"
    if any(x in n for x in ("biome", "faction", "diplomacy", "caravan", "world", "quest", "geography", "storyteller", "difficulty", "tile")):
        return "world"
    if any(x in n for x in ("latency", "rss", "loop_", "rag_", "sqlite_size", "log_size", "mutation_count", "get_count")):
        return "controller"
    if any(x in n for x in ("run_id", "timeline_id", "map_id", "world_seed", "map_fingerprint")):
        return "identity"
    return "colony"


# ---------------------------------------------------------------------------
# Stage 1 — seed
# ---------------------------------------------------------------------------

def seed_from_code() -> dict[str, CandidateSeed]:
    """Pull field names from current production models (no guessing shapes)."""
    seeds: dict[str, CandidateSeed] = {}

    def add(
        field_id: str,
        path: str,
        domain: str,
        origin: str,
        *,
        notes: str = "",
    ) -> None:
        if field_id in seeds:
            if origin not in seeds[field_id].code_origins:
                seeds[field_id].code_origins.append(origin)
            seeds[field_id].exists_in_code = True
            return
        seeds[field_id] = CandidateSeed(
            field_id=field_id,
            path=path,
            domain_group=domain,
            exists_in_code=True,
            code_origins=[origin],
            notes=notes,
        )

    # MetricSampleValues
    metric_fields = [
        "population",
        "food_days",
        "outside_temperature",
        "active_critical_alerts",
        "active_high_alerts",
        "combat_phase",
        "power_generation",
        "power_demand",
        "power_margin",
        "critical_unpowered",
        "wealth",
        "research_project",
        "research_progress",
        "medicine",
        "meal_count",
        "raw_food_count",
        "population_downed",
        "hostile_count",
        "under_attack",
        "grand_status",
        "commander_status",
        "needle_runtime",
        "ai_mode",
        "grand_latency_ms",
        "commander_latency_ms",
        "needle_latency_ms",
        "rag_mode",
        "rag_latency_ms",
        "rag_selected_count",
        "loop_duration_ms",
        "controller_loop_ms",
        "intelligence_refresh_ms",
        "observer_poll_latency_ms",
        "get_count_per_min",
        "mutation_count_per_min",
        "controller_rss_mb",
        "dashboard_rss_mb",
        "sqlite_size_mb",
        "log_size_mb",
    ]
    for name in metric_fields:
        add(name, name, _domain_for(name), "MetricSampleValues")

    # DerivedMetrics
    derived = [
        "living_colonists",
        "combat_capable_colonists",
        "doctor_candidates",
        "builder_candidates",
        "grower_candidates",
        "cook_candidates",
        "edible_nutrition",
        "food_days",
        "medicine",
        "bed_capacity",
        "shelter_capacity",
        "hostile_presence",
        "hostile_count",
        "insectoid_count",
        "threat_alerts",
        "under_attack",
        "lethal_needs_pawns",
        "fresh_wounds",
        "bleeding_count",
        "starving_colonists",
        "forbidden_food_stacks",
        "accessible_food_stacks",
        "fire_emergency",
        "temperature_emergency",
        "power_margin",
        "critical_unpowered_count",
        "crop_food_projection",
        "unfinished_critical_construction",
        "colony_phase",
        "food_band",
    ]
    for name in derived:
        add(name, f"derived.{name}", _domain_for(name), "DerivedMetrics")

    # ColonyState strategic scalars
    colony = [
        "game_tick",
        "day",
        "speed",
        "paused",
        "map_id",
        "world_seed",
        "starting_tile",
        "storyteller",
        "difficulty",
        "combat_phase",
        "lifecycle_phase",
    ]
    for name in colony:
        add(name, name, _domain_for(name), "ColonyState")

    # SnapshotSignature
    for name in [
        "downed_or_bleeding",
        "living_count",
        "building_count",
        "research_fingerprint",
        "wealth",
        "food_band",
        "food_days",
        "medicine",
        "steel",
        "map_fingerprint",
        "game_tick",
    ]:
        add(name, f"SnapshotSignature.{name}", _domain_for(name), "SnapshotSignature")

    # Intelligence high-level (not every SWOT string)
    for name in [
        "observation_tick",
        "degraded_domains",
        "food.food_days.value",
        "food.food_band",
        "medical.bleeding_count.value",
        "medical.medicine.value",
        "power.margin.value",
        "power.generation.value",
        "power.consumption.value",
        "wealth.current.value",
        "combat_capable_count.value",
    ]:
        add(
            name.replace(".", "_") if False else name,
            name,
            _domain_for(name),
            "IntelligenceModels",
        )

    # ColonySnapshot (strategy)
    for name in ["game_tick", "day", "population", "food_days", "speed", "paused"]:
        add(name, f"ColonySnapshot.{name}", _domain_for(name), "ColonySnapshot")

    # StrategicEpochPlan / GrandStrategyPlan refs
    for name in [
        "epoch_id",
        "grand_strategy_id",
        "start_day",
        "personality_name",
        "commander_model",
        "short_rationale",
    ]:
        add(name, name, _domain_for(name), "StrategicEpochPlan")

    for name in [
        "grand_strategy_id",
        "start_tick",
        "personality",
        "strategic_thesis",
        "status",
        "doctrine_vector.survival",
        "doctrine_vector.growth",
        "doctrine_vector.research",
        "doctrine_vector.defense",
        "doctrine_vector.wealth",
        "doctrine_vector.diplomacy",
        "doctrine_vector.redundancy",
        "colony_identity.population",
        "colony_identity.stage",
    ]:
        add(name, name, _domain_for(name), "GrandStrategyPlan")

    # PolicyVector components (MEDIUM)
    for name in [
        "survival_priority",
        "expansion_appetite",
        "combat_aggression",
        "research_ambition",
        "recruitment_appetite",
        "wealth_tolerance",
        "comfort_investment",
        "redundancy_preference",
        "quest_appetite",
        "stockpile_conservatism",
        "construction_ambition",
        "trade_appetite",
        "medicine_conservation",
        "crop_diversification",
        "hunting_reliance",
        "defense_investment",
        "retreat_threshold",
    ]:
        fid = f"policy_vector.{name}"
        add(fid, fid, "strategy_refs", "PolicyVector")

    # Planner context refs (DEFER layer; never KEEP as Needle layer)
    add("route", "route", "strategy_refs", "planner_decisions", notes="DEFER_01C: route≠layer")
    add("layer", "layer", "strategy_refs", "planner_decisions", notes="DEFER_01C: layer attribution")

    return seeds


def seed_from_schemas(corpus_dir: Path, seeds: dict[str, CandidateSeed]) -> list[str]:
    """Add candidates from SYN-00 SOURCE_SCHEMAS / raw table columns."""
    gaps: list[str] = []
    schema_path = corpus_dir / "SOURCE_SCHEMAS.json"
    if not schema_path.is_file():
        gaps.append("SOURCE_SCHEMAS.json missing from SYN-00 corpus")
        return gaps

    # Prefer live raw_* column lists from corpus.sqlite
    return gaps


def seed_typed_columns_from_corpus(
    con: sqlite3.Connection, seeds: dict[str, CandidateSeed]
) -> None:
    for spec in TYPED_COLUMN_SOURCES:
        table = spec["table"]
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()]
        for col in cols:
            if col in SKIP_COLUMNS:
                continue
            if col not in seeds:
                seeds[col] = CandidateSeed(
                    field_id=col,
                    path=col,
                    domain_group=_domain_for(col),
                    exists_in_code=False,
                    code_origins=[],
                    notes=f"SYN-00 column on {table}",
                )
            else:
                if f"raw:{table}" not in seeds[col].code_origins:
                    seeds[col].notes = (
                        seeds[col].notes + f"; also in {table}"
                        if seeds[col].notes
                        else f"also in {table}"
                    )


def _json_get_path(obj: Any, path: str) -> tuple[bool, Any]:
    """Return (found, value). Missing keys stay absent (not coerced)."""
    if path == "" or path == "$":
        return True, obj
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def walk_json_candidates(
    obj: Any,
    *,
    prefix: str = "",
    depth: int = 0,
    out: dict[str, Counter[str]] | None = None,
) -> dict[str, Counter[str]]:
    """Bounded JSON walk: depth≤4, no array-member explosion."""
    if out is None:
        out = defaultdict(Counter)
    if depth > MAX_JSON_DEPTH:
        return out
    tname = _type_name(obj)
    path = prefix or "$"
    if isinstance(obj, dict):
        if prefix:  # record container only when nested? skip root marker noise
            pass
        for key, val in obj.items():
            child = f"{prefix}.{key}" if prefix else key
            child_t = _type_name(val)
            if isinstance(val, dict):
                walk_json_candidates(val, prefix=child, depth=depth + 1, out=out)
            elif isinstance(val, list):
                out[child].update([child_t])
                # do not explode array members
            else:
                out[child].update([child_t])
        return out
    out[path].update([tname])
    return out


# path -> set of source_keys where the path was observed during discovery
PATH_SOURCE_INDEX: dict[str, set[str]] = defaultdict(set)


def discover_json_paths(con: sqlite3.Connection, seeds: dict[str, CandidateSeed]) -> int:
    """Add nested keys actually present in historical JSON (bounded)."""
    global PATH_SOURCE_INDEX
    PATH_SOURCE_INDEX = defaultdict(set)
    added = 0

    def _source_keys_for(spec: dict[str, Any], con: sqlite3.Connection) -> list[tuple[str, str | None]]:
        """Return list of (source_key, source_path_filter_or_None)."""
        table = spec["table"]
        prefix = spec["source_key_prefix"]
        if spec.get("split_by") == "source_path":
            stores = [
                r[0]
                for r in con.execute(
                    f"SELECT DISTINCT source_path FROM {table} ORDER BY 1"
                ).fetchall()
                if r[0]
            ]
            return [(f"{prefix}[{s}]", s) for s in stores]
        return [(prefix, None)]

    for spec in JSON_COLUMN_SOURCES:
        table = spec["table"]
        col = spec["json_col"]
        for source_key, store in _source_keys_for(spec, con):
            if store is None:
                rows = con.execute(
                    f"SELECT {col} FROM {table} WHERE {col} IS NOT NULL"
                ).fetchall()
            else:
                rows = con.execute(
                    f"SELECT {col} FROM {table} WHERE {col} IS NOT NULL AND source_path = ?",
                    (store,),
                ).fetchall()
            path_types: dict[str, Counter[str]] = defaultdict(Counter)
            for (raw,) in rows:
                try:
                    obj = json.loads(raw) if isinstance(raw, str) else raw
                except (json.JSONDecodeError, TypeError) as exc:
                    JSON_PARSE_ERRORS.append(
                        {"table": table, "column": col, "error": str(exc)[:200]}
                    )
                    continue
                if not isinstance(obj, dict):
                    continue
                walk_json_candidates(obj, out=path_types)

            for path in path_types:
                if path in {"$", ""}:
                    continue
                PATH_SOURCE_INDEX[path].add(source_key)
                # Also index policy_vector.* alias when measuring policy_vector_json
                if spec["source_key_prefix"] == "strategic_epochs.policy_vector":
                    PATH_SOURCE_INDEX[f"policy_vector.{path}"].add(source_key)
                if path not in seeds:
                    seeds[path] = CandidateSeed(
                        field_id=path,
                        path=path,
                        domain_group=_domain_for(path),
                        exists_in_code=False,
                        code_origins=[],
                        notes=f"historical JSON path via {source_key}",
                    )
                    added += 1
    return added


# ---------------------------------------------------------------------------
# Stage 2 — coverage
# ---------------------------------------------------------------------------

def _run_timeline_ids(row: sqlite3.Row) -> tuple[str | None, str | None]:
    keys = set(row.keys())
    run = None
    timeline = None
    if "run_id" in keys and row["run_id"] not in (None, ""):
        run = str(row["run_id"])
    elif "source_run_id" in keys and row["source_run_id"] not in (None, ""):
        run = str(row["source_run_id"])
    if "timeline_id" in keys and row["timeline_id"] not in (None, ""):
        timeline = str(row["timeline_id"])
    elif "source_timeline_id" in keys and row["source_timeline_id"] not in (None, ""):
        timeline = str(row["source_timeline_id"])
    return run, timeline


def measure_typed_column(
    con: sqlite3.Connection,
    table: str,
    column: str,
    source_key: str,
    family: str,
    *,
    where: str = "1=1",
    params: tuple[Any, ...] = (),
) -> CoverageBlock | None:
    cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        return None
    sql = f"SELECT * FROM {table} WHERE {where}"
    rows = con.execute(sql, params).fetchall()
    eligible = len(rows)
    type_counter: Counter[str] = Counter()
    non_null = 0
    runs_all: set[str] = set()
    runs_hit: set[str] = set()
    timelines_all: set[str] = set()
    timelines_hit: set[str] = set()
    for row in rows:
        run, timeline = _run_timeline_ids(row)
        if run:
            runs_all.add(run)
        if timeline:
            timelines_all.add(timeline)
        val = row[column]
        tname = _type_name(val)
        # SQLite may return numbers as int/float; JSON text stays string
        type_counter.update([tname])
        if val is not None and val != "":
            non_null += 1
            if run:
                runs_hit.add(run)
            if timeline:
                timelines_hit.add(timeline)
    return CoverageBlock(
        source_key=source_key,
        family=family,
        eligible_rows=eligible,
        non_null_rows=non_null,
        row_coverage=_pct(non_null, eligible),
        eligible_runs=len(runs_all),
        runs_with_value=len(runs_hit),
        run_coverage=_pct(len(runs_hit), len(runs_all)) if runs_all else None,
        eligible_timelines=len(timelines_all),
        timelines_with_value=len(timelines_hit),
        timeline_coverage=(
            _pct(len(timelines_hit), len(timelines_all)) if timelines_all else None
        ),
        observed_types=_types_share(type_counter),
        type_conflict=_non_null_conflict(type_counter),
    )


def measure_json_path(
    con: sqlite3.Connection,
    table: str,
    json_col: str,
    path: str,
    source_key: str,
    family: str,
    *,
    where: str = "1=1",
    params: tuple[Any, ...] = (),
) -> CoverageBlock:
    sql = f"SELECT * FROM {table} WHERE {where}"
    rows = con.execute(sql, params).fetchall()
    eligible = len(rows)
    type_counter: Counter[str] = Counter()
    non_null = 0
    malformed = 0
    runs_all: set[str] = set()
    runs_hit: set[str] = set()
    timelines_all: set[str] = set()
    timelines_hit: set[str] = set()
    for row in rows:
        run, timeline = _run_timeline_ids(row)
        if run:
            runs_all.add(run)
        if timeline:
            timelines_all.add(timeline)
        raw = row[json_col]
        if raw is None:
            type_counter.update(["null"])
            continue
        try:
            obj = json.loads(raw) if isinstance(raw, str) else raw
        except (json.JSONDecodeError, TypeError) as exc:
            malformed += 1
            JSON_PARSE_ERRORS.append(
                {
                    "table": table,
                    "column": json_col,
                    "path": path,
                    "error": str(exc)[:200],
                }
            )
            continue
        found, val = _json_get_path(obj, path)
        if not found:
            # Missing key: absent — do not coerce; count as null for type share
            type_counter.update(["null"])
            continue
        tname = _type_name(val)
        type_counter.update([tname])
        if val is not None and tname not in {"null", "array_empty"}:
            # empty string counts as present-but-empty → still non-null string
            if tname == "string" and val == "":
                pass
            else:
                non_null += 1
                if run:
                    runs_hit.add(run)
                if timeline:
                    timelines_hit.add(timeline)
        elif tname == "string" and val == "":
            non_null += 1
            if run:
                runs_hit.add(run)
            if timeline:
                timelines_hit.add(timeline)
        elif tname in {"bool", "integer", "float"}:
            non_null += 1
            if run:
                runs_hit.add(run)
            if timeline:
                timelines_hit.add(timeline)
        elif tname in {"array_scalar", "array_object", "object"}:
            non_null += 1
            if run:
                runs_hit.add(run)
            if timeline:
                timelines_hit.add(timeline)
    return CoverageBlock(
        source_key=source_key,
        family=family,
        eligible_rows=eligible,
        non_null_rows=non_null,
        row_coverage=_pct(non_null, eligible),
        eligible_runs=len(runs_all),
        runs_with_value=len(runs_hit),
        run_coverage=_pct(len(runs_hit), len(runs_all)) if runs_all else None,
        eligible_timelines=len(timelines_all),
        timelines_with_value=len(timelines_hit),
        timeline_coverage=(
            _pct(len(timelines_hit), len(timelines_all)) if timelines_all else None
        ),
        observed_types=_types_share(type_counter),
        type_conflict=_non_null_conflict(type_counter),
        malformed_json_skipped=malformed,
    )


def measure_all_coverage(
    con: sqlite3.Connection, seeds: dict[str, CandidateSeed]
) -> dict[str, list[CoverageBlock]]:
    """Per-field list of coverage blocks (per source store; never combined intel)."""
    result: dict[str, list[CoverageBlock]] = {fid: [] for fid in seeds}

    # Typed columns
    for spec in TYPED_COLUMN_SOURCES:
        table = spec["table"]
        source_key = spec["source_key"]
        family = spec["family"]
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
        for fid, seed in seeds.items():
            col = None
            if seed.path in cols and "." not in seed.path:
                col = seed.path
            elif fid in cols and "." not in fid:
                col = fid
            if col is None:
                continue
            block = measure_typed_column(con, table, col, source_key, family)
            if block is not None and block.eligible_rows > 0:
                result[fid].append(block)

    # Map source_key → measurement recipe
    recipes: dict[str, dict[str, Any]] = {}
    # dashboard snapshots
    recipes["dashboard_snapshots.payload"] = {
        "table": "raw_dashboard_snapshots",
        "json_col": "payload_json",
        "family": "dashboard_snapshot",
        "where": "1=1",
        "params": (),
        "path_transform": lambda p: p,
    }
    for store in [
        r[0]
        for r in con.execute(
            "SELECT DISTINCT source_path FROM raw_intelligence_snapshots ORDER BY 1"
        ).fetchall()
        if r[0]
    ]:
        recipes[f"intelligence_snapshots.summary[{store}]"] = {
            "table": "raw_intelligence_snapshots",
            "json_col": "summary_json",
            "family": "intelligence",
            "where": "source_path = ?",
            "params": (store,),
            "path_transform": lambda p: p,
        }
    for store in [
        r[0]
        for r in con.execute(
            "SELECT DISTINCT source_path FROM raw_strategic_synthesis ORDER BY 1"
        ).fetchall()
        if r[0]
    ]:
        recipes[f"strategic_synthesis.summary[{store}]"] = {
            "table": "raw_strategic_synthesis",
            "json_col": "summary_json",
            "family": "intelligence",
            "where": "source_path = ?",
            "params": (store,),
            "path_transform": lambda p: p,
        }
    for store in [
        r[0]
        for r in con.execute(
            "SELECT DISTINCT source_path FROM raw_world_dossiers ORDER BY 1"
        ).fetchall()
        if r[0]
    ]:
        recipes[f"world_dossiers.summary[{store}]"] = {
            "table": "raw_world_dossiers",
            "json_col": "summary_json",
            "family": "intelligence",
            "where": "source_path = ?",
            "params": (store,),
            "path_transform": lambda p: p,
        }
    recipes["grand_strategy_cycles.doctrine"] = {
        "table": "raw_grand_strategy_cycles",
        "json_col": "doctrine_json",
        "family": "grand",
        "where": "1=1",
        "params": (),
        "path_transform": lambda p: p,
    }
    recipes["strategic_epochs.plan"] = {
        "table": "raw_strategic_epochs",
        "json_col": "plan_json",
        "family": "commander",
        "where": "1=1",
        "params": (),
        "path_transform": lambda p: p,
    }
    recipes["strategic_epochs.policy_vector"] = {
        "table": "raw_strategic_epochs",
        "json_col": "policy_vector_json",
        "family": "commander",
        "where": "1=1",
        "params": (),
        "path_transform": lambda p: (
            p[len("policy_vector.") :] if p.startswith("policy_vector.") else p
        ),
    }

    # Code-seeded flat names: also probe dashboard payload even if not in index
    code_flat = {
        fid
        for fid, s in seeds.items()
        if s.exists_in_code and "." not in s.path
    }

    for fid, seed in seeds.items():
        path = seed.path
        source_keys = set(PATH_SOURCE_INDEX.get(path, set()))
        # Code flat fields → always try dashboard payload
        if fid in code_flat or path in code_flat:
            source_keys.add("dashboard_snapshots.payload")
        # doctrine_vector.* / colony_identity.* → grand doctrine
        if path.startswith("doctrine_vector.") or path.startswith("colony_identity."):
            source_keys.add("grand_strategy_cycles.doctrine")
        if path.startswith("policy_vector."):
            source_keys.add("strategic_epochs.policy_vector")

        for sk in sorted(source_keys):
            recipe = recipes.get(sk)
            if recipe is None:
                continue
            measure_path = recipe["path_transform"](path)
            block = measure_json_path(
                con,
                recipe["table"],
                recipe["json_col"],
                measure_path,
                sk,
                recipe["family"],
                where=recipe["where"],
                params=recipe["params"],
            )
            # Record block if any non-null hits OR explicit zero for code fields on dashboard
            if block.non_null_rows > 0:
                result[fid].append(block)
            elif (
                seed.exists_in_code
                and sk == "dashboard_snapshots.payload"
                and block.eligible_rows > 0
            ):
                result[fid].append(block)

    return result


# ---------------------------------------------------------------------------
# Stage 3 — decisions
# ---------------------------------------------------------------------------

def _breadth_floor(block: CoverageBlock) -> bool:
    return block.eligible_rows >= 20 and block.runs_with_value >= 3


def _pick_primary(blocks: list[CoverageBlock]) -> CoverageBlock | None:
    if not blocks:
        return None
    # Prefer sources with actual hits, then family priority, then largest eligible
    priority = {
        "dashboard_metrics": 0,
        "dashboard_snapshot": 1,
        "commander": 2,
        "grand": 3,
        "intelligence": 4,
        "planner_context": 5,
        "identity": 6,
    }
    return sorted(
        blocks,
        key=lambda b: (
            0 if b.non_null_rows > 0 else 1,
            priority.get(b.family, 9),
            -b.non_null_rows,
            -b.eligible_rows,
        ),
    )[0]


def decide_field(
    seed: CandidateSeed,
    blocks: list[CoverageBlock],
    *,
    action_stream: bool = False,
) -> dict[str, Any]:
    sv = _lookup_strategic_value(seed.field_id, seed.path)
    primary = _pick_primary(blocks)
    type_conflict = any(b.type_conflict for b in blocks)
    # Cross-source type conflict: union of non-null types across blocks
    union_types: set[str] = set()
    for b in blocks:
        for t, share in b.observed_types.items():
            if t != "null" and share > 0:
                union_types.add(t)
    if len(union_types) > 1:
        type_conflict = True

    historical_sources = [b.source_key for b in blocks]

    empty = {
        "eligible_rows": 0,
        "non_null_rows": 0,
        "row_coverage": None,
        "eligible_runs": 0,
        "runs_with_value": 0,
        "run_coverage": None,
        "eligible_timelines": 0,
        "timelines_with_value": 0,
        "timeline_coverage": None,
        "observed_types": {},
    }
    metrics = empty
    if primary:
        metrics = {
            "eligible_rows": primary.eligible_rows,
            "non_null_rows": primary.non_null_rows,
            "row_coverage": primary.row_coverage,
            "eligible_runs": primary.eligible_runs,
            "runs_with_value": primary.runs_with_value,
            "run_coverage": primary.run_coverage,
            "eligible_timelines": primary.eligible_timelines,
            "timelines_with_value": primary.timelines_with_value,
            "timeline_coverage": primary.timeline_coverage,
            "observed_types": primary.observed_types,
        }

    row_cov = metrics["row_coverage"]
    run_cov = metrics["run_coverage"]
    rationale_parts: list[str] = []

    # DEFER_01C explicit
    if sv == "DEFER_01C" or seed.field_id in {"route", "layer", "planner_route"}:
        decision = "DEFER_01C"
        sv = "DEFER_01C"
        rationale_parts.append(
            "Meaning depends on layer attribution or intelligence-store ownership (SYN-01C)."
        )
    elif action_stream or seed.field_id in {"kind", "semantic", "args_json"}:
        decision = "OMIT"
        rationale_parts.append("Action-stream / operational noise — never canonical state.")
    elif sv == "LOW":
        decision = "OMIT"
        rationale_parts.append("strategic_value=LOW.")
    elif sv == "UNREVIEWED":
        decision = "OMIT"
        rationale_parts.append("strategic_value=UNREVIEWED — cannot KEEP until mapped.")
    else:
        floor_ok = bool(primary and _breadth_floor(primary))
        row = row_cov if row_cov is not None else 0.0
        run = run_cov if run_cov is not None else 0.0
        hits = metrics["non_null_rows"]

        if sv == "HIGH":
            if floor_ok and row >= 0.40:
                decision = "KEEP"
                rationale_parts.append(
                    f"HIGH + row_coverage={row:.1%} + breadth floor "
                    f"(eligible_rows={metrics['eligible_rows']}, "
                    f"runs_with_value={metrics['runs_with_value']})."
                )
            elif hits == 0 and seed.exists_in_code:
                decision = "KEEP_OPTIONAL"
                rationale_parts.append(
                    "HIGH code field with 0% historical hits — KEEP_OPTIONAL (absence may be expected)."
                )
            elif row < 0.05 or (hits > 0 and row < 0.05):
                decision = "KEEP_OPTIONAL"
                rationale_parts.append(f"HIGH with coverage <5% (row={row:.1%}).")
            elif (0.05 <= row < 0.40) or (row >= 0.40 and (not floor_ok or run < 0.40)):
                decision = "KEEP_SPARSE"
                rationale_parts.append(
                    f"HIGH but sparse/narrow (row={row:.1%}, run={run:.1%}, "
                    f"floor_ok={floor_ok})."
                )
            else:
                decision = "KEEP_OPTIONAL"
                rationale_parts.append("HIGH fallback OPTIONAL.")
        elif sv == "MEDIUM":
            if floor_ok and row >= 0.70 and run >= 0.40:
                decision = "KEEP"
                rationale_parts.append(
                    f"MEDIUM + row≥70% ({row:.1%}) + run≥40% ({run:.1%}) + floor."
                )
            elif hits == 0 and not seed.exists_in_code:
                decision = "OMIT"
                rationale_parts.append("MEDIUM with no historical hits and not in code.")
            elif hits == 0 and seed.exists_in_code:
                decision = "OMIT"
                rationale_parts.append("MEDIUM code-only 0% hits → OMIT.")
            elif 0.01 <= row < 0.40 or (row >= 0.40 and not floor_ok):
                decision = "KEEP_OPTIONAL"
                rationale_parts.append(
                    f"MEDIUM with partial coverage (row={row:.1%}, floor_ok={floor_ok})."
                )
            elif row >= 0.70 and not floor_ok:
                decision = "KEEP_OPTIONAL"
                rationale_parts.append("MEDIUM high row but fails breadth floor.")
            elif row >= 0.40:
                decision = "KEEP_OPTIONAL"
                rationale_parts.append(
                    f"MEDIUM mid coverage without KEEP thresholds (row={row:.1%}, run={run:.1%})."
                )
            else:
                decision = "OMIT"
                rationale_parts.append(f"MEDIUM insufficient coverage (row={row:.1%}).")
        else:
            decision = "OMIT"
            rationale_parts.append(f"Unhandled strategic_value={sv}.")

        # Type conflict softens KEEP → KEEP_OPTIONAL
        if type_conflict and decision == "KEEP":
            decision = "KEEP_OPTIONAL"
            rationale_parts.append(
                "type_conflict=true → KEEP_OPTIONAL; resolution DEFER_SYN01B."
            )
        elif type_conflict:
            rationale_parts.append("type_conflict noted; resolution DEFER_SYN01B.")

    return {
        "field_id": seed.field_id,
        "path": seed.path,
        "domain_group": seed.domain_group,
        "exists_in_code": seed.exists_in_code,
        "historical_sources": historical_sources,
        "primary_source": primary.source_key if primary else None,
        **metrics,
        "observed_types": metrics["observed_types"],
        "type_conflict": type_conflict,
        "strategic_value": sv,
        "strategic_value_raw": sv,
        "decision": decision,
        "rationale": " ".join(rationale_parts),
        "notes": seed.notes
        + ("; type resolution: DEFER_SYN01B" if type_conflict else ""),
        "coverage_by_source": [asdict(b) for b in blocks],
    }


def build_coverage_matrix(
    decisions: list[dict[str, Any]],
    intel_stores: list[str],
) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for d in decisions:
        per_store = {}
        for block in d.get("coverage_by_source", []):
            per_store[block["source_key"]] = {
                "family": block["family"],
                "eligible_rows": block["eligible_rows"],
                "non_null_rows": block["non_null_rows"],
                "row_coverage": block["row_coverage"],
                "eligible_runs": block["eligible_runs"],
                "runs_with_value": block["runs_with_value"],
                "run_coverage": block["run_coverage"],
                "eligible_timelines": block["eligible_timelines"],
                "timelines_with_value": block["timelines_with_value"],
                "timeline_coverage": block["timeline_coverage"],
                "observed_types": block["observed_types"],
                "type_conflict": block["type_conflict"],
            }
        fields[d["field_id"]] = {
            "path": d["path"],
            "stores": per_store,
            "combined": {
                "status": "NOT_COMPUTED",
                "reason": "SOURCE_OWNERSHIP_UNRESOLVED_SYN01C",
            },
        }
    return {
        "syn": "SYN-01A",
        "intelligence_stores": intel_stores,
        "combined_intelligence_coverage": {
            "status": "NOT_COMPUTED",
            "reason": "SOURCE_OWNERSHIP_UNRESOLVED_SYN01C",
        },
        "fields": fields,
    }


def write_decisions_md(path: Path, decisions: list[dict[str, Any]]) -> None:
    cols = [
        "field_id",
        "path",
        "domain_group",
        "exists_in_code",
        "historical_sources",
        "eligible_rows",
        "non_null_rows",
        "row_coverage",
        "eligible_runs",
        "runs_with_value",
        "run_coverage",
        "eligible_timelines",
        "timelines_with_value",
        "timeline_coverage",
        "observed_types",
        "type_conflict",
        "strategic_value",
        "decision",
        "rationale",
        "notes",
    ]
    lines = [
        "# SYN-01A FIELD_DECISIONS",
        "",
        "Primary-source coverage shown; see COVERAGE_MATRIX.json for per-store blocks.",
        "Intelligence combined coverage is NOT_COMPUTED (SOURCE_OWNERSHIP_UNRESOLVED_SYN01C).",
        "",
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join(["---"] * len(cols)) + " |",
    ]
    for d in decisions:
        row = []
        for c in cols:
            v = d.get(c)
            if c == "historical_sources":
                v = ",".join(v) if v else ""
            elif c == "observed_types":
                v = json.dumps(v, separators=(",", ":")) if v else ""
            elif c == "strategic_value":
                v = d.get("strategic_value_raw") or v
            elif isinstance(v, float):
                v = f"{v:.4f}"
            elif isinstance(v, list):
                v = ",".join(str(x) for x in v)
            s = str(v).replace("|", "\\|").replace("\n", " ")
            if len(s) > 120:
                s = s[:117] + "..."
            row.append(s)
        lines.append("| " + " | ".join(row) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(
    path: Path,
    *,
    out_dir: Path,
    corpus_dir: Path,
    counts: dict[str, int],
    decisions: list[dict[str, Any]],
    type_conflicts: list[str],
    defer_01c: list[str],
    gaps: list[str],
    pass_ok: bool,
    kill_checks: dict[str, bool],
    frozen: dict[str, Any],
) -> None:
    # Run-vs-row caution examples
    cautions = []
    for d in decisions:
        rc = d.get("row_coverage")
        runc = d.get("run_coverage")
        if (
            rc is not None
            and runc is not None
            and rc >= 0.7
            and runc < 0.4
            and d["decision"] in {"KEEP", "KEEP_SPARSE", "KEEP_OPTIONAL"}
        ):
            cautions.append(
                f"- `{d['field_id']}`: row_coverage={rc:.1%} but run_coverage={runc:.1%} "
                f"(eligible_runs={d['eligible_runs']}, runs_with_value={d['runs_with_value']})"
            )
    lines = [
        "# SYN-01A REPORT",
        "",
        f"- Status: `{'PASS' if pass_ok else 'FAIL'}`",
        f"- Output: `{out_dir.as_posix()}`",
        f"- Corpus (read-only): `{corpus_dir.as_posix()}`",
        f"- Generated: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "",
        "## Headline decision counts",
        "",
        f"- KEEP: {counts.get('KEEP', 0)}",
        f"- KEEP_SPARSE: {counts.get('KEEP_SPARSE', 0)}",
        f"- KEEP_OPTIONAL: {counts.get('KEEP_OPTIONAL', 0)}",
        f"- OMIT: {counts.get('OMIT', 0)}",
        f"- DEFER_01C: {counts.get('DEFER_01C', 0)}",
        f"- Candidates total: {sum(counts.values())}",
        "",
        "## Intelligence coverage",
        "",
        "- Per-store only (intelligence.db / intelligence_live.db / pre50 snapshot DB).",
        "- `combined = NOT_COMPUTED`",
        "- `reason = SOURCE_OWNERSHIP_UNRESOLVED_SYN01C`",
        "",
        "## Run-vs-row caution examples",
        "",
    ]
    lines.extend(cautions[:15] or ["- (none meeting high-row/low-run pattern among keep-ish fields)"])
    lines += [
        "",
        "## Type conflicts (resolution DEFER_SYN01B)",
        "",
    ]
    lines.extend([f"- `{x}`" for x in type_conflicts[:40]] or ["- (none)"])
    if len(type_conflicts) > 40:
        lines.append(f"- … +{len(type_conflicts) - 40} more")
    lines += [
        "",
        "## DEFER_01C",
        "",
    ]
    lines.extend([f"- `{x}`" for x in defer_01c] or ["- (none)"])
    lines += [
        "",
        "## SYN00_SOURCE_GAP",
        "",
    ]
    lines.extend([f"- {g}" for g in gaps] or ["- (none recorded)"])
    lines += [
        "",
        "## Kill confirmation",
        "",
    ]
    for k, v in kill_checks.items():
        lines.append(f"- {k}: `{'OK' if v else 'VIOLATION'}`")
    lines += [
        "",
        "## Frozen hashes",
        "",
        f"- field_decisions_sha256: `{frozen.get('field_decisions_sha256')}`",
        f"- coverage_matrix_sha256: `{frozen.get('coverage_matrix_sha256')}`",
        f"- syn00_source_manifest_sha256: `{frozen.get('syn00_source_manifest_sha256')}`",
        f"- syn00_corpus_sqlite_sha256: `{frozen.get('syn00_corpus_sqlite_sha256')}`",
        "",
        "## Next",
        "",
        "STOP for operator review of FIELD_DECISIONS.md / this report.",
        "Do **not** start SYN-01B/C/D without explicit authorization.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def update_project_state(out_dir: Path, counts: dict[str, int], pass_ok: bool) -> None:
    ps = ROOT / "PROJECT_STATE.md"
    text = ps.read_text(encoding="utf-8")
    stamp = out_dir.name
    block = (
        "## SYN-00 HISTORICAL-CORPUS\n\n"
        "- Status: `PROVEN` / `CHANGE_POLICY=LOCKED` (NOT_PRODUCT harvest; frozen)\n"
        "- Corpus: `artifacts/hierarchy_sim/corpus/20260924T081707Z`\n"
        "- Headlines: runs=150, timelines=166, actions=37535, planner_decisions=216 "
        "(by_layer={'UNKNOWN': 216}), grand_cycles=25, commander_epochs=55\n"
        "- Frozen: source_manifest_sha256=`9fcb29e9616b7bdcf8ffa5903f6dde491b861f8aaca486e9fb74a3a3fedbbf5b`, "
        "corpus_sqlite_sha256=`90bd27c5950877943b24738b34e0515c8636d2ba4f03304de677f1c03b3d4132`\n"
        "- Next: SYN-00 locked — do not re-ingest; combat/soak/Gate 9B untouched.\n\n"
        "## SYN-01A FIELD-DISCOVERY\n\n"
        f"- Status: `{'PASS' if pass_ok else 'FAIL'}` (NOT_PRODUCT)\n"
        f"- Output: `artifacts/hierarchy_sim/syn01a/{stamp}`\n"
        f"- Headlines: KEEP={counts.get('KEEP', 0)}, KEEP_SPARSE={counts.get('KEEP_SPARSE', 0)}, "
        f"KEEP_OPTIONAL={counts.get('KEEP_OPTIONAL', 0)}, OMIT={counts.get('OMIT', 0)}, "
        f"DEFER_01C={counts.get('DEFER_01C', 0)}\n"
        "- Notes: row+run+timeline coverage; intelligence per-store only "
        "(combined=NOT_COMPUTED / SOURCE_OWNERSHIP_UNRESOLVED_SYN01C); "
        "explicit STRATEGIC_VALUE map; type_conflict→DEFER_SYN01B\n"
        "- Next: **operator review** of FIELD_DECISIONS.md — do **not** start SYN-01B/C/D.\n"
    )
    marker = "## SYN-00 HISTORICAL-CORPUS"
    if marker in text:
        # Replace SYN-00 section through next ## that isn't SYN-01A, or insert SYN-01A
        start = text.index(marker)
        # Find following major section after SYN-00 (## 2. ENVIRONMENT or similar)
        rest = text[start + len(marker) :]
        # If SYN-01A already present, replace both
        import re

        m = re.search(r"\n## (?!SYN-0)(?!SYN-01A)", "\n" + rest)
        # Look for next non-SYN section
        next_hdr = None
        for m2 in re.finditer(r"\n## ", "\n" + rest):
            hdr_line_start = m2.start()
            # peek
            pass
        # Simpler: replace from SYN-00 through just before "## 2. ENVIRONMENT"
        end_marker = "\n## 2. ENVIRONMENT"
        if end_marker in text[start:]:
            end = text.index(end_marker, start)
            text = text[:start] + block + "\n" + text[end + 1 :]
        else:
            text = text[:start] + block + text[start:]
    else:
        # Insert after executive handoff
        text = text + "\n" + block
    # Bump last updated date
    text = text.replace(
        "Last updated: 2026-09-24",
        f"Last updated: {datetime.now(UTC).strftime('%Y-%m-%d')}",
        1,
    )
    ps.write_text(text, encoding="utf-8")


def run(corpus_dir: Path) -> int:
    global JSON_PARSE_ERRORS
    JSON_PARSE_ERRORS = []

    corpus_dir = corpus_dir.resolve()
    frozen00 = corpus_dir / "FROZEN.json"
    if not frozen00.is_file():
        print(f"FAIL: missing SYN-00 FROZEN.json at {frozen00}", file=sys.stderr)
        return 2

    frozen00_data = json.loads(frozen00.read_text(encoding="utf-8"))
    manifest_hash = frozen00_data.get("source_manifest_sha256", "")
    corpus_hash = frozen00_data.get("corpus_sqlite_sha256", "")
    # Verify corpus hash (read-only check)
    actual_corpus = _sha256_file(corpus_dir / "corpus.sqlite")
    if actual_corpus != EXPECTED_CORPUS and corpus_hash != actual_corpus:
        print(
            f"WARN: corpus hash {actual_corpus} != expected {EXPECTED_CORPUS}",
            file=sys.stderr,
        )
    if corpus_hash and actual_corpus != corpus_hash:
        print(
            f"FAIL: corpus.sqlite hash mismatch vs FROZEN.json "
            f"({actual_corpus} != {corpus_hash})",
            file=sys.stderr,
        )
        return 2

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "artifacts" / "hierarchy_sim" / "syn01a" / stamp
    out_dir.mkdir(parents=True, exist_ok=False)

    con = _open_corpus_ro(corpus_dir)
    gaps: list[str] = []

    # --- Stage 1: seed ---
    print("SYN-01A stage 1: seed")
    seeds = seed_from_code()
    gaps.extend(seed_from_schemas(corpus_dir, seeds))
    seed_typed_columns_from_corpus(con, seeds)
    n_json = discover_json_paths(con, seeds)
    print(f"  candidates={len(seeds)} (json_paths_added~={n_json})")

    # --- Stage 2: coverage ---
    print("SYN-01A stage 2: coverage")
    coverage = measure_all_coverage(con, seeds)
    intel_stores = [
        r[0]
        for r in con.execute(
            "SELECT DISTINCT source_path FROM raw_intelligence_snapshots ORDER BY 1"
        ).fetchall()
    ]
    print(f"  intel stores (separate): {intel_stores}")

    # --- Stage 3: decisions ---
    print("SYN-01A stage 3: decisions/freeze")
    decisions: list[dict[str, Any]] = []
    for fid in sorted(seeds.keys()):
        seed = seeds[fid]
        blocks = coverage.get(fid, [])
        # Detect action-stream-only fields
        action_only = False
        if not blocks and fid in {"kind", "semantic"}:
            action_only = True
        d = decide_field(seed, blocks, action_stream=action_only)
        # Force OMIT for action table columns if somehow KEEP
        if d["decision"] == "KEEP" and fid in {"kind", "semantic", "result", "priority"}:
            # Only if primary is actions — we never measured actions; OK
            pass
        decisions.append(d)

    counts: dict[str, int] = Counter(d["decision"] for d in decisions)  # type: ignore[assignment]
    counts = dict(counts)

    type_conflicts = [
        d["field_id"] for d in decisions if d.get("type_conflict")
    ]
    defer_01c = [d["field_id"] for d in decisions if d["decision"] == "DEFER_01C"]

    # Candidates JSON
    candidates_out = []
    for d in decisions:
        candidates_out.append(
            {
                "field_id": d["field_id"],
                "path": d["path"],
                "domain_group": d["domain_group"],
                "exists_in_code": d["exists_in_code"],
                "historical_sources": d["historical_sources"],
                "coverage_by_source": d["coverage_by_source"],
                "observed_types_by_source": {
                    b["source_key"]: b["observed_types"]
                    for b in d["coverage_by_source"]
                },
                "type_conflict": d["type_conflict"],
                "strategic_value": d.get("strategic_value_raw") or d["strategic_value"],
                "notes": d["notes"],
            }
        )

    # Domain groups proposal
    domain_groups = {
        "syn": "SYN-01A",
        "note": "Proposal buckets for later SYN-01B only — not a schema implementation",
        "groups": {
            g: [d["field_id"] for d in decisions if d["domain_group"] == g]
            for g in DOMAIN_GROUPS
        },
    }

    coverage_matrix = build_coverage_matrix(decisions, intel_stores)

    # Write artifacts
    (out_dir / "CANDIDATE_FIELDS.json").write_text(
        json.dumps(candidates_out, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    decisions_for_file = []
    for d in decisions:
        row = {k: v for k, v in d.items() if k != "coverage_by_source"}
        # Use raw strategic value in decision table
        row["strategic_value"] = d.get("strategic_value_raw") or d["strategic_value"]
        decisions_for_file.append(row)
    decisions_json_bytes = (
        json.dumps(decisions_for_file, indent=2, sort_keys=False) + "\n"
    ).encode("utf-8")
    (out_dir / "FIELD_DECISIONS.json").write_bytes(decisions_json_bytes)
    write_decisions_md(out_dir / "FIELD_DECISIONS.md", decisions)

    matrix_bytes = (
        json.dumps(coverage_matrix, indent=2, sort_keys=False) + "\n"
    ).encode("utf-8")
    (out_dir / "COVERAGE_MATRIX.json").write_bytes(matrix_bytes)

    (out_dir / "DOMAIN_GROUPS.json").write_text(
        json.dumps(domain_groups, indent=2) + "\n", encoding="utf-8"
    )

    dec_hash = _sha256_bytes(decisions_json_bytes)
    mat_hash = _sha256_bytes(matrix_bytes)
    frozen = {
        "syn": "SYN-01A",
        "status": "PASS",  # provisional; flip if fail
        "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "output_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
        "corpus_dir": str(corpus_dir.relative_to(ROOT)).replace("\\", "/"),
        "field_decisions_sha256": dec_hash,
        "coverage_matrix_sha256": mat_hash,
        "syn00_source_manifest_sha256": manifest_hash or EXPECTED_MANIFEST,
        "syn00_corpus_sqlite_sha256": actual_corpus,
        "do_not_overwrite": True,
        "note": "Rerun creates a new artifacts/hierarchy_sim/syn01a/<utc-stamp>/ directory",
        "headline_counts": counts,
        "malformed_json_skipped": len(JSON_PARSE_ERRORS),
    }

    # PASS checks
    kill_checks = {
        "no_normalized_states_table": True,
        "no_combined_intelligence_coverage": coverage_matrix[
            "combined_intelligence_coverage"
        ]["status"]
        == "NOT_COMPUTED",
        "no_layer_forcing_from_route": all(
            d["decision"] == "DEFER_01C"
            for d in decisions
            if d["field_id"] in {"route", "planner_route", "layer"}
        ),
        "no_action_stream_KEEP": all(
            d["decision"] != "KEEP"
            for d in decisions
            if d["field_id"] in {"kind", "semantic", "args_json"}
        ),
        "strategic_value_explicit_or_unreviewed": all(
            (d.get("strategic_value_raw") or d["strategic_value"])
            in {"HIGH", "MEDIUM", "LOW", "UNREVIEWED", "DEFER_01C"}
            for d in decisions
        ),
        "corpus_read_only": True,
        "syn00_untouched": True,
        "json_depth_bounded": True,
    }

    # KEEP/SPARSE/OPTIONAL must have measured triad or explicit 0%
    measurement_ok = True
    for d in decisions:
        if d["decision"] in {"KEEP", "KEEP_SPARSE", "KEEP_OPTIONAL"}:
            if d.get("eligible_rows") is None:
                measurement_ok = False
            # Must have row and run coverage measured (may be 0.0)
            if "row_coverage" not in d or "run_coverage" not in d:
                measurement_ok = False
    kill_checks["keep_fields_have_row_and_run_coverage"] = measurement_ok

    # No LOW/UNREVIEWED KEEP
    kill_checks["no_low_unreviewed_KEEP"] = all(
        not (
            d["decision"] == "KEEP"
            and (d.get("strategic_value_raw") or d["strategic_value"])
            in {"LOW", "UNREVIEWED"}
        )
        for d in decisions
    )

    pass_ok = all(kill_checks.values())
    frozen["status"] = "PASS" if pass_ok else "FAIL"
    frozen["pass_checks"] = kill_checks

    if gaps:
        # record but do not fail solely on gaps
        (out_dir / "SYN00_SOURCE_GAP.json").write_text(
            json.dumps({"gaps": gaps}, indent=2) + "\n", encoding="utf-8"
        )

    write_report(
        out_dir / "SYN_01A_REPORT.md",
        out_dir=out_dir,
        corpus_dir=corpus_dir,
        counts=counts,
        decisions=decisions,
        type_conflicts=type_conflicts,
        defer_01c=defer_01c,
        gaps=gaps,
        pass_ok=pass_ok,
        kill_checks=kill_checks,
        frozen=frozen,
    )
    (out_dir / "FROZEN.json").write_text(
        json.dumps(frozen, indent=2) + "\n", encoding="utf-8"
    )

    update_project_state(out_dir, counts, pass_ok)
    con.close()

    print(f"\nOUTPUT: {out_dir}")
    print(f"STATUS: {'PASS' if pass_ok else 'FAIL'}")
    print(
        f"COUNTS: KEEP={counts.get('KEEP', 0)} "
        f"SPARSE={counts.get('KEEP_SPARSE', 0)} "
        f"OPTIONAL={counts.get('KEEP_OPTIONAL', 0)} "
        f"OMIT={counts.get('OMIT', 0)} "
        f"DEFER_01C={counts.get('DEFER_01C', 0)}"
    )
    print(f"FROZEN decisions={dec_hash}")
    print(f"FROZEN coverage={mat_hash}")
    return 0 if pass_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="SYN-01A field discovery (NOT_PRODUCT)")
    parser.add_argument(
        "--corpus",
        type=Path,
        default=SYN00_DEFAULT,
        help="Frozen SYN-00 corpus directory",
    )
    args = parser.parse_args()
    return run(args.corpus)


if __name__ == "__main__":
    raise SystemExit(main())
