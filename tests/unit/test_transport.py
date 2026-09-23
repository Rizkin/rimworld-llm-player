from __future__ import annotations

import httpx
import pytest
import respx

from rimplayer.models import TransportCategory
from rimplayer.transport import Transport, classify_response


def test_envelope_success() -> None:
    result = classify_response(
        method="GET",
        route="/api/v1/version",
        http_status=200,
        raw_text='{"success": true, "data": {"v": 1}, "errors": [], "warnings": []}',
        is_mutation=False,
    )
    assert result.category == TransportCategory.TRANSPORT_SUCCESS
    assert result.envelope is not None
    assert result.envelope.success is True


def test_http_500_with_api_refusal() -> None:
    result = classify_response(
        method="GET",
        route="/api/v1/game/state",
        http_status=500,
        raw_text='{"success": false, "errors": ["not found"], "warnings": []}',
        is_mutation=False,
    )
    assert result.category == TransportCategory.API_FAILURE
    assert result.api_refused


def test_partial_acceptance() -> None:
    result = classify_response(
        method="POST",
        route="/api/v1/pawn/job",
        http_status=200,
        raw_text='{"success": true, "errors": [], "warnings": ["Pawn 42 could not accept job"]}',
        is_mutation=True,
    )
    assert result.category == TransportCategory.PARTIAL_ACCEPTANCE


def test_unparseable() -> None:
    result = classify_response(
        method="GET",
        route="/x",
        http_status=200,
        raw_text="<html>nope</html>",
        is_mutation=False,
    )
    assert result.category == TransportCategory.UNPARSEABLE_RESPONSE


@pytest.mark.asyncio
async def test_get_retry_on_network(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    transport = Transport("http://127.0.0.1:8765")

    async def boom(*_a: object, **_k: object) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("down")

    monkeypatch.setattr(transport._client, "request", boom)
    result = await transport.request("GET", "/api/v1/version")
    assert result.category == TransportCategory.NETWORK_FAILURE
    assert calls["n"] == 3
    await transport.aclose()


@pytest.mark.asyncio
async def test_get_max_read_retries_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    transport = Transport("http://127.0.0.1:8765")

    async def boom(*_a: object, **_k: object) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("down")

    monkeypatch.setattr(transport._client, "request", boom)
    result = await transport.request("GET", "/api/v1/version", max_read_retries=0)
    assert result.category == TransportCategory.NETWORK_FAILURE
    assert calls["n"] == 1
    await transport.aclose()


@pytest.mark.asyncio
async def test_mutation_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    transport = Transport("http://127.0.0.1:8765")

    async def boom(*_a: object, **_k: object) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(transport._client, "request", boom)
    result = await transport.request(
        "POST", "/api/v1/pawn/edit/status", json_body={"pawn_id": 1, "is_drafted": True}
    )
    assert result.category == TransportCategory.NETWORK_FAILURE
    assert calls["n"] == 1
    await transport.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_get_with_body_opt_in() -> None:
    respx.get("http://127.0.0.1:8765/api/v1/map/things-at").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": [], "errors": [], "warnings": []}
        )
    )
    transport = Transport("http://127.0.0.1:8765")
    result = await transport.request(
        "GET",
        "/api/v1/map/things-at",
        json_body={"x": 1, "z": 1},
        allow_get_body=True,
    )
    assert result.ok
    await transport.aclose()


@pytest.mark.asyncio
async def test_get_timeouts_stop_after_two(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    transport = Transport("http://127.0.0.1:8765")

    async def boom(*_a: object, **_k: object) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(transport._client, "request", boom)
    result = await transport.request("GET", "/api/v1/version")
    assert result.category == TransportCategory.NETWORK_FAILURE
    assert calls["n"] == 2
    assert transport.queue_health.state.value == "SUSPECTED_WEDGED"
    blocked = await transport.request("GET", "/api/v1/game/state")
    assert blocked.error_message is not None and "wedged" in blocked.error_message
    assert calls["n"] == 2
    await transport.aclose()


@pytest.mark.asyncio
async def test_lifecycle_exclusive_blocks_non_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    transport = Transport("http://127.0.0.1:8765")
    transport.lifecycle_exclusive = True

    async def boom(*_a: object, **_k: object) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("should not run")

    monkeypatch.setattr(transport._client, "request", boom)
    blocked = await transport.request("GET", "/api/v1/game/state")
    assert blocked.error_message == "lifecycle exclusive mode"
    assert calls["n"] == 0
    allowed = await transport.request("GET", "/api/v1/version", lifecycle=True, max_read_retries=0)
    assert allowed.category == TransportCategory.NETWORK_FAILURE
    assert calls["n"] == 1
    await transport.aclose()


@pytest.mark.asyncio
async def test_quiet_network_does_not_warn(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    transport = Transport("http://127.0.0.1:8765")

    async def boom(*_a: object, **_k: object) -> httpx.Response:
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(transport._client, "request", boom)
    with caplog.at_level("INFO"):
        result = await transport.request(
            "GET",
            "/api/v1/version",
            max_read_retries=0,
            quiet_network=True,
        )
    assert result.category == TransportCategory.NETWORK_FAILURE
    assert any("waiting for RIMAPI" in rec.message for rec in caplog.records)
    assert not any(rec.levelname == "WARNING" and "network failure" in rec.message for rec in caplog.records)
    await transport.aclose()
