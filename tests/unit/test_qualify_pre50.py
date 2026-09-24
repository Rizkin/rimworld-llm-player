"""Offline tests for ``python -m rimplayer qualify pre50`` (P50-05)."""

from __future__ import annotations

from pathlib import Path

from rimplayer.qualification.pre50 import (
    check_hard_gate,
    run_pre50_checks,
)
from rimplayer.qualification.soak.lock import pre50_ready_flag


def test_hard_gate_requires_p50_01_to_04() -> None:
    fail = check_hard_gate({"p50": {"P50_01": "PENDING"}})
    assert fail["status"] == "FAIL"
    ok = check_hard_gate(
        {
            "p50": {
                "P50_01": "LIVE_PASS",
                "P50_02": "OFFLINE_PASS_TIER2_NOT_RUN",
                "P50_03": "LIVE_PASS",
                "P50_04": "LIVE_PASS",
            }
        }
    )
    assert ok["status"] == "PASS"


def test_pre50_writes_report_consumed_by_lock(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # lock.pre50_ready_flag reads artifacts_dir/pre50/PRE50_READINESS_REPORT.md
    pre50_dir = tmp_path / "pre50"
    pre50_dir.mkdir(parents=True)
    from rimplayer.qualification import pre50 as mod

    monkeypatch.setattr(mod, "ARTIFACT_DIR", pre50_dir)
    monkeypatch.setattr(mod, "REPORT_PATH", pre50_dir / "PRE50_READINESS_REPORT.md")
    monkeypatch.setattr(mod, "SUMMARY_JSON", pre50_dir / "PRE50_CHECK_SUMMARY.json")
    real_frozen = Path("artifacts/pre50/FROZEN.json")
    monkeypatch.setattr(mod, "FROZEN_PATH", real_frozen)
    summary = run_pre50_checks()
    assert (pre50_dir / "PRE50_READINESS_REPORT.md").is_file()
    flag = pre50_ready_flag(tmp_path)
    assert flag == summary["PRE50_READY"]
    text = (pre50_dir / "PRE50_READINESS_REPORT.md").read_text(encoding="utf-8")
    assert "PRE50_READY=" in text
    assert "Do not write" in text or "soak50_lock" in text.lower()
