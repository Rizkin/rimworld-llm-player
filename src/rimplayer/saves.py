from __future__ import annotations

import asyncio
import hashlib
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.executor import ActionExecutor
from rimplayer.intents import intent
from rimplayer.ledger import Ledger
from rimplayer.logging import get_logger
from rimplayer.models import ActionClass, ActionResult, Priority

log = get_logger(__name__)

SLOTS = ("A", "B", "C", "D")

# Core DifficultyDef labels from Data/Core/Defs/Misc/DifficultyDefs/Difficulties.xml
DIFFICULTY_DEF_LABELS = {
    "Peaceful": "peaceful",
    "Easy": "community builder",
    "Medium": "adventure story",
    "Rough": "strive to survive",
    "Hard": "blood and dust",
    "Extreme": "losing is fun",
    "Custom": "custom",
}


def _xml_tag(text: str, tag: str) -> str | None:
    match = re.search(rf"<{tag}>([^<]*)</{tag}>", text)
    if match is None:
        return None
    value = match.group(1).strip()
    return value or None


def read_save_config(path: Path) -> dict[str, Any]:
    """Read storyteller, difficulty, world seed, and starting tile from a .rws XML save."""
    report: dict[str, Any] = {
        "storyteller": None,
        "difficulty": None,
        "difficulty_label": None,
        "world_seed": None,
        "starting_tile": None,
        "source": str(path),
    }
    if not path.is_file():
        return report
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    story = re.search(r"<storyteller>\s*<def>([^<]+)</def>", text)
    if story:
        report["storyteller"] = story.group(1).strip()
    difficulty = re.search(r"<storyteller>[\s\S]*?<difficulty>([^<]+)</difficulty>", text)
    if difficulty:
        def_name = difficulty.group(1).strip()
        report["difficulty"] = def_name
        report["difficulty_label"] = DIFFICULTY_DEF_LABELS.get(def_name, def_name)
    seed = _xml_tag(text, "seedString")
    if seed:
        report["world_seed"] = seed
    tile = _xml_tag(text, "startingTile")
    if tile:
        report["starting_tile"] = tile
    return report


def save_file_fingerprint(path: Path) -> dict[str, Any]:
    """Size and SHA-256 of one checkpoint file. Never scans sibling saves."""
    report: dict[str, Any] = {
        "save_file": str(path.resolve()) if path.exists() or path.parent.exists() else str(path),
        "save_file_size": None,
        "save_file_hash": None,
    }
    if not path.is_file():
        return report
    data = path.read_bytes()
    report["save_file"] = str(path.resolve())
    report["save_file_size"] = len(data)
    report["save_file_hash"] = hashlib.sha256(data).hexdigest()
    return report


class SaveManager:
    def __init__(
        self,
        ledger: Ledger,
        settings: Settings | None = None,
        savedata: Path | None = None,
    ) -> None:
        self.ledger = ledger
        self.settings = settings or get_settings()
        self.savedata = savedata or self.settings.isolated_savedata_dir()
        self._index = 0
        self._verified: list[str] = []
        # Monotonic across load() calls so a second recovery of the same save is not ALREADY_SATISFIED.
        self._load_seq = 0
        self.run_id: str | None = None
        self.timeline_id: str | None = None
        # Optional SCR-P50-01 hook: GameLoop sets this to invalidate intelligence on load.
        self.on_load_success: Callable[[], None] | None = None

    def slot_name(self, slot: str) -> str:
        return f"{self.settings.rimplayer_save_prefix}{slot}"

    def next_name(self) -> str:
        slot = SLOTS[self._index % len(SLOTS)]
        self._index += 1
        return self.slot_name(slot)

    def save_dir(self) -> Path:
        path = self.savedata / "Saves"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_file(self, name: str) -> Path:
        existing = self.existing_save_path(name)
        return existing if existing is not None else self.save_dir() / f"{name}.rws"

    def existing_save_path(self, name: str) -> Path | None:
        saves = self.save_dir()
        exact = saves / f"{name}.rws"
        if exact.is_file() and exact.stat().st_size > 0:
            return exact
        matches = sorted(
            path
            for path in saves.glob(f"{name}*.rws")
            if path.is_file() and path.stat().st_size > 0
        )
        return matches[0] if matches else None

    def file_stable(self, path: Path) -> bool:
        if not path.exists() or path.stat().st_size <= 0:
            return False
        size1 = path.stat().st_size
        mtime1 = path.stat().st_mtime
        time.sleep(0.4)
        size2 = path.stat().st_size
        mtime2 = path.stat().st_mtime
        return size2 > 0 and size2 == size1 and mtime2 == mtime1

    async def wait_for_stable_file(self, name: str, timeout: float = 20.0) -> Path | None:
        deadline = time.monotonic() + timeout
        last_size = -1
        hits = 0
        while time.monotonic() < deadline:
            path = self.existing_save_path(name)
            if path is not None:
                size = path.stat().st_size
                if size > 0 and size == last_size:
                    hits += 1
                    if hits >= 2:
                        return path
                else:
                    hits = 0
                    last_size = size
            await asyncio.sleep(0.5)
        return None

    async def save(
        self,
        executor: ActionExecutor,
        game_tick: int,
        name: str | None = None,
        *,
        timeout: float = 20.0,
    ) -> str | None:
        save_name = name or self.next_name()
        result = await executor.execute(
            intent(
                source="saves",
                priority=Priority.P0_LIFECYCLE,
                kind="save_game",
                semantic="save_game",
                args={"body": {"file_name": save_name}},
                created_game_tick=game_tick,
                action_class=ActionClass.LIFECYCLE,
                idempotency_key=f"save:{save_name}:{game_tick}",
            )
        )
        path = await self.wait_for_stable_file(save_name, timeout=timeout)
        verified = path is not None
        extra: dict[str, Any] = {}
        if verified and path is not None:
            extra = save_file_fingerprint(path)
            config = read_save_config(path)
            extra["world_seed"] = config.get("world_seed")
            extra["difficulty"] = config.get("difficulty_label") or config.get("difficulty")
            extra["storyteller"] = config.get("storyteller")
        self.ledger.record_checkpoint(
            run_id=self.run_id or "",
            timeline_id=self.timeline_id or "",
            save_name=save_name,
            game_tick=game_tick,
            verified=verified,
            extra=extra,
        )
        if verified:
            self._verified.append(save_name)
            log.info(
                "VERIFIED_SAVE %s api=%s file=%s bytes=%s",
                save_name,
                result.value,
                path,
                path.stat().st_size if path else 0,
            )
            return save_name
        self.ledger.record_failure(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            game_tick=game_tick,
            category="SAVE_FAILURE",
            message=f"save {save_name} api={result.value} file_missing",
            component="lifecycle",
            operation="save",
            recoverable=True,
        )
        log.warning("save not verified: %s api=%s", save_name, result.value)
        return None

    async def load(self, name: str, executor: ActionExecutor) -> ActionResult:
        attempts = 0
        last = ActionResult.UNKNOWN_RESULT
        self._load_seq += 1
        load_seq = self._load_seq
        while attempts < self.settings.max_load_attempts_per_save:
            attempts += 1
            last = await executor.execute(
                intent(
                    source="saves",
                    priority=Priority.P0_LIFECYCLE,
                    kind="load_game",
                    semantic="load_game",
                    args={"body": {"file_name": name, "skip_mod_mismatch": True}},
                    created_game_tick=0,
                    action_class=ActionClass.LIFECYCLE,
                    idempotency_key=f"load:{name}:{load_seq}:{attempts}",
                )
            )
            if last in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING}:
                if self.timeline_id:
                    self.ledger.invalidate_future_state(self.timeline_id)
                if self.on_load_success is not None:
                    try:
                        self.on_load_success()
                    except Exception:
                        log.debug("on_load_success hook failed", exc_info=True)
                return last
        self.ledger.record_failure(
            run_id=self.run_id,
            timeline_id=self.timeline_id,
            game_tick=0,
            category="SAVE_RECOVERY_FAILURE",
            message=f"load {name} failed after {attempts} attempts",
            component="lifecycle",
            operation="load",
            recoverable=True,
        )
        return last

    def latest_verified(self) -> str | None:
        if self._verified:
            return self._verified[-1]
        newest: tuple[float, str] | None = None
        for slot in SLOTS:
            name = self.slot_name(slot)
            path = self.existing_save_path(name)
            if path is None:
                continue
            mtime = path.stat().st_mtime
            if newest is None or mtime >= newest[0]:
                newest = (mtime, name)
        return newest[1] if newest else None
