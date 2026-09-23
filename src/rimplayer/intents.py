from __future__ import annotations

import uuid
from typing import Any

from pydantic import Field, StrictInt, StrictStr

from rimplayer.models import PRIORITY_RANK, ActionClass, FrozenModel, Priority


class ActionIntent(FrozenModel):
    intent_id: StrictStr = Field(default_factory=lambda: str(uuid.uuid4()))
    source: StrictStr
    priority: StrictInt
    kind: StrictStr
    args: dict[str, Any]
    idempotency_key: StrictStr
    created_game_tick: StrictInt
    expires_game_tick: StrictInt | None = None
    target_pawn_ids: list[StrictInt] = Field(default_factory=list)
    cooldown_game_ticks: StrictInt = 0
    semantic: StrictStr
    action_class: ActionClass = ActionClass.IMMEDIATE
    method: StrictStr | None = None
    route: StrictStr | None = None
    # False for emergency stand-downs: the intent frees its target pawns instead of owning them.
    claim_ownership: bool = True

    @property
    def priority_band(self) -> Priority:
        for band, rank in PRIORITY_RANK.items():
            if rank == self.priority:
                return band
        return Priority.P9_OPTIONAL


def intent(
    *,
    source: str,
    priority: Priority | int,
    kind: str,
    semantic: str,
    args: dict[str, Any],
    created_game_tick: int,
    idempotency_key: str | None = None,
    expires_game_tick: int | None = None,
    target_pawn_ids: list[int] | None = None,
    cooldown_game_ticks: int = 0,
    action_class: ActionClass = ActionClass.IMMEDIATE,
    method: str | None = None,
    route: str | None = None,
    claim_ownership: bool = True,
) -> ActionIntent:
    rank = PRIORITY_RANK[priority] if isinstance(priority, Priority) else int(priority)
    key = idempotency_key or f"{source}:{kind}:{sorted(args.items())}"
    return ActionIntent(
        source=source,
        priority=rank,
        kind=kind,
        semantic=semantic,
        args=args,
        created_game_tick=created_game_tick,
        idempotency_key=key,
        expires_game_tick=expires_game_tick,
        target_pawn_ids=target_pawn_ids or [],
        cooldown_game_ticks=cooldown_game_ticks,
        action_class=action_class,
        method=method,
        route=route,
        claim_ownership=claim_ownership,
    )
