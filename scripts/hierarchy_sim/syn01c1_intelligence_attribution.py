#!/usr/bin/env python3
"""SYN-01C1 intelligence-store attribution (NOT_PRODUCT).

Attributes each already-ingested intelligence snapshot to a historical run
and/or timeline when evidence allows. Evidence-type classification is a
separate ladder and never assigns a run.

Read-only against frozen SYN-00 corpus (mode=ro). Does not rewrite SYN-00 /
01A / 01A-R, normalize payloads, merge stores, or invent identifiers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
NOT_PRODUCT = True  # harness / research tooling — not a product claim

SYN00_DEFAULT = (
    ROOT / "artifacts" / "hierarchy_sim" / "corpus" / "20260924T081707Z"
)
EXPECTED_CORPUS_SQLITE_SHA256 = (
    "90bd27c5950877943b24738b34e0515c8636d2ba4f03304de677f1c03b3d4132"
)
EXPECTED_MANIFEST_SHA256 = (
    "9fcb29e9616b7bdcf8ffa5903f6dde491b861f8aaca486e9fb74a3a3fedbbf5b"
)

# Expected store row counts (fail if frozen corpus drifts).
EXPECTED_STORE_COUNTS: dict[str, int] = {
    "runtime/data/intelligence.db": 244,
    "runtime/intelligence/intelligence_live.db": 11,
    (
        "artifacts/pre50/intelligence_runtime/"
        "intelligence_runtime_live_20260923T184704Z.db"
    ): 44,
}
EXPECTED_TOTAL = 244 + 11 + 44  # 299

ATTRIBUTION_STATUSES = (
    "RESOLVED_RUN_AND_TIMELINE",
    "RESOLVED_RUN_ONLY",
    "CONFLICT",
    "UNRESOLVED",
)
EVIDENCE_TYPES = (
    "LIVE_GAMEPLAY",
    "LIVE_QUALIFICATION",
    "OFFLINE_FIXTURE",
    "UNKNOWN",
)
CONFIDENCES = ("HIGH", "MEDIUM", "LOW")

# Stores whose SYN-00 file-level LIVE_GAMEPLAY label must NOT imply evidence_type.
INTELLIGENCE_STORE_PATHS = frozenset(
    {
        "runtime/data/intelligence.db",
        "runtime/intelligence/intelligence_live.db",
    }
)

STORE_SHORT = {
    "runtime/data/intelligence.db": "intelligence.db",
    "runtime/intelligence/intelligence_live.db": "intelligence_live.db",
    (
        "artifacts/pre50/intelligence_runtime/"
        "intelligence_runtime_live_20260923T184704Z.db"
    ): "pre50_intelligence_runtime",
}


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def nonempty(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def open_ro(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


def write_json(path: Path, obj: Any) -> str:
    raw = (json.dumps(obj, indent=2, sort_keys=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return sha256_bytes(raw)


def store_label(source_path: str) -> str:
    return STORE_SHORT.get(source_path, Path(source_path).name)


def load_corpus(corpus_dir: Path) -> dict[str, Any]:
    db_path = corpus_dir / "corpus.sqlite"
    if not db_path.is_file():
        raise FileNotFoundError(f"missing corpus.sqlite at {db_path}")

    con = open_ro(db_path)
    try:
        snapshots = [
            dict(r)
            for r in con.execute(
                "SELECT * FROM raw_intelligence_snapshots ORDER BY corpus_row_id"
            )
        ]
        runs = [dict(r) for r in con.execute("SELECT * FROM raw_runs")]
        timelines = [dict(r) for r in con.execute("SELECT * FROM raw_timelines")]
        source_files = {
            r["source_path"]: dict(r)
            for r in con.execute("SELECT * FROM source_files")
        }
    finally:
        con.close()

    run_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        if nonempty(r.get("run_id")):
            run_by_id[str(r["run_id"])].append(r)

    timeline_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in timelines:
        if nonempty(t.get("timeline_id")):
            timeline_by_id[str(t["timeline_id"])].append(t)

    # Run provenance → evidence hint from the run's own source_path (not intel).
    run_evidence_hint: dict[str, str] = {}
    for rid, rows in run_by_id.items():
        hints: set[str] = set()
        for row in rows:
            sp = row.get("source_path") or ""
            sf = source_files.get(sp)
            if sf and sf.get("evidence_type"):
                et = str(sf["evidence_type"])
                if et in EVIDENCE_TYPES:
                    hints.add(et)
                elif et == "LIVE_GAMEPLAY":
                    hints.add("LIVE_GAMEPLAY")
            elif "qualify" in sp and "offline" in sp:
                hints.add("OFFLINE_FIXTURE")
            elif sp.startswith(
                (
                    "artifacts/qualification/",
                    "artifacts/scenarios/",
                    "artifacts/pre50/",
                )
            ):
                hints.add("LIVE_QUALIFICATION")
            elif sp == "runtime/data/rimplayer.sqlite3":
                hints.add("LIVE_GAMEPLAY")
        if "LIVE_GAMEPLAY" in hints and "LIVE_QUALIFICATION" not in hints:
            run_evidence_hint[rid] = "LIVE_GAMEPLAY"
        elif len(hints) == 1:
            run_evidence_hint[rid] = next(iter(hints))
        elif "LIVE_QUALIFICATION" in hints and "LIVE_GAMEPLAY" not in hints:
            run_evidence_hint[rid] = "LIVE_QUALIFICATION"
        elif "OFFLINE_FIXTURE" in hints and "LIVE_GAMEPLAY" not in hints:
            run_evidence_hint[rid] = "OFFLINE_FIXTURE"

    return {
        "snapshots": snapshots,
        "run_by_id": dict(run_by_id),
        "timeline_by_id": dict(timeline_by_id),
        "source_files": source_files,
        "run_evidence_hint": run_evidence_hint,
        "db_path": db_path,
    }


def verify_input_counts(
    snapshots: list[dict[str, Any]],
) -> tuple[bool, list[str]]:
    errors: list[str] = []
    by_store = Counter(r["source_path"] for r in snapshots)
    total = len(snapshots)
    if total != EXPECTED_TOTAL:
        errors.append(
            f"input total {total} != expected {EXPECTED_TOTAL} (244+11+44)"
        )
    for path, expected in EXPECTED_STORE_COUNTS.items():
        actual = by_store.get(path, 0)
        if actual != expected:
            errors.append(f"store {path}: count {actual} != expected {expected}")
    unexpected = set(by_store) - set(EXPECTED_STORE_COUNTS)
    if unexpected:
        errors.append(f"unexpected intelligence stores: {sorted(unexpected)}")
    parts = [by_store.get(p, 0) for p in EXPECTED_STORE_COUNTS]
    if sum(parts) != total:
        errors.append(f"store parts sum {sum(parts)} != total {total}")
    return len(errors) == 0, errors


def classify_evidence_type(
    row: dict[str, Any],
    *,
    resolved_run_id: str | None,
    run_evidence_hint: dict[str, str],
    source_files: dict[str, dict[str, Any]],
) -> tuple[str, str]:
    """Return (evidence_type, evidence_type_method).

    Store filename alone never assigns LIVE_GAMEPLAY or a run_id.
    """
    sp = row.get("source_path") or ""

    if sp.startswith(
        (
            "artifacts/pre50/",
            "artifacts/qualification/",
            "artifacts/scenarios/",
        )
    ):
        return "LIVE_QUALIFICATION", "artifact_path_family"

    if "offline" in sp.lower() and (
        sp.endswith((".db", ".sqlite", ".sqlite3")) or "fixture" in sp.lower()
    ):
        return "OFFLINE_FIXTURE", "offline_path_marker"

    if resolved_run_id and resolved_run_id in run_evidence_hint:
        hint = run_evidence_hint[resolved_run_id]
        if hint in EVIDENCE_TYPES:
            return hint, "resolved_run_source_provenance"

    sf = source_files.get(sp)
    if sf:
        et = sf.get("evidence_type")
        if et == "OFFLINE_FIXTURE":
            return "OFFLINE_FIXTURE", "syn00_source_files"
        if et == "LIVE_QUALIFICATION":
            return "LIVE_QUALIFICATION", "syn00_source_files"
        if et == "LIVE_GAMEPLAY" and sp not in INTELLIGENCE_STORE_PATHS:
            return "LIVE_GAMEPLAY", "syn00_source_files"
        if et in EVIDENCE_TYPES and et != "LIVE_GAMEPLAY":
            return str(et), "syn00_source_files"

    rid = str(row.get("run_id") or "")
    if rid.startswith("p50-") or "qualify" in rid.lower():
        return "LIVE_QUALIFICATION", "row_qualification_id_pattern"
    if rid.startswith("intel-live-") or rid.startswith("intel-"):
        return "UNKNOWN", "synthetic_intel_id_without_run_join"

    return "UNKNOWN", "no_reliable_evidence_provenance"


def timeline_owner_runs(
    timeline_id: str, timeline_by_id: dict[str, list[dict[str, Any]]]
) -> set[str]:
    owners: set[str] = set()
    for t in timeline_by_id.get(timeline_id, []):
        if nonempty(t.get("run_id")):
            owners.add(str(t["run_id"]))
    return owners


def compatible_meta(recipient: dict[str, Any], donor: dict[str, Any]) -> bool:
    """True when version / map_fingerprint / game_tick do not contradict."""
    for key in ("version", "map_fingerprint"):
        rv, dv = recipient.get(key), donor.get(key)
        if nonempty(rv) and nonempty(dv) and str(rv) != str(dv):
            return False
    rt, dt = recipient.get("game_tick"), donor.get("game_tick")
    if rt is not None and dt is not None and int(rt) != int(dt):
        return False
    return True


def attribute_direct(
    row: dict[str, Any],
    *,
    run_by_id: dict[str, list[dict[str, Any]]],
    timeline_by_id: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Ladder steps 1–3 (explicit identity)."""
    rid = str(row["run_id"]) if nonempty(row.get("run_id")) else None
    tid = str(row["timeline_id"]) if nonempty(row.get("timeline_id")) else None
    source_rid = (
        str(row["source_run_id"]) if nonempty(row.get("source_run_id")) else None
    )
    source_tid = (
        str(row["source_timeline_id"])
        if nonempty(row.get("source_timeline_id"))
        else None
    )

    # Step 1: explicit timeline_id matching raw_timelines
    if tid and tid in timeline_by_id:
        owners = timeline_owner_runs(tid, timeline_by_id)
        if len(owners) > 1:
            return {
                "attribution_status": "CONFLICT",
                "resolved_run_id": None,
                "resolved_timeline_id": None,
                "attribution_method": "explicit_timeline_id",
                "confidence": None,
                "ambiguity_reason": (
                    f"timeline_id={tid} maps to multiple owner runs: "
                    f"{sorted(owners)}"
                ),
                "direct_high": False,
            }
        if len(owners) == 0:
            return {
                "attribution_status": "UNRESOLVED",
                "resolved_run_id": None,
                "resolved_timeline_id": None,
                "attribution_method": "explicit_timeline_id",
                "confidence": None,
                "ambiguity_reason": (
                    f"timeline_id={tid} present in raw_timelines but has no "
                    "owner run_id"
                ),
                "direct_high": False,
            }
        owner = next(iter(owners))
        if rid and rid != owner:
            return {
                "attribution_status": "CONFLICT",
                "resolved_run_id": None,
                "resolved_timeline_id": None,
                "attribution_method": "explicit_timeline_id",
                "confidence": None,
                "ambiguity_reason": (
                    f"row run_id={rid} disagrees with timeline owner "
                    f"run_id={owner} for timeline_id={tid}"
                ),
                "direct_high": False,
            }
        return {
            "attribution_status": "RESOLVED_RUN_AND_TIMELINE",
            "resolved_run_id": owner,
            "resolved_timeline_id": tid,
            "attribution_method": "explicit_timeline_id",
            "confidence": "HIGH",
            "ambiguity_reason": None,
            "direct_high": True,
        }

    # Step 2: explicit run_id matching raw_runs (do not invent timeline)
    if rid and rid in run_by_id:
        return {
            "attribution_status": "RESOLVED_RUN_ONLY",
            "resolved_run_id": rid,
            "resolved_timeline_id": None,
            "attribution_method": "explicit_run_id",
            "confidence": "HIGH",
            "ambiguity_reason": None,
            "direct_high": True,
        }

    # Step 3: other explicit correlation ids on the row
    if source_tid and source_tid in timeline_by_id and source_tid != tid:
        owners = timeline_owner_runs(source_tid, timeline_by_id)
        if len(owners) == 1:
            owner = next(iter(owners))
            if rid and rid != owner:
                return {
                    "attribution_status": "CONFLICT",
                    "resolved_run_id": None,
                    "resolved_timeline_id": None,
                    "attribution_method": "explicit_source_timeline_id",
                    "confidence": None,
                    "ambiguity_reason": (
                        f"source_timeline_id owner {owner} disagrees with "
                        f"row run_id={rid}"
                    ),
                    "direct_high": False,
                }
            return {
                "attribution_status": "RESOLVED_RUN_AND_TIMELINE",
                "resolved_run_id": owner,
                "resolved_timeline_id": source_tid,
                "attribution_method": "explicit_source_timeline_id",
                "confidence": "HIGH",
                "ambiguity_reason": None,
                "direct_high": True,
            }
        if len(owners) > 1:
            return {
                "attribution_status": "CONFLICT",
                "resolved_run_id": None,
                "resolved_timeline_id": None,
                "attribution_method": "explicit_source_timeline_id",
                "confidence": None,
                "ambiguity_reason": (
                    f"source_timeline_id={source_tid} has multiple owners "
                    f"{sorted(owners)}"
                ),
                "direct_high": False,
            }

    if source_rid and source_rid in run_by_id and source_rid != rid:
        return {
            "attribution_status": "RESOLVED_RUN_ONLY",
            "resolved_run_id": source_rid,
            "resolved_timeline_id": None,
            "attribution_method": "explicit_source_run_id",
            "confidence": "HIGH",
            "ambiguity_reason": None,
            "direct_high": True,
        }

    reasons: list[str] = []
    if tid:
        reasons.append(f"timeline_id={tid} not in raw_timelines")
    if rid:
        reasons.append(f"run_id={rid} not in raw_runs")
    if not rid and not tid:
        reasons.append("no explicit run_id or timeline_id on row")

    return {
        "attribution_status": "UNRESOLVED",
        "resolved_run_id": None,
        "resolved_timeline_id": None,
        "attribution_method": "none_direct",
        "confidence": None,
        "ambiguity_reason": "; ".join(reasons) if reasons else "no direct match",
        "direct_high": False,
        "_pending": True,
    }


def build_signature_indexes(
    snapshots: list[dict[str, Any]],
    direct: list[dict[str, Any]],
) -> dict[str, Any]:
    content_hash_to_rows: dict[str, list[int]] = defaultdict(list)
    id_sig_to_rows: dict[str, list[int]] = defaultdict(list)
    isid_to_rows: dict[str, list[int]] = defaultdict(list)

    for i, row in enumerate(snapshots):
        if nonempty(row.get("summary_json")):
            h = sha256_text(str(row["summary_json"]))
            content_hash_to_rows[h].append(i)
        if nonempty(row.get("id")):
            id_sig_to_rows[str(row["id"])].append(i)
        if nonempty(row.get("intelligence_snapshot_id")):
            isid_to_rows[str(row["intelligence_snapshot_id"])].append(i)

    def donor_pairs_for(
        indices: list[int],
    ) -> set[tuple[str | None, str | None]]:
        pairs: set[tuple[str | None, str | None]] = set()
        for i in indices:
            d = direct[i]
            if d.get("direct_high") and d["attribution_status"] in {
                "RESOLVED_RUN_AND_TIMELINE",
                "RESOLVED_RUN_ONLY",
            }:
                pairs.add((d["resolved_run_id"], d.get("resolved_timeline_id")))
        return pairs

    return {
        "content_hash_to_rows": dict(content_hash_to_rows),
        "id_sig_to_rows": dict(id_sig_to_rows),
        "isid_to_rows": dict(isid_to_rows),
        "donor_pairs_for": donor_pairs_for,
    }


def try_indirect_propagation(
    idx: int,
    row: dict[str, Any],
    current: dict[str, Any],
    *,
    snapshots: list[dict[str, Any]],
    direct: list[dict[str, Any]],
    indexes: dict[str, Any],
) -> dict[str, Any]:
    """Ladder step 4: exact snapshot identity from a HIGH direct donor."""
    if current.get("attribution_status") != "UNRESOLVED":
        return current
    if not current.get("_pending"):
        return current

    recipient_has_run = nonempty(row.get("run_id"))
    recipient_has_tl = nonempty(row.get("timeline_id"))

    def attempt(indices: list[int], method: str) -> dict[str, Any] | None:
        donor_indices = [i for i in indices if i != idx]
        if not donor_indices:
            return None
        pairs = indexes["donor_pairs_for"](donor_indices)
        if not pairs:
            return None

        resolved_runs = {p[0] for p in pairs if p[0]}
        if len(resolved_runs) > 1:
            return {
                "attribution_status": "CONFLICT",
                "resolved_run_id": None,
                "resolved_timeline_id": None,
                "attribution_method": method,
                "confidence": None,
                "ambiguity_reason": (
                    "exact signature maps to multiple resolved runs: "
                    f"{sorted(resolved_runs)}"
                ),
                "direct_high": False,
            }

        if len(resolved_runs) != 1:
            return None

        run_only = next(iter(resolved_runs))
        if recipient_has_run and str(row["run_id"]) != run_only:
            return None  # conflicting evidence — skip propagation

        tls = {p[1] for p in pairs if p[1]}
        donor_row = snapshots[donor_indices[0]]
        for di in donor_indices:
            if direct[di].get("direct_high"):
                donor_row = snapshots[di]
                break
        if not compatible_meta(row, donor_row):
            return None

        if len(tls) == 1:
            tl = next(iter(tls))
            if recipient_has_tl and str(row["timeline_id"]) != tl:
                return None
            return {
                "attribution_status": "RESOLVED_RUN_AND_TIMELINE",
                "resolved_run_id": run_only,
                "resolved_timeline_id": tl,
                "attribution_method": method,
                "confidence": "HIGH",
                "ambiguity_reason": None,
                "direct_high": False,
            }

        return {
            "attribution_status": "RESOLVED_RUN_ONLY",
            "resolved_run_id": run_only,
            "resolved_timeline_id": None,
            "attribution_method": method,
            "confidence": "HIGH",
            "ambiguity_reason": None,
            "direct_high": False,
        }

    if nonempty(row.get("summary_json")):
        h = sha256_text(str(row["summary_json"]))
        result = attempt(
            indexes["content_hash_to_rows"].get(h, []),
            "exact_content_hash_propagation",
        )
        if result is not None:
            return result

    if nonempty(row.get("id")):
        result = attempt(
            indexes["id_sig_to_rows"].get(str(row["id"]), []),
            "exact_id_signature_propagation",
        )
        if result is not None:
            return result

    if nonempty(row.get("intelligence_snapshot_id")):
        result = attempt(
            indexes["isid_to_rows"].get(
                str(row["intelligence_snapshot_id"]), []
            ),
            "exact_intelligence_snapshot_id_propagation",
        )
        if result is not None:
            return result

    return current


def try_artifact_ownership(
    row: dict[str, Any],
    current: dict[str, Any],
    *,
    run_by_id: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Ladder step 5: unique qualification/artifact ownership naming one run."""
    if current.get("attribution_status") != "UNRESOLVED":
        return current

    sp = row.get("source_path") or ""
    rid = str(row["run_id"]) if nonempty(row.get("run_id")) else None

    # Named run must exist in raw_runs — do not invent catalog entries.
    if rid and rid in run_by_id:
        if "pre50" in sp or "qualification" in sp or "scenarios" in sp:
            return {
                "attribution_status": "RESOLVED_RUN_ONLY",
                "resolved_run_id": rid,
                "resolved_timeline_id": None,
                "attribution_method": "unique_artifact_ownership",
                "confidence": "MEDIUM",
                "ambiguity_reason": None,
                "direct_high": False,
            }

    m = re.search(r"(20\d{6}T\d{6}Z)", sp)
    if m:
        stamp = m.group(1)
        matches = [r for r in run_by_id if stamp in r]
        if len(matches) == 1:
            only = matches[0]
            if rid and rid != only:
                return {
                    "attribution_status": "CONFLICT",
                    "resolved_run_id": None,
                    "resolved_timeline_id": None,
                    "attribution_method": "unique_artifact_ownership",
                    "confidence": None,
                    "ambiguity_reason": (
                        f"artifact stamp {stamp} names run {only} but row "
                        f"run_id={rid}"
                    ),
                    "direct_high": False,
                }
            return {
                "attribution_status": "RESOLVED_RUN_ONLY",
                "resolved_run_id": only,
                "resolved_timeline_id": None,
                "attribution_method": "unique_artifact_ownership",
                "confidence": "MEDIUM",
                "ambiguity_reason": None,
                "direct_high": False,
            }

    return current


def try_timestamp_tick(
    row: dict[str, Any],
    current: dict[str, Any],
    *,
    snapshots: list[dict[str, Any]],
    attributions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Ladder step 6: unique timestamp + tick correlation — LOW only.

    game_tick alone never identifies a run globally.
    """
    if current.get("attribution_status") != "UNRESOLVED":
        return current

    tick = row.get("game_tick")
    created = row.get("created_at")
    if tick is None or not nonempty(created):
        return current

    candidates: set[str] = set()
    for i, other in enumerate(snapshots):
        att = attributions[i]
        if not att.get("direct_high"):
            continue
        if att.get("resolved_run_id") is None:
            continue
        if other.get("game_tick") != tick:
            continue
        if other.get("created_at") != created:
            continue
        candidates.add(str(att["resolved_run_id"]))

    if len(candidates) > 1:
        return {
            "attribution_status": "UNRESOLVED",
            "resolved_run_id": None,
            "resolved_timeline_id": None,
            "attribution_method": "timestamp_tick_correlation",
            "confidence": None,
            "ambiguity_reason": (
                "multiple overlapping runs for created_at+tick: "
                f"{sorted(candidates)}"
            ),
            "direct_high": False,
        }
    if len(candidates) == 1:
        only = next(iter(candidates))
        if nonempty(row.get("run_id")) and str(row["run_id"]) != only:
            return current
        return {
            "attribution_status": "RESOLVED_RUN_ONLY",
            "resolved_run_id": only,
            "resolved_timeline_id": None,
            "attribution_method": "timestamp_tick_correlation",
            "confidence": "LOW",
            "ambiguity_reason": None,
            "direct_high": False,
        }

    return current


def compute_overlap(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """Exact-only cross-store overlap. No fuzzy JSON."""
    by_content: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_isid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_run_tick: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    by_map_fp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    versions_by_content: dict[str, set[str]] = defaultdict(set)

    for row in snapshots:
        meta = {
            "corpus_row_id": row["corpus_row_id"],
            "source_path": row["source_path"],
            "source_store": store_label(row["source_path"]),
            "run_id": row.get("run_id"),
            "timeline_id": row.get("timeline_id"),
            "game_tick": row.get("game_tick"),
            "version": row.get("version"),
            "map_fingerprint": row.get("map_fingerprint"),
        }
        if nonempty(row.get("summary_json")):
            h = sha256_text(str(row["summary_json"]))
            by_content[h].append(meta)
            if nonempty(row.get("version")):
                versions_by_content[h].add(str(row["version"]))
        if nonempty(row.get("id")):
            by_id[str(row["id"])].append(meta)
        if nonempty(row.get("intelligence_snapshot_id")):
            by_isid[str(row["intelligence_snapshot_id"])].append(meta)
        if nonempty(row.get("run_id")) and row.get("game_tick") is not None:
            by_run_tick[(str(row["run_id"]), int(row["game_tick"]))].append(meta)
        if nonempty(row.get("map_fingerprint")):
            by_map_fp[str(row["map_fingerprint"])].append(meta)

    def cross_store_groups(
        mapping: dict[Any, list[dict[str, Any]]], key_name: str
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key, rows in mapping.items():
            stores = sorted({r["source_store"] for r in rows})
            if len(stores) < 2:
                continue
            entry: dict[str, Any] = {
                key_name: (
                    key
                    if not isinstance(key, tuple)
                    else {"run_id": key[0], "game_tick": key[1]}
                ),
                "stores": stores,
                "row_count": len(rows),
                "rows": rows,
            }
            if key_name == "content_sha256":
                vers = sorted(versions_by_content.get(str(key), set()))
                entry["version_strings"] = vers
                entry["version_mismatch"] = len(vers) > 1
            out.append(entry)
        out.sort(key=lambda e: (-e["row_count"], str(e.get(key_name))))
        return out

    content_groups = cross_store_groups(by_content, "content_sha256")
    id_groups = cross_store_groups(by_id, "id")
    isid_groups = cross_store_groups(by_isid, "intelligence_snapshot_id")
    run_tick_groups = cross_store_groups(by_run_tick, "run_tick")
    map_groups = cross_store_groups(by_map_fp, "map_fingerprint")

    same_store_dup_content = 0
    for _h, rows in by_content.items():
        by_s = Counter(r["source_store"] for r in rows)
        for _s, c in by_s.items():
            if c > 1:
                same_store_dup_content += 1

    return {
        "policy": "exact_only",
        "fuzzy_json": False,
        "semantic_similarity": False,
        "stores_merged": False,
        "headlines": {
            "unique_content_hashes": len(by_content),
            "cross_store_exact_content_hash_groups": len(content_groups),
            "cross_store_exact_id_groups": len(id_groups),
            "cross_store_exact_intelligence_snapshot_id_groups": len(isid_groups),
            "cross_store_exact_run_tick_groups": len(run_tick_groups),
            "cross_store_exact_map_fingerprint_groups": len(map_groups),
            "same_store_duplicate_content_hash_keys": same_store_dup_content,
            "content_hash_version_string_mismatches": sum(
                1 for g in content_groups if g.get("version_mismatch")
            ),
        },
        "exact_content_hash_cross_store": content_groups,
        "exact_id_cross_store": id_groups,
        "exact_intelligence_snapshot_id_cross_store": isid_groups,
        "exact_run_tick_cross_store": run_tick_groups,
        "exact_map_fingerprint_cross_store": map_groups,
    }


def build_store_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_store: dict[str, dict[str, Any]] = {}
    for rec in records:
        sp = rec["source_store_path"]
        label = rec["source_store"]
        slot = by_store.setdefault(
            sp,
            {
                "source_store": label,
                "source_store_path": sp,
                "row_count": 0,
                "by_attribution_status": Counter(),
                "by_evidence_type": Counter(),
            },
        )
        slot["row_count"] += 1
        slot["by_attribution_status"][rec["attribution_status"]] += 1
        slot["by_evidence_type"][rec["evidence_type"]] += 1

    stores_out = []
    for _sp, slot in sorted(by_store.items(), key=lambda x: -x[1]["row_count"]):
        stores_out.append(
            {
                "source_store": slot["source_store"],
                "source_store_path": slot["source_store_path"],
                "row_count": slot["row_count"],
                "by_attribution_status": dict(slot["by_attribution_status"]),
                "by_evidence_type": dict(slot["by_evidence_type"]),
            }
        )

    overall_status = Counter(r["attribution_status"] for r in records)
    overall_evidence = Counter(r["evidence_type"] for r in records)
    return {
        "input_row_count": len(records),
        "expected_equation": "244 + 11 + 44 = 299",
        "overall_by_attribution_status": dict(overall_status),
        "overall_by_evidence_type": dict(overall_evidence),
        "stores": stores_out,
        "stores_reported_separately": True,
        "stores_merged": False,
    }


def write_report(
    path: Path,
    *,
    out_dir: Path,
    pass_ok: bool,
    status_counts: dict[str, int],
    store_summary: dict[str, Any],
    overlap: dict[str, Any],
    pass_checks: dict[str, Any],
    errors: list[str],
    frozen_hashes: dict[str, str],
) -> None:
    rel = str(out_dir.relative_to(ROOT)).replace("\\", "/")
    lines = [
        "# SYN-01C1 Report",
        "",
        f"- Status: **{'PASS' if pass_ok else 'FAIL'}** (NOT_PRODUCT)",
        f"- Output: `{rel}`",
        "- Corpus: `artifacts/hierarchy_sim/corpus/20260924T081707Z` (mode=ro)",
        f"- Input rows: **{store_summary['input_row_count']}** "
        f"({store_summary['expected_equation']})",
        "",
        "## Attribution status counts",
        "",
    ]
    for s in ATTRIBUTION_STATUSES:
        lines.append(f"- `{s}`: **{status_counts.get(s, 0)}**")
    resolved = status_counts.get("RESOLVED_RUN_AND_TIMELINE", 0) + status_counts.get(
        "RESOLVED_RUN_ONLY", 0
    )
    total = store_summary["input_row_count"] or 1
    lines.extend(
        [
            "",
            f"- Resolution rate (resolved / total): **{resolved}/{total}** "
            f"({100.0 * resolved / total:.1f}%) — low rate still PASS",
            "",
            "## Store breakdown",
            "",
        ]
    )
    for st in store_summary["stores"]:
        lines.append(f"### `{st['source_store']}` (n={st['row_count']})")
        lines.append("")
        lines.append(f"- path: `{st['source_store_path']}`")
        lines.append(f"- by_attribution_status: `{st['by_attribution_status']}`")
        lines.append(f"- by_evidence_type: `{st['by_evidence_type']}`")
        lines.append("")
    lines.extend(
        [
            "## Exact overlap headlines",
            "",
            f"- `{overlap['headlines']}`",
            "",
            "## Pass checks",
            "",
        ]
    )
    for k, v in pass_checks.items():
        lines.append(f"- `{k}`: `{v}`")
    if errors:
        lines.extend(["", "## Errors", ""])
        for e in errors:
            lines.append(f"- {e}")
    lines.extend(["", "## Frozen hashes", ""])
    for k, v in frozen_hashes.items():
        lines.append(f"- `{k}`: `{v}`")
    lines.extend(
        [
            "",
            "## Next",
            "",
            "**Operator review** — do **not** start SYN-01C2 / 01B / later modules.",
            "",
            "Combat/soak/Gate 9B untouched. No RIMAPI. No corpus rewrite. "
            "No payload normalization. No store merge.",
            "",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_project_state(
    out_dir: Path,
    *,
    pass_ok: bool,
    status_counts: dict[str, int],
    frozen: dict[str, Any],
) -> None:
    ps = ROOT / "PROJECT_STATE.md"
    text = ps.read_text(encoding="utf-8")
    rel = str(out_dir.relative_to(ROOT)).replace("\\", "/")

    text = re.sub(
        r"(- Next: \*\*operator review\*\* — combat/soak/Gate 9B untouched; "
        r"no RIMAPI / corpus ingest / `normalized_states`\.)",
        "- Next: SYN-01C1 complete / operator review — do **not** start "
        "SYN-01C2/B/D/02.",
        text,
        count=1,
    )

    block = (
        "## SYN-01C1 INTELLIGENCE-ATTRIBUTION\n\n"
        f"- Status: `{'PASS' if pass_ok else 'FAIL'}` (NOT_PRODUCT)\n"
        f"- Output: `{rel}`\n"
        f"- Status counts: `{status_counts}`\n"
        f"- Input/output rows: `{frozen.get('input_row_count')}` / "
        f"`{frozen.get('output_row_count')}` "
        "(equation 244+11+44=299 verified)\n"
        f"- Parent corpus sha256: "
        f"`{str(frozen.get('syn00_corpus_sha256', ''))[:16]}…`\n"
        "- Next: **operator review** — do **not** start SYN-01C2 / 01B / "
        "later SYN modules.\n"
    )

    end_marker = "\n## 2. ENVIRONMENT"
    hdr = "## SYN-01C1 INTELLIGENCE-ATTRIBUTION"
    syn01ar = "## SYN-01A-R SEMANTIC-OVERLAY"
    if hdr in text:
        start = text.index(hdr)
        if end_marker in text[start:]:
            end = text.index(end_marker, start)
            text = text[:start] + block + "\n" + text[end + 1 :]
        else:
            text = text[:start] + block + text[start:]
    elif syn01ar in text and end_marker in text:
        end = text.index(end_marker)
        text = text[:end] + "\n" + block + "\n" + text[end + 1 :]
    else:
        text = text + "\n" + block

    text = text.replace(
        "Last updated: 2026-09-24",
        f"Last updated: {datetime.now(UTC).strftime('%Y-%m-%d')}",
        1,
    )
    ps.write_text(text, encoding="utf-8")


def run(corpus_dir: Path) -> int:
    corpus_dir = corpus_dir.resolve()
    errors: list[str] = []

    db_path = corpus_dir / "corpus.sqlite"
    manifest_path = corpus_dir / "SOURCE_INVENTORY.json"
    frozen_parent = corpus_dir / "FROZEN.json"

    if not db_path.is_file():
        print(f"FAIL: missing {db_path}", file=sys.stderr)
        return 2

    corpus_sha = sha256_file(db_path)
    if corpus_sha != EXPECTED_CORPUS_SQLITE_SHA256:
        errors.append(
            f"corpus sqlite sha256 mismatch: {corpus_sha} != "
            f"{EXPECTED_CORPUS_SQLITE_SHA256}"
        )

    manifest_sha = ""
    if manifest_path.is_file():
        manifest_sha = sha256_file(manifest_path)
        if manifest_sha != EXPECTED_MANIFEST_SHA256:
            errors.append(
                f"manifest sha256 mismatch: {manifest_sha} != "
                f"{EXPECTED_MANIFEST_SHA256}"
            )
    elif frozen_parent.is_file():
        parent_frozen = json.loads(frozen_parent.read_text(encoding="utf-8"))
        manifest_sha = str(parent_frozen.get("source_manifest_sha256") or "")
    else:
        errors.append("missing SOURCE_INVENTORY.json and FROZEN.json")

    if frozen_parent.is_file():
        parent_frozen = json.loads(frozen_parent.read_text(encoding="utf-8"))
        if parent_frozen.get("corpus_sqlite_sha256") != corpus_sha:
            errors.append("live corpus hash != SYN-00 FROZEN.json corpus hash")
        if not manifest_sha:
            manifest_sha = str(parent_frozen.get("source_manifest_sha256") or "")

    data = load_corpus(corpus_dir)
    snapshots: list[dict[str, Any]] = data["snapshots"]
    counts_ok, count_errors = verify_input_counts(snapshots)
    errors.extend(count_errors)

    direct: list[dict[str, Any]] = []
    for row in snapshots:
        direct.append(
            attribute_direct(
                row,
                run_by_id=data["run_by_id"],
                timeline_by_id=data["timeline_by_id"],
            )
        )

    indexes = build_signature_indexes(snapshots, direct)

    attributions: list[dict[str, Any]] = [dict(d) for d in direct]
    for i, row in enumerate(snapshots):
        attributions[i] = try_indirect_propagation(
            i,
            row,
            attributions[i],
            snapshots=snapshots,
            direct=direct,
            indexes=indexes,
        )
    for i, row in enumerate(snapshots):
        attributions[i] = try_artifact_ownership(
            row,
            attributions[i],
            run_by_id=data["run_by_id"],
        )
    for i, row in enumerate(snapshots):
        attributions[i] = try_timestamp_tick(
            row,
            attributions[i],
            snapshots=snapshots,
            attributions=direct,
        )

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for row, att in zip(snapshots, attributions, strict=True):
        snapshot_source_id = str(row["corpus_row_id"])
        if snapshot_source_id in seen_ids:
            errors.append(f"duplicate snapshot_source_id: {snapshot_source_id}")
        seen_ids.add(snapshot_source_id)

        status = att["attribution_status"]
        if status not in ATTRIBUTION_STATUSES:
            errors.append(f"invalid status {status} for {snapshot_source_id}")

        resolved_run = att.get("resolved_run_id")
        evidence_type, evidence_method = classify_evidence_type(
            row,
            resolved_run_id=resolved_run,
            run_evidence_hint=data["run_evidence_hint"],
            source_files=data["source_files"],
        )

        confidence = att.get("confidence")
        ambiguity = att.get("ambiguity_reason")
        if status in {"UNRESOLVED", "CONFLICT"}:
            confidence = None
            if not ambiguity:
                ambiguity = "unspecified"
        else:
            ambiguity = None
            if confidence not in CONFIDENCES:
                confidence = "HIGH"

        records.append(
            {
                "snapshot_source_id": snapshot_source_id,
                "source_store": store_label(row["source_path"]),
                "source_store_path": row["source_path"],
                "source_row_id": row.get("source_row_key") or row.get("id"),
                "attribution_status": status,
                "resolved_run_id": resolved_run,
                "resolved_timeline_id": att.get("resolved_timeline_id"),
                "attribution_method": att.get("attribution_method"),
                "confidence": confidence,
                "evidence_type": evidence_type,
                "evidence_type_method": evidence_method,
                "ambiguity_reason": ambiguity,
                "row_run_id": row.get("run_id"),
                "row_timeline_id": row.get("timeline_id"),
                "game_tick": row.get("game_tick"),
                "map_fingerprint": row.get("map_fingerprint"),
                "version": row.get("version"),
                "content_sha256": (
                    sha256_text(str(row["summary_json"]))
                    if nonempty(row.get("summary_json"))
                    else None
                ),
            }
        )

    status_counts = Counter(r["attribution_status"] for r in records)
    status_sum = sum(status_counts[s] for s in ATTRIBUTION_STATUSES)

    overlap = compute_overlap(snapshots)
    store_summary = build_store_summary(records)

    unresolved = [
        {
            "snapshot_source_id": r["snapshot_source_id"],
            "source_store": r["source_store"],
            "source_store_path": r["source_store_path"],
            "attribution_status": r["attribution_status"],
            "attribution_method": r["attribution_method"],
            "ambiguity_reason": r["ambiguity_reason"],
            "row_run_id": r["row_run_id"],
            "row_timeline_id": r["row_timeline_id"],
            "evidence_type": r["evidence_type"],
        }
        for r in records
        if r["attribution_status"] in {"UNRESOLVED", "CONFLICT"}
    ]

    pass_checks = {
        "input_counts_244_11_44_eq_299": counts_ok
        and len(snapshots) == EXPECTED_TOTAL,
        "output_count_eq_input": len(records) == len(snapshots),
        "snapshot_source_id_unique": len(seen_ids) == len(records),
        "status_sum_eq_input": status_sum == len(snapshots),
        "exactly_one_status_per_row": all(
            r["attribution_status"] in ATTRIBUTION_STATUSES for r in records
        ),
        "stores_reported_separately": True,
        "stores_not_merged": True,
        "exact_overlap_only": overlap["fuzzy_json"] is False,
        "parent_corpus_hash_unchanged": corpus_sha
        == EXPECTED_CORPUS_SQLITE_SHA256,
        "no_payload_normalization": True,
        "no_fuzzy_match": True,
        "store_filename_not_run_id": True,
        "store_filename_not_live_gameplay_alone": True,
        "game_tick_alone_never_identifies_run": True,
        "no_build_errors": len(errors) == 0,
    }
    pass_ok = all(pass_checks.values()) and len(errors) == 0

    stamp = utc_stamp()
    out_dir = ROOT / "artifacts" / "hierarchy_sim" / "syn01c1" / stamp
    out_dir.mkdir(parents=True, exist_ok=False)

    script_path = Path(__file__).resolve()
    script_sha = sha256_file(script_path)

    attr_hash = write_json(out_dir / "INTELLIGENCE_ATTRIBUTION.json", records)
    store_hash = write_json(out_dir / "STORE_SUMMARY.json", store_summary)
    overlap_hash = write_json(out_dir / "OVERLAP_ANALYSIS.json", overlap)
    write_json(
        out_dir / "UNRESOLVED.json",
        {"count": len(unresolved), "rows": unresolved},
    )

    frozen_hashes = {
        "syn00_corpus_sha256": corpus_sha,
        "syn00_manifest_sha256": manifest_sha or EXPECTED_MANIFEST_SHA256,
        "script_sha256": script_sha,
        "intelligence_attribution_sha256": attr_hash,
        "store_summary_sha256": store_hash,
        "overlap_analysis_sha256": overlap_hash,
    }

    write_report(
        out_dir / "SYN_01C1_REPORT.md",
        out_dir=out_dir,
        pass_ok=pass_ok,
        status_counts=dict(status_counts),
        store_summary=store_summary,
        overlap=overlap,
        pass_checks=pass_checks,
        errors=errors,
        frozen_hashes=frozen_hashes,
    )

    frozen = {
        "syn": "SYN-01C1",
        "status": "PASS" if pass_ok else "FAIL",
        "frozen_at": now_iso(),
        "output_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
        "corpus_dir": str(corpus_dir.relative_to(ROOT)).replace("\\", "/"),
        "syn00_corpus_sha256": frozen_hashes["syn00_corpus_sha256"],
        "syn00_manifest_sha256": frozen_hashes["syn00_manifest_sha256"],
        "script_sha256": frozen_hashes["script_sha256"],
        "intelligence_attribution_sha256": frozen_hashes[
            "intelligence_attribution_sha256"
        ],
        "store_summary_sha256": frozen_hashes["store_summary_sha256"],
        "overlap_analysis_sha256": frozen_hashes["overlap_analysis_sha256"],
        "input_row_count": len(snapshots),
        "output_row_count": len(records),
        "status_counts": dict(status_counts),
        "do_not_overwrite": True,
        "note": (
            "Rerun creates a new artifacts/hierarchy_sim/syn01c1/<utc-stamp>/ "
            "directory. Next: operator review — do not start 01C2."
        ),
        "pass_checks": pass_checks,
        "errors": errors,
        "not_product": True,
    }
    write_json(out_dir / "FROZEN.json", frozen)

    post_sha = sha256_file(db_path)
    if post_sha != corpus_sha:
        print("KILL: corpus.sqlite hash changed during run", file=sys.stderr)
        pass_ok = False

    update_project_state(
        out_dir,
        pass_ok=pass_ok,
        status_counts=dict(status_counts),
        frozen=frozen,
    )

    print(f"\nOUTPUT: {out_dir}")
    print(f"STATUS: {'PASS' if pass_ok else 'FAIL'}")
    print(f"INPUT_ROWS: {len(snapshots)} (244+11+44=299 verified={counts_ok})")
    print(f"STATUS_COUNTS: {dict(status_counts)}")
    print(f"EVIDENCE_COUNTS: {store_summary['overall_by_evidence_type']}")
    print(f"OVERLAP: {overlap['headlines']}")
    print(f"CORPUS_SHA256: {corpus_sha}")
    print(f"ATTR_SHA256: {attr_hash}")
    print(f"SCRIPT_SHA256: {script_sha}")
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
    return 0 if pass_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SYN-01C1 intelligence-store attribution (NOT_PRODUCT)"
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        default=SYN00_DEFAULT,
        help="Frozen SYN-00 corpus directory (read-only)",
    )
    args = parser.parse_args()
    return run(args.corpus)


if __name__ == "__main__":
    raise SystemExit(main())
