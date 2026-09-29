from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import AuthorizationError, authorize, mutation_for_semantic
from rimplayer.food_thaw import ZONE_FOOTPRINTS, food_thaw_02_enabled
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.logging import get_logger
from rimplayer.models import ActionClass, ActionResult, TransportCategory
from rimplayer.mutation_outcome import MutationOutcome, classify_outcome
from rimplayer.pause_coordinator import PauseCoordinator, PauseLease
from rimplayer.state import ColonyState
from rimplayer.transport import Transport
from rimplayer.verification import FRESH_READBACK_SEMANTICS, PRE_READBACK_SEMANTICS, Verifier

log = get_logger(__name__)

ObserveFn = Callable[..., Awaitable[ColonyState]]
ReadbackFn = Callable[[ActionIntent], Awaitable[ColonyState | None]]

READBACK_TIMEOUT_S = 5.0
READBACK_MAX_READS = 2
READBACK_RETRY_DELAY_S = 0.5


def _benign_api_refusal(message: str) -> bool:
    """Refusals that mean "this target cannot take the action", not a broken route.

    Live smoke on tile 112216: "Cannot set priority for disabled work type Cooking on pawn Jenni"
    and "No things were updated: Thing 46095 not found". Counting those toward the per-kind
    breaker opened it for every later work-priority and unforbid.
    """
    text = message.lower()
    if "disabled work type" in text:
        return True
    return "not found" in text and "thing" in text


MAP_PROGRESSION_CLASSES = frozenset(
    {ActionClass.DESIGNATION, ActionClass.JOB, ActionClass.LONG_RUNNING}
)
_TIME_CONTROL_SEMANTICS = frozenset({"pause", "set_speed"})


def _paused_unknown_blocks(
    intent: ActionIntent, state: ColonyState, pause_owner: str | None
) -> bool:
    """Map-progression actions need game time; never post them into an unowned pause."""
    if intent.action_class not in MAP_PROGRESSION_CLASSES:
        return False
    if intent.semantic in _TIME_CONTROL_SEMANTICS:
        return False
    if not (state.paused or state.speed == 0):
        return False
    return pause_owner is None


@dataclass
class ExecutorContext:
    run_id: str | None = None
    timeline_id: str | None = None
    map_id: int | None = None
    world_seed: str | None = None
    starting_tile: str | None = None
    pause_allowed: bool = False
    pause_coordinator: PauseCoordinator = field(default_factory=PauseCoordinator)
    missing_capabilities: set[str] = field(default_factory=set)
    selected_fallbacks: dict[str, str] = field(default_factory=dict)
    diagnostic_probe: bool = False

    @property
    def pause_lease(self) -> PauseLease | None:
        return self.pause_coordinator.active

    @property
    def pause_owner(self) -> str | None:
        return self.pause_coordinator.owner


class ActionExecutor:
    """The only runtime component allowed to mutate RimWorld."""

    def __init__(
        self,
        transport: Transport,
        ledger: Ledger,
        arbiter: IntentArbiter,
        verifier: Verifier,
        observe: ObserveFn,
        context: ExecutorContext | None = None,
        readback: ReadbackFn | None = None,
    ) -> None:
        self.transport = transport
        self.ledger = ledger
        self.arbiter = arbiter
        self.verifier = verifier
        self.observe = observe
        self.context = context or ExecutorContext()
        self.readback = readback
        self.readback_retry_delay_s = READBACK_RETRY_DELAY_S
        self._write_lock = asyncio.Lock()
        self.last_api_error: str | None = None
        self.last_response_data: object | None = None
        self.last_outcome: MutationOutcome | None = None
        self.last_category: str | None = None
        self.mutation_attempts = 0
        if food_thaw_02_enabled():
            ZONE_FOOTPRINTS.attach_store(ledger)

    async def execute(self, intent: ActionIntent) -> ActionResult:
        self.mutation_attempts += 1
        async with self._write_lock:
            try:
                return await self._execute_locked(intent)
            except AuthorizationError:
                raise
            except Exception as exc:
                from rimplayer.failures import record_exception

                mutation = mutation_for_semantic(intent.semantic)
                record_exception(
                    self.ledger,
                    component="executor",
                    category="EXECUTOR_EXCEPTION",
                    message=f"{type(exc).__name__}: {exc}",
                    run_id=self.context.run_id,
                    timeline_id=self.context.timeline_id,
                    game_tick=intent.created_game_tick,
                    exc=exc,
                    intent_id=intent.intent_id,
                    action_id=intent.intent_id,
                    operation=intent.semantic or intent.kind,
                    route=intent.route or (mutation.route if mutation else None),
                    diagnostic={
                        "kind": intent.kind,
                        "semantic": intent.semantic,
                        "source": intent.source,
                    },
                )
                raise

    async def _call_observe(self, *, lifecycle: bool) -> ColonyState:
        try:
            return await self.observe(lifecycle=lifecycle)
        except TypeError:
            return await self.observe()

    async def _execute_locked(self, intent: ActionIntent) -> ActionResult:
        self.last_api_error = None
        self.last_response_data = None
        is_lifecycle = intent.action_class == ActionClass.LIFECYCLE
        before = (await self._call_observe(lifecycle=is_lifecycle)).model_copy(deep=True)
        now_tick = before.game_tick
        if intent.semantic in self.context.missing_capabilities:
            result = ActionResult.CAPABILITY_MISSING
            self._persist(intent, result, now_tick)
            return result
        if _paused_unknown_blocks(intent, before, getattr(self.context, "pause_owner", None)):
            result = ActionResult.DEFERRED_PAUSED_UNKNOWN
            self._persist(intent, result, now_tick)
            return result
        deferred = self.arbiter.decide(intent, now_tick)
        if deferred is not None:
            self._persist(intent, deferred, now_tick)
            return deferred
        if self.verifier.classify_acceptance(intent, before, before) == ActionResult.ALREADY_SATISFIED:
            result = ActionResult.ALREADY_SATISFIED
            self._persist(
                intent,
                result,
                now_tick,
                category=self.verifier.precheck_reason(intent, before),
            )
            return result
        mutation = mutation_for_semantic(intent.semantic)
        method = intent.method or (mutation.method if mutation else None)
        route = intent.route or (mutation.route if mutation else None)
        if method is None or route is None:
            result = ActionResult.CAPABILITY_MISSING
            self._persist(intent, result, now_tick)
            return result
        try:
            _allowed, body, query = authorize(
                method,
                route,
                semantic=intent.semantic,
                body=intent.args.get("body"),
                query=intent.args.get("query"),
                diagnostic_probe=self.context.diagnostic_probe,
                source=intent.source,
            )
        except AuthorizationError as exc:
            log.warning("rejected intent %s: %s", intent.intent_id, exc)
            result = ActionResult.REJECTED
            self._persist(intent, result, now_tick, category="AUTHORIZATION_REJECTED")
            return result
        refusal = self.verifier.local_refusal(intent, before)
        if refusal is not None:
            log.warning("refused intent %s before send: %s", intent.intent_id, refusal)
            result = ActionResult.REJECTED
            self._persist(intent, result, now_tick, category=refusal)
            return result
        if intent.semantic in {"pause", "set_speed"} and body is not None:
            speed = (query or {}).get("speed")
            if speed == 0 and not self.context.pause_allowed:
                result = ActionResult.REJECTED
                self._persist(intent, result, now_tick)
                return result
        if intent.semantic in PRE_READBACK_SEMANTICS:
            effect_before = await self._fresh_before(intent)
        else:
            effect_before = self.verifier.effect_observed(intent, before)
        transport_result = await self.transport.request(
            method,
            route,
            query=query,
            json_body=body,
            lifecycle=is_lifecycle,
        )
        skip_after = is_lifecycle and intent.semantic in {"save_game", "quit_game"}
        if transport_result.envelope is not None:
            self.last_response_data = transport_result.envelope.data
            if transport_result.category == TransportCategory.TRANSPORT_SUCCESS:
                self.verifier.note_response(intent, transport_result.envelope.data, before)
        fresh_readback = intent.semantic in FRESH_READBACK_SEMANTICS
        fresh_effect: bool | None = None
        readback_category: str | None = None
        if fresh_readback and transport_result.category in {
            TransportCategory.TRANSPORT_SUCCESS,
            TransportCategory.PARTIAL_ACCEPTANCE,
        }:
            fresh_effect, readback_category = await self._fresh_effect(intent)

        def outcome_for(result: ActionResult, after: ColonyState | None = None) -> MutationOutcome:
            if fresh_readback:
                effect_after = fresh_effect
            elif after is None or skip_after:
                effect_after = None
            else:
                effect_after = self.verifier.effect_observed(intent, after)
            return classify_outcome(
                result=result,
                transport=transport_result,
                effect_before=effect_before,
                effect_after=effect_after,
                immediate=intent.action_class == ActionClass.IMMEDIATE,
            )

        if transport_result.category == TransportCategory.NETWORK_FAILURE:
            after = before if skip_after else await self._call_observe(lifecycle=is_lifecycle)
            if self.verifier.classify_acceptance(intent, before, after) in {
                ActionResult.SUCCESS,
                ActionResult.ACCEPTED_PENDING,
                ActionResult.ALREADY_SATISFIED,
            }:
                result = self.verifier.classify_acceptance(intent, before, after)
                self._finish(intent, result, now_tick, after, outcome_for(result, after))
                return result
            result = ActionResult.UNKNOWN_RESULT
            self._persist(intent, result, now_tick, outcome_for(result, after))
            return result
        self.last_api_error = None
        if transport_result.category == TransportCategory.API_FAILURE:
            message = transport_result.error_message or ""
            if intent.semantic == "cache_disable" and "already disabled" in message.lower():
                result = ActionResult.ALREADY_SATISFIED
                self._persist(intent, result, now_tick, outcome_for(result))
                return result
            self.last_api_error = message or transport_result.raw_text
            if not _benign_api_refusal(self.last_api_error or ""):
                self.arbiter.mark_failure_for(intent)
            result = ActionResult.REJECTED
            log.warning(
                "API refused %s %s: %s",
                method,
                route,
                self.last_api_error,
            )
            self._persist(intent, result, now_tick, outcome_for(result))
            return result
        if transport_result.category in {
            TransportCategory.UNPARSEABLE_RESPONSE,
            TransportCategory.UNKNOWN_RESULT,
        }:
            result = ActionResult.UNKNOWN_RESULT
            self._persist(intent, result, now_tick, outcome_for(result))
            return result
        after = before if skip_after else await self._call_observe(lifecycle=is_lifecycle)
        if transport_result.category == TransportCategory.PARTIAL_ACCEPTANCE:
            classified = ActionResult.PARTIAL_ACCEPTANCE
        else:
            classified = self.verifier.classify_acceptance(intent, before, after)
            if classified == ActionResult.FAILED_VERIFIED and transport_result.ok:
                classified = (
                    ActionResult.ACCEPTED_PENDING
                    if intent.action_class != ActionClass.IMMEDIATE
                    else ActionResult.SUCCESS
                )
        self._finish(
            intent,
            classified,
            now_tick,
            after,
            outcome_for(classified, after),
            category=readback_category,
        )
        return classified

    async def _fresh_before(self, intent: ActionIntent) -> bool | None:
        """One bounded pre-write read; None (never proof) when it is unavailable."""
        if self.readback is None:
            return None
        try:
            state = await asyncio.wait_for(self.readback(intent), timeout=READBACK_TIMEOUT_S)
        except TimeoutError:
            return None
        except Exception as exc:  # noqa: BLE001 - readback must never break the write path
            log.warning("pre-write readback failed for %s: %s", intent.intent_id, exc)
            return None
        return None if state is None else self.verifier.effect_observed(intent, state)

    async def _fresh_effect(self, intent: ActionIntent) -> tuple[bool | None, str]:
        """Bounded targeted re-read: at most READBACK_MAX_READS reads, each READBACK_TIMEOUT_S."""
        if self.readback is None:
            return None, "READBACK_UNAVAILABLE"
        effect: bool | None = None
        for attempt in range(READBACK_MAX_READS):
            if attempt:
                await asyncio.sleep(self.readback_retry_delay_s)
            try:
                state = await asyncio.wait_for(self.readback(intent), timeout=READBACK_TIMEOUT_S)
            except TimeoutError:
                return effect, "READBACK_TIMEOUT"
            except Exception as exc:  # noqa: BLE001 - readback must never break the write path
                log.warning("readback failed for %s: %s", intent.intent_id, exc)
                return effect, "READBACK_FAILED"
            if state is None:
                return effect, "READBACK_UNAVAILABLE"
            effect = self.verifier.effect_observed(intent, state)
            if effect is not False:
                break
        return effect, "READBACK_FRESH"

    def _finish(
        self,
        intent: ActionIntent,
        result: ActionResult,
        now_tick: int,
        after: ColonyState,
        outcome: MutationOutcome,
        *,
        category: str | None = None,
    ) -> None:
        if result in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING, ActionResult.ALREADY_SATISFIED}:
            self.arbiter.mark_submitted(intent, now_tick)
            self.arbiter.mark_success_for(intent)
        elif result in {ActionResult.FAILED_VERIFIED, ActionResult.REJECTED}:
            self.arbiter.mark_failure_for(intent)
        if result == ActionResult.ACCEPTED_PENDING:
            self.ledger.add_pending(
                intent_id=intent.intent_id,
                run_id=self.context.run_id,
                timeline_id=self.context.timeline_id,
                kind=intent.kind,
                semantic=intent.semantic,
                args=intent.args,
                created_game_tick=now_tick,
                deadline_game_tick=self.verifier.pending_deadline(intent, now_tick),
            )
        self._persist(intent, result, now_tick, outcome, category=category)

    def _persist(
        self,
        intent: ActionIntent,
        result: ActionResult,
        now_tick: int,
        outcome: MutationOutcome | None = None,
        *,
        category: str | None = None,
    ) -> None:
        if outcome is None:
            outcome = classify_outcome(result=result, transport=None)
        self.last_outcome = outcome
        self.last_category = category
        self.ledger.record_action(
            intent_id=intent.intent_id,
            run_id=self.context.run_id,
            timeline_id=self.context.timeline_id,
            game_tick=now_tick,
            map_id=self.context.map_id,
            world_seed=self.context.world_seed,
            starting_tile=self.context.starting_tile,
            source=intent.source,
            kind=intent.kind,
            semantic=intent.semantic,
            priority=intent.priority,
            args=intent.args,
            result=result.value,
            category=category,
            outcome_class=outcome.value,
        )
