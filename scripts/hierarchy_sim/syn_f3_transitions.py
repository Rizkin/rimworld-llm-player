#!/usr/bin/env python3
"""SYN-FAST F3 transitions + event library (NOT_PRODUCT).

Meaningful adjacent-state transitions only. Event families max 50, no minimum.
Local KB budget: max 10 targeted questions for LOW/NO-support domains.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    NOT_PRODUCT,
    ROOT,
    assert_parents_ok,
    load_json,
    now_iso,
    open_ro,
    sha256_file,
    utc_stamp,
    write_json,
)

assert NOT_PRODUCT

KB_ROOT = ROOT / "research" / "rimworld_kb"
MAX_EVENT_FAMILIES = 50
MAX_KB_QUESTIONS = 10

# Fields used for deterministic delta detection
DELTA_FIELDS = [
    "population",
    "food_days",
    "hostile_count",
    "under_attack",
    "outside_temperature",
    "power_generation",
    "power_demand",
    "power_margin",
    "medicine",
    "research_progress",
    "research_project",
    "active_critical_alerts",
    "active_high_alerts",
    "combat_phase",
    "grand_status",
    "commander_status",
    "wealth.current.value",
    "medical.bleeding_count.value",
    "food.starving_colonists.value",
    "capability_matrix.pawn_count",
]


def find_latest(module: str) -> Path:
    root = ROOT / "artifacts" / "hierarchy_sim" / module
    for p in sorted([x for x in root.iterdir() if x.is_dir()], reverse=True):
        if (p / "FROZEN.json").is_file():
            return p
    raise FileNotFoundError(f"no frozen {module}")


def load_states(f2_dir: Path) -> list[dict[str, Any]]:
    con = open_ro(f2_dir / "normalized.sqlite")
    try:
        rows = []
        for r in con.execute(
            "SELECT state_id, run_id, timeline_id, game_tick, fields_json "
            "FROM normalized_states ORDER BY run_id, timeline_id, game_tick"
        ):
            fields = json.loads(r["fields_json"])
            rows.append(
                {
                    "state_id": r["state_id"],
                    "run_id": r["run_id"],
                    "timeline_id": r["timeline_id"],
                    "game_tick": r["game_tick"],
                    "fields": fields,
                }
            )
        return rows
    finally:
        con.close()


def num(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return float(int(v))
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def detect_deltas(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    deltas = []
    fa, fb = a["fields"], b["fields"]
    for fid in DELTA_FIELDS:
        va, vb = fa.get(fid), fb.get(fid)
        if va is None and vb is None:
            continue
        if va == vb:
            continue
        na, nb = num(va), num(vb)
        kind = "change"
        if na is not None and nb is not None:
            if nb > na:
                kind = "increase"
            elif nb < na:
                kind = "decrease"
            else:
                continue
        deltas.append(
            {
                "field_id": fid,
                "from": va,
                "to": vb,
                "kind": kind,
                "delta": (nb - na) if na is not None and nb is not None else None,
            }
        )
    return deltas


def classify_family(deltas: list[dict[str, Any]], a: dict, b: dict) -> list[str]:
    """Return earned event family ids from deltas (deterministic)."""
    families: list[str] = []
    by = {d["field_id"]: d for d in deltas}

    def has(fid: str) -> bool:
        return fid in by

    if has("food_days") or has("food.starving_colonists.value"):
        d = by.get("food_days") or by.get("food.starving_colonists.value")
        if d and d["kind"] == "decrease":
            families.append("food_pressure_rise")
        elif d and d["kind"] == "increase":
            families.append("food_pressure_ease")
    if has("population"):
        d = by["population"]
        if d["kind"] == "increase":
            families.append("population_gain")
        elif d["kind"] == "decrease":
            families.append("population_loss")
    if has("hostile_count") or has("under_attack"):
        d = by.get("hostile_count") or by.get("under_attack")
        if d:
            if d["kind"] == "increase" or (d["to"] is True or d["to"] == 1):
                families.append("threat_onset")
            elif d["kind"] == "decrease" or (d["to"] is False or d["to"] == 0):
                families.append("threat_clear")
    if has("power_margin") or has("power_generation") or has("power_demand"):
        d = by.get("power_margin") or by.get("power_generation")
        if d and d["kind"] == "decrease":
            families.append("power_stress")
        elif d and d["kind"] == "increase":
            families.append("power_recovery")
    if has("outside_temperature"):
        families.append("temperature_shift")
    if has("medicine") or has("medical.bleeding_count.value"):
        d = by.get("medical.bleeding_count.value") or by.get("medicine")
        if d and d["kind"] == "increase" and d["field_id"] == "medical.bleeding_count.value":
            families.append("medical_worsen")
        elif d:
            families.append("medical_change")
    if has("research_progress") or has("research_project"):
        families.append("research_progress_change")
    if has("active_critical_alerts") or has("active_high_alerts"):
        d = by.get("active_critical_alerts") or by.get("active_high_alerts")
        if d and d["kind"] == "increase":
            families.append("alert_escalation")
        elif d and d["kind"] == "decrease":
            families.append("alert_deescalation")
    if has("combat_phase"):
        families.append("combat_phase_change")
    if has("grand_status") or has("commander_status"):
        families.append("controller_status_change")
    if has("capability_matrix.pawn_count"):
        families.append("capability_headcount_change")
    if has("wealth.current.value"):
        families.append("wealth_change")

    # Controller event: epoch/grand ref change
    for fid in ("epoch_id", "grand_strategy_id", "personality_name"):
        fa_val = a["fields"].get(fid)
        fb_val = b["fields"].get(fid)
        if fa_val is not None and fb_val is not None and fa_val != fb_val:
            families.append("strategy_context_change")
            break

    if not families and deltas:
        families.append("generic_state_delta")
    return families


def check_invariants(a: dict, b: dict) -> list[str]:
    issues = []
    ta, tb = a.get("game_tick"), b.get("game_tick")
    if ta is not None and tb is not None and tb < ta:
        issues.append("non_monotonic_tick")
    for fid in ("population", "food_days", "medicine", "hostile_count"):
        for s, label in ((a, "from"), (b, "to")):
            v = num(s["fields"].get(fid))
            if v is not None and v < 0:
                issues.append(f"negative_{fid}_{label}")
    # under_attack vs hostile
    for s, label in ((a, "from"), (b, "to")):
        ua = s["fields"].get("under_attack")
        hc = num(s["fields"].get("hostile_count"))
        if ua is True and hc is not None and hc <= 0:
            issues.append(f"under_attack_without_hostiles_{label}")
    # power identity when all three exist
    for s, label in ((a, "from"), (b, "to")):
        g = num(s["fields"].get("power_generation"))
        d = num(s["fields"].get("power_demand"))
        m = num(s["fields"].get("power_margin"))
        if g is not None and d is not None and m is not None:
            if abs((g - d) - m) > 1e-3 * max(1.0, abs(g), abs(d)):
                issues.append(f"power_identity_mismatch_{label}")
    return issues


def domain_support(transitions: list[dict], field_union: list[dict]) -> dict[str, str]:
    """HIGH|MEDIUM|LOW|NO empirical support per domain."""
    domain_fields: dict[str, list[str]] = defaultdict(list)
    for f in field_union:
        domain_fields[f.get("domain_group") or "unknown"].append(f["field_id"])

    # Count transitions that touch each domain
    touch: Counter[str] = Counter()
    for t in transitions:
        touched_domains = set()
        for d in t["deltas"]:
            for dom, fids in domain_fields.items():
                if d["field_id"] in fids:
                    touched_domains.add(dom)
        for dom in touched_domains:
            touch[dom] += 1

    # Also count non-null observations in F2 via transition endpoints
    support: dict[str, str] = {}
    for dom, fids in domain_fields.items():
        n = touch.get(dom, 0)
        if n >= 50:
            support[dom] = "HIGH"
        elif n >= 15:
            support[dom] = "MEDIUM"
        elif n >= 3:
            support[dom] = "LOW"
        else:
            support[dom] = "NO"
    return support


def kb_lookup(question: str, limit: int = 3) -> list[dict[str, str]]:
    """One retrieval pass: simple keyword scan of local KB filenames + short excerpts."""
    if not KB_ROOT.is_dir():
        return []
    tokens = [t.lower() for t in question.replace("?", " ").split() if len(t) > 3]
    hits: list[tuple[int, Path]] = []
    for path in KB_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".md", ".txt", ".json", ".yaml", ".yml"}:
            continue
        name = path.name.lower()
        score = sum(1 for t in tokens if t in name)
        if score:
            hits.append((score, path))
    hits.sort(key=lambda x: (-x[0], str(x[1])))
    results = []
    for score, path in hits[:limit]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:500]
        except OSError:
            text = ""
        results.append(
            {
                "path": path.relative_to(ROOT).as_posix(),
                "score": str(score),
                "excerpt": text.replace("\n", " ")[:300],
            }
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="SYN-FAST F3 transitions")
    parser.add_argument("--f2-dir", type=Path, default=None)
    parser.add_argument(
        "--out-root",
        type=Path,
        default=ROOT / "artifacts" / "hierarchy_sim" / "f3",
    )
    args = parser.parse_args()

    parent = assert_parents_ok("F3_start")
    f2_dir = args.f2_dir or find_latest("f2")
    f2_frozen = load_json(f2_dir / "FROZEN.json")
    if f2_frozen.get("status") != "PASS":
        print("BLOCKED_ENGINEERING: F2 not PASS")
        return 1
    if f2_frozen.get("headline", {}).get("quality") == "INSUFFICIENT":
        print("BLOCKED_ENGINEERING: F2 quality INSUFFICIENT")
        return 1

    stamp = utc_stamp()
    out_dir = args.out_root / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    field_union = load_json(f2_dir / "FIELD_UNION.json")["fields"]
    states = load_states(f2_dir)

    # Group by run/timeline, adjacent pairs by tick order
    by_rt: dict[tuple[Any, Any], list] = defaultdict(list)
    for s in states:
        if s["game_tick"] is None:
            continue
        by_rt[(s["run_id"], s["timeline_id"])].append(s)
    for rt in by_rt:
        by_rt[rt].sort(key=lambda s: s["game_tick"])

    transitions: list[dict[str, Any]] = []
    family_counts: Counter[str] = Counter()
    family_examples: dict[str, list[str]] = defaultdict(list)
    invariant_violations = 0

    for rt, sts in by_rt.items():
        for i in range(len(sts) - 1):
            a, b = sts[i], sts[i + 1]
            if a["game_tick"] == b["game_tick"]:
                continue  # same tick already merged in F2
            deltas = detect_deltas(a, b)
            if not deltas:
                continue
            families = classify_family(deltas, a, b)
            issues = check_invariants(a, b)
            if issues:
                invariant_violations += 1
            tid = f"tr_{len(transitions):06d}"
            # Provenance: real adjacent historical states
            t = {
                "transition_id": tid,
                "run_id": a["run_id"],
                "timeline_id": a["timeline_id"],
                "from_state_id": a["state_id"],
                "to_state_id": b["state_id"],
                "from_tick": a["game_tick"],
                "to_tick": b["game_tick"],
                "tick_delta": int(b["game_tick"]) - int(a["game_tick"]),
                "deltas": deltas,
                "event_families": families,
                "provenance_class": "REAL_REPLAY",
                "invariant_issues": issues,
            }
            transitions.append(t)
            for fam in families:
                family_counts[fam] += 1
                if len(family_examples[fam]) < 3:
                    family_examples[fam].append(tid)

    support = domain_support(transitions, field_union)

    # Event library: include family only if earned (historical support) or required
    # No minimum; hard max 50
    event_library: list[dict[str, Any]] = []
    for fam, count in family_counts.most_common():
        if len(event_library) >= MAX_EVENT_FAMILIES:
            break
        support_level = "HIGH" if count >= 30 else "MEDIUM" if count >= 8 else "LOW_SUPPORT"
        # Map to class
        if fam.startswith("controller_") or fam == "strategy_context_change":
            cls = "CONTROLLER_EVENT"
        elif fam in ("generic_state_delta",):
            cls = "OBSERVATION_EVENT"
        else:
            cls = "GAME_EVENT"
        event_library.append(
            {
                "family_id": fam,
                "event_class": cls,
                "historical_count": count,
                "support": support_level,
                "example_transition_ids": family_examples[fam],
                "inclusion_reason": "historical_support",
            }
        )

    # Required project invariants as families if missing (bounded)
    required = [
        (
            "invariant_nonnegative_population",
            "CONTROLLER_EVENT",
            "required_project_invariant",
        ),
        (
            "invariant_monotonic_ticks",
            "CONTROLLER_EVENT",
            "required_project_invariant",
        ),
    ]
    existing = {e["family_id"] for e in event_library}
    for fam, cls, reason in required:
        if fam not in existing and len(event_library) < MAX_EVENT_FAMILIES:
            event_library.append(
                {
                    "family_id": fam,
                    "event_class": cls,
                    "historical_count": 0,
                    "support": "RULE",
                    "example_transition_ids": [],
                    "inclusion_reason": reason,
                }
            )

    # KB budget for LOW/NO domains that F4 needs
    f4_needed = [
        "food",
        "medical",
        "capability",
        "power",
        "temperature",
        "threat",
        "colony",
        "research",
        "infrastructure",
    ]
    kb_log: list[dict[str, Any]] = []
    gap_labels: dict[str, str] = {}
    for dom in f4_needed:
        level = support.get(dom, "NO")
        if level in ("LOW", "NO") and len(kb_log) < MAX_KB_QUESTIONS:
            q = f"RimWorld {dom} strategic colony pressure signals and typical transitions"
            hits = kb_lookup(q)
            kb_log.append(
                {
                    "question": q,
                    "domain": dom,
                    "support_before": level,
                    "hits": hits,
                }
            )
            if hits:
                gap_labels[dom] = "RULE_DERIVED_KB_ASSIST"
            else:
                gap_labels[dom] = "EXTRAPOLATED" if level == "LOW" else "STRESS_CASE"
        elif level in ("LOW", "NO"):
            gap_labels[dom] = "RULE_RESEARCH_GAP"
        else:
            gap_labels[dom] = "EMPIRICAL"

    # Write SQLite
    db_path = out_dir / "transitions.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    con.executescript(
        """
        CREATE TABLE transitions (
            transition_id TEXT PRIMARY KEY,
            run_id TEXT,
            timeline_id TEXT,
            from_state_id TEXT,
            to_state_id TEXT,
            from_tick INTEGER,
            to_tick INTEGER,
            tick_delta INTEGER,
            deltas_json TEXT,
            event_families_json TEXT,
            provenance_class TEXT,
            invariant_issues_json TEXT
        );
        CREATE TABLE event_families (
            family_id TEXT PRIMARY KEY,
            event_class TEXT,
            historical_count INTEGER,
            support TEXT,
            inclusion_reason TEXT,
            example_transition_ids_json TEXT
        );
        CREATE TABLE domain_support (
            domain TEXT PRIMARY KEY,
            support TEXT,
            gap_label TEXT
        );
        """
    )
    for t in transitions:
        con.execute(
            "INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                t["transition_id"],
                t["run_id"],
                t["timeline_id"],
                t["from_state_id"],
                t["to_state_id"],
                t["from_tick"],
                t["to_tick"],
                t["tick_delta"],
                json.dumps(t["deltas"]),
                json.dumps(t["event_families"]),
                t["provenance_class"],
                json.dumps(t["invariant_issues"]),
            ),
        )
    for e in event_library:
        con.execute(
            "INSERT INTO event_families VALUES (?,?,?,?,?,?)",
            (
                e["family_id"],
                e["event_class"],
                e["historical_count"],
                e["support"],
                e["inclusion_reason"],
                json.dumps(e["example_transition_ids"]),
            ),
        )
    for dom, level in support.items():
        con.execute(
            "INSERT INTO domain_support VALUES (?,?,?)",
            (dom, level, gap_labels.get(dom, "EMPIRICAL" if level in ("HIGH", "MEDIUM") else "RULE_RESEARCH_GAP")),
        )
    con.commit()
    con.close()

    low_or_no = sorted(
        [d for d, s in support.items() if s in ("LOW", "NO")]
    )

    summary = {
        "meaningful_transitions": len(transitions),
        "event_families": len(event_library),
        "family_counts": dict(family_counts),
        "domain_support": support,
        "gap_labels": gap_labels,
        "low_or_no_support_domains": low_or_no,
        "kb_questions_used": len(kb_log),
        "kb_budget_max": MAX_KB_QUESTIONS,
        "invariant_violation_transitions": invariant_violations,
        "max_event_families": MAX_EVENT_FAMILIES,
        "event_family_minimum": None,
    }
    write_json(out_dir / "TRANSITION_SUMMARY.json", summary)
    write_json(out_dir / "EVENT_LIBRARY.json", {"families": event_library})
    write_json(out_dir / "DOMAIN_SUPPORT.json", {"support": support, "gaps": gap_labels})
    write_json(out_dir / "KB_CONSULTATION.json", {"log": kb_log, "budget_used": len(kb_log)})

    report = f"""# SYN-FAST F3 Transitions Report

- Transitions: {len(transitions)}
- Event families: {len(event_library)} (max {MAX_EVENT_FAMILIES}, no minimum)
- Low/No support domains: {', '.join(low_or_no) if low_or_no else 'none'}
- KB questions used: {len(kb_log)}/{MAX_KB_QUESTIONS}
- Invariant-flagged transitions: {invariant_violations}
"""
    (out_dir / "F3_REPORT.md").write_text(report, encoding="utf-8")

    status = "PASS"
    if len(event_library) > MAX_EVENT_FAMILIES:
        status = "BLOCKED_ENGINEERING"
    if len(kb_log) > MAX_KB_QUESTIONS:
        status = "BLOCKED_ENGINEERING"

    post = assert_parents_ok("F3_end")
    frozen = {
        "syn": "SYN-FAST-F3",
        "status": status,
        "frozen_at": now_iso(),
        "output_dir": out_dir.relative_to(ROOT).as_posix(),
        "f2_dir": f2_dir.relative_to(ROOT).as_posix(),
        "f2_frozen_sha256": sha256_file(f2_dir / "FROZEN.json"),
        "not_product": True,
        "do_not_overwrite": True,
        "script_sha256": sha256_file(Path(__file__)),
        "input_hashes": post["hashes"],
        "primary_output_hashes": {
            "transitions_sqlite": sha256_file(db_path),
            "event_library": sha256_file(out_dir / "EVENT_LIBRARY.json"),
            "transition_summary": sha256_file(out_dir / "TRANSITION_SUMMARY.json"),
            "domain_support": sha256_file(out_dir / "DOMAIN_SUPPORT.json"),
            "report": sha256_file(out_dir / "F3_REPORT.md"),
        },
        "headline": {
            "meaningful_transitions": len(transitions),
            "event_families": len(event_library),
            "low_or_no_support_domains": low_or_no,
            "kb_questions_used": len(kb_log),
        },
        "pass_checks": {
            "event_families_le_50": len(event_library) <= MAX_EVENT_FAMILIES,
            "no_event_family_minimum": True,
            "kb_budget_le_10": len(kb_log) <= MAX_KB_QUESTIONS,
            "deterministic_deltas_only": True,
            "parents_unchanged": True,
        },
    }
    write_json(out_dir / "FROZEN.json", frozen)
    print(
        json.dumps(
            {
                "module": "F3",
                "status": status,
                "output_dir": frozen["output_dir"],
                "headline": frozen["headline"],
            },
            indent=2,
        )
    )
    print(f"F3_{status}: {out_dir}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
