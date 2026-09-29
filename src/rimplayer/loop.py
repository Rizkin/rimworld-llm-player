from __future__ import annotations

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from rimplayer.alerts import AlertTracker
from rimplayer.arbiter import sort_intents
from rimplayer.blocking_dialog.classify import blocking_dialogs
from rimplayer.blocking_dialog.manager import BlockingDialogManager
from rimplayer.combat import CombatDirector
from rimplayer.commitments.linkage import EXPLICIT, LINKED, REJECTED, ProposalVerdict, target_fields
from rimplayer.config import AiMode, KbMode, RagMode, Settings, get_settings
from rimplayer.council.manager import CouncilManager
from rimplayer.council.needle import needle_brief_from_directive
from rimplayer.demo_start import PLAY_SPEED, played_requested_days
from rimplayer.executor import ActionExecutor
from rimplayer.farm import GrowingZoneCheckGate
from rimplayer.food_thaw import food_thaw_02_enabled
from rimplayer.grand_strategy.cadence import (
    DEFAULT_COMMANDER_EPOCH_DAYS,
    NEEDLE_INTERVAL_HOURS,
    needle_interval_ticks,
)
from rimplayer.grand_strategy.client import request_grand_plan
from rimplayer.grand_strategy.doctrine_view import needle_brief_from_commander
from rimplayer.grand_strategy.dossier import build_dossier, stamp_from_dossier
from rimplayer.grand_strategy.manager import GrandStrategyManager
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.grand_strategy.review import run_nested_review
from rimplayer.grand_strategy.store import LedgerGrandStore
from rimplayer.intents import ActionIntent, intent
from rimplayer.knowledge import load_library, select_cards, situation_from_state
from rimplayer.knowledge.adapters import (
    CommanderKnowledgeAdapter,
    GrandKnowledgeAdapter,
    NeedleKnowledgeAdapter,
)
from rimplayer.knowledge.models import KnowledgeBundle, KnowledgeLayer, KnowledgeQueryContext
from rimplayer.knowledge.rag.modes import layer_rag_mode
from rimplayer.knowledge.rag.query_builder import RagQueryBuilder
from rimplayer.knowledge.rag.service import RagService
from rimplayer.knowledge.service import KnowledgeService
from rimplayer.ledger import Ledger
from rimplayer.lifecycle import Lifecycle, LifecycleError, SimulationStalledError
from rimplayer.logging import get_logger
from rimplayer.map_analyst import MapAnalyst
from rimplayer.medical import medical_intents
from rimplayer.models import PRIORITY_RANK, ActionClass, ActionResult, CombatPhase, Priority
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.observer import Observer
from rimplayer.pause_coordinator import (
    PauseCoordinator,
    PauseLease,
    owner_for_pause_label,
    owner_for_resume_label,
)
from rimplayer.planner.cloud import cloud_planner_for
from rimplayer.planner.commander_client import last_commander_call_record, request_commander_plan
from rimplayer.planner.commitment_slots import (
    NO_CAPABLE_PAWN,
    WORK_PREDICATE,
    CycleBinding,
    bind_slots,
    capability_block,
    capable_intents,
    capable_pawn_ids,
    resolve_slot_proposals,
    schema_effective,
    schema_requested,
)
from rimplayer.planner.graph import plan as graph_plan
from rimplayer.planner.needle import NeedlePlanner, load_needle_runtime
from rimplayer.planner.router import build_observation, proposals_to_intents, stale
from rimplayer.planner.semantic_registry import ADVANCE_COMMITMENT_TOOL, reserved_work_issue
from rimplayer.planner.state import PlannerDecision, SemanticProposal
from rimplayer.planner.validators import validate_decision
from rimplayer.playbooks.crashlanded import CrashlandedDay0
from rimplayer.production import food_pressure_active, production_intents
from rimplayer.progress_detector import ProgressDetector, ProgressObservation
from rimplayer.reflexes import reflex_intents
from rimplayer.reporting import dashboard_line, write_run_report
from rimplayer.saves import SaveManager
from rimplayer.state import ColonyState
from rimplayer.steward import Steward, build_steward
from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager
from rimplayer.strategy.models import ColonyEpochSignals, OperationalProposal, PersonalityPreset, StrategyProfile
from rimplayer.strategy.needle_context import (
    capture_needle_stamp,
    executable_proposals,
    policy_version_token,
    score_primary_domain,
    stale_needle_reason,
)
from rimplayer.strategy.needle_policy import validate_proposal
from rimplayer.strategy.needle_runtime import runtime_status_label
from rimplayer.strategy.needle_schedule import NeedleScheduler
from rimplayer.strategy.profiles import personality_review_kind, preset_profile
from rimplayer.strategy.regime_change import detect_regime_changes
from rimplayer.watchdog import Watchdog

log = get_logger(__name__)

# Well inside CANDIDATE_SCHEDULING_TOLERANCE_SECONDS (3s).
DETECTOR_TIMER_PERIOD_SECONDS = 1.0
# An SSE heartbeat tick further than one game day ahead of the cached state is ignored (save reload).
HEARTBEAT_MAX_LEAD_TICKS = 60000
# Fire reflex idempotency-key prefix; also the back-stop key of ADR-V2_1-FIRE-DOMAIN-01 §4.3.
FIRE_BACKSTOP_PREFIX = "firefight:"
# Not sent to RimWorld: the pair may be proposed again. REJECTED is refused via `work:` keys.
_FIRE_BACKSTOP_SKIP = frozenset(
    {
        ActionResult.DEFERRED,
        ActionResult.DEFERRED_PAUSED_UNKNOWN,
        ActionResult.CIRCUIT_OPEN,
        ActionResult.CAPABILITY_MISSING,
        ActionResult.REJECTED,
    }
)


def note_fire_backstop(backstop: set[str], item: ActionIntent, result: ActionResult) -> None:
    """ADR-V2_1-FIRE-DOMAIN-01 §4.3: one Firefighter write per pawn per fire episode."""
    if (
        item.kind == "set_work_priority"
        and item.source == "reflexes"
        and item.idempotency_key.startswith(FIRE_BACKSTOP_PREFIX)
        and result not in _FIRE_BACKSTOP_SKIP
    ):
        backstop.add(item.idempotency_key)


def collect_deterministic_intents(
    state: ColonyState,
    combat: CombatDirector,
    day0: CrashlandedDay0 | None = None,
    *,
    include_day0: bool = True,
    fire_backstop: set[str] | None = None,
) -> list[ActionIntent]:
    """Reflexes, combat, medical, production, and optional Day-0. No planner.

    P0/P1 reflexes do not wait for Needle. ``fire_backstop`` is passed only when
    ``fire_thaw_enabled`` is on; ``None`` keeps the pre-thaw fire reflex.
    """
    intents: list[ActionIntent] = []
    blocked: set[str] = set()
    if day0 is not None:
        # ADR-V2_1-FOOD-THAW-01 §4.3: the back-stop lasts one food-pressure episode.
        if not food_pressure_active(state):
            day0.food_backstop.clear()
        blocked = day0.unavailable | day0.food_backstop
    if fire_backstop is not None:
        # ADR-V2_1-FIRE-DOMAIN-01 §4.3: the back-stop lasts one fire episode.
        if not state.derived.fire_emergency:
            fire_backstop.clear()
        blocked = blocked | fire_backstop
    intents.extend(
        reflex_intents(state, combat.is_drafted, blocked, fire_thaw=fire_backstop is not None)
    )
    intents.extend(combat.plan(state))
    intents.extend(medical_intents(state, combat.is_drafted))
    intents.extend(production_intents(state))
    if day0 is not None and include_day0:
        if (
            state.day <= 0
            or "storage_exists" not in day0.completed
            or "supplies_accessible" not in day0.completed
        ):
            intents.extend(day0.plan(state))
    return intents


_IMMEDIATE_RANKS = {PRIORITY_RANK[Priority.P1_LETHAL], PRIORITY_RANK[Priority.P4_FIRE_STARVE_TEMP]}


def immediate_survival_intents(intents: list[ActionIntent]) -> list[ActionIntent]:
    """Life-saving reflexes run before a grand or commander pause."""
    return [item for item in intents if item.priority in _IMMEDIATE_RANKS]


def release_combat_if_idle(combat: CombatDirector, state: ColonyState, executor: ActionExecutor) -> None:
    if combat.phase not in {
        CombatPhase.THREAT_CLEAR,
        CombatPhase.RECOVERY,
        CombatPhase.NO_THREAT,
    }:
        return
    if any(combat.is_drafted(pawn) for pawn in state.living()):
        return
    executor.arbiter.release_source("combat")


def _scalar_args(args: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in args.items() if v is None or isinstance(v, (str, int, float, bool))}


def planner_evidence(graph_state: Any) -> dict[str, Any]:
    """What Needle saw and proposed this cycle, and why the cloud replaced it (NEEDLE-SCHEMA-01 N3 diagnosis).

    The accepted list alone cannot tell "slot tool never presented" from "proposed, then escalated away".
    """
    out: dict[str, Any] = {}
    needle = graph_state.needle_proposal
    if needle is not None:
        raw = getattr(needle, "raw", None) or {}
        retrieved = raw.get("retrieved_tools")
        out["needle"] = {
            "proposed": [{"tool": p.tool, "args": _scalar_args(p.args)} for p in needle.proposals[:8]],
            "slot_tool_presented": isinstance(retrieved, list) and ADVANCE_COMMITMENT_TOOL in retrieved,
            "commitment_slots": raw.get("commitment_slots"),
            "escalate": bool(needle.escalate),
        }
    cloud = graph_state.cloud_proposal
    if cloud is not None:
        cloud_raw = getattr(cloud, "raw", None) or {}
        out["cloud"] = {
            "escalation_reason": cloud_raw.get("escalation_reason"),
            "outcome": cloud.escalation_reason or ("proposals" if cloud.proposals else "empty"),
        }
    return out


class GameLoop:
    def __init__(
        self,
        observer: Observer,
        executor: ActionExecutor,
        lifecycle: Lifecycle,
        saves: SaveManager,
        ledger: Ledger,
        watchdog: Watchdog,
        analyst: MapAnalyst,
        settings: Settings | None = None,
    ) -> None:
        self.observer = observer
        self.executor = executor
        self.lifecycle = lifecycle
        self.saves = saves
        self.ledger = ledger
        self.watchdog = watchdog
        self.analyst = analyst
        self.settings = settings or get_settings()
        self.combat = CombatDirector(analyst)
        self.day0 = CrashlandedDay0(analyst)
        # `firefight:{pawn}` keys already written this fire episode; None while the flag is off.
        self.fire_backstop: set[str] | None = (
            set() if getattr(self.settings, "fire_thaw_enabled", False) is True else None
        )
        # Phase 3B Steward; None while every steward flag is off.
        self.steward: Steward | None = build_steward(self.settings, ledger)
        self.arbiter = executor.arbiter
        self.last_plan_tick = -10**9
        self.last_save_tick = 0
        self._speed_restores = 0
        self._profile_json: str | None = None
        self.planner_route = "none"
        self.needle_confidence: float | None = None
        self.last_action = ""
        self.strategy = "deterministic"
        self._previous_state: ColonyState | None = None
        self._last_planner_obs_tick = 0
        self.run_id: str | None = None
        self._strategy_cards = load_library()
        self._needle_metadata: dict[str, Any] = {"runtime_status": "UNAVAILABLE"}
        self._survival_ran_tick = -1
        hours = float(getattr(self.settings, "needle_interval_hours", NEEDLE_INTERVAL_HOURS) or NEEDLE_INTERVAL_HOURS)
        self._needle_scheduler = NeedleScheduler(interval_ticks=needle_interval_ticks(hours))
        self._config_dir = self.settings.db_path().parent / "strategy_profiles"
        self._pending_personality_review = False
        self._last_policy_version = ""
        self._stop_requested = False
        self._progress_detector = ProgressDetector()
        self._knowledge = KnowledgeService(self.settings)
        self._knowledge.set_failure_reporter(self._kb_failure)
        self._rag = RagService(self.settings)
        self._rag.set_failure_reporter(self._rag_failure)
        self._rag_queries = RagQueryBuilder()
        self._rag_recent_ids: dict[str, list[str]] = {
            KnowledgeLayer.GRAND.value: [],
            KnowledgeLayer.COMMANDER.value: [],
            KnowledgeLayer.NEEDLE.value: [],
        }
        self._rag_recent_fingerprint: dict[str, str] = {}
        self._last_needle_rag: dict[str, Any] = {
            "retrieval_id": None,
            "injected": False,
            "selected_ids": [],
        }
        self._grand_kb = GrandKnowledgeAdapter()
        self._commander_kb = CommanderKnowledgeAdapter()
        self._needle_kb = NeedleKnowledgeAdapter()
        self._council: CouncilManager | None = None
        self._commitments: Any | None = None
        # ADR-V2_1-NEEDLE-SCHEMA-01: set at run start when needle_commitment_schema_enabled is effective.
        self._slot_schema = False
        self._monitoring: Any | None = None
        self._phase4: Any | None = None
        self._intel: Any | None = None
        self._intel_startup_done = False
        self._last_intel_refresh_ms: float | None = None
        from rimplayer.watchdogs import ActionSpamTracker

        self._action_spam = ActionSpamTracker()

    def _map_fingerprint(self, state: ColonyState) -> str | None:
        world = getattr(state, "world", None)
        topo = getattr(world, "topology_fingerprint", None) if world is not None else None
        if isinstance(topo, str) and topo.strip():
            return topo.strip()
        if state.map_id is None and not state.starting_tile:
            return None
        return f"{state.map_id}:{state.starting_tile or ''}"

    def _intel_hook_kwargs(self, state: ColonyState) -> dict[str, Any]:
        from rimplayer.intelligence.collectors.world import WorldRawInputs

        return {
            "cache": self.observer.world_cache,
            "raw": WorldRawInputs.from_colony_state(state, self.observer.world_cache),
            "map_fingerprint": self._map_fingerprint(state),
        }

    def _apply_intel_result(self, state: ColonyState, result: Any) -> None:
        world = getattr(result, "world", None)
        if world is not None:
            state.world = world
            self.observer.state.world = world
        elapsed = getattr(result, "elapsed_ms", None)
        if isinstance(elapsed, (int, float)):
            self._last_intel_refresh_ms = float(elapsed)

    def _intelligence_brief_payload(self, *, layer: str, planner_tick: int) -> dict[str, Any] | None:
        if self._intel is None:
            return None
        try:
            from rimplayer.intelligence.adapters import brief_identity_dict

            brief = (
                self._intel.grand_brief(planner_tick=planner_tick)
                if layer == "grand"
                else self._intel.commander_brief(planner_tick=planner_tick)
            )
            payload = brief_identity_dict(brief)
            payload["layer"] = layer
            # Stale briefs stay labeled — planners must not invent from them.
            if not brief.freshness_ok:
                payload["text"] = ""
                payload["stale_code"] = brief.freshness_code or "INTEL_STALE_FOR_PLANNER"
                payload["notes"] = list(brief.notes) + ["INTEL_STALE_FOR_PLANNER"]
            else:
                payload["text"] = getattr(brief, "text", "") or ""
                payload["notes"] = list(getattr(brief, "notes", []) or [])
            payload["degraded_domains"] = list(brief.degraded_domains)
            return payload
        except Exception:
            log.debug("intelligence brief payload failed", exc_info=True)
            return None

    def _kb_failure(
        self,
        category: str,
        exc: BaseException,
        correlation: dict[str, Any],
    ) -> None:
        from rimplayer.failures import record_exception

        record_exception(
            self.ledger,
            component="knowledge",
            category=category,
            message=f"{type(exc).__name__}: {exc}",
            run_id=self.run_id,
            exc=exc,
            operation=category.lower(),
            recoverable=True,
            diagnostic={"correlation": correlation},
        )

    def _rag_failure(
        self,
        category: str,
        exc: BaseException,
        correlation: dict[str, Any],
    ) -> None:
        from rimplayer.failures import record_exception

        record_exception(
            self.ledger,
            component="rag",
            category=category,
            message=f"{type(exc).__name__}: {exc}",
            run_id=self.run_id,
            exc=exc,
            operation=category.lower(),
            recoverable=True,
            diagnostic={"correlation": correlation},
        )

    def _persist_knowledge_row(
        self,
        *,
        bundle: KnowledgeBundle,
        context_text: str,
        layer: KnowledgeLayer,
        timeline_id: str,
        game_tick: int,
        latency_ms: float,
        query: KnowledgeQueryContext,
    ) -> None:
        if self.run_id is None:
            return
        card_ids: list[str] = []
        source_ids: list[str] = []
        for hits in (
            bundle.facts,
            bundle.strategies,
            bundle.playbooks,
            bundle.failure_modes,
            bundle.doctrines,
            bundle.other_cards,
        ):
            for hit in hits:
                if hit.card_id not in card_ids:
                    card_ids.append(hit.card_id)
                for sid in hit.source_ids:
                    if sid not in source_ids:
                        source_ids.append(sid)
        try:
            self.ledger.record_knowledge_retrieval(
                retrieval_id=bundle.retrieval_id or str(uuid.uuid4()),
                run_id=self.run_id,
                timeline_id=timeline_id,
                game_tick=game_tick,
                layer=layer.value,
                query_json=query.model_dump_json(),
                card_ids_json=json.dumps(card_ids),
                source_ids_json=json.dumps(source_ids),
                fact_count=len(bundle.facts),
                strategy_count=len(bundle.strategies),
                playbook_count=len(bundle.playbooks),
                context_chars=len(context_text),
                corpus_fingerprint=bundle.corpus_fingerprint,
                kb_mode=str(self.settings.kb_mode.value),
                latency_ms=latency_ms,
            )
        except Exception:
            log.debug("knowledge retrieval ledger write failed", exc_info=True)

    def _knowledge_reference(
        self,
        *,
        query: KnowledgeQueryContext,
        max_chars: int,
        timeline_id: str,
        game_tick: int,
        enabled: bool,
    ) -> str | None:
        """Retrieve+record. Returns text only in ACTIVE; None for OFF/SHADOW/errors."""
        mode = self.settings.kb_mode
        if mode == KbMode.OFF or not enabled:
            return None
        try:
            started = time.perf_counter()
            bundle = self._knowledge.retrieve(query)
            text = self._knowledge.build_context(bundle, max_chars=max_chars)
            latency_ms = (time.perf_counter() - started) * 1000
            self._persist_knowledge_row(
                bundle=bundle,
                context_text=text,
                layer=query.layer,
                timeline_id=timeline_id,
                game_tick=game_tick,
                latency_ms=latency_ms,
                query=query,
            )
            if mode == KbMode.ACTIVE and text:
                return text
            return None
        except Exception as exc:  # noqa: BLE001 — planners must continue
            self._kb_failure(
                "KB_RETRIEVAL_FAILED",
                exc,
                {
                    "layer": query.layer.value,
                    "fingerprint": self._knowledge.status().corpus_fingerprint,
                },
            )
            return None

    def _needle_knowledge_lines(
        self,
        observation: Any,
        *,
        timeline_id: str,
        game_tick: int,
    ) -> list[str]:
        if self.settings.kb_mode == KbMode.OFF or not self.settings.kb_needle_enabled:
            return []
        try:
            domain = score_primary_domain(observation).value
            query = self._needle_kb.context(observation, domain=domain)
            ref = self._knowledge_reference(
                query=query,
                max_chars=int(self.settings.kb_needle_context_chars),
                timeline_id=timeline_id,
                game_tick=game_tick,
                enabled=True,
            )
            if not ref:
                return []
            budget = int(self.settings.kb_needle_context_chars)
            clipped = ref if len(ref) <= budget else ref[:budget]
            return [line for line in clipped.splitlines() if line.strip()]
        except Exception as exc:  # noqa: BLE001
            self._kb_failure(
                "KB_RETRIEVAL_FAILED",
                exc,
                {"layer": KnowledgeLayer.NEEDLE.value},
            )
            return []

    def _rag_state_fingerprint(
        self,
        *,
        layer: KnowledgeLayer,
        objective: str | None,
        blockers: list[str],
        food_days: float | None = None,
        hostile: bool | None = None,
    ) -> str:
        return "|".join(
            [
                layer.value,
                str(objective or ""),
                ",".join(blockers[:8]),
                f"{food_days:.2f}" if food_days is not None else "",
                "1" if hostile else "0",
            ]
        )

    def _rag_recently_supplied(
        self,
        layer: KnowledgeLayer,
        *,
        fingerprint: str,
    ) -> list[str]:
        key = layer.value
        if self._rag_recent_fingerprint.get(key) != fingerprint:
            self._rag_recent_ids[key] = []
            self._rag_recent_fingerprint[key] = fingerprint
        return list(self._rag_recent_ids.get(key) or [])

    def _rag_remember(self, layer: KnowledgeLayer, selected_ids: list[str]) -> None:
        key = layer.value
        merged = list(self._rag_recent_ids.get(key) or [])
        for doc_id in selected_ids:
            if doc_id not in merged:
                merged.append(doc_id)
        self._rag_recent_ids[key] = merged[-24:]

    def _persist_rag_row(
        self,
        *,
        result: Any,
        context_text: str,
        layer: KnowledgeLayer,
        timeline_id: str,
        game_tick: int,
        mode: RagMode,
        context_injected: bool,
    ) -> None:
        if self.run_id is None:
            return
        selected_ids = [item.document.document_id for item in result.documents]
        source_ids: list[str] = []
        scores_rows: list[dict[str, Any]] = []
        for item in result.documents:
            for sid in item.document.source_ids:
                if sid not in source_ids:
                    source_ids.append(sid)
            scores_rows.append(
                {
                    "document_id": item.document.document_id,
                    "rank": item.rank,
                    "lexical": item.scores.lexical,
                    "semantic": item.scores.semantic,
                    "metadata": item.scores.metadata,
                    "confidence": item.scores.confidence,
                    "layer": item.scores.layer,
                    "phase": item.scores.phase,
                    "recency_penalty": item.scores.recency_penalty,
                    "final": item.scores.final,
                    "reasons": list(item.scores.reasons),
                }
            )
        diag = result.diagnostics
        model_id = None
        if self._rag.manifest is not None:
            model_id = self._rag.manifest.embedding_model_id
        try:
            self.ledger.record_rag_retrieval(
                retrieval_id=result.retrieval_id or str(uuid.uuid4()),
                run_id=self.run_id,
                timeline_id=timeline_id,
                game_tick=game_tick,
                layer=layer.value,
                query_json=result.query.model_dump_json(),
                selected_ids_json=json.dumps(selected_ids),
                source_ids_json=json.dumps(source_ids),
                component_scores_json=json.dumps(scores_rows),
                lexical_candidate_count=int(diag.lexical_candidate_count or 0),
                vector_candidate_count=int(diag.vector_candidate_count or 0),
                selected_count=len(selected_ids),
                context_chars=len(context_text),
                context_injected=context_injected,
                rag_mode=str(mode.value),
                vector_status=str(getattr(diag.vector_status, "value", diag.vector_status)),
                source_corpus_fingerprint=diag.source_corpus_fingerprint,
                document_set_fingerprint=diag.document_set_fingerprint,
                embedding_model_id=model_id,
                latency_ms=diag.latency_ms,
                deadline_ms=diag.deadline_ms,
                deadline_exceeded=bool(diag.deadline_exceeded),
                failure_category=diag.failure_category,
                planner_output_changed_vs_shadow="unknown",
            )
        except Exception:
            log.debug("rag retrieval ledger write failed", exc_info=True)

    def _rag_reference(
        self,
        *,
        query: Any,
        max_chars: int,
        timeline_id: str,
        game_tick: int,
        layer: KnowledgeLayer,
        food_days: float | None = None,
        hostile: bool | None = None,
    ) -> str | None:
        """Retrieve+record. Returns text only in ACTIVE; None for OFF/SHADOW/errors."""
        mode = layer_rag_mode(self.settings, layer)
        if mode == RagMode.OFF:
            return None
        try:
            fingerprint = self._rag_state_fingerprint(
                layer=layer,
                objective=getattr(query, "current_objective", None),
                blockers=list(getattr(query, "current_blockers", None) or []),
                food_days=food_days,
                hostile=hostile,
            )
            recent = self._rag_recently_supplied(layer, fingerprint=fingerprint)
            result = self._rag.retrieve(query, recently_supplied_ids=recent)
            packed = self._rag.build_context(result, max_chars=max_chars)
            text = packed.text or ""
            selected_ids = [item.document.document_id for item in result.documents]
            self._rag_remember(layer, selected_ids)
            injected = mode == RagMode.ACTIVE and bool(text)
            self._persist_rag_row(
                result=result,
                context_text=text,
                layer=layer,
                timeline_id=timeline_id,
                game_tick=game_tick,
                mode=mode,
                context_injected=injected,
            )
            if injected:
                return text
            return None
        except Exception as exc:  # noqa: BLE001 — planners must continue
            self._rag_failure(
                "RAG_RETRIEVAL_FAILED",
                exc,
                {
                    "layer": layer.value,
                    "fingerprint": self._rag.status().source_corpus_fingerprint,
                },
            )
            return None

    def _needle_rag_line_builder(
        self,
        observation: Any,
        *,
        timeline_id: str,
        game_tick: int,
    ) -> Callable[[list[str]], list[str]]:
        """Return callable: candidates first, then RAG (1–3 cards)."""

        def _build(candidate_names: list[str]) -> list[str]:
            self._last_needle_rag = {
                "retrieval_id": None,
                "injected": False,
                "selected_ids": [],
            }
            mode = layer_rag_mode(self.settings, KnowledgeLayer.NEEDLE)
            if mode == RagMode.OFF:
                return []
            try:
                domain = score_primary_domain(observation).value
                query = self._rag_queries.from_needle(
                    observation,
                    domain=domain,
                    needle_candidate_names=list(candidate_names),
                    current_blockers=list(getattr(observation, "hard_constraints", None) or [])[:6],
                    recent_failures=list(getattr(observation, "suppressed_failures", None) or []),
                )
                fingerprint = self._rag_state_fingerprint(
                    layer=KnowledgeLayer.NEEDLE,
                    objective=query.current_objective,
                    blockers=list(query.current_blockers),
                    food_days=getattr(observation, "food_days", None),
                    hostile=bool(getattr(observation, "threats", None)),
                )
                recent = self._rag_recently_supplied(
                    KnowledgeLayer.NEEDLE, fingerprint=fingerprint
                )
                result = self._rag.retrieve(
                    query,
                    top_k=min(3, int(self.settings.rag_needle_top_k or 3)),
                    recently_supplied_ids=recent,
                )
                budget = int(self.settings.rag_needle_context_chars)
                packed = self._rag.build_context(result, max_chars=budget)
                text = packed.text or ""
                selected_ids = [item.document.document_id for item in result.documents]
                self._rag_remember(KnowledgeLayer.NEEDLE, selected_ids)
                injected = mode == RagMode.ACTIVE and bool(text)
                self._persist_rag_row(
                    result=result,
                    context_text=text,
                    layer=KnowledgeLayer.NEEDLE,
                    timeline_id=timeline_id,
                    game_tick=game_tick,
                    mode=mode,
                    context_injected=injected,
                )
                self._last_needle_rag = {
                    "retrieval_id": result.retrieval_id,
                    "injected": injected,
                    "selected_ids": selected_ids,
                }
                if not injected or not text:
                    return []
                clipped = text if len(text) <= budget else text[:budget]
                return [line for line in clipped.splitlines() if line.strip()]
            except Exception as exc:  # noqa: BLE001
                self._rag_failure(
                    "RAG_RETRIEVAL_FAILED",
                    exc,
                    {"layer": KnowledgeLayer.NEEDLE.value},
                )
                return []

        return _build

    def request_stop(self) -> None:
        """Cooperative exit after the current poll cycle (qualification / dashboard E2E)."""
        self._stop_requested = True

    def _record_strategy(
        self,
        timeline: str,
        game_tick: int,
        chosen: list[Any],
        graph_state: Any,
    ) -> None:
        if self.run_id is None:
            return
        try:
            proposals = [
                {"tool": item.tool, "rationale": item.rationale}
                for item in graph_state.final_proposals
            ]
            title = chosen[0].title if chosen else self.strategy
            principle = chosen[0].principles[0] if chosen and chosen[0].principles else None
            record: dict[str, Any] = {"accepted": proposals}
            needle_raw = getattr(graph_state.needle_proposal, "raw", None) or {}
            if needle_raw.get("meal_tool") is not None:
                record["meal_tool"] = needle_raw["meal_tool"]
            record.update(planner_evidence(graph_state))
            self.ledger.record_planner_decision(
                run_id=self.run_id,
                timeline_id=timeline,
                game_tick=game_tick,
                route=self.planner_route,
                proposal=record,
                confidence=self.needle_confidence,
                result="accepted" if proposals else "empty",
                trigger="scheduled_review",
                strategy_title=title,
                strategy_summary=", ".join(card.title for card in chosen[:4]),
                short_rationale=principle,
                strategy_card_ids=[card.card_id for card in chosen],
                rag_retrieval_id=self._last_needle_rag.get("retrieval_id"),
                rag_context_injected=bool(self._last_needle_rag.get("injected")),
                rag_selected_ids=list(self._last_needle_rag.get("selected_ids") or []),
            )
        except Exception:
            log.debug("strategy record failed", exc_info=True)

    def _publish_dashboard_sample(self, state: ColonyState, timeline: str, extra: dict[str, Any]) -> None:
        """Best-effort compact snapshot for the read-only dashboard. Never affects gameplay."""
        if self.run_id is None:
            return
        try:
            from rimplayer.dashboard.sampler import record_live_sample

            record_live_sample(
                self.ledger,
                state,
                run_id=self.run_id,
                timeline_id=timeline,
                extra=extra,
                ownership=self.arbiter.ownership_snapshot(state.game_tick),
                drafted=self.combat.drafted_flags(),
            )
        except Exception:
            log.debug("dashboard sample failed", exc_info=True)

    async def run(self, *, max_days: int | None = None) -> dict[str, Any]:
        settings = self.settings
        self.run_id = self.ledger.start_run(ai_mode=settings.ai_mode.value)
        self.saves.run_id = self.run_id
        timeline = self.ledger.start_timeline(self.run_id)
        self.saves.timeline_id = timeline
        self.executor.context.run_id = self.run_id
        self.executor.context.timeline_id = timeline
        # SCR-P50-01: IntelligenceRuntime (read-only collectors; no RIMAPI mutations).
        try:
            from rimplayer.intelligence.runtime import IntelligenceRuntime
            from rimplayer.intelligence.store import IntelligenceStore

            intel_store = IntelligenceStore(settings.intelligence_db())
            self._intel = IntelligenceRuntime(
                intel_store,
                run_id=self.run_id,
                timeline_id=timeline,
            )
            self._intel_startup_done = False

            def _intel_on_load() -> None:
                if self._intel is None:
                    return
                tick = int(getattr(self.observer.state, "game_tick", 0) or 0)
                self._intel.invalidate_rollback(after_tick=tick)

            self.saves.on_load_success = _intel_on_load
        except Exception:
            log.warning("IntelligenceRuntime init failed; continuing without intel hooks", exc_info=True)
            self._intel = None
        alerts = AlertTracker(self.ledger, run_id=self.run_id, timeline_id=timeline)
        await self.observer.start_sse()
        self._slot_schema = schema_effective(settings)
        if schema_requested(settings) and not self._slot_schema:
            log.warning(
                "needle_commitment_schema_enabled ignored: needs commitments_enabled and "
                "commitment_actions_enabled"
            )
        needle_runtime = load_needle_runtime(settings, ledger=self.ledger, run_id=self.run_id)
        needle = NeedlePlanner(
            needle_runtime,
            generation=settings.needle_generation,
            context_max_chars=settings.needle_context_max_chars,
            context_target_chars=settings.needle_context_target_chars,
            ledger=self.ledger,
            run_id=self.run_id,
            timeline_id=timeline,
        )
        self._needle_metadata = (
            needle_runtime.runtime_metadata()
            if needle_runtime is not None and hasattr(needle_runtime, "runtime_metadata")
            else {"runtime_status": "UNAVAILABLE"}
        )
        epoch_days = settings.strategic_epoch_days
        if settings.grand_strategy_days is not None and epoch_days is None:
            epoch_days = min(DEFAULT_COMMANDER_EPOCH_DAYS, float(settings.grand_strategy_days))
        council: CouncilManager | None = None
        epochs: StrategicEpochManager | None = None
        grand: GrandStrategyManager | None = None
        if settings.council_enabled:
            # Guardian Council replaces Grand+Commander on the live loop.
            # ledger= selects LedgerCouncilStore so cycles survive process exit.
            council = CouncilManager(settings, ledger=self.ledger, run_id=self.run_id)
            self._council = council
            log.info("council mode enabled model=%s", settings.council_model)
            if settings.commitments_enabled:
                from rimplayer.commitments.linkage import LedgerLinkStore
                from rimplayer.commitments.runtime import CommitmentRuntime
                from rimplayer.commitments.store import LedgerCommitmentStore

                self._commitments = CommitmentRuntime(
                    LedgerCommitmentStore(self.ledger),
                    self.run_id,
                    actions_enabled=settings.commitment_actions_enabled,
                    link_store=LedgerLinkStore(self.ledger),
                    capability_check=capability_block if self._slot_schema else None,
                )
                log.info(
                    "typed commitments enabled actions=%s", settings.commitment_actions_enabled
                )
            if settings.monitoring_enabled:
                from rimplayer.monitoring.runtime import MonitoringRuntime

                self._monitoring = MonitoringRuntime(
                    self.ledger, self.run_id or "run", commitments_enabled=self._commitments is not None
                )
                log.info("monitoring scheduler enabled obligations=%s", len(self._monitoring.scheduler.obligations))
        else:
            epochs = StrategicEpochManager(epoch_days) if epoch_days else None
            grand_days = settings.grand_strategy_days
            if grand_days is not None and epochs is not None:
                grand = GrandStrategyManager(
                    grand_days,
                    epochs.epoch_days,
                    model=settings.grand_strategy_model,
                    allow_emergency=settings.allow_emergency_grand_strategy_reviews,
                    store=LedgerGrandStore(self.ledger),
                )
        if settings.strategic_digest_enabled or settings.scene_graph_enabled:
            from rimplayer.digest.runtime import Phase4ContextRuntime

            self._phase4 = Phase4ContextRuntime(
                digest_enabled=settings.strategic_digest_enabled,
                scene_enabled=settings.scene_graph_enabled,
                ledger=self.ledger,
                monitoring=self._monitoring,
                commitments=self._commitments,
            )
            log.info(
                "phase4 context enabled digest=%s scene=%s",
                settings.strategic_digest_enabled,
                settings.scene_graph_enabled,
            )
        self._restore_run_config(epochs, grand)
        cloud = cloud_planner_for(settings)
        dialogs = BlockingDialogManager(self.ledger, run_id=self.run_id, timeline_id=timeline)
        heartbeat = asyncio.create_task(self._heartbeat_loop(dialogs, epochs, grand, council))
        heartbeat.add_done_callback(self._on_heartbeat_done)
        self.observer.tick_callback = self._progress_detector.note_tick
        if self._commitments is not None or self._monitoring is not None:
            self.observer.fast_poll_callback = self._phase2_on_fast_poll
            self.observer.heartbeat_tick_callback = self._phase2_on_heartbeat
        detector_timer = asyncio.create_task(self._detector_timer_loop())
        self.observer.bind_run(ledger=self.ledger, run_id=self.run_id, timeline_id=timeline)
        from rimplayer.dashboard.broadcaster import broadcaster

        broadcaster.bind(ledger=self.ledger, run_id=self.run_id, timeline_id=timeline)
        started = time.time()
        origin_day: int | None = None
        needle_armed = False
        try:
            while True:
                cycle_started = time.perf_counter()
                if self.observer.transport.lifecycle_exclusive or (self.observer.paused and epochs is None):
                    await asyncio.sleep(settings.fast_poll_seconds)
                    continue
                self.observer.consume_wakeup()
                state = await self.observer.poll_fast()
                if origin_day is None:
                    origin_day = state.day
                if not needle_armed:
                    self._needle_scheduler.arm(state.game_tick)
                    needle_armed = True
                if self._phase4 is not None:
                    self._phase4.on_tick(state)
                # SCR-P50-01: first stable Playing polls → FULL_STARTUP refresh.
                if self._intel is not None and not self._intel_startup_done and state.game_tick > 0:
                    try:
                        intel_result = self._intel.on_startup_playing(state, **self._intel_hook_kwargs(state))
                        self._apply_intel_result(state, intel_result)
                        self._intel_startup_done = True
                        log.info(
                            "intelligence startup refresh snapshot=%s rows=%s ms=%.1f",
                            intel_result.intelligence_snapshot_id,
                            intel_result.rows_written,
                            intel_result.elapsed_ms,
                        )
                    except Exception:
                        log.warning("intelligence on_startup_playing failed", exc_info=True)
                        self._intel_startup_done = True
                await self._apply_controller_config_requests(state, epochs, grand, timeline)
                await self._execute_immediate(state)
                dialog_cycle = await dialogs.handle(
                    state,
                    self.executor,
                    refresh=self.observer.poll_fast,
                )
                state = self.observer.state
                if dialog_cycle.should_pause and not dialogs.held_pause:
                    paused_ok = await self._game_speed(0, state.game_tick, "blocking-dialog")
                    dialogs.held_pause = True
                    if not paused_ok:
                        log.warning("BLOCKING_DIALOG pause failed; planning remains blocked")
                    state = await self.observer.poll_fast()
                elif dialogs.held_pause and not dialog_cycle.blocks_planning:
                    from rimplayer.blocking_dialog import dialog_speed_resume_allowed

                    fresh = await self.observer.poll_fast()
                    other_pause_owner = (
                        self.observer.transport.lifecycle_exclusive
                        or (epochs is not None and epochs._reviewing)
                        or (grand is not None and grand.pause_owner != PauseOwner.NONE)
                        or (council is not None and council.pause_owner != PauseOwner.NONE)
                    )
                    still_blocking = bool(blocking_dialogs(list(fresh.windows)))
                    if dialog_speed_resume_allowed(
                        held_pause=dialogs.held_pause,
                        blocks_planning=dialog_cycle.blocks_planning,
                        still_blocking=still_blocking,
                        other_pause_owner=bool(other_pause_owner),
                    ):
                        speed = epochs.intended_speed if epochs is not None else PLAY_SPEED
                        await self._game_speed(speed, fresh.game_tick, "dialog-resume")
                        dialogs.release_pause()
                        state = await self.observer.poll_fast()
                provider_blocked = self.lifecycle.provider_calls_blocked
                if provider_blocked:
                    log.info(
                        "provider fence active stall=%s recovery=%s; skip council/OpenRouter",
                        self.lifecycle.stall_active,
                        self.lifecycle.recovery_in_progress,
                    )
                if (
                    council is not None
                    and not dialog_cycle.blocks_planning
                    and not provider_blocked
                ):
                    council.intended_speed = PLAY_SPEED
                    if council.needs_review(state.game_tick):
                        await self._council_boundary(council, state, timeline)
                        self.last_plan_tick = -10**9
                        log.info(
                            "council review cycles=%s status=%s source=%s",
                            council.stats.cycles,
                            council.stats.status_label,
                            None if council.directive is None else council.directive.install_source.value,
                        )
                elif (
                    epochs is not None
                    and not dialog_cycle.blocks_planning
                    and not provider_blocked
                ):
                    if epochs.policy is None:
                        epochs.intended_speed = PLAY_SPEED
                    else:
                        game = state.raw_fast.get("/api/v1/game/state")
                        if isinstance(game, dict) and game.get("speed") is not None:
                            epochs.note_speed(int(game["speed"]))
                    if grand is not None:
                        grand.intended_speed = epochs.intended_speed
                    self._watch_profile(epochs, grand)
                    self._watch_regime(epochs, state, grand)
                    review_due = epochs.needs_review(state.game_tick)
                    if grand is not None:
                        review_due = grand.needs_grand(state.game_tick) or review_due
                    if grand is not None and review_due:
                        if self._intel is not None:
                            try:
                                intel_result = self._intel.before_grand(
                                    state, **self._intel_hook_kwargs(state)
                                )
                                self._apply_intel_result(state, intel_result)
                            except Exception:
                                log.warning("intelligence before_grand failed", exc_info=True)
                        await self._grand_boundary(grand, epochs, state, timeline)
                    elif epochs.needs_review(state.game_tick):
                        if self._intel is not None:
                            try:
                                intel_result = self._intel.before_commander(
                                    state, **self._intel_hook_kwargs(state)
                                )
                                self._apply_intel_result(state, intel_result)
                                self._intel.mark_epoch(state.game_tick)
                            except Exception:
                                log.warning("intelligence before_commander failed", exc_info=True)
                        await self._epoch_review(epochs, state, timeline)
                    if review_due:
                        self.last_plan_tick = -10**9
                        log.info(
                            "strategic review phase=%s started=%s completed=%s commander=%s "
                            "pause_failures=%s resume_failures=%s",
                            epochs.phase.value,
                            epochs.stats.epochs_started,
                            epochs.stats.epochs_completed,
                            epochs.stats.commander_status,
                            epochs.stats.pause_failures,
                            epochs.stats.resume_failures,
                        )
                        state = await self.observer.poll_fast()
                await self.observer.poll_strategic()
                state = self.observer.state
                if self._intel is not None:
                    try:
                        intel_result = self._intel.on_strategic_poll(
                            state, **self._intel_hook_kwargs(state)
                        )
                        self._apply_intel_result(state, intel_result)
                    except Exception:
                        log.debug("intelligence on_strategic_poll failed", exc_info=True)
                # SCR-P50-03: pending-horizon reconcile via Ledger.complete_pending.
                try:
                    from rimplayer.watchdogs import evaluate_pending_horizon

                    pending_rows = self.ledger.list_pending(timeline)
                    finding = evaluate_pending_horizon(
                        pending_actions=pending_rows,
                        current_tick=state.game_tick,
                    )
                    if finding is not None:
                        overdue = (finding.details or {}).get("overdue") or []
                        for row in overdue:
                            intent_id = row.get("id")
                            if intent_id:
                                self.ledger.complete_pending(str(intent_id))
                        log.warning(
                            "watchdog %s: reconciled %s overdue pending",
                            finding.code,
                            len(overdue),
                        )
                        self.ledger.record_failure(
                            run_id=self.run_id,
                            timeline_id=timeline,
                            game_tick=state.game_tick,
                            category=finding.code,
                            message=finding.message,
                            component="watchdog",
                            operation="pending_horizon",
                            recoverable=True,
                            diagnostic=finding.details,
                        )
                except Exception:
                    log.debug("pending-horizon watchdog failed", exc_info=True)
                alerts.observe(state)
                self.analyst.analyze(state, self.observer.world_cache)
                wd = self.watchdog.inspect(state, self.lifecycle.session)
                extra = {
                    "intent": self.last_action,
                    "strategy": self.strategy,
                    "planner_route": self.planner_route,
                    "needle_confidence": self.needle_confidence,
                    "ai_health": settings.ai_mode.value,
                    "ai_mode": settings.ai_mode.value,
                    "last_save": self.saves.latest_verified(),
                    "last_action": self.last_action,
                    "watchdog": wd.reason,
                    "needle_runtime": (
                        None
                        if epochs is None
                        else (epochs.stats.needle_runtime or self._needle_metadata.get("runtime_status"))
                    ),
                    "needle_generation": self._needle_metadata.get("generation"),
                    "needle_layers": self._needle_metadata.get("layers"),
                    "needle_weights_path": self._needle_metadata.get("weights_path"),
                    "needle_weights_sha256": self._needle_metadata.get("weights_sha256"),
                    "epoch_phase": None if epochs is None else epochs.phase.value,
                    "commander_status": None if epochs is None else epochs.stats.commander_status,
                    "grand_strategy_phase": None if grand is None else grand.phase.value,
                    "council_status": None if council is None else council.status_block(),
                    "dialog_manager": True,
                    "blocking_dialog": dialogs.status_line(),
                    "dialog_pause_owner": dialogs.pause_owner.value,
                    # Optional F012–F015 enrichments when already known (never invent).
                    "rag_mode": getattr(settings, "rag_mode", None),
                    "rag_selected_count": self._last_needle_rag.get("selected_count"),
                    "rag_latency_ms": self._last_needle_rag.get("latency_ms"),
                    "ai_cadence": {
                        "grand_days": None if grand is None else grand.grand_days,
                        "strategist_days": None if epochs is None else epochs.epoch_days,
                        "needle_hours": float(
                            getattr(settings, "needle_interval_hours", NEEDLE_INTERVAL_HOURS)
                        ),
                        "needle_next_due_tick": self._needle_scheduler.needle_next_due_tick,
                        "strategist_next_due_tick": (
                            None if epochs is None else epochs.strategist_next_due_tick
                        ),
                        "grand_next_due_tick": None if grand is None else grand.grand_next_due_tick,
                        "needle_stats": self._needle_scheduler.stats.model_dump(mode="json"),
                        "grand_stats": None if grand is None else grand.stats.model_dump(mode="json"),
                        "strategist_stats": None if epochs is None else epochs.stats.model_dump(mode="json"),
                    },
                }
                loop_ms = (time.perf_counter() - cycle_started) * 1000.0
                extra["controller_loop_ms"] = loop_ms
                extra["loop_duration_ms"] = loop_ms
                if self._last_intel_refresh_ms is not None:
                    extra["intelligence_refresh_ms"] = self._last_intel_refresh_ms
                log.info(dashboard_line(state, extra))
                self._publish_dashboard_sample(state, timeline, extra)
                if (
                    not dialog_cycle.blocks_planning
                    and epochs is not None
                    and epochs.policy is not None
                    and not epochs._reviewing
                    and (state.paused or state.speed == 0)
                ):
                    self._speed_restores += 1
                    restored = await self._game_speed(
                        epochs.intended_speed,
                        state.game_tick,
                        f"keep-{self._speed_restores}",
                    )
                    log.info(
                        "restored speed=%s after event pause ok=%s",
                        epochs.intended_speed,
                        restored,
                    )
                    state = await self.observer.poll_fast()
                if dialog_cycle.blocks_planning:
                    intents = []
                else:
                    intents = collect_deterministic_intents(
                        state,
                        self.combat,
                        self.day0,
                        include_day0=True,
                        fire_backstop=self.fire_backstop,
                    )
                if not dialog_cycle.blocks_planning and self._survival_ran_tick == state.game_tick:
                    intents = [item for item in intents if item.priority not in _IMMEDIATE_RANKS]
                needle_allowed = (
                    (council is not None and council.directive is not None)
                    or epochs is None
                    or epochs.policy is not None
                )
                if council is not None and council.directive is not None:
                    policy_version = policy_version_token(
                        list(council.directive.hard_constraints),
                        [item.objective_id for item in council.directive.objectives],
                    )
                    if policy_version != self._last_policy_version:
                        self._needle_scheduler.note_event(
                            state.game_tick,
                            bypass_cooldown=True,
                            reason="POLICY_CHANGED",
                        )
                        self._last_policy_version = policy_version
                elif epochs is not None and epochs.policy is not None:
                    policy_version = policy_version_token(
                        [item.statement for item in epochs.policy.plan.hard_constraints],
                        [item.objective_id for item in epochs.policy.plan.objectives],
                    )
                    if policy_version != self._last_policy_version:
                        self._needle_scheduler.note_event(
                            state.game_tick,
                            bypass_cooldown=True,
                            reason="POLICY_CHANGED",
                        )
                        self._last_policy_version = policy_version
                needle_due = self._needle_scheduler.due(state.game_tick)
                if (
                    not dialog_cycle.blocks_planning
                    and not self.lifecycle.provider_calls_blocked
                    and needle_allowed
                    and settings.ai_mode != AiMode.NONE
                    and needle_due.due
                ):
                    self._needle_scheduler.mark_started(
                        needle_due.tick or state.game_tick,
                        needle_due.reason,
                        current_tick=state.game_tick,
                    )
                    log.info(
                        "operational planning tick=%s needle=%s reason=%s (async, no pause)",
                        state.game_tick,
                        runtime_status_label(needle_runtime),
                        needle_due.reason,
                    )
                    chosen = select_cards(self._strategy_cards, situation_from_state(state))
                    brief = ""
                    hard_constraints: list[str] = []
                    objective_ids: list[str] = []
                    epoch_id = ""
                    if council is not None and council.directive is not None:
                        council_brief = needle_brief_from_directive(
                            council.directive,
                            amendment=council.amendment,
                        )
                        brief = council_brief.commander_brief
                        hard_constraints = list(council_brief.hard_constraints)
                        objective_ids = [item.objective_id for item in council.directive.objectives]
                        epoch_id = council.directive.directive_id
                        self.strategy = "guardian_council"
                    elif epochs is not None and epochs.policy is not None:
                        if grand is not None and grand.plan is not None:
                            brief = needle_brief_from_commander(epochs.policy.plan).commander_brief
                        else:
                            brief = epochs.policy.plan.needle_operating_brief
                        hard_constraints = [item.statement for item in epochs.policy.plan.hard_constraints]
                        objective_ids = [item.objective_id for item in epochs.policy.plan.objectives]
                        epoch_id = epochs.policy.epoch_id
                        self.strategy = epochs.policy.profile_name
                    policy_version = policy_version_token(hard_constraints, objective_ids)
                    stamp_start = capture_needle_stamp(
                        state,
                        timeline_id=timeline,
                        epoch_id=epoch_id,
                        policy_version=policy_version,
                    )
                    obs = build_observation(
                        state,
                        [],
                        [],
                        alert_view=alerts.planner_view(state),
                        strategy_cards=[card.brief() for card in chosen],
                        commander_brief=brief,
                    )
                    if hard_constraints:
                        obs = obs.model_copy(update={"hard_constraints": hard_constraints})
                    commitment_targets: list[Any] = []
                    slot_binding: CycleBinding | None = None
                    if self._commitments is not None:
                        commitment_lines = self._commitments.needle_lines(state.game_tick)
                        if commitment_lines:
                            obs = obs.model_copy(update={"active_commitments": commitment_lines})
                        commitment_targets = self._commitments.needle_targets(state)
                        if commitment_targets:
                            fields = target_fields(commitment_targets, state.game_tick)
                            slot_binding = self._bind_commitment_slots(commitment_targets, fields)
                            obs = obs.model_copy(update=fields)
                    if self._monitoring is not None:
                        signals = self._monitoring.signals()
                        if signals:
                            obs = obs.model_copy(update={"monitoring_signals": signals})
                        self._monitoring.record_needle_surfacing(state.game_tick, signals)
                    if self._phase4 is not None:
                        digest_lines, scene_lines = self._phase4.needle_lines(state, timeline)
                        if digest_lines or scene_lines:
                            obs = obs.model_copy(update={"digest_lines": digest_lines, "scene_lines": scene_lines})
                    knowledge_lines = self._needle_knowledge_lines(
                        obs,
                        timeline_id=timeline,
                        game_tick=state.game_tick,
                    )
                    # One planning cycle = one immutable snapshot (C-7). Plan and route on the copy.
                    planning_snapshot = state.model_copy(deep=True)
                    graph_state = await graph_plan(
                        obs,
                        planning_snapshot,
                        settings,
                        needle,
                        cloud,
                        canonical_alerts=alerts.active_canonical,
                        knowledge_lines=knowledge_lines,
                        rag_line_builder=self._needle_rag_line_builder(
                            obs,
                            timeline_id=timeline,
                            game_tick=state.game_tick,
                        ),
                    )
                    state = await self.observer.poll_fast()
                    stamp_now = capture_needle_stamp(
                        state,
                        timeline_id=timeline,
                        epoch_id=epoch_id,
                        policy_version=policy_version,
                    )
                    needle_stale = stale_needle_reason(stamp_start, stamp_now)
                    if stale(obs.observation_game_tick, state, planning_snapshot) or needle_stale:
                        log.info(
                            "discarding stale planner response reason=%s evidence=%s",
                            needle_stale or "tick",
                            json.dumps(planner_evidence(graph_state), sort_keys=True, default=str),
                        )
                        if needle_stale:
                            graph_state = graph_state.model_copy(
                                update={
                                    "final_proposals": executable_proposals(
                                        graph_state.final_proposals,
                                        needle_stale,
                                    )
                                }
                            )
                    else:
                        self.planner_route = (
                            "needle"
                            if graph_state.needle_proposal
                            else ("cloud" if graph_state.cloud_proposal else "none")
                        )
                        self.needle_confidence = graph_state.needle_confidence
                        self.strategy = chosen[0].title if chosen else self.planner_route
                        self._record_strategy(timeline, state.game_tick, chosen, graph_state)
                        accepted = self._accept_needle(
                            epochs, graph_state.final_proposals, planning_snapshot
                        )
                        if epochs is not None:
                            runtime_name = runtime_status_label(needle_runtime)
                            empty = not graph_state.final_proposals
                            epochs.note_needle(
                                runtime=runtime_name,
                                empty=empty,
                                escalated=any(
                                    item.tool == "request_strategic_review"
                                    for item in graph_state.final_proposals
                                ),
                            )
                        planner_source = f"planner:{self.planner_route}"
                        linked_intents = self._commitment_routed(
                            accepted,
                            planning_snapshot,
                            planner_source,
                            commitment_targets,
                            state.game_tick,
                            **self._slot_route_kwargs(slot_binding, graph_state.needle_proposal),
                        )
                        if linked_intents is None:
                            routable = self._without_reserved_work(
                                [item for item in accepted if item.tool != ADVANCE_COMMITMENT_TOOL]
                            )
                            intents.extend(proposals_to_intents(routable, planning_snapshot, planner_source))
                        else:
                            intents.extend(linked_intents)
                    self.last_plan_tick = state.game_tick
                if epochs is not None and state.derived.hostile_presence:
                    if any(item.kind == "set_draft" for item in intents):
                        epochs.stats.reflex_overrides += 1
                        if grand is not None and grand.plan is not None and grand.plan.hard_constraints:
                            grand.record_survival_override(
                                tick=state.game_tick,
                                reflex="set_draft",
                                statement=grand.plan.hard_constraints[0].statement,
                            )
                if council is not None and council.directive is not None and state.derived.hostile_presence:
                    if any(item.kind == "set_draft" for item in intents):
                        constraint = (
                            council.directive.hard_constraints[0]
                            if council.directive.hard_constraints
                            else "P0/P1 reflexes preempt council"
                        )
                        council.record_override(
                            tick=state.game_tick,
                            reflex="set_draft",
                            constraint=constraint,
                            statement="P0/P1 reflex acted against council constraint",
                        )
                if self.steward is not None:
                    self.steward.run_id = self.run_id
                    self.steward.drop_unexecuted()
                    intents.extend(self.steward.plan(state, intents, day0_completed=self.day0.completed))
                zone_gate = GrowingZoneCheckGate(state) if food_thaw_02_enabled() else None
                for item in sort_intents(intents):
                    if zone_gate is not None and not await zone_gate.prepare(self.executor, item):
                        continue
                    result = await self.executor.execute(item)
                    if zone_gate is not None:
                        zone_gate.note_result(item, result)
                    if self.steward is not None:
                        self.steward.note_result(item, result, self.executor.last_outcome)
                    self.last_action = f"{item.kind}:{result.value}"
                    self._note_commitment_outcome(item, result, state.game_tick)
                    if result == ActionResult.DEFERRED_PAUSED_UNKNOWN:
                        continue
                    self.day0.note_result(item, result, self.executor.last_api_error)
                    if self.fire_backstop is not None:
                        note_fire_backstop(self.fire_backstop, item, result)
                    self.combat.note_draft_result(item, result)
                    # SCR-P50-03: action-effect spam / no-effect loop watchdog.
                    had_effect = result in {
                        ActionResult.SUCCESS,
                        ActionResult.ACCEPTED_PENDING,
                        ActionResult.ALREADY_SATISFIED,
                    } and getattr(self.executor, "last_outcome", None) != MutationOutcome.NO_EFFECT
                    finding = self._action_spam.note(
                        semantic=item.semantic or item.kind,
                        target=getattr(item, "target_pawn_ids", None) or item.args,
                        desired_state=(item.args or {}).get("body") if isinstance(item.args, dict) else item.args,
                        had_effect=had_effect,
                    )
                    if finding is not None:
                        log.warning(
                            "watchdog %s: %s details=%s",
                            finding.code,
                            finding.message,
                            finding.details,
                        )
                        try:
                            self.ledger.record_failure(
                                run_id=self.run_id,
                                timeline_id=timeline,
                                game_tick=state.game_tick,
                                category=finding.code,
                                message=finding.message,
                                component="watchdog",
                                operation="action_effect",
                                recoverable=True,
                                diagnostic=finding.details,
                            )
                        except Exception:
                            log.debug("watchdog failure record failed", exc_info=True)
                    if result == ActionResult.DEFERRED:
                        continue
                release_combat_if_idle(self.combat, state, self.executor)
                if state.game_tick - self.last_save_tick >= settings.save_interval_game_ticks:
                    saved = await self.saves.save(self.executor, state.game_tick)
                    if saved:
                        self.last_save_tick = state.game_tick
                # Pure zero-progress: wall-clock from last tick advance (not watchdog alone).
                self._check_pause_lease_expiry(int(state.game_tick))
                pause_owner = None
                pause_lease = False
                ctx = getattr(self.executor, "context", None)
                if ctx is not None:
                    pause_owner = getattr(ctx, "pause_owner", None)
                    pause_lease = getattr(ctx, "pause_lease", None) is not None
                game = state.raw_fast.get("/api/v1/game/state") if state.raw_fast else None
                program = ""
                if isinstance(game, dict):
                    program = str(game.get("program_state") or "")
                force_pause = any(
                    isinstance(item, dict) and item.get("force_pause") for item in state.windows
                )
                from datetime import UTC, datetime

                diagnosis = self._progress_detector.observe(
                    ProgressObservation(
                        game_tick=int(state.game_tick),
                        monotonic=time.monotonic(),
                        utc=datetime.now(UTC).isoformat(),
                        paused=bool(state.paused),
                        pause_owner=str(pause_owner) if pause_owner else None,
                        pause_lease=pause_lease,
                        lifecycle_exclusive=bool(
                            getattr(self.observer.transport, "lifecycle_exclusive", False)
                        ),
                        program_state=program or None,
                        force_pause_dialog=force_pause,
                    )
                )
                if diagnosis.reason == "tick_advanced":
                    self.lifecycle.note_external_progress(int(state.game_tick))
                need_recover = diagnosis.should_diagnose
                if wd.should_queue_recover or wd.should_relaunch:
                    verified = self.saves.latest_verified()
                    if verified or wd.should_queue_recover:
                        need_recover = True
                if need_recover:
                    timing = self._progress_detector.timing_fields()
                    if diagnosis.last_progress_to_candidate_ms is not None:
                        timing["last_progress_to_candidate_ms"] = (
                            diagnosis.last_progress_to_candidate_ms
                        )
                    if diagnosis.last_progress_to_first_repeat_ms is not None:
                        timing["last_progress_to_first_repeat_ms"] = (
                            diagnosis.last_progress_to_first_repeat_ms
                        )
                    for key in (
                        "exclusion_type",
                        "exclusion_started",
                        "exclusion_grace_ms",
                        "exclusion_expired",
                    ):
                        val = getattr(diagnosis, key, None)
                        if val is not None:
                            timing[key] = val
                    origin = diagnosis.last_progress_monotonic
                    deadline = diagnosis.global_deadline_monotonic
                    try:
                        # Forensics only on ProgressDetector diagnose — not watchdog-only.
                        if (
                            diagnosis.should_diagnose
                            and origin is not None
                            and deadline is not None
                        ):
                            self.lifecycle.bind_progress_deadline(
                                progress_origin_monotonic=origin,
                                global_deadline_monotonic=deadline,
                                detector_timing=timing,
                            )
                            await self.lifecycle.run_stall_visual_forensics()
                        await self.lifecycle.recover(
                            progress_origin_monotonic=origin,
                            global_deadline_monotonic=deadline,
                            detector_timing=timing,
                            require_verified_save=not diagnosis.should_diagnose,
                        )
                    except SimulationStalledError:
                        log.error(
                            "ENGINEERING_SIMULATION_STALLED tick=%s telemetry=%s",
                            state.game_tick,
                            getattr(self.lifecycle, "last_recovery_telemetry", {}),
                        )
                        raise
                    except LifecycleError as exc:
                        log.warning("recovery failed: %s", exc)
                    else:
                        # Verified progress elsewhere resets via next observe().
                        if int(self.observer.state.game_tick) > int(state.game_tick):
                            self._progress_detector.note_progress(
                                int(self.observer.state.game_tick)
                            )
                            self.lifecycle.note_external_progress(
                                int(self.observer.state.game_tick)
                            )
                if state.derived.living_colonists == 0:
                    break
                if (
                    max_days is not None
                    and origin_day is not None
                    and played_requested_days(day=state.day, start_day=origin_day, max_days=max_days)
                ):
                    break
                if self._stop_requested:
                    break
                self._previous_state = state.model_copy()
                await asyncio.sleep(settings.fast_poll_seconds)
        finally:
            heartbeat.cancel()
            detector_timer.cancel()
            self.observer.tick_callback = None
            self.observer.fast_poll_callback = None
            self.observer.heartbeat_tick_callback = None
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
            with contextlib.suppress(asyncio.CancelledError):
                await detector_timer
            alerts.close(self.observer.state.game_tick)
            await self.observer.stop_sse()
        payload = {
            "run_id": self.run_id,
            "timeline_id": timeline,
            "elapsed_s": time.time() - started,
            "start_day": origin_day,
            "max_days": max_days,
            "day": self.observer.state.day,
            "population": self.observer.state.derived.living_colonists,
            "food_days": self.observer.state.derived.food_days,
            "alerts": alerts.summary(),
            "blocking_dialogs": dialogs.summary(),
            "strategic_epochs": None if epochs is None else epochs.stats.model_dump(mode="json"),
            "grand_strategy": None if grand is None else grand.stats.model_dump(mode="json"),
            "needle_schedule": self._needle_scheduler.stats.model_dump(mode="json"),
            "pause_resume": {
                "grand_pause": 0 if grand is None else grand.stats.pause_calls,
                "grand_resume": 0 if grand is None else grand.stats.resume_calls,
                "strategist_pause_failures": 0 if epochs is None else epochs.stats.pause_failures,
                "strategist_resume_failures": 0 if epochs is None else epochs.stats.resume_failures,
            },
        }
        if epochs is not None:
            opening = epochs.opening
            payload["start_tick"] = None if opening is None else opening.game_tick
            payload["end_tick"] = self.observer.state.game_tick
            payload["epoch_length_days"] = epochs.epoch_days
            payload["population_start"] = None if opening is None else opening.population
            payload["food_start"] = None if opening is None else opening.food_days
            payload["population_end"] = self.observer.state.derived.living_colonists
            payload["food_end"] = self.observer.state.derived.food_days
            stats = epochs.stats
            from rimplayer.strategy.needle_runtime import counts_as_real_local

            payload["final_status"] = (
                "PASS"
                if (
                    stats.epochs_completed >= 2
                    and stats.real_needle_calls >= 1
                    and stats.commander_calls >= 3
                    and stats.commander_failures == 0
                    and stats.pause_failures == 0
                    and stats.resume_failures == 0
                    and stats.duplicate_reviews == 0
                    and counts_as_real_local(stats.needle_runtime or "")
                    and stats.commander_status == "OK"
                )
                else "RECORDED"
            )
            self._write_epoch_artifact(payload, settings)
        write_run_report(self.run_id, payload, settings)
        return payload

    def _phase2_on_fast_poll(self, state: ColonyState) -> None:
        self._phase2_pass(state, now_tick=None)

    def _phase2_on_heartbeat(self, tick: int) -> None:
        state = self.observer.state
        base = int(state.game_tick)
        if base <= 0 or tick <= base or tick - base > HEARTBEAT_MAX_LEAD_TICKS:
            return
        self._phase2_pass(state, now_tick=tick)

    def _phase2_pass(self, state: ColonyState, *, now_tick: int | None) -> None:
        """Commitment monitor + monitoring scheduler on cached observer data; never issues a request."""
        if self._commitments is not None:
            self._commitments.on_tick(state, now_tick=now_tick)
        if self._monitoring is not None:
            loader = None if self._commitments is None else self._commitments.ledger.all
            self._monitoring.on_tick(
                state,
                strategic_tick=self.observer.last_strategic_tick,
                commitments_loader=loader,
                request_counts=dict(getattr(self.observer.transport, "route_counts", {}) or {}),
                now_tick=now_tick,
            )

    def _bind_commitment_slots(self, targets: list[Any], fields: dict[str, list[str]]) -> CycleBinding | None:
        """NEEDLE-SCHEMA-01 §4.2: bind T1..T3 for this cycle and offer advance_commitment first."""
        runtime = self._commitments
        if not self._slot_schema or runtime is None or runtime.linker is None:
            return None
        binding = bind_slots(targets, runtime.linker.cycle)
        if binding.presented:
            fields["commitment_tools"] = [ADVANCE_COMMITMENT_TOOL, *fields.get("commitment_tools", [])]
            log.info("needle slot binding %s", json.dumps(binding.as_dict(), sort_keys=True))
        return binding

    @staticmethod
    def _slot_route_kwargs(binding: CycleBinding | None, needle_decision: Any | None) -> dict[str, Any]:
        if binding is None:
            return {}
        raw = getattr(needle_decision, "raw", None) or {}
        if raw.get("commitment_slots") == "dropped":
            log.info("needle slot binding cleared cycle=%s: target section dropped", binding.cycle)
            binding = binding.cleared()
        names = raw.get("retrieved_tools")
        return {
            "slot_binding": binding,
            "candidate_names": list(names) if isinstance(names, list) else None,
        }

    def _slot_verdicts(
        self,
        runtime: Any,
        proposals: list[Any],
        snapshot: ColonyState,
        targets: list[Any],
        binding: CycleBinding,
        candidate_names: list[str] | None,
        tick: int | None = None,
    ) -> list[Any]:
        """Deny-by-default V1–V9, then expand to the bound path and attribute it EXPLICIT via the slot."""
        rows = {row.commitment_id: row for row in runtime.ledger.all()}

        def _validate(expanded: SemanticProposal) -> list[str]:
            return validate_decision(
                PlannerDecision(proposals=[expanded]), snapshot, candidate_tools=candidate_names
            )

        outcomes = resolve_slot_proposals(
            proposals,
            binding,
            rows,
            snapshot,
            needle_route=self.planner_route == "needle",
            candidate_names=candidate_names,
            validate=_validate,
        )
        verdicts: list[Any] = []
        for outcome in outcomes:
            bound = outcome.binding
            if outcome.accepted and outcome.expanded is not None:
                linked = runtime.validate_proposals([outcome.expanded], snapshot, targets) or []
                if len(linked) == 1 and linked[0].verdict == LINKED:
                    linked[0].via_slot = outcome.slot
                    verdicts.append(linked[0])
                    continue
                reason = linked[0].reason if linked else "slot_link_failed"
            else:
                reason = outcome.reason or "slot_rejected"
                if bound is not None and reason.startswith(NO_CAPABLE_PAWN):
                    self._block_no_capable(runtime, rows.get(bound.commitment_id), reason, snapshot, tick)
            verdicts.append(
                ProposalVerdict(
                    proposal=outcome.proposal,
                    verdict=REJECTED,
                    link_method=EXPLICIT,
                    commitment_id=None if bound is None else bound.commitment_id,
                    objective_id=None if bound is None else bound.objective_id,
                    reason=reason,
                    ref=outcome.slot,
                    via_slot=outcome.slot,
                )
            )
        return verdicts

    def _commitment_routed(
        self,
        accepted: list[Any],
        snapshot: ColonyState,
        source: str,
        targets: list[Any],
        tick: int,
        *,
        slot_binding: CycleBinding | None = None,
        candidate_names: list[str] | None = None,
    ) -> list[ActionIntent] | None:
        """THAW-03: validate/attribute Needle proposals, route each unchanged; None = legacy batch path.

        With a NEEDLE-SCHEMA-01 ``slot_binding``, ``advance_commitment`` proposals are validated and
        expanded here and never reach ``capability_router`` unexpanded.
        """
        runtime = self._commitments
        if runtime is None:
            return None
        if slot_binding is None:
            verdicts = runtime.validate_proposals(accepted, snapshot, targets)
        else:
            others = [item for item in accepted if item.tool != ADVANCE_COMMITMENT_TOOL]
            slot_items = [item for item in accepted if item.tool == ADVANCE_COMMITMENT_TOOL]
            verdicts = runtime.validate_proposals(others, snapshot, targets)
            if verdicts is not None and slot_items:
                verdicts.extend(
                    self._slot_verdicts(
                        runtime, slot_items, snapshot, targets, slot_binding, candidate_names, tick=tick
                    )
                )
        if verdicts is None:
            return None
        verdicts = [self._reserve_work_verdict(verdict) for verdict in verdicts]
        routed_all: list[ActionIntent] = []
        for verdict in verdicts:
            if not verdict.routable:
                log.info(
                    "needle proposal rejected by commitment check tool=%s reason=%s",
                    verdict.proposal.tool,
                    verdict.reason,
                )
            routed = proposals_to_intents([verdict.proposal], snapshot, source) if verdict.routable else []
            if routed and verdict.via_slot is not None:
                # HIERARCHY-THAW-06 §2.2: slot expansions write only to pawns that can take the work type.
                routed = capable_intents(routed, snapshot)
            runtime.record_link(verdict, tick, routed, self.planner_route)
            routed_all.extend(routed)
        runtime.end_needle_cycle(targets, verdicts, tick)
        return routed_all

    @staticmethod
    def _block_no_capable(
        runtime: Any, row: Any, reason: str, snapshot: ColonyState, tick: int | None
    ) -> None:
        """HIERARCHY-THAW-06 §2.3: a slot rejected for no capable pawn blocks its commitment."""
        if row is None or row.completion_predicate_id != WORK_PREDICATE:
            return
        work = str(row.completion_args.get("work") or "")
        blocked = runtime.block_for_capability(
            row.commitment_id,
            reason,
            int(snapshot.game_tick if tick is None else tick),
            {"work": work, "living": len(snapshot.living()), "capable": len(capable_pawn_ids(snapshot, work))},
        )
        if blocked is not None:
            log.info("commitment blocked id=%s reason=%s", row.commitment_id, reason)

    @staticmethod
    def _reserve_work_verdict(verdict: ProposalVerdict) -> ProposalVerdict:
        """HIERARCHY-THAW-04: a proposal naming a reserved work type is REJECTED, whatever it linked to."""
        if not verdict.routable:
            return verdict
        issue = reserved_work_issue(verdict.proposal.args)
        if issue is None:
            return verdict
        return replace(verdict, verdict=REJECTED, reason=issue)

    @staticmethod
    def _without_reserved_work(proposals: list[Any]) -> list[Any]:
        kept: list[Any] = []
        for item in proposals:
            issue = reserved_work_issue(getattr(item, "args", None))
            if issue is None:
                kept.append(item)
            else:
                log.info("needle proposal rejected tool=%s reason=%s", item.tool, issue)
        return kept

    def _note_commitment_outcome(self, item: ActionIntent, result: ActionResult, tick: int) -> None:
        runtime = self._commitments
        if runtime is None or runtime.linker is None:
            return
        persisted = self.ledger.action_outcome(item.intent_id)
        runtime.note_intent_outcome(
            item.intent_id,
            result.value if persisted is None else persisted[0],
            None if persisted is None else persisted[1],
            tick,
        )

    def _on_heartbeat_done(self, task: asyncio.Task[None]) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None:
            return
        from rimplayer.failures import record_exception

        record_exception(
            self.ledger,
            component="heartbeat",
            category="HEARTBEAT_TASK_DEATH",
            message=f"{type(exc).__name__}: {exc}",
            run_id=self.run_id,
            timeline_id=self.executor.context.timeline_id,
            game_tick=self.observer.state.game_tick if self.observer.state.game_tick else None,
            exc=exc,
            operation="heartbeat_loop",
            recoverable=False,
        )

    async def _detector_timer_loop(self) -> None:
        """Create the stall candidate when due even while the GameLoop is busy. Memory only, no RIMAPI."""
        while self.run_id is not None:
            self._progress_detector.check_timer()
            await asyncio.sleep(DETECTOR_TIMER_PERIOD_SECONDS)

    async def _heartbeat_loop(
        self,
        dialogs: BlockingDialogManager,
        epochs: StrategicEpochManager | None,
        grand: GrandStrategyManager | None,
        council: CouncilManager | None = None,
    ) -> None:
        """Wall-clock liveness signal independent of game polls and cloud waits."""
        while self.run_id is not None:
            if self.observer.transport.lifecycle_exclusive:
                state = "GAME_PAUSED_LIFECYCLE"
            elif dialogs.held_pause or dialogs.should_pause:
                state = "GAME_PAUSED_DIALOG"
            elif (
                (epochs is not None and epochs._reviewing)
                or (grand is not None and grand.pause_owner != PauseOwner.NONE)
                or (council is not None and council.pause_owner != PauseOwner.NONE)
            ):
                state = "GAME_PAUSED_AI_REVIEW"
            else:
                state = "LIVE"
            self.ledger.touch_controller_heartbeat(self.run_id, state_hint=state)
            await asyncio.sleep(5.0)

    def _accept_needle(
        self,
        epochs: StrategicEpochManager | None,
        proposals: list[Any],
        state: ColonyState,
    ) -> list[Any]:
        if epochs is None or epochs.policy is None:
            return list(proposals)
        accepted: list[Any] = []
        constraints = epochs.policy.plan.hard_constraints
        for proposal in proposals:
            verdict = validate_proposal(
                OperationalProposal(tool=proposal.tool, rationale=proposal.rationale),
                constraints,
                population=state.derived.living_colonists,
                food_days=state.derived.food_days,
            )
            if verdict.accepted:
                accepted.append(proposal)
            else:
                epochs.stats.policy_rejections += 1
        return accepted

    async def _epoch_review(self, epochs: StrategicEpochManager, state: ColonyState, timeline: str) -> None:
        snapshot = ColonySnapshot(
            game_tick=state.game_tick,
            day=float(state.day),
            population=state.derived.living_colonists,
            food_days=state.derived.food_days,
            speed=state.speed,
            paused=state.paused,
        )

        async def pause() -> bool:
            return await self._game_speed(0, state.game_tick, "pause")

        async def resume(speed: int) -> bool:
            fresh = await self.observer.poll_fast()
            return await self._game_speed(speed, fresh.game_tick, "resume")

        async def commander(dossier: Any) -> tuple[Any, bool]:
            kb_ref = None
            if self.settings.kb_commander_enabled and self.settings.kb_mode != KbMode.OFF:
                try:
                    query = self._commander_kb.context(dossier, None, dossier.grand_doctrine_json)
                    kb_ref = self._knowledge_reference(
                        query=query,
                        max_chars=int(self.settings.kb_commander_context_chars),
                        timeline_id=timeline,
                        game_tick=state.game_tick,
                        enabled=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._kb_failure(
                        "KB_RETRIEVAL_FAILED",
                        exc,
                        {"layer": KnowledgeLayer.COMMANDER.value},
                    )
                    kb_ref = None
            rag_ref = None
            try:
                rag_query = self._rag_queries.from_commander(
                    dossier, None, dossier.grand_doctrine_json
                )
                rag_ref = self._rag_reference(
                    query=rag_query,
                    max_chars=int(self.settings.rag_commander_context_chars),
                    timeline_id=timeline,
                    game_tick=state.game_tick,
                    layer=KnowledgeLayer.COMMANDER,
                    food_days=getattr(dossier, "food_days_after", None),
                )
            except Exception as exc:  # noqa: BLE001
                self._rag_failure(
                    "RAG_RETRIEVAL_FAILED",
                    exc,
                    {"layer": KnowledgeLayer.COMMANDER.value},
                )
                rag_ref = None
            result = await request_commander_plan(
                self.settings,
                dossier,
                epoch_days=epochs.epoch_days,
                ledger=self.ledger,
                run_id=self.run_id,
                timeline_id=timeline,
                knowledge_reference=kb_ref,
                rag_reference=rag_ref,
                intelligence_brief=self._intelligence_brief_payload(
                    layer="commander", planner_tick=state.game_tick
                ),
            )
            epochs.note_commander_record(last_commander_call_record())
            return result

        def persist(plan: Any, scores: list[Any]) -> None:
            if self.run_id is None:
                return
            try:
                self._persist_epoch(epochs, plan, scores, snapshot, timeline)
            except Exception:
                log.warning("epoch persist failed", exc_info=True)

        await epochs.review(
            tick=state.game_tick,
            snapshot=snapshot,
            pause=pause,
            resume=resume,
            commander=commander,
            persist=persist,
        )

    def _restore_run_config(
        self,
        epochs: StrategicEpochManager | None,
        grand: GrandStrategyManager | None,
    ) -> None:
        if self.run_id is None:
            return
        stored = self.ledger.load_run_controller_config(self.run_id)
        if not stored:
            return
        if stored.get("personality"):
            profile = StrategyProfile.model_validate(stored["personality"])
            self._profile_json = profile.model_dump_json()
            if epochs is not None:
                epochs.profile_name = profile.preset.value
                epochs.emergency_reviews = profile.emergency_reviews
            if grand is not None:
                grand.note_personality(profile)
            from rimplayer.dashboard.strategy_config import save_active

            save_active(self._config_dir, profile)
        if stored.get("cadence") and epochs is not None:
            from rimplayer.dashboard.config_schema import ActiveCadence

            cadence = ActiveCadence.model_validate(stored["cadence"])
            epochs.epoch_days = cadence.strategic_epoch_days
            self.settings.needle_interval_hours = cadence.needle_interval_hours
            self._needle_scheduler.set_interval(
                0,
                needle_interval_ticks(cadence.needle_interval_hours),
            )
            if grand is not None:
                grand.grand_days = cadence.grand_strategy_days
                grand.epoch_days = cadence.strategic_epoch_days

    async def _apply_controller_config_requests(
        self,
        state: ColonyState,
        epochs: StrategicEpochManager | None,
        grand: GrandStrategyManager | None,
        timeline: str,
    ) -> None:
        """GameLoop validates and applies PENDING dashboard config requests."""
        if self.run_id is None:
            return
        from rimplayer.dashboard.strategy_config import (
            apply_cadence_request,
            apply_personality_request,
            reject_config_request,
        )

        pending = self.ledger.list_pending_controller_configs(self.run_id)
        for request in pending:
            config_type = str(request["config_type"])
            try:
                if config_type == "personality":
                    profile = apply_personality_request(
                        self.ledger,
                        self._config_dir,
                        request,
                        tick=state.game_tick,
                    )
                    self._profile_json = profile.model_dump_json()
                    if epochs is not None:
                        epochs.profile_name = profile.preset.value
                        epochs.emergency_reviews = profile.emergency_reviews
                        epochs.request_review("PERSONALITY_CHANGED")
                    if grand is not None:
                        grand.note_personality(profile)
                    self._pending_personality_review = True
                    log.info("personality config applied request=%s", request["request_id"])
                elif config_type == "cadence":
                    cadence = apply_cadence_request(self.ledger, request, tick=state.game_tick)
                    self.settings.needle_interval_hours = cadence.needle_interval_hours
                    self._needle_scheduler.set_interval(
                        state.game_tick,
                        cadence.needle_ticks,
                    )
                    if epochs is not None:
                        epochs.set_epoch_days(state.game_tick, cadence.strategic_epoch_days)
                    if grand is not None:
                        grand.set_cadence(
                            state.game_tick,
                            grand_days=cadence.grand_strategy_days,
                            epoch_days=cadence.strategic_epoch_days,
                        )
                    log.info("cadence config applied request=%s", request["request_id"])
                else:
                    reject_config_request(
                        self.ledger,
                        request,
                        error=f"unknown config_type {config_type}",
                        tick=state.game_tick,
                    )
            except Exception as exc:
                reject_config_request(self.ledger, request, error=str(exc), tick=state.game_tick)
                log.warning("controller config rejected: %s", exc)

    def _watch_profile(self, epochs: StrategicEpochManager, grand: GrandStrategyManager | None = None) -> None:
        path = self._config_dir / "active.json"
        if not path.is_file():
            return
        try:
            text = path.read_text(encoding="utf-8")
            updated = StrategyProfile.model_validate_json(text)
        except (OSError, ValueError):
            return
        epochs.emergency_reviews = updated.emergency_reviews
        epochs.profile_name = updated.preset.value
        if grand is not None and grand.note_personality(updated):
            log.info("grand doctrine invalidated by personality change")
            self._pending_personality_review = True
        if self._profile_json is None:
            self._profile_json = text
            return
        if text == self._profile_json:
            return
        kind = personality_review_kind(self._profile_json, text)
        self._profile_json = text
        if kind and epochs.request_review(kind):
            log.info("personality review requested")
            self._pending_personality_review = True

    def _current_profile(self, epoch_days: float) -> StrategyProfile:
        if self._profile_json:
            try:
                return StrategyProfile.model_validate_json(self._profile_json)
            except ValueError:
                pass
        return preset_profile(PersonalityPreset.MODERATE, epoch_length_days=epoch_days)

    def _watch_regime(
        self,
        epochs: StrategicEpochManager,
        state: ColonyState,
        grand: GrandStrategyManager | None = None,
    ) -> None:
        baseline = epochs.baseline_population()
        if epochs.policy is None or baseline is None:
            return
        population = state.derived.living_colonists
        downed = sum(1 for pawn in state.living() if pawn.get("downed") is True)
        signals = ColonyEpochSignals(
            population=population,
            baseline_population=baseline,
            colonist_died=population < baseline,
            starving_colonists=state.derived.starving_colonists,
            downed_colonists=downed,
            temperature_threat_sustained=state.derived.temperature_emergency,
            needle_requested_review=epochs.escalation_pending,
            emergency_reviews_enabled=epochs.emergency_reviews,
            days_since_last_review=epochs.days_since_review(state.game_tick),
        )
        found = detect_regime_changes(signals)
        if found and epochs.request_review(found[0].kind.value):
            log.info("regime review %s", found[0].kind.value)
            self._needle_scheduler.note_event(state.game_tick, bypass_cooldown=True)
        if grand is not None:
            reason = grand.consider_emergency(
                baseline_population=baseline,
                population=population,
                map_id=state.map_id,
                hostile=bool(state.derived.hostile_presence),
            )
            if reason:
                log.info("emergency grand review %s", reason)

    async def _execute_immediate(self, state: ColonyState) -> None:
        early = immediate_survival_intents(
            collect_deterministic_intents(
                state,
                self.combat,
                self.day0,
                include_day0=False,
                fire_backstop=self.fire_backstop,
            )
        )
        for item in sort_intents(early):
            result = await self.executor.execute(item)
            self.last_action = f"{item.kind}:{result.value}"
            self.day0.note_result(item, result, self.executor.last_api_error)
            if self.fire_backstop is not None:
                note_fire_backstop(self.fire_backstop, item, result)
            self.combat.note_draft_result(item, result)
        if early:
            self._survival_ran_tick = state.game_tick

    async def _council_boundary(
        self,
        council: CouncilManager,
        state: ColonyState,
        timeline: str,
    ) -> None:
        """Pause → frozen snapshot → ten analysts → arbiter → one Qwen call → install → resume."""
        profile = self._current_profile(2.0)
        alert_rows = (
            self.ledger.alert_history(self.run_id, limit=500) if self.ledger is not None and self.run_id else []
        )
        dossier = build_dossier(
            run_id=self.run_id or "",
            timeline_id=timeline,
            state=state,
            profile=profile,
            alert_rows=alert_rows,
        )

        async def pause() -> bool:
            return await self._game_speed(0, state.game_tick, "council-pause")

        async def resume(speed: int) -> bool:
            fresh = await self.observer.poll_fast()
            return await self._game_speed(speed, fresh.game_tick, "council-resume")

        runtime = self._commitments
        factory = None if runtime is None else runtime.context_factory(state)
        if self._monitoring is not None:
            factory = self._monitoring.council_factory(factory, state.game_tick)
        if self._phase4 is not None:
            factory = self._phase4.council_factory(factory, state, timeline)
        await council.review(
            tick=state.game_tick,
            dossier=dossier,
            pause=pause,
            resume=resume,
            p0_p1_constraints=["P0/P1 reflexes preempt council"],
            state=state,
            run_id=self.run_id or "council-run",
            commitment_context=factory,
        )
        if runtime is not None:
            runtime.after_council(council, state.game_tick)

    async def _grand_boundary(
        self,
        grand: GrandStrategyManager,
        epochs: StrategicEpochManager,
        state: ColonyState,
        timeline: str,
    ) -> None:
        profile = self._current_profile(epochs.epoch_days)
        alert_rows = (
            self.ledger.alert_history(self.run_id, limit=500) if self.ledger is not None and self.run_id else []
        )
        dossier = build_dossier(
            run_id=self.run_id or "",
            timeline_id=timeline,
            state=state,
            profile=profile,
            alert_rows=alert_rows,
        )

        async def pause() -> bool:
            return await self._game_speed(0, state.game_tick, "grand-pause")

        async def resume(speed: int) -> bool:
            fresh = await self.observer.poll_fast()
            return await self._game_speed(speed, fresh.game_tick, "grand-resume")

        async def produce(current: Any, validation_error: str | None) -> Any:
            kb_ctx = None
            if self.settings.kb_grand_enabled and self.settings.kb_mode != KbMode.OFF:
                try:
                    query = self._grand_kb.context(current, profile)
                    kb_ctx = self._knowledge_reference(
                        query=query,
                        max_chars=int(self.settings.kb_grand_context_chars),
                        timeline_id=timeline,
                        game_tick=state.game_tick,
                        enabled=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._kb_failure(
                        "KB_RETRIEVAL_FAILED",
                        exc,
                        {"layer": KnowledgeLayer.GRAND.value},
                    )
                    kb_ctx = None
            rag_ctx = None
            try:
                rag_query = self._rag_queries.from_grand(current, profile)
                rag_ctx = self._rag_reference(
                    query=rag_query,
                    max_chars=int(self.settings.rag_grand_context_chars),
                    timeline_id=timeline,
                    game_tick=state.game_tick,
                    layer=KnowledgeLayer.GRAND,
                    food_days=float(state.derived.food_days)
                    if state.derived.food_days is not None
                    else None,
                    hostile=bool(state.derived.hostile_presence),
                )
            except Exception as exc:  # noqa: BLE001
                self._rag_failure(
                    "RAG_RETRIEVAL_FAILED",
                    exc,
                    {"layer": KnowledgeLayer.GRAND.value},
                )
                rag_ctx = None
            plan, record = await request_grand_plan(
                self.settings,
                current,
                grand_days=grand.grand_days,
                epoch_days=grand.epoch_days,
                validation_error=validation_error,
                knowledge_context=kb_ctx,
                rag_context=rag_ctx,
                intelligence_brief=self._intelligence_brief_payload(
                    layer="grand", planner_tick=state.game_tick
                ),
            )
            grand.records.append(record)
            if plan is None:
                raise ValueError(record.outcome or "grand schema invalid")
            return plan

        async def commander_model(epoch_dossier: Any) -> tuple[Any, bool]:
            kb_ref = None
            if self.settings.kb_commander_enabled and self.settings.kb_mode != KbMode.OFF:
                try:
                    query = self._commander_kb.context(
                        epoch_dossier,
                        None,
                        epoch_dossier.grand_doctrine_json,
                    )
                    kb_ref = self._knowledge_reference(
                        query=query,
                        max_chars=int(self.settings.kb_commander_context_chars),
                        timeline_id=timeline,
                        game_tick=state.game_tick,
                        enabled=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._kb_failure(
                        "KB_RETRIEVAL_FAILED",
                        exc,
                        {"layer": KnowledgeLayer.COMMANDER.value},
                    )
                    kb_ref = None
            rag_ref = None
            try:
                rag_query = self._rag_queries.from_commander(
                    epoch_dossier,
                    None,
                    epoch_dossier.grand_doctrine_json,
                )
                rag_ref = self._rag_reference(
                    query=rag_query,
                    max_chars=int(self.settings.rag_commander_context_chars),
                    timeline_id=timeline,
                    game_tick=state.game_tick,
                    layer=KnowledgeLayer.COMMANDER,
                    food_days=getattr(epoch_dossier, "food_days_after", None),
                )
            except Exception as exc:  # noqa: BLE001
                self._rag_failure(
                    "RAG_RETRIEVAL_FAILED",
                    exc,
                    {"layer": KnowledgeLayer.COMMANDER.value},
                )
                rag_ref = None
            result = await request_commander_plan(
                self.settings,
                epoch_dossier,
                epoch_days=epochs.epoch_days,
                ledger=self.ledger,
                run_id=self.run_id,
                timeline_id=timeline,
                knowledge_reference=kb_ref,
                rag_reference=rag_ref,
                intelligence_brief=self._intelligence_brief_payload(
                    layer="commander", planner_tick=state.game_tick
                ),
            )
            epochs.note_commander_record(last_commander_call_record())
            return result

        async def fresh_stamp() -> Any:
            fresh = await self.observer.poll_fast()
            refreshed = build_dossier(
                run_id=self.run_id or "",
                timeline_id=timeline,
                state=fresh,
                profile=profile,
            )
            return stamp_from_dossier(refreshed)

        async def rebuild() -> Any:
            fresh = await self.observer.poll_fast()
            return build_dossier(
                run_id=self.run_id or "",
                timeline_id=timeline,
                state=fresh,
                profile=self._current_profile(epochs.epoch_days),
            )

        def persist(plan: Any, scores: list[Any]) -> None:
            if self.run_id is None:
                return
            try:
                self._persist_epoch(epochs, plan, scores, ColonySnapshot(
                    game_tick=state.game_tick,
                    day=float(state.day),
                    population=state.derived.living_colonists,
                    food_days=state.derived.food_days,
                    speed=state.speed,
                    paused=state.paused,
                ), timeline)
            except Exception:
                log.warning("epoch persist failed", exc_info=True)

        await run_nested_review(
            grand,
            epochs,
            tick=state.game_tick,
            dossier=dossier,
            pause=pause,
            resume=resume,
            produce=produce,
            commander_model=commander_model,
            persist_epoch=persist,
            commander_due=epochs.needs_review(state.game_tick),
            run_id=self.run_id or "",
            timeline_id=timeline,
            fresh_stamp=fresh_stamp,
            rebuild=rebuild,
        )

    def _persist_epoch(
        self,
        epochs: StrategicEpochManager,
        plan: Any,
        scores: list[Any],
        snapshot: ColonySnapshot,
        timeline: str,
    ) -> None:
        if self.run_id is None:
            return
        pending = epochs.pending_close
        if pending is not None:
            epoch_id, status, plan_json = pending
            self.ledger.close_epoch(
                epoch_id,
                end_tick=snapshot.game_tick,
                end_day=snapshot.day,
                plan_json=plan_json,
                status=status,
            )
            epochs.pending_close = None
        self.ledger.create_epoch(
            epoch_id=plan.epoch_id,
            run_id=self.run_id,
            timeline_id=timeline,
            start_tick=snapshot.game_tick,
            start_day=snapshot.day,
            planned_end_day=snapshot.day + epochs.epoch_days,
            personality_name=plan.personality_name,
            policy_vector_json=plan.policy_vector.model_dump_json(),
            commander_model=plan.commander_model,
            short_rationale=plan.short_rationale,
            plan_json=plan.model_dump_json(),
            grand_strategy_id=plan.grand_strategy_id or None,
        )
        for score in scores:
            self.ledger.upsert_objective(
                objective_id=f"{plan.epoch_id}:{score.objective_id}",
                epoch_id=plan.epoch_id,
                run_id=self.run_id,
                timeline_id=timeline,
                parent_objective_id=None,
                layer="score",
                payload_json=score.model_dump_json(),
                status=score.assessment.value,
            )

    def _pause_coordinator(self) -> PauseCoordinator | None:
        coordinator = getattr(getattr(self.executor, "context", None), "pause_coordinator", None)
        return coordinator if isinstance(coordinator, PauseCoordinator) else None

    def _check_pause_lease_expiry(self, tick: int) -> None:
        coordinator = self._pause_coordinator()
        if coordinator is None:
            return
        incident = coordinator.check_expiry()
        if incident is None:
            return
        from rimplayer.failures import record_exception

        record_exception(
            self.ledger,
            component="pause_coordinator",
            category="PAUSE_LEASE_EXPIRED",
            message=f"pause lease {incident['lease_id']} owner={incident['owner']} expired",
            severity="medium",
            run_id=self.run_id,
            game_tick=tick,
            operation="pause_lease",
            diagnostic=incident,
        )

    async def _game_speed(self, speed: int, tick: int, label: str) -> bool:
        """Only controller pause/resume path; every speed-0 POST holds one lease owner."""
        coordinator = self._pause_coordinator()
        lease: PauseLease | None = None
        if speed == 0 and coordinator is not None:
            owner = owner_for_pause_label(label)
            if owner is None:
                log.warning("controller pause label %s has no lease owner; not pausing", label)
                return False
            lease = coordinator.acquire(owner, label, tick=tick)
            if lease is None:
                log.warning(
                    "pause lease for %s rejected: held by %s", owner.value, coordinator.owner
                )
                return False
        elif speed != 0 and coordinator is not None:
            resume_owner = owner_for_resume_label(label)
            active = coordinator.active
            if resume_owner is None and active is not None:
                log.info("speed restore %s skipped: pause lease held by %s", label, active.owner)
                return False
            if resume_owner is not None and active is not None and active.owner != resume_owner:
                log.warning(
                    "resume %s by %s refused: lease held by %s",
                    label,
                    resume_owner.value,
                    active.owner.value,
                )
                return False
        ok = await self._post_game_speed(speed, tick, label)
        if coordinator is not None:
            if speed == 0 and not ok and lease is not None:
                coordinator.release(lease.lease_id, lease.owner)
            elif speed != 0 and ok:
                resume_owner = owner_for_resume_label(label)
                if resume_owner is not None:
                    coordinator.release_owner(resume_owner)
        return ok

    async def _post_game_speed(self, speed: int, tick: int, label: str) -> bool:
        kind = "pause" if speed == 0 else "set_speed"
        result = await self.executor.execute(
            intent(
                source="epoch",
                priority=Priority.P0_LIFECYCLE,
                kind=kind,
                semantic=kind,
                args={"query": {"speed": speed}},
                created_game_tick=tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"epoch:{label}:{tick}:{speed}",
            )
        )
        accepted = {
            ActionResult.SUCCESS,
            ActionResult.ACCEPTED_PENDING,
            ActionResult.ALREADY_SATISFIED,
        }
        if result not in accepted:
            return False
        for _ in range(3):
            fresh = await self.observer.poll_fast()
            if speed == 0 and (fresh.paused or fresh.speed == 0):
                return True
            if speed != 0 and fresh.speed == speed:
                return True
            if speed != 0 and not fresh.paused:
                game = fresh.raw_fast.get("/api/v1/game/state")
                if not isinstance(game, dict) or game.get("speed") is None:
                    return True
            await asyncio.sleep(self.settings.fast_poll_seconds)
        return False

    def _write_epoch_artifact(self, payload: dict[str, Any], settings: Settings) -> None:
        days = settings.strategic_epoch_days or 0
        path = settings.artifacts_dir / "rimapi_live" / f"strategic_epoch_real_needle_{days}day.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
