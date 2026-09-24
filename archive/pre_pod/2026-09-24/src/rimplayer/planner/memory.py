from __future__ import annotations

from typing import Any

from rimplayer.ledger import Ledger
from rimplayer.planner.state import SemanticProposal


class StrategicMemory:
    def __init__(self, ledger: Ledger, run_id: str | None, timeline_id: str | None) -> None:
        self.ledger = ledger
        self.run_id = run_id
        self.timeline_id = timeline_id

    def remember_objectives(self, payload: dict[str, Any]) -> None:
        self.ledger.store_memory(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            kind="objectives",
            payload=payload,
        )

    def remember_decision(self, proposal: SemanticProposal, result: str) -> None:
        self.ledger.store_memory(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            kind="decision",
            payload={
                "proposal": proposal.tool,
                "rationale": proposal.rationale,
                "result": result,
            },
        )

    def suppress(self, reason: str, detail: dict[str, Any]) -> None:
        self.ledger.store_memory(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            kind="failure_suppression",
            payload={"reason": reason, **detail},
        )
