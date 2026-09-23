"""Shared Grand/Strategist boundary keeps one pause and one resume."""

from __future__ import annotations

import json

import pytest

from rimplayer.grand_strategy.baseline import baseline_grand_doctrine
from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.grand_strategy.manager import GrandStrategyManager
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.state import ColonyState
from rimplayer.strategy.commander import conservative_continuity
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile


def _dossier(tick: int = 0):
    state = ColonyState(
        game_tick=tick,
        day=tick // TICKS_PER_DAY,
        map_id=7,
        pawns=[{"id": 11, "name": "Mara", "skills": [], "traits": []}],
        resources={"silver": 40, "wealth": 1000},
    )
    return build_dossier(
        run_id="run-1",
        timeline_id="timeline-1",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )


class _Clock:
    def __init__(self) -> None:
        self.pauses = 0
        self.resumes = 0

    async def pause(self) -> bool:
        self.pauses += 1
        return True

    async def resume(self, speed: int) -> bool:
        del speed
        self.resumes += 1
        return True


@pytest.mark.asyncio
async def test_shared_boundary_one_pause_grand_strategist_needle_resume() -> None:
    clock = _Clock()
    manager = GrandStrategyManager(10, 2, model=GRAND_STRATEGY_MODEL, origin_tick=0)
    seen: list[str] = []

    async def produce(dossier, _error):
        return baseline_grand_doctrine(
            profile=dossier.user_personality,
            start_tick=dossier.current_tick,
            colony_day=dossier.colony_day,
            population=max(1, len(dossier.pawns)),
            food_days=dossier.food.food_days,
            grand_days=10,
            epoch_days=2,
            grand_strategy_id=f"grand-{dossier.current_tick}",
        )

    async def commander(compact_json: str):
        seen.append("commander")
        del compact_json
        return conservative_continuity(start_day=0, epoch_length_days=2, epoch_id="epoch-0")

    async def needle(brief: object) -> None:
        seen.append("needle")
        seen.append(json.dumps(brief.model_dump() if hasattr(brief, "model_dump") else brief))

    result = await manager.review(
        tick=0,
        dossier=_dossier(0),
        pause=clock.pause,
        resume=clock.resume,
        produce=produce,
        commander=commander,
        needle=needle,
        commander_due=True,
        run_id="run-1",
        timeline_id="timeline-1",
    )
    assert result is not None
    assert clock.pauses == 1
    assert clock.resumes == 1
    assert manager.events.count("pause") == 1
    assert manager.events.count("grand") == 1
    assert manager.events.count("commander") == 1
    assert manager.events.count("needle") == 1
    assert manager.events.count("resume") == 1
    assert "resume" not in manager.events[: manager.events.index("grand")]
    assert manager.pause_owner == PauseOwner.NONE
    assert "commander" in seen and "needle" in seen
