from __future__ import annotations

import time
from enum import StrEnum

from rimplayer.models import TransportCategory, TransportResult

WEDGE_BACKOFF_SECONDS = 8.0
HEALTH_PROBE_COOLDOWN_SECONDS = 8.0


class QueueHealthState(StrEnum):
    HEALTHY = "HEALTHY"
    SLOW = "SLOW"
    SUSPECTED_WEDGED = "SUSPECTED_WEDGED"
    UNREACHABLE = "UNREACHABLE"


def is_timeout_result(result: TransportResult) -> bool:
    if result.category not in {
        TransportCategory.NETWORK_FAILURE,
        TransportCategory.UNKNOWN_RESULT,
    }:
        return False
    message = (result.error_message or "").lower()
    if "timeout" in message or "timed out" in message:
        return True
    return (
        result.category == TransportCategory.UNKNOWN_RESULT
        and result.http_status is None
        and not message
    )


class RimApiQueueHealth:
    """Track RIMAPI main-thread queue health. Never spam a suspected-wedged listener."""

    def __init__(self, *, backoff_seconds: float = WEDGE_BACKOFF_SECONDS) -> None:
        self.state = QueueHealthState.HEALTHY
        self.consecutive_timeouts = 0
        self.backoff_seconds = backoff_seconds
        self.backoff_until = 0.0
        self.last_health_probe_at = 0.0
        self.health_probes_since_wedge = 0
        self.recovery_attempted = False
        self._recovery_tokens = 0
        self.last_route: str | None = None
        self.last_method: str | None = None
        self.last_was_mutation = False

    def suspected_wedged(self) -> bool:
        return self.state == QueueHealthState.SUSPECTED_WEDGED

    def reset(self) -> None:
        self.state = QueueHealthState.HEALTHY
        self.consecutive_timeouts = 0
        self.backoff_until = 0.0
        self.last_health_probe_at = 0.0
        self.health_probes_since_wedge = 0
        self.recovery_attempted = False
        self._recovery_tokens = 0

    def observe(self, result: TransportResult, *, now: float | None = None) -> QueueHealthState:
        clock = time.monotonic() if now is None else now
        if result.ok:
            self.state = QueueHealthState.HEALTHY
            self.consecutive_timeouts = 0
            self.backoff_until = 0.0
            self.health_probes_since_wedge = 0
            self.recovery_attempted = False
            self._recovery_tokens = 0
            return self.state
        if is_timeout_result(result):
            self.consecutive_timeouts += 1
            if self.consecutive_timeouts >= 2:
                self.state = QueueHealthState.SUSPECTED_WEDGED
                if self.backoff_until <= clock:
                    self.backoff_until = clock + self.backoff_seconds
            else:
                self.state = QueueHealthState.SLOW
            return self.state
        if result.category == TransportCategory.NETWORK_FAILURE:
            self.state = QueueHealthState.UNREACHABLE
            self.consecutive_timeouts = 0
            return self.state
        return self.state

    def remember_request(self, method: str, route: str, *, is_mutation: bool) -> None:
        self.last_method = method
        self.last_route = route
        self.last_was_mutation = is_mutation

    def allow_next_recovery_request(self) -> None:
        self._recovery_tokens = 1

    def consume_recovery_token(self) -> bool:
        if self._recovery_tokens <= 0:
            return False
        self._recovery_tokens -= 1
        return True

    def remaining_backoff(self, *, now: float | None = None) -> float:
        clock = time.monotonic() if now is None else now
        return max(0.0, self.backoff_until - clock)

    def allows_traffic(
        self,
        *,
        health_probe: bool = False,
        recovery_probe: bool = False,
        now: float | None = None,
    ) -> bool:
        if self.state != QueueHealthState.SUSPECTED_WEDGED:
            return True
        clock = time.monotonic() if now is None else now
        if recovery_probe or self._recovery_tokens > 0:
            return clock >= self.backoff_until
        if not health_probe:
            return False
        if clock < self.backoff_until:
            return False
        if (
            self.last_health_probe_at
            and clock - self.last_health_probe_at < HEALTH_PROBE_COOLDOWN_SECONDS
        ):
            return False
        return True

    def mark_health_probe_sent(self, *, now: float | None = None) -> None:
        clock = time.monotonic() if now is None else now
        self.last_health_probe_at = clock
        if self.state == QueueHealthState.SUSPECTED_WEDGED:
            self.health_probes_since_wedge += 1

    def blocked_result(self, method: str, route: str, *, is_mutation: bool) -> TransportResult:
        return TransportResult(
            category=TransportCategory.NETWORK_FAILURE,
            method=method,
            route=route,
            error_message="RIMAPI queue suspected wedged; traffic paused",
            is_mutation=is_mutation,
            request_delivered=False,
        )
