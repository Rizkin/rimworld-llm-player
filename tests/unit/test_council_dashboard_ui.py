"""Offline fixture: Guardian Council dashboard projection."""

from __future__ import annotations

from datetime import UTC, datetime

from rimplayer.council.client import COUNCIL_MODEL
from rimplayer.council.dashboard_view import enrich_council_dashboard_block, guardians_from_reports
from rimplayer.council.models import GUARDIAN_RANK
from rimplayer.dashboard.models import CouncilPanel
from rimplayer.dashboard.projection import _council_panel


def _fixture_reports() -> list[dict]:
    return [
        {
            "guardian_id": g.value,
            "severity": "LOW" if i else "CRITICAL",
            "risks": [f"risk-{g.value}"],
            "candidates": [{"objective_id": f"obj.{i}", "guardian_id": g.value}],
        }
        for i, g in enumerate(GUARDIAN_RANK)
    ]


def test_council_panel_projection_provider_success() -> None:
    reports = _fixture_reports()
    raw = enrich_council_dashboard_block(
        {
            "enabled_setting": True,
            "status_label": "ACTIVE",
            "run_id": "run-closeout",
            "snapshot_id": "council-run-closeout-c0",
            "directive_id": "council-abc123",
            "install_source": "PROVIDER",
            "model": COUNCIL_MODEL,
            "reports": reports,
            "guardians": guardians_from_reports(reports),
            "arbiter": {"deferred_conflicts": ["steel contested"]},
            "grand_state": "DISABLED",
            "commander_state": "DISABLED",
            "input_tokens": 11,
            "output_tokens": 22,
            "total_tokens": 33,
            "reported_cost_usd": 0.002,
            "call_record": {
                "model": COUNCIL_MODEL,
                "logical_call_id": "logic-1",
                "provider_success": True,
                "schema_valid": True,
                "semantic_valid": True,
                "outcome": "ok",
                "input_tokens": 11,
                "output_tokens": 22,
                "total_tokens": 33,
                "reported_cost_usd": 0.002,
            },
            "raw_response": '{"directive_id":"council-abc123"}',
        }
    )
    panel = _council_panel(raw)
    assert isinstance(panel, CouncilPanel)
    assert panel.present is True
    assert panel.strategy_system == "GUARDIAN_COUNCIL"
    assert panel.model == COUNCIL_MODEL
    assert panel.directive_id == "council-abc123"
    assert panel.is_qwen_success is True
    assert panel.guardian_count == 10
    assert panel.guardians[0]["rank"] == 1
    assert panel.grand_state == "LEGACY"
    assert panel.commander_state == "DISABLED"
    assert "LEGACY" in panel.legacy_label
    assert panel.openrouter.present is True
    assert panel.openrouter.logical_call_id == "logic-1"
    assert panel.openrouter.total_tokens == 33
    assert panel.openrouter.response.size > 0
    assert panel.openrouter.response.sha256
    assert panel.openrouter.response.truncated is False


def test_openrouter_sanitize_redacts_and_caps() -> None:
    from rimplayer.dashboard.projection import _sanitize_payload

    huge = "x" * (128 * 1024 + 50)
    view = _sanitize_payload({"api_key": "sk-secret", "body": huge})
    assert view.truncated is True
    assert view.size > 128 * 1024
    assert view.text is not None
    assert "sk-secret" not in view.text
    assert "[redacted]" in view.text
    assert len(view.text.encode("utf-8")) <= 128 * 1024


def test_council_panel_baseline_not_qwen_success() -> None:
    panel = _council_panel(
        enrich_council_dashboard_block(
            {
                "enabled_setting": True,
                "status_label": "BASELINE",
                "run_id": "run-x",
                "snapshot_id": "snap-x",
                "directive_id": "baseline-1",
                "install_source": "BASELINE_SURVIVAL",
                "failure_class": "CONNECT_TIMEOUT",
                "reports": _fixture_reports(),
            }
        )
    )
    assert panel.is_qwen_success is False
    assert panel.install_source == "BASELINE_SURVIVAL"
    assert "fallback" in (panel.install_label or "").lower() or "Deterministic" in (panel.install_label or "")


def test_normalize_empty_council_panel() -> None:
    panel = _council_panel(None)
    assert panel.present is False
    _ = datetime.now(UTC)  # keep import used if linters complain
