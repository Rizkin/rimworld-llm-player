"""One pause for a grand boundary, with the Commander and Needle brief inside it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from rimplayer.grand_strategy.doctrine_view import bind_commander_plan
from rimplayer.grand_strategy.dossier import GrandStrategyDossier
from rimplayer.grand_strategy.manager import GrandStrategyManager, Produce
from rimplayer.grand_strategy.models import DossierStamp, GrandStrategyPlan
from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager
from rimplayer.strategy.models import EpochDossier, ObjectiveScore, StrategicEpochPlan


async def run_nested_review(
    grand: GrandStrategyManager,
    epochs: StrategicEpochManager,
    *,
    tick: int,
    dossier: GrandStrategyDossier,
    pause: Callable[[], Awaitable[bool]],
    resume: Callable[[int], Awaitable[bool]],
    produce: Produce,
    commander_model: Callable[[EpochDossier], Awaitable[tuple[StrategicEpochPlan, bool]]],
    persist_epoch: Callable[[StrategicEpochPlan, list[ObjectiveScore]], None] | None = None,
    commander_due: bool = False,
    run_id: str = "",
    timeline_id: str = "",
    fresh_stamp: Callable[[], Awaitable[DossierStamp]] | None = None,
    rebuild: Callable[[], Awaitable[GrandStrategyDossier]] | None = None,
) -> GrandStrategyPlan | None:
    """Grand owns the pause. The epoch manager must not pause or resume again."""
    snapshot = ColonySnapshot(
        game_tick=dossier.current_tick,
        day=dossier.colony_day,
        population=len(dossier.pawns),
        food_days=dossier.food.food_days,
        speed=grand.intended_speed,
        paused=True,
    )

    async def refuse_pause() -> bool:
        raise RuntimeError("commander review paused inside a grand pause")

    async def refuse_resume(_speed: int) -> bool:
        raise RuntimeError("commander review resumed inside a grand pause")

    async def commander(compact_json: str) -> StrategicEpochPlan:
        async def cloud(epoch_dossier: EpochDossier) -> tuple[StrategicEpochPlan, bool]:
            attached = epoch_dossier
            if compact_json and not epoch_dossier.grand_doctrine_json:
                attached = epoch_dossier.model_copy(update={"grand_doctrine_json": compact_json})
            plan, degraded = await commander_model(attached)
            if grand.plan is not None:
                plan = bind_commander_plan(plan, grand.plan)
            return plan, degraded

        await epochs.review(
            tick=tick,
            snapshot=snapshot,
            pause=refuse_pause,
            resume=refuse_resume,
            commander=cloud,
            persist=persist_epoch or (lambda _plan, _scores: None),
            manage_pause=False,
            grand_doctrine_json=compact_json,
        )
        if epochs.policy is None:
            raise RuntimeError("commander review did not install a plan")
        return epochs.policy.plan

    async def needle(brief: object) -> None:
        del brief
        return None

    return await grand.review(
        tick=tick,
        dossier=dossier,
        pause=pause,
        resume=resume,
        produce=produce,
        commander=commander,
        needle=needle,
        commander_due=commander_due,
        run_id=run_id,
        timeline_id=timeline_id,
        fresh_stamp=fresh_stamp,
        rebuild=rebuild,
    )
