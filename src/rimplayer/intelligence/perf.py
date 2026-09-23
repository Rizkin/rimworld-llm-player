"""Intelligence runtime performance counters (P50-01 Track F)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DomainLatency:
    domain: str
    samples_ms: list[float] = field(default_factory=list)

    def record(self, ms: float) -> None:
        self.samples_ms.append(float(ms))

    @property
    def count(self) -> int:
        return len(self.samples_ms)

    @property
    def total_ms(self) -> float:
        return sum(self.samples_ms)

    @property
    def avg_ms(self) -> float:
        return self.total_ms / self.count if self.count else 0.0


@dataclass
class IntelligencePerfCounters:
    """Latency by domain, cache hit/miss, rows written."""

    domain_latency: dict[str, DomainLatency] = field(default_factory=dict)
    cache_hits: int = 0
    cache_misses: int = 0
    rows_written: int = 0
    refresh_cycles: int = 0
    last_refresh_ms: float = 0.0

    def record_domain(self, domain: str, ms: float) -> None:
        bucket = self.domain_latency.get(domain)
        if bucket is None:
            bucket = DomainLatency(domain=domain)
            self.domain_latency[domain] = bucket
        bucket.record(ms)

    def record_cache(self, *, hit: bool) -> None:
        if hit:
            self.cache_hits += 1
        else:
            self.cache_misses += 1

    def record_rows(self, n: int) -> None:
        self.rows_written += max(0, int(n))

    def snapshot(self) -> dict[str, Any]:
        return {
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "rows_written": self.rows_written,
            "refresh_cycles": self.refresh_cycles,
            "last_refresh_ms": self.last_refresh_ms,
            "domains": {
                name: {
                    "count": lat.count,
                    "total_ms": round(lat.total_ms, 3),
                    "avg_ms": round(lat.avg_ms, 3),
                }
                for name, lat in sorted(self.domain_latency.items())
            },
        }


class timed_domain:
    """Context manager that records wall latency for a domain."""

    def __init__(self, counters: IntelligencePerfCounters, domain: str) -> None:
        self._counters = counters
        self._domain = domain
        self._start = 0.0

    def __enter__(self) -> timed_domain:
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc: object) -> None:
        ms = (time.perf_counter() - self._start) * 1000.0
        self._counters.record_domain(self._domain, ms)
