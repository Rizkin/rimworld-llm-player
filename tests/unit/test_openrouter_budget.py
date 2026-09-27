"""Durable OpenRouter overnight budget guard tests."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from rimplayer.openrouter_budget import (
    OPENROUTER_BUDGET_UNCERTAIN_STOP_USD,
    OPENROUTER_BUDGET_WARNING_USD,
    OPENROUTER_OVERNIGHT_BUDGET_USD,
    admit_openrouter_call,
    budget_snapshot,
    durable_spend_usd,
    estimate_call_cost,
)


def _init_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute(
        """
        CREATE TABLE council_cycles (
            run_id TEXT,
            usage_json TEXT,
            call_record_json TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def _insert(path: Path, *, reported: float | None, tokens: tuple[int, int] | None = None) -> None:
    usage = {
        "reported_cost_usd": reported,
        "input_tokens": None if tokens is None else tokens[0],
        "output_tokens": None if tokens is None else tokens[1],
        "total_tokens": None if tokens is None else tokens[0] + tokens[1],
        "requested_model": "qwen/qwen3.7-flash",
    }
    call = {
        "provider_success": True,
        "reported_cost_usd": reported,
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "total_tokens": usage["total_tokens"],
        "model": "qwen/qwen3.7-flash",
    }
    conn = sqlite3.connect(str(path))
    conn.execute(
        "INSERT INTO council_cycles(run_id, usage_json, call_record_json) VALUES (?,?,?)",
        ("run-a", json.dumps(usage), json.dumps(call)),
    )
    conn.commit()
    conn.close()


def test_unknown_cost_never_zero() -> None:
    cost = estimate_call_cost(
        reported_cost_usd=None,
        input_tokens=None,
        output_tokens=None,
        model="qwen/qwen3.7-flash",
    )
    assert cost.usd > 0
    assert cost.method == "unknown_nonzero"


def test_restart_durable_accumulation(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite3"
    _init_db(db)
    _insert(db, reported=0.50)
    first = durable_spend_usd(db)
    assert first["tracked_spend"] == 0.50
    assert first["calls"] == 1
    # Simulate process restart: new query, same DB.
    _insert(db, reported=0.25)
    second = durable_spend_usd(db)
    assert second["tracked_spend"] == 0.75
    assert second["calls"] == 2
    assert second["reported_spend"] == 0.75


def test_soft_warning_and_hard_block(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite3"
    _init_db(db)
    _insert(db, reported=OPENROUTER_BUDGET_WARNING_USD)
    decision = admit_openrouter_call(db_path=db, model="qwen/qwen3.7-flash")
    assert decision.soft_warning is True
    assert decision.allowed is True
    assert decision.state == "WARNING"

    # Push past ceiling with next-call bound.
    _insert(db, reported=OPENROUTER_OVERNIGHT_BUDGET_USD - 0.01)
    blocked = admit_openrouter_call(db_path=db, model="qwen/qwen3.7-flash")
    assert blocked.allowed is False
    assert blocked.reason == "OPENROUTER_BUDGET_BLOCKED"


def test_uncertain_cost_stop_at_5_50(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite3"
    _init_db(db)
    _insert(db, reported=OPENROUTER_BUDGET_UNCERTAIN_STOP_USD)
    decision = admit_openrouter_call(
        db_path=db,
        model="qwen/qwen3.7-flash",
        known_next_bound=None,
    )
    assert decision.allowed is False
    assert decision.state == "UNCERTAIN_COST_STOP"


def test_precise_bound_may_approach_ceiling(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite3"
    _init_db(db)
    _insert(db, reported=5.90)
    decision = admit_openrouter_call(
        db_path=db,
        model="qwen/qwen3.7-flash",
        known_next_bound=0.05,
    )
    assert decision.allowed is True
    over = admit_openrouter_call(
        db_path=db,
        model="qwen/qwen3.7-flash",
        known_next_bound=0.20,
    )
    assert over.allowed is False


def test_budget_snapshot_no_secrets(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite3"
    _init_db(db)
    art = tmp_path / "OPENROUTER_BUDGET.json"
    snap = budget_snapshot(db_path=db, artifact_path=art)
    text = art.read_text(encoding="utf-8")
    assert "api_key" not in text.lower()
    assert "sk-" not in text
    assert snap["budget_usd"] == OPENROUTER_OVERNIGHT_BUDGET_USD
