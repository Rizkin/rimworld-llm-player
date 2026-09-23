"""Personality presets. Slider values become policy. Custom profiles stay under runtime/."""

from __future__ import annotations

import json
import re
from pathlib import Path

from rimplayer.strategy.models import Doctrine, PersonalityPreset, PolicyVector, StrategyProfile

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,39}$")

_MODERATE: dict[str, int] = {
    "survival_priority": 60,
    "expansion_appetite": 45,
    "combat_aggression": 40,
    "research_ambition": 50,
    "recruitment_appetite": 45,
    "wealth_tolerance": 45,
    "comfort_investment": 45,
    "redundancy_preference": 50,
    "quest_appetite": 40,
    "stockpile_conservatism": 50,
    "construction_ambition": 50,
    "trade_appetite": 40,
    "medicine_conservation": 50,
    "crop_diversification": 50,
    "hunting_reliance": 40,
    "prisoner_recruitment": 45,
    "weak_pawn_acceptance": 40,
    "passion_first_bias": 50,
    "trait_strictness": 40,
    "ideology_purity": 30,
    "retreat_threshold": 50,
    "injury_risk_tolerance": 40,
    "enemy_pursuit": 35,
    "defense_investment": 50,
    "ranged_bias": 55,
    "royalty_interest": 30,
    "ideology_interest": 30,
    "biotech_interest": 30,
    "mech_interest": 25,
    "anomaly_risk": 20,
}

_PRESET_OVERRIDES: dict[PersonalityPreset, dict[str, int]] = {
    PersonalityPreset.SURVIVALIST: {
        "survival_priority": 95,
        "expansion_appetite": 20,
        "combat_aggression": 15,
        "research_ambition": 35,
        "recruitment_appetite": 25,
        "wealth_tolerance": 20,
        "redundancy_preference": 90,
        "quest_appetite": 15,
        "stockpile_conservatism": 85,
        "medicine_conservation": 80,
        "retreat_threshold": 85,
        "injury_risk_tolerance": 15,
        "enemy_pursuit": 10,
        "defense_investment": 80,
        "anomaly_risk": 10,
    },
    PersonalityPreset.MODERATE: {},
    PersonalityPreset.AGGRESSIVE: {
        "survival_priority": 40,
        "expansion_appetite": 85,
        "combat_aggression": 85,
        "research_ambition": 70,
        "recruitment_appetite": 75,
        "wealth_tolerance": 70,
        "quest_appetite": 80,
        "retreat_threshold": 25,
        "injury_risk_tolerance": 75,
        "enemy_pursuit": 80,
        "defense_investment": 60,
    },
    PersonalityPreset.BUILDER: {
        "construction_ambition": 90,
        "comfort_investment": 75,
        "redundancy_preference": 80,
        "wealth_tolerance": 65,
        "combat_aggression": 25,
    },
    PersonalityPreset.TECHNOLOGIST: {
        "research_ambition": 95,
        "recruitment_appetite": 25,
        "expansion_appetite": 30,
        "biotech_interest": 70,
        "mech_interest": 55,
    },
    PersonalityPreset.MILITARIST: {
        "combat_aggression": 80,
        "defense_investment": 90,
        "injury_risk_tolerance": 60,
        "research_ambition": 60,
        "ranged_bias": 70,
    },
    PersonalityPreset.EXPANSIONIST: {
        "expansion_appetite": 90,
        "recruitment_appetite": 90,
        "weak_pawn_acceptance": 70,
        "prisoner_recruitment": 80,
        "wealth_tolerance": 60,
    },
    PersonalityPreset.TRADER: {
        "trade_appetite": 90,
        "wealth_tolerance": 55,
        "quest_appetite": 60,
        "combat_aggression": 25,
        "stockpile_conservatism": 40,
    },
    PersonalityPreset.IDEOLOGUE: {
        "ideology_purity": 90,
        "ideology_interest": 95,
        "comfort_investment": 60,
        "trait_strictness": 70,
    },
    PersonalityPreset.ROYAL_COURT: {
        "royalty_interest": 95,
        "wealth_tolerance": 70,
        "comfort_investment": 70,
        "combat_aggression": 35,
    },
    PersonalityPreset.BIOTECH_ARCHITECT: {
        "biotech_interest": 95,
        "mech_interest": 80,
        "research_ambition": 80,
    },
    PersonalityPreset.ANOMALY_SCHOLAR: {
        "anomaly_risk": 75,
        "research_ambition": 80,
        "combat_aggression": 30,
    },
    PersonalityPreset.ADAPTIVE: {
        "survival_priority": 55,
        "expansion_appetite": 50,
        "research_ambition": 55,
    },
}

_DOCTRINE: dict[PersonalityPreset, list[str]] = {
    PersonalityPreset.SURVIVALIST: [
        "Protect existing colonists over rapid expansion.",
        "Maintain large food and medicine buffers.",
        "Avoid avoidable combat and retreat early.",
        "Recruit only when food, beds, and work capacity permit.",
        "Prefer redundant critical infrastructure.",
        "Avoid unnecessary wealth spikes.",
    ],
    PersonalityPreset.MODERATE: [
        "Balance survival, growth, and technology.",
        "Accept reasonable combat risk from defensive positions.",
        "Recruit when support capacity exists.",
        "Invest some labor in comfort after food is stable.",
    ],
    PersonalityPreset.AGGRESSIVE: [
        "Expand and recruit when an opportunity is favorable.",
        "Accept higher injury risk and more stored wealth.",
        "Pursue combat and quests that speed military capability.",
        "Keep research moving even during growth.",
    ],
    PersonalityPreset.BUILDER: [
        "Spend effort on rooms, redundancy, and production layout.",
        "Accept wealth that buys durable infrastructure.",
        "Delay risky combat in favor of a finished base.",
    ],
    PersonalityPreset.TECHNOLOGIST: [
        "Stabilize food, then prioritize research and power.",
        "Limit population growth that would steal research labor.",
        "Use Biotech and mech options when they speed technology.",
    ],
    PersonalityPreset.MILITARIST: [
        "Keep weapons, armor, and defenses ahead of expansion.",
        "Train specialized fighters.",
        "Prefer combat technology over comfort.",
    ],
    PersonalityPreset.EXPANSIONIST: [
        "Grow population when beds and food can absorb it.",
        "Accept lower-skill recruits if support capacity exists.",
        "Scale production space with headcount.",
    ],
    PersonalityPreset.TRADER: [
        "Produce surplus trade goods and silver.",
        "Prefer caravans and diplomatic opportunities over raids.",
        "Keep enough stock to sell without starving the colony.",
    ],
    PersonalityPreset.IDEOLOGUE: [
        "Keep roles, rituals, and conversion consistent with ideology.",
        "Treat ideological compliance as a mood system.",
        "Reject recruits who break that doctrine.",
    ],
    PersonalityPreset.ROYAL_COURT: [
        "Pursue honor, titles, and psycasts.",
        "Build prestige rooms that Royalty progression needs.",
        "Accept wealth spent on court infrastructure.",
    ],
    PersonalityPreset.BIOTECH_ARCHITECT: [
        "Invest in genes, mechs, and biotech infrastructure.",
        "Treat growth and xenotypes as planned projects.",
        "Keep a food buffer before adding dependents.",
    ],
    PersonalityPreset.ANOMALY_SCHOLAR: [
        "Study Anomaly systems with containment in place.",
        "Accept controlled risk around entities.",
        "Do not ignore food and medicine while researching.",
    ],
    PersonalityPreset.ADAPTIVE: [
        "Start balanced.",
        "Shift the policy vector when the map, pawns, or DLC opportunity changes.",
        "Keep survival reflexes outside the personality.",
    ],
}


def vector_for(preset: PersonalityPreset) -> PolicyVector:
    values = dict(_MODERATE)
    values.update(_PRESET_OVERRIDES[preset])
    return PolicyVector.model_validate(values)


def preset_profile(preset: PersonalityPreset, *, epoch_length_days: float = 2) -> StrategyProfile:
    return StrategyProfile(
        name=preset.value,
        preset=preset,
        vector=vector_for(preset),
        doctrine=Doctrine(title=preset.value, bullets=list(_DOCTRINE[preset])),
        epoch_length_days=epoch_length_days,
    )


def all_presets() -> list[StrategyProfile]:
    return [preset_profile(preset) for preset in PersonalityPreset]


def food_reserve_target_days(vector: PolicyVector) -> float:
    """Survival priority sets the food-day target. Range is 3 to 12 days."""
    return round(3.0 + (vector.survival_priority / 100.0) * 9.0, 2)


def recruitment_allowed(
    vector: PolicyVector,
    *,
    population: int,
    food_days: float,
    support_ready: bool,
) -> bool:
    """Expansionist accepts a weak recruit when support exists. Survivalist does not if food is thin."""
    if not support_ready:
        return False
    if food_days < food_reserve_target_days(vector) * 0.5 and vector.recruitment_appetite < 70:
        return False
    if population >= 6 and vector.expansion_appetite < 50 and food_days < food_reserve_target_days(vector):
        return False
    return vector.recruitment_appetite >= 20 or vector.expansion_appetite >= 70


def personality_review_kind(previous_json: str, updated_json: str) -> str | None:
    """Return PERSONALITY_CHANGED when a saved profile should reopen the Commander."""
    previous = StrategyProfile.model_validate_json(previous_json)
    updated = StrategyProfile.model_validate_json(updated_json)
    if config_change_requires_review(previous, updated):
        return "PERSONALITY_CHANGED"
    return None


def config_change_requires_review(previous: StrategyProfile, updated: StrategyProfile) -> bool:
    if previous.preset != updated.preset or previous.name != updated.name:
        return True
    if previous.vector != updated.vector:
        return True
    if previous.epoch_length_days != updated.epoch_length_days:
        return True
    return (
        previous.plan_royalty != updated.plan_royalty
        or previous.plan_ideology != updated.plan_ideology
        or previous.plan_biotech != updated.plan_biotech
        or previous.plan_anomaly != updated.plan_anomaly
    )


def save_custom_profile(directory: Path, profile: StrategyProfile) -> Path:
    if not profile.custom:
        raise ValueError("only a custom profile is written to runtime")
    if not _NAME.match(profile.name):
        raise ValueError("profile name is not a safe file name")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{_slug(profile.name)}.json"
    if path.resolve().parent != directory.resolve():
        raise ValueError("profile path escaped the runtime directory")
    path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_profiles(directory: Path) -> list[StrategyProfile]:
    if not directory.exists():
        return []
    loaded: list[StrategyProfile] = []
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        loaded.append(StrategyProfile.model_validate(payload))
    return loaded


def _slug(name: str) -> str:
    return name.strip().replace(" ", "_")
