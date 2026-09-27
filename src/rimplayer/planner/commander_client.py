"""Commander calls the configured cloud model. It does not call RIMAPI."""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import time
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from rimplayer.config import Settings
from rimplayer.logging import get_logger
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.planner.openrouter_client import PROVIDER_ROUTING, persistent_openrouter_client
from rimplayer.strategy.commander import COMMANDER_MODEL, conservative_continuity
from rimplayer.strategy.models import ConstraintCode, EpochDossier, StrategicEpochPlan

COMMANDER_SHAPE = """Return one JSON object with the same keys as this valid example.
Set start_day to the dossier end_day and target_end_day to end_day plus the requested epoch length.
Use a new epoch_id. Keep every policy_vector key. Include 3 to 7 objectives.
Set fallback to null. Do not copy the example rationale.
hard_constraints.code must be one of MAX_POPULATION_UNTIL_FOOD, NO_RECRUIT, NO_RISKY_COMBAT, NO_WEALTH_SPIKE.
"""

log = get_logger(__name__)
_LAST_CALL: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "commander_last_call",
    default=None,
)
_LAST_META: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "commander_last_meta",
    default=None,
)

COMMANDER_CONNECT_TIMEOUT_SECONDS = 10.0
COMMANDER_READ_TIMEOUT_SECONDS = 30.0
COMMANDER_TOTAL_BUDGET_SECONDS = 40.0
# Backward-compatible benchmark constant; production uses the split settings above.
COMMANDER_TIMEOUT_SECONDS = COMMANDER_READ_TIMEOUT_SECONDS

COMMANDER_SYSTEM = """You are the colony Commander. Return one JSON object matching StrategicEpochPlan.
Include 3 to 7 measurable objectives, hard_constraints, doctrines, a needle_operating_brief, and short_rationale.
Do not include HTTP routes, coordinates, or raw game commands.
Do not include chain-of-thought.
"""


async def request_commander_plan(
    settings: Settings,
    dossier: EpochDossier,
    *,
    epoch_days: float,
    ledger: Any | None = None,
    run_id: str | None = None,
    timeline_id: str | None = None,
    knowledge_reference: str | None = None,
    rag_reference: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> tuple[StrategicEpochPlan, bool]:
    """Return (plan, degraded). Degraded plans are conservative continuity."""
    fallback = conservative_continuity(
        start_day=dossier.end_day,
        epoch_length_days=epoch_days,
        epoch_id=f"epoch-{uuid4().hex[:12]}",
    )
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        log.info("Commander unavailable: no cloud credentials")
        return fallback, True
    started = time.perf_counter()
    requested_model = _model_name(settings)
    _LAST_META.set(None)
    record: dict[str, Any] = {
        "requested_model": requested_model,
        "resolved_model": requested_model,
        "provider": "openrouter",
        "http_status": None,
        "latency_ms": 0.0,
        "ttft_ms": None,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_tokens": 0,
        "cost_usd": None,
        "failure_class": None,
        "schema_valid": False,
        "conversion_valid": False,
        "schema_repair_attempted": False,
        "schema_repair_failed": False,
        "response_hash": None,
        "error_paths": [],
        "status": "PENDING",
        "provider_success": False,
        "degraded": False,
    }
    try:
        log.info("Commander request model=%s", requested_model)
        text = await _complete(
            settings,
            dossier,
            epoch_days=epoch_days,
            knowledge_reference=knowledge_reference,
            rag_reference=rag_reference,
            intelligence_brief=intelligence_brief,
        )
        _merge_meta(record)
        try:
            plan = _parse_plan(text, model=requested_model)
        except ValidationError as first:
            errors = _validation_errors(first)
            record["schema_repair_attempted"] = True
            record["error_paths"] = [item["path"] for item in errors]
            log.info("Commander schema rejected paths=%s; attempting one repair", errors)
            repaired = await _complete(
                settings,
                dossier,
                epoch_days=epoch_days,
                knowledge_reference=knowledge_reference,
                rag_reference=rag_reference,
                intelligence_brief=intelligence_brief,
                repair={
                    "original_returned_json": text,
                    "validation_errors": errors,
                    "required_schema": StrategicEpochPlan.model_json_schema(),
                    "instruction": (
                        "Repair this object only. Do not reconsider colony strategy. "
                        "Return a valid StrategicEpochPlan."
                    ),
                },
            )
            _merge_meta(record)
            try:
                plan = _parse_plan(repaired, model=requested_model)
            except ValidationError:
                record["schema_repair_failed"] = True
                record["failure_class"] = "SCHEMA_REJECTED"
                raise
            text = repaired
            log.info(
                "Commander schema repair passed response_hash=%s latency_ms=%.1f",
                hashlib.sha256(repaired.encode()).hexdigest(),
                (time.perf_counter() - started) * 1000,
            )
        record["response_hash"] = hashlib.sha256(text.encode()).hexdigest()
        record["status"] = "OK"
        record["schema_valid"] = True
        record["conversion_valid"] = True
        record["provider_success"] = True
        record["http_status"] = record.get("http_status") or 200
        return plan, False
    except Exception as exc:
        cause = exc.__cause__ or exc.__context__
        log.info("Commander failed: %s: %s cause=%s", type(exc).__name__, exc, cause)
        from rimplayer.cloud.failures import failure_details
        from rimplayer.failures import record_exception
        from rimplayer.strategy.commander import FALLBACK_NAME

        details = failure_details(exc)
        record["failure_class"] = record.get("failure_class") or details["failure_class"]
        if details.get("http_status") is not None:
            record["http_status"] = details["http_status"]
        record["status"] = "DEGRADED"
        record["degraded"] = True
        record["provider_success"] = False
        record["schema_valid"] = False
        record["conversion_valid"] = False
        record_exception(
            ledger,
            component="commander",
            category=str(record.get("failure_class") or "COMMANDER_FAILURE"),
            message=f"{type(exc).__name__}: {exc}",
            run_id=run_id,
            timeline_id=timeline_id,
            exc=exc,
            operation="request_plan",
            model=requested_model,
            provider="openrouter",
            epoch_id=getattr(fallback, "epoch_id", None),
            recoverable=True,
            fallback_used=FALLBACK_NAME,
            diagnostic={"failure_class": record.get("failure_class")},
        )
        return fallback, True
    finally:
        record["latency_ms"] = (time.perf_counter() - started) * 1000
        _LAST_CALL.set(record)


def _model_name(settings: Settings) -> str:
    configured = (settings.commander_model or "").strip()
    live = (settings.openrouter_model or "").strip()
    if configured in {"", COMMANDER_MODEL} and "deepseek" in live.lower():
        return live
    return configured or COMMANDER_MODEL


def _constraint_code(raw: object) -> str | None:
    text = str(raw or "").strip()
    allowed = {item.value for item in ConstraintCode}
    if text in allowed:
        return text
    upper = text.upper()
    return upper if upper in allowed else None


def _repair_constraints(payload: dict[str, Any]) -> None:
    raw = payload.get("hard_constraints")
    if not isinstance(raw, list):
        return
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = _constraint_code(item.get("code"))
        if code is not None:
            item["code"] = code


def _parse_plan(text: str, *, model: str) -> StrategicEpochPlan:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("commander response had no JSON object")
    payload: Any = json.loads(text[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("commander response was not an object")
    _repair_constraints(payload)
    _normalize_plan(payload)
    plan = StrategicEpochPlan.model_validate(payload)
    return plan.model_copy(update={"commander_model": model})


def _normalize_plan(payload: dict[str, Any]) -> None:
    for objective in payload.get("objectives") or []:
        if not isinstance(objective, dict):
            continue
        for key in ("category", "status"):
            if isinstance(objective.get(key), str):
                objective[key] = objective[key].upper()


def _example(dossier: EpochDossier, epoch_days: float) -> str:
    sample = conservative_continuity(
        start_day=dossier.end_day,
        epoch_length_days=epoch_days,
        epoch_id="replace-this-id",
    )
    payload = sample.model_dump(mode="json")
    payload["fallback"] = None
    payload["short_rationale"] = "State the policy in one or two sentences."
    payload["needle_operating_brief"] = "Tell Needle the operational focus for this epoch."
    return json.dumps(payload)


def _reasoning_effort(settings: Settings) -> str:
    model = _model_name(settings).lower()
    if "deepseek" in model:
        return "none"
    return settings.llm_reasoning_effort or "none"


def _commander_user_payload(
    dossier: EpochDossier,
    *,
    epoch_days: float,
    knowledge_reference: str | None = None,
    rag_reference: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Commander user message. Grand doctrine is included only when a cycle is active."""
    payload: dict[str, Any] = {
        "epoch_days": epoch_days,
        "dossier": json.loads(dossier.model_dump_json()),
        "example": json.loads(_example(dossier, epoch_days)),
    }
    if dossier.grand_doctrine_json.strip():
        payload["grand_doctrine"] = json.loads(dossier.grand_doctrine_json)
    if knowledge_reference is not None:
        payload["knowledge_reference"] = knowledge_reference
    if rag_reference is not None:
        payload["rag_reference"] = rag_reference
    if intelligence_brief is not None:
        payload["intelligence_brief"] = intelligence_brief
    return payload


def commander_messages(
    dossier: EpochDossier,
    *,
    epoch_days: float,
    knowledge_reference: str | None = None,
    rag_reference: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """The production Commander chat messages. The latency benchmark uses this same text."""
    return [
        {"role": "system", "content": COMMANDER_SYSTEM + "\n" + COMMANDER_SHAPE},
        {
            "role": "user",
            "content": json.dumps(
                _commander_user_payload(
                    dossier,
                    epoch_days=epoch_days,
                    knowledge_reference=knowledge_reference,
                    rag_reference=rag_reference,
                    intelligence_brief=intelligence_brief,
                ),
            ),
        },
    ]


def commander_request(
    settings: Settings,
    dossier: EpochDossier,
    *,
    epoch_days: float,
    knowledge_reference: str | None = None,
    rag_reference: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Non-streaming production chat body. Streaming adds stream=True at the call site."""
    return {
        "model": _model_name(settings),
        "messages": commander_messages(
            dossier,
            epoch_days=epoch_days,
            knowledge_reference=knowledge_reference,
            rag_reference=rag_reference,
            intelligence_brief=intelligence_brief,
        ),
        "extra_body": {
            "reasoning": {"effort": _reasoning_effort(settings)},
            "provider": PROVIDER_ROUTING,
        },
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "StrategicEpochPlan",
                "strict": True,
                "schema": StrategicEpochPlan.model_json_schema(),
            },
        },
    }


def _merge_meta(record: dict[str, Any]) -> None:
    meta = _LAST_META.get()
    if not meta:
        return
    for key in (
        "resolved_model",
        "provider",
        "http_status",
        "input_tokens",
        "output_tokens",
        "cached_tokens",
        "cost_usd",
        "ttft_ms",
    ):
        if meta.get(key) is not None:
            record[key] = meta[key]


async def _complete(
    settings: Settings,
    dossier: EpochDossier,
    *,
    epoch_days: float,
    repair: dict[str, Any] | None = None,
    knowledge_reference: str | None = None,
    rag_reference: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> str:
    client, timeout = persistent_openrouter_client(
        settings,
        connect_timeout=COMMANDER_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COMMANDER_READ_TIMEOUT_SECONDS,
    )
    request = commander_request(
        settings,
        dossier,
        epoch_days=epoch_days,
        knowledge_reference=knowledge_reference,
        rag_reference=rag_reference,
        intelligence_brief=intelligence_brief,
    )
    if repair is not None:
        request["messages"] = [
            {"role": "system", "content": COMMANDER_SYSTEM},
            {"role": "user", "content": json.dumps(repair)},
        ]

    async def call() -> str:
        started = time.perf_counter()
        response = await client.chat.completions.create(**request, timeout=timeout)
        dumped = response.model_dump() if hasattr(response, "model_dump") else {}
        resolved = str(getattr(response, "model", None) or dumped.get("model") or "")
        provider = dumped.get("provider") if isinstance(dumped, dict) else None
        if provider is None:
            provider = getattr(response, "provider", None)
        usage = getattr(response, "usage", None)
        input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage is not None else 0
        output_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage is not None else 0
        details = getattr(usage, "prompt_tokens_details", None) if usage is not None else None
        cached_tokens = int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0
        raw_cost = getattr(usage, "cost", None) if usage is not None else None
        cost = float(raw_cost) if isinstance(raw_cost, int | float) else None
        _LAST_META.set(
            {
                "resolved_model": resolved or None,
                "provider": str(provider) if provider else "openrouter",
                "http_status": 200,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cached_tokens": cached_tokens,
                "cost_usd": cost,
                "ttft_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        )
        choice = response.choices[0].message.content if response.choices else None
        if not choice:
            raise ValueError("EMPTY_RESPONSE")
        return str(choice)

    return await asyncio.wait_for(call(), timeout=COMMANDER_TOTAL_BUDGET_SECONDS)


def _validation_errors(exc: ValidationError) -> list[dict[str, str]]:
    return [
        {
            "path": ".".join(str(item) for item in row["loc"]),
            "message": str(row["msg"]),
        }
        for row in exc.errors()
    ]


def last_commander_call_record() -> dict[str, Any] | None:
    value = _LAST_CALL.get()
    return None if value is None else dict(value)


def _failure_class(exc: BaseException) -> str:
    from rimplayer.cloud.failures import classify_http_failure

    return classify_http_failure(exc)
