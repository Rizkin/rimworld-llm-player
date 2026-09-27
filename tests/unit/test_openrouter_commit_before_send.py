"""OpenRouter commit-before-send + secret redaction offline proof."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer.config import Settings
from rimplayer.council.client import (
    OBSERVABILITY_FAILURE,
    STORED_FULL,
    commit_sanitized_request,
    request_council_directive,
    sanitize_provider_payload,
)
from rimplayer.council.store import MemoryCouncilStore
from rimplayer.dashboard.projection import _openrouter_call_view
from rimplayer.ledger import Ledger

SENTINEL = "sk-or-v1-SENTINEL_SECRET_DO_NOT_LEAK_9f3a"


def test_sanitize_provider_payload_redacts() -> None:
    blob = sanitize_provider_payload({"Authorization": f"Bearer {SENTINEL}", "x": 1})
    assert SENTINEL not in blob["text"]
    assert blob["sha256"]
    assert blob["size"] > 0


def test_commit_before_send_persists_redacted_request(tmp_path: Path) -> None:
    store = MemoryCouncilStore()
    status, blob = commit_sanitized_request(
        store,
        logical_call_id="logical-1",
        provider_call_id="pcid-1",
        request={
            "model": "qwen/qwen3.7-flash",
            "messages": [{"role": "user", "content": "plan"}],
            "api_key": SENTINEL,
            "Authorization": f"Bearer {SENTINEL}",
        },
        run_id="run-secret",
        artifacts_dir=tmp_path / "artifacts",
    )
    assert status == STORED_FULL
    verified = store.get_provider_request("logical-1")
    assert verified is not None
    dump = json.dumps(verified) + json.dumps(blob)
    assert SENTINEL not in dump
    assert "redacted" in dump.lower()

    ledger = Ledger(tmp_path / "council.sqlite3")
    ledger.save_council_cycle(
        run_id="run-secret",
        cycle_id="c1",
        snapshot_id="snap-1",
        material_hash="mat-1",
        packet_hash="pkt-1",
        logical_call_id="logical-1",
        reports_json="[]",
        arbiter_json="{}",
        call_record_json=json.dumps(
            {
                "model": "qwen/qwen3.7-flash",
                "requested_model": "qwen/qwen3.7-flash",
                "provider_call_id": "pcid-1",
                "sanitized_request": blob,
                "request_storage": STORED_FULL,
            }
        ),
        provider_metadata_json=json.dumps(
            {
                "provider_call_id": "pcid-1",
                "sanitized_request": blob,
                "request_storage": STORED_FULL,
            }
        ),
        raw_response='{"ok":true}',
    )
    row = ledger.get_council_cycle("run-secret", "c1")
    assert row is not None
    assert SENTINEL not in json.dumps(dict(row))
    view = _openrouter_call_view(
        {
            "call_record": json.loads(str(row["call_record_json"])),
            "provider_metadata": json.loads(str(row["provider_metadata_json"])),
            "raw_response": row["raw_response"],
        }
    )
    feed = json.dumps(view.model_dump(mode="json"))
    assert SENTINEL not in feed
    assert view.request_persisted is True
    ledger.close()


@pytest.mark.asyncio
async def test_failed_commit_does_not_send(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(ai_mode="hybrid", artifacts_dir=tmp_path / "artifacts")
    sent: list[object] = []

    async def completer(request: dict[str, Any]) -> Any:
        sent.append(request)
        return SimpleNamespace(
            content="{}",
            latency_ms=1.0,
            resolved_model="qwen/qwen3.7-flash",
            provider="openrouter",
        )

    # Patch packet builders so we reach commit without constructing full council models.
    monkeypatch.setattr(
        "rimplayer.council.client.assert_council_model",
        lambda _s: "qwen/qwen3.7-flash",
    )
    monkeypatch.setattr(
        "rimplayer.council.client.build_council_packet",
        lambda **_k: SimpleNamespace(model_dump_json=lambda: "{}"),
    )
    monkeypatch.setattr(
        "rimplayer.council.client.council_request_body",
        lambda **_k: {"model": "qwen/qwen3.7-flash", "messages": []},
    )

    synthesis = SimpleNamespace(logical_call_id="logical-fail", synthesis_packet_hash="h")
    directive, record, _p, _c = await request_council_directive(
        settings,
        snapshot=SimpleNamespace(),  # type: ignore[arg-type]
        reports=[],
        arbiter=SimpleNamespace(),  # type: ignore[arg-type]
        digest=SimpleNamespace(),  # type: ignore[arg-type]
        pruned_candidates=[],
        synthesis=synthesis,  # type: ignore[arg-type]
        completer=completer,
        response_store=None,
        run_id="run-x",
    )
    assert directive is None
    assert sent == []
    assert record.failure_class == OBSERVABILITY_FAILURE


@pytest.mark.asyncio
async def test_commit_then_send_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(ai_mode="hybrid", artifacts_dir=tmp_path / "artifacts")
    store = MemoryCouncilStore()
    order: list[str] = []

    real_commit = store.commit_provider_request

    def tracking_commit(logical_call_id: str, **kwargs: Any) -> str:
        order.append("commit")
        return real_commit(logical_call_id, **kwargs)

    store.commit_provider_request = tracking_commit  # type: ignore[method-assign]

    async def completer(request: dict[str, Any]) -> Any:
        order.append("send")
        return SimpleNamespace(
            content='{"objective_plan":[],"strategic_intent":"hold","hard_constraints":[]}',
            latency_ms=1.0,
            resolved_model="qwen/qwen3.7-flash",
            provider="openrouter",
            input_tokens=1,
            output_tokens=1,
            total_tokens=2,
            reported_cost_usd=0.0,
        )

    monkeypatch.setattr(
        "rimplayer.council.client.assert_council_model",
        lambda _s: "qwen/qwen3.7-flash",
    )
    monkeypatch.setattr(
        "rimplayer.council.client.build_council_packet",
        lambda **_k: SimpleNamespace(model_dump_json=lambda: "{}"),
    )
    monkeypatch.setattr(
        "rimplayer.council.client.council_request_body",
        lambda **_k: {
            "model": "qwen/qwen3.7-flash",
            "messages": [],
            "api_key": SENTINEL,
        },
    )

    synthesis = SimpleNamespace(logical_call_id="logical-2", synthesis_packet_hash="h2")
    _d, record, _p, _c = await request_council_directive(
        settings,
        snapshot=SimpleNamespace(),  # type: ignore[arg-type]
        reports=[],
        arbiter=SimpleNamespace(),  # type: ignore[arg-type]
        digest=SimpleNamespace(),  # type: ignore[arg-type]
        pruned_candidates=[],
        synthesis=synthesis,  # type: ignore[arg-type]
        completer=completer,
        response_store=store,
        run_id="run-order",
    )
    assert order == ["commit", "send"]
    assert record.provider_call_id
    assert record.request_storage == STORED_FULL
    assert SENTINEL not in json.dumps(record.sanitized_request or {})
