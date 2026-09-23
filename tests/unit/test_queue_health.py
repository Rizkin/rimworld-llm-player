from __future__ import annotations

from rimplayer.models import TransportCategory, TransportResult
from rimplayer.queue_health import QueueHealthState, RimApiQueueHealth, is_timeout_result


def _timeout() -> TransportResult:
    return TransportResult(
        category=TransportCategory.NETWORK_FAILURE,
        method="GET",
        route="/api/v1/version",
        error_message="timed out",
        is_mutation=False,
    )


def _ok() -> TransportResult:
    return TransportResult(
        category=TransportCategory.TRANSPORT_SUCCESS,
        method="GET",
        route="/api/v1/version",
        http_status=200,
        is_mutation=False,
    )


def test_timeout_escalation_and_backoff() -> None:
    health = RimApiQueueHealth(backoff_seconds=8.0)
    assert health.observe(_timeout(), now=1.0) == QueueHealthState.SLOW
    assert health.allows_traffic(now=1.0)
    assert health.observe(_timeout(), now=2.0) == QueueHealthState.SUSPECTED_WEDGED
    assert not health.allows_traffic(health_probe=False, now=2.0)
    assert not health.allows_traffic(health_probe=True, now=2.0)
    assert health.allows_traffic(health_probe=True, now=10.0)


def test_success_clears_wedge() -> None:
    health = RimApiQueueHealth(backoff_seconds=8.0)
    health.observe(_timeout(), now=1.0)
    health.observe(_timeout(), now=2.0)
    assert health.observe(_ok(), now=12.0) == QueueHealthState.HEALTHY
    assert health.allows_traffic(now=12.0)


def test_does_not_spam_health_probes() -> None:
    health = RimApiQueueHealth(backoff_seconds=8.0)
    health.observe(_timeout(), now=1.0)
    health.observe(_timeout(), now=2.0)
    assert health.allows_traffic(health_probe=True, now=10.0)
    health.mark_health_probe_sent(now=10.0)
    assert not health.allows_traffic(health_probe=True, now=11.0)
    assert health.allows_traffic(health_probe=True, now=18.1)


def test_is_timeout_result() -> None:
    assert is_timeout_result(_timeout())
    refused = TransportResult(
        category=TransportCategory.NETWORK_FAILURE,
        method="GET",
        route="/x",
        error_message="All connection attempts failed",
        is_mutation=False,
    )
    assert not is_timeout_result(refused)
