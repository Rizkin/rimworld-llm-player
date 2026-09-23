"""Who is allowed to hold the game pause. This module does not call RIMAPI."""

from __future__ import annotations

from enum import StrEnum


class PauseOwner(StrEnum):
    NONE = "NONE"
    COMMANDER_REVIEW = "COMMANDER_REVIEW"
    GRAND_STRATEGY_REVIEW = "GRAND_STRATEGY_REVIEW"
    BLOCKING_DIALOG = "BLOCKING_DIALOG"
