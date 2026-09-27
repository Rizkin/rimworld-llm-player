#!/usr/bin/env python3
"""LIVE-HIERARCHY-CONFIRM-01: one Day-0 identity-chain confirmation.

Production code must not import this module. No prompt/cadence/schema/policy/
install/fallback/stamp-threshold/pause behavior changes.
Wraps produce / fresh_stamp / pause for capture only.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import sys
import time
import traceback
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from rimplayer.cli import _runtime  # noqa: E402
from rimplayer.config import Settings, get_settings, reset_settings  # noqa: E402
from rimplayer.demo_start import ensure_playing_colony  # noqa: E402
from rimplayer.grand_strategy.manager import GrandStrategyManager  # noqa: E402
from rimplayer.grand_strategy.pause import PauseOwner  # noqa: E402
from rimplayer.grand_strategy.review import run_nested_review as _orig_run_nested_review  # noqa: E402
from rimplayer.launcher import (  # noqa: E402
    USER_LUDEON_CONFIG,
    LaunchError,
    Launcher,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.loop import GameLoop  # noqa: E402
from rimplayer.planner.cloud import has_cloud_credentials  # noqa: E402
from rimplayer.planner.cloud_preflight import hierarchy_cloud_preflight  # noqa: E402

from tools.live_hierarchy_qual.run_live_hierarchy_qual import (  # noqa: E402
    diagnose_openrouter_credentials,
    git_meta,
    non_secret_config,
    production_settings,
    sha256_file,
    write_json,
)

TASK = "LIVE-HIERARCHY-CONFIRM-01"
ART_ROOT = ROOT / "artifacts" / "live_hierarchy_confirm_01"
CLOSEOUT_MANIFEST = (
    ROOT
    / "artifacts"
    / "live_hierarchy_closeout_01"
    / "20260924T141534Z"
    / "ISOLATION_MANIFEST.json"
)
FORBIDDEN_PRIOR_RUN_ID = "4a73a3ff-bcff-4d52-bbec-355fd47c01ab"
MAX_WALL_SECONDS = 25 * 60
SAME_MATERIAL_THRESHOLD = 2500
FROZEN_EXCLUSIONS = ("Player.log", "Player-prev.log")
SURVIVALIST_BASELINE = "Survivalist baseline: survive first, then follow the personality."


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def load_frozen_exclusions(manifest_path: Path) -> list[str]:
    """Freeze exclusion list from closeout ISOLATION_MANIFEST before launch."""
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    corrected = payload.get("corrected_manifest_definition") or {}
    recorded = corrected.get("recorded_but_excluded_from_pass_fail") or []
    paths = [str(item.get("path") or "").replace("\\", "/") for item in recorded if item.get("path")]
    if paths != list(FROZEN_EXCLUSIONS):
        raise RuntimeError(
            f"frozen exclusions must be exactly {list(FROZEN_EXCLUSIONS)}; got {paths}"
        )
    return list(FROZEN_EXCLUSIONS)


def profile_manifest_hashed(root: Path) -> dict[str, Any]:
    """Read-only path/size/mtime/sha256 for the normal Ludeon profile."""
    entries: list[dict[str, Any]] = []
    if not root.exists():
        return {"root": str(root), "exists": False, "entries": []}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        entries.append(
            {
                "path": rel,
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "sha256": sha256_file(path),
            }
        )
    return {
        "root": str(root),
        "exists": True,
        "entry_count": len(entries),
        "entries": entries,
    }


def compare_profiles_protected(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    exclusions: list[str],
) -> dict[str, Any]:
    """Pass/fail on existence+size+sha256 for non-excluded paths. mtime recorded only."""
    excl = {p.replace("\\", "/") for p in exclusions}
    before_map = {
        str(e["path"]).replace("\\", "/"): e for e in (before.get("entries") or [])
    }
    after_map = {
        str(e["path"]).replace("\\", "/"): e for e in (after.get("entries") or [])
    }
    all_paths = sorted(set(before_map) | set(after_map))
    volatile_changed: list[dict[str, Any]] = []
    protected_changed: list[dict[str, Any]] = []
    protected_ok: list[str] = []
    for path in all_paths:
        b = before_map.get(path)
        a = after_map.get(path)
        row = {
            "path": path,
            "before": None
            if b is None
            else {"size": b.get("size"), "sha256": b.get("sha256"), "mtime_ns": b.get("mtime_ns")},
            "after": None
            if a is None
            else {"size": a.get("size"), "sha256": a.get("sha256"), "mtime_ns": a.get("mtime_ns")},
        }
        existence_diff = (b is None) != (a is None)
        size_diff = (None if b is None else b.get("size")) != (None if a is None else a.get("size"))
        hash_diff = (None if b is None else b.get("sha256")) != (
            None if a is None else a.get("sha256")
        )
        integrity_changed = existence_diff or size_diff or hash_diff
        if path in excl:
            if integrity_changed:
                volatile_changed.append(row)
            continue
        if integrity_changed:
            protected_changed.append(row)
        else:
            protected_ok.append(path)
    return {
        "exclusions_frozen": list(exclusions),
        "integrity_signal": "existence+size+sha256",
        "mtime_recorded_not_integrity": True,
        "protected_paths_unchanged": len(protected_changed) == 0,
        "protected_changed": protected_changed,
        "volatile_changed": volatile_changed,
        "protected_ok_count": len(protected_ok),
        "PROFILE_ISOLATION": "PROVEN" if len(protected_changed) == 0 else "FAIL",
    }


class ConfirmCapture:
    """Qual-only capture around produce / fresh_stamp / pause; no behavior change."""

    def __init__(self) -> None:
        self.physical_grand_calls: list[dict[str, Any]] = []
        self.commander_logical_calls = 0
        self.needle_brief_calls = 0
        self.needle_planner_calls = 0
        self.last_needle_brief: dict[str, Any] | None = None
        self.grand_reviews_completed = 0
        self.pause_owned = False
        self._pending: dict[str, Any] | None = None
        self._dossier_tick_for_pending: int | None = None
        self.unexpected: list[str] = []
        self.stop_reason: str | None = None
        self.failure_class: str | None = None

    def note_unexpected(self, reason: str) -> None:
        self.unexpected.append(reason)
        self.failure_class = "UNEXPECTED_PROVIDER_CALL"
        self.stop_reason = "UNEXPECTED_PROVIDER_CALL"


def install_capture_hooks(capture: ConfirmCapture) -> None:
    """Monkeypatch nested review for capture/call-guard only; no behavior change."""
    import rimplayer.grand_strategy.review as review_mod
    import rimplayer.loop as loop_mod

    async def wrapped_run_nested_review(
        grand: GrandStrategyManager,
        epochs: Any,
        *,
        tick: int,
        dossier: Any,
        pause: Any,
        resume: Any,
        produce: Any,
        commander_model: Any,
        persist_epoch: Any = None,
        commander_due: bool = False,
        run_id: str = "",
        timeline_id: str = "",
        fresh_stamp: Any = None,
        rebuild: Any = None,
    ) -> Any:
        async def wrapped_pause() -> bool:
            capture.pause_owned = True
            return await pause()

        async def wrapped_produce(current: Any, validation_error: str | None) -> Any:
            if capture.grand_reviews_completed >= 1:
                capture.note_unexpected("grand_logical_cycle_gt_1")
            from rimplayer.grand_strategy.dossier import stamp_from_dossier

            req_stamp = stamp_from_dossier(current)
            entry: dict[str, Any] = {
                "review_id": f"capture-{uuid.uuid4().hex[:12]}",
                "dossier_tick_sent_to_provider": int(getattr(current, "current_tick", 0) or 0),
                "provider_call_started_at": datetime.now(UTC).isoformat(),
                "pause_owned_during_call": bool(
                    getattr(grand, "pause_owner", PauseOwner.NONE)
                    == PauseOwner.GRAND_STRATEGY_REVIEW
                    or capture.pause_owned
                ),
                "same_material_threshold": SAME_MATERIAL_THRESHOLD,
                "validation_error_present": bool(validation_error),
                "request_stamp": {
                    "timeline_id": req_stamp.timeline_id,
                    "map_id": req_stamp.map_id,
                    "population_ids": list(req_stamp.population_ids),
                    "current_tick": req_stamp.current_tick,
                    "personality_version": req_stamp.personality_version,
                },
            }
            capture._pending = entry
            started = time.perf_counter()
            try:
                plan = await produce(current, validation_error)
                entry["provider_output_strategy_id"] = getattr(plan, "grand_strategy_id", None)
                entry["schema_valid"] = True
                entry["provider_success"] = True
                entry["install_result"] = "pending_stamp_check"
                return plan
            except Exception as exc:
                entry["schema_valid"] = False
                entry["provider_success"] = False
                entry["install_result"] = f"produce_raised:{type(exc).__name__}"
                entry["produce_error"] = f"{type(exc).__name__}: {exc}"[:400]
                raise
            finally:
                entry["provider_call_completed_at"] = datetime.now(UTC).isoformat()
                entry["provider_latency_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
                if grand.records:
                    rec = grand.records[-1]
                    entry["provider_success"] = bool(getattr(rec, "provider_success", False))
                    entry["schema_valid"] = bool(getattr(rec, "schema_valid", False))
                    entry["outcome"] = getattr(rec, "outcome", "")
                    entry["record_latency_ms"] = getattr(rec, "latency_ms", None)
                    entry["failure_class_record"] = getattr(rec, "failure_class", None)
                if len(capture.physical_grand_calls) >= 3 and capture.grand_reviews_completed < 1:
                    # Manager hard-caps at 3; a 4th physical attempt is unexpected.
                    pass
                capture.physical_grand_calls.append(entry)
                capture._pending = None
                if len(capture.physical_grand_calls) > 3:
                    capture.note_unexpected("grand_physical_calls_exceed_manager_cap")

        async def wrapped_fresh_stamp() -> Any:
            if fresh_stamp is None:
                raise RuntimeError("fresh_stamp required for confirm capture")
            from rimplayer.grand_strategy.models import DossierStamp, same_material

            stamp = await fresh_stamp()
            tick_now = int(getattr(stamp, "current_tick", 0) or 0)
            target = None
            for call in reversed(capture.physical_grand_calls):
                if "validation_current_tick" not in call:
                    target = call
                    break
            if target is None and capture._pending is not None:
                target = capture._pending
            if target is not None:
                sent = int(target.get("dossier_tick_sent_to_provider") or 0)
                target["validation_current_tick"] = tick_now
                target["tick_delta"] = abs(tick_now - sent)
                target["tick_gate_exceeded"] = target["tick_delta"] > SAME_MATERIAL_THRESHOLD
                validation = {
                    "timeline_id": getattr(stamp, "timeline_id", None),
                    "map_id": getattr(stamp, "map_id", None),
                    "population_ids": list(getattr(stamp, "population_ids", []) or []),
                    "current_tick": tick_now,
                    "personality_version": getattr(stamp, "personality_version", None),
                }
                target["validation_stamp"] = validation
                req = target.get("request_stamp")
                if isinstance(req, dict):
                    left = DossierStamp.model_validate(req)
                    right = DossierStamp.model_validate(validation)
                    target["predicates"] = {
                        "timeline_match": left.timeline_id == right.timeline_id,
                        "map_match": left.map_id == right.map_id,
                        "population_set_match": set(left.population_ids) == set(right.population_ids),
                        "personality_version_match": left.personality_version
                        == right.personality_version,
                        "tick_within_threshold": abs(left.current_tick - right.current_tick)
                        <= SAME_MATERIAL_THRESHOLD,
                    }
                    target["same_material"] = same_material(left, right)
            return stamp

        async def wrapped_commander_model(epoch_dossier: Any) -> Any:
            capture.commander_logical_calls += 1
            if capture.commander_logical_calls > 1:
                capture.note_unexpected("commander_logical_cycle_gt_1")
            return await commander_model(epoch_dossier)

        orig_review = grand.review

        async def review_with_needle_capture(**kwargs: Any) -> Any:
            orig_needle = kwargs.get("needle")

            async def wrapped_needle(brief: Any) -> None:
                capture.needle_brief_calls += 1
                brief_dump = (
                    brief.model_dump() if hasattr(brief, "model_dump") else {"raw": str(brief)}
                )
                capture.last_needle_brief = brief_dump
                if capture.needle_brief_calls > 1:
                    capture.note_unexpected("needle_brief_gt_1")
                if orig_needle is not None:
                    await orig_needle(brief)

            # produce/pause/fresh_stamp already wrapped via kwargs to nested review;
            # only capture needle brief here.
            kwargs["needle"] = wrapped_needle
            result = await orig_review(**kwargs)
            capture.grand_reviews_completed += 1
            capture.pause_owned = False
            plan = getattr(grand, "plan", None)
            status = getattr(getattr(plan, "status", None), "value", None) or getattr(
                plan, "status", None
            )
            installed_id = getattr(plan, "grand_strategy_id", None) if plan else None
            fallback = getattr(plan, "fallback", None) if plan else None
            for call in capture.physical_grand_calls:
                if call.get("install_result") in {None, "pending_stamp_check"}:
                    if status == "ACTIVE" and call.get("provider_output_strategy_id") == installed_id:
                        call["install_result"] = "INSTALLED_ACTIVE"
                        call["fallback_strategy_id"] = None
                    elif status == "DEGRADED" or fallback:
                        call["install_result"] = "FALLBACK_OR_REJECTED"
                        call["fallback_strategy_id"] = installed_id
                    else:
                        call["install_result"] = f"status={status}"
                        call["fallback_strategy_id"] = installed_id
            return result

        grand.review = review_with_needle_capture  # type: ignore[method-assign]
        try:
            return await _orig_run_nested_review(
                grand,
                epochs,
                tick=tick,
                dossier=dossier,
                pause=wrapped_pause,
                resume=resume,
                produce=wrapped_produce,
                commander_model=wrapped_commander_model,
                persist_epoch=persist_epoch,
                commander_due=commander_due,
                run_id=run_id,
                timeline_id=timeline_id,
                fresh_stamp=wrapped_fresh_stamp,
                rebuild=rebuild,
            )
        finally:
            grand.review = orig_review  # type: ignore[method-assign]

    review_mod.run_nested_review = wrapped_run_nested_review  # type: ignore[assignment]
    # loop.py: `from rimplayer.grand_strategy.review import run_nested_review`
    loop_mod.run_nested_review = wrapped_run_nested_review  # type: ignore[attr-defined]


def ledger_rows(ledger: Any, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    with ledger._lock:
        rows = ledger._conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def assert_run_scoped(run_id: str) -> None:
    if not run_id or run_id == FORBIDDEN_PRIOR_RUN_ID:
        raise RuntimeError(f"refusing ledger scope on forbidden/empty run_id={run_id!r}")


def derive_install_source(cycle: dict[str, Any] | None, provider_id: str | None) -> str:
    if cycle is None:
        return "UNKNOWN"
    status = str(cycle.get("status") or "")
    thesis = str(cycle.get("strategic_thesis") or "")
    gid = str(cycle.get("grand_strategy_id") or "")
    if status == "DEGRADED" or thesis.strip() == SURVIVALIST_BASELINE:
        return "BASELINE/FALLBACK"
    if status == "ACTIVE" and provider_id and gid == provider_id:
        return "PROVIDER"
    if status == "ACTIVE":
        return "ACTIVE_UNMATCHED"
    return status or "UNKNOWN"


def evaluate_identity_chain(
    *,
    ledger: Any,
    run_id: str,
    capture: ConfirmCapture,
) -> dict[str, Any]:
    assert_run_scoped(run_id)
    cycles = ledger_rows(
        ledger,
        "SELECT * FROM grand_strategy_cycles WHERE run_id = ? ORDER BY start_tick, created_at",
        (run_id,),
    )
    reviews = ledger_rows(
        ledger,
        "SELECT * FROM grand_strategy_reviews WHERE run_id = ? ORDER BY created_at",
        (run_id,),
    )
    epochs = ledger_rows(
        ledger,
        "SELECT * FROM strategic_epochs WHERE run_id = ? ORDER BY start_tick, created_at",
        (run_id,),
    )
    needles = ledger_rows(
        ledger,
        """
        SELECT * FROM planner_decisions
        WHERE run_id = ? AND lower(coalesce(route, '')) = 'needle'
        ORDER BY game_tick, created_at
        """,
        (run_id,),
    )
    failures = ledger_rows(
        ledger,
        "SELECT * FROM failures WHERE run_id = ? ORDER BY created_at",
        (run_id,),
    )
    capture.needle_planner_calls = len(needles)

    provider_output_ids = [
        c.get("provider_output_strategy_id")
        for c in capture.physical_grand_calls
        if c.get("provider_output_strategy_id")
    ]
    last_provider_id = provider_output_ids[-1] if provider_output_ids else None
    cycle = cycles[-1] if cycles else None
    installed_id = None if cycle is None else cycle.get("grand_strategy_id")
    installed_status = None if cycle is None else cycle.get("status")
    install_source = derive_install_source(cycle, last_provider_id if isinstance(last_provider_id, str) else None)

    # Prefer matching provider_output that equals installed ACTIVE id.
    matched_provider_id = None
    for pid in provider_output_ids:
        if pid == installed_id and installed_status == "ACTIVE":
            matched_provider_id = pid
            break

    provider_success = False
    schema_valid = False
    outcome_ok = False
    provider_review_id = None
    for call in capture.physical_grand_calls:
        if call.get("provider_output_strategy_id") == (matched_provider_id or last_provider_id):
            provider_success = bool(call.get("provider_success"))
            schema_valid = bool(call.get("schema_valid"))
            outcome_ok = str(call.get("outcome") or "") == "ok"
            provider_review_id = call.get("review_id")
    # Also accept ledger review records for metrics (ids not in record_json).
    for rev in reviews:
        try:
            rec = json.loads(str(rev.get("record_json") or "{}"))
        except json.JSONDecodeError:
            continue
        if rec.get("provider_success") and rec.get("schema_valid") and rec.get("outcome") == "ok":
            provider_success = True
            schema_valid = True
            outcome_ok = True
            provider_review_id = provider_review_id or rev.get("review_id")

    grand_fallback = any(str(f.get("category") or "") == "GRAND_FALLBACK" for f in failures)
    degraded = installed_status == "DEGRADED" or any(
        "DEGRADED" in str(f.get("diagnostic_json") or "") for f in failures
    )

    epoch = epochs[0] if epochs else None
    commander_epoch_id = None if epoch is None else epoch.get("epoch_id")
    commander_gs = None if epoch is None else epoch.get("grand_strategy_id")
    commander_refs = (
        commander_gs is not None
        and installed_id is not None
        and commander_gs == installed_id
        and installed_status == "ACTIVE"
        and install_source != "BASELINE/FALLBACK"
    )

    needle_refs = False
    needle_epoch_ref = None
    if capture.last_needle_brief:
        needle_epoch_ref = capture.last_needle_brief.get("commander_epoch_id")
        needle_refs = bool(
            commander_epoch_id and needle_epoch_ref and needle_epoch_ref == commander_epoch_id
        )
    real_grand_install = (
        provider_success
        and schema_valid
        and outcome_ok
        and matched_provider_id is not None
        and matched_provider_id == installed_id
        and installed_status == "ACTIVE"
        and install_source != "BASELINE/FALLBACK"
    )

    identity_pass = bool(real_grand_install and commander_refs and needle_refs)

    # STALE_DOSSIER_STAMP: schema-valid produces that did not install ACTIVE provider plan.
    stale_calls = [
        c
        for c in capture.physical_grand_calls
        if c.get("provider_success")
        and c.get("schema_valid")
        and str(c.get("outcome") or "") == "ok"
        and c.get("install_result") == "FALLBACK_OR_REJECTED"
    ]
    # Also: tick_gate_exceeded or install never matched.
    if not stale_calls and capture.physical_grand_calls and (grand_fallback or degraded):
        ok_produces = [
            c
            for c in capture.physical_grand_calls
            if c.get("provider_success") and c.get("schema_valid") and str(c.get("outcome") or "") == "ok"
        ]
        if len(ok_produces) >= 2 and install_source == "BASELINE/FALLBACK":
            stale_calls = ok_produces

    thesis_sanity = None
    if cycle is not None:
        thesis_sanity = str(cycle.get("strategic_thesis") or "") != SURVIVALIST_BASELINE

    first_row = None
    last_row = None
    if cycles or epochs or reviews or needles or failures:
        stamps = []
        for coll in (cycles, epochs, reviews, needles, failures):
            for row in coll:
                stamps.append(
                    {
                        "table_hint": row.get("grand_strategy_id")
                        or row.get("epoch_id")
                        or row.get("review_id")
                        or row.get("decision_id")
                        or row.get("failure_id"),
                        "created_at": row.get("created_at"),
                    }
                )
        if stamps:
            first_row = stamps[0]
            last_row = stamps[-1]

    return {
        "run_id": run_id,
        "provider_review_id": provider_review_id,
        "provider_output_strategy_id": matched_provider_id or last_provider_id,
        "installed_grand_strategy_id": installed_id,
        "installed_cycle_status": installed_status,
        "install_source": install_source,
        "provider_success": provider_success,
        "schema_valid": schema_valid,
        "outcome": "ok" if outcome_ok else None,
        "real_grand_install": real_grand_install,
        "commander_epoch_id": commander_epoch_id,
        "commander_grand_strategy_id": commander_gs,
        "commander_refs_installed": commander_refs,
        "needle_commander_epoch_id": needle_epoch_ref,
        "needle_refs_commander_epoch": needle_refs,
        "needle_brief": capture.last_needle_brief,
        "identity_chain_pass": identity_pass,
        "grand_fallback": grand_fallback,
        "degraded": degraded,
        "stale_dossier_stamp_calls": stale_calls,
        "stale_dossier_stamp": len(stale_calls) >= 2
        or (len(stale_calls) >= 1 and (grand_fallback or degraded) and not real_grand_install),
        "thesis_not_survivalist_baseline": thesis_sanity,
        "counts": {
            "grand_cycles": len(cycles),
            "grand_reviews": len(reviews),
            "physical_grand_calls": len(capture.physical_grand_calls),
            "commander_epochs": len(epochs),
            "commander_logical_calls": capture.commander_logical_calls,
            "needle_brief_calls": capture.needle_brief_calls,
            "needle_planner_calls": len(needles),
            "failures": len(failures),
        },
        "ledger_first": first_row,
        "ledger_last": last_row,
        "cycles": cycles,
        "epochs": epochs,
        "failures": [
            {
                "failure_id": f.get("failure_id"),
                "category": f.get("category"),
                "message": f.get("message"),
                "fallback_used": f.get("fallback_used"),
                "game_tick": f.get("game_tick"),
            }
            for f in failures
        ],
        "physical_calls": capture.physical_grand_calls,
        "forbidden_prior_run_id_used": False,
    }


async def run_preflight(
    art: Path,
    settings: Settings,
    *,
    qualification_id: str,
    frozen_exclusions: list[str],
) -> dict[str, Any]:
    meta = git_meta()
    profile_before = profile_manifest_hashed(USER_LUDEON_CONFIG)
    pids = rimworld_pids()
    savedata = settings.isolated_savedata_dir()
    bot = is_bot_disposable_session(savedata)
    creds = has_cloud_credentials(settings)
    cred_diag = diagnose_openrouter_credentials(settings)
    needle_path = Path(settings.needle_model_path)
    if not needle_path.is_absolute():
        needle_path = ROOT / needle_path
    preflight: dict[str, Any] = {
        "task": TASK,
        "stamp": art.name,
        "qualification_id": qualification_id,
        "run_id": None,
        "discovered_at": datetime.now(UTC).isoformat(),
        "handoff": "artifacts/live_hierarchy_closeout_01/20260924T141534Z",
        "forbidden_prior_run_id": FORBIDDEN_PRIOR_RUN_ID,
        "git": meta,
        "frozen_profile_exclusions": frozen_exclusions,
        "frozen_exclusions_source": str(CLOSEOUT_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
        "non_secret_config": non_secret_config(settings),
        "credential_resolution": cred_diag,
        "isolation": {
            "savedatafolder": str(savedata),
            "bot_disposable_test": bot,
            "rimworld_pids": pids,
            "unknown_rimworld_process": bool(pids),
            "normal_ludeon_profile": str(USER_LUDEON_CONFIG),
            "exe_exists": Path(settings.rimworld_executable).is_file(),
        },
        "credentials": {
            "openrouter_api_key_present": bool((settings.openrouter_api_key or "").strip()),
            "has_cloud_credentials": creds,
            "openrouter_key_length": cred_diag["openrouter_key_length"],
            "credential_source": cred_diag["credential_source"],
        },
        "needle_model": {
            "path": str(needle_path),
            "exists": needle_path.is_file(),
            "size": needle_path.stat().st_size if needle_path.is_file() else 0,
        },
        "ceilings": {
            "max_wall_seconds": MAX_WALL_SECONDS,
            "stop": "PASS identity chain OR first hard FAIL",
            "no_day2_wait": True,
        },
        "rules": {
            "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
            "no_syn_replay_rerun": True,
            "no_observability_rerun": True,
            "no_gate9b": True,
            "no_3day_qual_rerun": True,
            "wrap_produce_fresh_stamp_pause_capture_only": True,
        },
        "models": {
            "grand_strategy_model": settings.grand_strategy_model,
            "commander_model": settings.commander_model,
            "openrouter_model": settings.openrouter_model,
        },
        "normal_profile_before": {
            "entry_count": profile_before.get("entry_count"),
            "root": profile_before.get("root"),
            "manifest_sha256": hashlib.sha256(
                json.dumps(profile_before.get("entries") or [], sort_keys=True).encode()
            ).hexdigest(),
        },
        "blockers": [],
    }
    write_json(art / "NORMAL_PROFILE_BEFORE.json", profile_before)
    if pids:
        preflight["blockers"].append(
            {"class": "USER_ACTION_REQUIRED", "reason": "unknown_rimworld_process", "pids": pids}
        )
    if not bot:
        preflight["blockers"].append(
            {"class": "USER_ACTION_REQUIRED", "reason": "BOT_DISPOSABLE_TEST_missing"}
        )
    if not creds:
        preflight["blockers"].append(
            {"class": "USER_ACTION_REQUIRED", "reason": "OPENROUTER_API_KEY_blank"}
        )
    if not needle_path.is_file():
        preflight["blockers"].append(
            {"class": "BLOCKED_ENGINEERING", "reason": "needle_model_missing", "path": str(needle_path)}
        )
    if not Path(settings.rimworld_executable).is_file():
        preflight["blockers"].append(
            {"class": "USER_ACTION_REQUIRED", "reason": "rimworld_exe_missing"}
        )
    write_json(art / "PREFLIGHT.json", preflight)
    return preflight


async def monitor_confirm(
    loop: GameLoop,
    ledger: Any,
    *,
    run_id_holder: dict[str, Any],
    art: Path,
    started_wall: float,
    capture: ConfirmCapture,
    due_state: dict[str, Any],
) -> None:
    last_write = 0.0
    while not loop._stop_requested:
        await asyncio.sleep(2.0)
        run_id = loop.run_id or run_id_holder.get("run_id")
        if not run_id:
            continue
        if run_id == FORBIDDEN_PRIOR_RUN_ID:
            due_state["stop_reason"] = "FORBIDDEN_PRIOR_RUN_ID"
            due_state["failure_class"] = "FORBIDDEN_PRIOR_RUN_ID"
            capture.failure_class = "FORBIDDEN_PRIOR_RUN_ID"
            loop.request_stop()
            return
        run_id_holder["run_id"] = run_id
        wall = time.time() - started_wall
        try:
            identity = evaluate_identity_chain(ledger=ledger, run_id=run_id, capture=capture)
            progress = {
                "wall_s": round(wall, 1),
                "game_tick": getattr(getattr(loop, "observer", None), "state", None)
                and loop.observer.state.game_tick,
                "identity": {
                    "real_grand_install": identity.get("real_grand_install"),
                    "commander_refs": identity.get("commander_refs_installed"),
                    "needle_refs": identity.get("needle_refs_commander_epoch"),
                    "identity_chain_pass": identity.get("identity_chain_pass"),
                    "stale": identity.get("stale_dossier_stamp"),
                    "grand_fallback": identity.get("grand_fallback"),
                    "degraded": identity.get("degraded"),
                },
                "capture_counts": identity.get("counts"),
                "unexpected": list(capture.unexpected),
            }
            if time.time() - last_write > 5:
                write_json(art / "PROGRESS.json", progress)
                last_write = time.time()

            if capture.unexpected:
                due_state["stop_reason"] = "UNEXPECTED_PROVIDER_CALL"
                due_state["failure_class"] = "UNEXPECTED_PROVIDER_CALL"
                due_state["identity"] = identity
                loop.request_stop()
                return

            if identity.get("identity_chain_pass"):
                due_state["stop_reason"] = "IDENTITY_CHAIN_PASS"
                due_state["identity"] = identity
                loop.request_stop()
                return

            if identity.get("stale_dossier_stamp"):
                due_state["stop_reason"] = "STALE_DOSSIER_STAMP"
                due_state["failure_class"] = "STALE_DOSSIER_STAMP"
                due_state["identity"] = identity
                loop.request_stop()
                return

            if identity.get("grand_fallback"):
                due_state["stop_reason"] = "GRAND_FALLBACK"
                due_state["failure_class"] = "GRAND_FALLBACK"
                due_state["identity"] = identity
                loop.request_stop()
                return

            if identity.get("degraded") and identity.get("counts", {}).get("grand_cycles", 0) >= 1:
                due_state["stop_reason"] = "DEGRADED"
                due_state["failure_class"] = "DEGRADED"
                due_state["identity"] = identity
                loop.request_stop()
                return

            if wall >= MAX_WALL_SECONDS:
                due_state["stop_reason"] = "max_wall_seconds"
                due_state["failure_class"] = "WALL_CEILING"
                due_state["identity"] = identity
                loop.request_stop()
                return
        except Exception:
            write_json(art / "MONITOR_ERROR.json", {"error": traceback.format_exc()[-2000:]})


async def run_live(
    art: Path,
    settings: Settings,
    preflight: dict[str, Any],
    *,
    qualification_id: str,
    capture: ConfirmCapture,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "live_attempted": True,
        "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        "qualification_id": qualification_id,
    }
    blockers = list(preflight.get("blockers") or [])
    for reason in (
        "unknown_rimworld_process",
        "BOT_DISPOSABLE_TEST_missing",
        "OPENROUTER_API_KEY_blank",
    ):
        if any(b.get("reason") == reason for b in blockers):
            result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
            result["failure_class"] = reason
            result["USER_ACTION_REQUIRED"] = True
            if reason == "OPENROUTER_API_KEY_blank":
                result["live_attempted"] = False
            return result
    if any(b.get("class") == "BLOCKED_ENGINEERING" for b in blockers):
        result["TASK_STATUS"] = "BLOCKED_ENGINEERING"
        result["failure_class"] = blockers[0].get("reason")
        return result

    cloud = await hierarchy_cloud_preflight(settings)
    write_json(art / "CLOUD_PREFLIGHT.json", cloud)
    if not cloud.get("ok"):
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = f"cloud_preflight:{cloud.get('reason')}"
        result["USER_ACTION_REQUIRED"] = True
        return result

    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = f"launch:{exc}"
        result["USER_ACTION_REQUIRED"] = True
        return result

    install_capture_hooks(capture)
    import rimplayer.grand_strategy.review as review_mod
    import rimplayer.loop as loop_mod

    # Confirm loop's bound import points at the hooked function.
    loop_mod.run_nested_review = review_mod.run_nested_review  # type: ignore[attr-defined]
    write_json(
        art / "HOOK_IMPORT.json",
        {
            "loop_run_nested_review": getattr(
                loop_mod.run_nested_review, "__name__", str(loop_mod.run_nested_review)
            ),
            "review_run_nested_review": getattr(
                review_mod.run_nested_review, "__name__", str(review_mod.run_nested_review)
            ),
            "patched": True,
        },
    )

    parts = _runtime(settings)
    transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = parts
    executor.context.pause_allowed = True

    due_state: dict[str, Any] = {}
    run_id_holder: dict[str, Any] = {}
    started_wall = time.time()
    loop = GameLoop(observer, executor, lifecycle, saves, ledger, watchdog, analyst, settings)
    monitor_task: asyncio.Task[None] | None = None
    payload: dict[str, Any] = {}
    try:
        prepared = await ensure_playing_colony(
            observer, lifecycle, saves, executor, force_new=True
        )
        write_json(art / "PREPARE.json", prepared)
        if not prepared.get("ok"):
            reason = str(prepared.get("reason") or "prepare_failed")
            if "dialog" in reason.lower() or "naming" in reason.lower():
                result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
                result["failure_class"] = "known_dialog_gap_needs_manual"
                result["USER_ACTION_REQUIRED"] = True
                return result
            result["TASK_STATUS"] = "FAIL"
            result["failure_class"] = reason
            return result

        monitor_task = asyncio.create_task(
            monitor_confirm(
                loop,
                ledger,
                run_id_holder=run_id_holder,
                art=art,
                started_wall=started_wall,
                capture=capture,
                due_state=due_state,
            )
        )
        payload = await loop.run(max_days=1)
        run_id = str(payload.get("run_id") or run_id_holder.get("run_id") or "")
        run_id_holder["run_id"] = run_id
        assert_run_scoped(run_id)

        # Update preflight with run_id
        preflight_path = art / "PREFLIGHT.json"
        pf = json.loads(preflight_path.read_text(encoding="utf-8"))
        pf["run_id"] = run_id
        write_json(preflight_path, pf)

        identity = evaluate_identity_chain(ledger=ledger, run_id=run_id, capture=capture)
        if due_state.get("identity"):
            identity = due_state["identity"]

        write_json(
            art / "LOOP_PAYLOAD.json",
            {
                "run_id": run_id,
                "timeline_id": payload.get("timeline_id"),
                "grand_strategy": payload.get("grand_strategy"),
                "strategic_epochs": payload.get("strategic_epochs"),
                "needle_schedule": payload.get("needle_schedule"),
                "stop_reason": due_state.get("stop_reason"),
            },
        )

        result["run_id"] = run_id
        result["identity"] = identity
        result["due_state"] = due_state
        result["stop_reason"] = due_state.get("stop_reason")
        result["failure_class"] = due_state.get("failure_class") or capture.failure_class
        result["wall_s"] = round(time.time() - started_wall, 1)
        result["ok"] = bool(identity.get("identity_chain_pass"))
        return result
    except Exception as exc:
        result["TASK_STATUS"] = "FAIL"
        result["failure_class"] = f"{type(exc).__name__}: {exc}"[:300]
        result["traceback"] = traceback.format_exc()[-3000:]
        write_json(art / "LIVE_ERROR.json", {"error": result["traceback"]})
        return result
    finally:
        if monitor_task is not None and not monitor_task.done():
            monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await monitor_task
        with contextlib.suppress(Exception):
            await transport.aclose()
        with contextlib.suppress(Exception):
            ledger.close()


def apply_outcome_matrix(
    *,
    identity: dict[str, Any] | None,
    profile_integrity: dict[str, Any],
    stop_reason: str | None,
    failure_class: str | None,
) -> dict[str, Any]:
    identity = identity or {}
    profile_ok = bool(profile_integrity.get("protected_paths_unchanged"))
    profile_flag = "PROVEN" if profile_ok else "UNPROVEN"
    if not profile_ok:
        profile_flag = "FAIL" if profile_integrity.get("PROFILE_ISOLATION") == "FAIL" else "UNPROVEN"

    if identity.get("identity_chain_pass") and profile_ok:
        return {
            "STATUS": "PASS",
            "REAL_GRAND_INSTALL": "PROVEN",
            "PROFILE_ISOLATION": "PROVEN",
            "LIVE_HIERARCHY_INTEGRATION": "PROVEN",
            "next": "operator review before Gate 9B (do not auto-start)",
        }

    if failure_class == "STALE_DOSSIER_STAMP" or identity.get("stale_dossier_stamp"):
        return {
            "STATUS": "FAIL",
            "REAL_GRAND_INSTALL": "UNPROVEN",
            "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
            "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
            "next": "bounded stamp/pause repair decision (do not rerun 3-day qual / Gate 9B)",
        }

    if not profile_ok:
        return {
            "STATUS": "FAIL",
            "REAL_GRAND_INSTALL": "UNPROVEN"
            if not identity.get("real_grand_install")
            else "PROVEN",
            "PROFILE_ISOLATION": "UNPROVEN",
            "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
            "next": "protected-profile isolation repair before Gate 9B",
        }

    if failure_class in {"GRAND_FALLBACK", "DEGRADED"} or identity.get("grand_fallback") or identity.get(
        "degraded"
    ):
        return {
            "STATUS": "FAIL",
            "REAL_GRAND_INSTALL": "UNPROVEN",
            "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
            "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
            "next": "bounded stamp/pause repair decision (do not rerun 3-day qual / Gate 9B)",
        }

    if failure_class == "UNEXPECTED_PROVIDER_CALL" or stop_reason == "UNEXPECTED_PROVIDER_CALL":
        return {
            "STATUS": "FAIL",
            "REAL_GRAND_INSTALL": "UNPROVEN",
            "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
            "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
            "next": "investigate unexpected provider call; do not start Gate 9B",
        }

    if failure_class == "WALL_CEILING" or stop_reason == "max_wall_seconds":
        return {
            "STATUS": "FAIL",
            "REAL_GRAND_INSTALL": "UNPROVEN",
            "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
            "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
            "next": "review wall-timeout evidence; do not start Gate 9B",
        }

    return {
        "STATUS": "FAIL",
        "REAL_GRAND_INSTALL": "UNPROVEN",
        "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
        "LIVE_HIERARCHY_INTEGRATION": "DEPLOYED_UNPROVEN",
        "next": "operator review; do not start Gate 9B",
    }


def write_grand_install_artifact(art: Path, identity: dict[str, Any], outcome: dict[str, Any]) -> None:
    stale = identity.get("stale_dossier_stamp_calls") or []
    payload: dict[str, Any] = {
        "task": TASK,
        "REAL_GRAND_INSTALL": outcome.get("REAL_GRAND_INSTALL"),
        "identity_chain_pass": identity.get("identity_chain_pass"),
        "provider_review_id": identity.get("provider_review_id"),
        "provider_output_strategy_id": identity.get("provider_output_strategy_id"),
        "installed_grand_strategy_id": identity.get("installed_grand_strategy_id"),
        "installed_cycle_status": identity.get("installed_cycle_status"),
        "install_source": identity.get("install_source"),
        "provider_success": identity.get("provider_success"),
        "schema_valid": identity.get("schema_valid"),
        "outcome": identity.get("outcome"),
        "commander_epoch_id": identity.get("commander_epoch_id"),
        "commander_grand_strategy_id": identity.get("commander_grand_strategy_id"),
        "needle_commander_epoch_id": identity.get("needle_commander_epoch_id"),
        "thesis_not_survivalist_baseline": identity.get("thesis_not_survivalist_baseline"),
        "counts": identity.get("counts"),
        "physical_calls": identity.get("physical_calls"),
        "failures": identity.get("failures"),
        "ledger_first": identity.get("ledger_first"),
        "ledger_last": identity.get("ledger_last"),
        "same_material_threshold": SAME_MATERIAL_THRESHOLD,
    }
    if identity.get("stale_dossier_stamp"):
        # Mandatory evidence list per rejected physical call.
        payload["STALE_DOSSIER_STAMP"] = True
        payload["mandatory_evidence_per_rejected_call"] = []
        for call in stale:
            payload["mandatory_evidence_per_rejected_call"].append(
                {
                    "review_id": call.get("review_id"),
                    "provider_output_strategy_id": call.get("provider_output_strategy_id"),
                    "dossier_tick_sent_to_provider": call.get("dossier_tick_sent_to_provider"),
                    "provider_call_started_at": call.get("provider_call_started_at"),
                    "provider_call_completed_at": call.get("provider_call_completed_at"),
                    "provider_latency_ms": call.get("provider_latency_ms"),
                    "validation_current_tick": call.get("validation_current_tick"),
                    "tick_delta": call.get("tick_delta"),
                    "same_material_threshold": call.get(
                        "same_material_threshold", SAME_MATERIAL_THRESHOLD
                    ),
                    "pause_owned_during_call": call.get("pause_owned_during_call"),
                    "schema_valid": call.get("schema_valid"),
                    "provider_success": call.get("provider_success"),
                    "install_result": call.get("install_result"),
                    "fallback_strategy_id": call.get("fallback_strategy_id"),
                }
            )
        payload["note"] = (
            "STALE_DOSSIER_STAMP evidence durable; no stamp/pause patch applied; STOP."
        )
    write_json(art / "GRAND_INSTALL.json", payload)


def write_report(art: Path, report: dict[str, Any]) -> None:
    lines = [
        f"# {TASK}",
        "",
        f"- STATUS: `{report.get('STATUS')}`",
        f"- REAL_GRAND_INSTALL: `{report.get('REAL_GRAND_INSTALL')}`",
        f"- PROFILE_ISOLATION: `{report.get('PROFILE_ISOLATION')}`",
        f"- LIVE_HIERARCHY_INTEGRATION: `{report.get('LIVE_HIERARCHY_INTEGRATION')}`",
        f"- qualification_id: `{report.get('qualification_id')}`",
        f"- run_id: `{report.get('run_id')}`",
        f"- stop_reason: `{report.get('stop_reason')}`",
        f"- failure_class: `{report.get('failure_class')}`",
        f"- wall_s: `{report.get('wall_s')}`",
        f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
        "",
        "## Identity",
        "",
        f"- provider_output_strategy_id: `{report.get('provider_output_strategy_id')}`",
        f"- installed_grand_strategy_id: `{report.get('installed_grand_strategy_id')}`",
        f"- installed_cycle_status: `{report.get('installed_cycle_status')}`",
        f"- install_source: `{report.get('install_source')}`",
        f"- commander_epoch_id: `{report.get('commander_epoch_id')}`",
        f"- needle_commander_epoch_id: `{report.get('needle_commander_epoch_id')}`",
        "",
        "## Next",
        "",
        f"- {report.get('next')}",
        "",
    ]
    (art / "CONFIRM_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_project_state(art: Path, report: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    section = "\n".join(
        [
            "## LIVE-HIERARCHY-CONFIRM-01",
            "",
            f"- Status: `{report.get('STATUS')}`",
            f"- REAL_GRAND_INSTALL: `{report.get('REAL_GRAND_INSTALL')}`",
            f"- PROFILE_ISOLATION: `{report.get('PROFILE_ISOLATION')}`",
            f"- LIVE_HIERARCHY_INTEGRATION: `{report.get('LIVE_HIERARCHY_INTEGRATION')}`",
            f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
            f"- qualification_id: `{report.get('qualification_id')}`",
            f"- run_id: `{report.get('run_id')}`",
            f"- stop_reason: `{report.get('stop_reason')}`",
            f"- failure_class: `{report.get('failure_class')}`",
            f"- Next: {report.get('next')}",
            "",
        ]
    )
    marker = "## LIVE-HIERARCHY-CONFIRM-01"
    if marker in text:
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        anchor = "## LIVE-HIERARCHY-QUAL-01"
        if anchor in text:
            idx = text.index(anchor)
            after = text[idx + len(anchor) :]
            nxt = after.find("\n## ")
            if nxt >= 0:
                insert_at = idx + len(anchor) + nxt + 1
                text = text[:insert_at] + section + text[insert_at:]
            else:
                text = text + "\n" + section
        else:
            text = text + "\n" + section
    # Point QUAL next line away from auto Gate 9B if still saying confirm.
    path.write_text(text, encoding="utf-8")


async def async_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=TASK)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--stamp", default=None)
    args = parser.parse_args(argv)

    os.chdir(ROOT)
    reset_settings()

    stamp = args.stamp or utc_stamp()
    art = ART_ROOT / stamp
    art.mkdir(parents=True, exist_ok=True)

    qualification_id = str(uuid.uuid4())
    frozen_exclusions = load_frozen_exclusions(CLOSEOUT_MANIFEST)

    base = get_settings()
    settings = production_settings(base)
    capture = ConfirmCapture()

    cred_diag = diagnose_openrouter_credentials(settings)
    pids = rimworld_pids()
    print("=" * 72)
    print(f"{TASK} PREFLIGHT")
    print(f"OPENROUTER_KEY_PRESENT: {str(cred_diag['openrouter_key_present']).lower()}")
    print(f"CREDENTIAL_SOURCE: {cred_diag['credential_source']}")
    print(f"RIMWORLD_PIDS: {pids}")
    print(f"UNKNOWN_RIMWORLD: {str(bool(pids)).lower()}")
    print(f"qualification_id: {qualification_id}")
    print(f"frozen_exclusions: {frozen_exclusions}")
    print(f"PRODUCTION_BEHAVIOR_CODE_CHANGED: false")
    print("=" * 72)

    preflight = await run_preflight(
        art, settings, qualification_id=qualification_id, frozen_exclusions=frozen_exclusions
    )
    profile_before = json.loads((art / "NORMAL_PROFILE_BEFORE.json").read_text(encoding="utf-8"))

    if args.preflight_only:
        live_result: dict[str, Any] = {
            "TASK_STATUS": "PREFLIGHT_ONLY",
            "live_attempted": False,
            "qualification_id": qualification_id,
        }
    else:
        live_result = await run_live(
            art, settings, preflight, qualification_id=qualification_id, capture=capture
        )

    profile_after = profile_manifest_hashed(USER_LUDEON_CONFIG)
    write_json(art / "NORMAL_PROFILE_AFTER.json", profile_after)
    profile_integrity = compare_profiles_protected(
        profile_before, profile_after, exclusions=frozen_exclusions
    )
    write_json(art / "PROFILE_INTEGRITY.json", profile_integrity)

    identity = live_result.get("identity") or {}
    outcome = apply_outcome_matrix(
        identity=identity,
        profile_integrity=profile_integrity,
        stop_reason=live_result.get("stop_reason"),
        failure_class=live_result.get("failure_class"),
    )

    # If live never started / USER_ACTION, preserve that.
    status = outcome["STATUS"]
    if live_result.get("USER_ACTION_REQUIRED"):
        status = "USER_ACTION_REQUIRED"
        outcome["STATUS"] = status
        outcome["LIVE_HIERARCHY_INTEGRATION"] = "DEPLOYED_UNPROVEN"
        outcome["REAL_GRAND_INSTALL"] = "UNPROVEN"

    write_grand_install_artifact(art, identity, outcome)

    gates = {
        "identity_chain": bool(identity.get("identity_chain_pass")),
        "real_grand_install": bool(identity.get("real_grand_install")),
        "commander_refs_installed": bool(identity.get("commander_refs_installed")),
        "needle_refs_commander_epoch": bool(identity.get("needle_refs_commander_epoch")),
        "stale_dossier_stamp": bool(identity.get("stale_dossier_stamp")),
        "grand_fallback": bool(identity.get("grand_fallback")),
        "degraded": bool(identity.get("degraded")),
        "unexpected_provider_call": bool(capture.unexpected)
        or live_result.get("failure_class") == "UNEXPECTED_PROVIDER_CALL",
        "protected_profile_unchanged": bool(profile_integrity.get("protected_paths_unchanged")),
        "wall_ceiling": live_result.get("stop_reason") == "max_wall_seconds",
    }
    write_json(art / "GATES.json", gates)

    report = {
        "task": TASK,
        "stamp": stamp,
        "artifact_dir": str(art),
        "qualification_id": qualification_id,
        "run_id": live_result.get("run_id"),
        "STATUS": status,
        "REAL_GRAND_INSTALL": outcome.get("REAL_GRAND_INSTALL"),
        "PROFILE_ISOLATION": outcome.get("PROFILE_ISOLATION"),
        "LIVE_HIERARCHY_INTEGRATION": outcome.get("LIVE_HIERARCHY_INTEGRATION"),
        "stop_reason": live_result.get("stop_reason"),
        "failure_class": live_result.get("failure_class"),
        "wall_s": live_result.get("wall_s"),
        "provider_output_strategy_id": identity.get("provider_output_strategy_id"),
        "installed_grand_strategy_id": identity.get("installed_grand_strategy_id"),
        "installed_cycle_status": identity.get("installed_cycle_status"),
        "install_source": identity.get("install_source"),
        "commander_epoch_id": identity.get("commander_epoch_id"),
        "needle_commander_epoch_id": identity.get("needle_commander_epoch_id"),
        "gates": gates,
        "next": outcome.get("next"),
        "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        "live_attempted": live_result.get("live_attempted", False),
    }
    write_json(art / "SUMMARY.json", report)
    write_report(art, report)
    write_json(
        art / "FROZEN.json",
        {
            "task": TASK,
            "stamp": stamp,
            "qualification_id": qualification_id,
            "run_id": report.get("run_id"),
            "STATUS": status,
            "frozen_at": datetime.now(UTC).isoformat(),
            "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        },
    )

    if not args.preflight_only and live_result.get("live_attempted"):
        update_project_state(art, report)

    print("=" * 72)
    print(f"{TASK} SUMMARY")
    print(f"artifact: {art}")
    print(f"STATUS: {status}")
    print(f"REAL_GRAND_INSTALL: {outcome.get('REAL_GRAND_INSTALL')}")
    print(f"PROFILE_ISOLATION: {outcome.get('PROFILE_ISOLATION')}")
    print(f"LIVE_HIERARCHY_INTEGRATION: {outcome.get('LIVE_HIERARCHY_INTEGRATION')}")
    print(f"stop_reason: {live_result.get('stop_reason')}")
    print(f"next: {outcome.get('next')}")
    print("=" * 72)
    return 0 if status == "PASS" else 1


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
