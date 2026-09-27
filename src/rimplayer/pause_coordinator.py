"""Single-owner pause leases for controller-originated pauses (RP2-019 / ADR-V2.1-002).

Pure bookkeeping: this module never calls RIMAPI. The only controller pause path
(``GameLoop._game_speed``) acquires a lease before posting speed 0 and releases it
after a verified resume. A native/unknown pause never receives an owner here.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from rimplayer.blocking_dialog.classify import blocking_dialogs


class LeaseOwner(StrEnum):
    LIFECYCLE = "LIFECYCLE"
    BLOCKING_DIALOG = "BLOCKING_DIALOG"
    QUALIFICATION = "QUALIFICATION"
    OPERATOR = "OPERATOR"
    # AI review pauses already exist in code (epoch/council/grand review); they are
    # leased instead of removed so the one-owner rule covers every controller pause.
    COMMANDER_REVIEW = "COMMANDER_REVIEW"
    GRAND_STRATEGY_REVIEW = "GRAND_STRATEGY_REVIEW"


class PauseCause(StrEnum):
    NOT_PAUSED = "NOT_PAUSED"
    CONTROLLER_LEASE = "CONTROLLER_LEASE"
    BLOCKING_DIALOG = "BLOCKING_DIALOG"
    UNOWNED_NATIVE = "UNOWNED_NATIVE"


DEFAULT_LEASE_SECONDS = 180.0

_PAUSE_LABEL_OWNERS: dict[str, LeaseOwner] = {
    "blocking-dialog": LeaseOwner.BLOCKING_DIALOG,
    "pause": LeaseOwner.COMMANDER_REVIEW,
    "council-pause": LeaseOwner.GRAND_STRATEGY_REVIEW,
    "grand-pause": LeaseOwner.GRAND_STRATEGY_REVIEW,
}
_RESUME_LABEL_OWNERS: dict[str, LeaseOwner] = {
    "dialog-resume": LeaseOwner.BLOCKING_DIALOG,
    "resume": LeaseOwner.COMMANDER_REVIEW,
    "council-resume": LeaseOwner.GRAND_STRATEGY_REVIEW,
    "grand-resume": LeaseOwner.GRAND_STRATEGY_REVIEW,
}


def owner_for_pause_label(label: str) -> LeaseOwner | None:
    return _PAUSE_LABEL_OWNERS.get(label)


def owner_for_resume_label(label: str) -> LeaseOwner | None:
    return _RESUME_LABEL_OWNERS.get(label)


@dataclass(frozen=True)
class PauseLease:
    lease_id: str
    owner: LeaseOwner
    reason: str
    acquired_tick: int
    expires_monotonic: float


class PauseCoordinator:
    """At most one active lease; owner must release explicitly; expiry is an incident."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._seq = itertools.count(1)
        self._active: PauseLease | None = None
        self.incidents: list[dict[str, Any]] = []
        self.rejections: list[dict[str, Any]] = []

    @property
    def active(self) -> PauseLease | None:
        return self._active

    @property
    def owner(self) -> str | None:
        return None if self._active is None else self._active.owner.value

    def acquire(
        self,
        owner: LeaseOwner,
        reason: str,
        *,
        tick: int,
        ttl_seconds: float = DEFAULT_LEASE_SECONDS,
    ) -> PauseLease | None:
        self.check_expiry()
        active = self._active
        if active is not None:
            if active.owner == owner:
                return active
            self.rejections.append(
                {"owner": owner.value, "held_by": active.owner.value, "reason": reason, "tick": tick}
            )
            return None
        lease = PauseLease(
            lease_id=f"pl-{next(self._seq)}",
            owner=owner,
            reason=reason,
            acquired_tick=tick,
            expires_monotonic=self._clock() + ttl_seconds,
        )
        self._active = lease
        return lease

    def release(self, lease_id: str, owner: LeaseOwner) -> bool:
        active = self._active
        if active is None or active.lease_id != lease_id or active.owner != owner:
            return False
        self._active = None
        return True

    def release_owner(self, owner: LeaseOwner) -> bool:
        active = self._active
        if active is None:
            return False
        return self.release(active.lease_id, owner)

    def check_expiry(self) -> dict[str, Any] | None:
        """Record an expired lease once as an incident. OPERATOR leases are never dropped."""
        active = self._active
        if active is None or self._clock() < active.expires_monotonic:
            return None
        incident = {
            "incident": "PAUSE_LEASE_EXPIRED",
            "lease_id": active.lease_id,
            "owner": active.owner.value,
            "reason": active.reason,
            "acquired_tick": active.acquired_tick,
        }
        if active.owner == LeaseOwner.OPERATOR:
            if not any(item.get("lease_id") == active.lease_id for item in self.incidents):
                self.incidents.append(incident)
                return incident
            return None
        self._active = None
        self.incidents.append(incident)
        return incident

    def may_auto_resume(self) -> bool:
        return self._active is None or self._active.owner != LeaseOwner.OPERATOR


def classify_pause_cause(
    *,
    paused: bool,
    lease_owner: str | None,
    windows: Iterable[Mapping[str, Any]],
) -> PauseCause:
    if not paused:
        return PauseCause.NOT_PAUSED
    if blocking_dialogs(list(windows)):
        return PauseCause.BLOCKING_DIALOG
    if lease_owner:
        return PauseCause.CONTROLLER_LEASE
    return PauseCause.UNOWNED_NATIVE
