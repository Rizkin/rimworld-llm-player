from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any

import httpx

from rimplayer.logging import get_logger
from rimplayer.models import ApiEnvelope, TransportCategory, TransportResult
from rimplayer.queue_health import QueueHealthState, RimApiQueueHealth

log = get_logger(__name__)

READ_METHODS = {"GET", "HEAD"}
MAX_READ_RETRIES = 2
# No connection was established, so the server cannot have applied the request.
_UNDELIVERED_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _is_mutation(method: str) -> bool:
    return method.upper() not in READ_METHODS


def _backoff_seconds(attempt: int) -> float:
    return float(min(0.25 * (2**attempt), 2.0))


def classify_response(
    *,
    method: str,
    route: str,
    http_status: int | None,
    raw_text: str | None,
    network_error: str | None = None,
    is_mutation: bool,
    request_delivered: bool | None = None,
) -> TransportResult:
    if network_error:
        return TransportResult(
            category=TransportCategory.NETWORK_FAILURE,
            method=method,
            route=route,
            http_status=http_status,
            raw_text=raw_text,
            error_message=network_error,
            is_mutation=is_mutation,
            request_delivered=request_delivered,
        )
    if raw_text is None:
        return TransportResult(
            category=TransportCategory.UNKNOWN_RESULT,
            method=method,
            route=route,
            http_status=http_status,
            is_mutation=is_mutation,
        )
    try:
        parsed = json.loads(raw_text) if raw_text else None
    except json.JSONDecodeError:
        return TransportResult(
            category=TransportCategory.UNPARSEABLE_RESPONSE,
            method=method,
            route=route,
            http_status=http_status,
            raw_text=raw_text[:4000],
            error_message="response was not JSON",
            is_mutation=is_mutation,
        )
    if not isinstance(parsed, dict):
        return TransportResult(
            category=TransportCategory.UNPARSEABLE_RESPONSE,
            method=method,
            route=route,
            http_status=http_status,
            raw_text=raw_text[:4000],
            error_message="JSON root was not an object",
            is_mutation=is_mutation,
        )
    envelope = ApiEnvelope.model_validate(parsed)
    warnings = envelope.warnings or []
    if envelope.success is True and warnings:
        return TransportResult(
            category=TransportCategory.PARTIAL_ACCEPTANCE,
            method=method,
            route=route,
            http_status=http_status,
            envelope=envelope,
            raw_text=raw_text[:4000],
            is_mutation=is_mutation,
        )
    if envelope.success is True:
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method,
            route=route,
            http_status=http_status,
            envelope=envelope,
            raw_text=raw_text[:4000],
            is_mutation=is_mutation,
        )
    if envelope.success is False:
        return TransportResult(
            category=TransportCategory.API_FAILURE,
            method=method,
            route=route,
            http_status=http_status,
            envelope=envelope,
            raw_text=raw_text[:4000],
            error_message=_format_errors(envelope.errors),
            is_mutation=is_mutation,
        )
    return TransportResult(
        category=TransportCategory.UNKNOWN_RESULT,
        method=method,
        route=route,
        http_status=http_status,
        envelope=envelope,
        raw_text=raw_text[:4000],
        is_mutation=is_mutation,
    )


def _format_errors(errors: list[Any]) -> str:
    if not errors:
        return "success=false"
    return "; ".join(str(item) for item in errors)


class Transport:
    """Low-level RIMAPI HTTP client. No gameplay policy lives here."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 15.0,
        client: httpx.AsyncClient | None = None,
        queue_health: RimApiQueueHealth | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={"Accept": "application/json", "Connection": "close"},
            http2=False,
        )
        self._read_sem = asyncio.Semaphore(4)
        self.queue_health = queue_health or RimApiQueueHealth()
        self.lifecycle_exclusive = False
        self.block_mutations = False
        self.route_counts: dict[str, int] = {}
        self.mutation_requests = 0
        self.parser_errors = 0
        self.max_concurrent_reads = 0
        self._in_flight_reads = 0

    def reset_request_stats(self) -> None:
        self.route_counts = {}
        self.mutation_requests = 0
        self.parser_errors = 0
        self.max_concurrent_reads = 0
        self._in_flight_reads = 0

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def request(
        self,
        method: str,
        route: str,
        *,
        query: Mapping[str, Any] | None = None,
        json_body: Any | None = None,
        timeout: float | None = None,
        allow_get_body: bool = False,
        max_read_retries: int | None = None,
        health_probe: bool = False,
        recovery_probe: bool = False,
        lifecycle: bool = False,
        quiet_network: bool = False,
    ) -> TransportResult:
        method_u = method.upper()
        mutation = _is_mutation(method_u)
        if not route.startswith("/"):
            route = "/" + route
        self.route_counts[route] = self.route_counts.get(route, 0) + 1
        if mutation:
            self.mutation_requests += 1
            if self.block_mutations:
                return TransportResult(
                    category=TransportCategory.API_FAILURE,
                    method=method_u,
                    route=route,
                    error_message="mutations blocked",
                    is_mutation=True,
                    request_delivered=False,
                )
        if self.lifecycle_exclusive and not lifecycle:
            return TransportResult(
                category=TransportCategory.NETWORK_FAILURE,
                method=method_u,
                route=route,
                error_message="lifecycle exclusive mode",
                is_mutation=mutation,
                request_delivered=False,
            )
        if not lifecycle:
            self.queue_health.remember_request(method_u, route, is_mutation=mutation)
            if not self.queue_health.allows_traffic(
                health_probe=health_probe, recovery_probe=recovery_probe
            ):
                return self.queue_health.blocked_result(method_u, route, is_mutation=mutation)
            if health_probe:
                self.queue_health.mark_health_probe_sent()
            else:
                self.queue_health.consume_recovery_token()
        if mutation:
            result = await self._once(
                method_u,
                route,
                query=query,
                json_body=json_body if json_body is not None else {},
                timeout=timeout,
                allow_get_body=allow_get_body,
                is_mutation=True,
                quiet_network=quiet_network,
            )
            if not lifecycle or result.ok:
                self.queue_health.observe(result)
            if result.category == TransportCategory.UNPARSEABLE_RESPONSE:
                self.parser_errors += 1
            return result
        retry_limit = MAX_READ_RETRIES if max_read_retries is None else max_read_retries
        last: TransportResult | None = None
        async with self._read_sem:
            self._in_flight_reads += 1
            if self._in_flight_reads > self.max_concurrent_reads:
                self.max_concurrent_reads = self._in_flight_reads
            try:
                for attempt in range(retry_limit + 1):
                    last = await self._once(
                        method_u,
                        route,
                        query=query,
                        json_body=json_body,
                        timeout=timeout,
                        allow_get_body=allow_get_body,
                        is_mutation=False,
                        quiet_network=quiet_network,
                    )
                    if last.category == TransportCategory.UNPARSEABLE_RESPONSE:
                        self.parser_errors += 1
                    if not lifecycle or last.ok:
                        self.queue_health.observe(last)
                    if last.category not in {
                        TransportCategory.NETWORK_FAILURE,
                        TransportCategory.UNPARSEABLE_RESPONSE,
                    }:
                        if attempt:
                            last.retried = True
                        return last
                    if not lifecycle and self.queue_health.state == QueueHealthState.SUSPECTED_WEDGED:
                        last.retried = attempt > 0
                        return last
                    if attempt >= retry_limit:
                        last.retried = attempt > 0
                        return last
                    await asyncio.sleep(_backoff_seconds(attempt))
            finally:
                self._in_flight_reads -= 1
        assert last is not None
        return last

    async def _once(
        self,
        method: str,
        route: str,
        *,
        query: Mapping[str, Any] | None,
        json_body: Any | None,
        timeout: float | None,
        allow_get_body: bool,
        is_mutation: bool,
        quiet_network: bool = False,
    ) -> TransportResult:
        if not route.startswith("/"):
            route = "/" + route
        kwargs: dict[str, Any] = {
            "params": dict(query) if query else None,
            "timeout": timeout,
        }
        if json_body is not None:
            if method == "GET" and not allow_get_body:
                raise ValueError("GET-with-body requires allow_get_body=True")
            kwargs["json"] = json_body
        elif is_mutation:
            kwargs["json"] = {}
        try:
            response = await self._client.request(method, route, **kwargs)
        except httpx.HTTPError as exc:
            if quiet_network:
                log.info("waiting for RIMAPI (%s %s): %s", method, route, exc)
            else:
                log.warning("network failure %s %s: %s", method, route, exc)
            return classify_response(
                method=method,
                route=route,
                http_status=None,
                raw_text=None,
                network_error=str(exc),
                is_mutation=is_mutation,
                request_delivered=False if isinstance(exc, _UNDELIVERED_ERRORS) else None,
            )
        return classify_response(
            method=method,
            route=route,
            http_status=response.status_code,
            raw_text=response.text,
            is_mutation=is_mutation,
        )
