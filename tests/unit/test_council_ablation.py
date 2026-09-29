from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from rimplayer.council.ablation import (
    ARMS,
    AnalystSet,
    ArmConfig,
    CallCapReached,
    CallLedger,
    FrozenCase,
    arm_request,
    assert_single_variable,
    estimate_cost_usd,
    expected_top_domains,
    frozen_case_from_row,
    jaccard,
    pull_history,
    request_diff,
    score_reply,
    select_guardians,
)
from rimplayer.council.client import COUNCIL_MODEL, build_council_packet
from rimplayer.council.store import MemoryCouncilStore
from rimplayer.council.typed_client import request_council_directive_typed
from rimplayer.council.typed_output import TypedProposalError
from tests.unit.test_council_commitment_proposal import _fixture
from tests.unit.test_council_typed_domains import SETTINGS, _context, _good_reply, _reply, _sections, _Seq

FROZEN = Path("artifacts/phase5_council/frozen_cases")


def _case() -> tuple[FrozenCase, dict[str, Any]]:
    fx = _fixture()
    packet = build_council_packet(previous=None, commitment_context=_context(), **fx)
    case = FrozenCase(
        case_id="fixture",
        source={"run_id": "run-council", "cycle_id": "c0"},
        packet=packet,
        reports=fx["reports"],
        arbiter=fx["arbiter"],
        candidates=fx["pruned_candidates"],
    )
    return case, fx


def test_arm_config_uses_harness_allowlist_only() -> None:
    with pytest.raises(ValueError, match="allowlist"):
        ArmConfig("x", model="qwen/qwen3.7-plus")
    assert ARMS["A_C10_flash"].model == COUNCIL_MODEL


@pytest.mark.asyncio
async def test_harness_body_is_byte_identical_to_the_product_request() -> None:
    case, fx = _case()
    completer = _Seq([_good_reply(fx)])
    await request_council_directive_typed(
        SETTINGS, completer=completer, response_store=MemoryCouncilStore(), commitment_context=_context(), **fx
    )
    assert json.dumps(completer.requests[0], sort_keys=True) == json.dumps(
        arm_request(case, ARMS["A_C10_flash"]), sort_keys=True
    )


def test_single_variable_guards() -> None:
    case, _ = _case()
    a = arm_request(case, ARMS["A_C10_flash"])
    assert assert_single_variable(a, arm_request(case, ARMS["C_C10_cheap"]), {"model"}) == {"model"}
    assert assert_single_variable(a, arm_request(case, ARMS["B_C1_flash"]), {"user.guardian_summaries"}) == {
        "user.guardian_summaries"
    }
    with pytest.raises(AssertionError, match="confounded"):
        assert_single_variable(a, arm_request(case, ARMS["D_C10_flash_pull"]), {"model"})
    assert request_diff(a, a) == set()


def test_c3_keeps_the_three_most_severe_guardians() -> None:
    case, _ = _case()
    summaries = case.packet.guardian_summaries
    chosen = select_guardians(summaries, AnalystSet.C3)
    assert len(chosen) == 3
    rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "OPPORTUNISTIC": 4}
    worst_left_out = min((rank[s["severity"]] for s in summaries if s not in chosen), default=9)
    assert all(rank[s["severity"]] <= worst_left_out for s in chosen)
    assert select_guardians(summaries, AnalystSet.C1) == []
    assert len(select_guardians(summaries, AnalystSet.C10)) == len(summaries)


def test_score_reply_primary_metric() -> None:
    case, fx = _case()
    assert "survival" in expected_top_domains(case)
    good = score_reply(case, _good_reply(fx))
    assert good["parse_ok"] and good["compile_ok"] and good["valid_selection"], good
    assert good["top_domain"] == "survival" and good["accepted"] == ["food.days_at_least:3"]
    prose = score_reply(case, _reply(fx, _sections(), strategic_intent="x"))
    assert not prose["parse_ok"] and not prose["valid_selection"]
    none = score_reply(case, _reply(fx, _sections()))
    assert none["parse_ok"] and none["commitments_required_missing"] and not none["valid_selection"]


def test_pull_history_serves_views_or_rejects() -> None:
    case, _ = _case()
    arm = ARMS["D_C10_flash_pull"]
    probe = json.dumps({"snapshot_id": case.packet.snapshot_id, "detail_requests": ["survival"]})
    history, views = pull_history(case, arm, probe)
    assert views == ["survival"] and history[0]["content"] == probe
    assert "survival" in json.loads(history[1]["content"])["views"]
    with pytest.raises(TypedProposalError):
        pull_history(case, arm, json.dumps({"snapshot_id": "other", "detail_requests": ["survival"]}))


def test_call_ledger_enforces_cap_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "CALL_LEDGER.jsonl"
    ledger = CallLedger(path, cap=2)
    first = ledger.reserve(model=COUNCIL_MODEL, note="Authorization: Bearer sk-or-v1-abcdefabcdefabcdef")
    ledger.complete(first, input_tokens=10)
    ledger.reserve(model=COUNCIL_MODEL)
    with pytest.raises(CallCapReached):
        ledger.reserve(model=COUNCIL_MODEL)
    again = CallLedger(path, cap=2)
    assert again.sent() == 2 and again.remaining() == 0
    assert again.record_completed(sent={"arm": "live_smoke"}, done={"outcome": "ok"}) == 3
    assert CallLedger(path, cap=2).sent() == 3
    assert "sk-or-v1-abcdef" not in path.read_text("utf-8")


def test_frozen_case_round_trip_from_recorded_row() -> None:
    case, fx = _case()
    body = {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": case.packet.request_json()}]}
    row = {
        "run_id": "run-council",
        "cycle_id": "c0",
        "provider_metadata_json": json.dumps({"sanitized_request": {"text": json.dumps(body)}}),
        "reports_json": json.dumps([r.model_dump(mode="json") for r in fx["reports"]]),
        "arbiter_json": json.dumps(fx["arbiter"].model_dump(mode="json")),
        "candidates_json": json.dumps([c.model_dump(mode="json") for c in fx["pruned_candidates"]]),
    }
    rebuilt = frozen_case_from_row(row, source={"label": "fx"})
    assert rebuilt is not None and rebuilt.case_id == "fx__c0"
    assert rebuilt.packet == case.packet
    assert FrozenCase.from_json(rebuilt.to_json()).packet == case.packet
    no_candidates = {**row, "provider_metadata_json": json.dumps({"sanitized_request": {"text": "{}"}})}
    assert frozen_case_from_row(no_candidates, source={}) is None


def test_cost_and_jaccard_helpers() -> None:
    assert estimate_cost_usd(COUNCIL_MODEL, 1_000_000, 1_000_000) == pytest.approx(0.16)
    assert estimate_cost_usd("unknown/model", 1, 1) is None
    assert jaccard(["a"], ["a", "b"]) == 0.5 and jaccard([], []) == 1.0


@pytest.mark.skipif(not FROZEN.is_dir(), reason="frozen cases not harvested")
def test_committed_frozen_cases_build_identical_contract_bodies() -> None:
    cases = [FrozenCase.from_json(json.loads(p.read_text("utf-8"))) for p in sorted(FROZEN.glob("*.json"))]
    assert cases
    for case in cases:
        a = arm_request(case, ARMS["A_C10_flash"])
        assert_single_variable(a, arm_request(case, ARMS["C_C10_cheap"]), {"model"})
        assert_single_variable(a, arm_request(case, ARMS["B_C1_flash"]), {"user.guardian_summaries"})
        assert expected_top_domains(case)
