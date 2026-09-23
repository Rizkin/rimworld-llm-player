"""Best-effort in-process events. A failed publish must never affect gameplay."""

from __future__ import annotations

import asyncio
from typing import Any

from rimplayer.logging import get_logger

log = get_logger(__name__)


class DashboardBroadcaster:
    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue[dict[str, Any]]] = []
        self.ledger: Any | None = None
        self.run_id: str | None = None
        self.timeline_id: str | None = None

    def bind(
        self,
        *,
        ledger: Any | None = None,
        run_id: str | None = None,
        timeline_id: str | None = None,
    ) -> None:
        if ledger is not None:
            self.ledger = ledger
        if run_id is not None:
            self.run_id = run_id
        if timeline_id is not None:
            self.timeline_id = timeline_id

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        if queue in self._subscribers:
            self._subscribers.remove(queue)

    async def publish(self, event: dict[str, Any]) -> None:
        try:
            stale: list[asyncio.Queue[dict[str, Any]]] = []
            for queue in self._subscribers:
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    stale.append(queue)
            for queue in stale:
                self.unsubscribe(queue)
        except Exception as exc:
            log.debug("dashboard publish failed", exc_info=True)
            from rimplayer.failures import record_exception

            record_exception(
                self.ledger,
                component="dashboard",
                category="DASHBOARD_PUBLISH",
                message=f"{type(exc).__name__}: {exc}",
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                exc=exc,
                operation="publish",
                recoverable=True,
            )


broadcaster = DashboardBroadcaster()
