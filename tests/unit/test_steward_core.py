"""Phase 3B Steward core: breaker isolation, flags, architecture guard, ADR registry, decision store."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from rimplayer.arbiter import IntentArbiter, breaker_key
from rimplayer.config import Settings
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.loop import GameLoop
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.steward import STEWARD_RULE_ADRS, StewardDecision, build_steward
from rimplayer.steward.bills import BillTargetRule
from rimplayer.steward.core import RULE_BREAKER_THRESHOLD, RuleGuard
from rimplayer.steward.unforbid import UnforbidRule

REPO = Path(__file__).resolve().parents[2]
STEWARD_PKG = REPO / "src" / "rimplayer" / "steward"


def _forbid_intent(source: str, priority: Priority) -> ActionIntent:
    return intent(
        source=source,
        priority=priority,
        kind="set_forbidden",
        semantic="set_forbidden",
        args={"body": {"thing_ids": [5], "map_id": 0, "forbidden": False}},
        created_game_tick=1,
        action_class=ActionClass.IMMEDIATE,
        idempotency_key=f"{source}:unforbid",
    )


# --- breaker isolation (STEWARD_OWNERSHIP_TABLE M6) ----------------------------------------


def test_steward_breaker_key_is_source_scoped() -> None:
    assert breaker_key(_forbid_intent("steward", Priority.P9_OPTIONAL)) == "steward:set_forbidden"
    assert breaker_key(_forbid_intent("day0", Priority.P4_FIRE_STARVE_TEMP)) == "set_forbidden"
    assert breaker_key(_forbid_intent("production", Priority.P7_MAINTENANCE)) == "set_forbidden"


def test_five_steward_failures_do_not_open_the_breaker_for_day0_or_production() -> None:
    arbiter = IntentArbiter()
    steward = _forbid_intent("steward", Priority.P9_OPTIONAL)
    for _ in range(5):
        arbiter.mark_failure_for(steward)
    assert arbiter.decide(steward, 10) == ActionResult.CIRCUIT_OPEN
    assert arbiter.decide(_forbid_intent("day0", Priority.P4_FIRE_STARVE_TEMP), 10) is None
    assert arbiter.decide(_forbid_intent("production", Priority.P7_MAINTENANCE), 10) is None


def test_day0_failures_still_block_day0_and_not_the_steward() -> None:
    arbiter = IntentArbiter()
    day0 = _forbid_intent("day0", Priority.P4_FIRE_STARVE_TEMP)
    for _ in range(5):
        arbiter.mark_failure_for(day0)
    assert arbiter.decide(day0, 10) == ActionResult.CIRCUIT_OPEN
    assert arbiter.decide(_forbid_intent("steward", Priority.P9_OPTIONAL), 10) is None


# --- rule guard ----------------------------------------------------------------------------


def test_rule_guard_classification_and_trip() -> None:
    guard = RuleGuard("X", 2500)
    assert guard.record(ActionResult.DEFERRED, None) == "not_sent"
    assert guard.record(ActionResult.SUCCESS, MutationOutcome.VERIFIED_EFFECT) == "verified"
    assert guard.record(ActionResult.ALREADY_SATISFIED, MutationOutcome.UNCHANGED) == "not_sent"
    assert guard.record(ActionResult.SUCCESS, MutationOutcome.NO_EFFECT) == "no_effect"
    assert guard.record(ActionResult.REJECTED, MutationOutcome.GAME_REJECTED) == "rejected"
    assert not guard.tripped
    assert guard.record(ActionResult.SUCCESS, MutationOutcome.SUBMITTED_UNVERIFIED) == "no_effect"
    assert guard.consecutive_failures == RULE_BREAKER_THRESHOLD and guard.tripped
    assert guard.due(10**9) is False
    t = guard.telemetry.as_dict()
    assert (t["sent"], t["verified"], t["no_effect"], t["rejected"], t["not_sent"]) == (4, 1, 2, 1, 2)


def test_verified_resets_consecutive_failures() -> None:
    guard = RuleGuard("X", 2500)
    guard.record(ActionResult.SUCCESS, MutationOutcome.NO_EFFECT)
    guard.record(ActionResult.SUCCESS, MutationOutcome.NO_EFFECT)
    guard.record(ActionResult.SUCCESS, MutationOutcome.VERIFIED_EFFECT)
    guard.record(ActionResult.SUCCESS, MutationOutcome.NO_EFFECT)
    assert not guard.tripped


# --- flags ---------------------------------------------------------------------------------


def test_flags_default_off() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.steward_unforbid_enabled is False
    assert settings.steward_bills_enabled is False
    assert build_steward(settings) is None


def test_each_flag_enables_only_its_rule() -> None:
    only_unforbid = build_steward(Settings(_env_file=None, steward_unforbid_enabled=True))  # type: ignore[call-arg]
    only_bills = build_steward(Settings(_env_file=None, steward_bills_enabled=True))  # type: ignore[call-arg]
    both = build_steward(
        Settings(_env_file=None, steward_unforbid_enabled=True, steward_bills_enabled=True)  # type: ignore[call-arg]
    )
    assert only_unforbid is not None and only_unforbid.rule_ids == ["STEWARD-UNFORBID-01"]
    assert only_bills is not None and only_bills.rule_ids == ["STEWARD-BILLS-02"]
    assert both is not None and both.rule_ids == ["STEWARD-UNFORBID-01", "STEWARD-BILLS-02"]


def test_env_var_names_match_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STEWARD_UNFORBID_ENABLED", "1")
    monkeypatch.setenv("STEWARD_BILLS_ENABLED", "true")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.steward_unforbid_enabled is True and settings.steward_bills_enabled is True


def _loop(tmp_path: Path, settings: Settings) -> GameLoop:
    return GameLoop(
        observer=MagicMock(),
        executor=MagicMock(),
        lifecycle=MagicMock(),
        saves=MagicMock(),
        ledger=Ledger(tmp_path / "steward.sqlite3", settings=settings),
        watchdog=MagicMock(),
        analyst=MagicMock(),
        settings=settings,
    )


def test_loop_has_no_steward_with_flags_off(tmp_path: Path) -> None:
    assert _loop(tmp_path, Settings(_env_file=None)).steward is None  # type: ignore[call-arg]
    on = _loop(tmp_path, Settings(_env_file=None, steward_bills_enabled=True))  # type: ignore[call-arg]
    assert on.steward is not None and on.steward.store is on.ledger


def test_loop_hook_is_guarded_by_the_flag_object() -> None:
    """Flag OFF (``steward is None``) leaves the intent list and the execute loop untouched."""
    text = (REPO / "src" / "rimplayer" / "loop.py").read_text(encoding="utf-8")
    uses = [line.strip() for line in text.splitlines() if "self.steward." in line]
    assert uses, "loop must call the steward"
    blocks = re.findall(r"if self\.steward is not None:\n((?:\s{20,}.*\n)+)", text)
    guarded = {line.strip() for block in blocks for line in block.splitlines() if "self.steward." in line}
    assert set(uses) == guarded


# --- architecture guard --------------------------------------------------------------------

BANNED_MODULE_PREFIXES = (
    "rimplayer.transport",
    "rimplayer.executor",
    "rimplayer.observer",
    "rimplayer.lifecycle",
    "rimplayer.saves",
    "rimplayer.write_probe",
    "httpx",
    "requests",
    "urllib",
    "socket",
)


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
            names.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def test_steward_never_imports_transport_or_write_paths() -> None:
    files = sorted(STEWARD_PKG.rglob("*.py"))
    assert files
    offenders = [
        f"{path.name}:{name}" for path in files for name in _imports(path) if name.startswith(BANNED_MODULE_PREFIXES)
    ]
    assert offenders == []


def test_steward_rules_only_emit_p9_steward_intents() -> None:
    for path in STEWARD_PKG.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"priority=Priority\.(\w+)", text):
            assert match.group(1) == "P9_OPTIONAL", path.name
        assert re.search(r"[\"']forbidden[\"']\s*:\s*True", text) is None, path.name


# --- ADR registry --------------------------------------------------------------------------


def test_every_rule_has_an_accepted_adr() -> None:
    rule_ids = {UnforbidRule.rule_id, BillTargetRule.rule_id}
    assert rule_ids == set(STEWARD_RULE_ADRS)
    for rule_id, rel in STEWARD_RULE_ADRS.items():
        text = (REPO / rel).read_text(encoding="utf-8")
        assert rule_id in text
        status = next(line for line in text.splitlines() if line.startswith("| Status"))
        assert "ACCEPTED" in status, (rule_id, status)


# --- decision store ------------------------------------------------------------------------


def test_decision_rows_round_trip_through_the_ledger(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "d.sqlite3")
    decision = StewardDecision(
        rule_id="STEWARD-BILLS-02",
        game_tick=5,
        target={"building_id": 1, "bill_id": 0},
        evidence={"repeat_mode": "Forever"},
        desired_effect="repeat_mode TargetCount, target_count 8",
        intent_id="i1",
        idempotency_key="k1",
    )
    ledger.record_steward_decision(decision.row("run-a"))
    ledger.update_steward_decision(decision.decision_id, result="SUCCESS", outcome_class="VERIFIED_EFFECT")
    rows: list[dict[str, Any]] = ledger.steward_decisions("run-a")
    assert len(rows) == 1
    row = rows[0]
    assert row["rule_id"] == "STEWARD-BILLS-02" and row["event"] == "PROPOSED"
    assert row["owning_commitment_id"] is None
    assert (row["result"], row["outcome_class"]) == ("SUCCESS", "VERIFIED_EFFECT")
    assert ledger.steward_decisions("other") == []


def test_decision_model_forbids_unknown_fields() -> None:
    with pytest.raises(ValueError):
        StewardDecision(rule_id="X", game_tick=1, target={}, evidence={}, desired_effect="", bogus=1)  # type: ignore[call-arg]
