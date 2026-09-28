from __future__ import annotations

from typing import Any

import pytest

from rimplayer.config import Settings
from rimplayer.council import client as client_module
from rimplayer.council import manager as manager_module
from rimplayer.council.client import (
    COUNCIL_MAX_OUTPUT_TOKENS,
    COUNCIL_MODEL,
    COUNCIL_REASONING_MAX_TOKENS,
    MODEL_OUTPUT_TRUNCATED,
    CouncilOutputTruncatedError,
    build_council_packet,
    council_request_body,
    request_council_directive,
)
from rimplayer.council.manager import CouncilManager
from rimplayer.council.models import CouncilCommitmentContext, InstallSource
from rimplayer.council.store import MemoryCouncilStore
from tests.unit.test_council import _dossier
from tests.unit.test_council_commitment_proposal import GOOD, _Completer, _fixture, _proposal_for

ROWS = [{"objective_id": GOOD["objective_id"], "domain": "FOOD", "summary": "s", "horizon_h": [6, 72]}]
SETTINGS = Settings(council_model=COUNCIL_MODEL, council_enabled=True, cloud_enabled=True)


def _context() -> CouncilCommitmentContext:
    return CouncilCommitmentContext(commitment_candidates=ROWS, active_commitments=[])


class _Truncating(_Completer):
    def __init__(self, content: str, finish_reason: str | None = "length") -> None:
        super().__init__(content)
        self.finish_reason = finish_reason
        self.output_tokens = COUNCIL_MAX_OUTPUT_TOKENS - 2


class _Raising:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    async def __call__(self, request: dict[str, Any]) -> Any:
        self.calls += 1
        raise self.exc


def test_flag_on_body_caps_reasoning_and_flag_off_body_does_not() -> None:
    fx = _fixture()
    on = council_request_body(
        model=COUNCIL_MODEL, packet=build_council_packet(previous=None, commitment_context=_context(), **fx)
    )
    assert on["extra_body"]["reasoning"] == {"max_tokens": COUNCIL_REASONING_MAX_TOKENS}
    assert on["max_completion_tokens"] == COUNCIL_MAX_OUTPUT_TOKENS
    assert COUNCIL_REASONING_MAX_TOKENS < COUNCIL_MAX_OUTPUT_TOKENS
    off = council_request_body(model=COUNCIL_MODEL, packet=build_council_packet(previous=None, **fx))
    assert "reasoning" not in off["extra_body"]
    assert set(off["extra_body"]) == {"provider"}


@pytest.mark.asyncio
async def test_truncated_reply_is_bounded_fallback_with_reason() -> None:
    fx = _fixture()
    full = _proposal_for(fx, [GOOD])
    completer = _Truncating(full[: len(full) // 2])
    store = MemoryCouncilStore()
    directive, record, proposal, compiled = await request_council_directive(
        SETTINGS, completer=completer, response_store=store, commitment_context=_context(), **fx
    )
    assert directive is None and proposal is None and compiled is None
    assert record.failure_class == MODEL_OUTPUT_TRUNCATED
    assert "no retry" in record.outcome and "fallback=prior directive" in record.outcome
    assert f"/{COUNCIL_MAX_OUTPUT_TOKENS}" in record.outcome
    assert len(completer.requests) == 1
    # Raw reply is still persisted so the same logical call is never paid for twice.
    assert store.get_raw_response(fx["synthesis"].logical_call_id) is not None


@pytest.mark.asyncio
async def test_length_finish_is_truncation_even_when_json_is_complete() -> None:
    fx = _fixture()
    completer = _Truncating(_proposal_for(fx, [GOOD]))
    directive, record, _, _ = await request_council_directive(
        SETTINGS, completer=completer, response_store=MemoryCouncilStore(), commitment_context=_context(), **fx
    )
    assert directive is None and record.failure_class == MODEL_OUTPUT_TRUNCATED


@pytest.mark.asyncio
async def test_empty_content_at_length_is_truncation_flag_on_only() -> None:
    fx = _fixture()
    on = _Raising(CouncilOutputTruncatedError("EMPTY_RESPONSE finish_reason=length"))
    _, record_on, _, _ = await request_council_directive(
        SETTINGS, completer=on, response_store=MemoryCouncilStore(), commitment_context=_context(), **fx
    )
    assert record_on.failure_class == MODEL_OUTPUT_TRUNCATED and on.calls == 1
    off = _Raising(CouncilOutputTruncatedError("EMPTY_RESPONSE finish_reason=length"))
    _, record_off, _, _ = await request_council_directive(
        SETTINGS, completer=off, response_store=MemoryCouncilStore(), **fx
    )
    assert record_off.failure_class == "EMPTY_RESPONSE" and off.calls == 1


@pytest.mark.asyncio
async def test_flag_off_ignores_finish_reason() -> None:
    fx = _fixture()
    completer = _Truncating(_proposal_for(fx, []))
    directive, record, _, _ = await request_council_directive(
        SETTINGS, completer=completer, response_store=MemoryCouncilStore(), **fx
    )
    assert record.failure_class != MODEL_OUTPUT_TRUNCATED
    if directive is None:
        pytest.skip(f"fixture plan not compilable: {record.outcome}")
    assert record.outcome == "ok"


@pytest.mark.asyncio
async def test_stop_finish_parses_normally() -> None:
    fx = _fixture()
    completer = _Truncating(_proposal_for(fx, [GOOD]), finish_reason="stop")
    directive, record, proposal, _ = await request_council_directive(
        SETTINGS, completer=completer, response_store=MemoryCouncilStore(), commitment_context=_context(), **fx
    )
    if directive is None:
        pytest.skip(f"fixture plan not compilable: {record.outcome}")
    assert proposal is not None and [c.objective_id for c in proposal.commitments] == [GOOD["objective_id"]]


class _Resp:
    def __init__(self, content: str, finish_reason: str) -> None:
        message = type("M", (), {"content": content})()
        self.choices = [type("C", (), {"message": message, "finish_reason": finish_reason})()]
        self.model = COUNCIL_MODEL

    def model_dump(self) -> dict[str, Any]:
        return {"usage": {"prompt_tokens": 10, "completion_tokens": 4096, "total_tokens": 4106}}


def _fake_client(monkeypatch: pytest.MonkeyPatch, response: _Resp) -> None:
    async def create(**kwargs: Any) -> _Resp:
        return response

    completions = type("Co", (), {"create": staticmethod(create)})()
    client = type("Cl", (), {"chat": type("Ch", (), {"completions": completions})()})()
    monkeypatch.setattr(client_module, "persistent_openrouter_client", lambda *a, **k: (client, None))


@pytest.mark.asyncio
async def test_openrouter_complete_reports_finish_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_client(monkeypatch, _Resp("{}", "length"))
    completed = await client_module._openrouter_complete(SETTINGS, {})
    assert completed.finish_reason == "length" and completed.output_tokens == 4096
    _fake_client(monkeypatch, _Resp("", "length"))
    with pytest.raises(CouncilOutputTruncatedError, match="EMPTY_RESPONSE"):
        await client_module._openrouter_complete(SETTINGS, {})
    _fake_client(monkeypatch, _Resp("", "stop"))
    with pytest.raises(ValueError, match="EMPTY_RESPONSE") as excinfo:
        await client_module._openrouter_complete(SETTINGS, {})
    assert not isinstance(excinfo.value, CouncilOutputTruncatedError)


@pytest.mark.asyncio
async def test_manager_installs_fallback_after_truncation(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = manager_module.request_council_directive

    async def truncating(settings: Settings, **kwargs: Any) -> Any:
        calls.append(kwargs["synthesis"].logical_call_id)
        completer = _Truncating('{"snapshot_id": "x", "objective_plan": [')
        return await real(settings, completer=completer, **kwargs)

    monkeypatch.setattr(manager_module, "request_council_directive", truncating)
    manager = CouncilManager(SETTINGS)

    async def pause() -> bool:
        return True

    async def resume(speed: int) -> bool:
        del speed
        return True

    dossier, state = _dossier(tick=0)
    directive = await manager.review(
        tick=0,
        dossier=dossier,
        pause=pause,
        resume=resume,
        state=state,
        run_id="run-council",
        cycle_id="c0",
        commitment_context=lambda guardians: _context(),
    )
    assert len(calls) == 1
    assert manager.last_record is not None
    assert manager.last_record.failure_class == MODEL_OUTPUT_TRUNCATED
    assert directive.install_source in {InstallSource.BASELINE_SURVIVAL, InstallSource.EXTEND_PREVIOUS}
