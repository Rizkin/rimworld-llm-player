"""Pure helpers for the Phase 3B Steward OFF/ON ablation: sample size, pair schedule, censoring, interim summary.

No I/O and no rimplayer imports so the protocol arithmetic is unit-testable offline.
"""

from __future__ import annotations

import math
import statistics
from typing import Any

Z_ALPHA_2 = 1.959964  # two-sided alpha 0.05
Z_BETA = 0.841621  # power 0.80

ARM_OFF = "OFF"
ARM_ON = "ON"
COMPLETED_CLASSES = frozenset({"COMPLETED_BUDGET", "COMPLETED"})
# A 15-min run advances ~320k ticks at ~355 TPS; under half of that is not a comparable horizon.
MIN_COMPARABLE_TICKS = 150_000
WEAK_TPS = 300.0


def n_two_proportions(p1: float, p2: float, z_a: float = Z_ALPHA_2, z_b: float = Z_BETA) -> int:
    """Per-arm N for a two-sided two-proportion test (normal approximation, no continuity correction)."""
    pbar = (p1 + p2) / 2.0
    num = z_a * math.sqrt(2 * pbar * (1 - pbar)) + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))
    return math.ceil(num**2 / (p1 - p2) ** 2)


def n_paired_mean(sigma: float, delta: float, rho: float = 0.0, z_a: float = Z_ALPHA_2, z_b: float = Z_BETA) -> int:
    """Pairs for a two-sided paired t-test; sigma_d = sigma*sqrt(2(1-rho)); + z_a^2/2 small-sample correction."""
    sigma_d = sigma * math.sqrt(2 * (1 - rho))
    return math.ceil(((z_a + z_b) * sigma_d / delta) ** 2 + z_a**2 / 2)


def arm_order(pair_index: int) -> tuple[str, str]:
    """ABBA counterbalancing: pair 1 OFF->ON, pair 2 ON->OFF, ..."""
    return (ARM_OFF, ARM_ON) if pair_index % 2 == 1 else (ARM_ON, ARM_OFF)


def censor_reason(rec: dict[str, Any]) -> str | None:
    """Engineering censoring (§23.5): None when the run is a comparable gameplay observation."""
    metrics = rec.get("metrics") or {}
    if metrics.get("pop_end") == 0:
        return None  # colony wiped out is a gameplay loss, never censored
    cls = rec.get("classification")
    if cls not in COMPLETED_CLASSES:
        return f"classification:{cls}"
    if (metrics.get("dticks") or 0) < MIN_COMPARABLE_TICKS:
        return f"short_horizon:{metrics.get('dticks')}"
    if rec.get("freeze_violation"):
        return f"freeze_violation:{rec['freeze_violation']}"
    return None


def next_slot(records: list[dict[str, Any]], target_pairs: int) -> tuple[int, str, int] | None:
    """(pair_index, arm, attempt) of the next run, or None when the schedule is complete.

    A censored run is repeated once in the same slot; a slot censored twice is closed (pair excluded).
    """
    by_slot: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for r in records:
        by_slot.setdefault((int(r["pair"]), str(r["arm"])), []).append(r)
    for pair in range(1, target_pairs + 1):
        for arm in arm_order(pair):
            runs = by_slot.get((pair, arm), [])
            if any(r.get("censored") is None for r in runs):
                continue
            if len(runs) >= 2:
                continue
            return pair, arm, len(runs) + 1
    return None


def pair_table(records: list[dict[str, Any]]) -> dict[int, dict[str, dict[str, Any]]]:
    """pair -> arm -> the first uncensored run record."""
    out: dict[int, dict[str, dict[str, Any]]] = {}
    for r in records:
        if r.get("censored") is not None:
            continue
        out.setdefault(int(r["pair"]), {}).setdefault(str(r["arm"]), r)
    return out


def _mean_sd(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    out: dict[str, Any] = {"n": len(values), "mean": round(statistics.fmean(values), 4)}
    if len(values) > 1:
        sd = statistics.stdev(values)
        out["sd"] = round(sd, 4)
        out["se"] = round(sd / math.sqrt(len(values)), 4)
        out["ci95_normal"] = [round(out["mean"] - Z_ALPHA_2 * out["se"], 4),
                              round(out["mean"] + Z_ALPHA_2 * out["se"], 4)]
    return out


def retained(rec: dict[str, Any]) -> bool | None:
    m = rec.get("metrics") or {}
    if m.get("pop_start") is None or m.get("pop_end") is None:
        return None
    return int(m["pop_end"]) >= int(m["pop_start"])


PAIRED_METRICS = ("food_colonist_days_end", "meals_end", "wealth_delta", "planner_decisions_per_day",
                  "no_effect_actions", "controller_no_effect_actions", "spend_usd")


def interim(records: list[dict[str, Any]], target_pairs: int) -> dict[str, Any]:
    """Descriptive interim summary; explicitly PARTIAL until target_pairs complete pairs exist."""
    pairs = pair_table(records)
    complete = {k: v for k, v in pairs.items() if ARM_OFF in v and ARM_ON in v}
    arms: dict[str, Any] = {}
    for arm in (ARM_OFF, ARM_ON):
        runs = [r for r in records if r.get("arm") == arm and r.get("censored") is None]
        ret = [x for x in (retained(r) for r in runs) if x is not None]
        arms[arm] = {
            "uncensored_runs": len(runs),
            "censored_runs": sum(1 for r in records if r.get("arm") == arm and r.get("censored") is not None),
            "retention": {"retained": sum(ret), "n": len(ret)},
            "tps_in_run": _mean_sd([float(r["metrics"]["tps_in_run"]) for r in runs
                                    if (r.get("metrics") or {}).get("tps_in_run")]),
            **{m: _mean_sd([float(r["metrics"][m]) for r in runs if (r.get("metrics") or {}).get(m) is not None])
               for m in PAIRED_METRICS},
        }
    diffs: dict[str, Any] = {}
    for m in PAIRED_METRICS:
        d = [float(v[ARM_ON]["metrics"][m]) - float(v[ARM_OFF]["metrics"][m]) for v in complete.values()
             if (v[ARM_ON].get("metrics") or {}).get(m) is not None
             and (v[ARM_OFF].get("metrics") or {}).get(m) is not None]
        diffs[m] = _mean_sd(d)
    discord = {"on_only_retained": 0, "off_only_retained": 0, "both": 0, "neither": 0}
    for v in complete.values():
        a, b = retained(v[ARM_ON]), retained(v[ARM_OFF])
        if a is None or b is None:
            continue
        key = "both" if a and b else "neither" if not a and not b else "on_only_retained" if a else "off_only_retained"
        discord[key] += 1
    return {
        "status": "COMPLETE" if len(complete) >= target_pairs else "PARTIAL",
        "complete_pairs": len(complete),
        "target_pairs": target_pairs,
        "runs_total": len(records),
        "engineering_censored_total": sum(1 for r in records if r.get("censored") is not None),
        "arms": arms,
        "paired_on_minus_off": diffs,
        "retention_discordance": discord,
        "note": "Descriptive only. No inference, tuning or stopping for efficacy before the target is reached.",
    }
