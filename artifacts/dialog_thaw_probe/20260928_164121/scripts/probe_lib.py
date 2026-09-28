"""Executor wiring + read-only snapshot helpers for the dialog-thaw / write probes.

All mutations go through rimplayer.executor.ActionExecutor (authorize -> allowlist -> ledger).
Reads are plain GETs on routes already probed in Phase 1C. No window focus / input.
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
from rimplayer.intents import intent  # noqa: E402
from rimplayer.ledger import Ledger  # noqa: E402
from rimplayer.models import ActionClass, Priority  # noqa: E402
from rimplayer.observer import Observer  # noqa: E402
from rimplayer.state import ColonyState  # noqa: E402
from rimplayer.transport import Transport  # noqa: E402
from rimplayer.verification import Verifier  # noqa: E402
from rimplayer.world_cache import WorldCache  # noqa: E402

PROBE_LOG = C.STAMP / "PROBE_LOG.jsonl"
READBACKS = C.STAMP / "READBACKS"
FACTION_DIALOG = "Dialog_NodeTreeWithFactionInfo"

SNAPSHOT_ROUTES: list[tuple[str, dict[str, Any]]] = [
    ("/api/v1/ui/windows", {}),
    ("/api/v1/game/state", {}),
    ("/api/v1/datetime", {}),
    ("/api/v1/factions", {}),
    ("/api/v1/faction/relations", {"id": 0}),
    ("/api/v1/colonists", {}),
    ("/api/v1/quests", {"map_id": 0}),
    ("/api/v1/incidents", {"map_id": 0}),
    ("/api/v1/ui/alerts", {}),
]


def log(event: str, **fields: Any) -> None:
    C.append_jsonl(PROBE_LOG, {"utc": C.utc(), "event": event, **fields})


def outcome_dict(outcome: Any) -> Any:
    if outcome is None:
        return None
    if hasattr(outcome, "model_dump"):
        return outcome.model_dump(mode="json")
    if dataclasses.is_dataclass(outcome):
        return dataclasses.asdict(outcome)
    return str(outcome)


class Session:
    def __init__(self, run_id: str) -> None:
        self.settings = get_settings()
        assert self.settings.db_path() == C.LEDGER_DB.resolve(), self.settings.db_path()
        self.transport = Transport(self.settings.rimapi_url)
        self.ledger = Ledger(self.settings.db_path(), self.settings)
        self.observer = Observer(self.transport, WorldCache(self.transport), self.settings)
        self.executor = ActionExecutor(self.transport, self.ledger, IntentArbiter(), Verifier(), self._observe)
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

    async def windows(self) -> list[dict[str, Any]] | None:
        r = await self.get("/api/v1/ui/windows")
        return r["data"] if isinstance(r["data"], list) else None

    async def snapshot(self, label: str, extra: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, Any]:
        reads = {}
        for route, query in [*SNAPSHOT_ROUTES, *(extra or [])]:
            key = route + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else "")
            reads[key] = await self.get(route, query)
        snap = {"label": label, "utc": C.utc(), "monotonic": time.monotonic(), "reads": reads}
        C.write_json(READBACKS / f"{label}.json", snap)
        log("snapshot", label=label, summary=summarize(snap))
        return snap

    async def execute(self, *, source: str, kind: str, args: dict[str, Any], key: str,
                      priority: Priority = Priority.P0_LIFECYCLE,
                      action_class: ActionClass = ActionClass.IMMEDIATE,
                      target_pawn_ids: list[int] | None = None) -> dict[str, Any]:
        game = await self.game()
        tick = int(game.get("game_tick") or 0)
        it = intent(source=source, priority=priority, kind=kind, semantic=kind, args=args,
                    created_game_tick=tick, action_class=action_class, target_pawn_ids=target_pawn_ids,
                    idempotency_key=f"{self.run_id}:{key}:{time.time_ns()}")
        self.executor.last_outcome = None  # type: ignore[attr-defined]
        t0 = time.monotonic()
        result = await self.executor.execute(it)
        self.mutations += 1
        rec = {"intent_id": it.intent_id, "source": source, "kind": kind, "args": args, "tick": tick,
               "result": result.value, "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
               "outcome": outcome_dict(getattr(self.executor, "last_outcome", None)),
               "api_error": self.executor.last_api_error,
               "response_data": self.executor.last_response_data,
               "utc_done": C.utc(), "monotonic_done": time.monotonic()}
        log("mutation", **rec)
        return rec


def _window_types(snap: dict[str, Any]) -> list[str] | None:
    data = snap["reads"].get("/api/v1/ui/windows", {}).get("data")
    if not isinstance(data, list):
        return None
    return [str(w.get("window_type")) for w in data if isinstance(w, dict)]


def summarize(snap: dict[str, Any]) -> dict[str, Any]:
    reads = snap["reads"]
    game = reads.get("/api/v1/game/state", {}).get("data") or {}
    rel = (reads.get("/api/v1/faction/relations?id=0", {}).get("data") or {}).get("relations") or {}
    quests = reads.get("/api/v1/quests?map_id=0", {}).get("data") or {}
    colonists = reads.get("/api/v1/colonists", {}).get("data")
    factions = reads.get("/api/v1/factions", {}).get("data")
    return {
        "windows": _window_types(snap),
        "force_pause_windows": [str(w.get("window_type")) for w in (reads.get("/api/v1/ui/windows", {}).get("data") or [])
                                if isinstance(w, dict) and w.get("force_pause")],
        "game_tick": game.get("game_tick"),
        "is_paused": game.get("is_paused"),
        "program_state": game.get("program_state"),
        "goodwill": {k: v.get("goodwill") for k, v in rel.items() if isinstance(v, dict)},
        "relation_kind": {k: v.get("relation_kind") for k, v in rel.items() if isinstance(v, dict)},
        "faction_count": len(factions) if isinstance(factions, list) else None,
        "colonist_ids": sorted(int(c.get("id")) for c in colonists if isinstance(c, dict) and c.get("id") is not None)
        if isinstance(colonists, list) else None,
        "active_quests": _quest_keys(quests.get("active_quests")),
        "historical_quests": _quest_keys(quests.get("historical_quests")),
        "read_failures": sorted(k for k, v in reads.items() if not v.get("ok")),
    }


def _quest_keys(rows: Any) -> list[str] | None:
    if not isinstance(rows, list):
        return None
    out = []
    for q in rows:
        if isinstance(q, dict):
            out.append(f"{q.get('id')}:{q.get('name') or q.get('label')}:{q.get('state')}")
        else:
            out.append(str(q)[:80])
    return out


def diff_summaries(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("windows", "force_pause_windows", "is_paused", "program_state", "faction_count", "colonist_ids",
                "active_quests", "historical_quests"):
        if a.get(key) != b.get(key):
            out[key] = {"before": a.get(key), "after": b.get(key)}
    gw = {k: (a["goodwill"].get(k), b["goodwill"].get(k)) for k in set(a["goodwill"]) | set(b["goodwill"])
          if a["goodwill"].get(k) != b["goodwill"].get(k)}
    if gw:
        out["goodwill"] = gw
    rk = {k: (a["relation_kind"].get(k), b["relation_kind"].get(k))
          for k in set(a["relation_kind"]) | set(b["relation_kind"])
          if a["relation_kind"].get(k) != b["relation_kind"].get(k)}
    if rk:
        out["relation_kind"] = rk
    ta, tb = a.get("game_tick"), b.get("game_tick")
    out["tick_delta"] = (tb - ta) if isinstance(ta, int) and isinstance(tb, int) else None
    return out
