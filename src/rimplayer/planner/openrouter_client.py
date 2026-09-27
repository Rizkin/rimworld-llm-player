"""Reusable OpenRouter client pool with the Windows SSL-context workaround."""

from __future__ import annotations

import hashlib
import ssl
from typing import Any

import httpx

from rimplayer.config import Settings

# Cache identity includes timeout profile so Council (10/90) never reuses a
# shorter-read client built for Commander/preflight/cloud probes.
_CLIENTS: dict[tuple[str, str, float, float], Any] = {}


def openrouter_cache_key(
    settings: Settings,
    *,
    connect_timeout: float,
    read_timeout: float,
) -> tuple[str, str, float, float]:
    base_url = (settings.openrouter_base_url or "").rstrip("/")
    key_hash = hashlib.sha256((settings.openrouter_api_key or "").encode()).hexdigest()[:16]
    return (base_url, key_hash, float(connect_timeout), float(read_timeout))


def build_openrouter_timeout(*, connect_timeout: float, read_timeout: float) -> httpx.Timeout:
    return httpx.Timeout(
        read_timeout,
        connect=connect_timeout,
        read=read_timeout,
        write=read_timeout,
        pool=connect_timeout,
    )


def timeout_profile(timeout: httpx.Timeout) -> dict[str, float | None]:
    return {
        "connect": timeout.connect,
        "read": timeout.read,
        "write": timeout.write,
        "pool": timeout.pool,
    }


def persistent_openrouter_client(
    settings: Settings,
    *,
    connect_timeout: float,
    read_timeout: float,
) -> tuple[Any, httpx.Timeout]:
    """Return a process-scoped AsyncOpenAI client and its timeout settings."""
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise RuntimeError("openai extra is not installed") from exc
    cache_key = openrouter_cache_key(
        settings, connect_timeout=connect_timeout, read_timeout=read_timeout
    )
    timeout = build_openrouter_timeout(
        connect_timeout=connect_timeout, read_timeout=read_timeout
    )
    client = _CLIENTS.get(cache_key)
    if client is None:
        http_client = httpx.AsyncClient(
            verify=ssl.create_default_context(),
            timeout=timeout,
        )
        kwargs: dict[str, Any] = {
            "api_key": settings.openrouter_api_key or None,
            "max_retries": 0,
            "timeout": timeout,
            "http_client": http_client,
        }
        base_url = cache_key[0]
        if base_url:
            kwargs["base_url"] = base_url
        client = AsyncOpenAI(**kwargs)
        _CLIENTS[cache_key] = client
    return client, timeout


def clear_openrouter_client_cache() -> None:
    """Test helper — drop process-scoped clients."""
    _CLIENTS.clear()


PROVIDER_ROUTING = {
    "sort": "latency",
    "allow_fallbacks": True,
    "require_parameters": True,
}
