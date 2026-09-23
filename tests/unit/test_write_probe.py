from __future__ import annotations

from pathlib import Path

from rimplayer.models import ActionResult
from rimplayer.write_probe import (
    classify_run_in_background_verify,
    empty_write_capabilities,
    enabled_work_type,
    getter_enabled,
    load_write_capabilities,
    persist_write_capabilities,
    status_for_action,
    step_done,
    unfocused_probe_record,
)


def test_checkpoint_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "capabilities.json"
    caps = empty_write_capabilities()
    assert caps["growing"]["status"] == "NOT_RUN"
    caps["draft"] = {"status": "PASS", "result": "SUCCESS"}
    persist_write_capabilities(path, caps)
    loaded = load_write_capabilities(path)
    assert step_done(loaded["draft"])
    assert not step_done(loaded["pause"])
    assert step_done({"status": "FAIL_UPSTREAM"})
    assert step_done({"status": "SKIPPED"})


def test_status_for_action() -> None:
    assert status_for_action(ActionResult.SUCCESS) == "PASS"
    assert status_for_action(ActionResult.ALREADY_SATISFIED) == "ALREADY_SATISFIED"
    assert status_for_action(ActionResult.FAILED_VERIFIED) == "FAIL"


def test_unfocused_probe_needs_three_successes() -> None:
    assert getter_enabled(True) is True
    assert getter_enabled(False) is False
    assert getter_enabled({"enabled": True}) is False
    passed = unfocused_probe_record([True, True, True, True])
    assert passed["status"] == "PASS"
    assert passed["unfocused_api_safe"] is True
    failed = unfocused_probe_record([True, False])
    assert failed["status"] == "FAIL"
    assert failed["unfocused_api_safe"] is False


def test_enabled_work_type_skips_disabled() -> None:
    colonists = [
        {
            "pawn": {"id": 686, "name": "Blackburn"},
            "detailes": {
                "work_info": {
                    "work_priorities": [
                        {"work_type": "Hauling", "priority": 0, "is_totally_disabled": True},
                        {"work_type": "Firefighter", "priority": 3, "is_totally_disabled": False},
                    ]
                }
            },
        }
    ]
    assert enabled_work_type(colonists, 686) == "Firefighter"
    assert enabled_work_type(colonists, 1) is None


def test_stale_cached_getter_is_not_setter_failure(tmp_path: Path) -> None:
    assert (
        classify_run_in_background_verify(
            post_accepted=True, getter_after=False, cache_flushed=False
        )
        == "UNVERIFIED_CACHE_STALE"
    )
    assert (
        classify_run_in_background_verify(
            post_accepted=True, getter_after=True, cache_flushed=True
        )
        == "PASS"
    )
    assert (
        classify_run_in_background_verify(
            post_accepted=True, getter_after=False, cache_flushed=True
        )
        == "FALLBACK_PREFS"
    )
    assert (
        classify_run_in_background_verify(
            post_accepted=False, getter_after=False, cache_flushed=True
        )
        == "FAIL"
    )
    path = tmp_path / "capabilities.json"
    persist_write_capabilities(
        path,
        {
            **empty_write_capabilities(),
            "run_in_background": {
                "status": "FAIL",
                "result": "SUCCESS",
                "run_in_background": False,
                "cache_flushed": False,
            },
        },
    )
    loaded = load_write_capabilities(path)
    assert loaded["run_in_background"]["status"] == "UNVERIFIED_CACHE_STALE"
    assert not step_done(loaded["run_in_background"])
