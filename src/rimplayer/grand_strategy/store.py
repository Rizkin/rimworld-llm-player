"""Grand cycle rows. Old doctrine is kept. Tick windows decide what governs."""

from __future__ import annotations

import json
from typing import Any, Protocol

from rimplayer.grand_strategy.models import GrandModel


class StoredCycle(GrandModel):
    grand_strategy_id: str
    run_id: str
    timeline_id: str
    start_tick: int
    planned_end_tick: int
    doctrine_json: str
    status: str
    personality: str = ""
    model: str = ""
    provider: str = ""
    dossier_hash: str = ""
    strategic_thesis: str = ""


class GrandStore(Protocol):
    def save_cycle(self, cycle: StoredCycle) -> None: ...

    def save_objectives(self, grand_strategy_id: str, run_id: str, timeline_id: str, payload_json: str) -> None: ...

    def save_review(
        self,
        *,
        review_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str,
        record_json: str,
    ) -> None: ...

    def save_request(
        self,
        *,
        request_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str,
        reason: str,
        evidence: str,
        created_tick: int,
    ) -> None: ...

    def governing(self, timeline_id: str, tick: int) -> StoredCycle | None: ...

    def cycles_for_timeline(self, timeline_id: str) -> list[StoredCycle]: ...


def governing_cycle(cycles: list[StoredCycle], timeline_id: str, tick: int) -> StoredCycle | None:
    """A future cycle must not govern a restored earlier tick. Rows are never deleted."""
    window = [
        cycle
        for cycle in cycles
        if cycle.timeline_id == timeline_id
        and cycle.start_tick <= tick < cycle.planned_end_tick
        and cycle.status != "INVALIDATED"
    ]
    if not window:
        return None
    preferred = [cycle for cycle in window if cycle.status in {"ACTIVE", "DEGRADED", "AT_RISK"}]
    pool = preferred or window
    return max(pool, key=lambda cycle: cycle.start_tick)


class MemoryGrandStore:
    """In-memory stand-in for tests. It never drops a saved cycle."""

    def __init__(self) -> None:
        self.cycles: list[StoredCycle] = []
        self.reviews: list[dict[str, str | None]] = []
        self.requests: list[dict[str, str | int | None]] = []
        self.objectives: list[str] = []

    def save_cycle(self, cycle: StoredCycle) -> None:
        self.cycles = [item for item in self.cycles if item.grand_strategy_id != cycle.grand_strategy_id]
        self.cycles.append(cycle)

    def save_objectives(self, grand_strategy_id: str, run_id: str, timeline_id: str, payload_json: str) -> None:
        del grand_strategy_id, run_id, timeline_id
        self.objectives.append(payload_json)

    def save_review(
        self,
        *,
        review_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str,
        record_json: str,
    ) -> None:
        self.reviews.append(
            {
                "review_id": review_id,
                "grand_strategy_id": grand_strategy_id,
                "run_id": run_id,
                "timeline_id": timeline_id,
                "record_json": record_json,
            }
        )

    def save_request(
        self,
        *,
        request_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str,
        reason: str,
        evidence: str,
        created_tick: int,
    ) -> None:
        self.requests.append(
            {
                "request_id": request_id,
                "grand_strategy_id": grand_strategy_id,
                "run_id": run_id,
                "timeline_id": timeline_id,
                "reason": reason,
                "evidence": evidence,
                "created_tick": created_tick,
            }
        )

    def governing(self, timeline_id: str, tick: int) -> StoredCycle | None:
        return governing_cycle(self.cycles, timeline_id, tick)

    def cycles_for_timeline(self, timeline_id: str) -> list[StoredCycle]:
        return [cycle for cycle in self.cycles if cycle.timeline_id == timeline_id]


class LedgerGrandStore:
    """SQLite adapter. Rows are updated in place and never deleted."""

    def __init__(self, ledger: Any) -> None:
        self._ledger = ledger

    def save_cycle(self, cycle: StoredCycle) -> None:
        doctrine = json.loads(cycle.doctrine_json)
        risks = doctrine.get("strategic_risks", [])
        phases = doctrine.get("phase_guidance", [])
        summary = doctrine.get("analysis_summary", "")
        self._ledger.save_grand_cycle(
            grand_strategy_id=cycle.grand_strategy_id,
            run_id=cycle.run_id,
            timeline_id=cycle.timeline_id,
            start_tick=cycle.start_tick,
            planned_end_tick=cycle.planned_end_tick,
            personality=cycle.personality,
            model=cycle.model,
            provider=cycle.provider,
            dossier_hash=cycle.dossier_hash,
            strategic_thesis=cycle.strategic_thesis,
            doctrine_json=cycle.doctrine_json,
            risk_register_json=json.dumps(risks),
            phase_guidance_json=json.dumps(phases),
            analysis_summary=json.dumps(summary),
            status=cycle.status,
        )

    def save_objectives(self, grand_strategy_id: str, run_id: str, timeline_id: str, payload_json: str) -> None:
        doctrine = json.loads(payload_json)
        goals = doctrine.get("primary_goals", [])
        if not isinstance(goals, list):
            return
        for goal in goals:
            if not isinstance(goal, dict):
                continue
            self._ledger.save_grand_objective(
                objective_id=str(goal.get("objective_id") or "objective"),
                grand_strategy_id=grand_strategy_id,
                run_id=run_id,
                timeline_id=timeline_id,
                outcome="ACTIVE",
                payload_json=json.dumps(goal),
            )

    def save_review(
        self,
        *,
        review_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str,
        record_json: str,
    ) -> None:
        self._ledger.save_grand_review(
            review_id=review_id,
            grand_strategy_id=grand_strategy_id,
            run_id=run_id,
            timeline_id=timeline_id,
            record_json=record_json,
        )

    def save_request(
        self,
        *,
        request_id: str,
        grand_strategy_id: str | None,
        run_id: str,
        timeline_id: str,
        reason: str,
        evidence: str,
        created_tick: int,
    ) -> None:
        self._ledger.save_grand_request(
            request_id=request_id,
            grand_strategy_id=grand_strategy_id,
            run_id=run_id,
            timeline_id=timeline_id,
            reason=reason,
            evidence=evidence,
            created_tick=created_tick,
        )

    def governing(self, timeline_id: str, tick: int) -> StoredCycle | None:
        return governing_cycle(self.cycles_for_timeline(timeline_id), timeline_id, tick)

    def cycles_for_timeline(self, timeline_id: str) -> list[StoredCycle]:
        rows = self._ledger.list_grand_cycles(timeline_id)
        cycles: list[StoredCycle] = []
        for row in rows:
            cycles.append(
                StoredCycle(
                    grand_strategy_id=str(row["grand_strategy_id"]),
                    run_id=str(row["run_id"]),
                    timeline_id=str(row["timeline_id"] or ""),
                    start_tick=int(row["start_tick"]),
                    planned_end_tick=int(row["planned_end_tick"]),
                    doctrine_json=str(row["doctrine_json"]),
                    status=str(row["status"]),
                    personality=str(row["personality"] or ""),
                    model=str(row["model"] or ""),
                    provider=str(row["provider"] or ""),
                    dossier_hash=str(row["dossier_hash"] or ""),
                    strategic_thesis=str(row["strategic_thesis"] or ""),
                )
            )
        return cycles
