from __future__ import annotations

import asyncio
import hashlib
import importlib
import os
import time
from pathlib import Path
from typing import Any, Protocol

from rimplayer.logging import get_logger
from rimplayer.planner.commitment_slots import schema_effective
from rimplayer.planner.prompts import NEEDLE_SYSTEM, NEEDLE_SYSTEM_COMMITMENT_SLOTS
from rimplayer.planner.semantic_registry import (
    ADVANCE_COMMITMENT_TOOL,
    MEAL_BILL_TOOL,
    meal_bill_effective,
    needle_catalogue_definitions,
)
from rimplayer.planner.state import (
    PlannerDecision,
    PlannerObservation,
    SemanticProposal,
    ToolDefinition,
)
from rimplayer.planner.tools import NEEDLE_CATALOGUE_TOOLS, SEMANTIC_TOOLS
from rimplayer.strategy.models import NeedleRuntimeKind
from rimplayer.strategy.needle_context import (
    MAX_NEEDLE_CONTEXT_CHARS,
    TARGET_NEEDLE_CONTEXT_CHARS,
    BuiltNeedleContext,
    NeedleContextBuilder,
    diagnostics_from_call,
    observation_dict_from_compact,
    oversize_fallback,
    request_from_observation,
)
from rimplayer.strategy.needle_runtime import (
    HEURISTIC_FALLBACK,
    REAL_LOCAL_AI_16L,
    REAL_LOCAL_AI_20L_FALLBACK,
    runtime_status_label,
)
from rimplayer.strategy.tool_index import ensure_tool_index

log = get_logger(__name__)

# Explicit budget for depth / recorded harnesses. Production uses settings.needle_max_new_tokens.
OPERATIONAL_MAX_NEW_TOKENS = 128
PRODUCTION_MAX_NEW_TOKENS = 128
_BUILDER = NeedleContextBuilder()


class NeedleRuntime(Protocol):
    async def generate(self, prompt: str) -> dict[str, Any]:
        ...


class NeedlePlanner:
    def __init__(
        self,
        runtime: NeedleRuntime | None = None,
        generation: int = 3,
        *,
        context_max_chars: int = MAX_NEEDLE_CONTEXT_CHARS,
        context_target_chars: int = TARGET_NEEDLE_CONTEXT_CHARS,
        ledger: Any | None = None,
        run_id: str | None = None,
        timeline_id: str | None = None,
    ) -> None:
        self.runtime = runtime
        self.generation = generation
        self.context_max_chars = context_max_chars
        self.context_target_chars = context_target_chars
        self.ledger = ledger
        self.run_id = run_id
        self.timeline_id = timeline_id

    async def decide(
        self,
        observation: PlannerObservation,
        tools: list[ToolDefinition],
        *,
        canonical_alerts: list[Any] | None = None,
        candidate_names: list[str] | None = None,
        knowledge_lines: list[str] | None = None,
        rag_lines: list[str] | None = None,
    ) -> PlannerDecision:
        names = list(candidate_names) if candidate_names is not None else [tool.name for tool in tools]
        built = _BUILDER.build(
            request_from_observation(
                observation,
                max_chars=self.context_max_chars,
                target_chars=self.context_target_chars,
                canonical_alerts=canonical_alerts,
                candidate_tools=names,
                knowledge_lines=knowledge_lines,
                rag_lines=rag_lines,
            )
        )
        if observation.digest_lines or observation.scene_lines:
            log.info(
                "phase4 needle sections digest=%s scene=%s context_chars=%s",
                _phase4_section_state(built, "digest", observation.digest_lines),
                _phase4_section_state(built, "scene", observation.scene_lines),
                len(built.text),
            )
        slots_state: str | None = None
        if ADVANCE_COMMITMENT_TOOL in names:
            # The context hides the slot tool when the target section was dropped (§4.2).
            slots_state = "dropped" if "targets" in built.dropped_sections else "presented"
            if slots_state == "dropped":
                names = [name for name in names if name != ADVANCE_COMMITMENT_TOOL]
        if self.runtime is None:
            return _unavailable(built, tools, "needle_unavailable")
        if not built.call_needle:
            return _oversize_decision(built, observation, tools)
        prompt = built.text
        if len(prompt) > built.max_chars:
            return _oversize_decision(built, observation, tools)
        started = time.perf_counter()
        try:
            raw = await asyncio.wait_for(self.runtime.generate(prompt), timeout=8.0)
        except Exception as exc:
            log.info("Needle unavailable: %s", exc)
            from rimplayer.failures import record_exception

            record_exception(
                getattr(self, "ledger", None),
                component="needle",
                category="NEEDLE_INFERENCE",
                message=f"{type(exc).__name__}: {exc}",
                run_id=getattr(self, "run_id", None),
                timeline_id=getattr(self, "timeline_id", None),
                game_tick=getattr(observation, "observation_game_tick", None),
                exc=exc,
                operation="generate",
                recoverable=True,
                fallback_used=HEURISTIC_FALLBACK,
            )
            return _unavailable(built, tools, "needle_unavailable")
        latency_ms = (time.perf_counter() - started) * 1000
        proposals = _normalize(raw if isinstance(raw, dict) else {})
        if names:
            proposals = [item for item in proposals if item.tool in set(names)]
        confidence = raw.get("confidence") if isinstance(raw, dict) else None
        diagnostics = diagnostics_from_call(
            built=built,
            tool_count=len(tools) or len(SEMANTIC_TOOLS),
            wall_ms=latency_ms,
            raw=raw if isinstance(raw, dict) else None,
        )
        diagnostics.retrieved_tools = names
        payload = raw if isinstance(raw, dict) else {}
        decision_raw: dict[str, Any] = {
            "latency_ms": latency_ms,
            "payload": payload,
            "diagnostics": diagnostics.model_dump(mode="json"),
            "runtime_status": runtime_status_label(self.runtime),
            "retrieved_tools": names,
        }
        if slots_state is not None:
            decision_raw["commitment_slots"] = slots_state
        return PlannerDecision(
            proposals=proposals,
            confidence=_confidence(confidence),
            escalate=bool(payload.get("escalate")) or not proposals,
            escalation_reason=_text_or_none(payload.get("escalation_reason"))
            if proposals
            else (_text_or_none(payload.get("escalation_reason")) or "needle_empty_call"),
            source="needle",
            raw=decision_raw,
        )


def _prompt(observation: PlannerObservation, tools: list[ToolDefinition]) -> str:
    """Compact operational text. Tool schemas stay on needle.Needle(tools=...), not in this string."""
    _ = tools
    return _BUILDER.build(request_from_observation(observation)).text


def _normalize(raw: dict[str, Any]) -> list[SemanticProposal]:
    items = raw.get("tools") or raw.get("proposals") or []
    proposals: list[SemanticProposal] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, str):
                proposals.append(SemanticProposal(tool=item))
            elif isinstance(item, dict) and "tool" in item:
                proposals.append(
                    SemanticProposal(
                        tool=str(item["tool"]),
                        args=dict(item.get("args") or {}),
                        rationale=str(item.get("rationale") or ""),
                    )
                )
    return proposals


class CactusNeedleRuntime:
    """Local Needle 3. Proposals only: complete() does not execute tools or call RIMAPI."""

    runtime_kind = NeedleRuntimeKind.REAL_LOCAL_AI

    def __init__(
        self,
        *,
        generation: int = 3,
        weights: str | None = None,
        max_new_tokens: int | None = None,
        context_max_chars: int = MAX_NEEDLE_CONTEXT_CHARS,
        tool_index_path: str | None = None,
        commitment_schema: bool = False,
        meal_bill: bool = False,
    ) -> None:
        self.generation = generation
        self.max_new_tokens = PRODUCTION_MAX_NEW_TOKENS if max_new_tokens is None else int(max_new_tokens)
        self.context_max_chars = context_max_chars
        self.weights_path = weights or ""
        self.loaded_layers: int | None = None
        self.weights_sha256 = ""
        self.tool_index_native = False
        self.tool_index_path = tool_index_path or ""
        self.catalogue_sha256 = ""
        self.commitment_schema = commitment_schema
        self.meal_bill = meal_bill
        needle = importlib.import_module("needle")
        # Native catalogue is presented-eligible only; full registry stays internal.
        catalogue = (
            needle_catalogue_definitions(commitment_schema=commitment_schema, meal_bill=meal_bill)
            if commitment_schema or meal_bill
            else NEEDLE_CATALOGUE_TOOLS
        )
        system = NEEDLE_SYSTEM_COMMITMENT_SLOTS if commitment_schema else NEEDLE_SYSTEM
        self.system_sha256 = hashlib.sha256(system.encode("utf-8")).hexdigest()
        schemas = [_tool_schema(tool) for tool in catalogue]
        self.tool_count_registered = len(SEMANTIC_TOOLS)
        self.tool_count_catalogue = len(schemas)
        if weights and Path(weights).is_file():
            self.loaded_layers = _archive_layers(Path(weights))
            self.weights_sha256 = _sha256_file(Path(weights))
        kwargs: dict[str, Any] = {
            "tools": schemas,
            "system": system,
            "generation": generation,
            "auto_date": False,
        }
        if weights:
            kwargs["weights"] = weights
        if tool_index_path:
            status = ensure_tool_index(Path(tool_index_path), schemas)
            self.tool_index_native = status.native_configured
            self.catalogue_sha256 = status.catalogue_sha256
            if status.native_configured:
                kwargs["tool_index_path"] = status.index_path
            else:
                # Sidecar hash is ready; native retrieval uses tools= until an index file exists.
                self.catalogue_sha256 = status.catalogue_sha256
        self._agent: Any = needle.Needle(**kwargs)

    def runtime_metadata(self) -> dict[str, Any]:
        """Facts for the dashboard and run artifacts. Does not reload weights."""
        label = runtime_status_label(self)
        metadata: dict[str, Any] = {
            "runtime_status": label,
            "generation": self.generation,
            "layers": self.loaded_layers,
            "weights_path": self.weights_path,
            "weights_sha256": self.weights_sha256,
            "max_new_tokens": self.max_new_tokens,
            "context_max_chars": self.context_max_chars,
            "tool_count_registered": self.tool_count_registered,
            "tool_count_catalogue": getattr(self, "tool_count_catalogue", len(NEEDLE_CATALOGUE_TOOLS)),
            "tool_index_path": self.tool_index_path,
            "tool_index_native": self.tool_index_native,
            "catalogue_sha256": self.catalogue_sha256,
            "preferred_label": REAL_LOCAL_AI_16L,
            "fallback_20l_label": REAL_LOCAL_AI_20L_FALLBACK,
            "fallback_heuristic_label": HEURISTIC_FALLBACK,
        }
        if getattr(self, "commitment_schema", False):
            metadata["commitment_schema_enabled"] = True
            metadata["system_prompt_sha256"] = getattr(self, "system_sha256", "")
        if getattr(self, "meal_bill", False):
            metadata["meal_bill_tool_enabled"] = True
        return metadata

    def reset_context(self) -> None:
        """Drop conversation state. Production generate() calls this before every complete()."""
        self._agent.reset()

    def complete_raw(self, prompt: str, max_new_tokens: int | None = None) -> dict[str, Any]:
        """One production complete() on the already-built prompt. Does not reset and does not parse."""
        if len(prompt) > self.context_max_chars:
            raise ValueError("NEEDLE_CONTEXT_OVERSIZE")
        budget = self.max_new_tokens if max_new_tokens is None else int(max_new_tokens)
        raw = self._agent.complete(_query(prompt), budget)
        if not isinstance(raw, dict):
            raise TypeError(f"needle complete returned {type(raw).__name__}")
        return raw

    async def generate(self, prompt: str) -> dict[str, Any]:
        self.reset_context()
        try:
            raw = await asyncio.to_thread(self.complete_raw, prompt, self.max_new_tokens)
        except TypeError:
            return {
                "tools": [],
                "confidence": None,
                "escalate": True,
                "escalation_reason": "needle_unavailable",
            }
        return needle_turn_to_payload(raw)


def production_weights_path(settings: Any) -> Path | None:
    """Choose one archive at process init. Prefer 16L; else 20L reference; never hot-swap later."""
    explicit = str(getattr(settings, "needle_weights", "") or "").strip()
    if explicit:
        path = Path(explicit)
        return path if path.is_file() else None
    runtime_dir = Path(getattr(settings, "runtime_dir", None) or Path("runtime"))
    model_path = str(getattr(settings, "needle_model_path", "") or "").strip()
    preferred = Path(model_path) if model_path else runtime_dir / "models" / "needle3_16L.cact"
    if not preferred.is_absolute():
        preferred = Path.cwd() / preferred
    if preferred.is_file():
        return preferred.resolve()
    for name in ("needle3_20L.cact", "needle3.cact"):
        candidate = (runtime_dir / "models" / name).resolve()
        if candidate.is_file():
            return candidate
    return None


def load_needle_runtime(settings: Any, *, ledger: Any | None = None, run_id: str | None = None) -> NeedleRuntime | None:
    """Bind one Needle archive for the process. Failure after bind is not a 16L→20L reload."""
    if not getattr(settings, "needle_enabled", True):
        return None
    os.environ["DO_NOT_TRACK"] = "1" if getattr(settings, "do_not_track", 1) else "0"
    os.environ["NEEDLE_TELEMETRY"] = str(getattr(settings, "needle_telemetry", 0))
    weights = production_weights_path(settings)
    tool_index = str(getattr(settings, "needle_tool_index_path", "") or "").strip()
    if tool_index and not Path(tool_index).is_absolute():
        tool_index = str((Path.cwd() / tool_index).resolve())
    try:
        runtime = CactusNeedleRuntime(
            generation=int(getattr(settings, "needle_generation", 3)),
            weights=str(weights) if weights is not None else None,
            max_new_tokens=int(getattr(settings, "needle_max_new_tokens", PRODUCTION_MAX_NEW_TOKENS)),
            context_max_chars=int(getattr(settings, "needle_context_max_chars", MAX_NEEDLE_CONTEXT_CHARS)),
            tool_index_path=tool_index or None,
            **({"commitment_schema": True} if schema_effective(settings) else {}),
            **({"meal_bill": True} if meal_bill_effective(settings) else {}),
        )
        log.info(
            "Needle 3 loaded status=%s weights=%s layers=%s",
            runtime_status_label(runtime),
            weights or "package-default",
            runtime.loaded_layers,
        )
        return runtime
    except Exception as exc:
        log.info("Needle 3 unavailable, using heuristic: %s", exc)
        from rimplayer.failures import record_exception

        record_exception(
            ledger,
            component="needle",
            category="NEEDLE_LOAD",
            message=f"{type(exc).__name__}: {exc}",
            run_id=run_id,
            exc=exc,
            operation="load",
            recoverable=True,
            fallback_used=HEURISTIC_FALLBACK,
        )
        return HeuristicNeedleRuntime()


def needle_turn_to_payload(raw: dict[str, Any]) -> dict[str, Any]:
    calls = raw.get("function_calls")
    tools: list[dict[str, Any]] = []
    rationale = _short_rationale(raw.get("reasoning"))
    if isinstance(calls, list):
        for call in calls:
            if not isinstance(call, dict):
                continue
            name = call.get("name")
            if not isinstance(name, str) or not name:
                continue
            args = call.get("arguments")
            tools.append(
                {
                    "tool": name,
                    "args": args if isinstance(args, dict) else {},
                    "rationale": rationale,
                }
            )
    confidence = raw.get("confidence")
    return {
        "tools": tools,
        "confidence": confidence if isinstance(confidence, (int, float)) else None,
        "escalate": not tools,
        "escalation_reason": None if tools else "needle_empty_call",
    }


def _tool_schema(tool: ToolDefinition) -> dict[str, Any]:
    params = tool.parameters or {}
    if "properties" in params:
        properties = params.get("properties")
        required = params.get("required") or []
    else:
        properties = params
        required = [key for key, value in params.items() if isinstance(value, dict)]
    return {
        "name": tool.name,
        "description": tool.description,
        "parameters": {
            "type": "object",
            "properties": properties if isinstance(properties, dict) else {},
            "required": list(required) if isinstance(required, list) else [],
        },
    }


def _query(prompt: str) -> str:
    if prompt.startswith("DOMAIN "):
        return prompt
    obs = _observation_from_prompt(prompt)
    if not obs:
        return prompt
    return (
        f"Colony day {obs.get('day')}, population {obs.get('population')}, "
        f"food_days {obs.get('food_days')}. Pick the semantic strategy tools that match. {prompt}"
    )


def _short_rationale(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text[:240]


class HeuristicNeedleRuntime:
    """Deterministic stand-in used only when Needle 3 fails to import or load."""

    runtime_kind = NeedleRuntimeKind.HEURISTIC
    loaded_layers: int | None = None
    generation = 3
    weights_path = ""
    weights_sha256 = ""
    max_new_tokens = PRODUCTION_MAX_NEW_TOKENS
    context_max_chars = MAX_NEEDLE_CONTEXT_CHARS
    tool_count_registered = 0
    tool_index_path = ""
    tool_index_native = False
    catalogue_sha256 = ""

    async def generate(self, prompt: str) -> dict[str, Any]:
        allowed = _tools_from_prompt(prompt)
        if allowed is not None and ADVANCE_COMMITMENT_TOOL in allowed:
            # ADR-V2_1-NEEDLE-SCHEMA-01 §6: fallback cycles never emit the slot tool.
            allowed = allowed - {ADVANCE_COMMITMENT_TOOL}
        if allowed is not None and MEAL_BILL_TOOL in allowed:
            # ADR-V2_1-HIERARCHY-THAW-05: nor the meal-bill tool.
            allowed = allowed - {MEAL_BILL_TOOL}
        return _heuristic_from_observation(_observation_from_prompt(prompt), allowed=allowed)

    def runtime_metadata(self) -> dict[str, Any]:
        return {
            "runtime_status": HEURISTIC_FALLBACK,
            "generation": self.generation,
            "layers": None,
            "weights_path": "",
            "weights_sha256": "",
            "max_new_tokens": self.max_new_tokens,
            "context_max_chars": self.context_max_chars,
            "tool_count_registered": 0,
            "tool_index_path": "",
            "tool_index_native": False,
            "catalogue_sha256": "",
            "preferred_label": REAL_LOCAL_AI_16L,
            "fallback_20l_label": REAL_LOCAL_AI_20L_FALLBACK,
            "fallback_heuristic_label": HEURISTIC_FALLBACK,
        }


def _tools_from_prompt(prompt: str) -> set[str] | None:
    for line in prompt.splitlines():
        if line.startswith("TOOLS "):
            names = [part.strip() for part in line[6:].split("|") if part.strip()]
            return set(names) if names else None
    return None


def _pick(allowed: set[str] | None, preferred: list[str], fallback: str) -> str:
    if allowed is None:
        return preferred[0] if preferred else fallback
    for name in preferred:
        if name in allowed:
            return name
    if fallback in allowed:
        return fallback
    if allowed:
        # Prefer hold when nothing matches the operational preference.
        if "hold_current_plan" in allowed:
            return "hold_current_plan"
        return sorted(allowed)[0]
    return fallback


def _heuristic_from_observation(
    obs: dict[str, Any],
    *,
    allowed: set[str] | None = None,
) -> dict[str, Any]:
    food = _as_float(obs.get("food_days"), 0.0) or 0.0
    temp = _as_float(obs.get("temperature"), None)
    power_raw = obs.get("power")
    power: dict[str, Any] = power_raw if isinstance(power_raw, dict) else {}
    health_raw = obs.get("health")
    health: dict[str, Any] = health_raw if isinstance(health_raw, dict) else {}
    resources_raw = obs.get("resources")
    resources: dict[str, Any] = resources_raw if isinstance(resources_raw, dict) else {}
    margin = _as_float(power.get("margin"), 0.0) or 0.0
    wood_raw = resources.get("wood")
    if wood_raw is None:
        wood_raw = resources.get("WoodLog")
    wood = int(_as_float(wood_raw, 0.0) or 0) if wood_raw is not None else None
    bleeding = int(_as_float(health.get("bleeding"), 0.0) or 0)
    downed = int(_as_float(health.get("downed"), 0.0) or 0)
    backlog = int(_as_float(obs.get("construction_backlog"), 0.0) or 0)
    combat = int(_as_float(obs.get("combat_capable"), 0.0) or 0)
    population = int(_as_float(obs.get("population"), 0.0) or 0)
    if food < 0.5:
        tool = _pick(
            allowed,
            ["expand_crops", "start_hunting", "increase_food_stockpile", "protect_food_supply"],
            "expand_crops",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "critical food"}], "confidence": 0.86}
    if bleeding or downed:
        tool = _pick(
            allowed,
            ["prioritize_treatment", "hold_current_plan", "request_strategic_review"],
            "hold_current_plan",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "injured workforce"}], "confidence": 0.74}
    if temp is not None and (temp <= 0 or temp >= 45):
        tool = _pick(
            allowed,
            ["protect_critical_specialist", "increase_hauling", "hold_current_plan"],
            "hold_current_plan",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "thermal risk"}], "confidence": 0.78}
    if margin < 0:
        tool = _pick(
            allowed,
            ["rebalance_work", "increase_hauling", "hold_current_plan"],
            "hold_current_plan",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "negative power margin"}], "confidence": 0.77}
    if wood is not None and wood < 5:
        tool = _pick(
            allowed,
            ["increase_hauling", "rebalance_work", "hold_current_plan"],
            "hold_current_plan",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "wood scarce"}], "confidence": 0.7}
    if backlog >= 3:
        tool = _pick(
            allowed,
            ["reduce_low_value_work", "rebalance_work", "hold_current_plan"],
            "hold_current_plan",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "construction backlog"}], "confidence": 0.72}
    if population >= 2 and combat <= 1:
        tool = _pick(
            allowed,
            ["protect_critical_specialist", "rebalance_work", "hold_current_plan"],
            "hold_current_plan",
        )
        return {"tools": [{"tool": tool, "args": {}, "rationale": "weak defense"}], "confidence": 0.71}
    tool = _pick(
        allowed,
        ["change_research_priority", "prioritize_survival_tech", "hold_current_plan"],
        "hold_current_plan",
    )
    args: dict[str, Any] = {}
    if tool in {"choose_research_goal", "change_research_priority"}:
        args = {"project": "RecurveBow"}
    return {"tools": [{"tool": tool, "args": args}], "confidence": 0.64}


def _observation_from_prompt(prompt: str) -> dict[str, Any]:
    parsed = observation_dict_from_compact(prompt)
    return parsed if isinstance(parsed, dict) else {}


def _unavailable(built: BuiltNeedleContext, tools: list[ToolDefinition], reason: str) -> PlannerDecision:
    diagnostics = diagnostics_from_call(built=built, tool_count=len(tools), wall_ms=0.0, raw=None)
    return PlannerDecision(
        proposals=[],
        escalate=True,
        escalation_reason=reason,
        source="needle",
        raw={"diagnostics": diagnostics.model_dump(mode="json"), "section_chars": built.section_chars},
    )


def _phase4_section_state(built: BuiltNeedleContext, name: str, lines: list[str]) -> str:
    if not lines:
        return "absent"
    return "dropped" if name in built.dropped_sections else f"kept:{built.section_chars.get(name, 0)}"


def _oversize_decision(
    built: BuiltNeedleContext,
    observation: PlannerObservation,
    tools: list[ToolDefinition],
) -> PlannerDecision:
    kind = oversize_fallback(built.domain)
    if kind == "request_strategic_review":
        payload: dict[str, Any] = {
            "tools": [{"tool": "request_strategic_review", "args": {}, "rationale": "NEEDLE_CONTEXT_OVERSIZE"}],
            "confidence": None,
        }
    else:
        payload = _heuristic_from_observation(observation.model_dump())
    diagnostics = diagnostics_from_call(built=built, tool_count=len(tools), wall_ms=0.0, raw=payload)
    return PlannerDecision(
        proposals=_normalize(payload),
        escalate=True,
        escalation_reason="NEEDLE_CONTEXT_OVERSIZE",
        source="needle",
        raw={
            "code": "NEEDLE_CONTEXT_OVERSIZE",
            "section_chars": built.section_chars,
            "dropped_sections": built.dropped_sections,
            "diagnostics": diagnostics.model_dump(mode="json"),
        },
    )


def _archive_layers(path: Path) -> int | None:
    try:
        from rimplayer.latency.depth_models import inspect_cact

        return int(inspect_cact(path)["layers"])
    except Exception:
        return None


def _sha256_file(path: Path) -> str:
    from rimplayer.latency.depth_models import sha256_file

    return sha256_file(path)


def _confidence(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _text_or_none(value: object) -> str | None:
    if isinstance(value, str):
        return value
    return None


def _as_float(value: object, default: float | None) -> float | None:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return default
