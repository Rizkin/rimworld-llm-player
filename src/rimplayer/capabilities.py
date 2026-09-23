from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.logging import get_logger
from rimplayer.models import CacheEndpointReport, CapabilityRecord, TransportCategory, VersionInfo
from rimplayer.transport import Transport

log = get_logger(__name__)

READONLY_DISCOVERY_ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/api/v1/version", None),
    ("GET", "/api/v1/dev/endpoints", None),
    ("GET", "/api/v1/docs", None),
    ("GET", "/api/v1/docs/export", None),
    ("GET", "/api/v1/core/docs/export", None),
    ("GET", "/api/v1/mods/list", None),
    ("GET", "/api/v1/mods/info", None),
    ("GET", "/api/v1/game/settings", None),
    ("GET", "/api/v1/cache/status", None),
    ("GET", "/api/v1/game/state", None),
    ("GET", "/api/v1/ui/windows", None),
    ("GET", "/api/v1/datetime", None),
    ("GET", "/api/v1/maps", None),
    ("GET", "/api/v1/work-list", None),
]


def _artifact_dir(settings: Settings) -> Path:
    path = settings.artifacts_dir / "rimapi_live"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _probe_dir(settings: Settings) -> Path:
    path = settings.artifacts_dir / "probes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def extract_version(data: Any) -> VersionInfo:
    if not isinstance(data, dict):
        return VersionInfo(raw={})
    rimworld = (
        data.get("rimworld_version")
        or data.get("rim_world_version")
        or data.get("game_version")
        or data.get("rimWorldVersion")
        or data.get("gameVersion")
    )
    rimapi = (
        data.get("rimapi_version")
        or data.get("mod_version")
        or data.get("version")
        or data.get("api_mod_version")
    )
    api = data.get("api_version") or data.get("apiVersion")
    return VersionInfo(
        rimworld_version=str(rimworld) if rimworld is not None else None,
        rimapi_version=str(rimapi) if rimapi is not None else None,
        api_version=str(api) if api is not None else None,
        raw=data,
    )


def extract_endpoints(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("endpoints", "data", "items", "routes"):
            nested = payload.get(key)
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, dict)]
            if isinstance(nested, dict) and "endpoints" in nested:
                return extract_endpoints(nested["endpoints"])
        if "method" in payload and ("path" in payload or "route" in payload):
            return [payload]
    return []


def cache_reports_from_status(payload: Any) -> list[CacheEndpointReport]:
    reports: list[CacheEndpointReport] = []
    if not isinstance(payload, dict):
        return reports
    entries = payload.get("endpoints") or payload.get("entries") or payload.get("items")
    if isinstance(entries, list):
        for item in entries:
            if not isinstance(item, dict):
                continue
            route = str(item.get("route") or item.get("path") or item.get("endpoint") or "")
            if not route:
                continue
            reports.append(
                CacheEndpointReport(
                    route=route,
                    cached=item.get("cached"),
                    ttl=item.get("ttl") or item.get("ttl_seconds"),
                    immediate_verification_safe=item.get("immediate_verification_safe"),
                    realtime_alternative=item.get("realtime_alternative"),
                )
            )
    return reports


async def discover_readonly(transport: Transport, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or get_settings()
    captured: dict[str, Any] = {
        "captured_at": datetime.now(UTC).isoformat(),
        "base_url": transport.base_url,
        "routes": {},
        "mutations_attempted": False,
    }
    for method, route, query in READONLY_DISCOVERY_ROUTES:
        result = await transport.request(method, route, query=query)
        captured["routes"][route] = {
            "method": method,
            "category": result.category.value,
            "http_status": result.http_status,
            "success": result.envelope.success if result.envelope else None,
            "data": result.envelope.data if result.envelope else None,
            "errors": result.envelope.errors if result.envelope else None,
            "error_message": result.error_message,
        }
        log.info(
            "readonly probe %s %s -> %s http=%s",
            method,
            route,
            result.category.value,
            result.http_status,
        )
    version_route = captured["routes"].get("/api/v1/version") or {}
    version = extract_version(version_route.get("data"))
    endpoints = extract_endpoints(
        (captured["routes"].get("/api/v1/dev/endpoints") or {}).get("data")
    )
    cache_payload = (captured["routes"].get("/api/v1/cache/status") or {}).get("data")
    cache_reports = [item.model_dump() for item in cache_reports_from_status(cache_payload)]
    mods = (captured["routes"].get("/api/v1/mods/list") or {}).get("data")
    settings_data = (captured["routes"].get("/api/v1/game/settings") or {}).get("data")
    game_state = (captured["routes"].get("/api/v1/game/state") or {}).get("data")

    art = _artifact_dir(cfg)
    _write_json(art / "endpoints.json", endpoints)
    docs_payload = (captured["routes"].get("/api/v1/docs/export") or {}).get("data")
    if docs_payload is None:
        docs_payload = (captured["routes"].get("/api/v1/docs") or {}).get("data")
    if docs_payload is None:
        docs_payload = (captured["routes"].get("/api/v1/core/docs/export") or {}).get("data")
    if docs_payload is not None:
        suffix = "json" if not isinstance(docs_payload, str) else "txt"
        target = art / f"docs.{suffix}"
        if isinstance(docs_payload, str):
            target.write_text(docs_payload, encoding="utf-8")
        else:
            _write_json(target, docs_payload)
    _write_json(art / "mods.json", mods)
    _write_json(art / "settings.json", settings_data)
    _write_json(
        art / "cache_report.json",
        {"raw": cache_payload, "per_endpoint": cache_reports},
    )
    readonly_caps = {
        "captured_at": captured["captured_at"],
        "base_url": transport.base_url,
        "rimworld_version": version.rimworld_version,
        "rimapi_version": version.rimapi_version,
        "api_version": version.api_version,
        "endpoint_count": len(endpoints),
        "mods": mods,
        "game_state": game_state,
        "cache_reports": cache_reports,
        "reachable": any(
            (item.get("category") == TransportCategory.TRANSPORT_SUCCESS.value)
            for item in captured["routes"].values()
        ),
        "mutations_attempted": False,
        "source_precedence": [
            "live endpoint discovery",
            "live exported docs/schema",
            "official bundled requests/Bruno collection",
            "public docs",
        ],
    }
    _write_json(_probe_dir(cfg) / "capabilities_readonly.json", readonly_caps)
    captured["version"] = version.model_dump()
    captured["readonly_summary"] = readonly_caps
    return captured


def fingerprint_endpoints(endpoints: list[dict[str, Any]]) -> str:
    keys = sorted(
        f"{item.get('method', '')}:{item.get('path') or item.get('route') or ''}"
        for item in endpoints
    )
    return "|".join(keys)


def load_readonly_capabilities(settings: Settings | None = None) -> dict[str, Any] | None:
    cfg = settings or get_settings()
    path = _probe_dir(cfg) / "capabilities_readonly.json"
    if not path.exists():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else None


def load_write_capabilities(settings: Settings | None = None) -> dict[str, Any] | None:
    cfg = settings or get_settings()
    path = _probe_dir(cfg) / "capabilities.json"
    if not path.exists():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else None


def capability_or_null(records: dict[str, CapabilityRecord], key: str) -> dict[str, Any]:
    record = records.get(key)
    if record is None:
        return CapabilityRecord(semantic=key, available=None).model_dump()
    return record.model_dump()
