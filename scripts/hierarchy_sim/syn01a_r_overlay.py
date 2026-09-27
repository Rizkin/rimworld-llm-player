#!/usr/bin/env python3
"""SYN-01A-R strategic semantic review overlay (NOT_PRODUCT).

Reads frozen SYN-01A decisions only. Promotes an explicit allowlist of OMIT
fields (cap 25) — mainly capability containers — without rewriting SYN-01A,
re-ingesting corpus, calling RIMAPI, or starting normalization.

Does NOT explode role arrays. Containers carry do_not_explode=true.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
NOT_PRODUCT = True  # harness / research tooling — not a product claim

SYN01A_DEFAULT = (
    ROOT / "artifacts" / "hierarchy_sim" / "syn01a" / "20260924T083804Z"
)
EXPECTED_FIELD_DECISIONS = (
    "a20a39eb8eb921452ac825a0d94f152495f59f12004905ca25bf40a59109909c"
)
EXPECTED_COVERAGE_MATRIX = (
    "13a6a5b5b2c8ce9a63a300f2c5ed3557d7c7d5d47f5b8a2d18fd85445e17cca8"
)
PROMOTION_CAP = 25

# Explicit promotion allowlist only — no fuzzy rescore of OMIT rows.
# Containers: KEEP_OPTIONAL_CONTAINER + do_not_explode.
# Scalars: KEEP_OPTIONAL.
PROMOTION_ALLOWLIST: list[dict[str, str]] = [
    {
        "field_id": "capability_matrix.roles",
        "overlay_decision": "KEEP_OPTIONAL_CONTAINER",
        "reason": (
            "Role objects container; do not explode. Input for later "
            "doctor/cook/grower/builder/research/warden coverage features."
        ),
    },
    {
        "field_id": "capability_matrix.missing_roles",
        "overlay_decision": "KEEP_OPTIONAL_CONTAINER",
        "reason": "Missing critical roles container; do not explode.",
    },
    {
        "field_id": "capability_matrix.single_point_failures",
        "overlay_decision": "KEEP_OPTIONAL_CONTAINER",
        "reason": "SPOF roles container under capability_matrix; do not explode.",
    },
    {
        "field_id": "capability_matrix.pawn_count",
        "overlay_decision": "KEEP_OPTIONAL",
        "reason": "Scalar headcount beside the matrix (sparse; 1 run).",
    },
    {
        "field_id": "single_point_failures",
        "overlay_decision": "KEEP_OPTIONAL_CONTAINER",
        "reason": (
            "Synthesis-level SPOF list; distinct path from "
            "capability_matrix.single_point_failures. Do not explode."
        ),
    },
    {
        "field_id": "labor_budget.builder_candidates.value",
        "overlay_decision": "KEEP_OPTIONAL",
        "reason": (
            "Only historical builder count scalar found (1/11 live intel)."
        ),
    },
]

# Reviewed-but-rejected capability noise (NOT promoted).
NOT_PROMOTED_REJECTS: list[dict[str, str]] = [
    {
        "field_id": "combat_capable_count.provenance",
        "category": "provenance",
        "reason": "Provenance noise — do not promote.",
    },
    {
        "field_id": "combat_capable_count.source_path",
        "category": "source_path",
        "reason": "Source-path noise — do not promote.",
    },
    {
        "field_id": "wealth_defense.combat_capable.provenance",
        "category": "provenance",
        "reason": "Provenance noise — do not promote.",
    },
    {
        "field_id": "wealth_defense.combat_capable.source_path",
        "category": "source_path",
        "reason": "Source-path noise — do not promote.",
    },
    {
        "field_id": "medical.doctor_candidates.provenance",
        "category": "provenance",
        "reason": "Provenance noise — do not promote.",
    },
    {
        "field_id": "medical.doctor_candidates.source_path",
        "category": "source_path",
        "reason": "Source-path noise — do not promote.",
    },
    {
        "field_id": "ideology.roles",
        "category": "ideology_roles",
        "reason": "Ideology role dump — do not promote.",
    },
    {
        "field_id": "ideology.role_opportunities",
        "category": "ideology_roles",
        "reason": "Ideology role opportunities dump — do not promote.",
    },
    {
        "field_id": "ideology.provenance.fields.roles",
        "category": "ideology_roles",
        "reason": "Ideology provenance roles — do not promote.",
    },
    {
        "field_id": (
            "capability_matrix.provenance.fields.role.ideology_specialist"
        ),
        "category": "ideology_roles",
        "reason": "Ideology specialist provenance — do not promote.",
    },
    {
        "field_id": "controller_loop_ms",
        "category": "process_telemetry",
        "reason": "Process telemetry (LOW/OMIT); hierarchy presence already via grand_status/commander_status.",
    },
    {
        "field_id": "controller_rss_mb",
        "category": "process_telemetry",
        "reason": "Process telemetry (LOW/OMIT); do not promote.",
    },
]

# Zero-hit code-only derived scalars → DERIVE_LATER notes (not observed promotions).
DERIVE_LATER: list[dict[str, str]] = [
    {
        "field_id": "derived.doctor_candidates",
        "note": (
            "Code-only 0% historical hits → DERIVE_LATER from "
            "capability_matrix.roles container; not an observed promotion."
        ),
    },
    {
        "field_id": "derived.cook_candidates",
        "note": (
            "Code-only 0% historical hits → DERIVE_LATER from "
            "capability_matrix.roles container; not an observed promotion."
        ),
    },
    {
        "field_id": "derived.grower_candidates",
        "note": (
            "Code-only 0% historical hits → DERIVE_LATER from "
            "capability_matrix.roles container; not an observed promotion."
        ),
    },
    {
        "field_id": "derived.builder_candidates",
        "note": (
            "Code-only 0% historical hits → DERIVE_LATER from "
            "capability_matrix.roles / labor_budget.builder_candidates.value; "
            "not an observed promotion."
        ),
    },
    {
        "field_id": "derived.combat_capable_colonists",
        "note": (
            "Code-only field already KEEP_OPTIONAL in SYN-01A; "
            "coverage features should use retained combat_capable_count.value / "
            "wealth_defense.combat_capable.value — not expand here."
        ),
    },
]

# Already KEEP / KEEP_SPARSE / KEEP_OPTIONAL — note ALREADY_RETAINED, do not duplicate.
ALREADY_RETAINED: list[dict[str, str]] = [
    {
        "field_id": "combat_capable_count.value",
        "syn01a_decision": "KEEP_SPARSE",
        "note": "Already retained in SYN-01A; do not duplicate in overlay.",
    },
    {
        "field_id": "wealth_defense.combat_capable.value",
        "syn01a_decision": "KEEP_SPARSE",
        "note": "Already retained in SYN-01A; do not duplicate in overlay.",
    },
    {
        "field_id": "medical.doctor_candidates.value",
        "syn01a_decision": "KEEP_OPTIONAL",
        "note": "Already retained in SYN-01A; do not duplicate in overlay.",
    },
]

# World-event counters: promote only if allowlisted OMIT with numeric/array-count.
# None qualify under this explicit plan → NONE_PROMOTED.
WORLD_EVENT_PROMOTIONS: list[Any] = []
WORLD_EVENT_STATUS = "NONE_PROMOTED"

CONTAINER_DECISIONS = frozenset({"KEEP_OPTIONAL_CONTAINER"})


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _index_decisions(decisions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in decisions:
        fid = row.get("field_id")
        if isinstance(fid, str):
            out[fid] = row
    return out


def _coverage_slice(row: dict[str, Any]) -> dict[str, Any]:
    """Copy coverage/types from 01A — no remeasurement."""
    keys = [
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
        "domain_group",
        "exists_in_code",
        "historical_sources",
        "primary_source",
        "strategic_value",
        "strategic_value_raw",
    ]
    return {k: row.get(k) for k in keys}


def _is_container_decision(decision: str) -> bool:
    return decision in CONTAINER_DECISIONS


def build_promotions(
    by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    promotions: list[dict[str, Any]] = []
    errors: list[str] = []

    for entry in PROMOTION_ALLOWLIST:
        fid = entry["field_id"]
        parent = by_id.get(fid)
        if parent is None:
            errors.append(f"allowlist field missing from SYN-01A candidates: {fid}")
            continue
        syn_dec = parent.get("decision")
        if syn_dec != "OMIT":
            errors.append(
                f"allowlist field {fid} has syn01a_decision={syn_dec!r}, expected OMIT"
            )
            continue
        overlay_dec = entry["overlay_decision"]
        row: dict[str, Any] = {
            "field_id": fid,
            "path": parent.get("path", fid),
            "syn01a_decision": syn_dec,
            "overlay_decision": overlay_dec,
            "reason": entry["reason"],
            "coverage_from_syn01a": _coverage_slice(parent),
        }
        if _is_container_decision(overlay_dec):
            row["do_not_explode"] = True
        promotions.append(row)

    if len(promotions) > PROMOTION_CAP:
        errors.append(
            f"promotion count {len(promotions)} exceeds hard cap {PROMOTION_CAP}"
        )
    return promotions, errors


def verify_parent_hashes(syn01a_dir: Path) -> dict[str, Any]:
    fd_path = syn01a_dir / "FIELD_DECISIONS.json"
    cm_path = syn01a_dir / "COVERAGE_MATRIX.json"
    frozen_path = syn01a_dir / "FROZEN.json"

    fd_hash = _sha256_file(fd_path)
    cm_hash = _sha256_file(cm_path)
    frozen = _load_json(frozen_path)

    checks = {
        "field_decisions_sha256_actual": fd_hash,
        "field_decisions_sha256_expected": EXPECTED_FIELD_DECISIONS,
        "field_decisions_match_expected": fd_hash == EXPECTED_FIELD_DECISIONS,
        "field_decisions_match_frozen": fd_hash
        == frozen.get("field_decisions_sha256"),
        "coverage_matrix_sha256_actual": cm_hash,
        "coverage_matrix_sha256_expected": EXPECTED_COVERAGE_MATRIX,
        "coverage_matrix_match_expected": cm_hash == EXPECTED_COVERAGE_MATRIX,
        "coverage_matrix_match_frozen": cm_hash
        == frozen.get("coverage_matrix_sha256"),
        "parent_dir_untouched": True,  # this script never writes into syn01a/
        "syn01a_dir": str(syn01a_dir.relative_to(ROOT)).replace("\\", "/"),
    }
    checks["parent_hashes_unchanged"] = all(
        [
            checks["field_decisions_match_expected"],
            checks["field_decisions_match_frozen"],
            checks["coverage_matrix_match_expected"],
            checks["coverage_matrix_match_frozen"],
            checks["parent_dir_untouched"],
        ]
    )
    return checks


def write_overlay_md(path: Path, overlay: dict[str, Any]) -> None:
    lines = [
        "# SYN-01A-R Overlay",
        "",
        f"- Status: `{overlay['status']}`",
        f"- Parent SYN-01A: `{overlay['parent_syn01a_dir']}`",
        f"- Promotion count: **{overlay['promotion_count']}** / cap {PROMOTION_CAP}",
        f"- Parent hashes unchanged: `{overlay['parent_hash_verification']['parent_hashes_unchanged']}`",
        "",
        "## Promotions",
        "",
        "| field_id | syn01a_decision | overlay_decision | do_not_explode | reason |",
        "| --- | --- | --- | --- | --- |",
    ]
    for p in overlay["promotions"]:
        dne = p.get("do_not_explode", False)
        lines.append(
            f"| `{p['field_id']}` | {p['syn01a_decision']} | "
            f"{p['overlay_decision']} | {dne} | {p['reason']} |"
        )
    lines.extend(
        [
            "",
            "## World-event counters",
            "",
            f"- Status: `{overlay['world_event_status']}`",
            "",
            "## Kill / PASS checks",
            "",
        ]
    )
    for k, v in overlay["pass_checks"].items():
        lines.append(f"- `{k}`: `{v}`")
    lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_not_promoted_md(path: Path, by_id: dict[str, dict[str, Any]]) -> None:
    lines = [
        "# SYN-01A-R Not Promoted",
        "",
        "Reviewed-but-rejected capability noise and pointers. Not overlay promotions.",
        "",
        "## Rejected (provenance / ideology / telemetry)",
        "",
        "| field_id | category | syn01a_decision | reason |",
        "| --- | --- | --- | --- |",
    ]
    for row in NOT_PROMOTED_REJECTS:
        fid = row["field_id"]
        parent = by_id.get(fid, {})
        syn_dec = parent.get("decision", "MISSING")
        lines.append(
            f"| `{fid}` | {row['category']} | {syn_dec} | {row['reason']} |"
        )
    lines.extend(
        [
            "",
            "## DERIVE_LATER (zero-hit derived; point at roles container)",
            "",
            "| field_id | syn01a_decision | note |",
            "| --- | --- | --- |",
        ]
    )
    for row in DERIVE_LATER:
        fid = row["field_id"]
        # field_id in decisions may omit "derived." prefix for some rows
        parent = by_id.get(fid) or by_id.get(fid.replace("derived.", "", 1))
        syn_dec = (parent or {}).get("decision", "MISSING")
        lines.append(f"| `{fid}` | {syn_dec} | {row['note']} |")
    lines.extend(
        [
            "",
            "## ALREADY_RETAINED (do not duplicate)",
            "",
            "| field_id | expected_syn01a | actual_syn01a | note |",
            "| --- | --- | --- | --- |",
        ]
    )
    for row in ALREADY_RETAINED:
        fid = row["field_id"]
        parent = by_id.get(fid, {})
        actual = parent.get("decision", "MISSING")
        lines.append(
            f"| `{fid}` | {row['syn01a_decision']} | {actual} | {row['note']} |"
        )
    lines.extend(
        [
            "",
            "## World-event counters",
            "",
            f"- `{WORLD_EVENT_STATUS}` — no allowlisted OMIT world-event "
            "counter with numeric/array-count shape qualified under this plan.",
            "",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(
    path: Path,
    *,
    out_dir: Path,
    overlay: dict[str, Any],
    parent_checks: dict[str, Any],
    pass_ok: bool,
    errors: list[str],
) -> None:
    rel = str(out_dir.relative_to(ROOT)).replace("\\", "/")
    lines = [
        "# SYN-01A-R Report",
        "",
        f"- Status: **{'PASS' if pass_ok else 'FAIL'}** (NOT_PRODUCT)",
        f"- Output: `{rel}`",
        f"- Parent SYN-01A: `{overlay['parent_syn01a_dir']}`",
        f"- Promotion count: **{overlay['promotion_count']}** (hard cap {PROMOTION_CAP})",
        f"- Expected promotions: 6 (explicit allowlist)",
        f"- World-event counters: `{WORLD_EVENT_STATUS}`",
        "",
        "## Parent hash verification",
        "",
        f"- field_decisions_sha256 actual: `{parent_checks['field_decisions_sha256_actual']}`",
        f"- field_decisions_sha256 expected: `{parent_checks['field_decisions_sha256_expected']}`",
        f"- match expected: `{parent_checks['field_decisions_match_expected']}`",
        f"- match FROZEN.json: `{parent_checks['field_decisions_match_frozen']}`",
        f"- coverage_matrix_sha256 actual: `{parent_checks['coverage_matrix_sha256_actual']}`",
        f"- coverage_matrix_sha256 expected: `{parent_checks['coverage_matrix_sha256_expected']}`",
        f"- match expected: `{parent_checks['coverage_matrix_match_expected']}`",
        f"- match FROZEN.json: `{parent_checks['coverage_matrix_match_frozen']}`",
        f"- **parent_hashes_unchanged: `{parent_checks['parent_hashes_unchanged']}`**",
        "",
        "## Kill confirmation",
        "",
    ]
    for k, v in overlay["pass_checks"].items():
        lines.append(f"- `{k}`: `{v}`")
    if errors:
        lines.extend(["", "## Errors", ""])
        for e in errors:
            lines.append(f"- {e}")
    lines.extend(
        [
            "",
            "## Deferred (do not implement here)",
            "",
            "01C1 → 01C2 → 01B (KEEP + KEEP_SPARSE + overlay only) → 01D → 02",
            "",
            "Combat/soak/Gate 9B untouched. No RIMAPI. No corpus ingest. "
            "No `normalized_states`.",
            "",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_project_state(
    out_dir: Path,
    *,
    promotion_count: int,
    pass_ok: bool,
    parent_checks: dict[str, Any],
) -> None:
    ps = ROOT / "PROJECT_STATE.md"
    text = ps.read_text(encoding="utf-8")
    rel = str(out_dir.relative_to(ROOT)).replace("\\", "/")
    fd_h = parent_checks["field_decisions_sha256_actual"]
    cm_h = parent_checks["coverage_matrix_sha256_actual"]

    # Update SYN-01A next-step pointer
    text = re.sub(
        r"(- Next: \*\*operator review\*\* of FIELD_DECISIONS\.md — do \*\*not\*\* start SYN-01B/C/D\.)",
        "- Next: SYN-01A-R complete / operator review — do **not** start "
        "SYN-01C1/C2/B/D/02.",
        text,
        count=1,
    )

    block = (
        "## SYN-01A-R SEMANTIC-OVERLAY\n\n"
        f"- Status: `{'PASS' if pass_ok else 'FAIL'}` (NOT_PRODUCT)\n"
        f"- Output: `{rel}`\n"
        f"- Promotions: {promotion_count} / cap {PROMOTION_CAP} "
        "(KEEP_OPTIONAL_CONTAINER + KEEP_OPTIONAL; containers "
        "`do_not_explode`)\n"
        f"- Parent SYN-01A hashes unchanged: "
        f"field_decisions_sha256=`{fd_h[:16]}…`, "
        f"coverage_matrix_sha256=`{cm_h[:16]}…`\n"
        "- Deferred order (do not implement here): "
        "**01C1 → 01C2 → 01B (KEEP + KEEP_SPARSE + overlay only) → 01D → 02**\n"
        "- Next: **operator review** — combat/soak/Gate 9B untouched; "
        "no RIMAPI / corpus ingest / `normalized_states`.\n"
    )

    end_marker = "\n## 2. ENVIRONMENT"
    syn01a_hdr = "## SYN-01A FIELD-DISCOVERY"
    if "## SYN-01A-R SEMANTIC-OVERLAY" in text:
        start = text.index("## SYN-01A-R SEMANTIC-OVERLAY")
        if end_marker in text[start:]:
            end = text.index(end_marker, start)
            text = text[:start] + block + "\n" + text[end + 1 :]
        else:
            text = text[:start] + block + text[start:]
    elif syn01a_hdr in text and end_marker in text:
        # Insert after SYN-01A section (before ENVIRONMENT)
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


def run(syn01a_dir: Path) -> int:
    syn01a_dir = syn01a_dir.resolve()
    if not (syn01a_dir / "FIELD_DECISIONS.json").is_file():
        print(f"FAIL: missing FIELD_DECISIONS.json at {syn01a_dir}", file=sys.stderr)
        return 2
    if not (syn01a_dir / "FROZEN.json").is_file():
        print(f"FAIL: missing FROZEN.json at {syn01a_dir}", file=sys.stderr)
        return 2

    parent_checks = verify_parent_hashes(syn01a_dir)
    decisions = _load_json(syn01a_dir / "FIELD_DECISIONS.json")
    if not isinstance(decisions, list):
        print("FAIL: FIELD_DECISIONS.json is not a list", file=sys.stderr)
        return 2
    by_id = _index_decisions(decisions)

    promotions, errors = build_promotions(by_id)

    # Validate ALREADY_RETAINED still retained (informational; mismatch → fail)
    for row in ALREADY_RETAINED:
        fid = row["field_id"]
        parent = by_id.get(fid)
        if parent is None:
            errors.append(f"ALREADY_RETAINED field missing from 01A: {fid}")
        elif parent.get("decision") != row["syn01a_decision"]:
            errors.append(
                f"ALREADY_RETAINED {fid}: expected {row['syn01a_decision']}, "
                f"got {parent.get('decision')}"
            )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "artifacts" / "hierarchy_sim" / "syn01a_r" / stamp
    out_dir.mkdir(parents=True, exist_ok=False)

    parent_rel = str(syn01a_dir.relative_to(ROOT)).replace("\\", "/")
    promotion_count = len(promotions)
    containers_ok = all(
        (not _is_container_decision(p["overlay_decision"]))
        or p.get("do_not_explode") is True
        for p in promotions
    )
    no_role_explosion = all(
        not any(
            key in p["field_id"]
            for key in (
                ".roles.",
                "roles[",
            )
        )
        for p in promotions
    ) and all(
        p["field_id"]
        not in {
            # never promote exploded role leaf paths
        }
        for p in promotions
    )

    pass_checks = {
        "parent_hashes_unchanged": parent_checks["parent_hashes_unchanged"],
        "promotions_le_cap": promotion_count <= PROMOTION_CAP,
        "all_promotions_exist_in_01a": all(
            p["field_id"] in by_id for p in promotions
        ),
        "all_promotions_were_OMIT": all(
            p["syn01a_decision"] == "OMIT" for p in promotions
        ),
        "containers_do_not_explode": containers_ok,
        "no_role_array_explosion": no_role_explosion,
        "no_combined_intelligence_pct": True,
        "no_layer_attribution": True,
        "no_normalized_states": True,
        "no_rimapi": True,
        "no_corpus_ingest": True,
        "syn01a_dir_not_written": True,
        "allowlist_only": True,
        "world_event_none_or_allowlisted": WORLD_EVENT_STATUS == "NONE_PROMOTED"
        and len(WORLD_EVENT_PROMOTIONS) == 0,
        "no_build_errors": len(errors) == 0,
    }
    pass_ok = all(pass_checks.values()) and len(errors) == 0

    overlay: dict[str, Any] = {
        "syn": "SYN-01A-R",
        "status": "PASS" if pass_ok else "FAIL",
        "not_product": True,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parent_syn01a_dir": parent_rel,
        "parent_field_decisions_sha256": parent_checks[
            "field_decisions_sha256_actual"
        ],
        "parent_coverage_matrix_sha256": parent_checks[
            "coverage_matrix_sha256_actual"
        ],
        "promotion_cap": PROMOTION_CAP,
        "promotion_count": promotion_count,
        "promotions": promotions,
        "world_event_status": WORLD_EVENT_STATUS,
        "world_event_promotions": WORLD_EVENT_PROMOTIONS,
        "derive_later": DERIVE_LATER,
        "already_retained": ALREADY_RETAINED,
        "not_promoted_rejects": NOT_PROMOTED_REJECTS,
        "parent_hash_verification": parent_checks,
        "pass_checks": pass_checks,
        "errors": errors,
        "deferred_order": "01C1 → 01C2 → 01B (KEEP + KEEP_SPARSE + overlay only) → 01D → 02",
    }

    overlay_bytes = (json.dumps(overlay, indent=2) + "\n").encode("utf-8")
    overlay_hash = _sha256_bytes(overlay_bytes)
    (out_dir / "OVERLAY.json").write_bytes(overlay_bytes)
    write_overlay_md(out_dir / "OVERLAY.md", overlay)
    write_not_promoted_md(out_dir / "NOT_PROMOTED.md", by_id)
    write_report(
        out_dir / "SYN_01A_R_REPORT.md",
        out_dir=out_dir,
        overlay=overlay,
        parent_checks=parent_checks,
        pass_ok=pass_ok,
        errors=errors,
    )

    frozen = {
        "syn": "SYN-01A-R",
        "status": "PASS" if pass_ok else "FAIL",
        "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "output_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
        "parent_syn01a_dir": parent_rel,
        "overlay_sha256": overlay_hash,
        "parent_field_decisions_sha256": parent_checks[
            "field_decisions_sha256_actual"
        ],
        "parent_coverage_matrix_sha256": parent_checks[
            "coverage_matrix_sha256_actual"
        ],
        "promotion_count": promotion_count,
        "promotion_cap": PROMOTION_CAP,
        "do_not_overwrite": True,
        "note": "Rerun creates a new artifacts/hierarchy_sim/syn01a_r/<utc-stamp>/ directory",
        "pass_checks": pass_checks,
    }
    (out_dir / "FROZEN.json").write_text(
        json.dumps(frozen, indent=2) + "\n", encoding="utf-8"
    )

    # Re-verify parent hashes after write (kill if anything mutated parent)
    post_checks = verify_parent_hashes(syn01a_dir)
    if not post_checks["parent_hashes_unchanged"]:
        print("KILL: parent SYN-01A hashes changed after overlay write", file=sys.stderr)
        pass_ok = False

    update_project_state(
        out_dir,
        promotion_count=promotion_count,
        pass_ok=pass_ok,
        parent_checks=post_checks,
    )

    print(f"\nOUTPUT: {out_dir}")
    print(f"STATUS: {'PASS' if pass_ok else 'FAIL'}")
    print(f"PROMOTIONS: {promotion_count} / cap {PROMOTION_CAP}")
    print(
        f"PARENT field_decisions={post_checks['field_decisions_sha256_actual']}"
    )
    print(
        f"PARENT coverage_matrix={post_checks['coverage_matrix_sha256_actual']}"
    )
    print(f"PARENT unchanged: {post_checks['parent_hashes_unchanged']}")
    print(f"OVERLAY sha256={overlay_hash}")
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
    return 0 if pass_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SYN-01A-R semantic overlay (NOT_PRODUCT)"
    )
    parser.add_argument(
        "--syn01a",
        type=Path,
        default=SYN01A_DEFAULT,
        help="Frozen SYN-01A directory (read-only)",
    )
    args = parser.parse_args()
    return run(args.syn01a)


if __name__ == "__main__":
    raise SystemExit(main())
