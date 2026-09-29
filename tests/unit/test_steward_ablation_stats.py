"""Offline checks of the Phase 3B ablation arithmetic (scripts/steward_3b/ablation_stats.py)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

PATH = Path(__file__).resolve().parents[2] / "scripts" / "steward_3b" / "ablation_stats.py"


@pytest.fixture(scope="module")
def S() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ablation_stats", PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ablation_stats"] = mod
    spec.loader.exec_module(mod)
    return mod


def _rec(pair: int, arm: str, *, censored: str | None = None, pop: tuple[int, int] = (2, 2), food: float = 5.0):
    return {"pair": pair, "arm": arm, "censored": censored,
            "metrics": {"pop_start": pop[0], "pop_end": pop[1], "food_colonist_days_end": food}}


def test_plan_example_reproduces_23_per_arm(S: ModuleType) -> None:
    assert S.n_two_proportions(0.4, 0.8) == 23


def test_paired_mean_n_grows_with_variance(S: ModuleType) -> None:
    assert S.n_paired_mean(2.75, 2.0) == 32
    assert S.n_paired_mean(2.75, 2.0, rho=0.5) < S.n_paired_mean(2.75, 2.0)


def test_abba_order(S: ModuleType) -> None:
    assert S.arm_order(1) == ("OFF", "ON")
    assert S.arm_order(2) == ("ON", "OFF")


def test_schedule_resumes_and_replaces_censored_once(S: ModuleType) -> None:
    assert S.next_slot([], 2) == (1, "OFF", 1)
    recs = [_rec(1, "OFF")]
    assert S.next_slot(recs, 2) == (1, "ON", 1)
    recs.append(_rec(1, "ON", censored="classification:ENGINEERING_STALL"))
    assert S.next_slot(recs, 2) == (1, "ON", 2)
    recs.append(_rec(1, "ON", censored="classification:CONTROLLER_CRASH"))
    assert S.next_slot(recs, 2) == (2, "ON", 1)
    recs += [_rec(2, "ON"), _rec(2, "OFF")]
    assert S.next_slot(recs, 2) is None


def test_censoring_rules(S: ModuleType) -> None:
    ok = {"classification": "COMPLETED_BUDGET", "metrics": {"dticks": 300_000, "pop_end": 2}}
    assert S.censor_reason(ok) is None
    assert S.censor_reason({**ok, "classification": "ENGINEERING_STALL"}).startswith("classification")
    assert S.censor_reason({**ok, "metrics": {"dticks": 1000, "pop_end": 2}}).startswith("short_horizon")
    wiped = {"classification": "CONTROLLER_CRASH", "metrics": {"dticks": 10, "pop_end": 0}}
    assert S.censor_reason(wiped) is None


def test_interim_is_partial_and_paired(S: ModuleType) -> None:
    recs = [_rec(1, "OFF", food=4.0), _rec(1, "ON", food=6.0, pop=(2, 1)), _rec(2, "ON", censored="x")]
    out = S.interim(recs, 10)
    assert out["status"] == "PARTIAL" and out["complete_pairs"] == 1
    assert out["paired_on_minus_off"]["food_colonist_days_end"]["mean"] == 2.0
    assert out["retention_discordance"]["off_only_retained"] == 1
    assert out["engineering_censored_total"] == 1
