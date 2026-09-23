"""Explicit shared Grand/Strategist review transaction state."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class StrategicReviewPhase(StrEnum):
    PAUSING = "PAUSING"
    GRAND_REVIEW = "GRAND_REVIEW"
    GRAND_PERSIST = "GRAND_PERSIST"
    STRATEGIST_REVIEW = "STRATEGIST_REVIEW"
    STRATEGIST_PERSIST = "STRATEGIST_PERSIST"
    NEEDLE_REBRIEF = "NEEDLE_REBRIEF"
    RESUMING = "RESUMING"
    COMPLETE = "COMPLETE"


class StrategicReviewTransaction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    boundary_tick: int = Field(ge=0)
    phase: StrategicReviewPhase = StrategicReviewPhase.PAUSING
    history: list[StrategicReviewPhase] = Field(
        default_factory=lambda: [StrategicReviewPhase.PAUSING]
    )

    def transition(self, phase: StrategicReviewPhase) -> None:
        self.phase = phase
        self.history.append(phase)
