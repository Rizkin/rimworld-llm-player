"""Needle semantic action registry. Specs only — no RIMAPI writes."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.food_thaw import food_thaw_02_enabled, meal_bill_present, select_meal_bill_table
from rimplayer.models import WORK_TYPE_DEF_NAMES
from rimplayer.planner.state import ToolDefinition

if TYPE_CHECKING:
    from rimplayer.state import ColonyState

# ADR-V2_1-HIERARCHY-THAW-04: Firefighter is owned by the P4 fire reflex; strategic planners
# (Needle, cloud) may never choose it. WORK_TYPE_DEF_NAMES itself stays whole for the reflex and DTO.
STRATEGIC_RESERVED_WORK_TYPES: frozenset[str] = frozenset({"Firefighter"})
STRATEGIC_WORK_TYPE_DEF_NAMES: frozenset[str] = WORK_TYPE_DEF_NAMES - STRATEGIC_RESERVED_WORK_TYPES
FIREFIGHTER_RESERVED = "firefighter_reserved_for_reflex"
# Proposal args that capability_router reads as a work type.
WORK_TYPE_ARG_KEYS: tuple[str, ...] = ("emphasis", "role", "work")
_RESERVED_FOLDED = frozenset(name.casefold() for name in STRATEGIC_RESERVED_WORK_TYPES)

# Routed to set_work_priority.work, which only accepts WorkTypeDef defNames.
_WORK_TYPE_PARAM: dict[str, object] = {"type": "string", "enum": sorted(STRATEGIC_WORK_TYPE_DEF_NAMES)}


def reserved_work_issue(args: Mapping[str, object] | None) -> str | None:
    """Deny-by-default: any work-type arg naming a reserved work type (any case) is rejected."""
    if not args:
        return None
    for key in WORK_TYPE_ARG_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value.strip().casefold() in _RESERVED_FOLDED:
            return FIREFIGHTER_RESERVED
    return None


# ADR-V2_1-HIERARCHY-THAW-05: increase_meal_production is presented to Needle only while
# needle_meal_bill_enabled and food_thaw_02_enabled are both on. Its spec keeps routed=False, so every
# consumer that reads the registry directly (cloud full list, qualification) is unchanged with the flag OFF.
MEAL_BILL_TOOL = "increase_meal_production"
MEAL_BILL_INVALID_ARGS = f"invalid_args:{MEAL_BILL_TOOL}"
MEAL_BILL_NO_TABLE = "meal_bill_no_work_table"
MEAL_BILL_ALREADY_PRESENT = "meal_bill_already_present"
# HIERARCHY-THAW-05 §3.10 (Q2): per-cycle retrieval reason for the meal tool, flag ON only.
MEAL_TRIGGER_FOOD_DAYS_DEFAULT = 3.0
MEAL_TOOL_SHOWN_DOMAIN = "shown:domain"
MEAL_TOOL_SHOWN_FOOD_LOW = "shown:trigger_food_low"
MEAL_TOOL_SHOWN_TABLE = "shown:trigger_table_no_bill"
MEAL_TOOL_HIDDEN_NO_COLONY = "hidden:no_colony_state"
MEAL_TOOL_HIDDEN_NO_SLOT = "hidden:no_slot"
MEAL_TOOL_HIDDEN_PREFIX = "hidden:"
_meal_bill: dict[str, Any] = {"requested": False, "trigger_food_days": MEAL_TRIGGER_FOOD_DAYS_DEFAULT}


def meal_bill_requested(settings: Any) -> bool:
    return bool(getattr(settings, "needle_meal_bill_enabled", False))


def meal_bill_effective(settings: Any) -> bool:
    return meal_bill_requested(settings) and bool(getattr(settings, "food_thaw_02_enabled", False))


def set_needle_meal_bill_enabled(enabled: bool) -> None:
    _meal_bill["requested"] = bool(enabled)


def set_meal_bill_trigger_food_days(days: float) -> None:
    _meal_bill["trigger_food_days"] = float(days)


def meal_bill_trigger_food_days() -> float:
    return float(_meal_bill["trigger_food_days"])


def meal_bill_tool_exposed() -> bool:
    """Process-wide: the router's table selector and recipe allowlist exist only under food_thaw_02."""
    return bool(_meal_bill["requested"]) and food_thaw_02_enabled()


def meal_bill_issue(args: Mapping[str, object] | None, state: ColonyState) -> str | None:
    """Deny-by-default: no arguments at all, and the controller must be able to add exactly one bill now."""
    if args:
        return MEAL_BILL_INVALID_ARGS
    if meal_bill_present(state):
        return MEAL_BILL_ALREADY_PRESENT
    if select_meal_bill_table(state) is None:
        return MEAL_BILL_NO_TABLE
    return None


class ToolRisk(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class SemanticToolSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    domain: str
    risk: ToolRisk = ToolRisk.LOW
    requires: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    commander_constraints: list[str] = Field(default_factory=list)
    relevant_metrics: list[str] = Field(default_factory=list)
    parameters: dict[str, object] = Field(default_factory=dict)
    routed: bool = False
    legacy: bool = False


def _spec(
    name: str,
    description: str,
    domain: str,
    *,
    risk: ToolRisk = ToolRisk.LOW,
    requires: list[str] | None = None,
    conflicts: list[str] | None = None,
    commander_constraints: list[str] | None = None,
    relevant_metrics: list[str] | None = None,
    parameters: dict[str, object] | None = None,
    routed: bool = False,
    legacy: bool = False,
) -> SemanticToolSpec:
    return SemanticToolSpec(
        name=name,
        description=description,
        domain=domain,
        risk=risk,
        requires=list(requires or []),
        conflicts=list(conflicts or []),
        commander_constraints=list(commander_constraints or []),
        relevant_metrics=list(relevant_metrics or []),
        parameters=dict(parameters or {}),
        routed=routed,
        legacy=legacy,
    )


# Target vocabulary from Needle expressiveness design. Food/Labour/Meta are routed;
# other domains are registered for filtered retrieval and stubbed at the capability router.
SEMANTIC_REGISTRY: tuple[SemanticToolSpec, ...] = (
    # --- Food (routed; splits the old raise_food_buffer / prioritize_food_infrastructure) ---
    _spec(
        "expand_crops",
        "Expand growing area for food crops.",
        "FOOD",
        risk=ToolRisk.LOW,
        requires=["farming_possible", "grower_available"],
        conflicts=["active_major_threat"],
        commander_constraints=["farming_allowed"],
        relevant_metrics=["food_days", "crop_food_projection", "grower_candidates"],
        parameters={"priority": {"type": "string"}, "expansion": {"type": "string"}, "crop_bias": {"type": "string"}},
        routed=True,
    ),
    _spec(
        "change_crop_mix",
        "Shift crop selection toward faster or safer food yield.",
        "FOOD",
        risk=ToolRisk.LOW,
        requires=["farming_possible", "existing_growing_zone"],
        relevant_metrics=["food_days", "temperature"],
        parameters={"crop_bias": {"type": "string"}},
        routed=True,
    ),
    _spec(
        "increase_meal_production",
        "Raise cooked-meal throughput when raw food outpaces cooking.",
        "FOOD",
        risk=ToolRisk.LOW,
        requires=["cook_available"],
        relevant_metrics=["food_days", "meals", "cook_candidates"],
        # Hidden until bill_add allowlist accepts building_id (C-10 / CAPABILITY_MATRIX).
        routed=False,
    ),
    _spec(
        "start_hunting",
        "Hunt nearby safe wildlife for food.",
        "FOOD",
        risk=ToolRisk.MEDIUM,
        requires=["huntable_animals", "capable_hunter"],
        conflicts=["active_major_threat"],
        commander_constraints=["hunting_allowed"],
        relevant_metrics=["food_days", "wildlife_count", "hunter_count"],
        routed=True,
    ),
    _spec(
        "reduce_food_consumption_pressure",
        "Ease food demand without expanding production.",
        "FOOD",
        risk=ToolRisk.LOW,
        relevant_metrics=["food_days", "population"],
        routed=True,
    ),
    _spec(
        "increase_food_stockpile",
        "Improve food storage and hauling into stockpiles.",
        "FOOD",
        risk=ToolRisk.LOW,
        relevant_metrics=["food_days", "accessible_food_stacks"],
        routed=True,
    ),
    _spec(
        "protect_food_supply",
        "Secure accessible food and reduce spoilage or forbid risk.",
        "FOOD",
        risk=ToolRisk.LOW,
        relevant_metrics=["food_days", "forbidden_food_stacks"],
        routed=True,
    ),
    # --- Labour (routed) ---
    _spec(
        "rebalance_work",
        "Rebalance colony work priorities toward scarce needs.",
        "LABOUR",
        risk=ToolRisk.LOW,
        relevant_metrics=["population", "food_days", "construction_backlog"],
        parameters={"emphasis": _WORK_TYPE_PARAM},
        routed=True,
    ),
    _spec(
        "protect_critical_specialist",
        "Keep a scarce specialist off low-value busywork.",
        "LABOUR",
        risk=ToolRisk.LOW,
        requires=["living_colonists"],
        relevant_metrics=["population", "cook_candidates", "doctor_candidates"],
        routed=True,
    ),
    _spec(
        "assign_backup_role",
        "Assign a backup colonist to a scarce work family.",
        "LABOUR",
        risk=ToolRisk.LOW,
        requires=["living_colonists"],
        relevant_metrics=["population"],
        parameters={"role": _WORK_TYPE_PARAM},
        routed=True,
    ),
    _spec(
        "reduce_low_value_work",
        "Drop low-value work so critical labour can finish.",
        "LABOUR",
        risk=ToolRisk.LOW,
        relevant_metrics=["construction_backlog", "food_days"],
        routed=True,
    ),
    _spec(
        "increase_hauling",
        "Raise hauling priority for logistics and stockpiles.",
        "LABOUR",
        risk=ToolRisk.LOW,
        relevant_metrics=["accessible_food_stacks", "construction_backlog"],
        routed=True,
    ),
    _spec(
        "increase_cleaning",
        "Raise cleaning priority to reduce filth and mood risk.",
        "LABOUR",
        risk=ToolRisk.LOW,
        relevant_metrics=["mood_risks"],
        routed=True,
    ),
    # --- Meta (always candidates when tools are offered) ---
    _spec(
        "hold_current_plan",
        "Keep the current plan; take no new operational action.",
        "META",
        risk=ToolRisk.LOW,
        relevant_metrics=[],
        routed=True,
    ),
    _spec(
        "mark_objective_blocked",
        "Mark the active operational objective blocked; do not force a bad action.",
        "META",
        risk=ToolRisk.LOW,
        routed=True,
    ),
    _spec(
        "request_strategic_review",
        "Ask the Commander for an early strategic review. Does not change the game.",
        "META",
        risk=ToolRisk.LOW,
        routed=True,
    ),
    _spec(
        "request_grand_review",
        "Ask for an early Grand Strategist doctrine review. Does not change the game.",
        "META",
        risk=ToolRisk.LOW,
        routed=True,
    ),
    # --- Medical (stub) ---
    _spec(
        "prioritize_treatment",
        "Focus doctors on active treatment.",
        "MEDICAL",
        risk=ToolRisk.MEDIUM,
        relevant_metrics=["bleed", "downed"],
    ),
    _spec(
        "increase_doctor_coverage",
        "Raise doctor labour coverage.",
        "MEDICAL",
        relevant_metrics=["doctor_candidates"],
    ),
    _spec("improve_medical_beds", "Improve medical bed capacity or quality.", "MEDICAL"),
    _spec(
        "conserve_medicine",
        "Conserve medicine for high-priority patients.",
        "MEDICAL",
        relevant_metrics=["medicine"],
    ),
    _spec("isolate_medical_risk", "Isolate infection or medical risk.", "MEDICAL", risk=ToolRisk.MEDIUM),
    _spec("reduce_patient_workload", "Reduce non-essential work for recovering patients.", "MEDICAL"),
    # --- Construction / Shelter (stub) ---
    _spec("expand_shelter", "Expand enclosed shelter.", "SHELTER", relevant_metrics=["temp", "backlog"]),
    _spec("build_bed_capacity", "Add colonist bed capacity.", "SHELTER", relevant_metrics=["pop"]),
    _spec("improve_storage", "Improve storage capacity or layout.", "SHELTER"),
    _spec("improve_workshop", "Improve workshop capacity.", "PRODUCTION"),
    _spec("improve_hospital", "Improve hospital facilities.", "MEDICAL"),
    _spec(
        "reduce_construction_scope",
        "Shrink construction scope until floors stabilize.",
        "SHELTER",
        relevant_metrics=["backlog"],
    ),
    _spec("prioritize_repairs", "Prioritize repairs over new builds.", "SHELTER"),
    # --- Defense (stub) ---
    _spec(
        "strengthen_defense",
        "Strengthen colony defenses.",
        "DEFENSE",
        risk=ToolRisk.MEDIUM,
        conflicts=["active_major_threat"],
        relevant_metrics=["hostiles", "combat"],
    ),
    _spec(
        "improve_firing_positions",
        "Improve firing positions and cover.",
        "DEFENSE",
        risk=ToolRisk.MEDIUM,
        parameters={"emphasis": {"type": "string"}},
    ),
    _spec("create_fallback_position", "Prepare a fallback defensive position.", "DEFENSE", risk=ToolRisk.MEDIUM),
    _spec("increase_weapon_readiness", "Improve weapon readiness.", "DEFENSE"),
    _spec("prioritize_armor", "Prioritize armor or protective apparel.", "DEFENSE"),
    _spec("reduce_exposure", "Reduce colonist exposure during threats.", "DEFENSE", risk=ToolRisk.HIGH),
    _spec("prepare_for_threat", "Prepare for an approaching threat.", "DEFENSE", risk=ToolRisk.MEDIUM),
    # --- Power (stub) ---
    _spec("increase_generation", "Increase power generation.", "POWER", relevant_metrics=["power"]),
    _spec("increase_storage", "Increase power storage.", "POWER", relevant_metrics=["power"]),
    _spec("reduce_power_load", "Reduce non-essential power load.", "POWER", relevant_metrics=["power"]),
    _spec("add_power_redundancy", "Add power redundancy.", "POWER"),
    _spec(
        "prioritize_power_repairs",
        "Prioritize power infrastructure repairs.",
        "POWER",
        relevant_metrics=["power"],
    ),
    # --- Research (stub + one legacy routed path) ---
    _spec(
        "change_research_priority",
        "Change the current research project.",
        "RESEARCH",
        parameters={"project": {"type": "string"}},
        relevant_metrics=["project"],
        routed=True,
    ),
    _spec("accelerate_current_research", "Accelerate progress on the current research.", "RESEARCH"),
    _spec("prioritize_survival_tech", "Prioritize survival research.", "RESEARCH", routed=True),
    _spec("prioritize_industry_tech", "Prioritize industry research.", "RESEARCH"),
    _spec("prioritize_military_tech", "Prioritize military research.", "RESEARCH"),
    # --- Production (stub) ---
    _spec("increase_component_production", "Increase component production.", "PRODUCTION"),
    _spec("increase_weapon_production", "Increase weapon production.", "PRODUCTION"),
    _spec("increase_apparel_production", "Increase apparel production.", "PRODUCTION"),
    _spec(
        "increase_material_processing",
        "Increase material processing.",
        "PRODUCTION",
        relevant_metrics=["wood"],
    ),
    _spec(
        "reduce_production_backlog",
        "Reduce production backlog.",
        "PRODUCTION",
        relevant_metrics=["backlog"],
    ),
    # --- Population / Recruitment (stub) ---
    _spec("prepare_recruitment", "Prepare for recruitment.", "RECRUITMENT"),
    _spec(
        "pause_recruitment",
        "Pause recruitment until floors stabilize.",
        "RECRUITMENT",
        relevant_metrics=["food_days", "pop"],
    ),
    _spec("prioritize_candidate", "Prioritize a recruitment candidate.", "RECRUITMENT"),
    _spec("improve_prisoner_conditions", "Improve prisoner conditions.", "RECRUITMENT"),
    _spec(
        "release_low_value_prisoner",
        "Release a low-value prisoner.",
        "RECRUITMENT",
        risk=ToolRisk.MEDIUM,
    ),
    _spec("protect_key_pawn", "Protect a key colonist from risk.", "RECRUITMENT"),
    # --- Mood (stub) ---
    _spec(
        "reduce_work_pressure",
        "Reduce work pressure to protect mood.",
        "MOOD",
        relevant_metrics=["mood_risks"],
    ),
    _spec("improve_recreation", "Improve recreation options.", "MOOD"),
    _spec("improve_sleep_conditions", "Improve sleep conditions.", "MOOD"),
    _spec("improve_dining", "Improve dining quality or space.", "MOOD"),
    _spec("address_urgent_mood_risk", "Address an urgent mood risk.", "MOOD", risk=ToolRisk.MEDIUM),
    # --- Trade (stub) ---
    _spec("prepare_trade_goods", "Prepare goods for trade.", "TRADE"),
    _spec("preserve_silver", "Preserve silver for critical purchases.", "TRADE"),
    _spec("prioritize_resource_purchase", "Prioritize buying missing resources.", "TRADE"),
    _spec("prioritize_equipment_purchase", "Prioritize buying equipment.", "TRADE"),
    _spec("liquidate_surplus", "Sell surplus goods.", "TRADE"),
    # --- Royalty / Ideology / Biotech / Anomaly (stub) ---
    _spec("advance_royalty_goal", "Advance the active royalty goal.", "ROYALTY"),
    _spec("prepare_royal_requirements", "Prepare royal title requirements.", "ROYALTY"),
    _spec("prioritize_psycast_development", "Prioritize psycast development.", "ROYALTY"),
    _spec("prepare_ritual", "Prepare an ideology ritual.", "IDEOLOGY"),
    _spec("resolve_ideology_pressure", "Resolve ideology pressure.", "IDEOLOGY"),
    _spec("improve_ideology_facilities", "Improve ideology facilities.", "IDEOLOGY"),
    _spec("advance_mechanitor_goal", "Advance mechanitor goals.", "BIOTECH"),
    _spec("improve_mech_capacity", "Improve mechanoid capacity.", "BIOTECH"),
    _spec("advance_gene_goal", "Advance gene goals.", "BIOTECH"),
    _spec("prepare_biotech_infrastructure", "Prepare biotech infrastructure.", "BIOTECH"),
    _spec("increase_containment", "Increase anomaly containment.", "ANOMALY", risk=ToolRisk.HIGH),
    _spec("reduce_anomaly_risk", "Reduce anomaly risk.", "ANOMALY", risk=ToolRisk.HIGH),
    _spec("advance_anomaly_research", "Advance anomaly research.", "ANOMALY"),
    _spec("prepare_anomaly_response", "Prepare anomaly response.", "ANOMALY", risk=ToolRisk.HIGH),
    # --- Legacy Gate-7 tools (kept legal; never presented — one concept = one name) ---
    _spec(
        "choose_research_goal",
        "Select a survival-relevant research project by defName.",
        "RESEARCH",
        parameters={"project": {"type": "string"}},
        legacy=True,
    ),
    _spec(
        "set_expansion_posture",
        "Expand, hold, or contract.",
        "SHELTER",
        legacy=True,
        parameters={"posture": {"type": "string"}},
    ),
    _spec(
        "set_labour_emphasis",
        "Shift labour toward a work family.",
        "LABOUR",
        legacy=True,
        parameters={"work": _WORK_TYPE_PARAM},
    ),
    _spec(
        "set_food_buffer_target",
        "Set food-days buffer target (underspecified; prefer expand_crops / increase_meal_production).",
        "FOOD",
        legacy=True,
        parameters={"days": {"type": "number"}},
    ),
    _spec("prioritize_defenses", "Prioritize defensive construction.", "DEFENSE", legacy=True),
    _spec("prioritize_power", "Prioritize power infrastructure.", "POWER", legacy=True),
    _spec(
        "prioritize_temperature_control",
        "Prioritize heat or cold protection.",
        "SHELTER",
        legacy=True,
    ),
    _spec(
        "prioritize_food_infrastructure",
        "Prioritize farms, kitchens, and storage (legacy; prefer split food tools).",
        "FOOD",
        legacy=True,
    ),
    _spec(
        "prioritize_base_expansion",
        "Prioritize rooms and production.",
        "SHELTER",
        legacy=True,
    ),
    _spec("delay_expansion", "Delay expansion until floors are stable.", "SHELTER", legacy=True),
    _spec(
        "set_risk_posture",
        "Conservative, balanced, or aggressive.",
        "GENERAL",
        legacy=True,
        parameters={"posture": {"type": "string"}},
    ),
)

_BY_NAME: dict[str, SemanticToolSpec] = {item.name: item for item in SEMANTIC_REGISTRY}

# ADR-V2_1-NEEDLE-SCHEMA-01 §4.1. Kept outside SEMANTIC_REGISTRY so registry counts, retrieval and the
# flag-OFF catalogue never include it. Never routed unexpanded: the controller replaces it with an
# existing routed proposal (planner.commitment_slots).
ADVANCE_COMMITMENT_TOOL = "advance_commitment"
COMMITMENT_SLOT_TOKENS: tuple[str, ...] = ("T1", "T2", "T3")
ADVANCE_COMMITMENT_SPEC = _spec(
    ADVANCE_COMMITMENT_TOOL,
    "Act on the target listed as T<n> in this cycle's context.",
    "STRATEGY",
    risk=ToolRisk.LOW,
    parameters={"target": {"type": "string", "enum": list(COMMITMENT_SLOT_TOKENS)}},
    routed=True,
)


def registry_size() -> int:
    return len(SEMANTIC_REGISTRY)


def get_tool(name: str) -> SemanticToolSpec | None:
    if name == ADVANCE_COMMITMENT_TOOL:
        return ADVANCE_COMMITMENT_SPEC
    return _BY_NAME.get(name)


def all_tool_names() -> list[str]:
    return [item.name for item in SEMANTIC_REGISTRY]


def is_presented_eligible(spec: SemanticToolSpec) -> bool:
    """True when Needle may be offered the tool (routed + complete capability path)."""
    if spec.name == MEAL_BILL_TOOL and meal_bill_tool_exposed():
        return True
    return bool(spec.routed)


def presented_eligible_specs() -> list[SemanticToolSpec]:
    return [item for item in SEMANTIC_REGISTRY if is_presented_eligible(item)]


def presented_eligible_count() -> int:
    return sum(1 for item in SEMANTIC_REGISTRY if is_presented_eligible(item))


def presented_eligible_names() -> list[str]:
    return [item.name for item in presented_eligible_specs()]


def specs_for_domain(domain: str) -> list[SemanticToolSpec]:
    return [item for item in SEMANTIC_REGISTRY if item.domain == domain]


def to_tool_definition(spec: SemanticToolSpec) -> ToolDefinition:
    return ToolDefinition(name=spec.name, description=spec.description, parameters=dict(spec.parameters))


def tool_definitions(names: list[str] | None = None) -> list[ToolDefinition]:
    if names is None:
        return [to_tool_definition(item) for item in SEMANTIC_REGISTRY]
    found: list[ToolDefinition] = []
    for name in names:
        spec = _BY_NAME.get(name)
        if spec is not None:
            found.append(to_tool_definition(spec))
    return found


def needle_catalogue_definitions(*, commitment_schema: bool = False, meal_bill: bool = False) -> list[ToolDefinition]:
    """Native Needle tools= catalogue: routed specs only, never unrouted stubs.

    ``commitment_schema`` appends ``advance_commitment``; ``meal_bill`` keeps ``increase_meal_production`` at
    its registry position. Pass each only when its flag is effective; the result never reads process state.
    """
    tools = [
        to_tool_definition(item)
        for item in SEMANTIC_REGISTRY
        if item.routed or (meal_bill and item.name == MEAL_BILL_TOOL)
    ]
    if commitment_schema:
        tools.append(to_tool_definition(ADVANCE_COMMITMENT_SPEC))
    return tools
