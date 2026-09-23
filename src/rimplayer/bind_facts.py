from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings


def bind_facts_path(settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    return cfg.artifacts_dir / "rimapi_live" / "bind_facts.json"


def bind_facts_from_probes(
    configured_url: str,
    attempts: list[dict[str, Any]],
    first_reachable_url: str | None,
    *,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous = previous or {}
    ipv4 = next((item for item in attempts if "127.0.0.1" in item.get("url", "")), None)
    ipv6 = next((item for item in attempts if "[::1]" in item.get("url", "")), None)
    host = next((item for item in attempts if "localhost" in item.get("url", "")), None)
    facts = dict(previous)
    facts.update(
        {
            "configured_url": configured_url.rstrip("/"),
            "resolved_listener": previous.get("resolved_listener") or "::1:8765",
            "ipv4_loopback": bool(ipv4 and ipv4.get("ok")) or bool(previous.get("ipv4_loopback")),
            "ipv6_literal_http_usable": bool(ipv6 and ipv6.get("ok"))
            or bool(previous.get("ipv6_literal_http_usable")),
            "hostname_usable": bool(host and host.get("ok")) or bool(previous.get("hostname_usable")),
            "first_reachable_url": first_reachable_url or previous.get("first_reachable_url"),
            "working_base_url": first_reachable_url
            or previous.get("working_base_url")
            or configured_url.rstrip("/"),
        }
    )
    if attempts:
        facts["last_probes"] = attempts
    return facts


def load_bind_facts(settings: Settings | None = None) -> dict[str, Any]:
    path = bind_facts_path(settings)
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def persist_bind_facts(facts: dict[str, Any], settings: Settings | None = None) -> Path:
    path = bind_facts_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(facts, indent=2, default=str), encoding="utf-8")
    return path
