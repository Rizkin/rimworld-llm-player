"""Detect, classify, resolve safe dialogs, escalate the rest. One attempt per call."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from rimplayer.authorization import mutation_for_semantic
from rimplayer.blocking_dialog.classify import ClassifiedDialog, blocking_dialogs
from rimplayer.blocking_dialog.models import (
    ALERT_DETECTED,
    ALERT_ESCALATED,
    ALERT_NAMED,
    DEFAULT_ATTEMPTS,
    MAX_ATTEMPTS,
    MIN_ATTEMPTS,
    DialogState,
    ResolveStrategy,
)
from rimplayer.blocking_dialog.naming import allocate_name, allocate_pair
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.intents import ActionIntent, intent
from rimplayer.ledger import Ledger
from rimplayer.logging import get_logger
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.state import ColonyState

log = get_logger(__name__)

_OK = frozenset(
    {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
        ActionResult.ALREADY_SATISFIED,
    }
)
RefreshFn = Callable[[], ColonyState | Awaitable[ColonyState]]


def dialog_speed_resume_allowed(
    *,
    held_pause: bool,
    blocks_planning: bool,
    still_blocking: bool,
    other_pause_owner: bool,
) -> bool:
    """Whether the dialog owner may restore game speed after clearing blockers.

    Must not resume while Grand/Commander (or lifecycle) still owns the pause.
    Production GameLoop must call this before ``set_speed`` on dialog-resume.
    """
    if not held_pause:
        return False
    if blocks_planning:
        return False
    if still_blocking:
        return False
    if other_pause_owner:
        return False
    return True


class DialogExecutor(Protocol):
    last_api_error: str | None

    async def execute(self, item: ActionIntent) -> ActionResult: ...


Refresh = Any


@dataclass(frozen=True)
class DialogCycle:
    blocks_planning: bool
    should_pause: bool
    pause_owner: str
    status: str
    resolved: int
    escalated: int


class BlockingDialogManager:
    """Play-loop dialog owner. Naming uses RimPlayerBridge intents, then close_window.

    The manager never POSTs. ActionExecutor remains the only RIMAPI writer.
    """

    def __init__(
        self,
        ledger: Ledger | None,
        *,
        run_id: str | None,
        timeline_id: str | None,
        max_attempts: int = DEFAULT_ATTEMPTS,
    ) -> None:
        if max_attempts < MIN_ATTEMPTS or max_attempts > MAX_ATTEMPTS:
            raise ValueError("dialog retries must be between 1 and 3")
        self.ledger = ledger
        self.run_id = run_id
        self.timeline_id = timeline_id
        self.max_attempts = max_attempts
        self.pause_owner = PauseOwner.NONE
        self.blocks_planning = False
        self.should_pause = False
        self.held_pause = False
        self._names: dict[str, str] = {}
        self._memory_events: dict[str, dict[str, Any]] = {}
        self._memory_attempts: list[dict[str, Any]] = []
        self._memory_resolutions: list[dict[str, Any]] = []
        self._alerts: dict[tuple[str, str], str] = {}
        self._primary_status = DialogState.NONE.value
        self._primary_title: str | None = None

    async def handle(
        self,
        state: ColonyState,
        executor: DialogExecutor,
        *,
        refresh: RefreshFn,
    ) -> DialogCycle:
        visible = blocking_dialogs(list(state.windows))
        resolved = 0
        escalated = 0
        # Safe naming/info first even when an unknown blocker is also open: resolve the
        # known window, leave the unknown, stay paused (fail-closed).
        safe = [item for item in visible if item.safe_to_resolve]
        unsafe = [item for item in visible if not item.safe_to_resolve]
        for item in list(safe):
            outcome, state = await self._resolve_safe(item, state, executor, refresh)
            resolved += outcome[0]
            escalated += outcome[1]
            if outcome[0]:
                visible = blocking_dialogs(list(state.windows))
                break
        for item in unsafe:
            if self._escalate_if_needed(item, state, reason="unsafe dialog"):
                escalated += 1
        visible = blocking_dialogs(list(state.windows))
        self._sync(visible, state)
        return DialogCycle(
            blocks_planning=self.blocks_planning,
            should_pause=self.should_pause,
            pause_owner=self.pause_owner.value,
            status=self._primary_status,
            resolved=resolved,
            escalated=escalated,
        )

    def status_line(self) -> str | None:
        if self._primary_status == DialogState.NONE.value:
            return None
        title = self._primary_title or ""
        return f"{self._primary_status} {title}".strip()

    def summary(self) -> dict[str, Any]:
        events = self._all_events()
        return {
            "blocks_planning": self.blocks_planning,
            "pause_owner": self.pause_owner.value,
            "status": self._primary_status,
            "events": events,
            "resolutions": self._all_resolutions(),
            "names": self._all_names(),
        }

    def release_pause(self) -> None:
        self.held_pause = False
        if not self.should_pause:
            self.pause_owner = PauseOwner.NONE

    async def _resolve_safe(
        self,
        item: ClassifiedDialog,
        state: ColonyState,
        executor: DialogExecutor,
        refresh: RefreshFn,
    ) -> tuple[tuple[int, int], ColonyState]:
        episode = self._open_episode(item, state)
        if str(episode.get("status")) == DialogState.ESCALATED.value:
            return (0, 0), state
        attempts = int(episode.get("attempt_count") or 0)
        if attempts >= self.max_attempts:
            self._escalate_if_needed(item, state, reason="retry exhaustion")
            return (0, 1), state
        if not item.window_type:
            self._escalate_if_needed(item, state, reason="window type missing")
            return (0, 1), state
        self._set_status(episode, DialogState.RESOLVING, action=None)
        assigned: str | None = None
        strategy = ResolveStrategy.CLOSE
        if item.category.value == "NAMING":
            return await self._resolve_naming(item, episode, state, executor, refresh, attempts)
        log.info("BLOCKING_DIALOG resolving strategy=CLOSE")
        close = intent(
            source="blocking_dialog",
            priority=Priority.P0_LIFECYCLE,
            kind="close_window",
            semantic="close_window",
            args={"body": {"window_types": [item.window_type], "force_pause_only": True}},
            created_game_tick=state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"blocking-dialog:{item.fingerprint}:{attempts + 1}:{item.window_type}",
        )
        result = await executor.execute(close)
        fresh = await _call_refresh(refresh)
        gone = _fingerprint_absent(fresh, item.fingerprint)
        ok = result in _OK and gone
        error = None if ok else (executor.last_api_error or f"close {result.value} verified={gone}")
        self._record_attempt(
            episode,
            state,
            action="close_window",
            strategy=strategy.value,
            success=ok,
            error=error,
            assigned_name=assigned,
        )
        episode["attempt_count"] = attempts + 1
        self._write_episode(episode)
        if ok:
            log.info('BLOCKING_DIALOG resolved action=close_window value="%s"', item.window_type)
            self._finish(
                episode,
                item,
                state,
                status=DialogState.RESOLVED,
                action="close_window",
                success=True,
                error=None,
                escalated=False,
                assigned_name=None,
            )
            return (1, 0), fresh
        if attempts + 1 >= self.max_attempts:
            self._escalate_if_needed(item, state, reason="retry exhaustion")
            return (0, 1), fresh
        self._set_status(episode, DialogState.FAILED_SAFE, action="close_window")
        log.info(
            "BLOCKING_DIALOG failed-safe fingerprint=%s attempt=%s/%s",
            item.fingerprint,
            attempts + 1,
            self.max_attempts,
        )
        return (0, 0), fresh

    async def _resolve_naming(
        self,
        item: ClassifiedDialog,
        episode: dict[str, Any],
        state: ColonyState,
        executor: DialogExecutor,
        refresh: RefreshFn,
        attempts: int,
    ) -> tuple[tuple[int, int], ColonyState]:
        strategy = ResolveStrategy.DETERMINISTIC_NAME
        kind = item.name_kind or "colony"
        if mutation_for_semantic("name_faction") is None:
            self._escalate_if_needed(item, state, reason="bridge unavailable")
            return (0, 1), state
        faction_name: str | None = None
        settlement_name: str | None = None
        if kind == "faction_and_settlement":
            faction_name, settlement_name = allocate_pair(
                self.ledger,
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                fingerprint=item.fingerprint,
                memory=self._names,
            )
            assigned = f"{faction_name}/{settlement_name}"
            semantic = "name_faction_and_settlement"
            body: dict[str, Any] = {
                "faction_name": faction_name,
                "settlement_name": settlement_name,
            }
            if state.starting_tile and state.starting_tile.isdigit():
                body["tile_id"] = int(state.starting_tile)
        elif kind == "faction":
            faction_name = allocate_name(
                self.ledger,
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                fingerprint=item.fingerprint,
                kind="faction",
                memory=self._names,
            )
            assigned = faction_name
            semantic = "name_faction"
            body = {"name": faction_name}
        else:
            settlement_name = allocate_name(
                self.ledger,
                run_id=self.run_id,
                timeline_id=self.timeline_id,
                fingerprint=item.fingerprint,
                kind=kind if kind in {"colony", "site", "outpost", "settlement"} else "colony",
                memory=self._names,
            )
            assigned = settlement_name
            semantic = "name_settlement"
            body = {"name": settlement_name}
            if state.starting_tile and state.starting_tile.isdigit():
                body["tile_id"] = int(state.starting_tile)
        log.info("BLOCKING_DIALOG resolving strategy=DETERMINISTIC_NAME semantic=%s", semantic)
        name_intent = intent(
            source="blocking_dialog",
            priority=Priority.P0_LIFECYCLE,
            kind=semantic,
            semantic=semantic,
            args={"body": body},
            created_game_tick=state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"blocking-dialog-name:{item.fingerprint}:{attempts + 1}",
        )
        name_result = await executor.execute(name_intent)
        if name_result not in _OK:
            error = executor.last_api_error or "naming mutation failed"
            self._record_attempt(
                episode,
                state,
                action=semantic,
                strategy=strategy.value,
                success=False,
                error=error,
                assigned_name=assigned,
            )
            episode["attempt_count"] = attempts + 1
            self._write_episode(episode)
            if "bridge" in (error or "").lower() or "404" in (error or ""):
                self._escalate_if_needed(item, state, reason="bridge unavailable")
                return (0, 1), state
            if attempts + 1 >= self.max_attempts:
                self._escalate_if_needed(item, state, reason="naming verification failed")
                return (0, 1), state
            self.pause_owner = PauseOwner.BLOCKING_DIALOG
            self.should_pause = True
            return (0, 0), state
        close = intent(
            source="blocking_dialog",
            priority=Priority.P0_LIFECYCLE,
            kind="close_window",
            semantic="close_window",
            args={"body": {"window_types": [item.window_type], "force_pause_only": True}},
            created_game_tick=state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"blocking-dialog:{item.fingerprint}:{attempts + 1}:{item.window_type}",
        )
        close_result = await executor.execute(close)
        fresh = await _call_refresh(refresh)
        gone = _fingerprint_absent(fresh, item.fingerprint) and not _naming_window_present(fresh, item.window_type)
        ok = close_result in _OK and gone
        self._record_attempt(
            episode,
            state,
            action="close_window",
            strategy=strategy.value,
            success=ok,
            error=None if ok else (executor.last_api_error or "naming dialog still present"),
            assigned_name=assigned,
        )
        episode["attempt_count"] = attempts + 1
        self._write_episode(episode)
        if ok:
            log.info('BLOCKING_DIALOG resolved action=submit_name value="%s"', assigned)
            self._finish(
                episode,
                item,
                state,
                status=DialogState.RESOLVED,
                action="submit_name",
                success=True,
                error=None,
                escalated=False,
                assigned_name=assigned,
            )
            self._open_alert(item, state, ALERT_NAMED, "low", f"value={assigned}")
            self._clear_alert(item.fingerprint, ALERT_DETECTED, state.game_tick)
            return (1, 0), fresh
        self.pause_owner = PauseOwner.BLOCKING_DIALOG
        self.should_pause = True
        if attempts + 1 >= self.max_attempts:
            self._escalate_if_needed(item, state, reason="naming dialog still present")
            return (0, 1), fresh
        return (0, 0), fresh

    def _escalate_if_needed(self, item: ClassifiedDialog, state: ColonyState, *, reason: str) -> bool:
        episode = self._open_episode(item, state)
        if str(episode.get("status")) == DialogState.ESCALATED.value:
            return False
        log.info(
            'BLOCKING_DIALOG escalated category=%s title="%s" reason=%s',
            item.category.value,
            item.title,
            reason,
        )
        self._finish(
            episode,
            item,
            state,
            status=DialogState.ESCALATED,
            action="escalate",
            success=False,
            error=reason,
            escalated=True,
            assigned_name=None,
        )
        self._open_alert(item, state, ALERT_ESCALATED, "critical", reason)
        self._clear_alert(item.fingerprint, ALERT_DETECTED, state.game_tick)
        self.pause_owner = PauseOwner.BLOCKING_DIALOG
        self.should_pause = True
        return True

    def _open_episode(self, item: ClassifiedDialog, state: ColonyState) -> dict[str, Any]:
        existing = self._latest(item.fingerprint)
        if existing is not None and str(existing.get("status")) != DialogState.RESOLVED.value:
            return existing
        episode = {
            "event_id": str(uuid.uuid4()),
            "run_id": self.run_id,
            "timeline_id": self.timeline_id,
            "game_tick": state.game_tick,
            "day": state.day,
            "fingerprint": item.fingerprint,
            "category": item.category.value,
            "severity": item.severity.value,
            "title": item.title,
            "body_hash": item.body_hash,
            "body_summary": item.body_summary,
            "status": DialogState.CLASSIFIED.value,
            "action": None,
            "window_type": item.window_type,
            "first_seen_tick": state.game_tick,
            "attempt_count": 0,
            "escalated": 0,
        }
        log.info('BLOCKING_DIALOG detected category=%s title="%s"', item.category.value, item.title)
        self._write_episode(episode)
        self._open_alert(item, state, ALERT_DETECTED, "medium", item.category.value)
        return episode

    def _set_status(self, episode: dict[str, Any], status: DialogState, *, action: str | None) -> None:
        episode["status"] = status.value
        if action is not None:
            episode["action"] = action
        self._write_episode(episode)

    def _finish(
        self,
        episode: dict[str, Any],
        item: ClassifiedDialog,
        state: ColonyState,
        *,
        status: DialogState,
        action: str,
        success: bool,
        error: str | None,
        escalated: bool,
        assigned_name: str | None,
    ) -> None:
        episode["status"] = status.value
        episode["action"] = action
        episode["escalated"] = 1 if escalated else 0
        episode["game_tick"] = state.game_tick
        self._write_episode(episode)
        row = {
            "resolution_id": str(uuid.uuid4()),
            "event_id": episode["event_id"],
            "run_id": self.run_id,
            "timeline_id": self.timeline_id,
            "game_tick": state.game_tick,
            "day": state.day,
            "fingerprint": item.fingerprint,
            "category": item.category.value,
            "title": item.title,
            "body_hash": item.body_hash,
            "body_summary": item.body_summary,
            "status": status.value,
            "action": action,
            "success": 1 if success else 0,
            "error": error,
            "escalated": 1 if escalated else 0,
            "assigned_name": assigned_name,
        }
        if self.ledger is not None and self.run_id is not None:
            self.ledger.insert_dialog_resolution(row)
        else:
            self._memory_resolutions.append(row)

    def _record_attempt(
        self,
        episode: dict[str, Any],
        state: ColonyState,
        *,
        action: str,
        strategy: str,
        success: bool,
        error: str | None,
        assigned_name: str | None,
    ) -> None:
        row = {
            "attempt_id": str(uuid.uuid4()),
            "event_id": episode["event_id"],
            "run_id": self.run_id,
            "timeline_id": self.timeline_id,
            "game_tick": state.game_tick,
            "day": state.day,
            "fingerprint": episode["fingerprint"],
            "attempt_number": int(episode.get("attempt_count") or 0) + (1 if action == "close_window" else 0),
            "action": action,
            "strategy": strategy,
            "success": 1 if success else 0,
            "error": error,
            "assigned_name": assigned_name,
        }
        if self.ledger is not None and self.run_id is not None:
            self.ledger.insert_dialog_attempt(row)
        else:
            self._memory_attempts.append(row)

    def _latest(self, fingerprint: str) -> dict[str, Any] | None:
        if self.ledger is not None and self.run_id is not None:
            return self.ledger.latest_dialog_event(self.run_id, fingerprint)
        return self._memory_events.get(fingerprint)

    def _write_episode(self, episode: dict[str, Any]) -> None:
        if self.ledger is not None and self.run_id is not None:
            self.ledger.upsert_dialog_event(episode)
            return
        self._memory_events[str(episode["fingerprint"])] = episode

    def _clear_departed(self, visible: list[ClassifiedDialog], state: ColonyState) -> None:
        visible_ids = {item.fingerprint for item in visible}
        for row in self._all_events():
            if str(row.get("status")) == DialogState.RESOLVED.value:
                continue
            fingerprint = str(row.get("fingerprint") or "")
            if fingerprint in visible_ids:
                continue
            previous = str(row.get("status") or "")
            row["status"] = (
                DialogState.RESOLVED_EXTERNALLY.value
                if previous == DialogState.ESCALATED.value
                else DialogState.RESOLVED.value
            )
            row["action"] = "resolved_externally" if previous == DialogState.ESCALATED.value else "cleared"
            row["game_tick"] = state.game_tick
            self._write_episode(row)

    def _sync(self, visible: list[ClassifiedDialog], state: ColonyState) -> None:
        self._clear_departed(visible, state)
        self.blocks_planning = bool(visible)
        statuses: list[tuple[str, ClassifiedDialog]] = []
        for item in visible:
            row = self._latest(item.fingerprint)
            status = str(row.get("status")) if row else DialogState.DETECTED.value
            statuses.append((status, item))
        escalated = [pair for pair in statuses if pair[0] == DialogState.ESCALATED.value]
        self.should_pause = bool(escalated)
        if self.should_pause:
            self.pause_owner = PauseOwner.BLOCKING_DIALOG
        elif not self.held_pause:
            self.pause_owner = PauseOwner.NONE
        if escalated:
            self._primary_status = DialogState.ESCALATED.value
            self._primary_title = escalated[0][1].title
        elif statuses:
            self._primary_status = statuses[0][0]
            self._primary_title = statuses[0][1].title
        else:
            self._primary_status = DialogState.NONE.value
            self._primary_title = None

    def _open_alert(
        self,
        item: ClassifiedDialog,
        state: ColonyState,
        label: str,
        priority: str,
        detail: str,
    ) -> None:
        if self.ledger is None or self.run_id is None:
            return
        key = (item.fingerprint, label)
        if key in self._alerts:
            return
        alert_id = self.ledger.open_alert(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            map_id=state.map_id,
            label=label,
            kind="BLOCKING_DIALOG",
            category="UI_BLOCKER",
            priority=priority,
            severity={"critical": 60, "high": 50, "medium": 40, "low": 30}.get(priority.lower(), 40),
            explanation=f"{item.category.value} {item.title} {detail}".strip(),
            summary=f"{item.category.value} {item.title}".strip(),
            targets=[],
            game_tick=state.game_tick,
            day=state.day,
            raw_payload=item.fingerprint,
            source_key=item.fingerprint,
            source_type="blocking_dialog",
            fingerprint=f"BLOCKING_DIALOG:{item.fingerprint}:{label}",
            lifecycle_state="NEW",
            actionable=True,
            lethal_risk=priority.lower() == "critical",
        )
        self._alerts[key] = alert_id

    def _clear_alert(self, fingerprint: str, label: str, game_tick: int) -> None:
        alert_id = self._alerts.pop((fingerprint, label), None)
        if alert_id is None or self.ledger is None:
            return
        self.ledger.clear_alert(alert_id, game_tick=game_tick)

    def _all_events(self) -> list[dict[str, Any]]:
        if self.ledger is not None and self.run_id is not None:
            return self.ledger.list_dialog_events(self.run_id)
        return list(self._memory_events.values())

    def _all_resolutions(self) -> list[dict[str, Any]]:
        if self.ledger is not None and self.run_id is not None:
            return self.ledger.list_dialog_resolutions(self.run_id)
        return list(self._memory_resolutions)

    def _all_names(self) -> list[dict[str, Any]]:
        if self.ledger is not None and self.run_id is not None:
            return self.ledger.list_dialog_names(self.run_id)
        return [{"fingerprint": key, "assigned_name": value} for key, value in self._names.items()]


def name_submit_disposition() -> str:
    """Legacy helper kept for tests. Naming now uses RimPlayerBridge allowlisted routes."""
    if mutation_for_semantic("name_faction") is None:
        return "bridge unavailable"
    return "ok"


def _fingerprint_absent(state: ColonyState, fingerprint: str) -> bool:
    return all(item.fingerprint != fingerprint for item in blocking_dialogs(list(state.windows)))


def _naming_window_present(state: ColonyState, window_type: str) -> bool:
    return any(
        item.window_type == window_type and item.category.value == "NAMING"
        for item in blocking_dialogs(list(state.windows))
    )


async def _call_refresh(refresh: RefreshFn) -> ColonyState:
    result = refresh()
    if isinstance(result, Awaitable):
        return await result
    return result
