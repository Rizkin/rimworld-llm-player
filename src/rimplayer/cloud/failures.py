"""Classify OpenRouter / OpenAI HTTP failures without conflating schema errors with rate limits."""

from __future__ import annotations

from typing import Any


def classify_http_failure(exc: BaseException) -> str:
    """Map a transport exception to a stable failure class string.

    Timeout phase is taken from the exception class / ``__cause__`` /
    ``__context__`` chain (including underlying ``httpx`` timeouts). Never
    infer CONNECT vs READ from elapsed wall time alone.
    """
    name = type(exc).__name__.lower()
    text = str(exc)
    lowered = text.lower()
    status = _status_code(exc)
    if "empty_response" in lowered:
        return "EMPTY_RESPONSE"
    if isinstance(exc, Exception) and type(exc).__name__ == "ValidationError":
        return "SCHEMA_REJECTED"
    timeout_class = classify_timeout_chain(exc)
    if timeout_class is not None:
        return timeout_class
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


def classify_timeout_chain(exc: BaseException) -> str | None:
    """Return CONNECT_TIMEOUT / READ_TIMEOUT / POOL_TIMEOUT / OUTER_ASYNC_TIMEOUT or None."""
    try:
        import httpx
    except ImportError:  # pragma: no cover
        httpx = None  # type: ignore[assignment]

    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if httpx is not None:
            if isinstance(cur, httpx.ConnectTimeout):
                return "CONNECT_TIMEOUT"
            if isinstance(cur, httpx.ReadTimeout):
                return "READ_TIMEOUT"
            if isinstance(cur, httpx.PoolTimeout):
                return "POOL_TIMEOUT"
            if isinstance(cur, httpx.WriteTimeout):
                return "READ_TIMEOUT"
        type_name = type(cur).__name__
        lowered_name = type_name.lower()
        if type_name in {"TimeoutError", "CancelledError"} or "asyncio" in type(
            cur
        ).__module__.lower():
            if "timeout" in lowered_name or type_name == "TimeoutError":
                return "OUTER_ASYNC_TIMEOUT"
        # Walk before generic APITimeoutError fallback so httpx cause wins.
        nxt = cur.__cause__ if cur.__cause__ is not None else cur.__context__
        if nxt is None and ("timeout" in lowered_name or "timeout" in str(cur).lower()):
            # APITimeoutError without preserved httpx cause — phase unknown at type level.
            return "READ_TIMEOUT"
        cur = nxt
    return None


def timeout_chain_repr(exc: BaseException) -> list[dict[str, str]]:
    """Serializable exception chain for TIMEOUT_TRACE / CALL_FAILED evidence."""
    out: list[dict[str, str]] = []
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        out.append(
            {
                "type": type(cur).__name__,
                "module": type(cur).__module__,
                "repr": repr(cur)[:400],
                "str": str(cur)[:400],
            }
        )
        cur = cur.__cause__ if cur.__cause__ is not None else cur.__context__
    return out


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
        "timeout_chain": timeout_chain_repr(exc),
    }
