import pytest

from rimplayer.strategy.commander import conservative_continuity
from rimplayer.strategy.epoch_manager import (
    TICKS_PER_DAY,
    ColonySnapshot,
    StrategicEpochManager,
    planned_end_tick,
    score_objective,
)
from rimplayer.strategy.models import EpochAssessment


def _snap(tick: int, *, food: float = 3.0, population: int = 3) -> ColonySnapshot:
    return ColonySnapshot(game_tick=tick, day=tick / TICKS_PER_DAY, population=population, food_days=food, speed=1)


def test_epoch_clock_is_tick_based() -> None:
    assert planned_end_tick(645_283, 1) == 705_283


def test_food_short_of_target_is_partial() -> None:
    score = score_objective(
        objective_id="food",
        title="Food buffer",
        metric="food_days",
        target=8,
        start_value=3.2,
        end_value=6.7,
    )
    assert score.assessment == EpochAssessment.PARTIAL


@pytest.mark.asyncio
async def test_two_boundaries_call_commander_and_resume() -> None:
    manager = StrategicEpochManager(1)
    pauses: list[str] = []
    resumes: list[int] = []

    async def pause() -> bool:
        pauses.append("pause")
        return True

    async def resume(speed: int) -> bool:
        resumes.append(speed)
        return True

    async def commander(dossier: object) -> tuple[object, bool]:
        plan = conservative_continuity(
            start_day=0,
            epoch_length_days=1,
            epoch_id=f"epoch-{len(pauses)}",
        )
        return plan, False

    start = _snap(645_283)
    assert manager.needs_review(start.game_tick)
    await manager.review(
        tick=start.game_tick,
        snapshot=start,
        pause=pause,
        resume=resume,
        commander=commander,  # type: ignore[arg-type]
        persist=lambda plan, scores: None,
    )
    assert manager.policy is not None
    assert manager.planned_end_tick == 705_283
    assert manager.needs_review(700_000) is False
    boundary = _snap(705_283, food=6.7)
    assert manager.needs_review(boundary.game_tick)
    await manager.review(
        tick=boundary.game_tick,
        snapshot=boundary,
        pause=pause,
        resume=resume,
        commander=commander,  # type: ignore[arg-type]
        persist=lambda plan, scores: None,
    )
    assert manager.stats.commander_calls == 2
    assert manager.stats.epochs_completed == 1
    assert manager.stats.epochs_started == 2
    assert resumes == [1, 1]
    assert manager.stats.commander_status == "DEGRADED"


@pytest.mark.asyncio
async def test_pause_failure_does_not_call_commander() -> None:
    manager = StrategicEpochManager(1)
    called = 0

    async def pause() -> bool:
        return False

    async def resume(speed: int) -> bool:
        raise AssertionError("resume")

    async def commander(dossier: object) -> tuple[object, bool]:
        nonlocal called
        called += 1
        raise AssertionError("commander")

    await manager.review(
        tick=10,
        snapshot=_snap(10),
        pause=pause,
        resume=resume,
        commander=commander,  # type: ignore[arg-type]
        persist=lambda plan, scores: None,
    )
    assert called == 0
    assert manager.stats.pause_failures == 1
    assert manager.policy is not None
    assert manager.stats.resume_failures == 0


@pytest.mark.asyncio
async def test_personality_change_closes_the_epoch_early() -> None:
    manager = StrategicEpochManager(1)

    async def pause() -> bool:
        return True

    async def resume(speed: int) -> bool:
        return True

    async def commander(dossier: object) -> tuple[object, bool]:
        plan = conservative_continuity(start_day=0, epoch_length_days=1, epoch_id="epoch-next")
        return plan, False

    await manager.review(
        tick=100,
        snapshot=_snap(100),
        pause=pause,
        resume=resume,
        commander=commander,  # type: ignore[arg-type]
        persist=lambda plan, scores: None,
    )
    assert manager.needs_review(1_000) is False
    manager.request_review("PERSONALITY_CHANGED")
    assert manager.needs_review(1_000) is True
    await manager.review(
        tick=1_000,
        snapshot=_snap(1_000),
        pause=pause,
        resume=resume,
        commander=commander,  # type: ignore[arg-type]
        persist=lambda plan, scores: None,
    )
    assert manager.pending_close is not None
    assert manager.pending_close[1] == "INVALIDATED_BY_REGIME_CHANGE"
    assert manager.stats.epochs_completed == 1
    assert manager.needs_review(2_000) is False


@pytest.mark.asyncio
async def test_duplicate_review_is_counted() -> None:
    manager = StrategicEpochManager(1)
    manager._reviewing = True
    result = await manager.review(
        tick=1,
        snapshot=_snap(1),
        pause=_no,  # type: ignore[arg-type]
        resume=_no,  # type: ignore[arg-type]
        commander=_no,  # type: ignore[arg-type]
        persist=lambda plan, scores: None,
    )
    assert result is None
    assert manager.stats.duplicate_reviews == 1


async def _no(*_args: object, **_kwargs: object) -> bool:
    return False
