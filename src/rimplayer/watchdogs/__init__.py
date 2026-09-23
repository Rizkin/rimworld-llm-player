"""Production watchdog libraries (promoted from soak harness evaluators).

Loop wiring is integrator-owned — see SCRs under artifacts/pre50/scr/.
"""

from __future__ import annotations

from rimplayer.watchdogs.action_effect import (
    ACTION_NO_EFFECT_LOOP,
    ACTION_SPAM_REPEAT_LIMIT,
    ActionSpamTracker,
    action_effect_fingerprint,
    evaluate_action_spam,
)
from rimplayer.watchdogs.pending_horizon import (
    PENDING_ACTIONS_PAST_HORIZON,
    PENDING_VERIFICATION_HORIZON_TICKS,
    evaluate_pending_horizon,
)
from rimplayer.watchdogs.types import WatchdogFinding

__all__ = [
    "ACTION_NO_EFFECT_LOOP",
    "ACTION_SPAM_REPEAT_LIMIT",
    "ActionSpamTracker",
    "PENDING_ACTIONS_PAST_HORIZON",
    "PENDING_VERIFICATION_HORIZON_TICKS",
    "WatchdogFinding",
    "action_effect_fingerprint",
    "evaluate_action_spam",
    "evaluate_pending_horizon",
]
