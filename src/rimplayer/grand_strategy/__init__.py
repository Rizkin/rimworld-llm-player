"""Grand Strategist doctrine. This package does not call RIMAPI or emit ActionIntents."""

from rimplayer.grand_strategy.cadence import (
    COUNCIL_DAYS,
    COUNCIL_INTERVAL_TICKS,
    DEFAULT_COMMANDER_EPOCH_DAYS,
    DEFAULT_GRAND_STRATEGY_DAYS,
    GRAND_STRATEGY_TICKS,
    NEEDLE_INTERVAL_HOURS,
    NEEDLE_INTERVAL_TICKS,
    STRATEGIC_EPOCH_DAYS,
    STRATEGIC_EPOCH_TICKS,
    TICKS_PER_DAY,
    TICKS_PER_HOUR,
    council_interval_ticks,
    grand_strategy_ticks,
    needle_interval_ticks,
    phase_count,
    strategic_epoch_ticks,
)
from rimplayer.grand_strategy.pause import PauseOwner

__all__ = [
    "COUNCIL_DAYS",
    "COUNCIL_INTERVAL_TICKS",
    "DEFAULT_COMMANDER_EPOCH_DAYS",
    "DEFAULT_GRAND_STRATEGY_DAYS",
    "GRAND_STRATEGY_TICKS",
    "NEEDLE_INTERVAL_HOURS",
    "NEEDLE_INTERVAL_TICKS",
    "PauseOwner",
    "STRATEGIC_EPOCH_DAYS",
    "STRATEGIC_EPOCH_TICKS",
    "TICKS_PER_DAY",
    "TICKS_PER_HOUR",
    "council_interval_ticks",
    "grand_strategy_ticks",
    "needle_interval_ticks",
    "phase_count",
    "strategic_epoch_ticks",
]
