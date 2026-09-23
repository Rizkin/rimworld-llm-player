"""OpenRouter structured output for GrandStrategyPlan. No gameplay tools and no RIMAPI."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Protocol

from rimplayer.cloud.failures import classify_http_failure, failure_details
from rimplayer.cloud.strict_schema import ProviderSchemaError
from rimplayer.config import Settings
from rimplayer.grand_strategy.cadence import GRAND_MAX_OUTPUT_TOKENS
from rimplayer.grand_strategy.cards import select_grand_cards
from rimplayer.grand_strategy.compact import compact_dossier
from rimplayer.grand_strategy.dossier import GrandStrategyDossier
from rimplayer.grand_strategy.models import GrandCallRecord, GrandStrategyPlan
from rimplayer.grand_strategy.wire import (
    GrandStrategyWirePlan,
    grand_wire_provider_schema,
    wire_to_grand_plan,
)
from rimplayer.logging import get_logger
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.planner.openrouter_client import PROVIDER_ROUTING, persistent_openrouter_client

log = get_logger(__name__)

GRAND_STRATEGY_MODEL = "openai/gpt-5.6-sol-pro"
GRAND_CONNECT_TIMEOUT_SECONDS = 10.0
GRAND_READ_TIMEOUT_SECONDS = 120.0
GRAND_TOTAL_BUDGET_SECONDS = 180.0

GRAND_SYSTEM_PREFIX = """You are the Grand Strategist for a RimWorld colony.
Decide what kind of colony this should become over the next grand cycle.
Return one JSON object matching GrandStrategyWirePlan.
Use 4 to 10 grand objectives and directional phase guidance.
Phase guidance is not a binding plan. The Commander writes each epoch plan.
Do not emit ActionIntents, RIMAPI routes, coordinates as actions, or gameplay tools.
Do not include chain-of-thought.
No build, draft, research mutation, work priority, recruit, HTTP, or RIMAPI tool.
"""


class GrandCompletion(Protocol):
    content: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    ttft_ms: float | None
    latency_ms: float
    cost_usd: float | None
    resolved_model: str | None
    provider: str | None
    http_status: int | None


class GrandCompleter(Protocol):
    async def __call__(self, request: dict[str, Any]) -> GrandCompletion: ...


def grand_response_format() -> dict[str, Any]:
    """Provider-strict wire schema. Raises ProviderSchemaError before any HTTP call."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "GrandStrategyWirePlan",
            "strict": True,
            "schema": grand_wire_provider_schema(),
        },
    }


def grand_request_body(
    *,
    model: str,
    dossier: GrandStrategyDossier,
    grand_days: float,
    epoch_days: float,
    validation_error: str | None = None,
    cards: list[dict[str, str]] | None = None,
    knowledge_context: str | None = None,
    rag_context: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stable system prefix, schema output, and no gameplay tools."""
    user: dict[str, Any] = {
        "grand_days": grand_days,
        "epoch_days": epoch_days,
        "cards": cards if cards is not None else select_grand_cards(limit=30),
        "dossier": json.loads(dossier.model_dump_json()),
    }
    if validation_error:
        user["validation_error"] = validation_error[:500]
    if knowledge_context is not None:
        user["knowledge_reference"] = knowledge_context
    if rag_context is not None:
        user["rag_reference"] = rag_context
    if intelligence_brief is not None:
        user["intelligence_brief"] = intelligence_brief
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": GRAND_SYSTEM_PREFIX},
            {"role": "user", "content": json.dumps(user)},
        ],
        "response_format": grand_response_format(),
        "max_completion_tokens": GRAND_MAX_OUTPUT_TOKENS,
        "extra_body": {"provider": PROVIDER_ROUTING},
    }


def parse_grand_plan(
    content: str,
    *,
    dossier: GrandStrategyDossier,
    grand_days: float,
    epoch_days: float,
) -> GrandStrategyPlan:
    """Parse wire schema output and convert it into the internal domain plan."""
    payload: Any = json.loads(content)
    if not isinstance(payload, dict):
        raise ValueError("grand response was not an object")
    wire = GrandStrategyWirePlan.model_validate(payload)
    return wire_to_grand_plan(
        wire,
        start_tick=int(dossier.current_tick),
        grand_days=grand_days,
        epoch_days=epoch_days,
    )


async def request_grand_plan(
    settings: Settings,
    dossier: GrandStrategyDossier,
    *,
    grand_days: float,
    epoch_days: float,
    validation_error: str | None = None,
    completer: GrandCompleter | None = None,
    knowledge_context: str | None = None,
    rag_context: str | None = None,
    intelligence_brief: dict[str, Any] | None = None,
) -> tuple[GrandStrategyPlan | None, GrandCallRecord]:
    """One schema call. The manager owns the single validation retry."""
    model = (settings.grand_strategy_model or GRAND_STRATEGY_MODEL).strip() or GRAND_STRATEGY_MODEL
    compacted = compact_dossier(dossier)
    try:
        request = grand_request_body(
            model=model,
            dossier=compacted,
            grand_days=grand_days,
            epoch_days=epoch_days,
            validation_error=validation_error,
            knowledge_context=knowledge_context,
            rag_context=rag_context,
            intelligence_brief=intelligence_brief,
        )
    except ProviderSchemaError as exc:
        return None, GrandCallRecord(
            model=model,
            requested_model=model,
            provider="openrouter",
            provider_success=False,
            failure_class="SCHEMA_REJECTED",
            schema_valid=False,
            outcome=f"GRAND_SCHEMA_PROVIDER_INCOMPATIBLE: {exc}"[:500],
        )
    if "tools" in request:
        raise RuntimeError("grand strategist must not be given gameplay tools")
    if completer is None and (not settings.cloud_enabled or not has_cloud_credentials(settings)):
        log.info("Grand Strategist unavailable: no cloud credentials")
        return None, GrandCallRecord(
            model=model,
            requested_model=model,
            provider="openrouter",
            outcome="no credentials",
            schema_valid=False,
        )
    started = time.perf_counter()
    try:
        if completer is None:
            completed: GrandCompletion = await _openrouter_complete(settings, request)
        else:
            completed = await completer(request)
    except Exception as exc:
        latency = (time.perf_counter() - started) * 1000
        details = failure_details(exc)
        log.info(
            "Grand Strategist call failed: %s failure_class=%s http_status=%s",
            type(exc).__name__,
            details["failure_class"],
            details["http_status"],
        )
        return None, GrandCallRecord(
            model=model,
            requested_model=model,
            provider="openrouter",
            provider_success=False,
            failure_class=details["failure_class"],
            latency_ms=latency,
            schema_valid=False,
            outcome=f"{type(exc).__name__}: {exc}"[:500],
        )
    try:
        payload: Any = json.loads(completed.content)
        if not isinstance(payload, dict):
            raise ValueError("grand response was not an object")
        wire = GrandStrategyWirePlan.model_validate(payload)
    except Exception as exc:
        return None, _record(
            model,
            completed,
            schema_valid=False,
            conversion_valid=False,
            outcome=f"{type(exc).__name__}: {exc}"[:500],
        )
    try:
        plan = wire_to_grand_plan(
            wire,
            start_tick=int(compacted.current_tick),
            grand_days=grand_days,
            epoch_days=epoch_days,
        )
    except Exception as exc:
        return None, _record(
            model,
            completed,
            schema_valid=True,
            conversion_valid=False,
            outcome=f"{type(exc).__name__}: {exc}"[:500],
        )
    return plan, _record(model, completed, schema_valid=True, conversion_valid=True, outcome="ok")


def _record(
    model: str,
    completed: GrandCompletion,
    *,
    schema_valid: bool,
    conversion_valid: bool,
    outcome: str,
) -> GrandCallRecord:
    resolved = getattr(completed, "resolved_model", None) or model
    provider = getattr(completed, "provider", None) or "openrouter"
    success = schema_valid and conversion_valid
    failure: str | None = None
    if not schema_valid:
        failure = "SCHEMA_REJECTED"
    elif not conversion_valid:
        failure = "SCHEMA_REJECTED"
    return GrandCallRecord(
        model=model,
        requested_model=model,
        resolved_model=str(resolved),
        provider=str(provider),
        provider_success=success,
        failure_class=failure,
        input_tokens=completed.input_tokens,
        cached_tokens=completed.cached_tokens,
        output_tokens=completed.output_tokens,
        ttft_ms=completed.ttft_ms,
        latency_ms=completed.latency_ms,
        cost_usd=completed.cost_usd,
        schema_valid=schema_valid,
        outcome=outcome,
    )


class _Completion:
    def __init__(
        self,
        *,
        content: str,
        input_tokens: int,
        cached_tokens: int,
        output_tokens: int,
        ttft_ms: float | None,
        latency_ms: float,
        cost_usd: float | None,
        resolved_model: str | None = None,
        provider: str | None = None,
        http_status: int | None = None,
    ) -> None:
        self.content = content
        self.input_tokens = input_tokens
        self.cached_tokens = cached_tokens
        self.output_tokens = output_tokens
        self.ttft_ms = ttft_ms
        self.latency_ms = latency_ms
        self.cost_usd = cost_usd
        self.resolved_model = resolved_model
        self.provider = provider
        self.http_status = http_status


async def _openrouter_complete(settings: Settings, request: dict[str, Any]) -> _Completion:
    """Schema call. Reasoning effort is left at the model default."""
    client, _timeout = persistent_openrouter_client(
        settings,
        connect_timeout=GRAND_CONNECT_TIMEOUT_SECONDS,
        read_timeout=GRAND_READ_TIMEOUT_SECONDS,
    )
    started = time.perf_counter()
    ttft_ms: float | None = None
    parts: list[str] = []
    input_tokens = 0
    cached_tokens = 0
    output_tokens = 0
    cost: float | None = None
    resolved_model: str | None = None
    provider: str | None = None

    async def consume() -> _Completion:
        nonlocal cached_tokens, cost, input_tokens, output_tokens, ttft_ms, resolved_model, provider
        stream = await client.chat.completions.create(**request, stream=True, stream_options={"include_usage": True})
        async for chunk in stream:
            dumped = chunk.model_dump() if hasattr(chunk, "model_dump") else {}
            model = getattr(chunk, "model", None) or (dumped.get("model") if isinstance(dumped, dict) else None)
            if model:
                resolved_model = str(model)
            chunk_provider = dumped.get("provider") if isinstance(dumped, dict) else None
            if chunk_provider is None:
                chunk_provider = getattr(chunk, "provider", None)
            if chunk_provider:
                provider = str(chunk_provider)
            choices = getattr(chunk, "choices", None) or []
            if choices:
                delta = getattr(choices[0], "delta", None)
                text = getattr(delta, "content", None) if delta is not None else None
                if text:
                    if ttft_ms is None:
                        ttft_ms = (time.perf_counter() - started) * 1000
                    parts.append(str(text))
            usage = getattr(chunk, "usage", None)
            if usage is not None:
                input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
                output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
                details = getattr(usage, "prompt_tokens_details", None)
                cached_tokens = int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0
                raw_cost = getattr(usage, "cost", None)
                if isinstance(raw_cost, int | float):
                    cost = float(raw_cost)
        latency_ms = (time.perf_counter() - started) * 1000
        return _Completion(
            content="".join(parts),
            input_tokens=input_tokens,
            cached_tokens=cached_tokens,
            output_tokens=output_tokens,
            ttft_ms=ttft_ms,
            latency_ms=latency_ms,
            cost_usd=cost,
            resolved_model=resolved_model,
            provider=provider,
            http_status=200,
        )
    return await asyncio.wait_for(consume(), timeout=GRAND_TOTAL_BUDGET_SECONDS)


def _failure_class(exc: BaseException) -> str:
    return classify_http_failure(exc)
