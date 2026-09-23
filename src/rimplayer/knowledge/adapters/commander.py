"""Commander → KnowledgeQueryContext adapter."""

from __future__ import annotations

from typing import Any

from rimplayer.knowledge.adapters._mapping import (
    colony_phase_from_day,
    doctrine_name_from_json,
    food_state_from_days,
    season_from_day,
    topics_from_states,
)
from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.strategy.epoch_manager import ColonySnapshot
from rimplayer.strategy.models import EpochDossier


class CommanderKnowledgeAdapter:
    """Map an EpochDossier (+ optional live snapshot) into a retrieval query context."""

    def context(
        self,
        dossier: EpochDossier,
        snapshot: ColonySnapshot | None = None,
        grand_doctrine_json: Any = None,
    ) -> KnowledgeQueryContext:
        food_days = float(snapshot.food_days) if snapshot is not None else float(dossier.food_days_after)
        population = int(snapshot.population) if snapshot is not None else int(dossier.population_after)
        day = float(snapshot.day) if snapshot is not None else float(dossier.start_day)

        food_state = food_state_from_days(food_days)
        season = season_from_day(day)
        doctrine_raw = grand_doctrine_json if grand_doctrine_json is not None else dossier.grand_doctrine_json
        doctrine_name = doctrine_name_from_json(doctrine_raw)

        alerts = _commander_alerts(dossier)
        topics = topics_from_states(
            food_state=food_state,
            season=season,
        )

        return KnowledgeQueryContext(
            layer=KnowledgeLayer.COMMANDER,
            topics=topics or None,
            colony_phase=colony_phase_from_day(day),
            colony_day=int(day),
            population=population,
            food_state=food_state,
            food_days=food_days,
            season=season,
            doctrine_name=doctrine_name,
            alerts=alerts or None,
            personality_preset=dossier.personality_name or None,
        )

    def empty(self) -> KnowledgeQueryContext:
        return KnowledgeQueryContext(layer=KnowledgeLayer.COMMANDER)


def _commander_alerts(dossier: EpochDossier) -> list[str]:
    found: list[str] = []
    for line in dossier.alert_summary_lines:
        text = line.strip()
        if text and text not in found:
            found.append(text)
    for kind in dossier.alert_repeated_kinds:
        text = kind.strip()
        if text and text not in found:
            found.append(text)
    for item in dossier.alert_unresolved:
        text = item.strip()
        if text and text not in found:
            found.append(text)
    if dossier.controller_failures > 0:
        token = f"controller_failures:{dossier.controller_failures}"
        if token not in found:
            found.append(token)
    return found
