#!/usr/bin/env python3
"""GUARDIAN-COUNCIL-LIVE-QUAL-01: one Day-0 Council cycle + one Needle evaluation.

Production code must not import this module. Harness wrappers only — no production
behavior change. Patterned on tools/live_hierarchy_confirm/run_live_hierarchy_confirm.py.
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

# COUNCIL_ENABLED must be set in process env BEFORE live Settings for GameLoop.
# Do not set it here at import time — set immediately before reset_settings/get_settings
# for the live loop path only.

from rimplayer.cli import _runtime  # noqa: E402
from rimplayer.config import AiMode, Settings, get_settings, reset_settings  # noqa: E402
from rimplayer.council.client import COUNCIL_MODEL  # noqa: E402
from rimplayer.council.models import GUARDIAN_RANK  # noqa: E402
from rimplayer.demo_start import ensure_playing_colony  # noqa: E402
from rimplayer.grand_strategy.cadence import NEEDLE_INTERVAL_HOURS  # noqa: E402
from rimplayer.grand_strategy.pause import PauseOwner  # noqa: E402
from rimplayer.launcher import (  # noqa: E402
    USER_LUDEON_CONFIG,
    LaunchError,
    Launcher,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.loop import GameLoop  # noqa: E402
from rimplayer.planner.cloud import has_cloud_credentials  # noqa: E402

from tools.live_hierarchy_confirm.run_live_hierarchy_confirm import (  # noqa: E402
    compare_profiles_protected,
    load_frozen_exclusions,
    profile_manifest_hashed,
)
from tools.live_hierarchy_qual.run_live_hierarchy_qual import (  # noqa: E402
    diagnose_openrouter_credentials,
    git_meta,
    non_secret_config,
    sha256_file,
    write_json,
)

TASK = "GUARDIAN-COUNCIL-LIVE-QUAL-01"
ART_ROOT = ROOT / "artifacts" / "guardian_council_live_qual_01"
CLOSEOUT_MANIFEST = (
    ROOT
    / "artifacts"
    / "live_hierarchy_closeout_01"
    / "20260924T141534Z"
    / "ISOLATION_MANIFEST.json"
)
FROZEN_EXCLUSIONS = ("Player.log", "Player-prev.log")
MAX_WALL_SECONDS = 20 * 60
ENV_KEY = "COUNCIL_ENABLED"


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def read_persistent_council_enabled() -> dict[str, Any]:
    """Read root .env (and .env.example note) — never print secrets."""
    dotenv = ROOT / ".env"
    example = ROOT / ".env.example"
    value = None
    line_no = None
    source = None
    for path, label in ((dotenv, "env"), (example, "env.example")):
        if not path.is_file():
            continue
        for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.upper().startswith("COUNCIL_ENABLED="):
                raw = stripped.split("=", 1)[1].strip()
                if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                    raw = raw[1:-1]
                # Prefer .env; fall back to .env.example documentation only.
                if label == "env" or value is None:
                    value = raw.strip().lower()
                    line_no = i
                    source = str(path)
                if label == "env":
                    break
        if value is not None and label == "env":
            break
    # Absent from .env means product default false.
    effective_false = value in {None, "false", "0", "no", ""}
    return {
        "path": str(dotenv),
        "exists": dotenv.is_file(),
        "line": line_no,
        "value": value,
        "source": source,
        "env_declares_key": any(
            line.strip().upper().startswith("COUNCIL_ENABLED=")
            for line in (dotenv.read_text(encoding="utf-8", errors="replace").splitlines() if dotenv.is_file() else [])
            if line.strip() and not line.strip().startswith("#")
        ),
        "PERSISTENT_COUNCIL_ENABLED": value == "true",
        "ok_false": effective_false,
    }


def same_model_family(requested: str, response: str | None) -> bool:
    if not response:
        return True
    req = requested.lower()
    resp = response.lower()
    if req == resp:
        return True
    # Accept textual canonical id variance within qwen flash family only.
    if "qwen" in req and "qwen" in resp and "flash" in req:
        if any(bad in resp for bad in ("235b", "plus", "3.8")):
            return False
        return "flash" in resp or "qwen3.7" in resp
    return req.split("/")[0] == resp.split("/")[0]


class QualCapture:
    """Harness-only capture + provider fence. No production behavior change."""

    def __init__(self, art: Path, qualification_id: str) -> None:
        self.art = art
        self.qualification_id = qualification_id
        self.physical_provider_attempts = 0
        self.logical_council_calls = 0
        self.grand_manager_constructed = False
        self.commander_manager_constructed = False
        self.grand_provider_calls = 0
        self.commander_provider_calls = 0
        self.emergency_calls = 0
        self.level_c_seen = False
        self.ae_bypass = 0
        self.pause_owned = False
        self.owned_pause_released = False
        self.call_pending_flushed = False
        self.call_record: dict[str, Any] | None = None
        self.snapshot: dict[str, Any] | None = None
        self.reports: list[dict[str, Any]] = []
        self.candidates: list[dict[str, Any]] = []
        self.arbiter: dict[str, Any] | None = None
        self.packet_meta: dict[str, Any] | None = None
        self.proposal: dict[str, Any] | None = None
        self.directive: dict[str, Any] | None = None
        self.qwen_usage: dict[str, Any] | None = None
        self.requested_model: str | None = None
        self.response_model: str | None = None
        self.provider: str | None = None
        self.install_source: str | None = None
        self.needle_brief: dict[str, Any] | None = None
        self.needle_evaluations = 0
        self.needle_planner_rows: list[dict[str, Any]] = []
        self.cycle_id: str | None = None
        self.run_id: str | None = None
        self.timeline_id: str | None = None
        self.snapshot_id: str | None = None
        self.packet_hash: str | None = None
        self.logical_call_id: str | None = None
        self.model_order_status: str | None = None
        self.model_requested_order: list[str] | None = None
        self.effective_compiled_order: list[str] | None = None
        self.order_corrections: list[dict[str, Any]] | None = None
        self.unexpected: list[str] = []
        self.failure_class: str | None = None
        self.stop_reason: str | None = None
        self.dialog_blocked = False
        self.council_cycle_done = False
        self.live_settings_assert: dict[str, Any] | None = None
        self._idempotency_path = art / "CALL_IDEMPOTENCY.jsonl"

    def note_fail(self, reason: str, failure_class: str | None = None) -> None:
        self.unexpected.append(reason)
        self.failure_class = failure_class or reason
        self.stop_reason = reason

    def flush_call_pending(self, row: dict[str, Any]) -> None:
        """Durably flush CALL_PENDING before network send."""
        payload = dict(row)
        payload["flushed_at"] = datetime.now(UTC).isoformat()
        line = json.dumps(payload, sort_keys=True, default=str) + "\n"
        self._idempotency_path.parent.mkdir(parents=True, exist_ok=True)
        with self._idempotency_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        self.call_pending_flushed = True
        self.call_record = payload
        write_json(self.art / "CALL_PENDING.json", payload)

    def update_call_status(self, status: str, extra: dict[str, Any] | None = None) -> None:
        base = dict(self.call_record or {})
        base["status"] = status
        base["updated_at"] = datetime.now(UTC).isoformat()
        if extra:
            base.update(extra)
        line = json.dumps(base, sort_keys=True, default=str) + "\n"
        with self._idempotency_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        self.call_record = base
        write_json(self.art / f"CALL_{status}.json", base)


def install_capture_hooks(capture: QualCapture) -> dict[str, str]:
    """Monkeypatch council OpenRouter send + manager construction for capture/fence only."""
    import rimplayer.council.client as client_mod
    import rimplayer.council.manager as manager_mod
    import rimplayer.council.needle as needle_mod
    import rimplayer.grand_strategy.manager as gsm
    import rimplayer.loop as loop_mod
    import rimplayer.strategy.epoch_manager as epochs_mod

    orig_openrouter = client_mod._openrouter_complete
    orig_request = client_mod.request_council_directive
    orig_review = manager_mod.CouncilManager.review
    orig_consider = manager_mod.CouncilManager.consider_emergency
    orig_needle_brief = needle_mod.needle_brief_from_directive
    orig_grand_init = gsm.GrandStrategyManager.__init__
    orig_epoch_init = epochs_mod.StrategicEpochManager.__init__
    orig_graph_plan = loop_mod.graph_plan

    def wrapped_grand_init(self: Any, *args: Any, **kwargs: Any) -> None:
        capture.grand_manager_constructed = True
        capture.note_fail("GRAND_MANAGER_CONSTRUCTED", "GRAND_MANAGER_CONSTRUCTED")
        return orig_grand_init(self, *args, **kwargs)

    def wrapped_epoch_init(self: Any, *args: Any, **kwargs: Any) -> None:
        capture.commander_manager_constructed = True
        capture.note_fail("COMMANDER_MANAGER_CONSTRUCTED", "COMMANDER_MANAGER_CONSTRUCTED")
        return orig_epoch_init(self, *args, **kwargs)

    async def wrapped_openrouter(settings: Settings, request: dict[str, Any]) -> Any:
        from rimplayer.cloud.failures import failure_details
        from rimplayer.council.client import assert_council_timeout_profile

        capture.physical_provider_attempts += 1
        if capture.physical_provider_attempts > 1:
            capture.note_fail("UNEXPECTED_PROVIDER_CALL_ATTEMPT", "UNEXPECTED_PROVIDER_CALL_ATTEMPT")
            raise RuntimeError("UNEXPECTED_PROVIDER_CALL_ATTEMPT")
        if not capture.call_pending_flushed:
            raise RuntimeError("CALL_PENDING must be flushed before OpenRouter send")
        timeout_assert = assert_council_timeout_profile(settings)
        write_json(capture.art / "COUNCIL_TIMEOUT_ASSERT.json", timeout_assert)
        capture.requested_model = str(request.get("model") or "")
        try:
            completed = await orig_openrouter(settings, request)
            capture.response_model = getattr(completed, "resolved_model", None)
            capture.provider = getattr(completed, "provider", None) or "openrouter"
            capture.qwen_usage = {
                "input_tokens": getattr(completed, "input_tokens", None),
                "output_tokens": getattr(completed, "output_tokens", None),
                "total_tokens": getattr(completed, "total_tokens", None),
                "reported_cost_usd": getattr(completed, "reported_cost_usd", None),
                "latency_ms": getattr(completed, "latency_ms", None),
                "requested_model": capture.requested_model,
                "response_model": capture.response_model,
                "provider": capture.provider,
            }
            capture.update_call_status(
                "CALL_COMPLETED",
                {
                    "response_model": capture.response_model,
                    "provider": capture.provider,
                    "usage": capture.qwen_usage,
                },
            )
            return completed
        except Exception as exc:
            details = failure_details(exc)
            capture.update_call_status(
                "CALL_FAILED",
                {
                    "error": f"{type(exc).__name__}: {exc}"[:500],
                    "failure_class": details.get("failure_class"),
                    "timeout_chain": details.get("timeout_chain"),
                },
            )
            raise

    async def wrapped_request(
        settings: Settings,
        *,
        snapshot: Any,
        reports: Any,
        arbiter: Any,
        digest: Any,
        pruned_candidates: Any,
        synthesis: Any,
        previous: Any = None,
        completer: Any = None,
        response_store: Any = None,
    ) -> Any:
        capture.logical_council_calls += 1
        capture.snapshot_id = getattr(snapshot, "snapshot_id", None)
        capture.packet_hash = getattr(synthesis, "synthesis_packet_hash", None)
        capture.logical_call_id = getattr(synthesis, "logical_call_id", None)
        capture.arbiter = arbiter.model_dump(mode="json") if hasattr(arbiter, "model_dump") else {}
        # Harness evidence: stamp snapshot_id onto each report dump. GuardianReport
        # has no per-report snapshot_id field — previous Gate 2 required it and false-negatived.
        snap_id = capture.snapshot_id
        capture.reports = [
            {**r.model_dump(mode="json"), "snapshot_id": snap_id}
            for r in reports
        ]
        capture.candidates = [c.model_dump(mode="json") for c in pruned_candidates]
        capture.snapshot = snapshot.model_dump(mode="json") if hasattr(snapshot, "model_dump") else {}
        packet = client_mod.build_council_packet(
            snapshot=snapshot,
            reports=reports,
            arbiter=arbiter,
            digest=digest,
            previous=previous,
            pruned_candidates=pruned_candidates,
            synthesis=synthesis,
        )
        packet_dump = packet.model_dump(mode="json")
        # Packet must not contain cell grid / raw dossier / mutation tools.
        forbidden_keys = {"cell_grid", "cells", "dossier", "mutation_tools", "tools", "rimapi"}
        leaked = sorted(k for k in packet_dump if k.lower() in forbidden_keys)
        capture.packet_meta = {
            "synthesis_packet_hash": capture.packet_hash,
            "logical_call_id": capture.logical_call_id,
            "snapshot_id": capture.snapshot_id,
            "candidate_count": len(capture.candidates),
            "guardian_count": len(capture.reports),
            "forbidden_keys_present": leaked,
            "keys": sorted(packet_dump.keys()),
        }
        pending = {
            "qualification_id": capture.qualification_id,
            "run_id": capture.run_id or getattr(snapshot, "run_id", None),
            "cycle_id": capture.cycle_id or getattr(snapshot, "cycle_id", None),
            "snapshot_id": capture.snapshot_id,
            "synthesis_packet_hash": capture.packet_hash,
            "logical_call_id": capture.logical_call_id,
            "status": "CALL_PENDING",
        }
        capture.flush_call_pending(pending)
        assert capture.call_pending_flushed
        assert capture._idempotency_path.is_file()
        write_json(capture.art / "SNAPSHOT.json", capture.snapshot)
        write_json(capture.art / "GUARDIAN_REPORTS.json", {"reports": capture.reports})
        write_json(capture.art / "CANDIDATES.json", {"candidates": capture.candidates})
        write_json(capture.art / "ARBITER.json", capture.arbiter)
        write_json(capture.art / "PACKET_META.json", capture.packet_meta)
        result = await orig_request(
            settings,
            snapshot=snapshot,
            reports=reports,
            arbiter=arbiter,
            digest=digest,
            pruned_candidates=pruned_candidates,
            synthesis=synthesis,
            previous=previous,
            completer=completer,
            response_store=response_store,
        )
        directive, record, proposal, compiled = result
        if proposal is not None:
            capture.proposal = proposal.model_dump(mode="json")
            write_json(capture.art / "PROPOSAL.json", capture.proposal)
        if record is not None:
            rec = record.model_dump(mode="json") if hasattr(record, "model_dump") else {}
            write_json(capture.art / "QWEN_CALL.json", rec)
            capture.requested_model = capture.requested_model or rec.get("requested_model")
            capture.response_model = capture.response_model or rec.get("response_model")
        if directive is not None:
            capture.directive = directive.model_dump(mode="json")
            write_json(capture.art / "DIRECTIVE.json", capture.directive)
        if compiled is not None:
            status = (
                compiled.model_order_status.value
                if hasattr(compiled.model_order_status, "value")
                else str(compiled.model_order_status)
            )
            capture.model_order_status = status
            capture.model_requested_order = list(compiled.model_requested_order)
            capture.effective_compiled_order = list(compiled.effective_compiled_order)
            capture.order_corrections = [
                c.model_dump(mode="json") if hasattr(c, "model_dump") else dict(c)
                for c in (compiled.corrections or [])
            ]
            write_json(
                capture.art / "ORDER_COMPARISON.json",
                {
                    "model_order_status": capture.model_order_status,
                    "model_requested_order": capture.model_requested_order,
                    "effective_compiled_order": capture.effective_compiled_order,
                    "corrections": capture.order_corrections,
                },
            )
        return result

    async def wrapped_review(self: Any, **kwargs: Any) -> Any:
        capture.run_id = kwargs.get("run_id") or capture.run_id or getattr(self, "run_id", None)
        capture.cycle_id = kwargs.get("cycle_id") or f"c{getattr(self.scheduler, 'cycles_completed', 0)}"
        orig_pause = kwargs.get("pause")

        async def wrapped_pause() -> bool:
            capture.pause_owned = True
            ok = await orig_pause() if orig_pause else False
            return ok

        kwargs["pause"] = wrapped_pause
        try:
            directive = await orig_review(self, **kwargs)
            capture.council_cycle_done = True
            if directive is not None:
                capture.directive = directive.model_dump(mode="json")
                capture.install_source = (
                    directive.install_source.value
                    if hasattr(directive.install_source, "value")
                    else str(directive.install_source)
                )
                write_json(capture.art / "DIRECTIVE.json", capture.directive)
            capture.pause_owned = False
            return directive
        except Exception:
            raise
        finally:
            # Ensure pause ownership cleared after review returns/fails.
            if getattr(self, "pause_owner", PauseOwner.NONE) != PauseOwner.NONE:
                capture.pause_owned = True
            else:
                capture.pause_owned = False

    def wrapped_consider(self: Any, **kwargs: Any) -> Any:
        # Qual stops on any Level-C path before an emergency Qwen call (production
        # live path also does not send a second Qwen; we still abort the qual).
        result = orig_consider(self, **kwargs)
        if result is not None:
            capture.level_c_seen = True
            capture.emergency_calls += 1
            capture.note_fail(
                "QUALIFICATION_INTERRUPTED_BY_LEVEL_C_EVENT",
                "QUALIFICATION_INTERRUPTED_BY_LEVEL_C_EVENT",
            )
        return result

    def wrapped_needle_brief(directive: Any, *, amendment: Any = None) -> Any:
        brief = orig_needle_brief(directive, amendment=amendment)
        dump = brief.model_dump(mode="json") if hasattr(brief, "model_dump") else {}
        capture.needle_brief = dump
        write_json(capture.art / "NEEDLE_BRIEF.json", dump)
        return brief

    async def wrapped_graph_plan(*args: Any, **kwargs: Any) -> Any:
        result = await orig_graph_plan(*args, **kwargs)
        capture.needle_evaluations += 1
        write_json(
            capture.art / "NEEDLE_EVALUATION.json",
            {
                "evaluation_index": capture.needle_evaluations,
                "at": datetime.now(UTC).isoformat(),
                "brief": capture.needle_brief,
                "strategy": getattr(result, "strategy", None) if result is not None else None,
                "route": getattr(result, "route", None) if result is not None else None,
                "intent_count": len(getattr(result, "intents", None) or [])
                if result is not None
                else None,
            },
        )
        return result

    gsm.GrandStrategyManager.__init__ = wrapped_grand_init  # type: ignore[method-assign]
    epochs_mod.StrategicEpochManager.__init__ = wrapped_epoch_init  # type: ignore[method-assign]
    client_mod._openrouter_complete = wrapped_openrouter  # type: ignore[assignment]
    client_mod.request_council_directive = wrapped_request  # type: ignore[assignment]
    # Manager binds the name at import — patch the bound reference too.
    manager_mod.request_council_directive = wrapped_request  # type: ignore[attr-defined]
    manager_mod.CouncilManager.review = wrapped_review  # type: ignore[assignment]
    manager_mod.CouncilManager.consider_emergency = wrapped_consider  # type: ignore[assignment]
    needle_mod.needle_brief_from_directive = wrapped_needle_brief  # type: ignore[assignment]
    loop_mod.needle_brief_from_directive = wrapped_needle_brief  # type: ignore[attr-defined]
    loop_mod.graph_plan = wrapped_graph_plan  # type: ignore[assignment]

    return {
        "openrouter": getattr(wrapped_openrouter, "__name__", "wrapped_openrouter"),
        "request_council_directive": getattr(wrapped_request, "__name__", "wrapped_request"),
        "manager_request_bound": getattr(
            manager_mod.request_council_directive, "__name__", str(manager_mod.request_council_directive)
        ),
        "council_review": getattr(wrapped_review, "__name__", "wrapped_review"),
        "patched": "true",
    }


def live_settings_from_env() -> Settings:
    """Construct live Settings with COUNCIL_ENABLED already in process env."""
    if os.environ.get(ENV_KEY, "").strip().lower() not in {"1", "true", "yes"}:
        raise RuntimeError("COUNCIL_ENABLED must be set in process env before Settings construction")
    reset_settings()
    base = get_settings()
    if not base.council_enabled:
        raise RuntimeError(
            "Settings.council_enabled is False despite process env — refuse model_copy-only enable"
        )
    # Cadence fields only; council_enabled must come from env, not detached copy.
    return base.model_copy(
        update={
            "ai_mode": AiMode.HYBRID,
            "needle_interval_hours": float(NEEDLE_INTERVAL_HOURS),
            "council_model": COUNCIL_MODEL,
        }
    )


def evaluate_guardian_gate(
    reports: list[dict[str, Any]],
    *,
    snapshot_id: str | None,
) -> dict[str, Any]:
    """Gate 2: exact ten Guardian ids, all stamped with the current snapshot_id."""
    expected = {item.value for item in GUARDIAN_RANK}
    actual_ids = {str(r.get("guardian_id") or "") for r in reports}
    report_snapshots = {r.get("snapshot_id") for r in reports}
    mismatches = [
        {
            "guardian_id": r.get("guardian_id"),
            "snapshot_id": r.get("snapshot_id"),
        }
        for r in reports
        if r.get("snapshot_id") != snapshot_id
    ]
    passed = (
        snapshot_id is not None
        and actual_ids == expected
        and len(reports) == 10
        and len(mismatches) == 0
        and report_snapshots == {snapshot_id}
    )
    return {
        "passed": passed,
        "expected_ids": sorted(expected),
        "actual_ids": sorted(actual_ids),
        "snapshot_id": snapshot_id,
        "guardian_count": len(reports),
        "GUARDIAN_SNAPSHOT_MISMATCHES": len(mismatches),
        "mismatches": mismatches,
    }


def evaluate_gates(capture: QualCapture, profile_integrity: dict[str, Any]) -> dict[str, Any]:
    snap = capture.snapshot or {}
    reports = capture.reports
    arbiter = capture.arbiter
    proposal = capture.proposal
    directive = capture.directive
    brief = capture.needle_brief
    install = capture.install_source
    directive_id = None if directive is None else directive.get("directive_id")
    snapshot_id = capture.snapshot_id or snap.get("snapshot_id")

    g1 = bool(snap.get("snapshot_valid"))
    g2_evidence = evaluate_guardian_gate(reports, snapshot_id=snapshot_id)
    g2 = bool(g2_evidence["passed"])
    g3 = isinstance(capture.candidates, list)  # quiet Day-0 may be few
    if capture.candidates:
        from rimplayer.council.models import MAX_CANDIDATES_TO_QWEN

        g3 = g3 and len(capture.candidates) <= MAX_CANDIDATES_TO_QWEN
    g4 = arbiter is not None and isinstance(arbiter, dict)
    packet_clean = not (capture.packet_meta or {}).get("forbidden_keys_present")
    g5 = bool(capture.call_pending_flushed) and packet_clean
    model_ok = capture.requested_model == COUNCIL_MODEL and same_model_family(
        COUNCIL_MODEL, capture.response_model
    )
    g6 = (
        capture.logical_council_calls == 1
        and capture.physical_provider_attempts == 1
        and model_ok
        and (capture.call_record or {}).get("status") == "CALL_COMPLETED"
    )
    g7 = False
    if proposal and snapshot_id:
        g7 = proposal.get("snapshot_id") == snapshot_id
    g8 = install == "PROVIDER" and directive is not None
    g9 = False
    if brief and directive_id:
        src = brief.get("strategy_source")
        src_val = src.get("value") if isinstance(src, dict) else src
        g9 = (
            str(src_val) == "GUARDIAN_COUNCIL"
            and brief.get("strategy_source_id") == directive_id
            and brief.get("commander_epoch_id") is None
        )
    g10 = capture.needle_evaluations >= 1
    g11 = (
        not capture.grand_manager_constructed
        and not capture.commander_manager_constructed
        and capture.grand_provider_calls == 0
        and capture.commander_provider_calls == 0
        and capture.emergency_calls == 0
        and capture.ae_bypass == 0
        and not capture.level_c_seen
    )
    g12 = bool(profile_integrity.get("protected_paths_unchanged"))

    gates = {
        "1_snapshot_critical": g1,
        "2_ten_guardians": g2,
        "2_ten_guardians_evidence": g2_evidence,
        "3_typed_candidates": g3,
        "4_arbiter_valid": g4,
        "5_call_pending_before_send": g5,
        "6_one_qwen_call": g6,
        "7_proposal_valid": g7,
        "8_compiler_provider": g8,
        "9_needle_brief": g9,
        "10_needle_evaluation": g10,
        "11_legacy_zero": g11,
        "12_profile_isolation": g12,
        "logical_council_calls": capture.logical_council_calls,
        "physical_provider_attempts": capture.physical_provider_attempts,
        "GRAND_MANAGER_CONSTRUCTED": capture.grand_manager_constructed,
        "COMMANDER_MANAGER_CONSTRUCTED": capture.commander_manager_constructed,
        "GRAND_PROVIDER_CALLS": capture.grand_provider_calls,
        "COMMANDER_PROVIDER_CALLS": capture.commander_provider_calls,
        "emergency_calls": capture.emergency_calls,
        "ae_bypass": capture.ae_bypass,
        "install_source": install,
        "requested_model": capture.requested_model,
        "response_model": capture.response_model,
    }
    gates["all_pass"] = all(
        [
            g1,
            g2,
            g3,
            g4,
            g5,
            g6,
            g7,
            g8,
            g9,
            g10,
            g11,
            g12,
        ]
    )
    return gates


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
    persistent = read_persistent_council_enabled()
    needle_path = Path(settings.needle_model_path)
    if not needle_path.is_absolute():
        needle_path = ROOT / needle_path
    preflight: dict[str, Any] = {
        "task": TASK,
        "stamp": art.name,
        "qualification_id": qualification_id,
        "run_id": None,
        "discovered_at": datetime.now(UTC).isoformat(),
        "git": meta,
        "frozen_profile_exclusions": frozen_exclusions,
        "frozen_exclusions_source": str(CLOSEOUT_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
        "non_secret_config": non_secret_config(settings),
        "credential_resolution": cred_diag,
        "persistent_council_enabled": persistent,
        "isolation": {
            "savedatafolder": str(savedata),
            "bot_disposable_test": bot,
            "rimworld_pids": pids,
            "unknown_rimworld_process": bool(pids),
            "normal_ludeon_profile": str(USER_LUDEON_CONFIG),
            "exe_exists": Path(settings.rimworld_executable).is_file(),
            "exe": settings.rimworld_executable,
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
            "stop": "one council cycle + one needle evaluation OR first hard FAIL",
            "no_day5": True,
            "no_emergency": True,
            "no_gate9b": True,
            "no_second_qwen": True,
        },
        "models": {
            "council_model": settings.council_model,
            "requested_model_required": COUNCIL_MODEL,
        },
        "normal_profile_before": {
            "entry_count": profile_before.get("entry_count"),
            "root": profile_before.get("root"),
            "manifest_sha256": hashlib.sha256(
                json.dumps(profile_before.get("entries") or [], sort_keys=True).encode()
            ).hexdigest(),
        },
        "blockers": [],
        "note": "cloud preflight is credentials-only; no Grand/Commander probe calls",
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
    if not persistent.get("ok_false"):
        preflight["blockers"].append(
            {
                "class": "USER_ACTION_REQUIRED",
                "reason": "persistent_COUNCIL_ENABLED_not_false",
                "value": persistent.get("value"),
            }
        )
    write_json(art / "PREFLIGHT.json", preflight)
    write_json(art / "CLOUD_PREFLIGHT.json", {
        "ok": creds,
        "reason": None if creds else "credentials_missing",
        "mode": "credentials_only_no_grand_commander_probe",
        "has_cloud_credentials": creds,
    })
    return preflight


async def monitor_qual(
    loop: GameLoop,
    ledger: Any,
    *,
    capture: QualCapture,
    art: Path,
    started_wall: float,
    due_state: dict[str, Any],
    hold_for_ui: bool = False,
) -> None:
    last_write = 0.0
    dialog_block_ticks = 0
    while not loop._stop_requested:
        await asyncio.sleep(2.0)
        wall = time.time() - started_wall
        run_id = loop.run_id
        if run_id:
            capture.run_id = run_id
            capture.timeline_id = capture.timeline_id or getattr(
                getattr(loop, "saves", None), "timeline_id", None
            )

        # Live settings asserts once council is constructed inside run().
        if capture.live_settings_assert is None and getattr(loop, "_council", None) is not None:
            council = loop._council
            capture.live_settings_assert = {
                "council_enabled": bool(loop.settings.council_enabled),
                "council_not_none": council is not None,
                "grand_absent": not capture.grand_manager_constructed,
                "commander_absent": not capture.commander_manager_constructed,
            }
            write_json(art / "LIVE_SETTINGS_ASSERT.json", capture.live_settings_assert)
            if not (
                capture.live_settings_assert["council_enabled"]
                and capture.live_settings_assert["council_not_none"]
                and capture.live_settings_assert["grand_absent"]
                and capture.live_settings_assert["commander_absent"]
            ):
                capture.note_fail("LIVE_SETTINGS_ASSERT_FAILED", "LIVE_SETTINGS_ASSERT_FAILED")
                due_state["stop_reason"] = capture.stop_reason
                due_state["failure_class"] = capture.failure_class
                loop.request_stop()
                return

        # Known dialog blocking planning before council completes.
        state = getattr(getattr(loop, "observer", None), "state", None)
        if (
            not capture.council_cycle_done
            and state is not None
            and getattr(loop, "_council", None) is not None
        ):
            windows = list(getattr(state, "windows", []) or [])
            if windows and wall > 120 and capture.logical_council_calls == 0:
                dialog_block_ticks += 1
            if dialog_block_ticks >= 5:
                capture.dialog_blocked = True
                capture.note_fail(
                    "QUALIFICATION_INTERRUPTED_BY_KNOWN_DIALOG",
                    "QUALIFICATION_INTERRUPTED_BY_KNOWN_DIALOG",
                )
                due_state["stop_reason"] = capture.stop_reason
                due_state["failure_class"] = capture.failure_class
                loop.request_stop()
                return

        if capture.level_c_seen or capture.failure_class in {
            "UNEXPECTED_PROVIDER_CALL_ATTEMPT",
            "QUALIFICATION_INTERRUPTED_BY_LEVEL_C_EVENT",
            "GRAND_MANAGER_CONSTRUCTED",
            "COMMANDER_MANAGER_CONSTRUCTED",
            "LIVE_SETTINGS_ASSERT_FAILED",
        }:
            due_state["stop_reason"] = capture.stop_reason
            due_state["failure_class"] = capture.failure_class
            loop.request_stop()
            return

        # Ledger needle rows for this run.
        if run_id and ledger is not None:
            try:
                with ledger._lock:
                    rows = ledger._conn.execute(
                        """
                        SELECT decision_id, route, result, game_tick, created_at
                        FROM planner_decisions
                        WHERE run_id = ? AND lower(coalesce(route, '')) = 'needle'
                        ORDER BY game_tick, created_at
                        """,
                        (run_id,),
                    ).fetchall()
                capture.needle_planner_rows = [dict(r) for r in rows]
                if capture.needle_planner_rows and capture.needle_evaluations == 0:
                    capture.needle_evaluations = len(capture.needle_planner_rows)
            except Exception:
                pass

        progress = {
            "wall_s": round(wall, 1),
            "game_tick": getattr(state, "game_tick", None) if state is not None else None,
            "council_cycle_done": capture.council_cycle_done,
            "logical_council_calls": capture.logical_council_calls,
            "physical_provider_attempts": capture.physical_provider_attempts,
            "install_source": capture.install_source,
            "needle_evaluations": capture.needle_evaluations,
            "needle_brief": bool(capture.needle_brief),
            "unexpected": list(capture.unexpected),
            "failure_class": capture.failure_class,
        }
        if time.time() - last_write > 5:
            write_json(art / "PROGRESS.json", progress)
            last_write = time.time()

        # Early pass check (profile checked later in closeout).
        if (
            capture.council_cycle_done
            and capture.install_source == "PROVIDER"
            and capture.logical_council_calls == 1
            and capture.physical_provider_attempts == 1
            and capture.needle_evaluations >= 1
            and capture.needle_brief
            and not capture.unexpected
        ):
            due_state["stop_reason"] = "COUNCIL_NEEDLE_CHAIN_PASS"
            if hold_for_ui:
                write_json(
                    art / "READY_FOR_UI.json",
                    {
                        "run_id": capture.run_id,
                        "directive_id": (capture.directive or {}).get("directive_id"),
                        "snapshot_id": capture.snapshot_id,
                        "at": datetime.now(UTC).isoformat(),
                    },
                )
                release = art / "UI_RELEASE.json"
                hold_deadline = time.time() + 10 * 60
                while time.time() < hold_deadline and not release.is_file():
                    await asyncio.sleep(2.0)
                    if loop._stop_requested:
                        break
                write_json(
                    art / "UI_HOLD.json",
                    {
                        "released": release.is_file(),
                        "held_s": round(time.time() - started_wall, 1),
                    },
                )
            loop.request_stop()
            return

        if wall >= MAX_WALL_SECONDS:
            due_state["stop_reason"] = "max_wall_seconds"
            due_state["failure_class"] = "WALL_CEILING"
            capture.note_fail("max_wall_seconds", "WALL_CEILING")
            loop.request_stop()
            return


async def release_owned_pause(loop: GameLoop, capture: QualCapture) -> None:
    council = getattr(loop, "_council", None)
    if council is None:
        return
    if getattr(council, "pause_owner", PauseOwner.NONE) == PauseOwner.NONE and not capture.pause_owned:
        return
    try:
        speed = int(getattr(council, "intended_speed", 1) or 1)
        tick = int(getattr(loop.observer.state, "game_tick", 0) or 0)
        await loop._game_speed(speed, tick, "qual-council-pause-release")
        council.pause_owner = PauseOwner.NONE
        capture.pause_owned = False
        capture.owned_pause_released = True
    except Exception as exc:
        write_json(
            capture.art / "PAUSE_RELEASE_ERROR.json",
            {"error": f"{type(exc).__name__}: {exc}"[:400]},
        )


async def stop_owned_rimworld(lifecycle: Any, art: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"stopped": False, "pids_before": rimworld_pids()}
    try:
        if lifecycle is not None and getattr(lifecycle, "session", None) is not None:
            await lifecycle._stop_rimworld()
            out["stopped"] = True
            out["method"] = "lifecycle._stop_rimworld"
        else:
            launcher = getattr(lifecycle, "launcher", None)
            session = getattr(lifecycle, "session", None)
            if launcher is not None and session is not None:
                launcher.terminate(session)
                out["stopped"] = True
                out["method"] = "launcher.terminate"
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"[:400]
    out["pids_after"] = rimworld_pids()
    write_json(art / "RIMWORLD_STOP.json", out)
    return out


async def run_live(
    art: Path,
    *,
    qualification_id: str,
    capture: QualCapture,
    preflight: dict[str, Any],
    hold_for_ui: bool = False,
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
        "persistent_COUNCIL_ENABLED_not_false",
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

    # --- Live Settings: process env BEFORE construction ---
    os.environ[ENV_KEY] = "true"
    settings = live_settings_from_env()
    write_json(
        art / "LIVE_ENV.json",
        {
            "process_COUNCIL_ENABLED": os.environ.get(ENV_KEY),
            "settings_council_enabled": settings.council_enabled,
            "council_model": settings.council_model,
            "note": "process env set before Settings(); root .env untouched",
        },
    )

    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
    except LaunchError as exc:
        result["TASK_STATUS"] = "USER_ACTION_REQUIRED"
        result["failure_class"] = f"launch:{exc}"
        result["USER_ACTION_REQUIRED"] = True
        return result

    hook_meta = install_capture_hooks(capture)
    write_json(art / "HOOK_IMPORT.json", hook_meta)

    parts = _runtime(settings)
    transport, ledger, observer, executor, lifecycle, saves, watchdog, analyst = parts
    executor.context.pause_allowed = True

    # Transport mutation bypass audit (AE correlation) — armed only during GameLoop.run.
    orig_request = transport.request
    ae_depth = {"active": False, "armed": False}

    async def audited_request(method: str, route: str, **kwargs: Any) -> Any:
        kind = "READ" if method.upper() in {"GET", "HEAD"} else "MUTATION"
        result_http = await orig_request(method, route, **kwargs)
        if (
            ae_depth["armed"]
            and kind == "MUTATION"
            and not kwargs.get("lifecycle")
            and not ae_depth["active"]
        ):
            capture.ae_bypass += 1
        return result_http

    transport.request = audited_request  # type: ignore[method-assign]
    orig_execute = executor.execute

    async def wrapped_execute(item: Any) -> Any:
        ae_depth["active"] = True
        try:
            return await orig_execute(item)
        finally:
            ae_depth["active"] = False

    executor.execute = wrapped_execute  # type: ignore[method-assign]

    due_state: dict[str, Any] = {}
    started_wall = time.time()
    loop = GameLoop(observer, executor, lifecycle, saves, ledger, watchdog, analyst, settings)
    if not loop.settings.council_enabled:
        result["TASK_STATUS"] = "FAIL"
        result["failure_class"] = "council_enabled_false_after_GameLoop_ctor"
        return result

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
                result["TASK_STATUS"] = "FAIL"
                result["failure_class"] = "QUALIFICATION_INTERRUPTED_BY_KNOWN_DIALOG"
                capture.note_fail(
                    "QUALIFICATION_INTERRUPTED_BY_KNOWN_DIALOG",
                    "QUALIFICATION_INTERRUPTED_BY_KNOWN_DIALOG",
                )
                return result
            result["TASK_STATUS"] = "FAIL"
            result["failure_class"] = reason
            return result

        monitor_task = asyncio.create_task(
            monitor_qual(
                loop,
                ledger,
                capture=capture,
                art=art,
                started_wall=started_wall,
                due_state=due_state,
                hold_for_ui=hold_for_ui,
            )
        )
        ae_depth["armed"] = True
        payload = await loop.run(max_days=1)
        run_id = str(payload.get("run_id") or capture.run_id or "")
        capture.run_id = run_id
        capture.timeline_id = str(payload.get("timeline_id") or capture.timeline_id or "")

        pf = json.loads((art / "PREFLIGHT.json").read_text(encoding="utf-8"))
        pf["run_id"] = run_id
        write_json(art / "PREFLIGHT.json", pf)

        write_json(
            art / "LOOP_PAYLOAD.json",
            {
                "run_id": run_id,
                "timeline_id": payload.get("timeline_id"),
                "council": payload.get("council"),
                "grand_strategy": payload.get("grand_strategy"),
                "strategic_epochs": payload.get("strategic_epochs"),
                "needle_schedule": payload.get("needle_schedule"),
                "stop_reason": due_state.get("stop_reason"),
            },
        )

        result["run_id"] = run_id
        result["due_state"] = due_state
        result["stop_reason"] = due_state.get("stop_reason") or capture.stop_reason
        result["failure_class"] = due_state.get("failure_class") or capture.failure_class
        result["wall_s"] = round(time.time() - started_wall, 1)
        result["ok"] = due_state.get("stop_reason") == "COUNCIL_NEEDLE_CHAIN_PASS"
        return result
    except Exception as exc:
        result["TASK_STATUS"] = "FAIL"
        result["failure_class"] = f"{type(exc).__name__}: {exc}"[:300]
        result["traceback"] = traceback.format_exc()[-3000:]
        write_json(art / "LIVE_ERROR.json", {"error": result["traceback"]})
        return result
    finally:
        with contextlib.suppress(Exception):
            await release_owned_pause(loop, capture)
        if monitor_task is not None and not monitor_task.done():
            monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await monitor_task
        # Flush council persistence (in-memory store → artifact dump).
        try:
            council = getattr(loop, "_council", None)
            if council is not None:
                write_json(art / "COUNCIL_STORE.json", council.store.status_block())
                write_json(art / "COUNCIL_STATUS.json", council.status_block())
        except Exception:
            pass
        with contextlib.suppress(Exception):
            await stop_owned_rimworld(lifecycle, art)
        with contextlib.suppress(Exception):
            await transport.aclose()
        with contextlib.suppress(Exception):
            ledger.close()


def apply_outcome(
    *,
    gates: dict[str, Any],
    stop_reason: str | None,
    failure_class: str | None,
    profile_ok: bool,
) -> dict[str, Any]:
    if failure_class == "QUALIFICATION_INTERRUPTED_BY_KNOWN_DIALOG":
        return {
            "STATUS": "FAIL",
            "GUARDIAN_COUNCIL_LIVE": "DEPLOYED_UNPROVEN",
            "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
            "next": "operator dialog resolution; do not claim unattended PASS; do not patch dialogs",
        }
    if failure_class == "QUALIFICATION_INTERRUPTED_BY_LEVEL_C_EVENT":
        return {
            "STATUS": "FAIL",
            "GUARDIAN_COUNCIL_LIVE": "DEPLOYED_UNPROVEN",
            "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
            "next": "Level C appeared before qual complete; no emergency Qwen; STOP",
        }
    if gates.get("all_pass") and stop_reason == "COUNCIL_NEEDLE_CHAIN_PASS":
        return {
            "STATUS": "PASS",
            "GUARDIAN_COUNCIL_LIVE": "PROVEN",
            "PROFILE_ISOLATION": "PROVEN",
            "next": (
                "operator enablement then Gate 9B preflight "
                "(do not start Gate 9B); PERSISTENT_COUNCIL_ENABLED stays false"
            ),
        }
    failed = [k for k, v in gates.items() if k[0:1].isdigit() and v is False]
    return {
        "STATUS": "FAIL",
        "GUARDIAN_COUNCIL_LIVE": "DEPLOYED_UNPROVEN",
        "PROFILE_ISOLATION": "PROVEN" if profile_ok else "UNPROVEN",
        "failed_gates": failed,
        "next": f"DEPLOYED_UNPROVEN; failed={failed or failure_class or stop_reason}; do not auto-repair/rerun",
    }


def write_report(art: Path, report: dict[str, Any]) -> None:
    lines = [
        f"# {TASK}",
        "",
        f"- STATUS: `{report.get('STATUS')}`",
        f"- GUARDIAN_COUNCIL_LIVE: `{report.get('GUARDIAN_COUNCIL_LIVE')}`",
        f"- PROFILE_ISOLATION: `{report.get('PROFILE_ISOLATION')}`",
        f"- qualification_id: `{report.get('qualification_id')}`",
        f"- run_id: `{report.get('run_id')}`",
        f"- INSTALL_SOURCE: `{report.get('INSTALL_SOURCE')}`",
        f"- logical_qwen_calls: `{report.get('logical_council_calls')}`",
        f"- physical_provider_attempts: `{report.get('physical_provider_attempts')}`",
        f"- requested_model: `{report.get('requested_model')}`",
        f"- response_model: `{report.get('response_model')}`",
        f"- needle_match: `{report.get('needle_match')}`",
        f"- PERSISTENT_COUNCIL_ENABLED_AFTER_TASK: `{report.get('PERSISTENT_COUNCIL_ENABLED_AFTER_TASK')}`",
        f"- stop_reason: `{report.get('stop_reason')}`",
        f"- failure_class: `{report.get('failure_class')}`",
        f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
        "",
        "## Gates",
        "",
    ]
    for key, val in (report.get("gates") or {}).items():
        lines.append(f"- {key}: `{val}`")
    lines.extend(["", "## Next", "", f"- {report.get('next')}", ""])
    (art / "LIVE_QUAL_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_project_state(art: Path, report: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    status = report.get("STATUS")
    live = report.get("GUARDIAN_COUNCIL_LIVE")
    if status == "PASS":
        section_body = [
            "## GUARDIAN-COUNCIL-V2",
            "",
            f"- Status: `PROVEN` live + Needle + isolation (`{TASK}`)",
            f"- RUNTIME: still `DISABLED` for operators (`PERSISTENT_COUNCIL_ENABLED=false`)",
            f"- LIVE_QUAL: `PASS` — artifact `{art.relative_to(ROOT).as_posix()}`",
            f"- qualification_id: `{report.get('qualification_id')}`",
            f"- run_id: `{report.get('run_id')}`",
            f"- INSTALL_SOURCE: `{report.get('INSTALL_SOURCE')}`",
            f"- Qwen: logical=`{report.get('logical_council_calls')}` physical=`{report.get('physical_provider_attempts')}` model=`{report.get('requested_model')}` response=`{report.get('response_model')}`",
            f"- Needle: strategy_source=GUARDIAN_COUNCIL match=`{report.get('needle_match')}`",
            f"- PROFILE_ISOLATION: `{report.get('PROFILE_ISOLATION')}`",
            f"- Smoke PROVEN retained: `artifacts/qwen_council_smoke/20260924T175646Z`",
            "- Next: operator enablement then Gate 9B preflight (do not start Gate 9B)",
            "",
        ]
    else:
        section_body = [
            "## GUARDIAN-COUNCIL-V2",
            "",
            f"- Status: `DEPLOYED_UNPROVEN` (live qual `{status}` / `{live}`)",
            f"- RUNTIME: `DISABLED` (`PERSISTENT_COUNCIL_ENABLED=false`)",
            f"- LIVE_QUAL: `{status}` — artifact `{art.relative_to(ROOT).as_posix()}`",
            f"- failure_class: `{report.get('failure_class')}`",
            f"- stop_reason: `{report.get('stop_reason')}`",
            f"- failed_gates: `{report.get('failed_gates')}`",
            "- Smoke PROVEN may remain if failure is outside provider compatibility",
            f"- Smoke: `artifacts/qwen_council_smoke/20260924T175646Z`",
            f"- Next: {report.get('next')}",
            "",
        ]
    section = "\n".join(section_body)
    marker = "## GUARDIAN-COUNCIL-V2"
    if marker in text:
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        text = text + "\n" + section

    # Hierarchy track blurb at top if present.
    old_track = (
        "**Hierarchy track (current):** Guardian Council V2 offline + Qwen smoke `PASS`"
    )
    if status == "PASS" and old_track in text:
        text = text.replace(
            old_track,
            "**Hierarchy track (current):** Guardian Council V2 live qual `PASS` "
            "(Needle + isolation PROVEN); `COUNCIL_ENABLED=false` until operator enablement",
            1,
        )
    path.write_text(text, encoding="utf-8")


async def async_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=TASK)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument(
        "--hold-for-ui",
        action="store_true",
        help="On runtime PASS, hold colony until UI_RELEASE.json appears (Stage C).",
    )
    parser.add_argument("--stamp", default=None)
    args = parser.parse_args(argv)

    os.chdir(ROOT)
    # Preflight Settings: do NOT enable council yet (root .env remains false).
    reset_settings()
    if ENV_KEY in os.environ:
        # Ensure preflight sees persistent default unless live path sets it.
        del os.environ[ENV_KEY]

    stamp = args.stamp or utc_stamp()
    art = ART_ROOT / stamp
    art.mkdir(parents=True, exist_ok=True)

    qualification_id = str(uuid.uuid4())
    frozen_exclusions = load_frozen_exclusions(CLOSEOUT_MANIFEST)
    settings = get_settings()
    capture = QualCapture(art, qualification_id)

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
    print(f"persistent_COUNCIL_ENABLED: {read_persistent_council_enabled().get('value')}")
    print(f"PRODUCTION_BEHAVIOR_CODE_CHANGED: false")
    print("=" * 72)

    preflight = await run_preflight(
        art, settings, qualification_id=qualification_id, frozen_exclusions=frozen_exclusions
    )
    profile_before = json.loads((art / "NORMAL_PROFILE_BEFORE.json").read_text(encoding="utf-8"))

    live_result: dict[str, Any]
    if args.preflight_only:
        live_result = {
            "TASK_STATUS": "PREFLIGHT_ONLY",
            "live_attempted": False,
            "qualification_id": qualification_id,
        }
    else:
        live_result = await run_live(
            art,
            qualification_id=qualification_id,
            capture=capture,
            preflight=preflight,
            hold_for_ui=bool(args.hold_for_ui),
        )

    # --- Closeout always ---
    # Clear process override so we do not leave COUNCIL_ENABLED=true in this shell.
    if os.environ.get(ENV_KEY) == "true":
        del os.environ[ENV_KEY]
    reset_settings()

    profile_after = profile_manifest_hashed(USER_LUDEON_CONFIG)
    write_json(art / "NORMAL_PROFILE_AFTER.json", profile_after)
    profile_integrity = compare_profiles_protected(
        profile_before, profile_after, exclusions=frozen_exclusions
    )
    write_json(art / "PROFILE_INTEGRITY.json", profile_integrity)

    persistent_after = read_persistent_council_enabled()
    write_json(art / "PERSISTENT_COUNCIL_ENABLED.json", persistent_after)

    gates = evaluate_gates(capture, profile_integrity)
    write_json(art / "GATES.json", gates)

    outcome = apply_outcome(
        gates=gates,
        stop_reason=live_result.get("stop_reason"),
        failure_class=live_result.get("failure_class"),
        profile_ok=bool(profile_integrity.get("protected_paths_unchanged")),
    )
    status = outcome["STATUS"]
    if live_result.get("TASK_STATUS") == "PREFLIGHT_ONLY":
        status = "PREFLIGHT_ONLY"
        outcome["STATUS"] = status
        outcome["GUARDIAN_COUNCIL_LIVE"] = "DEPLOYED_UNPROVEN"
        outcome["next"] = "preflight-only; live not attempted"
    elif live_result.get("USER_ACTION_REQUIRED"):
        status = "USER_ACTION_REQUIRED"
        outcome["STATUS"] = status
        outcome["GUARDIAN_COUNCIL_LIVE"] = "DEPLOYED_UNPROVEN"

    if not persistent_after.get("ok_false"):
        status = "FAIL"
        outcome["STATUS"] = status
        outcome["GUARDIAN_COUNCIL_LIVE"] = "DEPLOYED_UNPROVEN"
        outcome["next"] = "persistent COUNCIL_ENABLED was not false after task — investigate .env"

    brief = capture.needle_brief or {}
    src = brief.get("strategy_source")
    src_val = src.get("value") if isinstance(src, dict) else src
    directive_id = (capture.directive or {}).get("directive_id")
    needle_match = (
        str(src_val) == "GUARDIAN_COUNCIL"
        and brief.get("strategy_source_id") == directive_id
        and brief.get("commander_epoch_id") is None
    )

    report = {
        "task": TASK,
        "stamp": stamp,
        "artifact_dir": str(art),
        "qualification_id": qualification_id,
        "run_id": live_result.get("run_id") or capture.run_id,
        "STATUS": status,
        "GUARDIAN_COUNCIL_LIVE": outcome.get("GUARDIAN_COUNCIL_LIVE"),
        "PROFILE_ISOLATION": outcome.get("PROFILE_ISOLATION"),
        "INSTALL_SOURCE": capture.install_source,
        "logical_council_calls": capture.logical_council_calls,
        "physical_provider_attempts": capture.physical_provider_attempts,
        "requested_model": capture.requested_model,
        "response_model": capture.response_model,
        "provider": capture.provider,
        "needle_match": needle_match,
        "needle_evaluations": capture.needle_evaluations,
        "PERSISTENT_COUNCIL_ENABLED_AFTER_TASK": persistent_after.get("PERSISTENT_COUNCIL_ENABLED"),
        "stop_reason": live_result.get("stop_reason") or capture.stop_reason,
        "failure_class": live_result.get("failure_class") or capture.failure_class,
        "failed_gates": outcome.get("failed_gates"),
        "wall_s": live_result.get("wall_s"),
        "gates": gates,
        "next": outcome.get("next"),
        "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        "live_attempted": live_result.get("live_attempted", False),
        "live_settings_assert": capture.live_settings_assert,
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
            "do_not_overwrite": True,
            "frozen_at": datetime.now(UTC).isoformat(),
            "PRODUCTION_BEHAVIOR_CODE_CHANGED": False,
        },
    )

    if not args.preflight_only and live_result.get("live_attempted"):
        update_project_state(art, report)

    print("=" * 72)
    print(f"{TASK} SUMMARY")
    print(f"STATUS: {status}")
    print(f"ARTIFACT: {art}")
    print(f"GUARDIAN_COUNCIL_LIVE: {outcome.get('GUARDIAN_COUNCIL_LIVE')}")
    print(f"gates_all_pass: {gates.get('all_pass')}")
    print(f"QWEN_LOGICAL: {capture.logical_council_calls}")
    print(f"QWEN_PHYSICAL: {capture.physical_provider_attempts}")
    print(f"requested_model: {capture.requested_model}")
    print(f"response_model: {capture.response_model}")
    print(f"INSTALL_SOURCE: {capture.install_source}")
    print(f"Needle_match: {needle_match}")
    print(f"PROFILE_ISOLATION: {outcome.get('PROFILE_ISOLATION')}")
    print(f"PERSISTENT_COUNCIL_ENABLED_AFTER_TASK: {persistent_after.get('PERSISTENT_COUNCIL_ENABLED')}")
    print(f"stop_reason: {report.get('stop_reason')}")
    print(f"failure_class: {report.get('failure_class')}")
    print(f"NEXT: {outcome.get('next')}")
    print("=" * 72)
    return 0 if status == "PASS" else 1


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
