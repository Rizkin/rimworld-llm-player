from __future__ import annotations

from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.models import ActionClass, Priority
from rimplayer.state import ColonyState

# Documented unattended startup popup. Never auto-close arbitrary MessageBox dialogs.
AUTO_CONFIRM_WINDOW_TYPES = frozenset({"Dialog_NamePlayerSettlement"})
BLOCKING_WINDOW_TYPES = frozenset({"Dialog_MessageBox"})


def blocking_windows(state: ColonyState) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for item in state.windows:
        if isinstance(item, dict) and item.get("force_pause"):
            found.append(item)
    return found


def window_content(item: dict[str, object]) -> str:
    parts: list[str] = []
    for key in ("title", "text", "message", "content", "body", "caption"):
        value = item.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            parts.append(text)
    return "\n".join(parts)


def window_type_name(item: dict[str, object]) -> str:
    return str(item.get("window_type") or item.get("type") or "").strip()


def startup_dialog_decision(item: dict[str, object]) -> str:
    """confirm | block | ignore. Inspect content; never blindly close MessageBox."""
    kind = window_type_name(item)
    if kind in AUTO_CONFIRM_WINDOW_TYPES:
        return "confirm"
    if kind in BLOCKING_WINDOW_TYPES or (
        item.get("force_pause") is True and kind.startswith("Dialog_")
    ):
        content = window_content(item).lower()
        if any(token in content for token in ("exception", "nullreference", "failed to find", "error")):
            return "block"
        if kind == "Dialog_MessageBox":
            return "block"
        if item.get("force_pause") is True and kind not in AUTO_CONFIRM_WINDOW_TYPES:
            return "block"
    return "ignore"


def confirmable_startup_types(windows: list[dict[str, object]]) -> list[str]:
    types: list[str] = []
    for item in windows:
        if startup_dialog_decision(item) != "confirm":
            continue
        kind = window_type_name(item)
        if kind and kind not in types:
            types.append(kind)
    return types


def blocking_startup_windows(windows: list[dict[str, object]]) -> list[dict[str, object]]:
    return [item for item in windows if startup_dialog_decision(item) == "block"]


async def dismiss_blocking(executor: ActionExecutor, state: ColonyState) -> None:
    """Resolve safe dialogs. A ledger-backed executor uses the dialog manager.

    Fakes that only implement execute keep the startup close of allowlisted
    naming windows. The manager emits close_window intents and does not post.
    """
    ledger = getattr(executor, "ledger", None) if executor is not None else None
    context = getattr(executor, "context", None) if executor is not None else None
    if ledger is not None and context is not None and getattr(executor, "observe", None) is not None:
        from rimplayer.blocking_dialog.manager import BlockingDialogManager

        manager = BlockingDialogManager(
            ledger,
            run_id=context.run_id,
            timeline_id=context.timeline_id,
        )

        async def refresh() -> ColonyState:
            observe = executor.observe
            try:
                return await observe(lifecycle=False)
            except TypeError:
                return await observe()

        await manager.handle(state, executor, refresh=refresh)
        return
    types = confirmable_startup_types([item for item in state.windows if isinstance(item, dict)])
    if not types or executor is None:
        return
    await executor.execute(
        intent(
            source="dialogs",
            priority=Priority.P0_LIFECYCLE,
            kind="close_window",
            semantic="close_window",
            args={"body": {"window_types": types, "force_pause_only": True}},
            created_game_tick=state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"close-windows:{state.game_tick}:{','.join(types)}",
        )
    )
