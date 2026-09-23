"""Action-effect loop watchdog (ACTION_NO_EFFECT_LOOP).

Promoted from qualification/soak/watchdogs.py for production reuse.
Loop wiring = SCR (integrator applies Ledger/loop hooks).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from rimplayer.watchdogs.types import WatchdogFinding

ACTION_NO_EFFECT_LOOP = "ACTION_NO_EFFECT_LOOP"
ACTION_SPAM_REPEAT_LIMIT = 5


def action_effect_fingerprint(
    *,
    semantic: str,
    target: Any,
    desired_state: Any,
) -> str:
    blob = json.dumps(
        {"semantic": semantic, "target": target, "desired_state": desired_state},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def evaluate_action_spam(
    *,
    semantic: str,
    target: Any,
    desired_state: Any,
    had_effect: bool,
    recent_same_count: int,
    limit: int = ACTION_SPAM_REPEAT_LIMIT,
) -> WatchdogFinding | None:
    """Same semantic/target/desired with no effect → ACTION_NO_EFFECT_LOOP."""
    if had_effect:
        return None
    if recent_same_count < limit:
        return None
    fp = action_effect_fingerprint(
        semantic=semantic, target=target, desired_state=desired_state
    )
    return WatchdogFinding(
        code=ACTION_NO_EFFECT_LOOP,
        severity="escalate",
        message="repeated action with no verified effect",
        details={
            "fingerprint": fp,
            "semantic": semantic,
            "target": target,
            "desired_state": desired_state,
            "recent_same_count": recent_same_count,
            "limit": limit,
        },
    )


@dataclass
class ActionSpamTracker:
    """In-memory counter for identical no-effect actions."""

    counts: dict[str, int] = field(default_factory=dict)

    def note(
        self,
        *,
        semantic: str,
        target: Any,
        desired_state: Any,
        had_effect: bool,
    ) -> WatchdogFinding | None:
        fp = action_effect_fingerprint(
            semantic=semantic, target=target, desired_state=desired_state
        )
        if had_effect:
            self.counts.pop(fp, None)
            return None
        self.counts[fp] = self.counts.get(fp, 0) + 1
        return evaluate_action_spam(
            semantic=semantic,
            target=target,
            desired_state=desired_state,
            had_effect=False,
            recent_same_count=self.counts[fp],
        )
