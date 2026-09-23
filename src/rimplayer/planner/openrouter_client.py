"""Reusable OpenRouter client pool with the Windows SSL-context workaround."""

from __future__ import annotations

import hashlib
import ssl
from typing import Any

import httpx

from rimplayer.config import Settings

_CLIENTS: dict[tuple[str, str, float, float], Any] = {}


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
    base_url = settings.openai_base_url.rstrip("/")
    key_hash = hashlib.sha256(settings.openai_api_key.encode()).hexdigest()[:16]
    cache_key = (base_url, key_hash, connect_timeout, read_timeout)
    timeout = httpx.Timeout(
        read_timeout,
        connect=connect_timeout,
        read=read_timeout,
        write=read_timeout,
        pool=connect_timeout,
    )
    client = _CLIENTS.get(cache_key)
    if client is None:
        http_client = httpx.AsyncClient(
            verify=ssl.create_default_context(),
            timeout=timeout,
        )
        kwargs: dict[str, Any] = {
            "api_key": settings.openai_api_key or None,
            "max_retries": 0,
            "timeout": timeout,
            "http_client": http_client,
        }
        if base_url:
            kwargs["base_url"] = base_url
        client = AsyncOpenAI(**kwargs)
        _CLIENTS[cache_key] = client
    return client, timeout


PROVIDER_ROUTING = {
    "sort": "latency",
    "allow_fallbacks": True,
    "require_parameters": True,
}
