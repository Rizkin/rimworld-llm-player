"""Pending-horizon reconcile watchdog (PENDING_ACTIONS_PAST_HORIZON).

Promoted from qualification/soak/watchdogs.py for production reuse.
Integrator must call Ledger.complete_pending when overdue rows are found (SCR).
"""

from __future__ import annotations

from typing import Any

from rimplayer.watchdogs.types import WatchdogFinding

PENDING_ACTIONS_PAST_HORIZON = "PENDING_ACTIONS_PAST_HORIZON"
PENDING_VERIFICATION_HORIZON_TICKS = 15_000


def evaluate_pending_horizon(
    *,
    pending_actions: list[dict[str, Any]],
    current_tick: int,
    horizon_ticks: int = PENDING_VERIFICATION_HORIZON_TICKS,
) -> WatchdogFinding | None:
    """Pending past verification horizon must be reconciled (no endless pending)."""
    overdue: list[dict[str, Any]] = []
    for item in pending_actions:
        created = int(item.get("created_game_tick") or item.get("tick") or 0)
        age = int(current_tick) - created
        if age > horizon_ticks:
            overdue.append(
                {
                    "id": item.get("id")
                    or item.get("action_id")
                    or item.get("intent_id"),
                    "semantic": item.get("semantic") or item.get("kind"),
                    "age_ticks": age,
                }
            )
    if not overdue:
        return None
    return WatchdogFinding(
        code=PENDING_ACTIONS_PAST_HORIZON,
        severity="escalate",
        message=f"{len(overdue)} pending action(s) past verification horizon",
        details={"overdue": overdue[:20], "horizon_ticks": horizon_ticks},
    )
