#!/usr/bin/env python3
"""SYN-FAST F4 synthetic scenario generation (NOT_PRODUCT).

Prefer 280–320 scenarios / 5500–6500 states; accept ≥250 / ≥5000 if valid.
Validity > count chase. One master seed; one reproducibility check; then STOP.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
from collections import defaultdict
from copy import deepcopy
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
    sha256_bytes,
    sha256_file,
    utc_stamp,
    write_json,
)

assert NOT_PRODUCT

MASTER_SEED_DEFAULT = 202609241337  # deterministic once; recorded in lock

# Preferred bands
PREF_SCEN_LO, PREF_SCEN_HI = 280, 320
PREF_STATE_LO, PREF_STATE_HI = 5500, 6500
# Acceptable fast-path floor
MIN_SCEN, MIN_STATE = 250, 5000
TARGET_SCEN = 300
AVG_LEN = 20
MIN_LEN, MAX_LEN = 12, 30
MIN_COUNTERFACTUAL_PAIRS = 20
MIN_REPLAY_DESIRED = 50


def find_latest(module: str) -> Path:
    root = ROOT / "artifacts" / "hierarchy_sim" / module
    for p in sorted([x for x in root.iterdir() if x.is_dir()], reverse=True):
        if (p / "FROZEN.json").is_file():
            return p
    raise FileNotFoundError(f"no frozen {module}")


def load_f2_states(f2_dir: Path) -> list[dict[str, Any]]:
    con = open_ro(f2_dir / "normalized.sqlite")
    try:
        out = []
        for r in con.execute(
            "SELECT state_id, run_id, timeline_id, game_tick, fields_json "
            "FROM normalized_states"
        ):
            out.append(
                {
                    "state_id": r["state_id"],
                    "run_id": r["run_id"],
                    "timeline_id": r["timeline_id"],
                    "game_tick": r["game_tick"],
                    "fields": json.loads(r["fields_json"]),
                }
            )
        return out
    finally:
        con.close()


def load_transitions(f3_dir: Path) -> list[dict[str, Any]]:
    con = open_ro(f3_dir / "transitions.sqlite")
    try:
        out = []
        for r in con.execute("SELECT * FROM transitions"):
            out.append(
                {
                    "transition_id": r["transition_id"],
                    "run_id": r["run_id"],
                    "timeline_id": r["timeline_id"],
                    "from_state_id": r["from_state_id"],
                    "to_state_id": r["to_state_id"],
                    "from_tick": r["from_tick"],
                    "to_tick": r["to_tick"],
                    "deltas": json.loads(r["deltas_json"]),
                    "event_families": json.loads(r["event_families_json"]),
                    "provenance_class": r["provenance_class"],
                }
            )
        return out
    finally:
        con.close()


def load_event_library(f3_dir: Path) -> list[dict[str, Any]]:
    return load_json(f3_dir / "EVENT_LIBRARY.json")["families"]


def num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        if isinstance(v, bool):
            return float(int(v))
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def validate_state(fields: dict[str, Any], tick: int | None) -> list[str]:
    issues = []
    for fid in ("population", "food_days", "medicine", "hostile_count"):
        v = num(fields.get(fid))
        if v is not None and v < 0:
            issues.append(f"negative_{fid}")
    ua = fields.get("under_attack")
    hc = num(fields.get("hostile_count"))
    if ua is True and hc is not None and hc < 0:
        issues.append("hostile_negative_under_attack")
    g = num(fields.get("power_generation"))
    d = num(fields.get("power_demand"))
    m = num(fields.get("power_margin"))
    if g is not None and d is not None and m is not None:
        if abs((g - d) - m) > max(1.0, 0.01 * max(abs(g), abs(d), 1.0)):
            issues.append("power_identity")
    if tick is not None and tick < 0:
        issues.append("negative_tick")
    return issues


def apply_event(
    fields: dict[str, Any], family: str, rng: random.Random
) -> tuple[dict[str, Any], str]:
    """Apply a labelled RULE_DERIVED / EXTRAPOLATED / STRESS change. Missing stays unknown."""
    out = deepcopy(fields)
    prov = "RULE_DERIVED"

    def set_num(fid: str, value: float) -> None:
        out[fid] = value

    def bump(fid: str, delta: float, floor: float | None = 0.0) -> None:
        cur = num(out.get(fid))
        if cur is None:
            return  # do not invent from unknown
        nv = cur + delta
        if floor is not None:
            nv = max(floor, nv)
        set_num(fid, nv)

    if family == "food_pressure_rise":
        bump("food_days", -rng.uniform(0.5, 3.0), 0.0)
    elif family == "food_pressure_ease":
        bump("food_days", rng.uniform(0.5, 3.0), 0.0)
    elif family == "population_gain":
        bump("population", 1.0, 0.0)
    elif family == "population_loss":
        bump("population", -1.0, 0.0)
    elif family == "threat_onset":
        bump("hostile_count", rng.uniform(1, 5), 0.0)
        if out.get("under_attack") is not None or num(out.get("hostile_count")):
            out["under_attack"] = True
            prov = "RULE_DERIVED"
    elif family == "threat_clear":
        if num(out.get("hostile_count")) is not None:
            set_num("hostile_count", 0.0)
        if out.get("under_attack") is not None:
            out["under_attack"] = False
    elif family == "power_stress":
        bump("power_margin", -rng.uniform(100, 800), None)
        # keep identity if all present
        g, d = num(out.get("power_generation")), num(out.get("power_demand"))
        m = num(out.get("power_margin"))
        if g is not None and d is not None and m is not None:
            set_num("power_margin", g - d)
    elif family == "power_recovery":
        bump("power_generation", rng.uniform(50, 400), 0.0)
        g, d = num(out.get("power_generation")), num(out.get("power_demand"))
        if g is not None and d is not None:
            set_num("power_margin", g - d)
    elif family == "temperature_shift":
        bump("outside_temperature", rng.uniform(-8, 8), None)
    elif family == "medical_worsen":
        bump("medical.bleeding_count.value", 1.0, 0.0)
        bump("medicine", -1.0, 0.0)
        prov = "EXTRAPOLATED"
    elif family == "medical_change":
        bump("medicine", rng.choice([-2.0, 2.0]), 0.0)
        prov = "EXTRAPOLATED"
    elif family == "research_progress_change":
        bump("research_progress", rng.uniform(0.01, 0.15), 0.0)
        prov = "EXTRAPOLATED"
    elif family == "alert_escalation":
        bump("active_critical_alerts", 1.0, 0.0)
    elif family == "alert_deescalation":
        bump("active_critical_alerts", -1.0, 0.0)
    elif family == "combat_phase_change":
        # leave unknown if absent; else flip string-ish
        if out.get("combat_phase") is not None:
            out["combat_phase"] = f"phase_{rng.randint(0, 3)}"
            prov = "EXTRAPOLATED"
    elif family in ("controller_status_change", "strategy_context_change"):
        prov = "RULE_DERIVED"
        # durable context only — do not invent colony vars
    elif family == "capability_headcount_change":
        bump("capability_matrix.pawn_count", rng.choice([-1.0, 1.0]), 0.0)
        prov = "EXTRAPOLATED"
    elif family == "wealth_change":
        bump("wealth.current.value", rng.uniform(-500, 500), 0.0)
        prov = "EXTRAPOLATED"
    elif family.endswith("_stress_cf"):
        prov = "STRESS_CASE"
        # handled by caller
    else:
        # generic mild food jitter only if observed
        bump("food_days", rng.uniform(-0.2, 0.2), 0.0)
        prov = "EXTRAPOLATED"
    return out, prov


def derive_seed(master: int, scenario_index: int) -> int:
    h = hashlib.sha256(f"{master}:{scenario_index}".encode()).hexdigest()
    return int(h[:16], 16) % (2**31 - 1)


def build_replay_seeds(states: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_rt: dict[tuple[Any, Any], list] = defaultdict(list)
    for s in states:
        if s["game_tick"] is None or not s["run_id"]:
            continue
        by_rt[(s["run_id"], s["timeline_id"])].append(s)
    seeds = []
    for (run_id, tl), sts in by_rt.items():
        sts = sorted(sts, key=lambda x: x["game_tick"])
        if len(sts) < 3:
            continue
        seeds.append(
            {
                "run_id": run_id,
                "timeline_id": tl,
                "states": sts,
                "length": len(sts),
            }
        )
    seeds.sort(key=lambda s: -s["length"])
    return seeds


def slice_replay(
    seed: dict[str, Any], length: int, rng: random.Random
) -> list[dict[str, Any]]:
    sts = seed["states"]
    if len(sts) <= length:
        return sts
    start = rng.randint(0, len(sts) - length)
    return sts[start : start + length]


def make_scenario_states_from_replay(
    seq: list[dict[str, Any]], scenario_id: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    states_out = []
    events = []
    issues_all = []
    for i, s in enumerate(seq):
        fields = deepcopy(s["fields"])
        tick = s["game_tick"]
        issues = validate_state(fields, tick)
        issues_all.extend(issues)
        states_out.append(
            {
                "scenario_id": scenario_id,
                "state_index": i,
                "game_tick": tick,
                "fields": fields,
                "source_state_id": s["state_id"],
            }
        )
        if i > 0:
            events.append(
                {
                    "scenario_id": scenario_id,
                    "from_index": i - 1,
                    "to_index": i,
                    "event_type": "replay_adjacent",
                    "event_domain": "mixed",
                    "provenance_class": "REAL_REPLAY",
                    "source_transition_ids": [],
                    "rule_id": None,
                }
            )
    return states_out, events, issues_all


def synthesize_chain(
    start: dict[str, Any],
    length: int,
    families: list[str],
    rng: random.Random,
    scenario_id: str,
    provenance_default: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    states_out = []
    events = []
    issues_all = []
    fields = deepcopy(start["fields"])
    tick = int(start["game_tick"] or 100000)
    for i in range(length):
        # repair trivial negatives once
        for fid in ("population", "food_days", "medicine", "hostile_count"):
            v = num(fields.get(fid))
            if v is not None and v < 0:
                fields[fid] = 0.0
                issues_all.append(f"repaired_negative_{fid}")
        issues_all.extend(validate_state(fields, tick))
        states_out.append(
            {
                "scenario_id": scenario_id,
                "state_index": i,
                "game_tick": tick,
                "fields": deepcopy(fields),
                "source_state_id": start["state_id"] if i == 0 else None,
            }
        )
        if i < length - 1:
            fam = families[i % len(families)] if families else "food_pressure_rise"
            new_fields, prov = apply_event(fields, fam, rng)
            # monotonic ticks
            tick = tick + rng.randint(250, 2500)
            events.append(
                {
                    "scenario_id": scenario_id,
                    "from_index": i,
                    "to_index": i + 1,
                    "event_type": fam,
                    "event_domain": fam.split("_")[0],
                    "provenance_class": prov
                    if provenance_default != "STRESS_CASE"
                    else "STRESS_CASE",
                    "source_transition_ids": [],
                    "rule_id": fam,
                }
            )
            fields = new_fields
    return states_out, events, issues_all


def counterfactual_pair(
    base_start: dict[str, Any],
    length: int,
    variable: str,
    families_a: list[str],
    families_b: list[str],
    rng: random.Random,
    id_a: str,
    id_b: str,
) -> tuple[list, list, list, list, list]:
    """Two scenarios differing only in intended variable path."""
    sa, ea, ia = synthesize_chain(
        base_start, length, families_a, rng, id_a, "RULE_DERIVED"
    )
    # identical start, then branch
    sb, eb, ib = synthesize_chain(
        base_start, length, families_b, rng, id_b, "STRESS_CASE"
    )
    # force intended difference at index 1 if possible
    if variable == "doctor" or variable == "medical":
        if sa and "medicine" in sa[0]["fields"]:
            pass
        if len(sb) > 1:
            f = sb[1]["fields"]
            if num(f.get("medicine")) is not None:
                f["medicine"] = max(0.0, (num(f.get("medicine")) or 0) - 3)
            if num(f.get("medical.bleeding_count.value")) is not None:
                f["medical.bleeding_count.value"] = (
                    num(f.get("medical.bleeding_count.value")) or 0
                ) + 2
            elif f.get("medical.bleeding_count.value") is None:
                # STRESS may set explicit stress value
                f["medical.bleeding_count.value"] = 2
                eb[0]["provenance_class"] = "STRESS_CASE"
    elif variable == "food":
        if len(sb) > 1 and num(sb[1]["fields"].get("food_days")) is not None:
            sb[1]["fields"]["food_days"] = max(
                0.0, (num(sb[1]["fields"].get("food_days")) or 0) - 5
            )
    elif variable == "power":
        if len(sb) > 1:
            f = sb[1]["fields"]
            if num(f.get("power_generation")) is not None:
                f["power_generation"] = 0.0
            if num(f.get("power_demand")) is not None and num(
                f.get("power_generation")
            ) is not None:
                f["power_margin"] = (num(f.get("power_generation")) or 0) - (
                    num(f.get("power_demand")) or 0
                )
    elif variable == "recruit":
        if len(sa) > 1 and num(sa[1]["fields"].get("population")) is not None:
            sa[1]["fields"]["population"] = (num(sa[1]["fields"]["population"]) or 0) + 1
        # sb keeps no recruit
    return sa, ea, sb, eb, ia + ib


def canonical_dataset_hash(scenarios: list, states: list, events: list) -> str:
    payload = {
        "scenarios": sorted(scenarios, key=lambda s: s["scenario_id"]),
        "states": sorted(
            states, key=lambda s: (s["scenario_id"], s["state_index"])
        ),
        "events": sorted(
            events, key=lambda e: (e["scenario_id"], e["from_index"], e["to_index"])
        ),
    }
    # strip non-canonical noise
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256_bytes(raw.encode("utf-8"))


def generate_all(
    master_seed: int,
    states: list[dict[str, Any]],
    event_lib: list[dict[str, Any]],
    domain_gaps: dict[str, str],
) -> dict[str, Any]:
    rng = random.Random(master_seed)
    families = [
        e["family_id"]
        for e in event_lib
        if e.get("inclusion_reason") == "historical_support"
    ]
    if not families:
        families = ["food_pressure_rise", "threat_onset", "power_stress"]

    replay_seeds = build_replay_seeds(states)
    starts_with_food = [
        s
        for s in states
        if s.get("game_tick") is not None and num(s["fields"].get("food_days")) is not None
    ]
    if not starts_with_food:
        starts_with_food = [s for s in states if s.get("game_tick") is not None]
    if not starts_with_food:
        starts_with_food = states[:1]

    scenarios: list[dict[str, Any]] = []
    all_states: list[dict[str, Any]] = []
    all_events: list[dict[str, Any]] = []
    lineage: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    cf_pairs = 0

    scen_i = 0

    def add_scenario(
        scen_type: str,
        seed_val: int,
        st_list: list,
        ev_list: list,
        source_runs: list[str],
        prov_summary: str,
        pair_id: str | None = None,
        domains: list[str] | None = None,
    ) -> None:
        nonlocal scen_i
        sid = f"sc_{scen_i:04d}"
        for st in st_list:
            st["scenario_id"] = sid
        for ev in ev_list:
            ev["scenario_id"] = sid
        scenarios.append(
            {
                "scenario_id": sid,
                "scenario_type": scen_type,
                "scenario_seed": seed_val,
                "source_run_ids": source_runs,
                "start_state_source": st_list[0].get("source_state_id")
                if st_list
                else None,
                "state_count": len(st_list),
                "dominant_domains": domains or ["colony", "food"],
                "provenance_summary": prov_summary,
                "counterfactual_pair_id": pair_id,
            }
        )
        all_states.extend(st_list)
        all_events.extend(ev_list)
        lineage.append(
            {
                "scenario_id": sid,
                "parent_seed": master_seed,
                "scenario_seed": seed_val,
                "source_run_ids": source_runs,
                "type": scen_type,
            }
        )
        scen_i += 1

    # --- REAL_REPLAY_DERIVATIVE (~100 preferred; use all credible if <50) ---
    n_replay_target = min(
        100,
        max(
            len(replay_seeds),
            MIN_REPLAY_DESIRED if len(replay_seeds) >= MIN_REPLAY_DESIRED else len(replay_seeds),
        ),
    )
    n_replay_target = min(n_replay_target, len(replay_seeds) * 3)  # allow limited slices, not endless clone
    # Prefer unique runs first
    used_runs: set[str] = set()
    replay_made = 0
    for seed in replay_seeds:
        if replay_made >= 100:
            break
        # one primary per run
        if seed["run_id"] in used_runs and replay_made >= min(len(replay_seeds), 50):
            # additional slices only until we hit reasonable count without cloning one run endlessly
            if sum(1 for s in scenarios if s.get("source_run_ids") == [seed["run_id"]]) >= 3:
                continue
        used_runs.add(seed["run_id"])
        sseed = derive_seed(master_seed, scen_i)
        rr = random.Random(sseed)
        length = rr.randint(MIN_LEN, min(MAX_LEN, max(MIN_LEN, seed["length"])))
        seq = slice_replay(seed, length, rr)
        st, ev, iss = make_scenario_states_from_replay(seq, f"tmp_{scen_i}")
        if iss:
            issues.append({"scenario_pending": scen_i, "issues": iss[:10]})
        # drop invalid scenarios with irreparable issues
        bad = [x for x in iss if x.startswith("negative_") or x == "power_identity"]
        if bad:
            # try skip rather than invent
            continue
        add_scenario(
            "REAL_REPLAY_DERIVATIVE",
            sseed,
            st,
            ev,
            [seed["run_id"]],
            "REAL_REPLAY",
            domains=["colony", "food", "threat"],
        )
        replay_made += 1

    replay_shortfall = max(0, MIN_REPLAY_DESIRED - replay_made)

    # --- Counterfactual pairs (≥20) ---
    cf_vars = [
        ("food", ["food_pressure_ease"], ["food_pressure_rise"]),
        ("power", ["power_recovery"], ["power_stress"]),
        ("medical", ["medical_change"], ["medical_worsen"]),
        ("recruit", ["population_gain"], ["food_pressure_rise"]),
        ("threat", ["threat_clear"], ["threat_onset"]),
    ]
    while cf_pairs < MIN_COUNTERFACTUAL_PAIRS and starts_with_food:
        var, fa, fb = cf_vars[cf_pairs % len(cf_vars)]
        start = starts_with_food[rng.randrange(len(starts_with_food))]
        sseed = derive_seed(master_seed, scen_i)
        rr = random.Random(sseed)
        length = rr.randint(MIN_LEN, MAX_LEN)
        pair_id = f"cf_{cf_pairs:03d}"
        id_a, id_b = f"tmp_a_{scen_i}", f"tmp_b_{scen_i}"
        sa, ea, sb, eb, iss = counterfactual_pair(
            start, length, var, fa, fb, rr, id_a, id_b
        )
        add_scenario(
            "STRESS_METAMORPHIC",
            sseed,
            sa,
            ea,
            [start["run_id"]] if start.get("run_id") else [],
            "RULE_DERIVED+STRESS_CASE",
            pair_id=pair_id,
            domains=[var, "colony"],
        )
        sseed2 = derive_seed(master_seed, scen_i)
        add_scenario(
            "STRESS_METAMORPHIC",
            sseed2,
            sb,
            eb,
            [start["run_id"]] if start.get("run_id") else [],
            "STRESS_CASE",
            pair_id=pair_id,
            domains=[var, "colony"],
        )
        cf_pairs += 1

    # --- REALISTIC_SYNTHETIC fill toward ~120, then remaining to target ---
    # Count current
    def counts():
        c = defaultdict(int)
        for s in scenarios:
            c[s["scenario_type"]] += 1
        return c

    # Fill synthetic until we reach preferred band (~300) without chasing past validity
    safety = 0
    while len(scenarios) < TARGET_SCEN and safety < 500:
        safety += 1
        c = counts()
        # prefer synthetic until ~120 then stress until ~80 then more synthetic
        if c["REALISTIC_SYNTHETIC"] < 120:
            stype = "REALISTIC_SYNTHETIC"
            prov = "RULE_DERIVED"
        elif c["STRESS_METAMORPHIC"] < 80:
            stype = "STRESS_METAMORPHIC"
            prov = "STRESS_CASE"
        else:
            stype = "REALISTIC_SYNTHETIC"
            prov = "EXTRAPOLATED" if domain_gaps.get("medical") in (
                "EXTRAPOLATED",
                "STRESS_CASE",
                "RULE_RESEARCH_GAP",
            ) else "RULE_DERIVED"

        start = starts_with_food[rng.randrange(len(starts_with_food))]
        sseed = derive_seed(master_seed, scen_i)
        rr = random.Random(sseed)
        length = rr.randint(MIN_LEN, MAX_LEN)
        # pick 3-6 families
        fams = [families[rr.randrange(len(families))] for _ in range(rr.randint(3, 6))]
        st, ev, iss = synthesize_chain(start, length, fams, rr, f"tmp_{scen_i}", prov)
        # validate chain monotonic + non-negative
        ticks = [x["game_tick"] for x in st]
        if ticks != sorted(ticks):
            continue
        if any(validate_state(x["fields"], x["game_tick"]) for x in st):
            # attempt light repair already done in synthesize; skip if still bad
            still = []
            for x in st:
                still.extend(validate_state(x["fields"], x["game_tick"]))
            if still:
                issues.append({"skipped": scen_i, "issues": still[:5]})
                continue
        add_scenario(
            stype,
            sseed,
            st,
            ev,
            [start["run_id"]] if start.get("run_id") else [],
            prov,
            domains=["colony", "food", "power", "threat"],
        )

    # If under MIN_SCEN, keep generating (still validity gated)
    safety = 0
    while len(scenarios) < MIN_SCEN and safety < 200:
        safety += 1
        start = starts_with_food[rng.randrange(len(starts_with_food))]
        sseed = derive_seed(master_seed, scen_i)
        rr = random.Random(sseed)
        length = rr.randint(MIN_LEN, MAX_LEN)
        fams = [families[rr.randrange(len(families))] for _ in range(4)]
        st, ev, iss = synthesize_chain(
            start, length, fams, rr, f"tmp_{scen_i}", "RULE_DERIVED"
        )
        if any(validate_state(x["fields"], x["game_tick"]) for x in st):
            continue
        add_scenario(
            "REALISTIC_SYNTHETIC",
            sseed,
            st,
            ev,
            [start["run_id"]] if start.get("run_id") else [],
            "RULE_DERIVED",
        )

    # If state count low, extend some scenarios rather than invent invalid filler
    # (prefer adding valid scenarios of length ~20)
    safety = 0
    while len(all_states) < MIN_STATE and len(scenarios) < PREF_SCEN_HI and safety < 100:
        safety += 1
        start = starts_with_food[rng.randrange(len(starts_with_food))]
        sseed = derive_seed(master_seed, scen_i)
        rr = random.Random(sseed)
        length = MAX_LEN
        fams = [families[rr.randrange(len(families))] for _ in range(5)]
        st, ev, _ = synthesize_chain(
            start, length, fams, rr, f"tmp_{scen_i}", "RULE_DERIVED"
        )
        if any(validate_state(x["fields"], x["game_tick"]) for x in st):
            continue
        add_scenario(
            "REALISTIC_SYNTHETIC",
            sseed,
            st,
            ev,
            [start["run_id"]] if start.get("run_id") else [],
            "RULE_DERIVED",
        )

    ds_hash = canonical_dataset_hash(scenarios, all_states, all_events)
    return {
        "scenarios": scenarios,
        "states": all_states,
        "events": all_events,
        "lineage": lineage,
        "issues": issues,
        "cf_pairs": cf_pairs,
        "replay_made": replay_made,
        "replay_shortfall": replay_shortfall,
        "replay_seeds_available": len(replay_seeds),
        "dataset_sha256": ds_hash,
        "type_counts": dict(counts()),
    }


def write_synthetic_db(path: Path, data: dict[str, Any]) -> None:
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE scenarios (
            scenario_id TEXT PRIMARY KEY,
            scenario_type TEXT,
            scenario_seed INTEGER,
            source_run_ids_json TEXT,
            start_state_source TEXT,
            state_count INTEGER,
            dominant_domains_json TEXT,
            provenance_summary TEXT,
            counterfactual_pair_id TEXT
        );
        CREATE TABLE scenario_states (
            scenario_id TEXT,
            state_index INTEGER,
            game_tick INTEGER,
            fields_json TEXT,
            source_state_id TEXT,
            PRIMARY KEY (scenario_id, state_index)
        );
        CREATE TABLE scenario_events (
            scenario_id TEXT,
            from_index INTEGER,
            to_index INTEGER,
            event_type TEXT,
            event_domain TEXT,
            provenance_class TEXT,
            source_transition_ids_json TEXT,
            rule_id TEXT,
            PRIMARY KEY (scenario_id, from_index, to_index)
        );
        CREATE TABLE state_provenance (
            scenario_id TEXT,
            state_index INTEGER,
            provenance_summary TEXT,
            PRIMARY KEY (scenario_id, state_index)
        );
        CREATE TABLE scenario_lineage (
            scenario_id TEXT PRIMARY KEY,
            parent_seed INTEGER,
            scenario_seed INTEGER,
            source_run_ids_json TEXT,
            type TEXT
        );
        CREATE TABLE generation_issues (
            issue_id INTEGER PRIMARY KEY AUTOINCREMENT,
            detail_json TEXT
        );
        """
    )
    for s in data["scenarios"]:
        con.execute(
            "INSERT INTO scenarios VALUES (?,?,?,?,?,?,?,?,?)",
            (
                s["scenario_id"],
                s["scenario_type"],
                s["scenario_seed"],
                json.dumps(s["source_run_ids"]),
                s["start_state_source"],
                s["state_count"],
                json.dumps(s["dominant_domains"]),
                s["provenance_summary"],
                s.get("counterfactual_pair_id"),
            ),
        )
    for st in data["states"]:
        con.execute(
            "INSERT INTO scenario_states VALUES (?,?,?,?,?)",
            (
                st["scenario_id"],
                st["state_index"],
                st["game_tick"],
                json.dumps(st["fields"], sort_keys=True, default=str),
                st.get("source_state_id"),
            ),
        )
        con.execute(
            "INSERT INTO state_provenance VALUES (?,?,?)",
            (
                st["scenario_id"],
                st["state_index"],
                "OBSERVED_OR_RULE" if st.get("source_state_id") else "GENERATED",
            ),
        )
    for ev in data["events"]:
        con.execute(
            "INSERT INTO scenario_events VALUES (?,?,?,?,?,?,?,?)",
            (
                ev["scenario_id"],
                ev["from_index"],
                ev["to_index"],
                ev["event_type"],
                ev["event_domain"],
                ev["provenance_class"],
                json.dumps(ev.get("source_transition_ids") or []),
                ev.get("rule_id"),
            ),
        )
    for ln in data["lineage"]:
        con.execute(
            "INSERT INTO scenario_lineage VALUES (?,?,?,?,?)",
            (
                ln["scenario_id"],
                ln["parent_seed"],
                ln["scenario_seed"],
                json.dumps(ln["source_run_ids"]),
                ln["type"],
            ),
        )
    for iss in data["issues"][:200]:
        con.execute(
            "INSERT INTO generation_issues (detail_json) VALUES (?)",
            (json.dumps(iss),),
        )
    con.commit()
    con.close()


def render_narratives(data: dict[str, Any], out_path: Path, limit: int = 20) -> None:
    lines = [f"# Scenario narratives (from stored rows)\n\nGenerated: {now_iso()}\n\n"]
    for s in data["scenarios"][:limit]:
        sid = s["scenario_id"]
        sts = [x for x in data["states"] if x["scenario_id"] == sid]
        sts.sort(key=lambda x: x["state_index"])
        lines.append(
            f"## {sid} ({s['scenario_type']}) states={len(sts)} "
            f"prov={s['provenance_summary']}\n"
        )
        if not sts:
            continue
        first, last = sts[0], sts[-1]
        lines.append(
            f"- start tick={first['game_tick']} food={first['fields'].get('food_days')} "
            f"pop={first['fields'].get('population')} hostiles={first['fields'].get('hostile_count')}\n"
        )
        lines.append(
            f"- end tick={last['game_tick']} food={last['fields'].get('food_days')} "
            f"pop={last['fields'].get('population')} hostiles={last['fields'].get('hostile_count')}\n\n"
        )
    out_path.write_text("".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="SYN-FAST F4 generate")
    parser.add_argument("--f2-dir", type=Path, default=None)
    parser.add_argument("--f3-dir", type=Path, default=None)
    parser.add_argument("--master-seed", type=int, default=MASTER_SEED_DEFAULT)
    parser.add_argument(
        "--out-root",
        type=Path,
        default=ROOT / "artifacts" / "hierarchy_sim" / "f4",
    )
    args = parser.parse_args()

    assert_parents_ok("F4_start")
    f2_dir = args.f2_dir or find_latest("f2")
    f3_dir = args.f3_dir or find_latest("f3")
    f1_dir = find_latest("f1")
    for label, d in (("F1", f1_dir), ("F2", f2_dir), ("F3", f3_dir)):
        fr = load_json(d / "FROZEN.json")
        if fr.get("status") != "PASS":
            print(f"BLOCKED_ENGINEERING: {label} not PASS")
            return 1

    stamp = utc_stamp()
    out_dir = args.out_root / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    states = load_f2_states(f2_dir)
    event_lib = load_event_library(f3_dir)
    domain_gaps = load_json(f3_dir / "DOMAIN_SUPPORT.json").get("gaps") or {}

    master_seed = args.master_seed
    data = generate_all(master_seed, states, event_lib, domain_gaps)

    # Reproducibility check: regenerate once, compare canonical hash
    data2 = generate_all(master_seed, states, event_lib, domain_gaps)
    repro_ok = data["dataset_sha256"] == data2["dataset_sha256"]
    if not repro_ok:
        print("BLOCKED_ENGINEERING: reproducibility hash mismatch")
        write_json(
            out_dir / "REPRO_FAILURE.json",
            {"hash1": data["dataset_sha256"], "hash2": data2["dataset_sha256"]},
        )
        return 1

    # Validation gates
    n_scen = len(data["scenarios"])
    n_states = len(data["states"])
    n_events = len(data["events"])

    # 100% provenance + lineage
    scen_ids = {s["scenario_id"] for s in data["scenarios"]}
    lineage_ids = {row["scenario_id"] for row in data["lineage"]}
    provenance_ok = True
    for ev in data["events"]:
        if not ev.get("provenance_class"):
            provenance_ok = False
            break
    lineage_ok = scen_ids == lineage_ids

    # monotonic ticks per scenario
    mono_ok = True
    by_sc: dict[str, list] = defaultdict(list)
    for st in data["states"]:
        by_sc[st["scenario_id"]].append(st)
    for sts in by_sc.values():
        sts = sorted(sts, key=lambda x: x["state_index"])
        ticks = [x["game_tick"] for x in sts]
        if any(t is None for t in ticks) or ticks != sorted(ticks):
            mono_ok = False
            break
        for x in sts:
            if validate_state(x["fields"], x["game_tick"]):
                mono_ok = False
                break

    count_ok = n_scen >= MIN_SCEN and n_states >= MIN_STATE
    in_preferred = (
        PREF_SCEN_LO <= n_scen <= PREF_SCEN_HI
        and PREF_STATE_LO <= n_states <= PREF_STATE_HI
    )

    status = "PASS"
    errors = []
    if not count_ok:
        status = "BLOCKED_ENGINEERING"
        errors.append(f"count_gate_failed scen={n_scen} states={n_states}")
    if not provenance_ok or not lineage_ok:
        status = "BLOCKED_ENGINEERING"
        errors.append("provenance_or_lineage_incomplete")
    if not mono_ok:
        status = "BLOCKED_ENGINEERING"
        errors.append("validation_failed_monotonic_or_invariants")
    if not repro_ok:
        status = "BLOCKED_ENGINEERING"
        errors.append("repro_failed")
    if data["cf_pairs"] < MIN_COUNTERFACTUAL_PAIRS:
        status = "BLOCKED_ENGINEERING"
        errors.append(f"counterfactual_pairs={data['cf_pairs']}<{MIN_COUNTERFACTUAL_PAIRS}")

    db_path = out_dir / "synthetic.sqlite"
    write_synthetic_db(db_path, data)
    render_narratives(data, out_dir / "NARRATIVES.md", 20)

    shortfall_notes = []
    if data["replay_shortfall"] > 0:
        shortfall_notes.append(
            f"replay_seeds_shortfall: available={data['replay_seeds_available']} "
            f"made={data['replay_made']} desired_min={MIN_REPLAY_DESIRED}"
        )
    if not in_preferred and count_ok:
        shortfall_notes.append(
            f"outside_preferred_band_but_valid: scen={n_scen} states={n_states} "
            f"(accepted fast-path floor {MIN_SCEN}/{MIN_STATE})"
        )

    dataset_summary = {
        "scenarios": n_scen,
        "states": n_states,
        "events": n_events,
        "counterfactual_pairs": data["cf_pairs"],
        "type_counts": data["type_counts"],
        "replay_made": data["replay_made"],
        "replay_shortfall": data["replay_shortfall"],
        "in_preferred_band": in_preferred,
        "dataset_sha256": data["dataset_sha256"],
        "shortfall_notes": shortfall_notes,
    }
    write_json(out_dir / "DATASET_SUMMARY.json", dataset_summary)
    write_json(
        out_dir / "PROVENANCE_SUMMARY.json",
        {
            "provenance_complete": provenance_ok,
            "lineage_complete": lineage_ok,
            "classes_used": sorted(
                {e["provenance_class"] for e in data["events"] if e.get("provenance_class")}
            ),
        },
    )

    lock = {
        "locked": True,
        "master_seed": master_seed,
        "script_sha256": sha256_file(Path(__file__)),
        "f1_dir": f1_dir.relative_to(ROOT).as_posix(),
        "f2_dir": f2_dir.relative_to(ROOT).as_posix(),
        "f3_dir": f3_dir.relative_to(ROOT).as_posix(),
        "f1_frozen_sha256": sha256_file(f1_dir / "FROZEN.json"),
        "f2_frozen_sha256": sha256_file(f2_dir / "FROZEN.json"),
        "f3_frozen_sha256": sha256_file(f3_dir / "FROZEN.json"),
        "scenario_count": n_scen,
        "state_count": n_states,
        "event_count": n_events,
        "scenario_dataset_sha256": data["dataset_sha256"],
        "runs_started": False,
        "reproducibility_check": True,
        "locked_at": now_iso(),
    }
    write_json(out_dir / "SCENARIO_LOCK.json", lock)

    report = f"""# SYN-FAST F4 Generation Report

- Status: `{status}`
- Scenarios: {n_scen}
- States: {n_states}
- Events: {n_events}
- Counterfactual pairs: {data['cf_pairs']}
- Master seed: {master_seed}
- Dataset sha256: `{data['dataset_sha256']}`
- Preferred band: {in_preferred}
- Replay shortfall: {data['replay_shortfall']}
- Repro check: {repro_ok}
"""
    (out_dir / "F4_REPORT.md").write_text(report, encoding="utf-8")

    post = assert_parents_ok("F4_end")
    frozen = {
        "syn": "SYN-FAST-F4",
        "status": status,
        "frozen_at": now_iso(),
        "output_dir": out_dir.relative_to(ROOT).as_posix(),
        "not_product": True,
        "do_not_overwrite": True,
        "script_sha256": sha256_file(Path(__file__)),
        "input_hashes": post["hashes"],
        "primary_output_hashes": {
            "synthetic_sqlite": sha256_file(db_path),
            "scenario_lock": sha256_file(out_dir / "SCENARIO_LOCK.json"),
            "dataset_summary": sha256_file(out_dir / "DATASET_SUMMARY.json"),
            "report": sha256_file(out_dir / "F4_REPORT.md"),
        },
        "headline": dataset_summary,
        "pass_checks": {
            "count_gate": count_ok,
            "provenance_complete": provenance_ok,
            "lineage_complete": lineage_ok,
            "validation_ok": mono_ok,
            "repro_ok": repro_ok,
            "counterfactual_pairs_ge_20": data["cf_pairs"] >= MIN_COUNTERFACTUAL_PAIRS,
            "runs_started_false": True,
            "parents_unchanged": True,
        },
        "errors": errors,
        "synthetic_data_complete": status == "PASS",
    }
    write_json(out_dir / "FROZEN.json", frozen)

    print(
        json.dumps(
            {
                "module": "F4",
                "status": status,
                "output_dir": frozen["output_dir"],
                "headline": {
                    "scenarios": n_scen,
                    "states": n_states,
                    "events": n_events,
                    "cf_pairs": data["cf_pairs"],
                    "dataset_sha256": data["dataset_sha256"],
                    "master_seed": master_seed,
                },
            },
            indent=2,
        )
    )
    print(f"F4_{status}: {out_dir}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
