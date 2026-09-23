"""Read-only OpenRouter preflight for the all-layer hierarchy smoke."""

from __future__ import annotations

import json
import time
from typing import Any

from rimplayer.config import Settings
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.planner.openrouter_client import PROVIDER_ROUTING, persistent_openrouter_client

_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


async def hierarchy_cloud_preflight(settings: Settings) -> dict[str, Any]:
    """Require a real structured completion from Grand and the Strategist."""
    probes = (
        ("GRAND PREFLIGHT", settings.grand_strategy_model, False, 75.0),
        ("STRATEGIST PREFLIGHT", settings.commander_model, True, 40.0),
    )
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        return {"ok": False, "reason": "credentials_missing", "layers": []}
    client, timeout = persistent_openrouter_client(
        settings,
        connect_timeout=10.0,
        read_timeout=75.0,
    )
    layers: list[dict[str, Any]] = []
    for label, requested, deepseek, budget in probes:
        layer = await _probe(client, timeout, label, requested, deepseek=deepseek, budget=budget)
        layers.append(layer)
        _print_layer(layer)
        if not layer["ok"]:
            return {"ok": False, "reason": layer["reason"], "layers": layers}
    return {"ok": True, "reason": None, "layers": layers, "models": [row["requested_model"] for row in layers]}


async def _probe(
    client: Any,
    timeout: Any,
    label: str,
    requested: str,
    *,
    deepseek: bool,
    budget: float,
) -> dict[str, Any]:
    import asyncio

    started = time.perf_counter()
    extra: dict[str, Any] = {"provider": PROVIDER_ROUTING}
    if deepseek:
        extra["reasoning"] = {"effort": "none"}
    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=requested,
                messages=[
                    {
                        "role": "user",
                        "content": 'Connectivity preflight only. Return {"ok": true}.',
                    }
                ],
                max_completion_tokens=128,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "preflight_ok",
                        "strict": True,
                        "schema": _SCHEMA,
                    },
                },
                extra_body=extra,
                timeout=timeout,
            ),
            timeout=budget,
        )
    except Exception as exc:
        return _layer(
            label,
            requested,
            ok=False,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            reason=f"{type(exc).__name__}"[:120],
        )
    latency_ms = (time.perf_counter() - started) * 1000.0
    dumped = response.model_dump() if hasattr(response, "model_dump") else {}
    resolved = str(getattr(response, "model", None) or dumped.get("model") or "")
    provider = dumped.get("provider") if isinstance(dumped, dict) else None
    if provider is None:
        provider = getattr(response, "provider", None)
    text = ""
    if getattr(response, "choices", None):
        text = response.choices[0].message.content or ""
    structured = _structured_ok(text)
    return _layer(
        label,
        requested,
        ok=structured,
        latency_ms=latency_ms,
        resolved_model=resolved or None,
        provider=str(provider) if provider else None,
        reason=None if structured else "structured_output_rejected",
    )


def _structured_ok(text: str) -> bool:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return False
    return isinstance(payload, dict) and payload.get("ok") is True and set(payload) == {"ok"}


def _layer(
    label: str,
    requested: str,
    *,
    ok: bool,
    latency_ms: float,
    reason: str | None = None,
    resolved_model: str | None = None,
    provider: str | None = None,
) -> dict[str, Any]:
    return {
        "label": label,
        "requested_model": requested,
        "resolved_model": resolved_model,
        "provider": provider,
        "latency_ms": round(latency_ms, 1),
        "structured_output": "PASS" if ok else "FAIL",
        "ok": ok,
        "reason": reason,
    }


def _print_layer(layer: dict[str, Any]) -> None:
    print(layer["label"], flush=True)
    print(f"requested_model: {layer['requested_model']}", flush=True)
    print(f"resolved_model: {layer['resolved_model']}", flush=True)
    print(f"provider: {layer['provider']}", flush=True)
    print(f"latency_ms: {layer['latency_ms']}", flush=True)
    print(f"structured_output: {layer['structured_output']}", flush=True)
    if layer.get("reason"):
        print(f"reason: {layer['reason']}", flush=True)
    print(flush=True)
