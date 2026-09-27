"""Process-local council status for the read-only dashboard endpoint."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class CouncilStoreReader(Protocol):
    """Minimal read surface for dashboard historical reconstruction.

    Implemented by MemoryCouncilStore and (Lane A) LedgerCouncilStore.
    """

    def get_cycle(self, run_id: str, cycle_id: str) -> Any: ...

    def latest_cycle(self, run_id: str | None = None) -> Any: ...


_STATUS: dict[str, Any] = {
    "enabled_setting": False,
    "status_label": "INACTIVE",
    "coverage": [],
    "top_risk": None,
    "top_candidate": None,
    "arbiter": {"conflicts": None, "tiers": None},
    "directive_id": None,
    "amendment_id": None,
}

_STORE: CouncilStoreReader | None = None


def publish_council_status(block: dict[str, Any]) -> None:
    global _STATUS
    _STATUS = dict(block)


def read_council_status() -> dict[str, Any]:
    return dict(_STATUS)


def register_council_store(store: CouncilStoreReader | None) -> None:
    """Allow GET /api/dashboard/council?run_id=&cycle_id= to read historical rows as stored.

    Prefer durable Ledger rows via dashboard routes; this process-local store is a
    co-resident fallback for in-process tests and same-process controller+dashboard.
    """
    global _STORE
    _STORE = store


def council_store() -> CouncilStoreReader | None:
    return _STORE
