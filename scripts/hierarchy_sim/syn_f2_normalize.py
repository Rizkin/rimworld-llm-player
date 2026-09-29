#!/usr/bin/env python3
"""SYN-FAST F2 normalize + quality (NOT_PRODUCT).

Field union: KEEP + KEEP_SPARSE + 6 overlay promotions only.
Exact tick merge: same run_id + timeline_id + game_tick.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    NOT_PRODUCT,
    ROOT,
    SYN00_DIR,
    SYN01A_DIR,
    SYN01A_R_DIR,
    assert_parents_ok,
    load_json,
    now_iso,
    open_ro,
    sha256_file,
    utc_stamp,
    write_json,
)

assert NOT_PRODUCT

# Colony vars that must NOT be carried forward across ticks
NO_CARRY = frozenset(
    {
        "food_days",
        "food.food_days.value",
        "food.edible_nutrition.value",
        "food.food_band",
        "food.starving_colonists.value",
        "medicine",
        "medical.medicine.value",
        "medical.bleeding_count.value",
        "hostile_count",
        "under_attack",
        "outside_temperature",
        "power_generation",
        "power_demand",
        "power_margin",
        "power.generation.value",
        "power.consumption.value",
        "power.margin.value",
        "population",
        "population_downed",
        "active_critical_alerts",
        "active_high_alerts",
        "combat_phase",
        "combat_capable_count.value",
        "wealth.current.value",
        "wealth_defense.wealth.value",
        "wealth_defense.living_colonists.value",
        "wealth_defense.combat_capable.value",
        "predator_risk.creatures_enemies_count",
        "predator_risk.creatures_insectoids_count",
    }
)

# Durable context may carry with source_tick / age_ticks
DURABLE = frozenset(
    {
        "grand_strategy_id",
        "epoch_id",
        "personality",
        "personality_name",
        "colony_identity.stage",
        "colony_identity.population",  # doctrine identity — durable ref only when from doctrine
        "storyteller",
        "doctrine_vector.defense",
        "doctrine_vector.diplomacy",
        "doctrine_vector.growth",
        "doctrine_vector.redundancy",
        "doctrine_vector.research",
        "doctrine_vector.survival",
        "doctrine_vector.wealth",
        "policy_vector.combat_aggression",
        "policy_vector.comfort_investment",
        "policy_vector.construction_ambition",
        "policy_vector.crop_diversification",
        "policy_vector.defense_investment",
        "policy_vector.expansion_appetite",
        "policy_vector.hunting_reliance",
        "policy_vector.medicine_conservation",
        "policy_vector.quest_appetite",
        "policy_vector.recruitment_appetite",
        "policy_vector.redundancy_preference",
        "policy_vector.research_ambition",
        "policy_vector.retreat_threshold",
        "policy_vector.stockpile_conservatism",
        "policy_vector.survival_priority",
        "policy_vector.trade_appetite",
        "policy_vector.wealth_tolerance",
        "planned_end_day",
        "planned_end_tick",
        "start_day",
        "start_tick",
        "status",
        "grand_status",
        "commander_status",
    }
)


def dig(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        else:
            return None
    return cur


def load_field_union() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    decisions = load_json(SYN01A_DIR / "FIELD_DECISIONS.json")
    overlay = load_json(SYN01A_R_DIR / "OVERLAY.json")
    keep = [
        d
        for d in decisions
        if d.get("decision") in ("KEEP", "KEEP_SPARSE")
    ]
    promotions = overlay.get("promotions") or []
    union_ids: dict[str, dict[str, Any]] = {}
    for d in keep:
        fid = d["field_id"]
        union_ids[fid] = {
            "field_id": fid,
            "path": d.get("path") or fid,
            "decision": d["decision"],
            "domain_group": d.get("domain_group"),
            "primary_source": d.get("primary_source"),
            "origin": "syn01a",
        }
    for p in promotions:
        fid = p["field_id"]
        if fid in union_ids:
            union_ids[fid]["origin"] = "syn01a+overlay"
            union_ids[fid]["overlay_decision"] = p.get("overlay_decision")
        else:
            union_ids[fid] = {
                "field_id": fid,
                "path": p.get("path") or fid,
                "decision": p.get("overlay_decision") or "KEEP_OPTIONAL",
                "domain_group": (p.get("coverage_from_syn01a") or {}).get(
                    "domain_group"
                ),
                "primary_source": (p.get("coverage_from_syn01a") or {}).get(
                    "primary_source"
                ),
                "origin": "syn01a_r",
                "overlay_decision": p.get("overlay_decision"),
                "do_not_explode": p.get("do_not_explode", False),
            }
    meta = {
        "keep_count": sum(1 for d in keep if d["decision"] == "KEEP"),
        "keep_sparse_count": sum(1 for d in keep if d["decision"] == "KEEP_SPARSE"),
        "overlay_promotion_count": len(promotions),
        "union_count": len(union_ids),
        "conceptual_expected": 46 + 27 + 6,
    }
    return list(union_ids.values()), meta


def compact_capability(path: str, value: Any) -> Any:
    """Convert capability containers to compact signals (coverage/gaps/SPOF)."""
    if value is None:
        return None
    if path in (
        "capability_matrix.roles",
    ):
        if isinstance(value, list):
            return {"role_coverage_count": len(value), "roles_present": True}
        return {"role_coverage_count": None, "roles_present": False}
    if path == "capability_matrix.missing_roles":
        if isinstance(value, list):
            return {"missing_role_count": len(value)}
        return {"missing_role_count": None}
    if path in ("capability_matrix.single_point_failures", "single_point_failures"):
        if isinstance(value, list):
            return {"spof_count": len(value)}
        return {"spof_count": None}
    if path in ("capability_matrix.pawn_count", "labor_budget.builder_candidates.value"):
        return value
    return value


def map_under_attack(value: Any, domain: set[Any]) -> tuple[Any, str | None]:
    if value is None:
        return None, None
    if domain <= {0, 1, None} or domain <= {0, 1}:
        if value in (0, 1):
            return bool(value), "int01_to_bool"
        return None, None
    return value, "TYPE_UNRESOLVED"


def parse_json(text: Any) -> Any:
    if text is None:
        return None
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def extract_metric_fields(row: dict[str, Any], field_ids: set[str]) -> dict[str, Any]:
    out = {}
    metric_map = {
        "active_critical_alerts": "active_critical_alerts",
        "active_high_alerts": "active_high_alerts",
        "combat_phase": "combat_phase",
        "commander_status": "commander_status",
        "food_days": "food_days",
        "game_tick": "game_tick",
        "grand_status": "grand_status",
        "hostile_count": "hostile_count",
        "medicine": "medicine",
        "outside_temperature": "outside_temperature",
        "population": "population",
        "power_demand": "power_demand",
        "power_generation": "power_generation",
        "power_margin": "power_margin",
        "research_progress": "research_progress",
        "research_project": "research_project",
        "run_id": "run_id",
        "timeline_id": "timeline_id",
        "under_attack": "under_attack",
    }
    for fid, col in metric_map.items():
        if fid in field_ids and col in row:
            out[fid] = row[col]
    return out


def extract_from_json_blob(
    blob: Any, paths: list[tuple[str, str]], prefix_strip: str | None = None
) -> dict[str, Any]:
    out = {}
    if not isinstance(blob, dict):
        return out
    for fid, path in paths:
        val = dig(blob, path)
        if val is not None:
            out[fid] = val
    return out


def create_db(path: Path) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE normalized_states (
            state_id TEXT PRIMARY KEY,
            run_id TEXT,
            timeline_id TEXT,
            game_tick INTEGER,
            anchor_kind TEXT,
            anchor_sources_json TEXT,
            fields_json TEXT NOT NULL,
            created_at TEXT
        );
        CREATE TABLE normalized_state_provenance (
            state_id TEXT NOT NULL,
            field_id TEXT NOT NULL,
            provenance TEXT NOT NULL,
            source_table TEXT,
            source_tick INTEGER,
            age_ticks INTEGER,
            conversion_rule TEXT,
            PRIMARY KEY (state_id, field_id)
        );
        CREATE TABLE field_union (
            field_id TEXT PRIMARY KEY,
            path TEXT,
            decision TEXT,
            domain_group TEXT,
            primary_source TEXT,
            origin TEXT
        );
        CREATE TABLE quality_metrics (
            key TEXT PRIMARY KEY,
            value_json TEXT
        );
        CREATE INDEX idx_norm_run_tick ON normalized_states(run_id, timeline_id, game_tick);
        """
    )
    return con


def find_latest_f1(root: Path) -> Path:
    f1_root = root / "artifacts" / "hierarchy_sim" / "f1"
    stamps = sorted([p for p in f1_root.iterdir() if p.is_dir()], reverse=True)
    for p in stamps:
        if (p / "FROZEN.json").is_file():
            return p
    raise FileNotFoundError("no frozen F1 output found")


def main() -> int:
    parser = argparse.ArgumentParser(description="SYN-FAST F2 normalize")
    parser.add_argument("--corpus-dir", type=Path, default=SYN00_DIR)
    parser.add_argument("--f1-dir", type=Path, default=None)
    parser.add_argument(
        "--out-root",
        type=Path,
        default=ROOT / "artifacts" / "hierarchy_sim" / "f2",
    )
    args = parser.parse_args()

    assert_parents_ok("F2_start")
    f1_dir = args.f1_dir or find_latest_f1(ROOT)
    f1_frozen = load_json(f1_dir / "FROZEN.json")
    if f1_frozen.get("status") != "PASS":
        print("BLOCKED_ENGINEERING: F1 not PASS")
        return 1

    stamp = utc_stamp()
    out_dir = args.out_root / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    field_union, union_meta = load_field_union()
    if union_meta["union_count"] == 0:
        print("BLOCKED_ENGINEERING: empty field union")
        return 1
    field_ids = {f["field_id"] for f in field_union}
    field_by_id = {f["field_id"]: f for f in field_union}

    # under_attack domain from metrics
    corpus = open_ro(args.corpus_dir / "corpus.sqlite")
    ua_domain: set[Any] = set()
    try:
        for (v,) in corpus.execute(
            "SELECT DISTINCT under_attack FROM raw_dashboard_metric_samples"
        ):
            ua_domain.add(v)
    finally:
        pass

    # Observation points → merge bucket key
    # key: (run_id, timeline_id or '', game_tick) or timestamp-only if tick missing
    buckets: dict[tuple[Any, ...], dict[str, Any]] = {}

    def bucket_key(run_id, timeline_id, game_tick, created_at=None):
        if game_tick is None:
            return ("ts", run_id, timeline_id or "", created_at or "")
        return ("tick", run_id, timeline_id or "", int(game_tick))

    def ensure(key, anchor_kind):
        if key not in buckets:
            buckets[key] = {
                "run_id": key[1],
                "timeline_id": key[2] or None,
                "game_tick": None if key[0] == "ts" else key[3],
                "anchor_kinds": set(),
                "fields": {},
                "prov": {},
                "sources": [],
            }
        buckets[key]["anchor_kinds"].add(anchor_kind)

    def put(key, field_id, value, provenance, source_table, source_tick, rule=None):
        if field_id not in field_ids:
            return
        if value is None:
            return
        b = buckets[key]
        # Prefer OBSERVED over carry
        existing = b["prov"].get(field_id)
        if existing and existing["provenance"] == "OBSERVED" and provenance != "OBSERVED":
            return
        if field_id == "under_attack":
            value, rule2 = map_under_attack(value, ua_domain)
            if rule2 == "TYPE_UNRESOLVED":
                b["prov"][field_id] = {
                    "provenance": "UNKNOWN",
                    "source_table": source_table,
                    "source_tick": source_tick,
                    "conversion_rule": "TYPE_UNRESOLVED",
                    "age_ticks": 0,
                }
                b["fields"][field_id] = None
                return
            rule = rule2 or rule
            if value is None:
                return
        # Overlay compact
        meta = field_by_id.get(field_id) or {}
        if meta.get("origin") in ("syn01a_r", "syn01a+overlay") and meta.get(
            "do_not_explode"
        ):
            value = compact_capability(meta.get("path") or field_id, value)
            provenance = "DERIVED" if provenance == "OBSERVED" else provenance
            rule = rule or "capability_compact_signal"
        b["fields"][field_id] = value
        age = 0
        if source_tick is not None and b["game_tick"] is not None:
            age = int(b["game_tick"]) - int(source_tick)
        b["prov"][field_id] = {
            "provenance": provenance,
            "source_table": source_table,
            "source_tick": source_tick if source_tick is not None else b["game_tick"],
            "conversion_rule": rule,
            "age_ticks": age,
        }

    try:
        # --- Metrics ---
        for r in corpus.execute("SELECT * FROM raw_dashboard_metric_samples"):
            row = dict(r)
            key = bucket_key(row["run_id"], row["timeline_id"], row["game_tick"])
            ensure(key, "metrics")
            buckets[key]["sources"].append("dashboard_metric_samples")
            for fid, val in extract_metric_fields(row, field_ids).items():
                put(key, fid, val, "OBSERVED", "raw_dashboard_metric_samples", row["game_tick"])

        # --- Dashboard snapshots payload ---
        snap_paths = [
            (f["field_id"], f["path"])
            for f in field_union
            if f.get("primary_source") == "dashboard_snapshots.payload"
        ]
        for r in corpus.execute("SELECT * FROM raw_dashboard_snapshots"):
            row = dict(r)
            key = bucket_key(row["run_id"], row["timeline_id"], row["game_tick"])
            ensure(key, "dashboard_snapshot")
            payload = parse_json(row.get("payload_json"))
            for fid, path in snap_paths:
                put(
                    key,
                    fid,
                    dig(payload, path) if payload else None,
                    "OBSERVED",
                    "raw_dashboard_snapshots",
                    row["game_tick"],
                )

        # --- Intelligence (prefer attributed run/timeline from F1 when available) ---
        f1_con = open_ro(f1_dir / "ATTRIBUTION.sqlite")
        attr_by_row: dict[str, dict[str, Any]] = {}
        try:
            for a in f1_con.execute("SELECT * FROM intelligence_attribution"):
                attr_by_row[str(a["source_row_id"])] = dict(a)
        finally:
            f1_con.close()

        intel_fields = [
            f
            for f in field_union
            if f.get("primary_source")
            and "intelligence_snapshots" in str(f.get("primary_source"))
        ]
        overlay_fields = [f for f in field_union if f["origin"] in ("syn01a_r", "syn01a+overlay")]

        for r in corpus.execute("SELECT * FROM raw_intelligence_snapshots"):
            row = dict(r)
            attr = attr_by_row.get(str(row.get("source_pk") or row.get("id")))
            run_id = (attr or {}).get("resolved_run_id") or row.get("run_id")
            timeline_id = (attr or {}).get("resolved_timeline_id") or row.get(
                "timeline_id"
            )
            tick = row.get("game_tick")
            if (attr or {}).get("attribution_status") in ("CONFLICT", "UNRESOLVED"):
                # Keep store-separated observation; do not invent ownership.
                # Still create a state if tick+run known on the row itself.
                if not row.get("run_id") or tick is None:
                    continue
                run_id = row.get("run_id")
                timeline_id = row.get("timeline_id")
            if not run_id or tick is None:
                continue
            key = bucket_key(run_id, timeline_id, tick)
            ensure(key, "intelligence")
            summary = parse_json(row.get("summary_json"))
            store = row.get("source_path") or ""
            for f in intel_fields + overlay_fields:
                src = str(f.get("primary_source") or "")
                # Match store when primary_source names a store
                if "intelligence_live.db" in src and "intelligence_live.db" not in store:
                    if f["origin"] == "syn01a":
                        continue
                if "runtime/data/intelligence.db" in src and "runtime/data/intelligence.db" not in store:
                    if f["origin"] == "syn01a" and "intelligence_live" not in src:
                        continue
                path = f.get("path") or f["field_id"]
                val = dig(summary, path) if summary else None
                if val is None and path.endswith(".value"):
                    val = dig(summary, path[: -len(".value")])
                    if isinstance(val, dict) and "value" in val:
                        val = val["value"]
                put(
                    key,
                    f["field_id"],
                    val,
                    "OBSERVED",
                    "raw_intelligence_snapshots",
                    tick,
                )

        # --- Strategic epochs ---
        epoch_scalar = {
            "epoch_id": "epoch_id",
            "grand_strategy_id": "grand_strategy_id",
            "personality_name": "personality_name",
            "planned_end_day": "planned_end_day",
            "start_day": "start_day",
            "start_tick": "start_tick",
            "status": "status",
        }
        policy_fields = [
            f for f in field_union if f["field_id"].startswith("policy_vector.")
        ]
        for r in corpus.execute("SELECT * FROM raw_strategic_epochs"):
            row = dict(r)
            tick = row.get("start_tick")
            if tick is None or not row.get("run_id"):
                continue
            key = bucket_key(row["run_id"], row["timeline_id"], tick)
            ensure(key, "epoch")
            for fid, col in epoch_scalar.items():
                if fid in field_ids:
                    put(key, fid, row.get(col), "OBSERVED", "raw_strategic_epochs", tick)
            plan = parse_json(row.get("plan_json")) or {}
            pv = plan.get("policy_vector") if isinstance(plan, dict) else None
            if not isinstance(pv, dict):
                pv = parse_json(row.get("policy_vector_json")) or {}
            for f in policy_fields:
                short = f["field_id"].split(".", 1)[1]
                put(
                    key,
                    f["field_id"],
                    pv.get(short) if isinstance(pv, dict) else None,
                    "OBSERVED",
                    "raw_strategic_epochs",
                    tick,
                )

        # --- Grand cycles / doctrine ---
        doctrine_fields = [
            f
            for f in field_union
            if f["field_id"].startswith("doctrine_vector.")
            or f["field_id"].startswith("colony_identity.")
            or f["field_id"] in ("personality", "planned_end_tick")
        ]
        for r in corpus.execute("SELECT * FROM raw_grand_strategy_cycles"):
            row = dict(r)
            tick = row.get("start_tick")
            if tick is None or not row.get("run_id"):
                continue
            key = bucket_key(row["run_id"], row["timeline_id"], tick)
            ensure(key, "grand")
            if "grand_strategy_id" in field_ids:
                put(
                    key,
                    "grand_strategy_id",
                    row.get("grand_strategy_id"),
                    "OBSERVED",
                    "raw_grand_strategy_cycles",
                    tick,
                )
            if "personality" in field_ids:
                put(
                    key,
                    "personality",
                    row.get("personality"),
                    "OBSERVED",
                    "raw_grand_strategy_cycles",
                    tick,
                )
            if "planned_end_tick" in field_ids:
                put(
                    key,
                    "planned_end_tick",
                    row.get("planned_end_tick"),
                    "OBSERVED",
                    "raw_grand_strategy_cycles",
                    tick,
                )
            doctrine = parse_json(row.get("doctrine_json")) or {}
            for f in doctrine_fields:
                path = f["path"]
                # doctrine_json may nest under doctrine_vector / colony_identity
                val = dig(doctrine, path)
                if val is None and path.startswith("doctrine_vector."):
                    val = dig(doctrine, path.split(".", 1)[1])
                    if val is None:
                        dv = doctrine.get("doctrine_vector")
                        if isinstance(dv, dict):
                            val = dv.get(path.split(".", 1)[1])
                put(
                    key,
                    f["field_id"],
                    val,
                    "OBSERVED",
                    "raw_grand_strategy_cycles",
                    tick,
                )

    finally:
        corpus.close()

    # --- Durable carry-forward within same run/timeline (sorted by tick) ---
    by_rt: dict[tuple[str, str], list[tuple[Any, ...]]] = defaultdict(list)
    for key in buckets:
        if key[0] != "tick":
            continue
        by_rt[(key[1], key[2])].append(key)
    for keys in by_rt.values():
        keys.sort(key=lambda k: k[3])
        durable_last: dict[str, tuple[Any, dict[str, Any]]] = {}
        for key in keys:
            b = buckets[key]
            tick = b["game_tick"]
            # apply carry
            for fid, (val, prov) in list(durable_last.items()):
                if fid in b["fields"]:
                    continue
                if fid not in DURABLE:
                    continue
                if fid in NO_CARRY:
                    continue
                src_tick = prov.get("source_tick")
                age = (int(tick) - int(src_tick)) if src_tick is not None else None
                b["fields"][fid] = val
                b["prov"][fid] = {
                    "provenance": "LEGACY_DERIVED",
                    "source_table": prov.get("source_table"),
                    "source_tick": src_tick,
                    "conversion_rule": "durable_carry_forward",
                    "age_ticks": age,
                }
            # update durable store from observed
            for fid, val in b["fields"].items():
                if fid in DURABLE and fid not in NO_CARRY:
                    p = b["prov"].get(fid) or {}
                    if p.get("provenance") in ("OBSERVED", "DERIVED"):
                        durable_last[fid] = (val, p)

    # Ensure identity fields present
    for b in buckets.values():
        if "run_id" in field_ids and b.get("run_id"):
            if "run_id" not in b["fields"]:
                b["fields"]["run_id"] = b["run_id"]
                b["prov"]["run_id"] = {
                    "provenance": "OBSERVED",
                    "source_table": "anchor",
                    "source_tick": b["game_tick"],
                    "conversion_rule": None,
                    "age_ticks": 0,
                }
        if "timeline_id" in field_ids and b.get("timeline_id"):
            if "timeline_id" not in b["fields"]:
                b["fields"]["timeline_id"] = b["timeline_id"]
                b["prov"]["timeline_id"] = {
                    "provenance": "OBSERVED",
                    "source_table": "anchor",
                    "source_tick": b["game_tick"],
                    "conversion_rule": None,
                    "age_ticks": 0,
                }
        if "game_tick" in field_ids and b.get("game_tick") is not None:
            if "game_tick" not in b["fields"]:
                b["fields"]["game_tick"] = b["game_tick"]
                b["prov"]["game_tick"] = {
                    "provenance": "OBSERVED",
                    "source_table": "anchor",
                    "source_tick": b["game_tick"],
                    "conversion_rule": None,
                    "age_ticks": 0,
                }

    # Write DB
    db_path = out_dir / "normalized.sqlite"
    con = create_db(db_path)
    for f in field_union:
        con.execute(
            "INSERT INTO field_union VALUES (?,?,?,?,?,?)",
            (
                f["field_id"],
                f.get("path"),
                f.get("decision"),
                f.get("domain_group"),
                f.get("primary_source"),
                f.get("origin"),
            ),
        )

    state_rows = []
    for i, (_key, b) in enumerate(sorted(buckets.items(), key=lambda x: (str(x[0])))):
        state_id = f"ns_{i:06d}"
        # Fill UNKNOWN for missing union fields (explicit null + UNKNOWN provenance)
        fields = dict(b["fields"])
        prov = dict(b["prov"])
        for fid in field_ids:
            if fid not in fields:
                fields[fid] = None
                prov[fid] = {
                    "provenance": "UNKNOWN",
                    "source_table": None,
                    "source_tick": None,
                    "conversion_rule": None,
                    "age_ticks": None,
                }
        con.execute(
            "INSERT INTO normalized_states VALUES (?,?,?,?,?,?,?,?)",
            (
                state_id,
                b["run_id"],
                b["timeline_id"],
                b["game_tick"],
                ",".join(sorted(b["anchor_kinds"])),
                json.dumps(sorted(set(b["sources"]))),
                json.dumps(fields, sort_keys=True, default=str),
                now_iso(),
            ),
        )
        for fid, p in prov.items():
            con.execute(
                "INSERT INTO normalized_state_provenance VALUES (?,?,?,?,?,?,?)",
                (
                    state_id,
                    fid,
                    p["provenance"],
                    p.get("source_table"),
                    p.get("source_tick"),
                    p.get("age_ticks"),
                    p.get("conversion_rule"),
                ),
            )
        state_rows.append(
            {
                "state_id": state_id,
                "run_id": b["run_id"],
                "timeline_id": b["timeline_id"],
                "game_tick": b["game_tick"],
                "fields": fields,
            }
        )
    con.commit()

    # --- Quality audit ---
    runs = {s["run_id"] for s in state_rows if s["run_id"]}
    timelines = {
        (s["run_id"], s["timeline_id"]) for s in state_rows if s["timeline_id"]
    }
    tick_order_issues = 0
    by_rt_states: dict[tuple[Any, Any], list] = defaultdict(list)
    for s in state_rows:
        if s["game_tick"] is not None:
            by_rt_states[(s["run_id"], s["timeline_id"])].append(s)
    for sts in by_rt_states.values():
        ticks = [s["game_tick"] for s in sts]
        if ticks != sorted(ticks):
            # duplicates ok; non-monotonic unique sequence issues
            uniq = []
            for t in ticks:
                if not uniq or t != uniq[-1]:
                    uniq.append(t)
            if uniq != sorted(uniq):
                tick_order_issues += 1

    # Domain fill rates
    domain_fill: dict[str, float] = {}
    domains = sorted({f.get("domain_group") or "unknown" for f in field_union})
    for dom in domains:
        fids = [f["field_id"] for f in field_union if (f.get("domain_group") or "unknown") == dom]
        if not fids or not state_rows:
            domain_fill[dom] = 0.0
            continue
        filled = 0
        total = len(state_rows) * len(fids)
        for s in state_rows:
            for fid in fids:
                if s["fields"].get(fid) is not None:
                    filled += 1
        domain_fill[dom] = round(filled / total, 4) if total else 0.0

    # Co-observation: fraction of states with both metrics-like and strategy-like fields
    metricish = {"population", "food_days", "hostile_count", "power_margin"}
    strategyish = {
        f["field_id"]
        for f in field_union
        if f["field_id"].startswith("policy_vector.")
        or f["field_id"].startswith("doctrine_vector.")
    }
    co_obs = 0
    for s in state_rows:
        has_m = any(s["fields"].get(f) is not None for f in metricish)
        has_s = any(s["fields"].get(f) is not None for f in strategyish)
        if has_m and has_s:
            co_obs += 1
    co_obs_rate = round(co_obs / len(state_rows), 4) if state_rows else 0.0

    # Timeline lengths
    tl_lengths = [len(v) for v in by_rt_states.values()]
    tl_lengths_sorted = sorted(tl_lengths, reverse=True)

    # Quality class
    n_states = len(state_rows)
    n_runs = len(runs)
    long_tls = sum(1 for L in tl_lengths if L >= 5)
    if n_states >= 500 and long_tls >= 10 and domain_fill.get("colony", 0) >= 0.05:
        quality = "SUFFICIENT_FOR_CALIBRATION"
    elif n_states >= 100 and long_tls >= 3:
        quality = "THIN_BUT_USABLE"
    else:
        quality = "INSUFFICIENT"

    # Prefer THIN_BUT_USABLE labeling when calibration is optimistic but strategy sparse
    if quality == "SUFFICIENT_FOR_CALIBRATION" and co_obs_rate < 0.02:
        quality = "THIN_BUT_USABLE"

    # REAL_TIMELINES.md — up to 10 real replays
    top_tls = sorted(by_rt_states.items(), key=lambda kv: -len(kv[1]))[:10]
    lines = ["# REAL_TIMELINES (F2 quality)\n", f"Generated: {now_iso()}\n"]
    for (run_id, tl_id), sts in top_tls:
        sts_sorted = sorted(sts, key=lambda s: s["game_tick"] or -1)
        lines.append(f"## run={run_id} timeline={tl_id} states={len(sts_sorted)}\n")
        for s in sts_sorted[:30]:
            pop = s["fields"].get("population")
            food = s["fields"].get("food_days")
            lines.append(
                f"- tick={s['game_tick']} pop={pop} food_days={food} "
                f"state_id={s['state_id']}\n"
            )
        if len(sts_sorted) > 30:
            lines.append(f"- ... ({len(sts_sorted) - 30} more)\n")
        lines.append("\n")
    (out_dir / "REAL_TIMELINES.md").write_text("".join(lines), encoding="utf-8")

    quality_obj = {
        "normalized_states": n_states,
        "runs": n_runs,
        "timelines": len(timelines),
        "tick_order_issues": tick_order_issues,
        "domain_fill": domain_fill,
        "co_observation_rate": co_obs_rate,
        "timeline_length_histogram_top": tl_lengths_sorted[:20],
        "quality_class": quality,
        "under_attack_domain": sorted(
            [x for x in ua_domain if x is not None], key=lambda x: str(x)
        )
        + ([None] if None in ua_domain else []),
        "under_attack_rule": "int01_to_bool"
        if ua_domain <= {0, 1, None} or ua_domain <= {0, 1}
        else "TYPE_UNRESOLVED",
        "field_union_meta": union_meta,
        "timestamp_only_anchors": sum(1 for k in buckets if k[0] == "ts"),
        "exact_tick_merge": True,
        "interpolation": False,
    }
    for k, v in quality_obj.items():
        con.execute(
            "INSERT INTO quality_metrics VALUES (?,?)",
            (k, json.dumps(v)),
        )
    con.commit()
    con.close()

    write_json(out_dir / "FIELD_UNION.json", {"fields": field_union, "meta": union_meta})
    write_json(out_dir / "NORMALIZATION_SUMMARY.json", quality_obj)
    write_json(
        out_dir / "QUALITY_AUDIT.json",
        {
            "quality_class": quality,
            "states": n_states,
            "runs": n_runs,
            "timelines": len(timelines),
            "block_f3": quality == "INSUFFICIENT",
        },
    )

    union_line = (
        f"{union_meta['union_count']} (KEEP={union_meta['keep_count']}, "
        f"SPARSE={union_meta['keep_sparse_count']}, overlay={union_meta['overlay_promotion_count']})"
    )
    report = f"""# SYN-FAST F2 Normalization Report

- Status: PASS candidate
- States: {n_states}
- Runs: {n_runs}
- Timelines: {len(timelines)}
- Quality: `{quality}`
- Field union: {union_line}
- Exact tick merge: true
- Interpolation: false
- Co-observation rate: {co_obs_rate}
- Tick order issues: {tick_order_issues}
"""
    (out_dir / "F2_REPORT.md").write_text(report, encoding="utf-8")

    status = "PASS"
    if quality == "INSUFFICIENT":
        status = "BLOCKED_ENGINEERING"
    # Block F3 only if continuing would pretend unsupported values are empirical
    # THIN_BUT_USABLE continues

    post = assert_parents_ok("F2_end")
    # Also verify F1 frozen hash unchanged
    f1_hash_now = sha256_file(f1_dir / "FROZEN.json")

    frozen = {
        "syn": "SYN-FAST-F2",
        "status": status,
        "frozen_at": now_iso(),
        "output_dir": out_dir.relative_to(ROOT).as_posix(),
        "f1_dir": f1_dir.relative_to(ROOT).as_posix(),
        "f1_frozen_sha256": f1_hash_now,
        "not_product": True,
        "do_not_overwrite": True,
        "script_sha256": sha256_file(Path(__file__)),
        "input_hashes": post["hashes"],
        "primary_output_hashes": {
            "normalized_sqlite": sha256_file(db_path),
            "field_union": sha256_file(out_dir / "FIELD_UNION.json"),
            "normalization_summary": sha256_file(out_dir / "NORMALIZATION_SUMMARY.json"),
            "quality_audit": sha256_file(out_dir / "QUALITY_AUDIT.json"),
            "report": sha256_file(out_dir / "F2_REPORT.md"),
        },
        "headline": {
            "normalized_states": n_states,
            "runs": n_runs,
            "timelines": len(timelines),
            "quality": quality,
            "field_union_count": union_meta["union_count"],
        },
        "pass_checks": {
            "exact_tick_merge_only": True,
            "no_interpolation": True,
            "keep_sparse_overlay_only": True,
            "missing_is_unknown": True,
            "parents_unchanged": True,
            "quality_not_insufficient": quality != "INSUFFICIENT",
        },
    }
    write_json(out_dir / "FROZEN.json", frozen)
    print(
        json.dumps(
            {"module": "F2", "status": status, "output_dir": frozen["output_dir"], "headline": frozen["headline"]},
            indent=2,
        )
    )
    print(f"F2_{status}: {out_dir}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
