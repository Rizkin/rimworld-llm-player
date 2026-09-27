"""Python ObjectiveKind catalog. Evidence may change; ids never come from free text."""

from __future__ import annotations

from enum import StrEnum

from rimplayer.council.models import GuardianId, Severity


class ObjectiveKind(StrEnum):
    """Stable catalog kinds. Catalog id = kind value (dotted path)."""

    FOOD_RESERVE_RAISE = "food.reserve.raise"
    FOOD_MEALS_SECURE = "food.meals.secure"
    MED_TEND_WOUNDED = "med.tend.wounded"
    MED_RESERVE_HOLD = "med.reserve.hold"
    DEF_PERIMETER_HOLD = "def.perimeter.hold"
    DEF_DRAFT_READY = "def.draft.ready"
    SHELTER_BEDS_COVER = "shelter.beds.cover"
    SHELTER_CRITICAL_FINISH = "shelter.critical.finish"
    POP_WORKFORCE_PRESERVE = "pop.workforce.preserve"
    POP_RECRUIT_FREEZE = "pop.recruit.freeze"
    POWER_MARGIN_RESTORE = "power.margin.restore"
    POWER_BATTERY_PROTECT = "power.battery.protect"
    RES_STEEL_TRACK = "res.steel.track"
    RES_COMPONENTS_TRACK = "res.components.track"
    TECH_CONTINUE = "tech.research.continue"
    TECH_DEFER = "tech.research.defer"
    WORLD_DIPLOMACY_HOLD = "world.diplomacy.hold"
    PROSPERITY_DEFER = "prosperity.defer"
    COMBAT_CAPACITY_HOLD = "combat.capacity.hold"
    BASELINE_FOOD = "baseline.food"
    BASELINE_MED = "baseline.med"
    BASELINE_SHELTER = "baseline.shelter"


class ObjectiveSpec:
    __slots__ = ("kind", "title", "description", "guardian_id", "metric_name", "default_target")

    def __init__(
        self,
        kind: ObjectiveKind,
        *,
        title: str,
        description: str,
        guardian_id: GuardianId,
        metric_name: str,
        default_target: float | None = None,
    ) -> None:
        self.kind = kind
        self.title = title
        self.description = description
        self.guardian_id = guardian_id
        self.metric_name = metric_name
        self.default_target = default_target


OBJECTIVE_CATALOG: dict[ObjectiveKind, ObjectiveSpec] = {
    ObjectiveKind.FOOD_RESERVE_RAISE: ObjectiveSpec(
        ObjectiveKind.FOOD_RESERVE_RAISE,
        title="Raise food reserve",
        description="Increase multi-day food buffer before expansion.",
        guardian_id=GuardianId.FOOD_AGRICULTURE,
        metric_name="food_days",
        default_target=5.0,
    ),
    ObjectiveKind.FOOD_MEALS_SECURE: ObjectiveSpec(
        ObjectiveKind.FOOD_MEALS_SECURE,
        title="Secure meal production",
        description="Keep cooking capacity covering living colonists.",
        guardian_id=GuardianId.FOOD_AGRICULTURE,
        metric_name="cooking_capacity",
    ),
    ObjectiveKind.MED_TEND_WOUNDED: ObjectiveSpec(
        ObjectiveKind.MED_TEND_WOUNDED,
        title="Tend wounded",
        description="Stabilize bleeding and critical injuries.",
        guardian_id=GuardianId.MEDICAL_HEALTH,
        metric_name="bleeding",
        default_target=0.0,
    ),
    ObjectiveKind.MED_RESERVE_HOLD: ObjectiveSpec(
        ObjectiveKind.MED_RESERVE_HOLD,
        title="Hold medicine reserve",
        description="Keep medicine available for emergency tending.",
        guardian_id=GuardianId.MEDICAL_HEALTH,
        metric_name="medicine_reserve",
        default_target=2.0,
    ),
    ObjectiveKind.DEF_PERIMETER_HOLD: ObjectiveSpec(
        ObjectiveKind.DEF_PERIMETER_HOLD,
        title="Hold perimeter",
        description="Maintain defensive posture under hostile pressure.",
        guardian_id=GuardianId.HOSTILE_DEFENSE,
        metric_name="hostile_count",
    ),
    ObjectiveKind.DEF_DRAFT_READY: ObjectiveSpec(
        ObjectiveKind.DEF_DRAFT_READY,
        title="Keep draft-capable colonists ready",
        description="Preserve combat-capable workforce for raids.",
        guardian_id=GuardianId.HOSTILE_DEFENSE,
        metric_name="combat_capable",
    ),
    ObjectiveKind.SHELTER_BEDS_COVER: ObjectiveSpec(
        ObjectiveKind.SHELTER_BEDS_COVER,
        title="Cover colonists with beds",
        description="Roofed beds must cover living colonists.",
        guardian_id=GuardianId.ENVIRONMENT_SHELTER,
        metric_name="beds",
    ),
    ObjectiveKind.SHELTER_CRITICAL_FINISH: ObjectiveSpec(
        ObjectiveKind.SHELTER_CRITICAL_FINISH,
        title="Finish critical builds",
        description="Complete unfinished critical construction.",
        guardian_id=GuardianId.ENVIRONMENT_SHELTER,
        metric_name="unfinished_critical",
        default_target=0.0,
    ),
    ObjectiveKind.POP_WORKFORCE_PRESERVE: ObjectiveSpec(
        ObjectiveKind.POP_WORKFORCE_PRESERVE,
        title="Preserve workforce",
        description="Avoid irreversible workforce loss.",
        guardian_id=GuardianId.POPULATION_WORKFORCE,
        metric_name="population_count",
    ),
    ObjectiveKind.POP_RECRUIT_FREEZE: ObjectiveSpec(
        ObjectiveKind.POP_RECRUIT_FREEZE,
        title="Freeze recruitment",
        description="Do not expand population under survival pressure.",
        guardian_id=GuardianId.POPULATION_WORKFORCE,
        metric_name="population_count",
    ),
    ObjectiveKind.POWER_MARGIN_RESTORE: ObjectiveSpec(
        ObjectiveKind.POWER_MARGIN_RESTORE,
        title="Restore power margin",
        description="Return power margin to non-negative.",
        guardian_id=GuardianId.POWER_INFRASTRUCTURE,
        metric_name="power_margin",
        default_target=0.0,
    ),
    ObjectiveKind.POWER_BATTERY_PROTECT: ObjectiveSpec(
        ObjectiveKind.POWER_BATTERY_PROTECT,
        title="Protect batteries",
        description="Protect stored power and critical circuits.",
        guardian_id=GuardianId.POWER_INFRASTRUCTURE,
        metric_name="power_margin",
    ),
    ObjectiveKind.RES_STEEL_TRACK: ObjectiveSpec(
        ObjectiveKind.RES_STEEL_TRACK,
        title="Track steel scarcity",
        description="Do not invent unknown steel stock; conserve known scarce steel.",
        guardian_id=GuardianId.RESOURCES_LOGISTICS,
        metric_name="steel",
    ),
    ObjectiveKind.RES_COMPONENTS_TRACK: ObjectiveSpec(
        ObjectiveKind.RES_COMPONENTS_TRACK,
        title="Track components scarcity",
        description="Conserve industrial components when scarce.",
        guardian_id=GuardianId.RESOURCES_LOGISTICS,
        metric_name="components",
    ),
    ObjectiveKind.TECH_CONTINUE: ObjectiveSpec(
        ObjectiveKind.TECH_CONTINUE,
        title="Continue active research",
        description="Keep current research progressing when survival allows.",
        guardian_id=GuardianId.TECHNOLOGY_RESEARCH,
        metric_name="research",
    ),
    ObjectiveKind.TECH_DEFER: ObjectiveSpec(
        ObjectiveKind.TECH_DEFER,
        title="Defer new research",
        description="Defer research starts until survival buffers recover.",
        guardian_id=GuardianId.TECHNOLOGY_RESEARCH,
        metric_name="research",
    ),
    ObjectiveKind.WORLD_DIPLOMACY_HOLD: ObjectiveSpec(
        ObjectiveKind.WORLD_DIPLOMACY_HOLD,
        title="Hold diplomacy gambles",
        description="Avoid hostile diplomacy gambles under pressure.",
        guardian_id=GuardianId.WORLD_DIPLOMACY,
        metric_name="factions",
    ),
    ObjectiveKind.PROSPERITY_DEFER: ObjectiveSpec(
        ObjectiveKind.PROSPERITY_DEFER,
        title="Defer prosperity projects",
        description="Yield wealth projects to higher-severity guardians.",
        guardian_id=GuardianId.PROSPERITY_DEVELOPMENT,
        metric_name="wealth",
    ),
    ObjectiveKind.COMBAT_CAPACITY_HOLD: ObjectiveSpec(
        ObjectiveKind.COMBAT_CAPACITY_HOLD,
        title="Hold combat capacity",
        description="Preserve known combat capacity domain.",
        guardian_id=GuardianId.HOSTILE_DEFENSE,
        metric_name="combat_capacity",
    ),
    ObjectiveKind.BASELINE_FOOD: ObjectiveSpec(
        ObjectiveKind.BASELINE_FOOD,
        title="Food buffer",
        description="Hold a multi-day food reserve.",
        guardian_id=GuardianId.FOOD_AGRICULTURE,
        metric_name="food_days",
        default_target=5.0,
    ),
    ObjectiveKind.BASELINE_MED: ObjectiveSpec(
        ObjectiveKind.BASELINE_MED,
        title="Medicine buffer",
        description="Keep medicine available for tending.",
        guardian_id=GuardianId.MEDICAL_HEALTH,
        metric_name="medicine_reserve",
        default_target=2.0,
    ),
    ObjectiveKind.BASELINE_SHELTER: ObjectiveSpec(
        ObjectiveKind.BASELINE_SHELTER,
        title="Shelter",
        description="Keep roofed beds for living colonists.",
        guardian_id=GuardianId.ENVIRONMENT_SHELTER,
        metric_name="beds",
        default_target=1.0,
    ),
}

CATALOG_BY_ID: dict[str, ObjectiveSpec] = {spec.kind.value: spec for spec in OBJECTIVE_CATALOG.values()}


def is_catalog_id(objective_id: str) -> bool:
    return objective_id in CATALOG_BY_ID


def catalog_spec(objective_id: str) -> ObjectiveSpec:
    try:
        return CATALOG_BY_ID[objective_id]
    except KeyError as exc:
        raise KeyError(f"unknown catalog objective_id: {objective_id}") from exc


def severity_for_kind(kind: ObjectiveKind, *, snapshot_severity: Severity) -> Severity:
    """Candidates inherit analyst severity; catalog does not invent a second severity ladder."""
    del kind
    return snapshot_severity
