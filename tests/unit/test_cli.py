from __future__ import annotations

from pathlib import Path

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
    parser.parse_args(["smoke", "lifecycle"])
    parser.parse_args(["smoke", "lifecycle", "--cycles", "1"])
    parser.parse_args(["smoke", "observer"])
    parser.parse_args(["smoke", "observer", "--days", "1"])
    parser.parse_args(["smoke", "replay"])
    parser.parse_args(["smoke", "day0"])
    parser.parse_args(["smoke", "day0", "--climates", "arid", "cold", "resource_constrained"])
    parser.parse_args(["smoke", "day0", "--days", "3", "--climates", "temperate", "arid", "cold"])
    parser.parse_args(["smoke", "combat"])
    parser.parse_args(["smoke", "planner"])
    parser.parse_args(["smoke", "cloud"])
    parser.parse_args(["smoke", "hybrid"])
    parser.parse_args(["smoke", "regression"])
    parser.parse_args(["smoke", "random"])
    parser.parse_args(["planner-eval", "needle"])
    parser.parse_args(["planner-eval", "cloud"])
    parser.parse_args(["planner-eval", "compare"])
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


@pytest.mark.asyncio
async def test_smoke_fails_unless_requested_cycles_complete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from rimplayer.cli import cmd_smoke
    from rimplayer.config import Settings
    from rimplayer.launcher import prepare_isolated_data

    savedata = tmp_path / "rimworld_data"
    prepare_isolated_data(savedata)
    settings = Settings(rimworld_savedata_dir=savedata, rimplayer_db=tmp_path / "db.sqlite3")
    monkeypatch.setattr(
        "rimplayer.cli.Launcher.assert_unattended_executable",
        lambda self: savedata,
    )

    class FakeTransport:
        async def aclose(self) -> None:
            return None

    class FakeLedger:
        def start_run(self, **_kwargs: object) -> str:
            return "run"

        def start_timeline(self, _run_id: str) -> str:
            return "timeline"

        def close(self) -> None:
            return None

    class FakeSaves:
        run_id: str | None = None
        timeline_id: str | None = None

    class FakeContext:
        run_id: str | None = None
        timeline_id: str | None = None

    class FakeExecutor:
        context = FakeContext()

    class FakeLife:
        async def run_gate1_cycle(self, *, cycle: int) -> dict[str, object]:
            if cycle == 1:
                return {"cycle": 1, "ok": True}
            return {"cycle": cycle, "ok": False, "reason": "stopped"}

    monkeypatch.setattr(
        "rimplayer.cli._runtime",
        lambda _settings: (
            FakeTransport(),
            FakeLedger(),
            None,
            FakeExecutor(),
            FakeLife(),
            FakeSaves(),
            None,
            None,
        ),
    )
    code = await cmd_smoke(settings, "lifecycle", 3)
    captured = capsys.readouterr().out
    assert code == 2
    assert '"requested_cycles": 3' in captured
    assert '"completed_cycles": 2' in captured
    assert '"successful_cycles": 1' in captured
    assert '"ok": false' in captured.lower() or '"ok": False' in captured
