from __future__ import annotations

import importlib.util
import sys
from datetime import datetime
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str = "logic") -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"night_run_{name}", ROOT / "scripts" / "night_run" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"night_run_{name}"] = module
    spec.loader.exec_module(module)
    return module


L = _load()
C = _load("common")


def _samples(tps: float, seconds: float, step: float = 5.0, start_tick: int = 1000) -> list[tuple[float, int]]:
    n = int(seconds // step) + 1
    return [(i * step, start_tick + int(round(i * step * tps))) for i in range(n)]


# --- TPS gate -----------------------------------------------------------------------------------------


def test_tps_gate_passes_at_speed3_rate() -> None:
    d = L.tps_gate_decision(_samples(360, 75))
    assert d["decision"] == "PASS"
    assert d["tps"] == pytest.approx(360, abs=1)


def test_tps_gate_starved_below_300() -> None:
    d = L.tps_gate_decision(_samples(46, 75))
    assert d["decision"] == "STARVED"
    assert L.night_gate_verdict(d["decision"], launch_ok=True) == L.NE_MACHINE_STARVED


def test_tps_gate_boundary_is_inclusive() -> None:
    assert L.tps_gate_decision(_samples(300, 60))["decision"] == "PASS"
    assert L.tps_gate_decision(_samples(299, 60))["decision"] == "STARVED"


def test_tps_gate_requires_60s_window() -> None:
    assert L.tps_gate_decision(_samples(720, 30))["decision"] == "INSUFFICIENT_WINDOW"
    assert L.night_gate_verdict("INSUFFICIENT_WINDOW", launch_ok=True) == L.NE_MACHINE_STARVED


def test_tps_gate_no_data_and_regression() -> None:
    assert L.tps_gate_decision([(0.0, None), (70.0, None)])["decision"] == "NO_DATA"
    assert L.tps_gate_decision([(0.0, 5000), (70.0, 100)])["decision"] == "NO_DATA"
    assert L.tps_gate_decision([])["decision"] == "NO_DATA"


def test_tps_gate_ignores_missing_ticks() -> None:
    s: list[tuple[float, int | None]] = list(_samples(400, 75))
    s[3] = (s[3][0], None)
    assert L.tps_gate_decision(s)["decision"] == "PASS"


def test_tps_step_verdict_mapping() -> None:
    assert L.tps_step_verdict("PASS") is None
    assert L.tps_step_verdict("STARVED") == L.NE_MACHINE_STARVED
    assert L.tps_step_verdict("NO_DATA") == L.NE_TPS_UNMEASURED
    assert L.night_gate_verdict("PASS", launch_ok=True) is None
    assert L.night_gate_verdict("PASS", launch_ok=False) == L.NE_START_FAILURE


# --- time window --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("hh", "mm", "inside"), [
    (21, 0, True), (23, 59, True), (0, 0, True), (5, 59, True), (6, 0, False), (12, 0, False), (20, 59, False),
])
def test_night_window_wraps_midnight(hh: int, mm: int, inside: bool) -> None:
    assert L.in_night_window(datetime(2026, 9, 29, hh, mm)) is inside


def test_time_gate_force_overrides() -> None:
    noon = datetime(2026, 9, 29, 12, 0)
    assert L.time_gate(noon, force=False)["ok"] is False
    g = L.time_gate(noon, force=True)
    assert g["ok"] is True and g["inside_window"] is False


# --- step selection / budgets -------------------------------------------------------------------------


def test_select_steps_default_all() -> None:
    assert L.select_steps(None) == [0, 1, 2, 3, 4, 5]
    assert L.select_steps("  ") == [0, 1, 2, 3, 4, 5]


def test_select_steps_always_includes_preflight_and_sorts() -> None:
    assert L.select_steps("3,1") == [0, 1, 3]
    assert L.select_steps("4, 4 ,0") == [0, 4]


@pytest.mark.parametrize("raw", ["7", "a", "1,-1", ","])
def test_select_steps_rejects_bad_input(raw: str) -> None:
    with pytest.raises(ValueError):
        L.select_steps(raw)


def test_budget_plan_fits_four_hours() -> None:
    plan = L.budget_plan(L.select_steps(None))
    assert plan["fits_total_budget"] is True
    assert plan["sum_of_step_budgets_min"] <= 240 - 5


def test_step_budget_respects_remaining_and_minimum() -> None:
    spec = L.STEP_BY_ID[1]
    assert L.step_budget(spec, 10_000.0) == spec.budget_s
    assert L.step_budget(spec, spec.min_start_s + L.CLOSEOUT_RESERVE_S + 1) == pytest.approx(spec.min_start_s + 1)
    assert L.step_budget(spec, spec.min_start_s) is None


# --- verdict aggregation ------------------------------------------------------------------------------


def _res(**verdicts: str) -> dict[int, dict[str, str]]:
    return {int(k[1:]): {"verdict": v} for k, v in verdicts.items()}


def test_aggregate_all_pass() -> None:
    r = _res(s0=L.PASS, s1=L.PASS, s3=L.PASS)
    assert L.aggregate_night(r, [0, 1, 3])["overall"] == L.PASS


def test_aggregate_any_fail_wins() -> None:
    r = _res(s0=L.PASS, s1=L.PASS, s3=L.FAIL, s5=L.NE_NO_SAFE_FAULT)
    assert L.aggregate_night(r, [0, 1, 3, 5])["overall"] == L.FAIL


def test_aggregate_mixed_is_partial() -> None:
    r = _res(s0=L.PASS, s1=L.PARTIAL, s2=L.NE_NO_WORKTABLE, s3=L.PASS)
    agg = L.aggregate_night(r, [0, 1, 2, 3])
    assert agg["overall"] == L.PARTIAL
    assert agg["counts"][L.NE] == 1


def test_aggregate_nothing_exercised() -> None:
    r = _res(s0=L.NE_DRY_RUN, s1=L.NE_DRY_RUN, s5=L.NE_NO_SAFE_FAULT)
    assert L.aggregate_night(r, [0, 1, 5])["overall"] == L.NE


def test_aggregate_starved_night_abort() -> None:
    r = {0: {"verdict": L.NE_MACHINE_STARVED, "night_abort": L.NE_MACHINE_STARVED},
         1: {"verdict": L.NE_MACHINE_STARVED}}
    assert L.aggregate_night(r, [0, 1])["overall"] == L.NE_MACHINE_STARVED


def test_aggregate_missing_result_is_harness_error_not_pass() -> None:
    agg = L.aggregate_night({0: {"verdict": L.PASS}}, [0, 1])
    assert agg["per_step"][1] == L.NE_HARNESS_ERROR
    assert agg["overall"] == L.NE


# --- dialog -------------------------------------------------------------------------------------------


def _inc(t0: float, term: float, slip_ms: float = 0.0) -> dict[str, float]:
    return {"last_tick_advance_monotonic": t0, "terminalized_monotonic": term, "deadline_slip_ms": slip_ms}


def test_dialog_timing_within_tolerance() -> None:
    t = L.dialog_timing(_inc(1000.0, 1180.8, 800.0))
    assert t["timing_ok"] is True and t["computed_slip_s"] == pytest.approx(0.8)
    assert L.dialog_timing(_inc(1000.0, 1178.4))["at_or_before_deadline"] is True


def test_dialog_timing_overrun_fails() -> None:
    assert L.dialog_timing(_inc(1000.0, 1182.64, 2640.0))["timing_ok"] is False


def test_dialog_verdicts() -> None:
    ok = {"timing": L.dialog_timing(_inc(0.0, 179.0)), "control": {"control_valid": True},
          "dialog_mutations": 0, "exit_code": 2}
    assert L.dialog_step_verdict([ok])[0] == L.PASS
    assert L.dialog_step_verdict([{**ok, "dialog_mutations": 1}])[0] == L.FAIL
    late = {**ok, "timing": L.dialog_timing(_inc(0.0, 182.1, 2100.0))}
    assert L.dialog_step_verdict([late])[0] == L.FAIL
    touched = {**ok, "control": {"control_valid": False}}
    assert L.dialog_step_verdict([touched])[0] == L.NE_OPERATOR
    assert L.dialog_step_verdict([])[0] == L.NE_NO_DIALOG
    assert L.dialog_step_verdict([{**ok, "exit_code": 0}])[0] == L.PARTIAL


def test_desk_control_validity() -> None:
    idle = [{"epoch": 1000.0 + i * 10, "idle_s": 500.0 + i * 10, "rw_foreground": True} for i in range(10)]
    assert L.desk_control_validity(idle, 1000.0)["control_valid"] is True
    touched = [*idle, {"epoch": 1100.0, "idle_s": 2.0, "rw_foreground": True}]
    assert L.desk_control_validity(touched, 1000.0)["control_valid"] is False
    background = [{"epoch": 1100.0, "idle_s": 2.0, "rw_foreground": False}]
    assert L.desk_control_validity(background, 1000.0)["control_valid"] is True
    assert L.desk_control_validity([], 1000.0)["control_valid"] is None


# --- fire L1 ------------------------------------------------------------------------------------------

MEAL = {"label": "Need meal source", "normalized_kind": "NO_FOOD_SOURCE",
        "explanation": "Build a stove, campfire, or nutrient dispenser.", "first_seen_tick": 100}
FIRE = {"label": "Fire", "normalized_kind": "FIRE_ACTIVE", "first_seen_tick": 5000, "cleared_tick": 6000}


def test_fire_l1_pass_and_not_exercised() -> None:
    assert L.fire_l1_verdict([MEAL], [], controller_wall_s=1200)["verdict"] == L.PASS
    assert L.fire_l1_verdict([], [], controller_wall_s=1200)["verdict"] == L.NE_NO_TRIGGER_ALERT
    assert L.fire_l1_verdict([MEAL], [], controller_wall_s=100)["verdict"] == L.NE_RUN_TOO_SHORT


def test_fire_l1_false_positive_fails() -> None:
    row = {"game_tick": 200, "outcome_class": "VERIFIED_EFFECT"}
    v = L.fire_l1_verdict([MEAL], [row], controller_wall_s=1200)
    assert v["verdict"] == L.FAIL and v["false_positive_delivered_writes"] == 1
    assert L.fire_l1_verdict([MEAL], [], controller_wall_s=1200,
                             monitoring_fire_critical_outside=1)["verdict"] == L.FAIL


def test_fire_l1_real_fire_rows_are_not_false_positives() -> None:
    row = {"game_tick": 5500, "outcome_class": "VERIFIED_EFFECT"}
    assert L.fire_l1_verdict([MEAL, FIRE], [row], controller_wall_s=1200)["verdict"] == L.PASS


# --- commitments --------------------------------------------------------------------------------------

GOOD = {"flag_present": True, "tps_pre_decision": "PASS", "classification": "COMPLETED_BUDGET",
        "guard_ok": True, "cycles_16l_with_bound_slot": 7, "tps_post": 350.0,
        "explicit_slot_links_satisfied": 1, "done_with_evidence": 1}


def test_commitments_verdicts() -> None:
    assert L.commitments_verdict(GOOD)["verdict"] == L.PASS
    assert L.commitments_verdict({**GOOD, "done_with_evidence": 0})["verdict"] == L.PARTIAL
    assert L.commitments_verdict({**GOOD, "explicit_slot_links_satisfied": 0})["verdict"] == L.FAIL
    assert L.commitments_verdict({**GOOD, "cycles_16l_with_bound_slot": 5})["verdict"] == L.NE_TOO_FEW_CYCLES
    assert L.commitments_verdict({**GOOD, "tps_post": 46.0})["verdict"] == L.NE_CONFOUNDED_TPS
    assert L.commitments_verdict({**GOOD, "flag_present": False})["verdict"] == L.NE_FLAG_MISSING
    assert L.commitments_verdict({**GOOD, "tps_pre_decision": "STARVED"})["verdict"] == L.NE_MACHINE_STARVED
    assert L.commitments_verdict({**GOOD, "oscillations": 1})["verdict"] == L.FAIL
    assert L.commitments_verdict({**GOOD, "unexpanded_advance_commitment_intents": 1})["verdict"] == L.FAIL
    assert L.commitments_verdict({**GOOD, "linked_action_sources": ["reflexes"]})["verdict"] == L.FAIL


def test_needle_cycle_counts_attributes_binding_to_preceding_cycle() -> None:
    log = "\n".join([
        "x operational planning tick=10 needle=REAL_LOCAL_AI_16L reason=A (async, no pause)",
        'x needle slot binding {"cycle": 1, "slots": {"T1": {}}}',
        "x operational planning tick=20 needle=HEURISTIC_FALLBACK reason=B (async, no pause)",
        'x needle slot binding {"cycle": 2, "slots": {"T1": {}}}',
        "x operational planning tick=30 needle=REAL_LOCAL_AI_16L reason=C (async, no pause)",
    ])
    c = L.needle_cycle_counts(log)
    assert c["cycles_16l"] == 2
    assert c["cycles_16l_with_bound_slot"] == 1
    assert c["slot_binding_lines"] == 2


def test_n3_slot_links() -> None:
    links = [
        {"verdict": "LINKED", "link_method": "EXPLICIT", "intent_id": "a", "reason": "via_slot=T1"},
        {"verdict": "LINKED", "link_method": "PATH_MATCH", "intent_id": "b", "reason": ""},
        {"verdict": "REJECTED", "link_method": "EXPLICIT", "tool": "advance_commitment", "reason": "unknown"},
    ]
    n3 = L.n3_slot_links(links, {"a": "UNCHANGED", "b": "VERIFIED_EFFECT"})
    assert n3["explicit_slot_linked"] == 1 and n3["satisfied"] == 1
    assert n3["slot_rejected"] == 1 and n3["slot_rejected_without_reason"] == 0


# --- bill / saves / redaction -------------------------------------------------------------------------


def test_bill_verdicts() -> None:
    assert L.bill_step_verdict({})["verdict"] == L.NE_NO_WORKTABLE
    steps = [{"step": s, "result": "SUCCESS", "outcome_class": "SUBMITTED_UNVERIFIED",
              "readback_transition_observed": True}
             for s in ("bill_add", "bill_update", "bill_suspend", "bill_delete")]
    assert L.bill_step_verdict({"building_id": 5, "steps": steps, "restored": True})["verdict"] == L.PASS
    rej = [*steps[:1], {**steps[1], "outcome_class": "GAME_REJECTED", "result": "REJECTED"}]
    assert L.bill_step_verdict({"building_id": 5, "steps": rej})["verdict"] == L.FAIL
    assert L.bill_step_verdict({"building_id": 5, "steps": steps[:2]})["verdict"] == L.PARTIAL


def test_worktable_scan_and_provenance() -> None:
    save = (b'<thing Class="Building_WorkTable_HeatPush"><def>FueledStove</def></thing>'
            b'<thing Class="Building_WorkTable">\n<def>TableButcher</def><billStack></billStack></thing>')
    scan = L.worktable_defs_in_save(save)
    assert scan["bill_capable"] and scan["worktable_defs"] == {"FueledStove": 1, "TableButcher": 1}
    assert not L.worktable_defs_in_save(b"<thing Class=\"Building\"><def>Wall</def></thing>")["bill_capable"]
    bases = {"v21_base_manualprio"}
    assert L.save_provenance("v21_base_manualprio", bases) == "BASE_SAVE"
    assert L.save_provenance("rimplayer_B", bases) == "NATURAL_BOT_RUN"
    assert L.save_provenance("rimplayer_gate9b_03", bases) == "NATURAL_BOT_RUN"
    assert L.save_provenance("rimplayer_scenario_fire_baseline", bases) == "QUALIFICATION_FIXTURE"
    assert L.save_provenance("Autosave-2", bases) == "ROTATING_AUTOSAVE"


def test_pick_bill_save_only_legit_provenance() -> None:
    scan = {"rimplayer_scenario_x": {"provenance": "QUALIFICATION_FIXTURE", "bill_capable": True},
            "rimplayer_A": {"provenance": "NATURAL_BOT_RUN", "bill_capable": False}}
    assert L.pick_bill_save(scan)["save"] is None
    scan["rimplayer_B"] = {"provenance": "NATURAL_BOT_RUN", "bill_capable": True, "sha256": "x"}
    assert L.pick_bill_save(scan)["save"] == "rimplayer_B"
    assert L.pick_bill_save(scan, "rimplayer_scenario_x")["save"] == "rimplayer_scenario_x"
    assert L.pick_bill_save(scan, "rimplayer_A")["save"] is None


def test_bill_step_defaults_to_worktable_base_save() -> None:
    assert L.BILL_BASE_SAVE == "v21_base_worktable"
    assert L.STEP_BY_ID[2].base_save == L.BILL_BASE_SAVE
    assert C.BASE_SAVES[L.BILL_BASE_SAVE] == "e37febb67d5118d07e4e550322ee7d2994c7d54946338c18cf5c9d8a2d1c2f12"
    assert f"{L.BILL_BASE_SAVE}.rws" in C.PROTECTED_SAVES
    with pytest.raises(RuntimeError):
        C.assert_disposable_name(L.BILL_BASE_SAVE)
    scan = {"rimplayer_B": {"provenance": "NATURAL_BOT_RUN", "bill_capable": True, "sha256": "b"},
            "v21_base_worktable": {"provenance": L.save_provenance("v21_base_worktable", C.BASE_SAVES),
                                   "bill_capable": True, "sha256": "w"}}
    pick = L.pick_bill_save(scan)
    assert pick == {"save": "v21_base_worktable", "reason": "default: BASE_SAVE", "sha256": "w"}
    assert L.pick_bill_save(scan, "rimplayer_B")["save"] == "rimplayer_B"
    scan["v21_base_worktable"]["bill_capable"] = False
    assert L.pick_bill_save(scan)["save"] == "rimplayer_B"
    del scan["v21_base_worktable"]
    assert L.pick_bill_save(scan)["save"] == "rimplayer_B"
    assert L.pick_bill_save(scan, default_save=None)["save"] == "rimplayer_B"


def test_redact_exact_and_token_shapes() -> None:
    text = "key=supersecretvalue123 or sk-or-v1-" + "a" * 40 + " Bearer abcdefghijklmnopqrstuvwxyz"
    out, n = L.redact(text, ["supersecretvalue123"])
    assert "supersecretvalue123" not in out and "sk-or-v1-aaaa" not in out and "abcdefghijklmnop" not in out
    assert n == 3
