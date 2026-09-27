"""Read-only Guardian Council dashboard projection helpers."""

from __future__ import annotations

import json
from typing import Any

from rimplayer.council.client import COUNCIL_MODEL
from rimplayer.council.compiler import COMPILER_POLICY_VERSION
from rimplayer.council.models import GUARDIAN_RANK, InstallSource, ModelOrderStatus
from rimplayer.council.store import (
    ARBITER_POLICY_VERSION,
    COUNCIL_SCHEMA_VERSION,
    NOT_AVAILABLE,
    CouncilCycleRecord,
    order_corrections_from_json,
)

GUARDIAN_LABELS: dict[str, str] = {
    "HOSTILE_DEFENSE": "Hostile & Defense",
    "MEDICAL_HEALTH": "Medical & Health",
    "FOOD_AGRICULTURE": "Food & Agriculture",
    "ENVIRONMENT_SHELTER": "Environment & Shelter",
    "POPULATION_WORKFORCE": "Population & Workforce",
    "POWER_INFRASTRUCTURE": "Power & Infrastructure",
    "RESOURCES_LOGISTICS": "Resources & Logistics",
    "TECHNOLOGY_RESEARCH": "Technology & Research",
    "WORLD_DIPLOMACY": "World & Diplomacy",
    "PROSPERITY_DEVELOPMENT": "Prosperity & Development",
}


def _na(value: Any) -> Any:
    """Missing historical fields show NOT AVAILABLE — never invent."""
    if value is None:
        return NOT_AVAILABLE
    if isinstance(value, str) and not value.strip():
        return NOT_AVAILABLE
    return value


def _missing(value: Any) -> bool:
    return value is None or value == NOT_AVAILABLE


def live_council_is_controlling(live: dict[str, Any]) -> bool:
    """True only when this process's live status is actively controlling RimWorld.

    A stopped / inactive / dashboard-only process must never be labelled CURRENT.
    """
    label = str(live.get("status_label") or "").strip().upper()
    if label in {"", "INACTIVE", "STOPPED", "NOT_FOUND", "STORED"}:
        return False
    run_id = live.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        return False
    cycle_id = live.get("cycle_id")
    if not isinstance(cycle_id, str) or not cycle_id.strip():
        return False
    # Require an identity stamp that proves a live council story, not a bare enable flag.
    if not (live.get("directive_id") or live.get("snapshot_id")):
        return False
    return True


def resolve_council_view_label(
    *,
    record_run_id: str,
    record_cycle_id: str,
    live: dict[str, Any],
    explicit_request: bool,
) -> str:
    """CURRENT only when live process status matches this row; else HISTORICAL or LAST KNOWN."""
    if live_council_is_controlling(live):
        live_run = live.get("run_id")
        live_cycle = live.get("cycle_id")
        if (
            isinstance(live_run, str)
            and live_run == record_run_id
            and isinstance(live_cycle, str)
            and live_cycle == record_cycle_id
        ):
            return "CURRENT"
    if explicit_request:
        return "HISTORICAL"
    return "LAST KNOWN"


def council_not_found_block(
    *,
    run_id: str | None,
    cycle_id: str | None,
    enabled_setting: bool = False,
) -> dict[str, Any]:
    """Clear not-found body — never silently substitute another run's cycle."""
    return enrich_council_dashboard_block(
        {
            "found": False,
            "enabled_setting": enabled_setting,
            "status_label": "NOT_FOUND",
            "run_id": run_id,
            "cycle_id": cycle_id,
            "directive_id": None,
            "snapshot_id": None,
            "strategy_system": "INACTIVE",
            "grand_state": "LEGACY",
            "commander_state": "DISABLED",
            "view_label": "HISTORICAL",
            "guardians": [],
            "reports": [],
        }
    )


def install_source_truth(source: str | None, *, failure_class: str | None = None) -> dict[str, Any]:
    src = (source or "").upper()
    if src == InstallSource.PROVIDER.value:
        return {
            "install_source": src,
            "label": "Qwen-generated Council synthesis compiled into directive",
            "is_qwen_success": True,
        }
    if src == InstallSource.EXTEND_PREVIOUS.value:
        return {
            "install_source": src,
            "label": "Previous directive extended",
            "is_qwen_success": False,
            "reason": failure_class,
        }
    if src == InstallSource.BASELINE_SURVIVAL.value:
        return {
            "install_source": src,
            "label": "Deterministic survival fallback",
            "is_qwen_success": False,
            "reason": failure_class or "provider/validation fallback",
        }
    return {
        "install_source": src or None,
        "label": "No directive installed",
        "is_qwen_success": False,
        "reason": failure_class,
    }


def guardians_from_reports(reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {str(r.get("guardian_id")): r for r in reports}
    out: list[dict[str, Any]] = []
    for rank, guardian in enumerate(GUARDIAN_RANK, start=1):
        row = by_id.get(guardian.value) or {}
        candidates_raw = row.get("candidates")
        candidates: list[Any] = candidates_raw if isinstance(candidates_raw, list) else []
        top = candidates[0] if candidates else None
        risks = row.get("risks") if isinstance(row.get("risks"), list) else []
        objectives = row.get("objectives") if isinstance(row.get("objectives"), list) else []
        evidence = row.get("evidence") if isinstance(row.get("evidence"), list) else []
        constraints = row.get("constraints") if isinstance(row.get("constraints"), list) else []
        # Pass through raw opinion/suggestion fields for the dashboard expand panel.
        suggestions = row.get("suggestions") if isinstance(row.get("suggestions"), list) else objectives
        assessment = row.get("assessment")
        if assessment is None and risks:
            assessment = "; ".join(str(r) for r in risks)
        out.append(
            {
                "rank": rank,
                "guardian_id": guardian.value,
                "label": GUARDIAN_LABELS.get(guardian.value, guardian.value),
                "severity": row.get("severity"),
                "top_risk": risks[0] if risks else None,
                "top_candidate": None if not isinstance(top, dict) else top.get("objective_id"),
                "candidate_count": len(candidates),
                "risks": risks,
                "objectives": objectives,
                "evidence": evidence,
                "constraints": constraints,
                "suggestions": suggestions,
                "assessment": assessment,
                "candidates": candidates,
            }
        )
    return out


def arbiter_conflict_rows(arbiter: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not arbiter:
        return []
    rows: list[dict[str, Any]] = []
    deferred = arbiter.get("deferred_conflicts")
    if isinstance(deferred, list):
        for item in deferred:
            if isinstance(item, str):
                rows.append({"kind": "deferred", "summary": item})
            elif isinstance(item, dict):
                rows.append({"kind": "deferred", **item})
    locked = arbiter.get("locked_allocations")
    if isinstance(locked, list):
        for item in locked:
            if isinstance(item, dict):
                rows.append(
                    {
                        "kind": "allocation",
                        "key": item.get("key"),
                        "winner": item.get("guardian_id"),
                        "amount": item.get("amount"),
                        "unknown": item.get("unknown"),
                    }
                )
    return rows


def build_why_this_directive(block: dict[str, Any]) -> dict[str, Any]:
    """Deterministic Why-block from persisted fields only. No explanation model."""
    order_status = block.get("model_order_status")
    if _missing(order_status):
        order_canonicalized: Any = NOT_AVAILABLE
    else:
        order_canonicalized = order_status == ModelOrderStatus.CANONICALIZED.value

    conflicts = block.get("arbiter_conflicts")
    material_conflict: Any = NOT_AVAILABLE
    if isinstance(conflicts, list) and conflicts:
        first = conflicts[0]
        if isinstance(first, dict):
            material_conflict = first.get("summary") or first.get("key") or first
        else:
            material_conflict = first

    top_selected = block.get("top_candidate")
    if _missing(top_selected):
        compiled = block.get("effective_compiled_order")
        if isinstance(compiled, list) and compiled:
            top_selected = compiled[0]
        else:
            directive = block.get("directive")
            if isinstance(directive, dict):
                objs = directive.get("objectives")
                if isinstance(objs, list) and objs and isinstance(objs[0], dict):
                    top_selected = objs[0].get("objective_id")
            if _missing(top_selected):
                top_selected = NOT_AVAILABLE

    needle_raw = block.get("needle")
    needle: dict[str, Any] = needle_raw if isinstance(needle_raw, dict) else {}
    needle_status = needle.get("strategy_source_id") or block.get("directive_id")
    if _missing(needle_status):
        needle_status = NOT_AVAILABLE
    else:
        needle_status = f"linked:{needle_status}"

    install = block.get("install_source")
    if isinstance(install, dict):
        install = install.get("value")

    return {
        "highest_priority_risk": _na(block.get("top_risk")),
        "top_selected_objective": top_selected,
        "material_conflict": material_conflict,
        "order_canonicalized": order_canonicalized,
        "model_order_status": _na(order_status),
        "install_source": _na(install),
        "needle_status": needle_status,
    }


def enrich_council_dashboard_block(block: dict[str, Any]) -> dict[str, Any]:
    """Normalize a council status/snapshot block for HTTP + WS consumers."""
    out = dict(block)
    source = out.get("install_source")
    if isinstance(source, dict):
        source = source.get("value")
    truth = install_source_truth(
        str(source) if source else None,
        failure_class=out.get("failure_class") if isinstance(out.get("failure_class"), str) else None,
    )
    reports = out.get("guardians")
    if not isinstance(reports, list):
        raw_reports = out.get("reports")
        reports = guardians_from_reports(raw_reports) if isinstance(raw_reports, list) else []

    requested = out.get("model_requested_order")
    compiled = out.get("effective_compiled_order")
    corrections = out.get("corrections")
    if not isinstance(corrections, list):
        corrections = []

    order_comparison = {
        "model_order_status": _na(out.get("model_order_status")),
        "model_requested_order": requested if isinstance(requested, list) else NOT_AVAILABLE,
        "effective_compiled_order": compiled if isinstance(compiled, list) else NOT_AVAILABLE,
        "corrections": corrections if not _missing(out.get("model_order_status")) else NOT_AVAILABLE,
    }
    view_label = str(out.get("view_label") or "CURRENT")
    not_found = out.get("found") is False or str(out.get("status_label") or "") == "NOT_FOUND"
    council_story = (not not_found) and bool(
        out.get("directive_id")
        or out.get("cycle_id")
        or out.get("found") is True
        or (isinstance(reports, list) and reports)
        or out.get("strategy_system") == "GUARDIAN_COUNCIL"
    )
    # When Council is the selected story, Grand/Commander are never the active runtime.
    if not_found:
        grand_state = "LEGACY"
        commander_state = "DISABLED"
        strategy_system = "INACTIVE"
    elif council_story:
        grand_state = "LEGACY"
        commander_state = "DISABLED"
        strategy_system = "GUARDIAN_COUNCIL"
    elif out.get("enabled_setting") or out.get("directive_id"):
        grand_state = out.get("grand_state") or "LEGACY"
        commander_state = out.get("commander_state") or "DISABLED"
        strategy_system = "GUARDIAN_COUNCIL"
    else:
        grand_state = out.get("grand_state") or "DISABLED"
        commander_state = out.get("commander_state") or "DISABLED"
        strategy_system = out.get("strategy_system") or "INACTIVE"
    is_current = view_label == "CURRENT" and not not_found
    out.update(
        {
            "strategy_system": strategy_system,
            "model": out.get("model") or COUNCIL_MODEL,
            "install_source_truth": truth,
            "guardians": reports,
            "guardian_count": len(reports),
            "arbiter_conflicts": out.get("arbiter_conflicts")
            if isinstance(out.get("arbiter_conflicts"), list)
            else arbiter_conflict_rows(out.get("arbiter") if isinstance(out.get("arbiter"), dict) else None),
            "grand_state": grand_state,
            "commander_state": commander_state,
            "legacy_label": "LEGACY / HISTORICAL",
            "needle": out.get("needle")
            if isinstance(out.get("needle"), dict)
            else {
                "strategy_source": "GUARDIAN_COUNCIL" if out.get("directive_id") else None,
                "strategy_source_id": out.get("directive_id"),
            },
            "cost": out.get("cost")
            if isinstance(out.get("cost"), dict)
            else {
                "input_tokens": out.get("input_tokens"),
                "output_tokens": out.get("output_tokens"),
                "total_tokens": out.get("total_tokens"),
                "reported_cost_usd": out.get("reported_cost_usd"),
                "latency_ms": out.get("latency_ms"),
            },
            "council_schema_version": _na(out.get("council_schema_version")),
            "arbiter_policy_version": _na(out.get("arbiter_policy_version")),
            "compiler_policy_version": _na(out.get("compiler_policy_version")),
            "model_order_status": _na(out.get("model_order_status")),
            "model_requested_order": requested if isinstance(requested, list) else NOT_AVAILABLE,
            "effective_compiled_order": compiled if isinstance(compiled, list) else NOT_AVAILABLE,
            "corrections": order_comparison["corrections"],
            "order_comparison": order_comparison,
            "view_label": view_label,
            "is_current": is_current,
            # HISTORICAL and LAST KNOWN are both non-current reconstruction views.
            "historical": not is_current,
            "found": False if not_found else out.get("found", True),
        }
    )
    out["why_this_directive"] = build_why_this_directive(out)
    return out


def council_block_from_cycle(
    *,
    run_id: str | None,
    cycle: CouncilCycleRecord | Any,
    enabled_setting: bool,
    status_label: str,
    model: str = COUNCIL_MODEL,
    view_label: str = "HISTORICAL",
) -> dict[str, Any]:
    """Project a stored cycle as-read. Does not reinterpret under newer policy versions."""
    reports_json = getattr(cycle, "reports_json", None)
    arbiter_json = getattr(cycle, "arbiter_json", None)
    directive_json = getattr(cycle, "directive_json", None)
    call_json = getattr(cycle, "call_record_json", None)
    reports = json.loads(reports_json) if isinstance(reports_json, str) else []
    arbiter = json.loads(arbiter_json) if isinstance(arbiter_json, str) else {}
    directive = json.loads(directive_json) if isinstance(directive_json, str) else None
    call = json.loads(call_json) if isinstance(call_json, str) else None
    candidates: list[dict[str, Any]] = []
    candidates_json = getattr(cycle, "candidates_json", None)
    if isinstance(candidates_json, str):
        try:
            parsed = json.loads(candidates_json)
            if isinstance(parsed, list):
                candidates = [item for item in parsed if isinstance(item, dict)]
        except json.JSONDecodeError:
            candidates = []

    requested: list[str] | None = None
    compiled: list[str] | None = None
    requested_json = getattr(cycle, "model_requested_order_json", None)
    if isinstance(requested_json, str):
        try:
            parsed = json.loads(requested_json)
            if isinstance(parsed, list):
                requested = [str(x) for x in parsed]
        except json.JSONDecodeError:
            requested = None
    compiled_json = getattr(cycle, "effective_compiled_order_json", None)
    if isinstance(compiled_json, str):
        try:
            parsed = json.loads(compiled_json)
            if isinstance(parsed, list):
                compiled = [str(x) for x in parsed]
        except json.JSONDecodeError:
            compiled = None
    corrections = order_corrections_from_json(getattr(cycle, "corrections_json", None))

    install = getattr(cycle, "install_source", None)
    if install is None and isinstance(directive, dict):
        install = directive.get("install_source")
        if isinstance(install, dict):
            install = install.get("value")
    failure = None if not isinstance(call, dict) else call.get("failure_class")

    provider = None
    provider_json = getattr(cycle, "provider_metadata_json", None)
    if isinstance(provider_json, str):
        try:
            provider = json.loads(provider_json)
        except json.JSONDecodeError:
            provider = None

    top_risk = None
    if isinstance(reports, list):
        for report in reports:
            if isinstance(report, dict) and report.get("risks"):
                risks = report["risks"]
                if isinstance(risks, list) and risks:
                    top_risk = risks[0]
                    break

    top_candidate = compiled[0] if compiled else None
    if top_candidate is None and isinstance(directive, dict):
        objs = directive.get("objectives")
        if isinstance(objs, list) and objs and isinstance(objs[0], dict):
            top_candidate = objs[0].get("objective_id")

    needle_source = getattr(cycle, "needle_strategy_source", None)
    needle_id = getattr(cycle, "needle_strategy_source_id", None)
    if needle_id is None and isinstance(directive, dict):
        needle_id = directive.get("directive_id")
        if needle_id:
            needle_source = "GUARDIAN_COUNCIL"

    return enrich_council_dashboard_block(
        {
            "enabled_setting": enabled_setting,
            "status_label": status_label,
            "run_id": run_id or getattr(cycle, "run_id", None),
            "cycle_id": getattr(cycle, "cycle_id", None),
            "snapshot_id": getattr(cycle, "snapshot_id", None),
            "directive_id": None if not isinstance(directive, dict) else directive.get("directive_id"),
            "directive": directive if isinstance(directive, dict) else None,
            "install_source": install,
            "failure_class": failure,
            "model": model,
            "strategic_intent": None if not isinstance(directive, dict) else directive.get("strategic_intent"),
            "valid_until_tick": None if not isinstance(directive, dict) else directive.get("window_end_tick"),
            "reports": reports if isinstance(reports, list) else [],
            "candidates": candidates,
            "arbiter": arbiter if isinstance(arbiter, dict) else {},
            "top_risk": top_risk,
            "top_candidate": top_candidate,
            "input_tokens": None if not isinstance(call, dict) else call.get("input_tokens"),
            "output_tokens": None if not isinstance(call, dict) else call.get("output_tokens"),
            "total_tokens": None if not isinstance(call, dict) else call.get("total_tokens"),
            "reported_cost_usd": None if not isinstance(call, dict) else call.get("reported_cost_usd"),
            "latency_ms": None if not isinstance(call, dict) else call.get("latency_ms"),
            "found": True,
            "grand_state": "LEGACY",
            "commander_state": "DISABLED",
            "council_schema_version": getattr(cycle, "council_schema_version", None),
            "arbiter_policy_version": getattr(cycle, "arbiter_policy_version", None),
            "compiler_policy_version": getattr(cycle, "compiler_policy_version", None),
            "model_order_status": getattr(cycle, "model_order_status", None),
            "model_requested_order": requested,
            "effective_compiled_order": compiled,
            "corrections": corrections,
            "needle": {
                "strategy_source": needle_source,
                "strategy_source_id": needle_id,
            },
            "provider_metadata": provider,
            "view_label": view_label,
            # Stamps present on store constants for CURRENT schema docs only when row lacks them.
            "_defaults_unused": {
                "council_schema_version": COUNCIL_SCHEMA_VERSION,
                "arbiter_policy_version": ARBITER_POLICY_VERSION,
                "compiler_policy_version": COMPILER_POLICY_VERSION,
            },
        }
    )
