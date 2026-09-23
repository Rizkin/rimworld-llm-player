"""Classify OpenRouter / OpenAI HTTP failures without conflating schema errors with rate limits."""

from __future__ import annotations

from typing import Any


def classify_http_failure(exc: BaseException) -> str:
    """Map a transport exception to a stable failure class string."""
    name = type(exc).__name__.lower()
    text = str(exc)
    lowered = text.lower()
    status = _status_code(exc)
    if "empty_response" in lowered:
        return "EMPTY_RESPONSE"
    if isinstance(exc, Exception) and type(exc).__name__ == "ValidationError":
        return "SCHEMA_REJECTED"
    if "timeout" in name or "timeout" in lowered:
        return "READ_TIMEOUT"
    if "connection" in name or "connect" in lowered or "tls" in lowered or "dns" in lowered:
        return "CONNECTION_ERROR"
    if status == 429 or "rate limit" in lowered or '"code": 429' in lowered:
        return "RATE_LIMIT"
    if status in {401, 403}:
        return "AUTH_ERROR"
    if status == 400 and _schema_rejection(lowered):
        return "SCHEMA_REJECTED"
    if status == 400:
        return "INVALID_REQUEST"
    if status == 408:
        return "TIMEOUT"
    if isinstance(status, int) and status >= 500:
        return "PROVIDER_ERROR"
    if "badrequesterror" in name or "http" in name:
        return "HTTP_ERROR"
    if "provider" in lowered:
        return "PROVIDER_ERROR"
    return "PROVIDER_ERROR"


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    response = getattr(exc, "response", None)
    if response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            code = error.get("code")
            if isinstance(code, int):
                return code
    return None


def _schema_rejection(lowered: str) -> bool:
    markers = (
        "invalid schema",
        "response_format",
        "json_schema",
        "additionalproperties",
        "required' is required",
        "missing '",
        "text.format.schema",
    )
    return any(marker in lowered for marker in markers)


def failure_details(exc: BaseException) -> dict[str, Any]:
    status = _status_code(exc)
    return {
        "failure_class": classify_http_failure(exc),
        "http_status": status,
        "exception_type": type(exc).__name__,
        "message": str(exc)[:500],
    }
