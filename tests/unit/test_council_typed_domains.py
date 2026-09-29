from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from rimplayer.config import Settings
from rimplayer.council import manager as manager_module
from rimplayer.council.client import (
    COUNCIL_COMMITMENT_ADDENDUM,
    COUNCIL_MODEL,
    COUNCIL_REASONING_MAX_TOKENS,
    COUNCIL_SYSTEM,
    build_council_packet,
    council_request_body,
)
from rimplayer.council.domain_views import (
    VIEW_BYTE_BUDGET,
    build_domain_view,
    build_domain_views,
    parse_detail_request,
)
from rimplayer.council.manager import CouncilManager, typed_domains_effective
from rimplayer.council.models import CouncilCommitmentContext, CouncilDirectiveProposal, InstallSource
from rimplayer.council.store import MemoryCouncilStore
from rimplayer.council.strategic_digest_adapter import (
    ADAPTER_PENDING_PHASE4,
    DEFAULT_DIGEST_SOURCE,
    PHASE4_DIGEST_SOURCE,
    Phase4StrategicDigest,
    digest_source_for,
)
from rimplayer.council.typed_client import (
    COUNCIL_PULL_ADDENDUM,
    COUNCIL_TYPED_SYSTEM,
    PULL_CALL_SUFFIX,
    build_typed_packet,
    request_council_directive_typed,
)
from rimplayer.council.typed_output import (
    COMMITMENT_TO_STRATEGIC,
    GUARDIAN_TO_STRATEGIC,
    STRATEGIC_DOMAINS,
    DomainAssessment,
    StrategicDomain,
    TypedProposalError,
    deterministic_assessment,
    group_candidate_rows,
    parse_typed_proposal,
)
from rimplayer.digest import DIGEST_BYTE_BUDGET as PHASE4_BYTE_BUDGET
from rimplayer.digest import build_strategic_digest
from rimplayer.digest.live import digest_inputs_from_state
from rimplayer.state import ColonyState
from tests.unit.test_council import _dossier
from tests.unit.test_council_commitment_proposal import _Completer, _fixture, _proposal_for


def _row(objective_id: str, domain: str, horizon: list[int]) -> dict[str, Any]:
    return {"objective_id": objective_id, "domain": domain, "summary": "s", "horizon_h": horizon}


ROWS = [
    _row("food.days_at_least:3", "FOOD", [6, 72]),
    _row("logistics.no_forbidden_food", "LOGISTICS", [1, 24]),
    _row("workforce.work_type_covered:Cooking", "WORKFORCE", [1, 24]),
    _row("workforce.work_type_covered:Growing", "WORKFORCE", [1, 24]),
    _row("workforce.work_type_covered:Hauling", "WORKFORCE", [1, 24]),
]
ACTIVE = [
    {"objective_id": "food.meals_at_least:6", "status": "ACTIVE", "priority_order": 2, "due_in_game_hours": 20}
]


def _commit(objective_id: str, domain: str, order: int = 1, **extra: Any) -> dict[str, Any]:
    return {
        "objective_id": objective_id,
        "domain": domain,
        "priority_order": order,
        "phase": "IMMEDIATE",
        "due_in_game_hours": 12,
        "review_in_game_hours": 6,
        "strategic_reason": "Keeps the colony fed.",
        **extra,
    }


def _sections(**filled: Any) -> dict[str, Any]:
    out: dict[str, Any] = {d.value: {"assessment": "STABLE", "commitments": []} for d in STRATEGIC_DOMAINS}
    out.update(filled)
    return out


def _reply(fx: dict[str, Any], domains: Any, **top: Any) -> str:
    base = json.loads(_proposal_for(fx, []))
    payload = {"snapshot_id": base["snapshot_id"], "objective_plan": base["objective_plan"], "domains": domains}
    payload.update(top)
    return json.dumps(payload)


def _plain(domains: Any, **top: Any) -> str:
    payload = {
        "snapshot_id": "snap-1",
        "objective_plan": [{"objective_id": "food.reserve.raise", "priority_order": 1, "phase": "WINDOW"}],
        "domains": domains,
    }
    payload.update(top)
    return json.dumps(payload)


def _context() -> CouncilCommitmentContext:
    return CouncilCommitmentContext(
        commitment_candidates=ROWS, active_commitments=ACTIVE, monitoring_signals=["STALE food.days age=7.5h"]
    )


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- golden: flag-OFF and Phase 2 bytes (pinned on 7b5488a before Phase 5 changes) ---------------


def test_golden_flag_off_and_phase2_council_bytes_unchanged() -> None:
    fx = _fixture()
    off = council_request_body(model=COUNCIL_MODEL, packet=build_council_packet(previous=None, **fx))
    ctx = CouncilCommitmentContext(
        commitment_candidates=[
            {"objective_id": "food.days_at_least:3", "domain": "FOOD", "summary": "s", "horizon_h": [6, 72]}
        ],
        active_commitments=[],
        monitoring_signals=["CRITICAL food_days=1.0"],
    )
    on = council_request_body(
        model=COUNCIL_MODEL, packet=build_council_packet(previous=None, commitment_context=ctx, **fx)
    )
    assert _sha(COUNCIL_SYSTEM) == "3f7ba59b70b58d55efe2704b8606693840ab2f0bdfe82d33ea298ed2bbeca1d4"
    assert _sha(COUNCIL_COMMITMENT_ADDENDUM) == "0c3feee9627fd01ef1139c5cf2306ff0970b98abc87dd990167e03a560e9aa82"
    assert _sha(off["messages"][1]["content"]) == "479975359e0f5d0abb46bf0720ab5d2ce096940186ce9b0791899011e6bb31e4"
    assert _sha(json.dumps(off, sort_keys=True)) == "1ccea676951811494dc06d41fdd61ab90d5f8d45253bdbef86e93f00078a4ed8"
    assert _sha(json.dumps(on, sort_keys=True)) == "ec4e2089d0d046819b997960499468382eace8fcc018fefe379e9f4ceb1b5773"


def test_typed_prompt_pins() -> None:
    # Changing either prompt is a contract change: update ADR-V2_1-HIERARCHY-THAW-07 §6 with the new hash.
    assert _sha(COUNCIL_TYPED_SYSTEM) == "2ffba39482ed9a0d3f899f6342c01a4209a60a1b2b938f4fb1a24e118c58c2ac"
    assert _sha(COUNCIL_PULL_ADDENDUM) == "b87bb3a97f5dea1f13cb985e7f747810c79ba4e36e1b2855c6c54949ec027476"


def test_flags_default_off() -> None:
    settings = Settings()
    assert settings.council_typed_domains_enabled is False
    assert settings.council_pull_detail_enabled is False


def test_typed_domains_effective_truth_table() -> None:
    ctx = _context()
    on = Settings(council_enabled=True, commitments_enabled=True, council_typed_domains_enabled=True)
    assert typed_domains_effective(on, ctx)
    assert not typed_domains_effective(on, None)
    assert not typed_domains_effective(on, CouncilCommitmentContext())
    for missing in ("council_enabled", "commitments_enabled", "council_typed_domains_enabled"):
        assert not typed_domains_effective(on.model_copy(update={missing: False}), ctx)


# --- domain mapping ----------------------------------------------------------------------------


def test_every_guardian_and_candidate_domain_maps_to_a_strategic_domain() -> None:
    from rimplayer.commitments.domain import COMMITMENT_DOMAINS
    from rimplayer.council.models import GuardianId

    assert set(GUARDIAN_TO_STRATEGIC) == set(GuardianId)
    assert COMMITMENT_DOMAINS <= set(COMMITMENT_TO_STRATEGIC)
    assert set(GUARDIAN_TO_STRATEGIC.values()) == set(StrategicDomain)
    grouped = group_candidate_rows(ROWS)
    assert list(grouped) == [d.value for d in STRATEGIC_DOMAINS]
    assert [r["objective_id"] for r in grouped["population"]] == [
        "workforce.work_type_covered:Cooking",
        "workforce.work_type_covered:Growing",
        "workforce.work_type_covered:Hauling",
    ]
    assert grouped["survival"][0]["domain"] == "FOOD" and grouped["economy"][0]["domain"] == "LOGISTICS"
    assert deterministic_assessment(["LOW", "CRITICAL"]) == DomainAssessment.CRITICAL
    assert deterministic_assessment([]) == DomainAssessment.STABLE


# --- parser: whole-reply shape -------------------------------------------------------------------


@pytest.mark.parametrize(
    "top",
    [
        {"strategic_intent": "stabilize"},
        {"rationale_summary": "because"},
        {"risk_notes": "x"},
        {"discretionary_notes": "x"},
        {"commitments": []},
        {"detail_requests": ["survival"]},
        {"notes": "free text"},
    ],
)
def test_typed_parse_rejects_prose_flat_and_unknown_fields(top: dict[str, Any]) -> None:
    with pytest.raises(TypedProposalError, match="MODEL_RESULT_INVALID"):
        parse_typed_proposal(_plain(_sections(), **top), candidate_rows=ROWS)


def test_typed_parse_rejects_non_object_domains() -> None:
    with pytest.raises(TypedProposalError, match="domains"):
        parse_typed_proposal(_plain([]), candidate_rows=ROWS)
    with pytest.raises(TypedProposalError, match="not an object"):
        parse_typed_proposal("[]", candidate_rows=ROWS)


def test_typed_parse_accepts_sectioned_commitments() -> None:
    domains = _sections(
        survival={"assessment": "CRITICAL", "commitments": [_commit("food.days_at_least:3", "FOOD", 1)]},
        population={
            "assessment": "AT_RISK",
            "commitments": [_commit("workforce.work_type_covered:Cooking", "WORKFORCE", 2)],
        },
    )
    proposal, decision = parse_typed_proposal(_plain(domains), candidate_rows=ROWS, active_rows=ACTIVE)
    assert isinstance(proposal, CouncilDirectiveProposal)
    assert [c.objective_id for c in proposal.commitments] == [
        "food.days_at_least:3",
        "workforce.work_type_covered:Cooking",
    ]
    assert proposal.strategic_intent == "" and proposal.rationale_summary == ""
    assert proposal.commitment_rejections == []
    summary = decision.summary()
    assert summary["assessments"]["survival"] == "CRITICAL"
    assert summary["assessments"]["world"] == "STABLE"
    assert summary["accepted_by_domain"] == {
        "survival": ["food.days_at_least:3"],
        "population": ["workforce.work_type_covered:Cooking"],
    }
    assert set(summary["section_status"].values()) == {"OK"}


def test_typed_parse_item_level_rejections_are_recorded_not_fatal() -> None:
    domains = _sections(
        survival={
            "assessment": "CRITICAL",
            "commitments": [
                _commit("food.days_at_least:3", "FOOD", 1),
                _commit("food.days_at_least:3", "FOOD", 2),  # duplicate
                _commit("logistics.no_forbidden_food", "LOGISTICS", 3),  # over cap (3rd item)
            ],
        },
        economy={
            "assessment": "WATCH",
            "commitments": [_commit("workforce.work_type_covered:Hauling", "WORKFORCE", 4)],  # wrong section
        },
        population={
            "assessment": "AT_RISK",
            "commitments": [
                _commit("workforce.work_type_covered:Cooking", "FOOD", 5),  # domain mismatch
                _commit("workforce.work_type_covered:Growing", "WORKFORCE", 6, due_in_game_hours=48),  # due
            ],
        },
        medical={"assessment": "STABLE", "commitments": [_commit("medical.medicine_at_least:4", "MEDICAL")]},
        research={"assessment": "MAYBE", "commitments": [_commit("research.any_target_active", "RESEARCH")]},
        world={"assessment": "STABLE", "commitments": [{"objective_id": "x", "phase": "SOON"}]},
        weather={"assessment": "STABLE", "commitments": [_commit("food.days_at_least:3", "FOOD")]},
    )
    proposal, decision = parse_typed_proposal(_plain(domains), candidate_rows=ROWS, active_rows=ACTIVE)
    assert [c.objective_id for c in proposal.commitments] == ["food.days_at_least:3"]
    codes = sorted(r.error.split(":", 1)[0].split(" ", 1)[0] for r in proposal.commitment_rejections)
    assert codes == sorted(
        [
            "UNKNOWN_SECTION",
            "DUPLICATE_OBJECTIVE",
            "OVER_SECTION_CAP",
            "DOMAIN_SECTION_MISMATCH",
            "DOMAIN_MISMATCH",
            "DUE_OUT_OF_BOUNDS",
            "UNKNOWN_OBJECTIVE",
            "SECTION_INVALID",
            "SCHEMA_INVALID",
        ]
    )
    status = decision.summary()["section_status"]
    assert status["research"] == "INVALID" and status["survival"] == "OK"


def test_typed_parse_supersede_must_target_active_commitment() -> None:
    bad = _commit(
        "food.days_at_least:3", "FOOD", supersedes_objective_id="food.meals_at_least:9", supersession_reason="x"
    )
    ok = _commit(
        "food.days_at_least:3", "FOOD", supersedes_objective_id="food.meals_at_least:6", supersession_reason="x"
    )
    def parse(item: dict[str, Any]) -> CouncilDirectiveProposal:
        reply = _plain(_sections(survival={"assessment": "WATCH", "commitments": [item]}))
        return parse_typed_proposal(reply, candidate_rows=ROWS, active_rows=ACTIVE)[0]

    p_bad = parse(bad)
    assert p_bad.commitments == []
    assert any(r.error.startswith("SUPERSEDE_TARGET_UNKNOWN") for r in p_bad.commitment_rejections)
    p_ok = parse(ok)
    assert [c.objective_id for c in p_ok.commitments] == ["food.days_at_least:3"]


def test_typed_parse_missing_section_and_commitments_required() -> None:
    domains = _sections()
    del domains["survival"]
    proposal, decision = parse_typed_proposal(_plain(domains), candidate_rows=ROWS)
    errors = [r.error for r in proposal.commitment_rejections]
    assert any(e.startswith("SECTION_MISSING") for e in errors)
    assert errors[-1].startswith("COMMITMENTS_REQUIRED")
    assert decision.summary()["section_status"]["survival"] == "MISSING"
    # No candidates: an empty reply is fine and records nothing.
    empty, _ = parse_typed_proposal(_plain(_sections()), candidate_rows=[])
    assert empty.commitment_rejections == []


# --- packet, digest and views ------------------------------------------------------------------


def test_push_packet_regroups_candidates_and_keeps_base_content() -> None:
    fx = _fixture()
    base = build_council_packet(previous=None, commitment_context=_context(), **fx)
    typed = build_typed_packet(base, pull_detail=False)
    assert "commitment_candidates" not in typed
    assert typed["guardian_summaries"] == base.guardian_summaries
    assert typed["candidates"] == base.candidates and typed["arbiter"] == base.arbiter
    offered = [r["objective_id"] for rows in typed["domain_candidates"].values() for r in rows]
    assert sorted(offered) == sorted(r["objective_id"] for r in base.commitment_candidates or [])
    assert typed["logical_call_id"] == fx["synthesis"].logical_call_id


def test_pull_packet_is_digest_first_and_smaller() -> None:
    fx = _fixture()
    base = build_council_packet(previous=None, commitment_context=_context(), **fx)
    push = json.dumps(build_typed_packet(base, pull_detail=False))
    pull_packet = build_typed_packet(base, pull_detail=True)
    assert "guardian_summaries" not in pull_packet and "global_summary" not in pull_packet
    assert pull_packet["digest"]["source"] == ADAPTER_PENDING_PHASE4
    assert set(pull_packet["digest"]["domains"]) == {d.value for d in STRATEGIC_DOMAINS}
    assert pull_packet["views_available"] == [d.value for d in STRATEGIC_DOMAINS]
    compact = {"objective_id", "guardian_id", "severity", "locked", "deadline_day"}
    assert all(set(c) <= compact for c in pull_packet["candidates"])
    assert len(json.dumps(pull_packet)) < len(push)


def test_live_pull_packet_uses_phase4_strategic_digest() -> None:
    assert digest_source_for(None) is DEFAULT_DIGEST_SOURCE
    state = ColonyState(game_tick=120000)
    source = digest_source_for(state)
    assert isinstance(source, Phase4StrategicDigest)
    fx = _fixture()
    base = build_council_packet(previous=None, commitment_context=_context(), **fx)
    digest = build_typed_packet(base, pull_detail=True, digest_source=source)["digest"]
    expected = build_strategic_digest(digest_inputs_from_state(state))
    assert digest == {"source": PHASE4_DIGEST_SOURCE, **expected.packet_dict()}
    assert digest["schema_id"] == PHASE4_DIGEST_SOURCE
    assert [row["domain"] for row in digest["domains"]] == [d.value for d in STRATEGIC_DOMAINS]
    assert expected.packet_bytes() <= PHASE4_BYTE_BUDGET
    assert build_typed_packet(base, pull_detail=True, digest_source=source) == build_typed_packet(
        base, pull_detail=True, digest_source=digest_source_for(state)
    )


def test_domain_views_are_bounded_subsets_of_the_base_packet() -> None:
    fx = _fixture()
    base = build_council_packet(previous=None, commitment_context=_context(), **fx)
    base_text = base.request_json()
    for domain in STRATEGIC_DOMAINS:
        view = build_domain_view(base, domain)
        encoded = json.dumps(view, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        assert len(encoded) <= VIEW_BYTE_BUDGET
        for guardian in view["guardians"]:
            assert GUARDIAN_TO_STRATEGIC[guardian["guardian_id"]] == domain
            for text in guardian["risks"] + guardian["evidence"] + guardian["claims"]:
                assert json.dumps(text)[1:-1] in base_text
        for candidate in view["catalog_candidates"]:
            assert candidate in base.candidates
        for row in view["commitment_candidates"]:
            assert row in (base.commitment_candidates or [])
    views = build_domain_views(base, [StrategicDomain.SURVIVAL, StrategicDomain.POPULATION])
    assert [r["objective_id"] for r in views["survival"]["commitment_candidates"]] == ["food.days_at_least:3"]
    assert views["survival"]["signals"] == ["STALE food.days age=7.5h"]
    assert views["survival"]["active_commitments"] == ACTIVE


@pytest.mark.parametrize(
    "payload",
    [
        {"snapshot_id": "s", "detail_requests": []},
        {"snapshot_id": "s", "detail_requests": ["survival", "medical", "world"]},
        {"snapshot_id": "s", "detail_requests": ["weather"]},
        {"snapshot_id": "s", "detail_requests": ["survival", "survival"]},
        {"snapshot_id": "s", "detail_requests": ["survival"], "why": "x"},
        {"snapshot_id": "other", "detail_requests": ["survival"]},
        {"snapshot_id": "s", "detail_requests": "survival"},
    ],
)
def test_detail_request_is_deny_by_default(payload: dict[str, Any]) -> None:
    with pytest.raises(TypedProposalError, match="MODEL_RESULT_INVALID"):
        parse_detail_request(payload, snapshot_id="s")


def test_detail_request_accepts_up_to_two_views() -> None:
    chosen = parse_detail_request({"snapshot_id": "s", "detail_requests": ["medical", "survival"]}, snapshot_id="s")
    assert chosen == [StrategicDomain.MEDICAL, StrategicDomain.SURVIVAL]


# --- request protocol --------------------------------------------------------------------------

SETTINGS = Settings(
    council_model=COUNCIL_MODEL,
    council_enabled=True,
    cloud_enabled=True,
    commitments_enabled=True,
    council_typed_domains_enabled=True,
)


class _Seq(_Completer):
    def __init__(self, contents: list[str]) -> None:
        super().__init__(contents[0])
        self.contents = list(contents)
        self.input_tokens = 100
        self.output_tokens = 10
        self.reported_cost_usd = 0.001

    async def __call__(self, request: dict[str, Any]) -> Any:
        self.requests.append(request)
        self.content = self.contents[min(len(self.requests), len(self.contents)) - 1]
        return self


def _good_reply(fx: dict[str, Any]) -> str:
    return _reply(
        fx,
        _sections(survival={"assessment": "CRITICAL", "commitments": [_commit("food.days_at_least:3", "FOOD", 1)]}),
    )


async def _typed(fx: dict[str, Any], completer: Any, *, pull: bool, store: MemoryCouncilStore | None = None) -> Any:
    return await request_council_directive_typed(
        SETTINGS,
        completer=completer,
        response_store=store or MemoryCouncilStore(),
        commitment_context=_context(),
        pull_detail=pull,
        **fx,
    )


@pytest.mark.asyncio
async def test_push_mode_one_call_installs_typed_directive() -> None:
    fx = _fixture()
    completer = _Seq([_good_reply(fx)])
    directive, record, proposal, compiled = await _typed(fx, completer, pull=False)
    assert directive is not None, record.outcome
    assert len(completer.requests) == 1
    request = completer.requests[0]
    assert request["messages"][0]["content"] == COUNCIL_TYPED_SYSTEM
    assert request["extra_body"]["reasoning"] == {"max_tokens": COUNCIL_REASONING_MAX_TOKENS}
    user = json.loads(request["messages"][1]["content"])
    assert "domain_candidates" in user and "commitment_candidates" not in user
    assert proposal is not None and [c.objective_id for c in proposal.commitments] == ["food.days_at_least:3"]
    assert record.install_source == InstallSource.PROVIDER
    product = record.product_result or {}
    assert product["mode"] == "push" and product["typed"]["assessments"]["survival"] == "CRITICAL"
    assert product["digest_source"] is None
    assert product["commitment_objective_ids"] == ["food.days_at_least:3"]
    assert record.input_tokens == 100 and record.reported_cost_usd == pytest.approx(0.001)


@pytest.mark.asyncio
async def test_push_mode_prose_reply_is_model_result_invalid() -> None:
    fx = _fixture()
    completer = _Seq([_reply(fx, _sections(), strategic_intent="hold")])
    directive, record, proposal, _ = await _typed(fx, completer, pull=False)
    assert directive is None and proposal is None
    assert record.failure_class == "MODEL_RESULT_INVALID"
    assert len(completer.requests) == 1


@pytest.mark.asyncio
async def test_pull_mode_serves_views_once_then_requires_final() -> None:
    fx = _fixture()
    snapshot_id = fx["snapshot"].snapshot_id
    probe = json.dumps({"snapshot_id": snapshot_id, "detail_requests": ["survival", "population"]})
    completer = _Seq([probe, _good_reply(fx)])
    store = MemoryCouncilStore()
    directive, record, proposal, _ = await _typed(fx, completer, pull=True, store=store)
    assert directive is not None, record.outcome
    assert len(completer.requests) == 2
    first, second = completer.requests
    assert first["messages"][0]["content"] == COUNCIL_TYPED_SYSTEM + COUNCIL_PULL_ADDENDUM
    assert "guardian_summaries" not in json.loads(first["messages"][1]["content"])
    assert [m["role"] for m in second["messages"]] == ["system", "user", "assistant", "user"]
    served = json.loads(second["messages"][3]["content"])["views"]
    assert list(served) == ["survival", "population"]
    product = record.product_result or {}
    assert product["detail_requests"] == ["survival", "population"]
    assert product["digest_source"] == ADAPTER_PENDING_PHASE4
    assert [c["kind"] for c in product["provider_calls"]] == ["pull_probe", "final"]
    assert record.input_tokens == 200 and record.output_tokens == 20
    assert record.reported_cost_usd == pytest.approx(0.002)
    logical = fx["synthesis"].logical_call_id
    assert store.get_raw_response(logical + PULL_CALL_SUFFIX) == probe
    assert store.get_raw_response(logical) == _good_reply(fx)


@pytest.mark.asyncio
async def test_pull_mode_second_detail_request_is_invalid_and_stops() -> None:
    fx = _fixture()
    probe = json.dumps({"snapshot_id": fx["snapshot"].snapshot_id, "detail_requests": ["survival"]})
    completer = _Seq([probe, probe, _good_reply(fx)])
    directive, record, _, _ = await _typed(fx, completer, pull=True)
    assert directive is None
    assert record.failure_class == "MODEL_RESULT_INVALID"
    assert len(completer.requests) == 2


@pytest.mark.asyncio
async def test_pull_mode_final_on_first_reply_uses_one_call() -> None:
    fx = _fixture()
    completer = _Seq([_good_reply(fx)])
    store = MemoryCouncilStore()
    directive, record, _, _ = await _typed(fx, completer, pull=True, store=store)
    assert directive is not None, record.outcome
    assert len(completer.requests) == 1
    assert (record.product_result or {})["detail_requests"] == []
    # Reuse after restart-in-process: the final raw is persisted under the logical id; no new call.
    again = _Seq([_good_reply(fx)])
    directive2, record2, _, _ = await _typed(fx, again, pull=True, store=store)
    assert directive2 is not None and record2.reused_persisted_response and again.requests == []


@pytest.mark.asyncio
async def test_pull_mode_invalid_detail_request_makes_one_call() -> None:
    fx = _fixture()
    bad = json.dumps({"snapshot_id": fx["snapshot"].snapshot_id, "detail_requests": ["all"]})
    completer = _Seq([bad, _good_reply(fx)])
    directive, record, _, _ = await _typed(fx, completer, pull=True)
    assert directive is None and record.failure_class == "MODEL_RESULT_INVALID"
    assert len(completer.requests) == 1


@pytest.mark.asyncio
async def test_truncated_typed_reply_is_not_retried() -> None:
    fx = _fixture()
    completer = _Seq(['{"snapshot_id": "x", "domains": {'])
    completer.finish_reason = "length"
    directive, record, _, _ = await _typed(fx, completer, pull=False)
    assert directive is None and record.failure_class == "MODEL_OUTPUT_TRUNCATED"
    assert len(completer.requests) == 1


# --- manager routing ---------------------------------------------------------------------------


async def _review(settings: Settings, monkeypatch: pytest.MonkeyPatch, context: Any) -> list[str]:
    called: list[str] = []

    async def legacy(settings: Settings, **kwargs: Any) -> Any:
        called.append("legacy")
        return None, _record(), None, None

    async def typed(settings: Settings, **kwargs: Any) -> Any:
        called.append("typed:pull" if kwargs["pull_detail"] else "typed:push")
        assert isinstance(kwargs["digest_source"], Phase4StrategicDigest)
        return None, _record(), None, None

    monkeypatch.setattr(manager_module, "request_council_directive", legacy)
    monkeypatch.setattr(manager_module, "request_council_directive_typed", typed)
    manager = CouncilManager(settings)

    async def pause() -> bool:
        return True

    async def resume(speed: int) -> bool:
        del speed
        return True

    dossier, state = _dossier(tick=0)
    await manager.review(
        tick=0,
        dossier=dossier,
        pause=pause,
        resume=resume,
        state=state,
        run_id="run-council",
        cycle_id="c0",
        commitment_context=None if context is None else (lambda guardians: context),
    )
    return called


def _record() -> Any:
    from rimplayer.council.models import CouncilCallRecord

    return CouncilCallRecord(model=COUNCIL_MODEL, requested_model=COUNCIL_MODEL, outcome="fake")


@pytest.mark.asyncio
async def test_manager_routes_by_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _review(SETTINGS, monkeypatch, _context()) == ["typed:push"]
    pull = SETTINGS.model_copy(update={"council_pull_detail_enabled": True})
    assert await _review(pull, monkeypatch, _context()) == ["typed:pull"]
    off = SETTINGS.model_copy(update={"council_typed_domains_enabled": False, "council_pull_detail_enabled": True})
    assert await _review(off, monkeypatch, _context()) == ["legacy"]
    assert await _review(SETTINGS, monkeypatch, None) == ["legacy"]
    no_commitments = SETTINGS.model_copy(update={"commitments_enabled": False})
    assert await _review(no_commitments, monkeypatch, _context()) == ["legacy"]
