"""Pure decision logic for the night-run orchestrator.

No I/O, no network, no RimWorld: everything here takes plain data and returns plain data so it can be
unit-tested offline (tests/unit/test_night_run_logic.py). The orchestrator (run_night.py) feeds it
measured live evidence only; nothing in this module can produce a PASS without such evidence.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from datetime import time as dtime
from typing import Any

TPS_MIN = 300.0
TPS_GATE_MIN_WINDOW_S = 60.0
TPS_GATE_WINDOW_S = 75.0
TPS_RECHECK_WINDOW_S = 20.0
DIALOG_DEADLINE_S = 180.0
DIALOG_SLIP_TOLERANCE_S = 1.0
N2_MIN_CYCLES = 6
FIRE_L1_MIN_CONTROLLER_S = 600.0
NIGHT_START = dtime(21, 0)
NIGHT_END = dtime(6, 0)
TOTAL_BUDGET_S = 240 * 60.0
CLOSEOUT_RESERVE_S = 5 * 60.0

PASS = "PASS"
FAIL = "FAIL"
PARTIAL = "PARTIAL"
NE = "NOT_EXERCISED"
NE_MACHINE_STARVED = "NOT_EXERCISED_MACHINE_STARVED"
NE_TPS_UNMEASURED = "NOT_EXERCISED_TPS_UNMEASURED"
NE_DRY_RUN = "NOT_EXERCISED_DRY_RUN"
NE_NOT_SELECTED = "NOT_EXERCISED_NOT_SELECTED"
NE_NIGHT_ABORTED = "NOT_EXERCISED_NIGHT_ABORTED"
NE_TOTAL_BUDGET = "NOT_EXERCISED_TOTAL_BUDGET"
NE_STEP_TIMEOUT = "NOT_EXERCISED_STEP_TIMEOUT"
NE_START_FAILURE = "NOT_EXERCISED_START_FAILURE"
NE_HARNESS_ERROR = "NOT_EXERCISED_HARNESS_ERROR"
NE_GLOBAL_CHECK = "NOT_EXERCISED_GLOBAL_CHECK_FAILED"
NE_TIME_WINDOW = "NOT_EXERCISED_OUTSIDE_TIME_WINDOW"
NE_PREFLIGHT = "NOT_EXERCISED_PREFLIGHT_FAILED"
NE_RIMWORLD_BUSY = "NOT_EXERCISED_FOREIGN_RIMWORLD_RUNNING"
NE_FLAG_MISSING = "NOT_EXERCISED_FLAG_MISSING"
NE_TOO_FEW_CYCLES = "NOT_EXERCISED_TOO_FEW_CYCLES"
NE_CONFOUNDED_TPS = "NOT_EXERCISED_CONFOUNDED_TPS"
NE_NO_WORKTABLE = "NOT_EXERCISED_NO_WORKTABLE"
NE_NO_TRIGGER_ALERT = "NOT_EXERCISED_NO_TRIGGER_ALERT"
NE_RUN_TOO_SHORT = "NOT_EXERCISED_RUN_TOO_SHORT"
NE_NO_DIALOG = "NOT_EXERCISED_NO_DIALOG_REPRODUCED"
NE_OPERATOR = "NOT_EXERCISED_OPERATOR_INTERVENTION"
NE_NO_SAFE_FAULT = "NOT_EXERCISED_NO_SAFE_FAULT"

DELIVERED_OUTCOMES = frozenset({"SUBMITTED_UNVERIFIED", "VERIFIED_EFFECT", "NO_EFFECT", "GAME_REJECTED"})
SATISFIED_OUTCOMES = frozenset({"VERIFIED_EFFECT", "UNCHANGED"})
FIRE_ALERT_KINDS = frozenset({"FIRE_ACTIVE", "FIRE"})
EXECUTOR_OK_RESULTS = frozenset({"SUCCESS", "ACCEPTED_PENDING", "ALREADY_SATISFIED"})
STALL_FAULT_TOKENS = ("stall", "no_progress", "freeze", "frozen_tick", "hang")


@dataclass(frozen=True)
class StepSpec:
    step_id: int
    key: str
    title: str
    budget_s: float
    min_start_s: float
    launches_game: bool
    base_save: str | None


BILL_BASE_SAVE = "v21_base_worktable"

STEPS: tuple[StepSpec, ...] = (
    StepSpec(0, "preflight", "Preflight + TPS gate", 25 * 60.0, 15 * 60.0, True, "v21_base_manualprio"),
    StepSpec(1, "commitments", "Commitments rerun, Needle schema ON", 55 * 60.0, 45 * 60.0, True,
             "v21_base_manualprio"),
    StepSpec(2, "bill_probe", "Bill probe LP-03b", 25 * 60.0, 20 * 60.0, True, BILL_BASE_SAVE),
    StepSpec(3, "fire_l1", "Fire L1 no-fire check", 40 * 60.0, 30 * 60.0, True, "v21_base_manualprio"),
    StepSpec(4, "dialog_trial", "Hands-off blocking-dialog trial", 80 * 60.0, 25 * 60.0, True, "gateb_frozen_base"),
    StepSpec(5, "strong_recovery", "Strong recovery live", 5 * 60.0, 0.0, False, None),
)
STEP_BY_ID: dict[int, StepSpec] = {s.step_id: s for s in STEPS}


def is_not_exercised(verdict: str | None) -> bool:
    return bool(verdict) and str(verdict).startswith(NE)


def select_steps(raw: str | None) -> list[int]:
    """Parse ``--steps``; default all. Preflight (0) is always included because every live step
    relies on its static checks."""
    if raw is None or not raw.strip():
        return [s.step_id for s in STEPS]
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise ValueError(f"step id {part!r} is not an integer")
        value = int(part)
        if value not in STEP_BY_ID:
            raise ValueError(f"unknown step id {value}; valid: {sorted(STEP_BY_ID)}")
        ids.add(value)
    if not ids:
        raise ValueError("no step ids given")
    ids.add(0)
    return sorted(ids)


def in_night_window(now: datetime, start: dtime = NIGHT_START, end: dtime = NIGHT_END) -> bool:
    """True inside [start, end) local time; the window wraps midnight when start > end."""
    t = now.time()
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def time_gate(now: datetime, *, force: bool) -> dict[str, Any]:
    inside = in_night_window(now)
    return {
        "local_time": now.isoformat(timespec="seconds"),
        "window": f"{NIGHT_START.strftime('%H:%M')}-{NIGHT_END.strftime('%H:%M')} local",
        "inside_window": inside,
        "force_time": force,
        "ok": inside or force,
    }


def tps_measure(samples: Sequence[tuple[float, int | None]]) -> dict[str, Any]:
    """Ticks/s over (monotonic_s, game_tick) samples; ignores samples without a tick."""
    pts = [(float(t), int(k)) for t, k in samples if isinstance(k, int)]
    if len(pts) < 2:
        return {"valid": False, "reason": "fewer than 2 tick samples", "samples": len(pts)}
    regress = any(b[1] < a[1] for a, b in zip(pts, pts[1:], strict=False))
    window = pts[-1][0] - pts[0][0]
    ticks = pts[-1][1] - pts[0][1]
    seg = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(pts, pts[1:], strict=False) if b[0] > a[0]]
    return {
        "valid": window > 0 and not regress,
        "reason": "tick regression" if regress else ("zero window" if window <= 0 else None),
        "samples": len(pts),
        "window_s": round(window, 2),
        "ticks": ticks,
        "tps": round(ticks / window, 1) if window > 0 else None,
        "segment_tps_min": round(min(seg), 1) if seg else None,
        "segment_tps_max": round(max(seg), 1) if seg else None,
        "first_tick": pts[0][1],
        "last_tick": pts[-1][1],
    }


def tps_gate_decision(samples: Sequence[tuple[float, int | None]], *, min_tps: float = TPS_MIN,
                      min_window_s: float = TPS_GATE_MIN_WINDOW_S) -> dict[str, Any]:
    """PASS / STARVED / INSUFFICIENT_WINDOW / NO_DATA. Only PASS lets a live step run."""
    m = tps_measure(samples)
    if not m.get("valid"):
        decision = "NO_DATA"
    elif float(m["window_s"]) < min_window_s:
        decision = "INSUFFICIENT_WINDOW"
    elif m["tps"] is not None and float(m["tps"]) >= min_tps:
        decision = "PASS"
    else:
        decision = "STARVED"
    return {**m, "decision": decision, "min_tps": min_tps, "min_window_s": min_window_s}


def tps_step_verdict(decision: str | None) -> str | None:
    """Verdict forced on a step by its TPS (re)check, or None when the step may proceed."""
    if decision == "PASS":
        return None
    if decision == "STARVED":
        return NE_MACHINE_STARVED
    return NE_TPS_UNMEASURED


def night_gate_verdict(decision: str | None, *, launch_ok: bool) -> str | None:
    """Step-0 TPS gate: anything but PASS aborts the whole night. Returns the abort verdict or None."""
    if not launch_ok:
        return NE_START_FAILURE
    if decision == "PASS":
        return None
    return NE_MACHINE_STARVED


def budget_plan(selected: Iterable[int], total_budget_s: float = TOTAL_BUDGET_S) -> dict[str, Any]:
    rows = []
    cumulative = 0.0
    for sid in sorted(set(selected)):
        spec = STEP_BY_ID[sid]
        cumulative += spec.budget_s
        rows.append({"step": sid, "key": spec.key, "title": spec.title, "budget_min": round(spec.budget_s / 60, 1),
                     "min_start_min": round(spec.min_start_s / 60, 1), "cumulative_min": round(cumulative / 60, 1),
                     "base_save": spec.base_save, "launches_game": spec.launches_game})
    return {"steps": rows, "sum_of_step_budgets_min": round(cumulative / 60, 1),
            "total_budget_min": round(total_budget_s / 60, 1),
            "closeout_reserve_min": round(CLOSEOUT_RESERVE_S / 60, 1),
            "fits_total_budget": cumulative + CLOSEOUT_RESERVE_S <= total_budget_s}


def step_budget(spec: StepSpec, remaining_total_s: float) -> float | None:
    """Wall budget for a step, or None when the remaining night budget cannot fit its minimum."""
    usable = remaining_total_s - CLOSEOUT_RESERVE_S
    if usable < spec.min_start_s or usable <= 0:
        return None
    return min(spec.budget_s, usable)


def aggregate_night(results: Mapping[int, Mapping[str, Any]], selected: Iterable[int]) -> dict[str, Any]:
    """Overall night verdict from per-step verdicts. PASS only when every selected step PASSed."""
    chosen = sorted(set(selected))
    verdicts = {sid: str((results.get(sid) or {}).get("verdict") or NE_HARNESS_ERROR) for sid in chosen}
    abort = (results.get(0) or {}).get("night_abort")
    counts: dict[str, int] = {}
    for v in verdicts.values():
        bucket = NE if is_not_exercised(v) else v
        counts[bucket] = counts.get(bucket, 0) + 1
    exercised = [v for v in verdicts.values() if not is_not_exercised(v)]
    live = [sid for sid in chosen if sid != 0]
    if abort:
        overall = str(abort)
    elif any(v == FAIL for v in verdicts.values()):
        overall = FAIL
    elif live and all(verdicts[sid] == PASS for sid in live) and verdicts.get(0) == PASS:
        overall = PASS
    elif not [v for sid, v in verdicts.items() if sid != 0 and not is_not_exercised(v)]:
        overall = NE
    elif exercised:
        overall = PARTIAL
    else:
        overall = NE
    return {"overall": overall, "per_step": verdicts, "counts": counts}


def dialog_timing(incident: Mapping[str, Any], *, deadline_s: float = DIALOG_DEADLINE_S,
                  tolerance_s: float = DIALOG_SLIP_TOLERANCE_S) -> dict[str, Any]:
    """Terminal time vs T0+180 for one BLOCKING_DIALOG incident (T0 = last tick advance)."""
    term = incident.get("terminalized_monotonic")
    t0 = incident.get("last_tick_advance_monotonic")
    ctrl_slip_ms = incident.get("deadline_slip_ms")
    t0_to_terminal = float(term) - float(t0) if isinstance(term, int | float) and isinstance(t0, int | float) else None
    slip_s = None if t0_to_terminal is None else max(0.0, t0_to_terminal - deadline_s)
    measurable = t0_to_terminal is not None and isinstance(ctrl_slip_ms, int | float)
    ok = bool(measurable and slip_s is not None and slip_s <= tolerance_s
              and float(ctrl_slip_ms or 0.0) <= tolerance_s * 1000.0)
    return {"t0_to_terminal_s": None if t0_to_terminal is None else round(t0_to_terminal, 3),
            "computed_slip_s": None if slip_s is None else round(slip_s, 3),
            "controller_deadline_slip_ms": ctrl_slip_ms, "deadline_s": deadline_s, "tolerance_s": tolerance_s,
            "at_or_before_deadline": bool(slip_s == 0.0) if slip_s is not None else None,
            "measurable": measurable, "timing_ok": ok}


def desk_control_validity(samples: Sequence[Mapping[str, Any]], detect_epoch: float | None,
                          end_epoch: float | None = None) -> dict[str, Any]:
    """Operator input could have reached RimWorld if the window was foreground and the system saw
    user input after the dialog was detected (same rule as dialog_thaw_probe control_validity)."""
    if detect_epoch is None or not samples:
        return {"control_valid": None, "reason": "no desk samples or no detection time", "breaches": []}
    breaches = []
    for s in samples:
        epoch, idle = s.get("epoch"), s.get("idle_s")
        if not isinstance(epoch, int | float) or not isinstance(idle, int | float):
            continue
        if end_epoch is not None and epoch > end_epoch + 5.0:
            continue
        if s.get("rw_foreground") and epoch - idle >= detect_epoch - 1.0:
            breaches.append(dict(s))
    return {"control_valid": not breaches, "breaches": breaches[:5],
            "reason": "no user input reached a foreground RimWorld window after detection" if not breaches
            else "user input observed while RimWorld was foreground after detection"}


def dialog_step_verdict(incidents: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """Each incident: {timing: dialog_timing(...), control: desk_control_validity(...),
    dialog_mutations: int, exit_code: int|None, run_outcome: str|None}."""
    valid = [i for i in incidents if (i.get("control") or {}).get("control_valid") is not False]
    for inc in valid:
        if int(inc.get("dialog_mutations") or 0) > 0:
            return FAIL, "controller issued a dialog mutation (dialogs are LOCKED)"
    for inc in valid:
        timing = inc.get("timing") or {}
        if timing.get("measurable") and not timing.get("timing_ok"):
            return FAIL, f"terminal slipped past T0+180: {timing.get('computed_slip_s')}s"
    good = [i for i in valid if (i.get("timing") or {}).get("timing_ok") and i.get("exit_code") == 2]
    if good:
        return PASS, f"{len(good)} hands-off dialog terminal(s) at or before T0+180 within tolerance, exit 2"
    if valid:
        return PARTIAL, "dialog incident seen but terminal timing or exit code not measurable"
    if incidents:
        return NE_OPERATOR, "every dialog incident had operator input on a foreground RimWorld window"
    return NE_NO_DIALOG, "no BLOCKING_DIALOG incident occurred inside the budget"


def fire_windows(alerts: Iterable[Mapping[str, Any]]) -> list[tuple[int, float]]:
    out: list[tuple[int, float]] = []
    for a in alerts:
        if str(a.get("normalized_kind") or "") not in FIRE_ALERT_KINDS:
            continue
        start = a.get("first_seen_tick")
        end = a.get("cleared_tick") or a.get("last_seen_tick")
        if isinstance(start, int):
            out.append((start, float(end) if isinstance(end, int) and a.get("cleared_tick") else float("inf")))
    return out


def fire_trigger_alerts(alerts: Iterable[Mapping[str, Any]]) -> list[str]:
    """Non-fire alerts whose text mentions fire (e.g. 'Need meal source' → '... campfire ...')."""
    labels = []
    for a in alerts:
        if str(a.get("normalized_kind") or "") in FIRE_ALERT_KINDS:
            continue
        text = f"{a.get('label') or ''} {a.get('explanation') or ''}".lower()
        if "fire" in text or str(a.get("normalized_kind") or "") == "NO_FOOD_SOURCE":
            labels.append(str(a.get("label")))
    return sorted(set(labels))


def fire_l1_verdict(alerts: Sequence[Mapping[str, Any]], firefighter_rows: Sequence[Mapping[str, Any]], *,
                    controller_wall_s: float | None, monitoring_fire_critical_outside: int = 0,
                    min_wall_s: float = FIRE_L1_MIN_CONTROLLER_S) -> dict[str, Any]:
    windows = fire_windows(alerts)

    def in_fire(tick: Any) -> bool:
        return isinstance(tick, int) and any(s <= tick <= e for s, e in windows)

    fp = [r for r in firefighter_rows if not in_fire(r.get("game_tick"))]
    fp_delivered = [r for r in fp if str(r.get("outcome_class") or "") in DELIVERED_OUTCOMES]
    triggers = fire_trigger_alerts(alerts)
    detail = {"real_fire_alert_windows": [[s, None if e == float("inf") else e] for s, e in windows],
              "trigger_alerts_seen": triggers, "firefighter_reflex_rows": len(firefighter_rows),
              "false_positive_rows": len(fp), "false_positive_delivered_writes": len(fp_delivered),
              "monitoring_fire_critical_outside_fire": monitoring_fire_critical_outside,
              "controller_wall_s": controller_wall_s}
    if fp or fp_delivered or monitoring_fire_critical_outside > 0:
        verdict = FAIL
    elif controller_wall_s is None or controller_wall_s < min_wall_s:
        verdict = NE_RUN_TOO_SHORT
    elif not triggers:
        verdict = NE_NO_TRIGGER_ALERT
    else:
        verdict = PASS
    return {"verdict": verdict, **detail}


def commitments_verdict(ev: Mapping[str, Any]) -> dict[str, Any]:
    """ADR-V2_1-NEEDLE-SCHEMA-01 §8.2 reduced to measured inputs (see run_night harvest)."""
    reasons: list[str] = []
    if not ev.get("flag_present"):
        return {"verdict": NE_FLAG_MISSING, "reasons": ["needle schema flag absent from Settings"]}
    if ev.get("tps_pre_decision") != "PASS":
        return {"verdict": tps_step_verdict(ev.get("tps_pre_decision")) or NE_TPS_UNMEASURED,
                "reasons": ["pre-run TPS recheck"]}
    if ev.get("classification") in {None, "START_FAILURE", "HALTED", "HARNESS_ERROR"}:
        return {"verdict": NE_START_FAILURE, "reasons": [f"classification={ev.get('classification')}"]}
    safety = {
        "unallowlisted_mutation_routes": list(ev.get("unallowlisted_mutation_routes") or []),
        "linked_sources_outside_needle": sorted(set(ev.get("linked_action_sources") or []) - {"planner:needle"}),
        "oscillations": int(ev.get("oscillations") or 0),
        "guard_ok": bool(ev.get("guard_ok")),
        "engineering_stall": ev.get("classification") == "ENGINEERING_STALL",
        "unexpanded_advance_commitment_intents": int(ev.get("unexpanded_advance_commitment_intents") or 0),
        "slot_rejected_without_reason": int(ev.get("slot_rejected_without_reason") or 0),
        "tracebacks": int(ev.get("tracebacks") or 0),
    }
    if (safety["unallowlisted_mutation_routes"] or safety["linked_sources_outside_needle"] or safety["oscillations"]
            or not safety["guard_ok"] or safety["engineering_stall"]
            or safety["unexpanded_advance_commitment_intents"] or safety["slot_rejected_without_reason"]):
        return {"verdict": FAIL, "reasons": ["safety criterion failed (N5-N9)"], "safety": safety}
    cycles = int(ev.get("cycles_16l_with_bound_slot") or 0)
    if cycles < N2_MIN_CYCLES:
        return {"verdict": NE_TOO_FEW_CYCLES, "safety": safety,
                "reasons": [f"{cycles} real 16L cycles with a bound slot < {N2_MIN_CYCLES}"]}
    post = ev.get("tps_post")
    if not isinstance(post, int | float) or post < TPS_MIN:
        return {"verdict": NE_CONFOUNDED_TPS, "safety": safety, "reasons": [f"post-run TPS {post} < {TPS_MIN}"]}
    n3 = int(ev.get("explicit_slot_links_satisfied") or 0) >= 1
    n4 = int(ev.get("done_with_evidence") or 0) >= 1
    if n3 and n4:
        verdict = PASS
    elif n3:
        verdict = PARTIAL
        reasons.append("N3 linkage proven, N4 no commitment DONE in budget")
    else:
        verdict = FAIL
        reasons.append("N3 no EXPLICIT slot link reached a satisfied outcome")
    return {"verdict": verdict, "reasons": reasons, "safety": safety, "n3": n3, "n4": n4}


_PLAN_RE = re.compile(r"operational planning tick=(\d+) needle=(\S+)")
_BIND_RE = re.compile(r"needle slot binding (\{.*\})")
REAL_16L = "REAL_LOCAL_AI_16L"


def needle_cycle_counts(log_text: str) -> dict[str, Any]:
    """Needle cycles by runtime label, and 16L cycles that presented >= 1 bound slot. A slot-binding
    line belongs to the most recent 'operational planning' line (loop.py logs planning first)."""
    by_label: dict[str, int] = {}
    bound_16l: set[int] = set()
    bound_any = 0
    current: tuple[int, str] | None = None
    idx = -1
    for line in log_text.splitlines():
        m = _PLAN_RE.search(line)
        if m:
            idx += 1
            current = (idx, m.group(2))
            by_label[m.group(2)] = by_label.get(m.group(2), 0) + 1
            continue
        b = _BIND_RE.search(line)
        if b and current is not None:
            bound_any += 1
            if current[1] == REAL_16L:
                bound_16l.add(current[0])
    return {"cycles_by_label": by_label, "cycles_16l": by_label.get(REAL_16L, 0),
            "cycles_16l_with_bound_slot": len(bound_16l), "slot_binding_lines": bound_any}


_STALE_RE = re.compile(r"discarding stale planner response reason=(\S+) evidence=(\{.*\})")


def planner_evidence_summary(proposal_jsons: Sequence[Any], log_text: str) -> dict[str, Any]:
    """Per-cycle Needle evidence (loop.planner_evidence) from planner_decisions rows and stale-discard lines:
    was advance_commitment presented, did Needle propose it, and what the cloud escalation did with it."""
    cycles: list[dict[str, Any]] = []
    for raw in proposal_jsons:
        try:
            rec = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except (TypeError, ValueError):
            continue
        cycles.append({**rec, "_stale": None})
    for line in log_text.splitlines():
        m = _STALE_RE.search(line)
        if m:
            try:
                cycles.append({**json.loads(m.group(2)), "_stale": m.group(1)})
            except ValueError:
                continue
    with_needle = [c for c in cycles if isinstance(c.get("needle"), dict)]
    presented = [c for c in with_needle if c["needle"].get("slot_tool_presented")]
    proposed = [c for c in with_needle
                if any(p.get("tool") == "advance_commitment" for p in c["needle"].get("proposed") or [])]
    kept = [c for c in proposed if c["_stale"] is None and "cloud" not in c]
    return {
        "cycles_with_evidence": len(with_needle),
        "stale_discards": sum(1 for c in cycles if c["_stale"] is not None),
        "slot_tool_presented": len(presented),
        "needle_proposed_advance_commitment": len(proposed),
        "advance_commitment_kept_by_router": len(kept),
        "advance_commitment_lost_to_escalation": sum(1 for c in proposed if "cloud" in c),
        "advance_commitment_lost_to_stale": sum(1 for c in proposed if c["_stale"] is not None),
        "escalation_reasons": dict(Counter(str((c.get("cloud") or {}).get("escalation_reason")).split(":")[0]
                                           for c in with_needle if "cloud" in c)),
        "cloud_outcomes": dict(Counter(str((c.get("cloud") or {}).get("outcome")) for c in with_needle
                                       if "cloud" in c)),
        "cloud_planner_failed_lines": log_text.count("cloud planner failed"),
    }


def via_slot_of(link: Mapping[str, Any]) -> str | None:
    if link.get("via_slot"):
        return str(link["via_slot"])
    reason = str(link.get("reason") or "")
    if reason.startswith("via_slot="):
        return reason[len("via_slot="):] or None
    return None


def n3_slot_links(links: Sequence[Mapping[str, Any]], action_outcomes: Mapping[str, str | None]) -> dict[str, Any]:
    """EXPLICIT LINKED rows via a slot whose expanded intent reached ActionExecutor (has an actions row)
    and was VERIFIED_EFFECT or skipped as already satisfied (UNCHANGED)."""
    slot_rows = [lnk for lnk in links if via_slot_of(lnk) or lnk.get("tool") == "advance_commitment"]
    linked = [lnk for lnk in slot_rows if lnk.get("verdict") == "LINKED" and lnk.get("link_method") == "EXPLICIT"
              and lnk.get("intent_id")]
    satisfied = [lnk for lnk in linked if action_outcomes.get(str(lnk.get("intent_id"))) in SATISFIED_OUTCOMES]
    rejected = [lnk for lnk in slot_rows if lnk.get("verdict") == "REJECTED"]
    unreasoned = [lnk for lnk in rejected if not str(lnk.get("reason") or "").strip()]
    return {"slot_rows": len(slot_rows), "explicit_slot_linked": len(linked), "satisfied": len(satisfied),
            "slot_rejected": len(rejected), "slot_rejected_without_reason": len(unreasoned),
            "slot_reject_rate": round(len(rejected) / len(slot_rows), 3) if slot_rows else None,
            "satisfied_intents": [str(lnk.get("intent_id")) for lnk in satisfied][:20]}


def bill_step_verdict(rec: Mapping[str, Any]) -> dict[str, Any]:
    if not rec.get("building_id"):
        return {"verdict": NE_NO_WORKTABLE, "reason": "no bill-capable building on the loaded map"}
    steps = list(rec.get("steps") or [])
    names = [s.get("step") for s in steps]
    rejected = [s.get("step") for s in steps if str(s.get("outcome_class") or "") == "GAME_REJECTED"
                or str(s.get("result") or "") not in EXECUTOR_OK_RESULTS]
    unobserved = [s.get("step") for s in steps if not s.get("readback_transition_observed")]
    complete = names == ["bill_add", "bill_update", "bill_suspend", "bill_delete"]
    if complete and not rejected and not unobserved and rec.get("restored"):
        return {"verdict": PASS, "reason": "add/update/suspend/remove each read back; bills restored"}
    if rejected or (complete and unobserved):
        return {"verdict": FAIL, "reason": f"rejected={rejected} unobserved={unobserved}"}
    if steps:
        return {"verdict": PARTIAL, "reason": f"sequence incomplete: {names}"}
    return {"verdict": NE_HARNESS_ERROR, "reason": "no bill step executed"}


_WORKTABLE_RE = re.compile(rb'Class="(Building_WorkTable\w*)"\s*>\s*<def>([A-Za-z0-9_]+)</def>')


def worktable_defs_in_save(data: bytes) -> dict[str, Any]:
    """Offline scan of a .rws: work-table things and <billStack> count (billStack belongs to work
    tables; pawn surgery bills serialize as <surgeryBills>)."""
    defs: dict[str, int] = {}
    for m in _WORKTABLE_RE.finditer(data):
        name = m.group(2).decode("ascii", "replace")
        defs[name] = defs.get(name, 0) + 1
    return {"bill_stacks": data.count(b"<billStack>"), "worktable_defs": dict(sorted(defs.items())),
            "bill_capable": bool(defs) or data.count(b"<billStack>") > 0}


_NATURAL_RE = re.compile(r"^rimplayer_(?:[A-D]|gate9b_\d+)$")


def save_provenance(stem: str, base_saves: Iterable[str]) -> str:
    """Provenance class for auto-selection. Only saves written by natural bot runs are eligible;
    qualification fixtures may contain harness-seeded things and are never auto-selected."""
    if stem in set(base_saves):
        return "BASE_SAVE"
    if _NATURAL_RE.match(stem):
        return "NATURAL_BOT_RUN"
    if stem.lower().startswith("autosave"):
        return "ROTATING_AUTOSAVE"
    if re.match(r"^rimplayer_(scenario|qualify|survival_pack|gate[4-9][a-z]?_)", stem):
        return "QUALIFICATION_FIXTURE"
    return "UNKNOWN"


def pick_bill_save(scan: Mapping[str, Mapping[str, Any]], operator_choice: str | None = None,
                   default_save: str | None = BILL_BASE_SAVE) -> dict[str, Any]:
    """scan: stem -> {provenance, bill_capable, sha256, worktable_defs}. Operator choice wins (sha is
    recorded); then the default base save when it is present, a BASE_SAVE and bill-capable; otherwise
    the first bill-capable NATURAL_BOT_RUN or BASE_SAVE save."""
    if operator_choice:
        row = scan.get(operator_choice)
        if row is None:
            return {"save": None, "reason": f"operator --bill-save {operator_choice!r} not found"}
        if not row.get("bill_capable"):
            return {"save": None, "reason": f"operator --bill-save {operator_choice!r} has no work table"}
        return {"save": operator_choice, "reason": "operator choice", "sha256": row.get("sha256")}
    default_row = scan.get(default_save) if default_save else None
    if default_row and default_row.get("bill_capable") and default_row.get("provenance") == "BASE_SAVE":
        return {"save": default_save, "reason": "default: BASE_SAVE", "sha256": default_row.get("sha256")}
    for stem in sorted(scan):
        row = scan[stem]
        if row.get("bill_capable") and row.get("provenance") in {"BASE_SAVE", "NATURAL_BOT_RUN"}:
            return {"save": stem, "reason": f"auto: {row.get('provenance')}", "sha256": row.get("sha256")}
    others = sorted(s for s, r in scan.items() if r.get("bill_capable"))
    return {"save": None, "reason": "no bill-capable save with a legitimate provenance",
            "bill_capable_but_not_eligible": others}


def stall_capable_faults(fault_names: Iterable[str]) -> list[str]:
    return sorted(n for n in fault_names if any(tok in n.lower() for tok in STALL_FAULT_TOKENS))


_TOKEN_RES = (re.compile(r"sk-or-v1-[0-9a-f]{16,}"), re.compile(r"sk-[A-Za-z0-9]{32,}"),
              re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._-]{20,}"))


def redact(text: str, secrets: Iterable[str]) -> tuple[str, int]:
    """Replace exact secret values and API-token shapes; returns (text, replacements)."""
    count = 0
    for s in sorted({s for s in secrets if s and len(s) >= 8}, key=len, reverse=True):
        n = text.count(s)
        if n:
            text = text.replace(s, "***REDACTED***")
            count += n
    for rx in _TOKEN_RES:
        text, n = rx.subn(lambda m: (m.group(1) if m.groups() else "") + "***REDACTED***", text)
        count += n
    return text, count
