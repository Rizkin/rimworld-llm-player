"""OpenRouter Commander latency benchmark.

Uses the production Commander chat body on one persistent client.
Does not start RimWorld and does not call RIMAPI.
"""

from __future__ import annotations

import asyncio
import contextvars
import csv
import json
import random
import ssl
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from rimplayer.config import Settings
from tools.latency.commander_cases import EPOCH_DAYS, build_commander_cases, paired_calls
from tools.latency.openrouter_report import render_openrouter_report, terminal_openrouter
from tools.latency.openrouter_stats import over_budget, project_cost, summarize_openrouter
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.planner.commander_client import (
    COMMANDER_TIMEOUT_SECONDS,
    _model_name,
    _parse_plan,
    commander_request,
)
from rimplayer.strategy.commander import validate_epoch_plan

_OUTER_TIMEOUT_SECONDS = COMMANDER_TIMEOUT_SECONDS + 15
_PROBE_CALLS = 10
_mark: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("openrouter_mark", default=None)

_CSV_FIELDS: tuple[str, ...] = (
    "request_number",
    "pair_id",
    "mode",
    "category",
    "scenario_id",
    "prompt_chars",
    "prompt_bytes",
    "prompt_tokens",
    "provider",
    "model",
    "headers_latency_ms",
    "first_event_ms",
    "first_content_ms",
    "ttft_ms",
    "stream_generation_ms",
    "client_total_ms",
    "completion_tokens",
    "reasoning_tokens",
    "cached_tokens",
    "cache_hit",
    "total_tokens",
    "output_tps",
    "cost",
    "generation_id",
    "provider_latency",
    "provider_generation_time",
    "provider_throughput",
    "finish_reason",
    "schema_valid",
    "objectives_valid",
    "policy_valid",
    "unknown_fields",
    "parse_failure",
    "error_type",
    "timeout",
    "provider_error",
)


async def run_openrouter_benchmark(
    settings: Settings,
    *,
    requests: int,
    warmup: int,
    seed: int,
    max_cost_usd: float,
) -> int:
    if requests <= 0 or requests % 2 != 0 or (requests // 2) % 5 != 0:
        print("requests must be a positive even multiple of 10", flush=True)
        return 2
    if warmup < 0 or max_cost_usd <= 0:
        print("warmup must be >= 0 and max-cost-usd must be positive", flush=True)
        return 2
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        print("Commander credentials are missing. Benchmark not started.", flush=True)
        return 2
    cases = build_commander_cases(requests // 2, seed)
    calls = paired_calls(cases, seed)
    started = datetime.now(UTC)
    print(
        f"OpenRouter Commander benchmark model={_model_name(settings)} "
        f"timeout_s={COMMANDER_TIMEOUT_SECONDS} calls={requests} warmup={warmup} "
        f"max_cost_usd={max_cost_usd:.2f}",
        flush=True,
    )
    client, http_client = _open_client(settings)
    rows: list[dict[str, Any]] = []
    stop_reason = ""
    known_costs: list[float] = []
    probe_costs: list[float] = []
    try:
        warm = list(calls)
        random.Random(seed + 997).shuffle(warm)
        for index in range(warmup):
            case, mode = warm[index % len(warm)]
            warm_row = await _measure(client, http_client, settings, case, mode, request_number=0)
            _note_cost(known_costs, warm_row)
            if (index + 1) % 10 == 0 or index + 1 == warmup:
                print(f"warmup {index + 1}/{warmup}", flush=True)
        if over_budget(None, sum(known_costs), max_cost_usd):
            stop_reason = "max_cost_usd"
        for index, (case, mode) in enumerate(calls, start=1):
            if stop_reason:
                break
            row = await _measure(client, http_client, settings, case, mode, request_number=index)
            rows.append(row)
            _note_cost(known_costs, row)
            if index <= _PROBE_CALLS:
                _note_cost(probe_costs, row)
            if index == min(_PROBE_CALLS, requests):
                projected = project_cost(
                    spent=sum(known_costs),
                    known_costs=probe_costs,
                    done=index,
                    planned=requests,
                )
                _print_projection(probe_costs, projected, max_cost_usd, index, requests)
                if over_budget(projected, sum(known_costs), max_cost_usd):
                    stop_reason = "max_cost_usd"
                    break
            elif over_budget(None, sum(known_costs), max_cost_usd):
                stop_reason = "max_cost_usd"
                break
            if index % 10 == 0 or index == requests:
                print(
                    f"measured {index}/{requests} mode={mode} category={case.category} "
                    f"total_ms={row.get('client_total_ms')} ttft_ms={row.get('ttft_ms')}",
                    flush=True,
                )
            if _consecutive_failures(rows) >= 5:
                stop_reason = "consecutive_provider_errors"
                break
    finally:
        await client.close()
        await http_client.aclose()
    summary = summarize_openrouter(rows)
    summary.update(
        {
            "warmup": warmup,
            "seed": seed,
            "planned_requests": requests,
            "measured_requests": len(rows),
            "stopped": stop_reason or None,
            "max_cost_usd": max_cost_usd,
            "timeout_seconds": COMMANDER_TIMEOUT_SECONDS,
            "outer_timeout_seconds": _OUTER_TIMEOUT_SECONDS,
            "model": _model_name(settings),
            "reasoning_effort": "none",
            "concurrency": 1,
            "base_host": urlparse(settings.openrouter_base_url or "").hostname,
        }
    )
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    out_dir = settings.artifacts_dir / "latency" / "openrouter" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        out_dir / "config.json",
        {
            "requests": requests,
            "warmup": warmup,
            "seed": seed,
            "max_cost_usd": max_cost_usd,
            "model": _model_name(settings),
            "reasoning_effort": "none",
            "timeout_seconds": COMMANDER_TIMEOUT_SECONDS,
            "started_utc": started.isoformat(),
            "stopped": stop_reason or None,
        },
    )
    _write_csv(out_dir / "raw.csv", rows)
    _write_json(out_dir / "summary.json", _round(summary))
    report = render_openrouter_report(summary, settings.artifacts_dir)
    (out_dir / "REPORT.md").write_text(report, encoding="utf-8")
    latest = settings.artifacts_dir / "latency" / "openrouter" / "latest.json"
    _write_json(latest, {"path": str(out_dir), "started_utc": started.isoformat()})
    print(terminal_openrouter(summary), flush=True)
    print("OpenRouter benchmark complete.", flush=True)
    print(f"REPORT.md: {out_dir / 'REPORT.md'}", flush=True)
    print(f"summary.json: {out_dir / 'summary.json'}", flush=True)
    return 0


def _note_cost(known_costs: list[float], row: dict[str, Any]) -> None:
    cost = row.get("cost")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        known_costs.append(float(cost))


def _print_projection(
    known_costs: list[float],
    projected: float | None,
    cap: float,
    done: int,
    planned: int,
) -> None:
    mean = (sum(known_costs) / len(known_costs)) if known_costs else None
    mean_text = "null" if mean is None else f"{mean:.6f}"
    projected_text = "null" if projected is None else f"{projected:.4f}"
    print(
        f"probe measured={done}/{planned} mean_cost_usd={mean_text} "
        f"projected_total_cost_usd={projected_text} cap_usd={cap:.2f}",
        flush=True,
    )


def _consecutive_failures(rows: list[dict[str, Any]]) -> int:
    count = 0
    for row in reversed(rows):
        if row.get("provider_error") or row.get("timeout"):
            count += 1
            continue
        break
    return count


def _open_client(settings: Settings) -> tuple[Any, httpx.AsyncClient]:
    from openai import AsyncOpenAI

    timeout = httpx.Timeout(COMMANDER_TIMEOUT_SECONDS, connect=10.0)
    http_client = httpx.AsyncClient(
        verify=ssl.create_default_context(),
        timeout=timeout,
        event_hooks={"response": [_on_response]},
    )
    kwargs: dict[str, Any] = {
        "api_key": settings.openrouter_api_key or None,
        "max_retries": 1,
        "timeout": timeout,
        "http_client": http_client,
    }
    if settings.openrouter_base_url:
        kwargs["base_url"] = settings.openrouter_base_url
    return AsyncOpenAI(**kwargs), http_client


async def _on_response(response: httpx.Response) -> None:
    mark = _mark.get()
    if mark is not None and "headers_ns" not in mark:
        mark["headers_ns"] = time.perf_counter_ns()
    del response


async def _measure(
    client: Any,
    http_client: httpx.AsyncClient,
    settings: Settings,
    case: Any,
    mode: str,
    *,
    request_number: int,
) -> dict[str, Any]:
    request = commander_request(settings, case.dossier, epoch_days=EPOCH_DAYS)
    prompt = str(request["messages"][1]["content"])
    row: dict[str, Any] = {
        "request_number": request_number,
        "pair_id": case.pair_id,
        "mode": mode,
        "category": case.category,
        "scenario_id": case.scenario_id,
        "prompt_chars": len(prompt),
        "prompt_bytes": len(prompt.encode("utf-8")),
        "model": request["model"],
        "timeout": False,
        "provider_error": False,
        "parse_failure": False,
        "schema_valid": False,
        "objectives_valid": False,
        "policy_valid": False,
        "unknown_fields": False,
        "error_type": "",
        "cache_hit": False,
    }
    mark: dict[str, Any] = {}
    token = _mark.set(mark)
    started = time.perf_counter_ns()
    mark["start_ns"] = started
    try:
        text, meta = await asyncio.wait_for(
            _complete_timed(client, request, mode, mark, started),
            timeout=_OUTER_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        row["timeout"] = True
        row["provider_error"] = True
        row["error_type"] = "timeout"
        row["client_total_ms"] = _ms(started)
        _copy_timing(row, mark, started)
        return row
    except Exception as exc:
        row["provider_error"] = True
        row["error_type"] = _error_type(exc)
        row["timeout"] = row["error_type"] == "timeout"
        row["client_total_ms"] = _ms(started)
        _copy_timing(row, mark, started)
        return row
    finally:
        _mark.reset(token)
    row["client_total_ms"] = _ms(started)
    _copy_timing(row, mark, started)
    _apply_meta(row, meta)
    extra = await _generation_lookup(http_client, settings, str(row.get("generation_id") or ""))
    _apply_generation(row, extra)
    _score_plan(row, text, model=str(request["model"]))
    _output_tps(row)
    return row


async def _complete_timed(
    client: Any,
    request: dict[str, Any],
    mode: str,
    mark: dict[str, Any],
    started: int,
) -> tuple[str, dict[str, Any]]:
    if mode == "streaming":
        return await _stream(client, request, mark, started)
    response = await _create(client, request, stream=False)
    text = ""
    finish = ""
    if response.choices:
        text = response.choices[0].message.content or ""
        finish = str(response.choices[0].finish_reason or "")
    meta = _meta_from_response(response)
    meta["finish_reason"] = finish
    return text, meta


async def _stream(
    client: Any,
    request: dict[str, Any],
    mark: dict[str, Any],
    started: int,
) -> tuple[str, dict[str, Any]]:
    stream = await _create(client, request, stream=True)
    parts: list[str] = []
    meta: dict[str, Any] = {}
    finish = ""
    async for chunk in stream:
        now = time.perf_counter_ns()
        if "first_event_ns" not in mark:
            mark["first_event_ns"] = now
        choices = getattr(chunk, "choices", None) or []
        if choices:
            delta = choices[0].delta
            content = getattr(delta, "content", None) or ""
            reasoning = getattr(delta, "reasoning", None) or ""
            if reasoning and "first_reasoning_ns" not in mark:
                mark["first_reasoning_ns"] = now
            if content and "first_content_ns" not in mark:
                mark["first_content_ns"] = now
            if content:
                parts.append(content)
            if choices[0].finish_reason:
                finish = str(choices[0].finish_reason)
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            meta.update(_meta_from_usage(usage))
        chunk_id = getattr(chunk, "id", None)
        if chunk_id and "generation_id" not in meta:
            meta["generation_id"] = str(chunk_id)
        chunk_model = getattr(chunk, "model", None)
        if chunk_model:
            meta["model"] = str(chunk_model)
        provider = getattr(chunk, "provider", None)
        if provider:
            meta["provider"] = str(provider)
    mark["last_token_ns"] = time.perf_counter_ns()
    meta["finish_reason"] = finish
    return "".join(parts), meta


async def _create(client: Any, request: dict[str, Any], *, stream: bool) -> Any:
    body = dict(request)
    if stream:
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
    try:
        return await client.chat.completions.create(**body)
    except Exception as exc:
        if "response_format" not in str(exc).lower() or "response_format" not in body:
            raise
        body.pop("response_format", None)
        return await client.chat.completions.create(**body)


def _meta_from_response(response: Any) -> dict[str, Any]:
    meta = _meta_from_usage(getattr(response, "usage", None))
    if getattr(response, "id", None):
        meta["generation_id"] = str(response.id)
    if getattr(response, "model", None):
        meta["model"] = str(response.model)
    provider = getattr(response, "provider", None)
    if provider:
        meta["provider"] = str(provider)
    dumped = response.model_dump() if hasattr(response, "model_dump") else {}
    if isinstance(dumped, dict):
        if dumped.get("provider") and "provider" not in meta:
            meta["provider"] = str(dumped["provider"])
        usage = dumped.get("usage")
        if isinstance(usage, dict) and meta.get("cost") is None and isinstance(usage.get("cost"), (int, float)):
            meta["cost"] = float(usage["cost"])
    return meta


def _meta_from_usage(usage: Any) -> dict[str, Any]:
    if usage is None:
        return {}
    dumped = usage.model_dump() if hasattr(usage, "model_dump") else {}
    if not isinstance(dumped, dict):
        dumped = {}
    meta: dict[str, Any] = {}
    for source, target in (
        ("prompt_tokens", "prompt_tokens"),
        ("completion_tokens", "completion_tokens"),
        ("total_tokens", "total_tokens"),
    ):
        value = dumped.get(source)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            meta[target] = value
    if isinstance(dumped.get("cost"), (int, float)) and not isinstance(dumped.get("cost"), bool):
        meta["cost"] = float(dumped["cost"])
    prompt_details = dumped.get("prompt_tokens_details") or {}
    if isinstance(prompt_details, dict) and isinstance(prompt_details.get("cached_tokens"), (int, float)):
        meta["cached_tokens"] = prompt_details["cached_tokens"]
    completion_details = dumped.get("completion_tokens_details") or {}
    if isinstance(completion_details, dict):
        reasoning = completion_details.get("reasoning_tokens")
        if isinstance(reasoning, (int, float)) and not isinstance(reasoning, bool):
            meta["reasoning_tokens"] = reasoning
    return meta


def _apply_meta(row: dict[str, Any], meta: dict[str, Any]) -> None:
    for key in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "reasoning_tokens",
        "cached_tokens",
        "cost",
        "generation_id",
        "provider",
        "finish_reason",
    ):
        if meta.get(key) is not None:
            row[key] = meta[key]
    if meta.get("model"):
        row["model"] = meta["model"]
    cached = row.get("cached_tokens")
    row["cache_hit"] = isinstance(cached, (int, float)) and not isinstance(cached, bool) and float(cached) > 0


def _apply_generation(row: dict[str, Any], data: dict[str, Any]) -> None:
    if not data:
        return
    if not row.get("provider") and data.get("provider_name"):
        row["provider"] = str(data["provider_name"])
    if row.get("cost") is None and isinstance(data.get("total_cost"), (int, float)):
        row["cost"] = float(data["total_cost"])
    for source, target in (
        ("latency", "provider_latency"),
        ("generation_time", "provider_generation_time"),
        ("native_tokens_per_second", "provider_throughput"),
    ):
        value = data.get(source)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            row[target] = float(value)
    if row.get("prompt_tokens") is None and isinstance(data.get("tokens_prompt"), (int, float)):
        row["prompt_tokens"] = data["tokens_prompt"]
    if row.get("completion_tokens") is None and isinstance(data.get("tokens_completion"), (int, float)):
        row["completion_tokens"] = data["tokens_completion"]
    if row.get("reasoning_tokens") is None and isinstance(data.get("native_tokens_reasoning"), (int, float)):
        row["reasoning_tokens"] = data["native_tokens_reasoning"]
    cached = row.get("cached_tokens")
    row["cache_hit"] = isinstance(cached, (int, float)) and not isinstance(cached, bool) and float(cached) > 0


async def _generation_lookup(http_client: httpx.AsyncClient, settings: Settings, generation_id: str) -> dict[str, Any]:
    base = (settings.openrouter_base_url or "").rstrip("/")
    if not base or not generation_id or not settings.openrouter_api_key:
        return {}
    try:
        response = await http_client.get(
            f"{base}/generation",
            params={"id": generation_id},
            headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
            timeout=8.0,
        )
    except Exception:
        return {}
    if response.status_code != 200:
        return {}
    try:
        payload = response.json()
    except Exception:
        return {}
    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else {}


def _score_plan(row: dict[str, Any], text: str, *, model: str) -> None:
    if not text.strip():
        row["error_type"] = row.get("error_type") or "empty_output"
        row["parse_failure"] = True
        return
    try:
        plan = _parse_plan(text, model=model)
    except Exception as exc:
        row["parse_failure"] = True
        row["error_type"] = row.get("error_type") or "schema"
        row["unknown_fields"] = "extra" in str(exc).lower()
        return
    row["schema_valid"] = True
    row["objectives_valid"] = 3 <= len(plan.objectives) <= 7
    row["policy_valid"] = not validate_epoch_plan(plan)
    if not row["objectives_valid"]:
        row["schema_valid"] = False
        row["parse_failure"] = True


def _output_tps(row: dict[str, Any]) -> None:
    tokens = row.get("completion_tokens")
    generation = row.get("stream_generation_ms")
    if (
        isinstance(tokens, (int, float))
        and isinstance(generation, (int, float))
        and not isinstance(tokens, bool)
        and not isinstance(generation, bool)
        and float(generation) > 0
    ):
        row["output_tps"] = float(tokens) / (float(generation) / 1000.0)


def _copy_timing(row: dict[str, Any], mark: dict[str, Any], started: int) -> None:
    headers = mark.get("headers_ns")
    first_event = mark.get("first_event_ns")
    first_content = mark.get("first_content_ns")
    last = mark.get("last_token_ns")
    if isinstance(headers, int):
        row["headers_latency_ms"] = (headers - started) / 1_000_000.0
    if isinstance(first_event, int):
        row["first_event_ms"] = (first_event - started) / 1_000_000.0
    if isinstance(first_content, int):
        row["first_content_ms"] = (first_content - started) / 1_000_000.0
        row["ttft_ms"] = row["first_content_ms"]
    if isinstance(first_content, int) and isinstance(last, int) and last >= first_content:
        row["stream_generation_ms"] = (last - first_content) / 1_000_000.0


def _error_type(exc: BaseException) -> str:
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__.lower()
    if "timeout" in name:
        return "timeout"
    if status == 429:
        return "429"
    if isinstance(status, int) and status >= 500:
        return "5xx"
    if isinstance(status, int):
        return "http"
    return "connection"


def _ms(started_ns: int) -> float:
    return (time.perf_counter_ns() - started_ns) / 1_000_000.0


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_CSV_FIELDS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in _CSV_FIELDS})


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _round(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {key: _round(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_round(item) for item in value]
    return value
