from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from typing import Any

from rimplayer.alerts import active_alerts, planner_alerts
from rimplayer.config import AiMode, Settings
from rimplayer.intents import ActionIntent
from rimplayer.planner.capability_router import route_semantic_proposals
from rimplayer.planner.cloud import CloudPlanner
from rimplayer.planner.needle import NeedlePlanner
from rimplayer.planner.semantic_registry import (
    MEAL_BILL_TOOL,
    MEAL_TOOL_HIDDEN_NO_SLOT,
    SemanticToolSpec,
    get_tool,
    is_presented_eligible,
)
from rimplayer.planner.state import PlannerDecision, PlannerObservation, SemanticProposal
from rimplayer.planner.tool_retrieval import ToolRetrievalResult, retrieve_semantic_tools
from rimplayer.planner.tools import SEMANTIC_TOOLS, tool_names
from rimplayer.planner.validators import should_escalate, validate_decision
from rimplayer.state import ColonyState

log = logging.getLogger(__name__)

# Candidate names → optional Needle RAG lines (retrieve after tool retrieval).
NeedleRagBuilder = Callable[[list[str]], list[str]]


def build_observation(
    state: ColonyState,
    recent: list[str],
    suppressed: list[str],
    *,
    alert_view: dict[str, Any] | None = None,
    strategy_cards: list[dict[str, Any]] | None = None,
    commander_brief: str = "",
) -> PlannerObservation:
    wood = _wood(state)
    view = alert_view or {}
    return PlannerObservation(
        planner_request_id=str(uuid.uuid4()),
        observation_game_tick=state.game_tick,
        day=state.day,
        priorities=[
            "survival",
            "safety",
            "food",
            "medical",
            "shelter",
            "defense",
        ],
        environment=[item.value for item in state.environment],
        population=state.derived.living_colonists,
        food_days=state.derived.food_days,
        temperature=_temperature(state),
        construction_backlog=state.derived.unfinished_critical_construction,
        combat_capable=state.derived.combat_capable_colonists,
        health={
            "bleeding": state.derived.bleeding_count,
            "downed": sum(1 for p in state.living() if p.get("downed")),
        },
        mood_risks=[
            a["label"]
            for a in active_alerts(state)
            if any(token in a["label"].lower() for token in ("break", "mood", "recreation"))
        ],
        alerts=planner_alerts(state),
        active_alerts=list(view.get("active_alerts") or []),
        recent_alert_transitions=list(view.get("recent_alert_transitions") or []),
        resources={
            "food_days": state.derived.food_days,
            "medicine": state.derived.medicine,
            **({"wood": wood} if wood is not None else {}),
        },
        shelter={"beds": state.derived.bed_capacity, "rooms": state.derived.shelter_capacity},
        production={"bills": len(state.bills)},
        power={"margin": state.derived.power_margin},
        research={"current": (state.research or {}).get("progress")},
        defenses={
            "hostiles": state.derived.hostile_presence,
            "enemy_count": state.derived.hostile_count,
            "insectoids_on_map": state.derived.insectoid_count,
            "under_attack": state.derived.under_attack,
        },
        threats=(["hostiles"] if state.derived.hostile_presence else [])
        + (["starvation"] if state.derived.starving_colonists else [])
        + (["insectoids_warning"] if state.derived.insectoid_count else []),
        named_spatial_candidates=[c.name for c in state.candidates],
        unresolved_tasks=[],
        recent_strategic_decisions=recent,
        suppressed_failures=suppressed,
        semantic_tools=tool_names(),
        strategy_cards=list(strategy_cards or []),
        commander_brief=commander_brief,
    )


def needs_planning(state: ColonyState, last_plan_tick: int, interval: int) -> bool:
    """P0/P1 reflexes do not wait for Needle. Combat and fire skip this planner."""
    if state.derived.hostile_presence or state.derived.fire_emergency:
        return False
    if state.game_tick - last_plan_tick >= interval:
        return True
    return False


def stale(
    request_tick: int,
    current: ColonyState,
    previous: ColonyState,
) -> bool:
    if current.derived.hostile_presence and not previous.derived.hostile_presence:
        return True
    if current.derived.fire_emergency and not previous.derived.fire_emergency:
        return True
    if current.derived.living_colonists != previous.derived.living_colonists:
        return True
    if current.derived.bleeding_count > previous.derived.bleeding_count:
        return True
    if current.derived.food_band.value == "CRITICAL" and previous.derived.food_band.value != "CRITICAL":
        return True
    return current.game_tick < request_tick


def proposals_to_intents(
    proposals: list[SemanticProposal],
    state: ColonyState,
    source: str,
) -> list[ActionIntent]:
    return route_semantic_proposals(proposals, state, source)


async def run_route(
    observation: PlannerObservation,
    colony: ColonyState,
    settings: Settings,
    needle: NeedlePlanner,
    cloud: CloudPlanner,
    *,
    canonical_alerts: list[Any] | None = None,
    knowledge_lines: list[str] | None = None,
    rag_line_builder: NeedleRagBuilder | None = None,
) -> tuple[PlannerDecision, str, PlannerDecision | None]:
    mode = settings.ai_mode
    if mode == AiMode.NONE:
        return PlannerDecision(source="none"), "none", None
    retrieval = retrieve_semantic_tools(observation, colony=colony, complex_call=_complex(colony))
    if observation.commitment_tools:
        retrieval = with_priority_tools(retrieval, observation.commitment_tools)
    if retrieval.meal_tool_reason is not None:
        log.info(
            "needle meal tool tick=%s domain=%s food_days=%.2f presented=%s reason=%s",
            observation.observation_game_tick,
            retrieval.domain,
            float(observation.food_days or 0.0),
            MEAL_BILL_TOOL in retrieval.names,
            retrieval.meal_tool_reason,
        )
    candidates = retrieval.as_tool_definitions()
    rag_lines: list[str] = []
    if rag_line_builder is not None:
        try:
            rag_lines = list(rag_line_builder(list(retrieval.names)) or [])
        except Exception:  # noqa: BLE001 — planners must continue without RAG
            rag_lines = []
    if mode in {AiMode.NEEDLE, AiMode.HYBRID} and settings.needle_enabled:
        needle_decision = await needle.decide(
            observation,
            candidates,
            canonical_alerts=canonical_alerts,
            candidate_names=retrieval.names,
            knowledge_lines=knowledge_lines,
            rag_lines=rag_lines,
        )
        needle_decision.raw["retrieved_tools"] = retrieval.names
        needle_decision.raw["retrieval_stripped"] = retrieval.stripped
        needle_decision.raw["retrieval_domain"] = retrieval.domain
        if retrieval.meal_tool_reason is not None:
            needle_decision.raw["meal_tool"] = retrieval.meal_tool_reason
        issues = validate_decision(needle_decision, colony, candidate_tools=retrieval.names)
        reason = should_escalate(
            needle_decision,
            issues,
            min_confidence=settings.needle_min_confidence,
            escalate_low_confidence=settings.planner_escalate_on_low_confidence,
            escalate_empty=settings.planner_escalate_on_empty_call,
            escalate_validation=settings.planner_escalate_on_validation_failure,
            complex_state=_complex(colony),
        )
        accept_needle = reason is None
        if accept_needle and needle_decision.proposals:
            needle_decision.raw["validation"] = issues
            return needle_decision, "needle", needle_decision
        if mode == AiMode.NEEDLE:
            needle_decision.escalation_reason = reason
            return needle_decision, "needle", needle_decision
        if settings.cloud_enabled:
            cloud_decision = await cloud.decide(observation, candidates)
            cloud_decision.raw["retrieved_tools"] = retrieval.names
            cloud_issues = validate_decision(cloud_decision, colony, candidate_tools=retrieval.names)
            if cloud_issues:
                cloud_decision.proposals = []
                cloud_decision.escalation_reason = "validation_failure"
            cloud_decision.raw["escalation_reason"] = reason
            return cloud_decision, "cloud", needle_decision
        return needle_decision, "needle", needle_decision
    if settings.cloud_enabled and mode in {AiMode.CLOUD, AiMode.HYBRID}:
        cloud_decision = await cloud.decide(observation, candidates or SEMANTIC_TOOLS)
        cloud_decision.raw["retrieved_tools"] = retrieval.names
        issues = validate_decision(cloud_decision, colony, candidate_tools=retrieval.names)
        if issues:
            cloud_decision.proposals = []
            cloud_decision.escalation_reason = "validation_failure"
        return cloud_decision, "cloud", None
    return PlannerDecision(source="none"), "none", None


def with_priority_tools(retrieval: ToolRetrievalResult, names: list[str]) -> ToolRetrievalResult:
    """Put commitment target tools first (THAW-03); trailing non-meta tools make room."""
    front: list[SemanticToolSpec] = []
    for name in names:
        spec = get_tool(name)
        if spec is not None and is_presented_eligible(spec) and spec not in front:
            front.append(spec)
    if not front:
        return retrieval
    front_names = {spec.name for spec in front}
    rest = [spec for spec in retrieval.candidates if spec.name not in front_names]
    limit = max(len(retrieval.candidates), len(front))
    shown = (retrieval.meal_tool_reason or "").startswith("shown:")
    keep = {MEAL_BILL_TOOL} if shown else set()
    while len(front) + len(rest) > limit:
        drop = next(
            (i for i in range(len(rest) - 1, -1, -1) if rest[i].domain != "META" and rest[i].name not in keep),
            None,
        )
        if drop is None:
            rest.pop()
        else:
            rest.pop(drop)
    update: dict[str, Any] = {"candidates": [*front, *rest]}
    if shown and all(spec.name != MEAL_BILL_TOOL for spec in update["candidates"]):
        update["meal_tool_reason"] = MEAL_TOOL_HIDDEN_NO_SLOT
    return retrieval.model_copy(update=update)


def _complex(colony: ColonyState) -> bool:
    return (
        colony.derived.food_band.value in {"CRITICAL", "LOW"}
        and colony.derived.temperature_emergency
        and colony.derived.unfinished_critical_construction > 5
    )


def _temperature(state: ColonyState) -> float | None:
    raw = state.weather.get("temperature")
    if raw is None:
        raw = state.weather.get("outdoor_temp")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _wood(state: ColonyState) -> int | None:
    stored = state.resources.get("stored") if isinstance(state.resources, dict) else None
    if isinstance(stored, list):
        total = 0
        found = False
        for item in stored:
            if not isinstance(item, dict):
                continue
            if "wood" not in str(item.get("def_name", "")).lower():
                continue
            found = True
            total += int(item.get("count") or item.get("stack_count") or 0)
        return total if found else None
    for key in ("wood", "WoodLog"):
        if key in state.resources and state.resources.get(key) is not None:
            try:
                return int(state.resources.get(key) or 0)
            except (TypeError, ValueError):
                return None
    return None
