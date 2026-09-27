from __future__ import annotations

import httpx
import pytest
import respx

from rimplayer.bind_facts import bind_facts_from_probes
from rimplayer.capabilities import extract_version
from rimplayer.cli import build_parser, probe_doctor_rimapi_urls


def test_cli_surface() -> None:
    parser = build_parser()
    parser.parse_args(["doctor"])
    parser.parse_args(["probe"])
    parser.parse_args(["probe", "--live-write"])
    parser.parse_args(["probe", "--live-write", "--resume"])
    parser.parse_args(["observe"])
    parser.parse_args(["run", "--no-ai"])
    parser.parse_args(["run", "--local-ai"])
    parser.parse_args(["run", "--cloud-ai"])
    parser.parse_args(["run", "--hybrid-ai", "--max-days", "15"])
    parser.parse_args(["run", "--hybrid-ai", "--max-days", "3", "--strategic-epoch-days", "1"])
    parser.parse_args(["benchmark", "--runs", "12", "--random-tiles"])
    parser.parse_args(["benchmark", "--runs", "12", "--random-tiles", "--register-only"])
    parser.parse_args(["benchmark", "--runs", "30", "--random-tiles"])
    parser.parse_args(["report", "abc"])
    parser.parse_args(["dashboard"])
    parser.parse_args(["dashboard", "--port", "8787"])
    parser.parse_args(["dashboard-check"])
    parser.parse_args(["dashboard-check", "--run-id", "abc"])
    parser.parse_args(["qualify", "soak"])
    parser.parse_args(["qualify", "soak", "--days", "50"])
    parser.parse_args(["qualify", "soak", "--days", "50", "--live"])
    parser.parse_args(["qualify", "scenario", "survival-open"])
    parser.parse_args(["capabilities", "discover"])
    parser.parse_args(["capabilities", "certify", "--safe-only"])


_VERSION_OK = {"success": True, "data": {"version": "1.10.0"}, "errors": [], "warnings": []}


@pytest.mark.asyncio
@respx.mock
async def test_doctor_probe_uses_configured_url_first() -> None:
    respx.get("http://127.0.0.1:8765/api/v1/version").mock(
        return_value=httpx.Response(200, json=_VERSION_OK)
    )
    ipv6 = respx.get("http://[::1]:8765/api/v1/version").mock(
        return_value=httpx.Response(200, json=_VERSION_OK)
    )
    scan = await probe_doctor_rimapi_urls("http://127.0.0.1:8765")
    assert scan["configured_url"] == "http://127.0.0.1:8765"
    assert scan["first_reachable_url"] == "http://127.0.0.1:8765"
    assert [item["url"] for item in scan["attempts"]] == ["http://127.0.0.1:8765"]
    assert ipv6.call_count == 0


@pytest.mark.asyncio
@respx.mock
async def test_doctor_probe_reports_alternate_without_rewriting() -> None:
    respx.get("http://127.0.0.1:8765/api/v1/version").mock(
        side_effect=httpx.ConnectError("refused")
    )
    respx.get("http://[::1]:8765/api/v1/version").mock(
        return_value=httpx.Response(400, text="<h1>Bad Request (Invalid host)</h1>")
    )
    respx.get("http://localhost:8765/api/v1/version").mock(
        return_value=httpx.Response(200, json=_VERSION_OK)
    )
    configured = "http://127.0.0.1:8765"
    scan = await probe_doctor_rimapi_urls(configured)
    assert scan["configured_url"] == configured
    assert scan["first_reachable_url"] == "http://localhost:8765"
    assert [item["url"] for item in scan["attempts"]] == [
        "http://127.0.0.1:8765",
        "http://[::1]:8765",
        "http://localhost:8765",
    ]


def test_extract_version_live_rim_world_version_field() -> None:
    info = extract_version(
        {
            "rim_world_version": "1.5.4063",
            "mod_version": "1.10.0",
            "api_version": "v1",
        }
    )
    assert info.rimworld_version == "1.5.4063"
    assert info.rimapi_version == "1.10.0"
    assert info.api_version == "v1"


def test_bind_facts_keep_listener_distinct_from_localhost() -> None:
    facts = bind_facts_from_probes(
        "http://localhost:8765",
        [
            {"url": "http://localhost:8765", "ok": True},
            {"url": "http://127.0.0.1:8765", "ok": False},
            {"url": "http://[::1]:8765", "ok": False},
        ],
        "http://localhost:8765",
        previous={
            "resolved_listener": "::1:8765",
            "run_in_background": True,
            "unfocused_api_safe": True,
        },
    )
    assert facts["configured_url"] == "http://localhost:8765"
    assert facts["resolved_listener"] == "::1:8765"
    assert facts["hostname_usable"] is True
    assert facts["ipv4_loopback"] is False
    assert facts["ipv6_literal_http_usable"] is False
    assert facts["run_in_background"] is True
    assert facts["unfocused_api_safe"] is True


def test_product_cli_dropped_non_product_commands() -> None:
    """MINIMAL-CORE-02: smoke/planner-eval/latency/kb/rag removed from product CLI."""
    parser = build_parser()
    choices = set(parser._subparsers._group_actions[0].choices)
    for dropped in ("smoke", "planner-eval", "latency", "kb", "rag"):
        assert dropped not in choices
