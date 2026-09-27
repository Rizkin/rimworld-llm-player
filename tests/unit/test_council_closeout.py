"""Offline tests for GUARDIAN-COUNCIL-CLOSEOUT-01 Stage A: timeout + Gate 2."""

from __future__ import annotations

import httpx
import pytest
from openai import APITimeoutError

from rimplayer.cloud.failures import classify_http_failure, classify_timeout_chain, failure_details
from rimplayer.config import Settings
from rimplayer.council.client import (
    COUNCIL_CONNECT_TIMEOUT_SECONDS,
    COUNCIL_READ_TIMEOUT_SECONDS,
    assert_council_timeout_profile,
)
from rimplayer.council.models import GUARDIAN_RANK
from rimplayer.planner.cloud import CLOUD_TIMEOUT_SECONDS
from rimplayer.planner.openrouter_client import (
    clear_openrouter_client_cache,
    openrouter_cache_key,
    persistent_openrouter_client,
    timeout_profile,
)


def test_timeout_chain_connect_not_read() -> None:
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    inner = httpx.ConnectTimeout("connect timed out", request=req)
    try:
        raise APITimeoutError(request=req) from inner
    except APITimeoutError as exc:
        assert classify_timeout_chain(exc) == "CONNECT_TIMEOUT"
        assert classify_http_failure(exc) == "CONNECT_TIMEOUT"
        details = failure_details(exc)
        assert details["failure_class"] == "CONNECT_TIMEOUT"
        assert any(item["type"] == "ConnectTimeout" for item in details["timeout_chain"])


def test_timeout_chain_read() -> None:
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    inner = httpx.ReadTimeout("read timed out", request=req)
    try:
        raise APITimeoutError(request=req) from inner
    except APITimeoutError as exc:
        assert classify_http_failure(exc) == "READ_TIMEOUT"


def test_timeout_chain_pool() -> None:
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    inner = httpx.PoolTimeout("pool timed out", request=req)
    try:
        raise APITimeoutError(request=req) from inner
    except APITimeoutError as exc:
        assert classify_http_failure(exc) == "POOL_TIMEOUT"


def test_council_timeout_profile_assert_and_cache_identity() -> None:
    clear_openrouter_client_cache()
    settings = Settings(
        openrouter_api_key="sk-test-closeout",
        openrouter_base_url="https://openrouter.ai/api/v1",
    )
    evidence = assert_council_timeout_profile(settings)
    assert evidence["ok"] is True
    assert evidence["effective_timeout"]["connect"] == COUNCIL_CONNECT_TIMEOUT_SECONDS
    assert evidence["effective_timeout"]["read"] == COUNCIL_READ_TIMEOUT_SECONDS
    assert float(CLOUD_TIMEOUT_SECONDS) < COUNCIL_READ_TIMEOUT_SECONDS

    short_key = openrouter_cache_key(settings, connect_timeout=10.0, read_timeout=20.0)
    council_key = openrouter_cache_key(
        settings,
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    assert short_key != council_key

    short_client, short_timeout = persistent_openrouter_client(
        settings, connect_timeout=10.0, read_timeout=20.0
    )
    council_client, council_timeout = persistent_openrouter_client(
        settings,
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    assert short_client is not council_client
    assert timeout_profile(short_timeout)["read"] == 20.0
    assert timeout_profile(council_timeout)["read"] == 90.0
    clear_openrouter_client_cache()


def test_gate2_false_negative_shape_without_snapshot_stamp() -> None:
    """Previous live-qual reports had no snapshot_id → Gate 2 false-negative."""
    from tools.guardian_council_live_qual.run_live_qual import evaluate_guardian_gate

    snapshot_id = "council-run-c0"
    bare = [{"guardian_id": g.value} for g in GUARDIAN_RANK]
    assert len(bare) == 10
    bad = evaluate_guardian_gate(bare, snapshot_id=snapshot_id)
    assert bad["passed"] is False
    assert bad["GUARDIAN_SNAPSHOT_MISMATCHES"] == 10

    stamped = [{**row, "snapshot_id": snapshot_id} for row in bare]
    good = evaluate_guardian_gate(stamped, snapshot_id=snapshot_id)
    assert good["passed"] is True
    assert good["GUARDIAN_SNAPSHOT_MISMATCHES"] == 0


def test_gate2_rejects_wrong_or_partial_ids() -> None:
    from tools.guardian_council_live_qual.run_live_qual import evaluate_guardian_gate

    snapshot_id = "council-x"
    rows = [{"guardian_id": g.value, "snapshot_id": snapshot_id} for g in list(GUARDIAN_RANK)[:9]]
    assert evaluate_guardian_gate(rows, snapshot_id=snapshot_id)["passed"] is False
