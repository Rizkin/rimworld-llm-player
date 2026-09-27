"""Grand Strategy dossier. Built from state the loop already observed. Does not call RIMAPI."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from rimplayer.grand_strategy.map_analysis import ObservedMapAnnex, StrategicMapDossier, analyze_map
from rimplayer.grand_strategy.models import DossierStamp, GrandModel, GrandObjectiveOutcome
from rimplayer.state import ColonyState
from rimplayer.strategy.models import StrategyProfile

_RESOURCE_NAMES = (
    "food",
    "medicine",
    "wood",
    "steel",
    "components",
    "advanced_components",
    "silver",
    "textiles",
    "stone",
    "chemfuel",
    "weapons",
    "armor",
    "trade_goods",
    "special",
    "dlc",
)
_SKILL_NAMES = (
    "Shooting",
    "Melee",
    "Construction",
    "Mining",
    "Cooking",
    "Plants",
    "Animals",
    "Crafting",
    "Artistic",
    "Medicine",
    "Social",
    "Intellectual",
)


class EnvironmentDossier(GrandModel):
    biome: str
    temperature: str
    rainfall: str
    storyteller: str
    difficulty: str
    growing_season: str


class PawnAssessment(GrandModel):
    best_roles: list[str]
    secondary_roles: list[str]
    risks: list[str]
    strategic_importance: str
    replacement_difficulty: str


class GrandPawnDossier(GrandModel):
    pawn_id: int
    name: str
    age: float | None = None
    health_summary: str
    injuries: list[str]
    chronic: list[str]
    traits: list[str]
    passions: list[str]
    skills: list[str]
    incapacities: list[str]
    work_capabilities: list[str]
    combat: str
    equipment: list[str]
    relationships: list[str]
    ideology_role: str | None = None
    royalty: str | None = None
    xenotype: str | None = None
    mechanitor: str | None = None
    mood: str | None = None
    strategic_role: str | None = None
    assessment: PawnAssessment


class ResourceLine(GrandModel):
    name: str
    amount: float
    change_20_day: float | None = None
    change_60_day: float | None = None
    change_120_day: float | None = None
    production_per_day: float | None = None
    consumption_per_day: float | None = None
    days_of_supply: float | None = None


class ResourceDossier(GrandModel):
    lines: list[ResourceLine]


class EconomyDossier(GrandModel):
    summary: str
    wealth: float | None = None
    silver: float = 0


class InfrastructureDossier(GrandModel):
    summary: str
    beds: int = 0
    unfinished_critical: int = 0
    buildings: int = 0


class FoodDossier(GrandModel):
    food_days: float
    nutrition: float
    summary: str


class MedicalDossier(GrandModel):
    medicine: float
    bleeding: int
    doctors: int
    summary: str


class PowerDossier(GrandModel):
    summary: str
    margin: float | None = None


class ResearchDossier(GrandModel):
    summary: str
    current: str | None = None


class DefenseDossier(GrandModel):
    summary: str
    combat_capable: int = 0
    hostile_count: int = 0


class DiplomacyDossier(GrandModel):
    summary: str
    factions: list[str] = Field(default_factory=list)


class DlcDossier(GrandModel):
    enabled: bool
    summary: str


class AlertHistoryDossier(GrandModel):
    window_days: int = 120
    top_repeated_families: list[str] = Field(default_factory=list)
    critical_incident_counts: dict[str, int] = Field(default_factory=dict)
    average_duration_ticks: float = 0.0
    longest_duration_ticks: int = 0
    chronic_problems: list[str] = Field(default_factory=list)
    phase_trends: dict[str, dict[str, int]] = Field(default_factory=dict)
    summary: str = "no alert history"


class StrategicHistoryDossier(GrandModel):
    window_days: int = 10
    summary: str
    population_trajectory: str
    deaths: int = 0
    recruits: int = 0
    raids: int = 0
    wealth_trend: str = "unknown"
    food_trend: str = "unknown"
    research_progress: str = "unknown"
    construction_progress: str = "unknown"
    power_progress: str = "unknown"
    reflex_emergencies: int = 0
    objective_success_rate: str = "unknown"
    alert_history: AlertHistoryDossier | None = None
    aggregate_30_60_day: str = "aggregate 30–60 day trends when samples exist"
    full_run_milestones_only: bool = True


class CommanderHistoryDossier(GrandModel):
    epochs: int = 0
    successes: int = 0
    failures: int = 0
    summary: str = "no commander history"


class NeedleHistoryDossier(GrandModel):
    calls: int = 0
    empty_calls: int = 0
    escalations: int = 0
    summary: str = "no needle history"


class MajorEvent(GrandModel):
    tick: int = Field(ge=0)
    kind: str
    summary: str


class GrandRisk(GrandModel):
    risk_id: str
    title: str
    severity: str


class ObjectiveScorecard(GrandModel):
    objective_id: str
    title: str
    outcome: GrandObjectiveOutcome
    expected: str
    actual: str
    evidence: str


class GrandStrategySummary(GrandModel):
    grand_strategy_id: str
    strategic_thesis: str
    personality: str
    scorecard: list[ObjectiveScorecard] = Field(default_factory=list)


class GrandStrategyDossier(GrandModel):
    run_id: str
    timeline_id: str
    current_tick: int = Field(ge=0)
    colony_day: float
    map_id: int | None = None
    user_personality: StrategyProfile
    environment: EnvironmentDossier
    map: StrategicMapDossier
    pawns: list[GrandPawnDossier]
    resources: ResourceDossier
    economy: EconomyDossier
    infrastructure: InfrastructureDossier
    food: FoodDossier
    medicine: MedicalDossier
    power: PowerDossier
    research: ResearchDossier
    defense: DefenseDossier
    diplomacy: DiplomacyDossier
    ideology: DlcDossier | None = None
    royalty: DlcDossier | None = None
    biotech: DlcDossier | None = None
    anomaly: DlcDossier | None = None
    strategic_history: StrategicHistoryDossier
    commander_history: CommanderHistoryDossier
    needle_history: NeedleHistoryDossier
    major_events: list[MajorEvent]
    current_risks: list[GrandRisk]
    previous_grand_strategy: GrandStrategySummary | None = None


class ResourceTrend(GrandModel):
    change_20_day: float | None = None
    change_60_day: float | None = None
    change_120_day: float | None = None
    production_per_day: float | None = None
    consumption_per_day: float | None = None
    days_of_supply: float | None = None


def personality_version(profile: StrategyProfile) -> str:
    return f"{profile.preset.value}:{profile.vector.model_dump_json()}"


def stamp_from_dossier(dossier: GrandStrategyDossier, *, map_id: int | None = None) -> DossierStamp:
    """Build a stamp. Explicit map_id overrides; otherwise use dossier.map_id from state."""
    effective = dossier.map_id if map_id is None else map_id
    return DossierStamp(
        timeline_id=dossier.timeline_id,
        map_id=effective,
        population_ids=[pawn.pawn_id for pawn in dossier.pawns],
        current_tick=dossier.current_tick,
        personality_version=personality_version(dossier.user_personality),
    )


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _strings(value: object) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, list):
        found: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                found.append(item.strip())
            elif isinstance(item, dict):
                label = _text(item.get("label")) or _text(item.get("def_name")) or _text(item.get("name"))
                if label:
                    found.append(label)
        return found
    return []


def _pawn_id(pawn: dict[str, Any]) -> int | None:
    for key in ("id", "pawn_id", "thing_id"):
        raw = pawn.get(key)
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return None


def _name(pawn: dict[str, Any], pawn_id: int) -> str:
    for key in ("name", "name_full", "label"):
        text = _text(pawn.get(key))
        if text:
            return text
    name = pawn.get("name")
    if isinstance(name, dict):
        parts = [_text(name.get(key)) for key in ("first", "nick", "last")]
        joined = " ".join(part for part in parts if part)
        if joined:
            return joined
    return f"pawn {pawn_id}"


def _skill_level(item: object) -> tuple[str, int, bool] | None:
    if isinstance(item, str):
        return item, 0, False
    if not isinstance(item, dict):
        return None
    label = _text(item.get("def_name")) or _text(item.get("name")) or _text(item.get("skill"))
    if label is None:
        return None
    raw = item.get("level")
    if raw is None:
        raw = item.get("value")
    try:
        level = int(raw or 0)
    except (TypeError, ValueError):
        level = 0
    passion = item.get("passion") not in {None, 0, "None", "none"}
    return label, level, passion


def _skills(pawn: dict[str, Any]) -> list[tuple[str, int, bool]]:
    parsed: list[tuple[str, int, bool]] = []
    raw = pawn.get("skills")
    if isinstance(raw, dict):
        for name, value in raw.items():
            row = _skill_level({"name": name, "level": value})
            if row:
                parsed.append(row)
        return parsed
    if isinstance(raw, list):
        for item in raw:
            row = _skill_level(item)
            if row:
                parsed.append(row)
    return parsed


def _assessment(skills: list[tuple[str, int, bool]], traits: list[str], incapacities: list[str]) -> PawnAssessment:
    ranked = sorted(skills, key=lambda item: (item[1] + (4 if item[2] else 0), item[0]), reverse=True)
    best = [f"{name} {level}" for name, level, _passion in ranked if level >= 6][:3]
    secondary = [f"{name} {level}" for name, level, _passion in ranked if 3 <= level < 6][:3]
    if not best and ranked:
        best = [f"{ranked[0][0]} {ranked[0][1]}"]
    risks: list[str] = []
    if any(name == "Medicine" and level < 4 for name, level, _passion in skills) or not any(
        name == "Medicine" for name, _level, _passion in skills
    ):
        risks.append("limited medical skill")
    if "Abrasive" in traits:
        risks.append("abrasive trait")
    if incapacities:
        risks.append("incapable of " + ", ".join(incapacities[:3]))
    if not risks:
        risks.append("no acute personal risk in the snapshot")
    top = ranked[0][1] if ranked else 0
    importance = "HIGH" if top >= 8 or "Medicine" in {name for name, level, _p in skills if level >= 8} else "MEDIUM"
    if top < 4:
        importance = "LOW"
    replacement = "HIGH" if importance == "HIGH" else "MEDIUM" if importance == "MEDIUM" else "LOW"
    return PawnAssessment(
        best_roles=best or ["general labor"],
        secondary_roles=secondary or ["support"],
        risks=risks,
        strategic_importance=importance,
        replacement_difficulty=replacement,
    )


def _pawn(pawn: dict[str, Any]) -> GrandPawnDossier | None:
    pawn_id = _pawn_id(pawn)
    if pawn_id is None:
        return None
    skills = _skills(pawn)
    traits = _strings(pawn.get("traits"))
    incapacities = _strings(pawn.get("incapabilities") or pawn.get("incapable_of"))
    hediffs = _strings(pawn.get("hediffs") or pawn.get("health"))
    chronic = _strings(pawn.get("chronic"))
    passions = [name for name, _level, passion in skills if passion]
    equipment = _strings(pawn.get("equipment")) + _strings(pawn.get("apparel"))
    relations = _strings(pawn.get("relations") or pawn.get("relationships"))
    age_raw = pawn.get("age") if pawn.get("age") is not None else pawn.get("biological_age")
    try:
        age = None if age_raw is None else float(age_raw)
    except (TypeError, ValueError):
        age = None
    mood = _text(pawn.get("mood"))
    shooting = next((level for name, level, _passion in skills if name == "Shooting"), 0)
    melee = next((level for name, level, _passion in skills if name == "Melee"), 0)
    return GrandPawnDossier(
        pawn_id=pawn_id,
        name=_name(pawn, pawn_id),
        age=age,
        health_summary="injured" if hediffs else "no injury list in the snapshot",
        injuries=hediffs[:8],
        chronic=chronic[:6],
        traits=traits[:8],
        passions=passions[:6],
        skills=[f"{name} {level}" for name, level, _passion in skills if name in _SKILL_NAMES or level > 0][:12],
        incapacities=incapacities[:6],
        work_capabilities=_strings(pawn.get("work_types") or pawn.get("work"))[:8] or ["unobserved"],
        combat=f"shooting {shooting}, melee {melee}",
        equipment=equipment[:8],
        relationships=relations[:8],
        ideology_role=_text(pawn.get("ideology_role")) or _text(pawn.get("ideo_role")),
        royalty=_text(pawn.get("royalty")) or _text(pawn.get("title")),
        xenotype=_text(pawn.get("xenotype")),
        mechanitor=_text(pawn.get("mechanitor")),
        mood=mood,
        strategic_role=_text(pawn.get("job")) or _text(pawn.get("current_job")),
        assessment=_assessment(skills, traits, incapacities),
    )


def _amount(resources: dict[str, Any], name: str) -> float:
    aliases = {
        "food": ("food", "nutrition", "edible_nutrition"),
        "medicine": ("medicine", "medicine_total"),
        "wood": ("wood", "wood_count"),
        "steel": ("steel",),
        "components": ("components", "component"),
        "advanced_components": ("advanced_components", "advancedComponents"),
        "silver": ("silver",),
        "textiles": ("textiles", "cloth"),
        "stone": ("stone", "blocks", "stone_blocks"),
        "chemfuel": ("chemfuel",),
        "weapons": ("weapons",),
        "armor": ("armor",),
        "trade_goods": ("trade_goods",),
        "special": ("special",),
        "dlc": ("dlc",),
    }
    critical = resources.get("critical_resources")
    bags: list[dict[str, Any]] = [resources]
    if isinstance(critical, dict):
        bags.append(critical)
        food = critical.get("food_summary")
        if isinstance(food, dict):
            bags.append(food)
    for key in aliases.get(name, (name,)):
        for bag in bags:
            raw = bag.get(key)
            if isinstance(raw, int | float) and not isinstance(raw, bool):
                return float(raw)
    return 0.0


def _risks(state: ColonyState) -> list[GrandRisk]:
    risks: list[GrandRisk] = []
    if state.derived.food_days < 3:
        risks.append(GrandRisk(risk_id="food", title="Food buffer is thin", severity="high"))
    if state.derived.medicine < 3:
        risks.append(GrandRisk(risk_id="medicine", title="Medicine stores are thin", severity="medium"))
    if state.derived.doctor_candidates == 0:
        risks.append(GrandRisk(risk_id="doctor", title="No doctor candidate", severity="high"))
    if state.derived.hostile_presence:
        risks.append(GrandRisk(risk_id="hostiles", title="Hostiles are on the map", severity="medium"))
    if not risks:
        risks.append(GrandRisk(risk_id="baseline", title="No acute strategic risk in the snapshot", severity="low"))
    return risks


def _dlc(
    profile: StrategyProfile,
    state: ColonyState,
) -> tuple[DlcDossier | None, DlcDossier | None, DlcDossier | None, DlcDossier | None]:
    ideology = (
        DlcDossier(enabled=True, summary="Ideology planning is enabled")
        if profile.plan_ideology
        else None
    )
    royalty = (
        DlcDossier(enabled=True, summary="Royalty planning is enabled")
        if profile.plan_royalty
        else None
    )
    biotech = (
        DlcDossier(enabled=True, summary="Biotech planning is enabled")
        if profile.plan_biotech
        else None
    )
    anomaly = (
        DlcDossier(enabled=True, summary="Anomaly planning is enabled")
        if profile.plan_anomaly
        else None
    )
    if state.derived.insectoid_count and anomaly is not None:
        count = state.derived.insectoid_count
        anomaly = anomaly.model_copy(
            update={"summary": f"Anomaly or insect entities observed: {count}"}
        )
    return ideology, royalty, biotech, anomaly


def build_dossier(
    *,
    run_id: str,
    timeline_id: str,
    state: ColonyState,
    profile: StrategyProfile,
    annex: ObservedMapAnnex | None = None,
    previous: GrandStrategySummary | None = None,
    history: StrategicHistoryDossier | None = None,
    commander_history: CommanderHistoryDossier | None = None,
    needle_history: NeedleHistoryDossier | None = None,
    resource_trends: dict[str, ResourceTrend] | None = None,
    major_events: list[MajorEvent] | None = None,
    alert_rows: list[dict[str, Any]] | None = None,
) -> GrandStrategyDossier:
    """Assemble a strict dossier from an already-observed colony snapshot."""
    game_map = analyze_map(state, annex)
    pawns = [row for pawn in state.living() if (row := _pawn(pawn)) is not None]
    trends = resource_trends or {}
    lines: list[ResourceLine] = []
    for name in _RESOURCE_NAMES:
        trend = trends.get(name)
        amount = _amount(state.resources, name)
        if name == "food" and amount == 0:
            amount = state.derived.edible_nutrition
        if name == "medicine" and amount == 0:
            amount = state.derived.medicine
        supply = state.derived.food_days if name == "food" else None
        if trend and trend.days_of_supply is not None:
            supply = trend.days_of_supply
        lines.append(
            ResourceLine(
                name=name,
                amount=amount,
                change_20_day=None if trend is None else trend.change_20_day,
                change_60_day=None if trend is None else trend.change_60_day,
                change_120_day=None if trend is None else trend.change_120_day,
                production_per_day=None if trend is None else trend.production_per_day,
                consumption_per_day=None if trend is None else trend.consumption_per_day,
                days_of_supply=supply,
            )
        )
    ideology, royalty, biotech, anomaly = _dlc(profile, state)
    research = state.research if isinstance(state.research, dict) else {}
    current = _text(research.get("current")) or _text(research.get("project"))
    silver = _amount(state.resources, "silver")
    wealth_raw = state.resources.get("wealth") if isinstance(state.resources, dict) else None
    wealth = float(wealth_raw) if isinstance(wealth_raw, int | float) and not isinstance(wealth_raw, bool) else None
    rainfall = "unobserved" if annex is None or annex.rainfall is None else f"{annex.rainfall:.0f}"
    history_block = history or StrategicHistoryDossier(
        summary=(
            "Focus: current map, characters, and economy; previous doctrine; "
            "last 10 days in detail; 30–60 day aggregates; full-run milestones only "
            "(historical 120-day dumps are retired)."
        ),
        population_trajectory=f"population {state.derived.living_colonists}",
        window_days=10,
    )
    if alert_rows is not None and history_block.alert_history is None:
        from rimplayer.alerts.summaries import build_grand_alert_summary

        grand_alerts = build_grand_alert_summary(alert_rows, end_tick=state.game_tick)
        history_block = history_block.model_copy(
            update={
                "alert_history": AlertHistoryDossier(
                    window_days=grand_alerts.window_days,
                    top_repeated_families=[f"{k}×{c}" for k, c in grand_alerts.top_repeated_families[:8]],
                    critical_incident_counts=grand_alerts.critical_incident_counts,
                    average_duration_ticks=grand_alerts.average_duration_ticks,
                    longest_duration_ticks=grand_alerts.longest_duration_ticks,
                    chronic_problems=grand_alerts.chronic_problems,
                    phase_trends=grand_alerts.phase_trends,
                    summary="; ".join(grand_alerts.summary_lines) or "no alerts in window",
                )
            }
        )
    return GrandStrategyDossier(
        run_id=run_id,
        timeline_id=timeline_id,
        current_tick=state.game_tick,
        colony_day=float(state.day),
        map_id=state.map_id,
        user_personality=profile,
        environment=EnvironmentDossier(
            biome=game_map.biome,
            temperature=game_map.temperature,
            rainfall=rainfall,
            storyteller=state.storyteller or "unobserved",
            difficulty=state.difficulty or "unobserved",
            growing_season=game_map.growing_season,
        ),
        map=game_map,
        pawns=pawns,
        resources=ResourceDossier(lines=lines),
        economy=EconomyDossier(
            summary=f"silver {silver:.0f}; wealth {'unknown' if wealth is None else f'{wealth:.0f}'}",
            wealth=wealth,
            silver=silver,
        ),
        infrastructure=InfrastructureDossier(
            summary=f"{len(state.buildings)} buildings, {state.derived.bed_capacity} beds",
            beds=state.derived.bed_capacity,
            unfinished_critical=state.derived.unfinished_critical_construction,
            buildings=len(state.buildings),
        ),
        food=FoodDossier(
            food_days=state.derived.food_days,
            nutrition=state.derived.edible_nutrition,
            summary=f"{state.derived.food_days:.1f} days of food",
        ),
        medicine=MedicalDossier(
            medicine=state.derived.medicine,
            bleeding=state.derived.bleeding_count,
            doctors=state.derived.doctor_candidates,
            summary=f"medicine {state.derived.medicine:.0f}, doctors {state.derived.doctor_candidates}",
        ),
        power=PowerDossier(
            summary=(
                "power margin unknown"
                if state.derived.power_margin is None
                else f"power margin {state.derived.power_margin:.1f}"
            ),
            margin=state.derived.power_margin,
        ),
        research=ResearchDossier(summary=current or "no active research in the snapshot", current=current),
        defense=DefenseDossier(
            summary=f"{state.derived.combat_capable_colonists} combat-capable, {state.derived.hostile_count} hostiles",
            combat_capable=state.derived.combat_capable_colonists,
            hostile_count=state.derived.hostile_count,
        ),
        diplomacy=DiplomacyDossier(summary="faction goodwill is not in the compact snapshot"),
        ideology=ideology,
        royalty=royalty,
        biotech=biotech,
        anomaly=anomaly,
        strategic_history=history_block,
        commander_history=commander_history or CommanderHistoryDossier(),
        needle_history=needle_history or NeedleHistoryDossier(),
        major_events=list(major_events or []),
        current_risks=_risks(state),
        previous_grand_strategy=previous,
    )
