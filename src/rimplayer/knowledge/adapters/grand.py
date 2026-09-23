"""Grand Strategy → KnowledgeQueryContext adapter."""

from __future__ import annotations

from rimplayer.grand_strategy.dossier import GrandStrategyDossier
from rimplayer.knowledge.adapters._mapping import (
    active_dlcs_from_flags,
    colony_phase_from_day,
    combat_state_from_hostiles,
    food_state_from_days,
    medical_state_from_bleeding,
    power_state_from_margin,
    research_state_from_current,
    season_from_day,
    season_from_growing_text,
    temperature_state_from_text,
    topics_from_states,
    wealth_state_from_trend,
)
from rimplayer.knowledge.models import KnowledgeLayer, KnowledgeQueryContext
from rimplayer.strategy.models import StrategyProfile


class GrandKnowledgeAdapter:
    """Map a GrandStrategyDossier into a retrieval query context.

    Only dossier fields that exist today are mapped; unknowns stay ``None``.
    """

    def context(
        self,
        dossier: GrandStrategyDossier,
        profile: StrategyProfile | None = None,
    ) -> KnowledgeQueryContext:
        env = dossier.environment
        food_days = float(dossier.food.food_days)
        food_state = food_state_from_days(food_days)
        combat_state = combat_state_from_hostiles(dossier.defense.hostile_count)
        medical_state = medical_state_from_bleeding(dossier.medicine.bleeding)
        power_margin = dossier.power.margin
        power_state = power_state_from_margin(
            float(power_margin) if power_margin is not None else 0.0
        )
        research_state = research_state_from_current(dossier.research.current)
        temperature_state = temperature_state_from_text(env.temperature)
        wealth_state = wealth_state_from_trend(dossier.strategic_history.wealth_trend)
        season = season_from_growing_text(env.growing_season) or season_from_day(dossier.colony_day)

        dlc_observed = any(
            item is not None for item in (dossier.royalty, dossier.ideology, dossier.biotech, dossier.anomaly)
        )
        active_dlcs = (
            active_dlcs_from_flags(
                royalty=bool(dossier.royalty and dossier.royalty.enabled),
                ideology=bool(dossier.ideology and dossier.ideology.enabled),
                biotech=bool(dossier.biotech and dossier.biotech.enabled),
                anomaly=bool(dossier.anomaly and dossier.anomaly.enabled),
            )
            if dlc_observed
            else None
        )

        personality = profile if profile is not None else dossier.user_personality
        personality_preset = personality.preset.value if personality is not None else None

        biome = env.biome if env.biome and env.biome.lower() != "unobserved" else None
        storyteller = env.storyteller if env.storyteller and env.storyteller.lower() != "unobserved" else None
        difficulty = env.difficulty if env.difficulty and env.difficulty.lower() != "unobserved" else None

        topics = topics_from_states(
            food_state=food_state,
            combat_state=combat_state,
            medical_state=medical_state,
            temperature_state=temperature_state,
            power_state=power_state,
            research_state=research_state,
            wealth_state=wealth_state,
            season=season,
            biome=biome,
            storyteller=storyteller,
            active_dlcs=active_dlcs,
        )

        payload: dict[str, object] = {
            "layer": KnowledgeLayer.GRAND,
            "topics": topics or None,
            "biome": biome,
            "storyteller": storyteller,
            "difficulty": difficulty,
            "colony_phase": colony_phase_from_day(dossier.colony_day),
            "colony_day": int(dossier.colony_day),
            "population": len(dossier.pawns),
            "food_state": food_state,
            "food_days": food_days,
            "combat_state": combat_state,
            "medical_state": medical_state,
            "temperature_state": temperature_state,
            "power_state": power_state,
            "research_state": research_state,
            "wealth_state": wealth_state,
            "season": season,
            "personality_preset": personality_preset,
        }
        if active_dlcs is not None:
            payload["active_dlcs"] = active_dlcs
        return KnowledgeQueryContext.model_validate(payload)

    def empty(self) -> KnowledgeQueryContext:
        return KnowledgeQueryContext(layer=KnowledgeLayer.GRAND)
