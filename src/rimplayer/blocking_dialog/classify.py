"""Classify structured /api/v1/ui/windows rows. No mutation and no image recognition."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rimplayer.blocking_dialog.models import DialogCategory, DialogSeverity
from rimplayer.blocking_dialog.naming import name_kind

# POST /api/v1/ui/window/close is documented in artifacts/rimapi_live/endpoints.json
# as dismissing colony-name popups. The body is WindowCloseRequest only
# (window_types, force_pause_only). There is no name field and no submit route.

_NAMING_TYPES = frozenset(
    {
        "Dialog_NamePlayerFaction",
        "Dialog_NamePlayerSettlement",
        "Dialog_NamePlayerFactionAndSettlement",
        "Dialog_NameColony",
        "Dialog_NameSite",
        "Dialog_NameOutpost",
    }
)
_ERROR_MARKERS = ("exception", "nullreference", "failed to find", "stack trace", "stacktrace")
_DESTRUCTIVE = (
    "abandon",
    "kill",
    "destroy",
    "delete",
    "overwrite",
    "slaughter",
    "banish",
    "arrest",
    "execute",
    "uninstall",
    "disable mod",
    "load game",
    "quit",
    "sacrifice",
    "euthan",
    "exile",
    "dev mode",
    "god mode",
    "resurrect",
    "spawn",
    "continue anyway",
    "mismatch",
    "unsubscribe",
)
_SAFE_BUTTONS = frozenset(
    {
        "ok",
        "okay",
        "close",
        "continue",
        "got it",
        "dismiss",
        "next",
        "done",
        "acknowledge",
        "thanks",
    }
)
_RISKY_BUTTONS = frozenset(
    {
        "yes",
        "no",
        "accept",
        "reject",
        "cancel",
        "confirm",
        "overwrite",
        "load",
        "save",
        "quit",
        "delete",
    }
)


class ClassifiedDialog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fingerprint: str
    category: DialogCategory
    severity: DialogSeverity
    title: str
    window_type: str
    body_hash: str
    body_summary: str
    buttons: list[str] = Field(default_factory=list)
    blocking: bool
    safe_to_resolve: bool
    name_kind: str | None = None


def window_type_name(item: dict[str, Any]) -> str:
    return str(item.get("window_type") or item.get("type") or "").strip()


def button_labels(item: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for key in ("buttons", "button_labels", "options", "choices"):
        raw = item.get(key)
        if not isinstance(raw, list):
            continue
        for entry in raw:
            if isinstance(entry, str) and entry.strip():
                found.append(entry.strip())
            elif isinstance(entry, dict):
                label = entry.get("label") or entry.get("text") or entry.get("name") or entry.get("caption")
                if label is not None and str(label).strip():
                    found.append(str(label).strip())
    deduped: list[str] = []
    for label in found:
        if label not in deduped:
            deduped.append(label)
    return deduped


def body_text(item: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("text", "message", "content", "body"):
        value = item.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            parts.append(text)
    return "\n".join(parts)


def title_of(item: dict[str, Any]) -> str:
    for key in ("title", "caption"):
        value = item.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    body = body_text(item)
    if body:
        return body.splitlines()[0][:120]
    return ""


def body_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint_of(item: dict[str, Any]) -> str:
    """Stable id from class, title, text hash, button set, and metadata. Tick is excluded."""
    meta: dict[str, Any] = {"force_pause": item.get("force_pause") is True}
    for key in ("id", "window_id"):
        raw = item.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool):
            meta["id"] = raw
            break
    payload = {
        "type": window_type_name(item),
        "title": title_of(item),
        "text_hash": body_hash(body_text(item)),
        "buttons": sorted(button_labels(item)),
        "meta": meta,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]


def _buttons_safe(buttons: list[str]) -> bool:
    if not buttons:
        return True
    return all(label.strip().lower() in _SAFE_BUTTONS for label in buttons)


def _risky_buttons(buttons: list[str]) -> bool:
    for label in buttons:
        token = label.strip().lower()
        if token in _RISKY_BUTTONS or token not in _SAFE_BUTTONS:
            if token not in _SAFE_BUTTONS:
                return True
    return False


def _destructive(blob: str) -> bool:
    text = blob.lower()
    return any(token in text for token in _DESTRUCTIVE)


def _is_naming(kind: str, blob: str) -> bool:
    if kind in _NAMING_TYPES:
        return True
    lowered = kind.lower()
    if any(
        token in lowered
        for token in (
            "nameplayer",
            "namesettlement",
            "namecolony",
            "namesite",
            "nameoutpost",
            "nameplayerfaction",
        )
    ):
        return True
    phrases = (
        "name your colony",
        "name your settlement",
        "name the colony",
        "name this site",
        "name this outpost",
        "name your faction",
    )
    return any(phrase in blob for phrase in phrases)


def _harmless_mod(blob: str, buttons: list[str]) -> bool:
    if _destructive(blob) or _risky_buttons(buttons):
        return False
    if not _buttons_safe(buttons):
        return False
    markers = ("duplicate", "already loaded", "already been loaded", "loaded more than once")
    return any(marker in blob for marker in markers)


def classify_window(item: dict[str, Any]) -> ClassifiedDialog:
    kind = window_type_name(item)
    title = title_of(item)
    body = body_text(item)
    buttons = button_labels(item)
    blob = f"{kind} {title} {body}".lower()
    digest = body_hash(body)
    summary = body.replace("\n", " ")[:180]
    fingerprint = fingerprint_of(item)
    force_pause = item.get("force_pause") is True
    naming = _is_naming(kind, blob)

    def build(
        category: DialogCategory,
        severity: DialogSeverity,
        *,
        blocking: bool,
        safe: bool,
        named: str | None = None,
    ) -> ClassifiedDialog:
        return ClassifiedDialog(
            fingerprint=fingerprint,
            category=category,
            severity=severity,
            title=title,
            window_type=kind,
            body_hash=digest,
            body_summary=summary,
            buttons=buttons,
            blocking=blocking,
            safe_to_resolve=safe and bool(kind),
            name_kind=named,
        )

    if not force_pause and not naming:
        return build(DialogCategory.NON_BLOCKING, DialogSeverity.LOW, blocking=False, safe=False)

    lowered_kind = kind.lower()
    errorish = any(marker in blob for marker in _ERROR_MARKERS)
    errorish = errorish or "error" in lowered_kind or "exception" in lowered_kind
    if errorish:
        return build(DialogCategory.ERROR, DialogSeverity.CRITICAL, blocking=True, safe=False)

    if naming:
        return build(
            DialogCategory.NAMING,
            DialogSeverity.MEDIUM,
            blocking=True,
            safe=True,
            named=name_kind(kind, title, body),
        )

    if any(token in kind.lower() for token in ("save", "load")) or "savefile" in kind.lower():
        return build(DialogCategory.SAVE_LOAD, DialogSeverity.CRITICAL, blocking=True, safe=False)

    if "tutorial" in blob or "learninghelper" in kind.lower() or "lesson" in blob:
        safe = not _destructive(blob) and _buttons_safe(buttons)
        return build(
            DialogCategory.TUTORIAL,
            DialogSeverity.LOW if safe else DialogSeverity.HIGH,
            blocking=True,
            safe=safe,
        )

    if any(token in blob for token in ("quest", "royal favor", "goodwill reward", "mission")) and (
        "choice" in kind.lower() or _risky_buttons(buttons) or "accept" in blob
    ):
        return build(DialogCategory.QUEST, DialogSeverity.CRITICAL, blocking=True, safe=False)

    if "mod" in blob:
        safe = _harmless_mod(blob, buttons)
        return build(
            DialogCategory.MOD_WARNING,
            DialogSeverity.LOW if safe else DialogSeverity.CRITICAL,
            blocking=True,
            safe=safe,
        )

    if "letter" in kind.lower() and "choice" not in kind.lower():
        safe = not _destructive(blob) and _buttons_safe(buttons) and not _risky_buttons(buttons)
        return build(
            DialogCategory.LETTER,
            DialogSeverity.LOW if safe else DialogSeverity.HIGH,
            blocking=True,
            safe=safe,
        )

    if _risky_buttons(buttons) or "choice" in kind.lower():
        return build(DialogCategory.CONFIRMATION, DialogSeverity.CRITICAL, blocking=True, safe=False)

    if body and _buttons_safe(buttons) and not _destructive(blob):
        return build(DialogCategory.INFO, DialogSeverity.LOW, blocking=True, safe=True)

    return build(DialogCategory.UNKNOWN, DialogSeverity.CRITICAL, blocking=True, safe=False)


def classify_windows(windows: list[object]) -> list[ClassifiedDialog]:
    found: list[ClassifiedDialog] = []
    seen: set[str] = set()
    for item in windows:
        if not isinstance(item, dict):
            continue
        classified = classify_window(item)
        if classified.fingerprint in seen:
            continue
        seen.add(classified.fingerprint)
        found.append(classified)
    return found


def blocking_dialogs(windows: list[object]) -> list[ClassifiedDialog]:
    return [item for item in classify_windows(windows) if item.blocking]
