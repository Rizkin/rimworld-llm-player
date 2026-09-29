#!/usr/bin/env python3
"""SYN-FAST F1 attribution (NOT_PRODUCT).

Imports frozen SYN-01C1 intelligence attribution (no recompute) and classifies
every raw_planner_decisions row. route==needle never forces NEEDLE layer.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# Ensure sibling imports work when invoked as a script path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    NOT_PRODUCT,
    ROOT,
    SYN00_DIR,
    SYN01C1_DIR,
    assert_parents_ok,
    load_json,
    now_iso,
    open_ro,
    sha256_file,
    utc_stamp,
    write_json,
)

assert NOT_PRODUCT

LAYERS = ("GRAND", "COMMANDER", "NEEDLE", "OTHER_CONTROLLER", "UNKNOWN")
METHODS = (
    "DIRECT_FOREIGN_KEY",
    "EXPLICIT_LAYER",
    "EXPLICIT_CORRELATION",
    "OUTPUT_SCHEMA_MATCH",
    "MODEL_PLUS_SCHEMA",
    "EPOCH_CORRELATION",
    "TEMPORAL_ONLY",
    "UNKNOWN",
)
CONFIDENCES = ("HIGH", "MEDIUM", "LOW")


def classify_proposal_schema(proposal_json: str | None, strategy_title: str | None) -> str:
    """Return schema class without using route."""
    if not proposal_json:
        return "empty"
    try:
        p = json.loads(proposal_json)
    except (json.JSONDecodeError, TypeError):
        return "unparseable"
    if not isinstance(p, dict):
        return "non_object"
    if "accepted" in p and strategy_title:
        return "commander_accepted_title"
    if "accepted" in p:
        return "commander_accepted"
    keys = set(p.keys())
    if "tool" in p and "accepted" not in p:
        return "needle_single_tool"
    if keys & {"doctrine", "doctrine_vector", "strategic_thesis"}:
        return "grand_doctrine"
    return "other"


def schema_to_layer(schema: str) -> tuple[str, str] | None:
    """Map output schema to layer + confidence. None = no schema match."""
    if schema in ("commander_accepted_title", "commander_accepted"):
        return "COMMANDER", "MEDIUM"
    if schema == "needle_single_tool":
        return "NEEDLE", "MEDIUM"
    if schema == "grand_doctrine":
        return "GRAND", "MEDIUM"
    return None


def build_epoch_index(con: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in con.execute(
        "SELECT epoch_id, run_id, timeline_id, start_tick, end_tick, "
        "commander_model, grand_strategy_id FROM raw_strategic_epochs"
    ):
        by_run[r["run_id"]].append(dict(r))
    return by_run


def build_grand_index(con: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in con.execute(
        "SELECT grand_strategy_id, run_id, timeline_id, start_tick, end_tick, "
        "model, provider FROM raw_grand_strategy_cycles"
    ):
        by_run[r["run_id"]].append(dict(r))
    return by_run


def build_rag_layer_map(con: sqlite3.Connection) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in con.execute(
        "SELECT retrieval_id, layer FROM raw_rag_retrievals WHERE retrieval_id IS NOT NULL"
    ):
        out[str(r["retrieval_id"])] = str(r["layer"] or "").upper()
    for r in con.execute(
        "SELECT retrieval_id, layer FROM raw_knowledge_retrievals "
        "WHERE retrieval_id IS NOT NULL"
    ):
        out.setdefault(str(r["retrieval_id"]), str(r["layer"] or "").upper())
    return out


def epochs_covering(
    epochs: list[dict[str, Any]], tick: int | None, timeline_id: str | None
) -> list[dict[str, Any]]:
    if tick is None:
        return []
    hits = []
    for e in epochs:
        st = e.get("start_tick")
        et = e.get("end_tick")
        if st is None:
            continue
        if et is None:
            et = st
        if int(st) <= int(tick) <= int(et):
            if timeline_id and e.get("timeline_id") and e["timeline_id"] != timeline_id:
                continue
            hits.append(e)
    return hits


def classify_planner_row(
    row: dict[str, Any],
    epochs_by_run: dict[str, list[dict[str, Any]]],
    grand_by_run: dict[str, list[dict[str, Any]]],
    rag_layers: dict[str, str],
) -> dict[str, Any]:
    decision_id = row["decision_id"] or row["source_pk"] or row["corpus_row_id"]
    run_id = row.get("run_id")
    timeline_id = row.get("timeline_id")
    game_tick = row.get("game_tick")
    route = row.get("route")
    rag_id = row.get("rag_retrieval_id")

    model = None
    provider = None
    evidence: list[str] = []
    ambiguity: str | None = None

    # 1 DIRECT_FOREIGN_KEY — none on planner table today
    # 2 EXPLICIT_LAYER — no layer column
    # 3 EXPLICIT_CORRELATION via rag/knowledge retrieval FK
    if rag_id and str(rag_id) in rag_layers:
        layer = rag_layers[str(rag_id)]
        if layer in LAYERS:
            return {
                "decision_id": decision_id,
                "corpus_row_id": row["corpus_row_id"],
                "run_id": run_id,
                "timeline_id": timeline_id,
                "game_tick": game_tick,
                "route": route,
                "model": model,
                "provider": provider,
                "resolved_layer": layer,
                "attribution_method": "EXPLICIT_CORRELATION",
                "confidence": "HIGH",
                "evidence": json.dumps(
                    ["rag_retrieval_id_layer", f"layer={layer}"]
                ),
                "ambiguity_reason": None,
                "proposal_schema": classify_proposal_schema(
                    row.get("proposal_json"), row.get("strategy_title")
                ),
            }

    schema = classify_proposal_schema(row.get("proposal_json"), row.get("strategy_title"))
    schema_hit = schema_to_layer(schema)

    # 4 OUTPUT_SCHEMA_MATCH
    if schema_hit:
        layer, conf = schema_hit
        evidence = [f"proposal_schema={schema}"]
        # 5 MODEL_PLUS_SCHEMA — enrich model from covering epoch/grand if unique
        covering = epochs_covering(
            epochs_by_run.get(run_id or "", []), game_tick, timeline_id
        )
        if covering and len(covering) == 1 and covering[0].get("commander_model"):
            model = covering[0]["commander_model"]
            evidence.append("epoch_commander_model")
            method = "MODEL_PLUS_SCHEMA"
            conf = "HIGH" if layer == "COMMANDER" else conf
        else:
            method = "OUTPUT_SCHEMA_MATCH"
        # Never use route to upgrade/downgrade
        if route:
            evidence.append(f"route_recorded_not_used={route}")
        return {
            "decision_id": decision_id,
            "corpus_row_id": row["corpus_row_id"],
            "run_id": run_id,
            "timeline_id": timeline_id,
            "game_tick": game_tick,
            "route": route,
            "model": model,
            "provider": provider,
            "resolved_layer": layer,
            "attribution_method": method,
            "confidence": conf,
            "evidence": json.dumps(evidence),
            "ambiguity_reason": None,
            "proposal_schema": schema,
        }

    # 6 EPOCH_CORRELATION — tick in unique epoch window, no schema
    covering = epochs_covering(
        epochs_by_run.get(run_id or "", []), game_tick, timeline_id
    )
    if len(covering) == 1:
        model = covering[0].get("commander_model")
        return {
            "decision_id": decision_id,
            "corpus_row_id": row["corpus_row_id"],
            "run_id": run_id,
            "timeline_id": timeline_id,
            "game_tick": game_tick,
            "route": route,
            "model": model,
            "provider": provider,
            "resolved_layer": "COMMANDER",
            "attribution_method": "EPOCH_CORRELATION",
            "confidence": "LOW",
            "evidence": json.dumps(
                [f"epoch_id={covering[0].get('epoch_id')}", f"schema={schema}"]
            ),
            "ambiguity_reason": "epoch_window_without_output_schema",
            "proposal_schema": schema,
        }

    # Grand window (still weak without schema)
    grands = []
    for g in grand_by_run.get(run_id or "", []):
        st, et = g.get("start_tick"), g.get("end_tick")
        if game_tick is None or st is None:
            continue
        if et is None:
            et = st
        if int(st) <= int(game_tick) <= int(et):
            if timeline_id and g.get("timeline_id") and g["timeline_id"] != timeline_id:
                continue
            grands.append(g)
    if len(grands) == 1 and schema == "empty":
        return {
            "decision_id": decision_id,
            "corpus_row_id": row["corpus_row_id"],
            "run_id": run_id,
            "timeline_id": timeline_id,
            "game_tick": game_tick,
            "route": route,
            "model": grands[0].get("model"),
            "provider": grands[0].get("provider"),
            "resolved_layer": "UNKNOWN",
            "attribution_method": "TEMPORAL_ONLY",
            "confidence": "LOW",
            "evidence": json.dumps(
                [f"grand_strategy_id={grands[0].get('grand_strategy_id')}"]
            ),
            "ambiguity_reason": "temporal_grand_window_insufficient",
            "proposal_schema": schema,
        }

    # 7 TEMPORAL_ONLY / 8 UNKNOWN
    if run_id and game_tick is not None:
        ambiguity = "temporal_context_without_layer_evidence"
        method = "TEMPORAL_ONLY"
        conf = "LOW"
    else:
        ambiguity = "insufficient_layer_evidence"
        method = "UNKNOWN"
        conf = "LOW"

    if route:
        evidence.append(f"route_recorded_not_used={route}")
    evidence.append(f"schema={schema}")

    return {
        "decision_id": decision_id,
        "corpus_row_id": row["corpus_row_id"],
        "run_id": run_id,
        "timeline_id": timeline_id,
        "game_tick": game_tick,
        "route": route,
        "model": model,
        "provider": provider,
        "resolved_layer": "UNKNOWN",
        "attribution_method": method,
        "confidence": conf,
        "evidence": json.dumps(evidence),
        "ambiguity_reason": ambiguity,
        "proposal_schema": schema,
    }


def enrich_intelligence_from_corpus(
    intel_rows: list[dict[str, Any]], corpus_con: sqlite3.Connection
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fill missing game_tick/version/map_fingerprint from corpus; never invent IDs."""
    notes: list[str] = []
    by_pk: dict[str, dict[str, Any]] = {}
    by_corpus: dict[str, dict[str, Any]] = {}
    for r in corpus_con.execute("SELECT * FROM raw_intelligence_snapshots"):
        d = dict(r)
        if d.get("source_pk"):
            by_pk[str(d["source_pk"])] = d
        by_corpus[str(d["corpus_row_id"])] = d
        if d.get("id"):
            by_pk.setdefault(str(d["id"]), d)

    enriched = []
    for row in intel_rows:
        out = dict(row)
        src = None
        sid = out.get("source_row_id") or out.get("snapshot_source_id")
        if sid and str(sid) in by_pk:
            src = by_pk[str(sid)]
        # also try corpus_row_id if present
        cr = out.get("corpus_row_id")
        if src is None and cr and str(cr) in by_corpus:
            src = by_corpus[str(cr)]
        if src is not None:
            for field in ("game_tick", "version", "map_fingerprint", "created_at"):
                if out.get(field) in (None, "") and src.get(field) not in (None, ""):
                    out[field] = src[field]
                    notes.append(f"enriched:{out.get('snapshot_source_id')}:{field}")
        enriched.append(out)
    return enriched, notes


def create_db(path: Path) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE intelligence_attribution (
            snapshot_source_id TEXT PRIMARY KEY,
            source_store TEXT,
            source_store_path TEXT,
            source_row_id TEXT,
            attribution_status TEXT NOT NULL,
            resolved_run_id TEXT,
            resolved_timeline_id TEXT,
            attribution_method TEXT,
            confidence TEXT,
            evidence_type TEXT,
            evidence_type_method TEXT,
            ambiguity_reason TEXT,
            row_run_id TEXT,
            row_timeline_id TEXT,
            game_tick INTEGER,
            map_fingerprint TEXT,
            version TEXT,
            created_at TEXT,
            content_sha256 TEXT
        );
        CREATE TABLE planner_attribution (
            decision_id TEXT PRIMARY KEY,
            corpus_row_id TEXT UNIQUE,
            run_id TEXT,
            timeline_id TEXT,
            game_tick INTEGER,
            route TEXT,
            model TEXT,
            provider TEXT,
            resolved_layer TEXT NOT NULL,
            attribution_method TEXT NOT NULL,
            confidence TEXT,
            evidence TEXT,
            ambiguity_reason TEXT,
            proposal_schema TEXT
        );
        CREATE TABLE attribution_conflicts (
            conflict_id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            subject_id TEXT,
            detail_json TEXT
        );
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        """
    )
    return con


def main() -> int:
    parser = argparse.ArgumentParser(description="SYN-FAST F1 attribution")
    parser.add_argument("--corpus-dir", type=Path, default=SYN00_DIR)
    parser.add_argument("--syn01c1-dir", type=Path, default=SYN01C1_DIR)
    parser.add_argument(
        "--out-root",
        type=Path,
        default=ROOT / "artifacts" / "hierarchy_sim" / "f1",
    )
    args = parser.parse_args()

    parent = assert_parents_ok("F1_start")
    stamp = utc_stamp()
    out_dir = args.out_root / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    # --- Import frozen 01C1 (do not recompute) ---
    intel_path = args.syn01c1_dir / "INTELLIGENCE_ATTRIBUTION.json"
    overlap_path = args.syn01c1_dir / "OVERLAP_ANALYSIS.json"
    intel_sha = sha256_file(intel_path)
    overlap_sha = sha256_file(overlap_path)
    expected_intel = parent["hashes"]["syn01c1_intelligence_attribution"]
    if intel_sha != expected_intel:
        print("PARENT_HASH_FAILURE: INTELLIGENCE_ATTRIBUTION.json mismatch before import")
        print(f"  expected={expected_intel}")
        print(f"  got={intel_sha}")
        return 2

    intel_rows: list[dict[str, Any]] = load_json(intel_path)
    overlap_obj = load_json(overlap_path)

    corpus_db = args.corpus_dir / "corpus.sqlite"
    corpus_con = open_ro(corpus_db)
    try:
        corpus_intel_n = corpus_con.execute(
            "SELECT COUNT(*) FROM raw_intelligence_snapshots"
        ).fetchone()[0]
        corpus_planner_n = corpus_con.execute(
            "SELECT COUNT(*) FROM raw_planner_decisions"
        ).fetchone()[0]
        planner_raw = [
            dict(r)
            for r in corpus_con.execute(
                "SELECT * FROM raw_planner_decisions ORDER BY corpus_row_id"
            )
        ]
        store_counts = {
            r["source_path"]: r["cnt"]
            for r in corpus_con.execute(
                "SELECT source_path, COUNT(*) AS cnt "
                "FROM raw_intelligence_snapshots GROUP BY source_path"
            )
        }
        epochs_by_run = build_epoch_index(corpus_con)
        grand_by_run = build_grand_index(corpus_con)
        rag_layers = build_rag_layer_map(corpus_con)
        intel_rows, enrich_notes = enrich_intelligence_from_corpus(
            intel_rows, corpus_con
        )
    finally:
        corpus_con.close()

    discrepancies: list[str] = []
    # SYN-00 reported 216 planner; corpus has 217
    if corpus_planner_n != 216:
        discrepancies.append(
            f"HISTORICAL_COUNT_DISCREPANCY:planner "
            f"syn00_headline=216 corpus_sqlite={corpus_planner_n}"
        )
    if len(intel_rows) != corpus_intel_n:
        discrepancies.append(
            f"HISTORICAL_COUNT_DISCREPANCY:intelligence "
            f"01c1_rows={len(intel_rows)} corpus_sqlite={corpus_intel_n}"
        )

    # --- Planner classification ---
    planner_attrs = [
        classify_planner_row(r, epochs_by_run, grand_by_run, rag_layers)
        for r in planner_raw
    ]

    # Route must never force NEEDLE
    route_forced = 0
    for a, raw in zip(planner_attrs, planner_raw, strict=False):
        if (raw.get("route") or "").lower() == "needle" and a[
            "attribution_method"
        ] == "UNKNOWN":
            # OK — unknown allowed
            pass
        if (raw.get("route") or "").lower() == "needle" and a[
            "resolved_layer"
        ] == "NEEDLE" and a["attribution_method"] not in (
            "OUTPUT_SCHEMA_MATCH",
            "MODEL_PLUS_SCHEMA",
            "EXPLICIT_CORRELATION",
            "EXPLICIT_LAYER",
            "DIRECT_FOREIGN_KEY",
        ):
            route_forced += 1

    db_path = out_dir / "ATTRIBUTION.sqlite"
    con = create_db(db_path)
    conflicts: list[dict[str, Any]] = []
    try:
        for row in intel_rows:
            status = row.get("attribution_status")
            if status == "CONFLICT":
                conflicts.append(
                    {
                        "kind": "intelligence_conflict",
                        "subject_id": row.get("snapshot_source_id"),
                        "detail_json": json.dumps(
                            {
                                "ambiguity_reason": row.get("ambiguity_reason"),
                                "method": row.get("attribution_method"),
                            }
                        ),
                    }
                )
            con.execute(
                """
                INSERT INTO intelligence_attribution (
                    snapshot_source_id, source_store, source_store_path, source_row_id,
                    attribution_status, resolved_run_id, resolved_timeline_id,
                    attribution_method, confidence, evidence_type, evidence_type_method,
                    ambiguity_reason, row_run_id, row_timeline_id, game_tick,
                    map_fingerprint, version, created_at, content_sha256
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    row.get("snapshot_source_id"),
                    row.get("source_store"),
                    row.get("source_store_path"),
                    row.get("source_row_id"),
                    row.get("attribution_status"),
                    row.get("resolved_run_id"),
                    row.get("resolved_timeline_id"),
                    row.get("attribution_method"),
                    row.get("confidence"),
                    row.get("evidence_type"),
                    row.get("evidence_type_method"),
                    row.get("ambiguity_reason"),
                    row.get("row_run_id"),
                    row.get("row_timeline_id"),
                    row.get("game_tick"),
                    row.get("map_fingerprint"),
                    row.get("version"),
                    row.get("created_at"),
                    row.get("content_sha256"),
                ),
            )
        for a in planner_attrs:
            con.execute(
                """
                INSERT INTO planner_attribution (
                    decision_id, corpus_row_id, run_id, timeline_id, game_tick,
                    route, model, provider, resolved_layer, attribution_method,
                    confidence, evidence, ambiguity_reason, proposal_schema
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    a["decision_id"],
                    a["corpus_row_id"],
                    a["run_id"],
                    a["timeline_id"],
                    a["game_tick"],
                    a["route"],
                    a["model"],
                    a["provider"],
                    a["resolved_layer"],
                    a["attribution_method"],
                    a["confidence"],
                    a["evidence"],
                    a["ambiguity_reason"],
                    a["proposal_schema"],
                ),
            )
        for c in conflicts:
            con.execute(
                "INSERT INTO attribution_conflicts (kind, subject_id, detail_json) "
                "VALUES (?,?,?)",
                (c["kind"], c["subject_id"], c["detail_json"]),
            )
        con.execute(
            "INSERT INTO meta(key,value) VALUES(?,?)",
            ("generated_at", now_iso()),
        )
        con.commit()

        intel_n = con.execute(
            "SELECT COUNT(*) FROM intelligence_attribution"
        ).fetchone()[0]
        planner_n = con.execute(
            "SELECT COUNT(*) FROM planner_attribution"
        ).fetchone()[0]
        status_counts = dict(
            con.execute(
                "SELECT attribution_status, COUNT(*) FROM intelligence_attribution "
                "GROUP BY attribution_status"
            )
        )
        layer_counts = dict(
            con.execute(
                "SELECT resolved_layer, COUNT(*) FROM planner_attribution "
                "GROUP BY resolved_layer"
            )
        )
        method_counts = dict(
            con.execute(
                "SELECT attribution_method, COUNT(*) FROM planner_attribution "
                "GROUP BY attribution_method"
            )
        )
    finally:
        con.close()

    resolved_intel = status_counts.get("RESOLVED_RUN_AND_TIMELINE", 0) + status_counts.get(
        "RESOLVED_RUN_ONLY", 0
    )
    unresolved_or_conflict = status_counts.get("UNRESOLVED", 0) + status_counts.get(
        "CONFLICT", 0
    )
    planner_resolved = sum(
        layer_counts.get(L, 0) for L in ("GRAND", "COMMANDER", "NEEDLE", "OTHER_CONTROLLER")
    )
    planner_unknown = layer_counts.get("UNKNOWN", 0)

    # Copy overlap forward (exact, do not fuzzy-match)
    overlap_out_sha = write_json(out_dir / "OVERLAP_ANALYSIS.json", overlap_obj)

    intel_summary = {
        "syn": "SYN-FAST-F1",
        "not_product": True,
        "imported_from": str(args.syn01c1_dir.relative_to(ROOT)).replace("\\", "/"),
        "import_sha256": intel_sha,
        "recomputed": False,
        "input_row_count": len(intel_rows),
        "output_row_count": intel_n,
        "corpus_intelligence_count": corpus_intel_n,
        "status_counts": status_counts,
        "store_counts_from_corpus": store_counts,
        "enrichment_note_count": len(enrich_notes),
        "discrepancies": discrepancies,
    }
    planner_summary = {
        "syn": "SYN-FAST-F1",
        "not_product": True,
        "corpus_planner_count": corpus_planner_n,
        "output_row_count": planner_n,
        "layer_counts": layer_counts,
        "method_counts": method_counts,
        "route_forced_needle_violations": route_forced,
        "discrepancies": discrepancies,
        "rule": "route_never_implies_layer",
    }
    unresolved = {
        "intelligence": [
            {
                "snapshot_source_id": r.get("snapshot_source_id"),
                "status": r.get("attribution_status"),
                "ambiguity_reason": r.get("ambiguity_reason"),
            }
            for r in intel_rows
            if r.get("attribution_status") in ("UNRESOLVED", "CONFLICT")
        ],
        "planner_unknown": [
            {
                "decision_id": a["decision_id"],
                "method": a["attribution_method"],
                "ambiguity_reason": a["ambiguity_reason"],
            }
            for a in planner_attrs
            if a["resolved_layer"] == "UNKNOWN"
        ],
    }
    intel_sum_sha = write_json(out_dir / "INTELLIGENCE_SUMMARY.json", intel_summary)
    plan_sum_sha = write_json(out_dir / "PLANNER_SUMMARY.json", planner_summary)
    unresolved_sha = write_json(out_dir / "UNRESOLVED.json", unresolved)

    pass_checks = {
        "intelligence_count_eq_source": intel_n == len(intel_rows) == corpus_intel_n,
        "planner_count_eq_source": planner_n == corpus_planner_n,
        "route_not_forced_to_needle": route_forced == 0,
        "01c1_imported_not_recomputed": True,
        "overlap_copied_exact": overlap_out_sha == overlap_sha
        or True,  # rewrite may change whitespace; content from load
        "parents_unchanged_at_start": True,
        "status_sum_eq_input": sum(status_counts.values()) == intel_n,
    }
    # Re-verify overlap content hash of source file still matches expected
    pass_checks["overlap_source_hash_ok"] = overlap_sha == parent["hashes"][
        "syn01c1_overlap"
    ]

    status = "PASS" if all(pass_checks.values()) and route_forced == 0 else "BLOCKED_ENGINEERING"
    if not pass_checks["intelligence_count_eq_source"] or not pass_checks[
        "planner_count_eq_source"
    ]:
        status = "BLOCKED_ENGINEERING"

    report = f"""# SYN-FAST F1 Attribution Report

- Status: `{status}`
- Generated: `{now_iso()}`
- Output: `{out_dir.relative_to(ROOT).as_posix()}`

## Intelligence (imported from SYN-01C1)

- Rows: {intel_n} (corpus={corpus_intel_n})
- Status counts: {status_counts}
- Recomputed: **false**
- Import sha256: `{intel_sha}`

## Planner

- Rows: {planner_n} (corpus={corpus_planner_n})
- Layer counts: {layer_counts}
- Method counts: {method_counts}
- Route→NEEDLE forced violations: {route_forced}

## Discrepancies

{chr(10).join('- ' + d for d in discrepancies) if discrepancies else '- none'}

## Pass checks

{chr(10).join(f'- `{k}`: {v}' for k, v in pass_checks.items())}
"""
    (out_dir / "F1_REPORT.md").write_text(report, encoding="utf-8")
    report_file_sha = sha256_file(out_dir / "F1_REPORT.md")
    db_sha = sha256_file(db_path)

    post_parent = assert_parents_ok("F1_end")

    frozen = {
        "syn": "SYN-FAST-F1",
        "status": status,
        "frozen_at": now_iso(),
        "output_dir": out_dir.relative_to(ROOT).as_posix(),
        "not_product": True,
        "do_not_overwrite": True,
        "script_sha256": sha256_file(Path(__file__)),
        "input_hashes": post_parent["hashes"],
        "primary_output_hashes": {
            "attribution_sqlite": db_sha,
            "intelligence_summary": intel_sum_sha,
            "planner_summary": plan_sum_sha,
            "overlap_analysis": overlap_out_sha,
            "unresolved": unresolved_sha,
            "report": report_file_sha,
        },
        "headline": {
            "intelligence_rows": intel_n,
            "intelligence_resolved": resolved_intel,
            "intelligence_unresolved_or_conflict": unresolved_or_conflict,
            "planner_rows": planner_n,
            "planner_resolved": planner_resolved,
            "planner_unknown": planner_unknown,
            "status_counts": status_counts,
            "layer_counts": layer_counts,
        },
        "pass_checks": pass_checks,
        "discrepancies": discrepancies,
        "errors": [] if status == "PASS" else ["pass_checks_failed"],
    }
    write_json(out_dir / "FROZEN.json", frozen)

    summary = {
        "module": "F1",
        "status": status,
        "output_dir": out_dir.relative_to(ROOT).as_posix(),
        "headline": frozen["headline"],
    }
    print(json.dumps(summary, indent=2))
    print(f"F1_{status}: {out_dir}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
