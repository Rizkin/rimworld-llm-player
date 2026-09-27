"""Structured unexpected-failure capture for the controller ledger.

Only ActionExecutor mutates RIMAPI. This module persists diagnostics only.
"""

from __future__ import annotations

import hashlib
import logging
import re
import traceback
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.logging import get_logger

log = get_logger(__name__)
failure_log = logging.getLogger("rimplayer.failure")
_trace_log = logging.getLogger("rimplayer.failure.trace")

SeverityName = Literal["critical", "high", "medium", "low", "info"]

_SECRET_KEY_MARKERS = (
    "api_key",
    "apikey",
    "authorization",
    "password",
    "secret",
    "token",
    "bearer",
    ".env",
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(authorization\s*[:=]\s*|bearer\s+|api[_-]?key\s*[:=]\s*)([^\s,;]+)"
)

# Same fingerprint within this window updates occurrence_count instead of inserting.
_DEDUPE_WINDOW = timedelta(minutes=15)


class FailureEvent(BaseModel):
    """Typed unexpected-failure row. Unknown fields are rejected locally."""

    model_config = ConfigDict(extra="forbid")

    failure_id: str
    component: str
    category: str
    severity: SeverityName
    message: str
    created_at: str
    run_id: str | None = None
    timeline_id: str | None = None
    game_tick: int | None = None
    exception_type: str | None = None
    traceback: str | None = None
    action_id: str | None = None
    intent_id: str | None = None
    planner_request_id: str | None = None
    epoch_id: str | None = None
    grand_strategy_id: str | None = None
    operation: str | None = None
    route: str | None = None
    model: str | None = None
    provider: str | None = None
    recoverable: bool | None = None
    fallback_used: str | None = None
    diagnostic: dict[str, Any] = Field(default_factory=dict)
    fingerprint: str | None = None
    occurrence_count: int = 1
    first_seen_at: str | None = None
    last_seen_at: str | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def redact_secrets(payload: Any) -> Any:
    """Drop secret-looking keys and scrub credential-shaped substrings."""
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        for key, value in payload.items():
            lowered = str(key).lower()
            if lowered in {
                "api_key",
                "openai_api_key",
                "openrouter_api_key",
                "authorization",
                "password",
                "token",
                "secret",
            } or any(marker in lowered for marker in _SECRET_KEY_MARKERS):
                out[key] = "[redacted]"
                continue
            out[key] = redact_secrets(value)
        return out
    if isinstance(payload, list):
        return [redact_secrets(item) for item in payload]
    if isinstance(payload, str):
        return _SECRET_VALUE_RE.sub(r"\1[redacted]", payload)
    return payload


def _normalize_message(message: str) -> str:
    text = " ".join(str(message or "").split())
    text = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "<id>", text, flags=re.I)
    text = re.sub(r"\b\d{4,}\b", "<n>", text)
    return text[:400]


def failure_fingerprint(
    *,
    component: str,
    category: str,
    operation: str | None,
    message: str,
) -> str:
    material = "|".join(
        [
            str(component or "").strip().lower(),
            str(category or "").strip().upper(),
            str(operation or "").strip().lower(),
            _normalize_message(message),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def _short_run(run_id: str | None) -> str:
    if not run_id:
        return "-"
    return run_id[:8]


def _ensure_trace_logger() -> None:
    if _trace_log.handlers:
        return
    _trace_log.setLevel(logging.ERROR)
    _trace_log.propagate = False
    from pathlib import Path

    log_dir = Path("runtime/logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_dir / "rimplayer.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    _trace_log.addHandler(handler)


def _console_line(event: FailureEvent) -> str:
    return (
        f"component={event.component} category={event.category} "
        f"failure_id={event.failure_id} run={_short_run(event.run_id)} "
        f"tick={event.game_tick if event.game_tick is not None else '-'} "
        f"recoverable={event.recoverable} fallback={event.fallback_used or '-'} "
        f"message={event.message}"
    )


def _emit_logs(event: FailureEvent, *, exc: BaseException | None) -> None:
    line = _console_line(event)
    failure_log.error(line)
    _ensure_trace_logger()
    if exc is not None:
        _trace_log.error("failure_id=%s traceback follows", event.failure_id, exc_info=exc)
    elif event.traceback:
        _trace_log.error("failure_id=%s\n%s", event.failure_id, event.traceback)


def build_failure_event(
    *,
    component: str,
    category: str,
    message: str,
    severity: SeverityName = "high",
    run_id: str | None = None,
    timeline_id: str | None = None,
    game_tick: int | None = None,
    exc: BaseException | None = None,
    exception_type: str | None = None,
    tb: str | None = None,
    action_id: str | None = None,
    intent_id: str | None = None,
    planner_request_id: str | None = None,
    epoch_id: str | None = None,
    grand_strategy_id: str | None = None,
    operation: str | None = None,
    route: str | None = None,
    model: str | None = None,
    provider: str | None = None,
    recoverable: bool | None = None,
    fallback_used: str | None = None,
    diagnostic: dict[str, Any] | None = None,
    failure_id: str | None = None,
) -> FailureEvent:
    created = _now()
    resolved_type = exception_type
    resolved_tb = tb
    if exc is not None:
        resolved_type = resolved_type or type(exc).__name__
        if resolved_tb is None:
            resolved_tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        if not message:
            message = f"{type(exc).__name__}: {exc}"
    safe_diagnostic = redact_secrets(dict(diagnostic or {}))
    if not isinstance(safe_diagnostic, dict):
        safe_diagnostic = {"value": safe_diagnostic}
    event = FailureEvent(
        failure_id=failure_id or str(uuid.uuid4()),
        component=component,
        category=category,
        severity=severity,
        message=str(message)[:1000],
        created_at=created,
        run_id=run_id,
        timeline_id=timeline_id,
        game_tick=game_tick,
        exception_type=resolved_type,
        traceback=resolved_tb,
        action_id=action_id,
        intent_id=intent_id,
        planner_request_id=planner_request_id,
        epoch_id=epoch_id,
        grand_strategy_id=grand_strategy_id,
        operation=operation,
        route=route,
        model=model,
        provider=provider,
        recoverable=recoverable,
        fallback_used=fallback_used,
        diagnostic=safe_diagnostic,
        fingerprint=failure_fingerprint(
            component=component,
            category=category,
            operation=operation,
            message=str(message),
        ),
        occurrence_count=1,
        first_seen_at=created,
        last_seen_at=created,
    )
    return event


def record_exception(
    ledger: Any | None,
    *,
    component: str,
    category: str,
    message: str = "",
    severity: SeverityName = "high",
    run_id: str | None = None,
    timeline_id: str | None = None,
    game_tick: int | None = None,
    exc: BaseException | None = None,
    action_id: str | None = None,
    intent_id: str | None = None,
    planner_request_id: str | None = None,
    epoch_id: str | None = None,
    grand_strategy_id: str | None = None,
    operation: str | None = None,
    route: str | None = None,
    model: str | None = None,
    provider: str | None = None,
    recoverable: bool | None = None,
    fallback_used: str | None = None,
    diagnostic: dict[str, Any] | None = None,
) -> str | None:
    """Persist one FailureEvent. Never raises a second failure if the ledger is down."""
    try:
        event = build_failure_event(
            component=component,
            category=category,
            message=message or (f"{type(exc).__name__}: {exc}" if exc is not None else "failure"),
            severity=severity,
            run_id=run_id,
            timeline_id=timeline_id,
            game_tick=game_tick,
            exc=exc,
            action_id=action_id,
            intent_id=intent_id,
            planner_request_id=planner_request_id,
            epoch_id=epoch_id,
            grand_strategy_id=grand_strategy_id,
            operation=operation,
            route=route,
            model=model,
            provider=provider,
            recoverable=recoverable,
            fallback_used=fallback_used,
            diagnostic=diagnostic,
        )
    except Exception as build_exc:  # noqa: BLE001 — must not cascade
        log.exception("failed to build FailureEvent: %s", build_exc)
        return None

    _emit_logs(event, exc=exc)

    if ledger is None:
        return event.failure_id

    try:
        return str(ledger.persist_failure_event(event, dedupe_window=_DEDUPE_WINDOW))
    except Exception as persist_exc:  # noqa: BLE001 — must not cascade
        log.exception("ledger unavailable for failure_id=%s: %s", event.failure_id, persist_exc)
        return event.failure_id
