"""Executor wiring + read-only helpers for the outcome-fixes live probes (LP-01 / LP-03).

Adapted from artifacts/dialog_thaw_probe/20260928_164121/scripts/probe_lib.py. Difference: the
ActionExecutor is wired with the production fresh-readback hook (Observer.refresh_readback), exactly
as cli._runtime does after SS-FIX-02, so the ledger outcome_class is the product's own label.
All mutations go through rimplayer.executor.ActionExecutor (authorize -> allowlist -> ledger).
Harness reads are plain GETs on routes already probed in Phase 1C. No window focus / input.
"""

from __future__ import annotations

import dataclasses
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

os.environ["RIMPLAYER_DB"] = str(C.LEDGER_DB)
C.LEDGER_DB.parent.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(C.REPO / "src"))

from rimplayer.arbiter import IntentArbiter  # noqa: E402
from rimplayer.config import get_settings  # noqa: E402
from rimplayer.executor import ActionExecutor  # noqa: E402
from rimplayer.intents import ActionIntent, intent  # noqa: E402
from rimplayer.ledger import Ledger  # noqa: E402
from rimplayer.models import ActionClass, Priority  # noqa: E402
from rimplayer.observer import Observer  # noqa: E402
from rimplayer.state import ColonyState  # noqa: E402
from rimplayer.transport import Transport  # noqa: E402
from rimplayer.verification import Verifier  # noqa: E402
from rimplayer.world_cache import WorldCache  # noqa: E402

PROBE_LOG = C.STAMP / "live" / "PROBE_LOG.jsonl"
READBACKS = C.STAMP / "live" / "READBACKS"


def log(event: str, **fields: Any) -> None:
    C.append_jsonl(PROBE_LOG, {"utc": C.utc(), "event": event, **fields})


def outcome_dict(outcome: Any) -> Any:
    if outcome is None:
        return None
    if hasattr(outcome, "value"):
        return outcome.value
    if hasattr(outcome, "model_dump"):
        return outcome.model_dump(mode="json")
    if dataclasses.is_dataclass(outcome):
        return dataclasses.asdict(outcome)  # type: ignore[arg-type]
    return str(outcome)


class Session:
    def __init__(self, run_id: str) -> None:
        self.settings = get_settings()
        assert self.settings.db_path() == C.LEDGER_DB.resolve(), self.settings.db_path()
        self.transport = Transport(self.settings.rimapi_url)
        self.ledger = Ledger(self.settings.db_path(), self.settings)
        self.observer = Observer(self.transport, WorldCache(self.transport), self.settings)

        async def readback(item: ActionIntent) -> ColonyState | None:
            return await self.observer.refresh_readback(item.semantic)

        self.executor = ActionExecutor(self.transport, self.ledger, IntentArbiter(), Verifier(), self._observe,
                                       readback=readback)
        self.executor.context.run_id = run_id
        self.run_id = run_id
        self.mutations = 0

    async def _observe(self, *, lifecycle: bool = False) -> ColonyState:
        await self.observer.poll_fast(lifecycle=True)
        return self.observer.state

    async def close(self) -> None:
        try:
            await self.transport.aclose()
        finally:
            self.ledger.close()

    async def get(self, route: str, query: dict[str, Any] | None = None) -> dict[str, Any]:
        t0 = time.monotonic()
        res = await self.transport.request("GET", route, query=query or None, timeout=10.0, max_read_retries=0,
                                           lifecycle=True, quiet_network=True)
        data = res.envelope.data if (res.ok and res.envelope) else None
        return {"route": route, "query": query or {}, "ok": bool(res.ok),
                "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
                "error": None if res.ok else (res.raw_text or "")[:300], "data": data}

    async def game(self) -> dict[str, Any]:
        r = await self.get("/api/v1/game/state")
        return r["data"] if isinstance(r["data"], dict) else {}

    async def execute(self, *, source: str, kind: str, args: dict[str, Any], key: str,
                      priority: Priority = Priority.P0_LIFECYCLE,
                      action_class: ActionClass = ActionClass.IMMEDIATE,
                      target_pawn_ids: list[int] | None = None) -> dict[str, Any]:
        game = await self.game()
        tick = int(game.get("game_tick") or 0)
        it = intent(source=source, priority=priority, kind=kind, semantic=kind, args=args,
                    created_game_tick=tick, action_class=action_class, target_pawn_ids=target_pawn_ids,
                    idempotency_key=f"{self.run_id}:{key}:{time.time_ns()}")
        self.executor.last_outcome = None
        self.executor.last_category = None
        t0 = time.monotonic()
        result = await self.executor.execute(it)
        self.mutations += 1
        rec = {"intent_id": it.intent_id, "source": source, "kind": kind, "args": args, "tick": tick,
               "result": result.value, "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
               "outcome_class": outcome_dict(self.executor.last_outcome),
               "category": self.executor.last_category,
               "api_error": self.executor.last_api_error,
               "response_data": self.executor.last_response_data,
               "utc_done": C.utc()}
        log("mutation", **rec)
        return rec
