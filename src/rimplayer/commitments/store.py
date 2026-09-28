from __future__ import annotations

from typing import Any, Protocol

from rimplayer.commitments.models import Commitment, CommitmentEvent


class CommitmentStore(Protocol):
    def save(self, commitment: Commitment) -> None: ...

    def load_all(self, run_id: str) -> list[Commitment]: ...

    def append_event(self, event: CommitmentEvent) -> None: ...

    def events(self, run_id: str) -> list[CommitmentEvent]: ...


class MemoryCommitmentStore:
    def __init__(self) -> None:
        self._rows: dict[str, Commitment] = {}
        self._events: list[CommitmentEvent] = []

    def save(self, commitment: Commitment) -> None:
        self._rows[commitment.commitment_id] = commitment.model_copy(deep=True)

    def load_all(self, run_id: str) -> list[Commitment]:
        rows = [row for row in self._rows.values() if row.run_id == run_id]
        return sorted(rows, key=lambda row: (row.created_tick, row.commitment_id))

    def append_event(self, event: CommitmentEvent) -> None:
        self._events.append(event.model_copy(deep=True))

    def events(self, run_id: str) -> list[CommitmentEvent]:
        return [event for event in self._events if event.run_id == run_id]


class LedgerCommitmentStore:
    """SQLite-backed store (additive ``commitments`` / ``commitment_events`` tables)."""

    def __init__(self, ledger: Any) -> None:
        self._ledger = ledger

    def save(self, commitment: Commitment) -> None:
        self._ledger.upsert_commitment(commitment.model_dump(mode="json"))

    def load_all(self, run_id: str) -> list[Commitment]:
        return [Commitment.model_validate(row) for row in self._ledger.list_commitments(run_id)]

    def append_event(self, event: CommitmentEvent) -> None:
        self._ledger.append_commitment_event(event.model_dump(mode="json"))

    def events(self, run_id: str) -> list[CommitmentEvent]:
        keys = set(CommitmentEvent.model_fields)
        return [
            CommitmentEvent.model_validate({k: v for k, v in row.items() if k in keys})
            for row in self._ledger.list_commitment_events(run_id)
        ]
