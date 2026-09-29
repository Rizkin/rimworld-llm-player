from __future__ import annotations

from dataclasses import dataclass, field

from rimplayer.intents import ActionIntent
from rimplayer.models import ActionClass, ActionResult

STEWARD_SOURCE = "steward"


def breaker_key(intent: ActionIntent) -> str:
    """Per-kind breaker key. Draft direction is separate so failed drafts never block undraft.

    Steward failures trip only the Steward's own breaker (PHASE_3A_SUMMARY binding order 4), so a
    failing chore never blocks the same kind for Day-0, reflexes or Needle.
    """
    if intent.source == STEWARD_SOURCE:
        return f"{STEWARD_SOURCE}:{intent.kind}"
    if intent.kind == "set_draft":
        raw_body = intent.args.get("body")
        body: dict[str, object] = raw_body if isinstance(raw_body, dict) else {}
        if body.get("is_drafted") is True:
            return "set_draft:on"
        return "set_draft:off"
    return intent.kind

# One in-game day. Keys older than this are forgotten so a wave-2 draft, a re-forbidden
# stack, or a reset work priority is posted again instead of answered ALREADY_SATISFIED forever.
DEFAULT_IDEMPOTENCY_TTL_TICKS = 60000
# One in-game hour. Ownership not renewed by a fresh accepted intent from the same source lapses.
DEFAULT_OWNERSHIP_TTL_TICKS = 2500
# Only reversible toggles expire. Placements/designations/lifecycle keys are one-shot: the live
# targeted smoke (tile 112216) re-posted day0:shelter_A every 60k ticks at a drifting position and
# the overlapping wall blueprints walled two colonists away from their food.
IDEMPOTENCY_TTL_CLASSES = frozenset({ActionClass.IMMEDIATE, ActionClass.JOB})


@dataclass
class Ownership:
    pawn_ids: set[int] = field(default_factory=set)
    owner: str = ""
    priority: int = 99
    granted_tick: int = 0


class IntentArbiter:
    """Higher priorities own affected pawns/resources."""

    def __init__(
        self,
        *,
        idempotency_ttl_ticks: int | None = DEFAULT_IDEMPOTENCY_TTL_TICKS,
        ownership_ttl_ticks: int | None = DEFAULT_OWNERSHIP_TTL_TICKS,
    ) -> None:
        self.idempotency_ttl_ticks = idempotency_ttl_ticks
        self.ownership_ttl_ticks = ownership_ttl_ticks
        self._ownership: dict[int, Ownership] = {}
        # key -> (intent_id, expires_at_tick or None for the rest of the run)
        self._idempotency: dict[str, tuple[str, int | None]] = {}
        self._cooldowns: dict[str, int] = {}
        self._breakers: dict[str, int] = {}

    def reset_volatile(self) -> None:
        self._ownership.clear()
        self._cooldowns.clear()
        self._breakers.clear()
        self._idempotency.clear()

    def own(self, pawn_id: int, source: str, priority: int, now_tick: int = 0) -> None:
        current = self._ownership.get(pawn_id)
        if current is None or priority <= current.priority:
            self._ownership[pawn_id] = Ownership({pawn_id}, source, priority, now_tick)

    def release(self, pawn_id: int, source: str) -> None:
        current = self._ownership.get(pawn_id)
        if current and current.owner == source:
            self._ownership.pop(pawn_id, None)

    def release_source(self, source: str) -> None:
        for pawn_id, owner in list(self._ownership.items()):
            if owner.owner == source:
                self._ownership.pop(pawn_id, None)

    def release_pawn(self, pawn_id: int, *, below_priority: int | None = None) -> None:
        """Free a pawn from any owner (or any owner not stronger than below_priority)."""
        current = self._ownership.get(pawn_id)
        if current is None:
            return
        if below_priority is None or current.priority >= below_priority:
            self._ownership.pop(pawn_id, None)

    def expire(self, now_tick: int) -> None:
        if self.ownership_ttl_ticks is not None:
            for pawn_id, owner in list(self._ownership.items()):
                if now_tick - owner.granted_tick > self.ownership_ttl_ticks:
                    self._ownership.pop(pawn_id, None)
        for key, (_intent_id, expires_at) in list(self._idempotency.items()):
            if expires_at is not None and now_tick > expires_at:
                self._idempotency.pop(key, None)

    def _expiry_for(self, action_class: ActionClass, now_tick: int) -> int | None:
        if self.idempotency_ttl_ticks is None or action_class not in IDEMPOTENCY_TTL_CLASSES:
            return None
        return now_tick + self.idempotency_ttl_ticks

    def forget_prefix(self, prefix: str) -> int:
        """Drop idempotency keys starting with prefix (e.g. a combat wave that ended)."""
        doomed = [key for key in self._idempotency if key.startswith(prefix)]
        for key in doomed:
            self._idempotency.pop(key, None)
        return len(doomed)

    def decide(self, intent: ActionIntent, now_tick: int) -> ActionResult | None:
        self.expire(now_tick)
        if intent.expires_game_tick is not None and now_tick > intent.expires_game_tick:
            return ActionResult.REJECTED
        breaker_fail_count = self._breakers.get(breaker_key(intent), 0)
        if breaker_fail_count >= 5:
            return ActionResult.CIRCUIT_OPEN
        cooldown_until = self._cooldowns.get(intent.idempotency_key, 0)
        if now_tick < cooldown_until:
            return ActionResult.DEFERRED
        seen = self._idempotency.get(intent.idempotency_key)
        if seen:
            return ActionResult.ALREADY_SATISFIED
        for pawn_id in intent.target_pawn_ids:
            owner = self._ownership.get(pawn_id)
            if owner and owner.priority < intent.priority:
                return ActionResult.DEFERRED
        return None

    def mark_submitted(self, intent: ActionIntent, now_tick: int) -> None:
        self._idempotency[intent.idempotency_key] = (
            intent.intent_id,
            self._expiry_for(intent.action_class, now_tick),
        )
        if intent.cooldown_game_ticks:
            self._cooldowns[intent.idempotency_key] = now_tick + intent.cooldown_game_ticks
        for pawn_id in intent.target_pawn_ids:
            if intent.claim_ownership:
                self.own(pawn_id, intent.source, intent.priority, now_tick)
            else:
                # An emergency stand-down frees the pawn from whoever was driving it.
                self.release_pawn(pawn_id, below_priority=intent.priority)

    def mark_failure(self, kind: str) -> None:
        self._breakers[kind] = self._breakers.get(kind, 0) + 1

    def mark_success(self, kind: str) -> None:
        self._breakers[kind] = 0

    def mark_failure_for(self, intent: ActionIntent) -> None:
        self.mark_failure(breaker_key(intent))

    def mark_success_for(self, intent: ActionIntent) -> None:
        self.mark_success(breaker_key(intent))

    def remember_idempotent(
        self, key: str, intent_id: str, now_tick: int = 0, action_class: ActionClass = ActionClass.DESIGNATION
    ) -> None:
        self._idempotency[key] = (intent_id, self._expiry_for(action_class, now_tick))

    def snapshot(self) -> dict[int, str]:
        return {pawn_id: owner.owner for pawn_id, owner in self._ownership.items()}

    def ownership_snapshot(self, now_tick: int) -> list[dict[str, int | str]]:
        """Read-only view for the dashboard. Does not grant or release ownership."""
        rows: list[dict[str, int | str]] = []
        for pawn_id, owner in self._ownership.items():
            rows.append(
                {
                    "pawn_id": pawn_id,
                    "owner": owner.owner,
                    "priority": owner.priority,
                    "granted_tick": owner.granted_tick,
                    "age_ticks": max(0, now_tick - owner.granted_tick),
                }
            )
        return rows

    def owner_of(self, pawn_id: int) -> str | None:
        owner = self._ownership.get(pawn_id)
        return owner.owner if owner else None


def sort_intents(intents: list[ActionIntent]) -> list[ActionIntent]:
    return sorted(intents, key=lambda item: (item.priority, item.created_game_tick))
