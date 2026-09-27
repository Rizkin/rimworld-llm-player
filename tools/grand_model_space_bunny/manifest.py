"""Case selection matching SYN-REPLAY Grand fire semantics (NOT_PRODUCT)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.grand_model_space_bunny import DATASET_SHA256, EXPECTED_CASES, TARGET_MODEL
from tools.grand_model_space_bunny.paths import (
    F4_SQLITE,
    load_scenario,
    list_scenario_ids,
    open_ro,
    sha256_bytes,
    sha256_text,
    write_json,
)


def expected_boundaries(origin: int, end: int, interval: int) -> list[int]:
    out: list[int] = []
    t = origin
    while t <= end:
        out.append(t)
        t += interval
    return out


def first_grand_fire_tick(states: list[dict[str, Any]]) -> int:
    """First SYN-REPLAY Grand boundary: origin (plan is None → needs_grand)."""
    from rimplayer.grand_strategy.cadence import (
        DEFAULT_GRAND_STRATEGY_DAYS,
        grand_strategy_ticks,
    )

    if not states:
        raise ValueError("empty states")
    origin = int(states[0]["game_tick"])
    end = int(states[-1]["game_tick"])
    interval = grand_strategy_ticks(DEFAULT_GRAND_STRATEGY_DAYS)
    boundaries = expected_boundaries(origin, end, interval)
    # Even if span < interval, Day-0 / uninitialized plan fires at origin.
    return int(boundaries[0]) if boundaries else origin


def fields_at_tick(states: list[dict[str, Any]], tick: int) -> tuple[dict[str, Any], int]:
    last = states[0]
    for s in states:
        if int(s["game_tick"]) <= tick:
            last = s
        else:
            break
    return last["fields"], int(last["state_index"])


def classify_case(
    scenario: dict[str, Any], fields: dict[str, Any]
) -> list[str]:
    tags: list[str] = []
    food = float(fields.get("food_days") or 0)
    hostile = int(fields.get("hostile_count") or 0)
    combat = str(fields.get("combat_phase") or "")
    if food < 2.0:
        tags.append("food")
    if hostile > 0 or combat in {
        "ENGAGE",
        "DRAFT",
        "PREPARE",
        "RALLY",
        "THREAT_DETECTED",
    }:
        tags.append("threat")
    if str(scenario.get("scenario_type") or "") == "STRESS_METAMORPHIC":
        tags.append("capability")
    if scenario.get("counterfactual_pair_id"):
        tags.append("counterfactual")
    if not tags:
        tags.append("ordinary")
    elif food >= 8.0 and "threat" not in tags and "food" not in tags:
        tags.append("ordinary")
    return tags


def build_case_manifest() -> tuple[list[dict[str, Any]], str]:
    con = open_ro(F4_SQLITE)
    try:
        ids = list_scenario_ids(con)
        cases: list[dict[str, Any]] = []
        for sid in ids:
            scenario, states = load_scenario(con, sid)
            fire_tick = first_grand_fire_tick(states)
            fields, state_index = fields_at_tick(states, fire_tick)
            case_id = sid
            tags = classify_case(scenario, fields)
            row = {
                "case_id": case_id,
                "scenario_id": sid,
                "scenario_type": scenario.get("scenario_type"),
                "counterfactual_pair_id": scenario.get("counterfactual_pair_id"),
                "origin_tick": int(states[0]["game_tick"]),
                "end_tick": int(states[-1]["game_tick"]),
                "grand_fire_tick": fire_tick,
                "state_index": state_index,
                "state_count": len(states),
                "tags": tags,
                "dominant_domains": json.loads(
                    scenario.get("dominant_domains_json") or "[]"
                ),
                "logical_id": f"grand-space-bunny::{DATASET_SHA256}::{case_id}",
                "requested_model": TARGET_MODEL,
            }
            cases.append(row)
    finally:
        con.close()
    if len(cases) != EXPECTED_CASES:
        raise SystemExit(
            f"GRAND_INVOCATION_COUNT_DISCREPANCY: expected {EXPECTED_CASES} got {len(cases)}"
        )
    return cases, DATASET_SHA256


def freeze_manifest(out_dir: Path, cases: list[dict[str, Any]]) -> dict[str, Any]:
    path = out_dir / "CASE_MANIFEST.jsonl"
    lines = [json.dumps(c, sort_keys=True) for c in cases]
    body = ("\n".join(lines) + "\n").encode("utf-8")
    path.write_bytes(body)
    digest = sha256_bytes(body)
    meta = {
        "case_count": len(cases),
        "expected_cases": EXPECTED_CASES,
        "dataset_sha256": DATASET_SHA256,
        "manifest_sha256": digest,
        "path": path.name,
        "count_ok": len(cases) == EXPECTED_CASES,
    }
    write_json(out_dir / "CASE_MANIFEST_META.json", meta)
    if not meta["count_ok"]:
        write_json(
            out_dir / "GRAND_INVOCATION_COUNT_DISCREPANCY.json",
            {"expected": EXPECTED_CASES, "actual": len(cases)},
        )
        raise SystemExit("GRAND_INVOCATION_COUNT_DISCREPANCY")
    return meta


def select_preflight_case_ids(cases: list[dict[str, Any]]) -> list[str]:
    """Deterministic 5: ordinary / food / threat / capability / one CF member."""
    by_tag: dict[str, list[str]] = {
        "ordinary": [],
        "food": [],
        "threat": [],
        "capability": [],
        "counterfactual": [],
    }
    for c in cases:
        tags = set(c["tags"])
        for t in by_tag:
            if t in tags:
                by_tag[t].append(c["case_id"])
    picks: list[str] = []
    used: set[str] = set()

    def take(tag: str) -> None:
        for cid in by_tag[tag]:
            if cid not in used:
                picks.append(cid)
                used.add(cid)
                return
        # Fallback: first unused
        for c in cases:
            if c["case_id"] not in used:
                picks.append(c["case_id"])
                used.add(c["case_id"])
                return

    for tag in ("ordinary", "food", "threat", "capability", "counterfactual"):
        take(tag)
    return picks[:5]


def dossier_input_hash(dossier_json: str) -> str:
    return sha256_text(dossier_json)
