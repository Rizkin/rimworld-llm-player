"""Filter semantic tools before Needle sees them. No RIMAPI writes."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.food_thaw import meal_bill_present, select_meal_bill_table
from rimplayer.planner.semantic_registry import (
    MEAL_BILL_TOOL,
    MEAL_TOOL_HIDDEN_NO_COLONY,
    MEAL_TOOL_HIDDEN_NO_SLOT,
    MEAL_TOOL_HIDDEN_PREFIX,
    MEAL_TOOL_SHOWN_DOMAIN,
    MEAL_TOOL_SHOWN_FOOD_LOW,
    MEAL_TOOL_SHOWN_TABLE,
    SEMANTIC_REGISTRY,
    SemanticToolSpec,
    get_tool,
    is_presented_eligible,
    meal_bill_tool_exposed,
    meal_bill_trigger_food_days,
    to_tool_definition,
)
from rimplayer.planner.state import PlannerObservation, ToolDefinition
from rimplayer.state import ColonyState
from rimplayer.strategy.needle_context import OperationalDomain, score_primary_domain

NORMAL_MIN = 4
NORMAL_MAX = 8
COMPLEX_MAX = 10
ALWAYS_META = ("hold_current_plan",)
PREFERRED_META = ("mark_objective_blocked", "request_strategic_review", "request_grand_review")

_SECONDARY: dict[str, tuple[str, ...]] = {
    "FOOD": ("LABOUR", "PRODUCTION"),
    "MEDICAL": ("LABOUR", "MOOD", "SHELTER"),
    "DEFENSE": ("LABOUR", "PRODUCTION"),
    "SHELTER": ("LABOUR", "POWER"),
    "POWER": ("SHELTER", "LABOUR"),
    "LABOUR": ("FOOD", "PRODUCTION"),
    "RESEARCH": ("LABOUR",),
    "PRODUCTION": ("LABOUR", "FOOD", "SHELTER"),
    "MOOD": ("LABOUR",),
    "RECRUITMENT": ("FOOD", "MOOD"),
    "TRADE": ("PRODUCTION", "FOOD"),
    "GENERAL": ("FOOD", "LABOUR", "RESEARCH"),
}


class ToolRetrievalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str
    secondary_domains: list[str] = Field(default_factory=list)
    candidates: list[SemanticToolSpec] = Field(default_factory=list)
    stripped: list[str] = Field(default_factory=list)
    complex_call: bool = False
    # HIERARCHY-THAW-05 §3.10: None while the meal flag is not effective.
    meal_tool_reason: str | None = None

    @property
    def names(self) -> list[str]:
        return [item.name for item in self.candidates]

    def as_tool_definitions(self) -> list[ToolDefinition]:
        return [to_tool_definition(item) for item in self.candidates]


def secondary_domains(primary: str | OperationalDomain) -> list[str]:
    key = primary.value if isinstance(primary, OperationalDomain) else str(primary)
    return list(_SECONDARY.get(key, ("LABOUR",)))


def retrieve_semantic_tools(
    observation: PlannerObservation,
    *,
    domain: OperationalDomain | str | None = None,
    colony: ColonyState | None = None,
    commander_policy: list[str] | None = None,
    complex_call: bool | None = None,
    max_tools: int | None = None,
) -> ToolRetrievalResult:
    """Registry → presented-eligible → domain → precondition → policy → bounded set.

    Unrouted tools stay in SEMANTIC_REGISTRY but never enter Needle candidates.
    """
    primary = _domain(domain, observation)
    secondary = secondary_domains(primary)
    complex = bool(complex_call) if complex_call is not None else _is_complex(observation, colony)
    limit = max_tools if max_tools is not None else (COMPLEX_MAX if complex else NORMAL_MAX)
    limit = max(NORMAL_MIN, min(limit, COMPLEX_MAX))

    facts = _facts(observation, colony)
    policy = {item.strip().lower() for item in (commander_policy or []) if item.strip()}
    policy.update(_policy_from_constraints(observation.hard_constraints))

    stripped: list[str] = []
    domain_pool: list[SemanticToolSpec] = []
    for item in SEMANTIC_REGISTRY:
        if not (
            item.domain == primary.value
            or item.domain in secondary
            or item.domain == "META"
            or item.domain == "GENERAL"
        ):
            continue
        if not is_presented_eligible(item):
            stripped.append(f"{item.name}:unrouted")
            continue
        domain_pool.append(item)

    eligible: list[SemanticToolSpec] = []
    for item in domain_pool:
        reason = _strip_reason(item, facts, policy)
        if reason:
            stripped.append(f"{item.name}:{reason}")
            continue
        eligible.append(item)

    ranked = sorted(eligible, key=lambda item: (-_score(item, primary, secondary, facts), item.legacy, item.name))
    selected: list[SemanticToolSpec] = []
    selected_names: set[str] = set()

    def _add(spec: SemanticToolSpec) -> None:
        if not is_presented_eligible(spec):
            return
        if spec.name in selected_names:
            return
        if len(selected) >= limit:
            return
        selected.append(spec)
        selected_names.add(spec.name)

    def _ensure(name: str, *, displace_non_meta: bool = True) -> None:
        if name in selected_names:
            return
        meta = get_tool(name)
        if meta is None or not is_presented_eligible(meta):
            return
        if _strip_reason(meta, facts, policy) and name not in ALWAYS_META:
            return
        if len(selected) < limit:
            selected.append(meta)
            selected_names.add(meta.name)
            return
        if not displace_non_meta:
            return
        for idx in range(len(selected) - 1, -1, -1):
            current = selected[idx]
            if current.domain == "META" or current.name in ALWAYS_META:
                continue
            if current.name in ("mark_objective_blocked", "request_strategic_review"):
                continue
            selected.pop(idx)
            selected_names.discard(current.name)
            selected.append(meta)
            selected_names.add(meta.name)
            return

    # Always reserve hold; leave room for preferred meta so domain fill cannot squeeze them out.
    for name in ALWAYS_META:
        _ensure(name, displace_non_meta=True)

    preferred_slots = sum(
        1
        for name in ("mark_objective_blocked", "request_strategic_review")
        if (spec := get_tool(name)) is not None and is_presented_eligible(spec)
    )
    domain_budget = max(1, limit - len(selected_names) - preferred_slots)

    for item in ranked:
        if item.domain == "META":
            continue
        if len([c for c in selected if c.domain != "META"]) >= domain_budget:
            break
        # Prefer expanded Food vocabulary over underspecified legacy food tools.
        if (
            item.legacy
            and item.domain == "FOOD"
            and any(peer.domain == "FOOD" and not peer.legacy for peer in ranked)
        ):
            continue
        _add(item)

    for name in ("mark_objective_blocked", "request_strategic_review"):
        _ensure(name, displace_non_meta=True)
    for name in PREFERRED_META:
        if name in ("mark_objective_blocked", "request_strategic_review"):
            continue
        _add_meta = get_tool(name)
        if _add_meta is not None and is_presented_eligible(_add_meta) and not _strip_reason(_add_meta, facts, policy):
            _add(_add_meta)

    if len(selected) < NORMAL_MIN:
        for item in ranked:
            _add(item)
            if len(selected) >= NORMAL_MIN:
                break

    for name in ALWAYS_META:
        _ensure(name, displace_non_meta=True)
    for name in ("mark_objective_blocked", "request_strategic_review"):
        _ensure(name, displace_non_meta=True)

    meal_reason: str | None = None
    if meal_bill_tool_exposed():
        meal_reason = _meal_tool_reason(facts, policy, selected_names)
        if meal_reason in (MEAL_TOOL_SHOWN_FOOD_LOW, MEAL_TOOL_SHOWN_TABLE):
            # Added on top of the primary domain; when the set is full the lowest-ranked domain tool
            # makes room, so the 4..limit bound and the META reservations are unchanged.
            _ensure(MEAL_BILL_TOOL, displace_non_meta=True)
            if MEAL_BILL_TOOL not in selected_names:
                meal_reason = MEAL_TOOL_HIDDEN_NO_SLOT

    return ToolRetrievalResult(
        domain=primary.value,
        secondary_domains=secondary,
        candidates=selected,
        stripped=stripped,
        complex_call=complex,
        meal_tool_reason=meal_reason,
    )


def _meal_tool_reason(facts: dict[str, Any], policy: set[str], selected_names: set[str]) -> str:
    """Flag ON only. Trigger = food_days below the threshold OR a selectable table without a meal bill;
    the eligibility gates (table present, no meal bill) still win, so either arm needs both."""
    if MEAL_BILL_TOOL in selected_names:
        return MEAL_TOOL_SHOWN_DOMAIN
    if "meal_table" not in facts:
        return MEAL_TOOL_HIDDEN_NO_COLONY
    spec = get_tool(MEAL_BILL_TOOL)
    strip = "unregistered" if spec is None else _strip_reason(spec, facts, policy)
    if strip:
        return f"{MEAL_TOOL_HIDDEN_PREFIX}{strip}"
    if float(facts.get("food_days") or 0.0) < meal_bill_trigger_food_days():
        return MEAL_TOOL_SHOWN_FOOD_LOW
    return MEAL_TOOL_SHOWN_TABLE


def _domain(domain: OperationalDomain | str | None, observation: PlannerObservation) -> OperationalDomain:
    if isinstance(domain, OperationalDomain):
        return domain
    if isinstance(domain, str) and domain:
        try:
            return OperationalDomain(domain)
        except ValueError:
            pass
    return score_primary_domain(observation)


def _is_complex(observation: PlannerObservation, colony: ColonyState | None) -> bool:
    if colony is not None:
        derived = colony.derived
        bands = {derived.food_band.value if hasattr(derived.food_band, "value") else str(derived.food_band)}
        if derived.temperature_emergency and derived.unfinished_critical_construction > 5:
            return True
        if "CRITICAL" in bands and derived.temperature_emergency:
            return True
    threats = sum(1 for item in observation.threats if item)
    return observation.food_days < 1.0 and (threats > 0 or observation.construction_backlog >= 5)


def _facts(observation: PlannerObservation, colony: ColonyState | None) -> dict[str, Any]:
    hostiles = False
    defenses = observation.defenses if isinstance(observation.defenses, dict) else {}
    if defenses.get("hostiles") or defenses.get("under_attack"):
        hostiles = True
    if any("hostile" in str(item).lower() for item in observation.threats):
        hostiles = True
    facts: dict[str, Any] = {
        "hostiles": hostiles,
        "grower": 0,
        "cook": 0,
        "doctor": 0,
        "combat": int(observation.combat_capable or 0),
        "population": int(observation.population or 0),
        "farming_possible": True,
        "existing_growing": False,
        "huntable": False,
        "stove": False,
        "meals": None,
        "wildlife": None,
        "food_days": float(observation.food_days or 0.0),
        "from_colony": False,
        "zones_known": False,
        "animals_known": False,
        "skills_known": False,
    }
    resources = observation.resources if isinstance(observation.resources, dict) else {}
    if "meals" in resources or "meals_simple" in resources:
        try:
            facts["meals"] = int(float(resources.get("meals") or resources.get("meals_simple") or 0))
        except (TypeError, ValueError):
            facts["meals"] = None
    if colony is None:
        return facts
    facts["from_colony"] = True
    facts["skills_known"] = True
    facts["zones_known"] = True
    facts["grower"] = int(colony.derived.grower_candidates)
    facts["cook"] = int(colony.derived.cook_candidates)
    facts["doctor"] = int(colony.derived.doctor_candidates)
    facts["combat"] = int(colony.derived.combat_capable_colonists)
    facts["hostiles"] = bool(facts["hostiles"] or colony.derived.hostile_presence or colony.derived.under_attack)
    env = {item.value if hasattr(item, "value") else str(item) for item in colony.environment}
    facts["farming_possible"] = "NO_PRACTICAL_FARMING" not in env
    zones = colony.zones if isinstance(colony.zones, list) else []
    facts["existing_growing"] = any(
        "growing" in str(zone.get("type") or zone.get("zone_type") or "").lower()
        for zone in zones
        if isinstance(zone, dict)
    ) or any(c.name.startswith("farm") and c.valid for c in colony.candidates)
    animals = colony.raw_strategic.get("/api/v1/map/animals") if isinstance(colony.raw_strategic, dict) else None
    facts["animals_known"] = isinstance(colony.raw_strategic, dict) and "/api/v1/map/animals" in colony.raw_strategic
    facts["huntable"] = _has_animal_rows(animals)
    facts["wildlife"] = _animal_count(animals)
    facts["stove"] = any("stove" in str(b.get("def_name", "")).lower() for b in colony.buildings)
    if meal_bill_tool_exposed():
        facts["meal_bill_present"] = meal_bill_present(colony)
        facts["meal_table"] = select_meal_bill_table(colony) is not None
    return facts


def _policy_from_constraints(constraints: list[str]) -> set[str]:
    found: set[str] = set()
    for item in constraints:
        lowered = item.lower()
        if "hunt" in lowered and any(token in lowered for token in ("forbid", "no ", "not ", "disallow")):
            found.add("no_hunting")
        if "farm" in lowered and any(token in lowered for token in ("forbid", "no ", "not ", "disallow")):
            found.add("no_farming")
        if "recruit" in lowered and any(token in lowered for token in ("forbid", "no ", "not ", "until")):
            found.add("no_recruitment")
    return found


def _strip_reason(item: SemanticToolSpec, facts: dict[str, Any], policy: set[str]) -> str | None:
    if "active_major_threat" in item.conflicts and facts["hostiles"]:
        return "active_major_threat"
    for need in item.requires:
        if need == "farming_possible" and not facts["farming_possible"]:
            return "farming_impossible"
        if need == "existing_growing_zone" and facts["zones_known"] and not facts["existing_growing"]:
            return "no_growing_zone"
        if need == "huntable_animals" and facts["animals_known"] and not facts["huntable"]:
            return "no_huntable_animals"
        if need == "living_colonists" and facts["population"] <= 0:
            return "no_colonists"
        # grower/cook/hunter skill counts are often zero on incomplete snapshots; do not strip on them.
    if item.name == MEAL_BILL_TOOL and "meal_table" in facts:
        if facts["meal_bill_present"]:
            return "meal_bill_present"
        if not facts["meal_table"]:
            return "no_meal_work_table"
    for constraint in item.commander_constraints:
        if constraint == "hunting_allowed" and ("no_hunting" in policy or "hunting_allowed=false" in policy):
            return "policy_hunting"
        if constraint == "farming_allowed" and ("no_farming" in policy or "farming_allowed=false" in policy):
            return "policy_farming"
    return None


def _score(item: SemanticToolSpec, primary: OperationalDomain, secondary: list[str], facts: dict[str, Any]) -> float:
    score = 0.0
    if item.domain == primary.value:
        score += 40.0
    elif item.domain in secondary:
        score += 20.0
    elif item.domain == "META":
        score += 5.0
    if item.legacy:
        score -= 8.0
    if is_presented_eligible(item):
        score += 10.0
    else:
        score -= 4.0
    food = float(facts.get("food_days") or 0.0)
    if item.domain == "FOOD" and food < 2.0:
        score += 8.0
    if item.name == "increase_meal_production" and food < 1.5:
        score += 4.0
    if item.name == MEAL_BILL_TOOL and facts.get("meal_table"):
        score += 3.0
    if item.name == "expand_crops" and facts.get("farming_possible"):
        score += 3.0
    if item.name == "start_hunting" and facts.get("huntable"):
        score += 3.0
    if item.name == "hold_current_plan":
        score += 1.0
    return score


def _has_animal_rows(payload: object) -> bool:
    return _animal_count(payload) > 0


def _animal_count(payload: object) -> int:
    if isinstance(payload, list):
        return sum(1 for item in payload if isinstance(item, dict))
    if isinstance(payload, dict):
        rows = payload.get("animals") or payload.get("items") or []
        if isinstance(rows, list):
            return sum(1 for item in rows if isinstance(item, dict))
    return 0

