"""Phase 02 cloud qualification: real Grand wire + Commander epoch plans via OpenRouter.

No RimWorld launch. hierarchy_cloud_preflight is not this gate.
Fallback doctrine is not PASS.
"""

from __future__ import annotations

import asyncio
from typing import Any, cast

from rimplayer.config import Settings
from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL, grand_request_body, request_grand_plan
from rimplayer.grand_strategy.dossier import GrandStrategyDossier, build_dossier
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.planner.commander_client import (
    commander_request,
    last_commander_call_record,
    request_commander_plan,
)
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.state import ColonyState
from rimplayer.strategy.commander import COMMANDER_MODEL, FALLBACK_NAME
from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile

CLOUD_FAILURE_CLASSES = frozenset(
    {
        "SCHEMA_REJECTED",
        "INVALID_REQUEST",
        "AUTH_ERROR",
        "RATE_LIMIT",
        "TIMEOUT",
        "PROVIDER_ERROR",
        "CONNECTION_ERROR",
    }
)

_SECRET_KEYS = frozenset(
    {
        "api_key",
        "openrouter_api_key",
        "authorization",
        "password",
        "token",
        "secret",
    }
)


def normalize_failure_class(raw: str | None) -> str | None:
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip().upper()
    aliases = {
        "READ_TIMEOUT": "TIMEOUT",
        "EMPTY_RESPONSE": "PROVIDER_ERROR",
        "HTTP_ERROR": "PROVIDER_ERROR",
        "CONNECT_TIMEOUT": "CONNECTION_ERROR",
        "TIMEOUT_ERROR": "TIMEOUT",
        "OUTER_ASYNC_TIMEOUT": "TIMEOUT",
        "POOL_TIMEOUT": "TIMEOUT",
    }
    mapped = aliases.get(text, text)
    if mapped in CLOUD_FAILURE_CLASSES:
        return mapped
    return "PROVIDER_ERROR"


def strip_secrets(payload: Any) -> Any:
    """Recursively drop secret-looking keys from JSON-serializable payloads."""
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        for key, value in payload.items():
            lowered = str(key).lower()
            if lowered in _SECRET_KEYS or any(marker in lowered for marker in ("api_key", "authorization", "secret")):
                out[key] = "[redacted]"
                continue
            out[key] = strip_secrets(value)
        return out
    if isinstance(payload, list):
        return [strip_secrets(item) for item in payload]
    return payload


def _qualification_grand_dossier() -> GrandStrategyDossier:
    state = ColonyState(
        game_tick=60_000,
        day=1,
        map_id=1,
        pawns=[
            {
                "id": 101,
                "name": "Qualify Colonist",
                "skills": [{"name": "Plants", "level": 8, "passion": 1}],
                "traits": ["Hard Worker"],
            }
        ],
        resources={"silver": 250, "wealth": 4200, "food": 80},
    )
    return build_dossier(
        run_id="qualify-cloud",
        timeline_id="qualify-cloud-timeline",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )


def _qualification_epoch_dossier() -> Any:
    manager = StrategicEpochManager(2)
    return manager._dossier(
        ColonySnapshot(game_tick=60_000, day=1.0, population=3, food_days=4.0),
        [],
    )


def _provider_summary(
    *,
    requested_model: str,
    resolved_model: str | None,
    provider: str | None,
    http_status: int | None,
    latency_ms: float | None,
    ttft_ms: float | None,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_tokens: int | None,
    cost_usd: float | None,
    schema_valid: bool,
    conversion_valid: bool,
    failure_class: str | None,
    provider_success: bool,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "requested_model": requested_model,
        "resolved_model": resolved_model,
        "provider": provider,
        "http_status": http_status,
        "latency_ms": round(latency_ms, 1) if isinstance(latency_ms, int | float) else latency_ms,
        "ttft_ms": round(ttft_ms, 1) if isinstance(ttft_ms, int | float) else ttft_ms,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "cost_usd": cost_usd,
        "schema_valid": schema_valid,
        "conversion_valid": conversion_valid,
        "failure_class": normalize_failure_class(failure_class),
        "provider_success": provider_success,
    }
    if extra:
        payload.update(extra)
    return cast(dict[str, Any], strip_secrets(payload))


async def _run_grand(settings: Settings) -> tuple[dict[str, Any], dict[str, Any], bool]:
    dossier = _qualification_grand_dossier()
    grand_days = float(settings.grand_strategy_days if settings.grand_strategy_days is not None else 10)
    epoch_days = float(settings.strategic_epoch_days if settings.strategic_epoch_days is not None else 2)
    model = (settings.grand_strategy_model or GRAND_STRATEGY_MODEL).strip() or GRAND_STRATEGY_MODEL
    request = strip_secrets(
        {
            "model": model,
            "grand_days": grand_days,
            "epoch_days": epoch_days,
            "has_tools": False,
            "response_format_name": "GrandStrategyWirePlan",
            "message_roles": ["system", "user"],
            "dossier_tick": dossier.current_tick,
            "dossier_population": len(dossier.pawns),
        }
    )
    # Build request body only to assert no tools; do not persist full body (may be large).
    body = grand_request_body(model=model, dossier=dossier, grand_days=grand_days, epoch_days=epoch_days)
    if "tools" in body:
        raise RuntimeError("grand qualify must not send gameplay tools")
    plan, record = await request_grand_plan(
        settings,
        dossier,
        grand_days=grand_days,
        epoch_days=epoch_days,
    )
    if plan is None and record.outcome:
        # One repair attempt, matching GrandStrategyManager ownership of a single retry.
        plan, record = await request_grand_plan(
            settings,
            dossier,
            grand_days=grand_days,
            epoch_days=epoch_days,
            validation_error=record.outcome,
        )
    schema_valid = bool(record.schema_valid)
    conversion_valid = plan is not None
    failure: str | None
    # Fallback doctrine is never PASS.
    if plan is not None and plan.fallback:
        provider_success = False
        conversion_valid = False
        failure = "SCHEMA_REJECTED"
    else:
        provider_success = plan is not None and schema_valid and conversion_valid and bool(record.provider_success)
        failure = None if provider_success else (record.failure_class or "PROVIDER_ERROR")
    http_status = 200 if provider_success else None
    response = _provider_summary(
        requested_model=record.requested_model or model,
        resolved_model=record.resolved_model or None,
        provider=record.provider or "openrouter",
        http_status=http_status,
        latency_ms=record.latency_ms,
        ttft_ms=record.ttft_ms,
        input_tokens=record.input_tokens,
        output_tokens=record.output_tokens,
        cached_tokens=record.cached_tokens,
        cost_usd=record.cost_usd,
        schema_valid=schema_valid,
        conversion_valid=conversion_valid,
        failure_class=failure,
        provider_success=provider_success,
        extra={
            "outcome": record.outcome,
            "objective_count": len(plan.primary_goals) if plan is not None else 0,
            "has_fallback": bool(plan.fallback) if plan is not None else None,
            "plan_id": plan.grand_strategy_id if plan is not None else None,
        },
    )
    return request, response, provider_success


async def _run_commander(settings: Settings) -> tuple[dict[str, Any], dict[str, Any], bool]:
    dossier = _qualification_epoch_dossier()
    epoch_days = float(settings.strategic_epoch_days if settings.strategic_epoch_days is not None else 2)
    model = (settings.commander_model or COMMANDER_MODEL).strip() or COMMANDER_MODEL
    body = commander_request(settings, dossier, epoch_days=epoch_days)
    request = strip_secrets(
        {
            "model": body.get("model") or model,
            "epoch_days": epoch_days,
            "response_format_name": "StrategicEpochPlan",
            "message_roles": [row.get("role") for row in body.get("messages") or []],
            "has_grand_doctrine": bool(dossier.grand_doctrine_json.strip()),
            "dossier_end_day": dossier.end_day,
            "dossier_population_after": dossier.population_after,
        }
    )
    plan, degraded = await request_commander_plan(settings, dossier, epoch_days=epoch_days)
    meta = last_commander_call_record() or {}
    is_fallback = degraded or plan.fallback == FALLBACK_NAME or bool(plan.fallback)
    schema_valid = bool(meta.get("schema_valid")) and not is_fallback
    conversion_valid = bool(meta.get("conversion_valid")) and not is_fallback
    provider_success = (
        not degraded
        and not is_fallback
        and schema_valid
        and conversion_valid
        and bool(meta.get("provider_success", False))
    )
    if provider_success:
        failure = None
    else:
        failure = meta.get("failure_class") or (
            "PROVIDER_ERROR" if degraded else "SCHEMA_REJECTED"
        )
    response = _provider_summary(
        requested_model=str(meta.get("requested_model") or model),
        resolved_model=meta.get("resolved_model"),
        provider=meta.get("provider") or "openrouter",
        http_status=meta.get("http_status"),
        latency_ms=meta.get("latency_ms"),
        ttft_ms=meta.get("ttft_ms"),
        input_tokens=meta.get("input_tokens"),
        output_tokens=meta.get("output_tokens"),
        cached_tokens=meta.get("cached_tokens"),
        cost_usd=meta.get("cost_usd"),
        schema_valid=schema_valid,
        conversion_valid=conversion_valid,
        failure_class=str(failure) if failure else None,
        provider_success=provider_success,
        extra={
            "degraded": degraded,
            "fallback": plan.fallback,
            "objective_count": len(plan.objectives),
            "epoch_id": plan.epoch_id,
            "status": meta.get("status"),
        },
    )
    return request, response, provider_success


def _environment_snapshot(settings: Settings) -> dict[str, Any]:
    return cast(
        dict[str, Any],
        strip_secrets(
            {
                "cloud_enabled": bool(settings.cloud_enabled),
                "credentials_present": has_cloud_credentials(settings),
                "openrouter_base_url": settings.openrouter_base_url,
                "grand_requested_model": settings.grand_strategy_model or GRAND_STRATEGY_MODEL,
                "commander_requested_model": settings.commander_model or COMMANDER_MODEL,
                "ai_mode": getattr(settings.ai_mode, "value", settings.ai_mode),
                "rimworld_launch": False,
                "gate": "02_cloud",
                "note": "hierarchy_cloud_preflight is not this gate",
            }
        ),
    )


def _cloud_report(
    *,
    run_id: str,
    ok: bool,
    grand_ok: bool,
    commander_ok: bool,
    grand: dict[str, Any],
    commander: dict[str, Any],
    failure_class: str | None,
) -> str:
    lines = [
        "# Cloud qualification REPORT",
        "",
        f"- run_id: `{run_id}`",
        f"- result: `{'PASS' if ok else 'FAIL'}`",
        f"- grand_provider_success: `{str(grand_ok).lower()}`",
        f"- commander_provider_success: `{str(commander_ok).lower()}`",
        f"- failure_class: `{failure_class or 'none'}`",
        "",
        "## Grand",
        "",
        f"- requested_model: `{grand.get('requested_model')}`",
        f"- resolved_model: `{grand.get('resolved_model')}`",
        f"- provider: `{grand.get('provider')}`",
        f"- http_status: `{grand.get('http_status')}`",
        f"- latency_ms: `{grand.get('latency_ms')}`",
        f"- ttft_ms: `{grand.get('ttft_ms')}`",
        (
            f"- tokens: in=`{grand.get('input_tokens')}` "
            f"out=`{grand.get('output_tokens')}` cached=`{grand.get('cached_tokens')}`"
        ),
        f"- cost_usd: `{grand.get('cost_usd')}`",
        f"- schema_valid: `{grand.get('schema_valid')}`",
        f"- conversion_valid: `{grand.get('conversion_valid')}`",
        f"- failure_class: `{grand.get('failure_class')}`",
        "",
        "## Commander",
        "",
        f"- requested_model: `{commander.get('requested_model')}`",
        f"- resolved_model: `{commander.get('resolved_model')}`",
        f"- provider: `{commander.get('provider')}`",
        f"- http_status: `{commander.get('http_status')}`",
        f"- latency_ms: `{commander.get('latency_ms')}`",
        f"- ttft_ms: `{commander.get('ttft_ms')}`",
        (
            f"- tokens: in=`{commander.get('input_tokens')}` "
            f"out=`{commander.get('output_tokens')}` "
            f"cached=`{commander.get('cached_tokens')}`"
        ),
        f"- cost_usd: `{commander.get('cost_usd')}`",
        f"- schema_valid: `{commander.get('schema_valid')}`",
        f"- conversion_valid: `{commander.get('conversion_valid')}`",
        f"- failure_class: `{commander.get('failure_class')}`",
        "",
        "## Notes",
        "",
        "- No RimWorld launch.",
        "- Fallback doctrine is not PASS.",
        "- hierarchy_cloud_preflight is not this gate.",
        "",
    ]
    return "\n".join(lines)


async def run_cloud_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    phase = run.phase_dir("02_cloud")
    not_run = phase / "NOT_RUN.json"
    if not_run.is_file():
        not_run.unlink()

    env = _environment_snapshot(settings)
    run.write_json("02_cloud/environment.json", env)

    failure: str | None
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        failure = "AUTH_ERROR"
        empty = _provider_summary(
            requested_model=env["grand_requested_model"],
            resolved_model=None,
            provider="openrouter",
            http_status=None,
            latency_ms=None,
            ttft_ms=None,
            input_tokens=None,
            output_tokens=None,
            cached_tokens=None,
            cost_usd=None,
            schema_valid=False,
            conversion_valid=False,
            failure_class=failure,
            provider_success=False,
            extra={"reason": "credentials_missing"},
        )
        commander_empty = {**empty, "requested_model": env["commander_requested_model"]}
        run.write_json("02_cloud/grand_request_summary.json", {"skipped": True, "reason": "credentials_missing"})
        run.write_json("02_cloud/grand_response_summary.json", empty)
        run.write_json("02_cloud/commander_request_summary.json", {"skipped": True, "reason": "credentials_missing"})
        run.write_json("02_cloud/commander_response_summary.json", commander_empty)
        report = _cloud_report(
            run_id=run.run_id,
            ok=False,
            grand_ok=False,
            commander_ok=False,
            grand=empty,
            commander=commander_empty,
            failure_class=failure,
        )
        run.write_text("02_cloud/REPORT.md", report)
        return {
            "ok": False,
            "grand_provider_success": False,
            "commander_provider_success": False,
            "failure_class": failure,
            "grand": empty,
            "commander": commander_empty,
        }

    grand_req, grand_resp, grand_ok = await _run_grand(settings)
    commander_req, commander_resp, commander_ok = await _run_commander(settings)
    run.write_json("02_cloud/grand_request_summary.json", grand_req)
    run.write_json("02_cloud/grand_response_summary.json", grand_resp)
    run.write_json("02_cloud/commander_request_summary.json", commander_req)
    run.write_json("02_cloud/commander_response_summary.json", commander_resp)

    ok = grand_ok and commander_ok
    failure = None
    if not grand_ok:
        failure = normalize_failure_class(grand_resp.get("failure_class")) or "PROVIDER_ERROR"
    elif not commander_ok:
        failure = normalize_failure_class(commander_resp.get("failure_class")) or "PROVIDER_ERROR"

    report = _cloud_report(
        run_id=run.run_id,
        ok=ok,
        grand_ok=grand_ok,
        commander_ok=commander_ok,
        grand=grand_resp,
        commander=commander_resp,
        failure_class=failure,
    )
    run.write_text("02_cloud/REPORT.md", report)
    return {
        "ok": ok,
        "grand_provider_success": grand_ok,
        "commander_provider_success": commander_ok,
        "failure_class": failure,
        "grand": grand_resp,
        "commander": commander_resp,
    }


def run_cloud_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_cloud_phase_async(settings, run))


def apply_cloud_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    ok = bool(result.get("ok"))
    level = EvidenceLevel.LIVE_EXERCISED.value if ok else EvidenceLevel.FAIL.value
    run.set_gate("cloud", level)
    limitation = ""
    if not ok:
        limitation = f"failure_class={result.get('failure_class') or 'PROVIDER_ERROR'}"
    run.upsert_row(
        MatrixRow(
            feature="Live phase:cloud",
            implemented=True,
            offline=EvidenceLevel.OFFLINE_PASS.value,
            live_observed=level if ok else EvidenceLevel.FAIL.value,
            live_exercised=level if ok else EvidenceLevel.FAIL.value,
            e2e=EvidenceLevel.NOT_RUN.value,
            artifact="02_cloud/REPORT.md",
            run_id=run.run_id,
            result=level if ok else EvidenceLevel.FAIL.value,
            known_limitation=limitation,
        )
    )
    if not ok:
        run.add_failure(
            feature="cloud.providers",
            expected="grand_provider_success and commander_provider_success",
            actual=(
                f"grand={result.get('grand_provider_success')} "
                f"commander={result.get('commander_provider_success')} "
                f"failure_class={result.get('failure_class')}"
            ),
            classification=str(result.get("failure_class") or "PROVIDER_ERROR"),
            artifact="02_cloud/REPORT.md",
        )
