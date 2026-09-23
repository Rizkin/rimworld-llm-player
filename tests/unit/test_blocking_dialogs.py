"""Offline Blocking Dialog Manager. No RimWorld and no RIMAPI."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

from rimplayer.authorization import authorize, mutation_for_semantic
from rimplayer.blocking_dialog.classify import classify_window, fingerprint_of
from rimplayer.blocking_dialog.manager import (
    BlockingDialogManager,
    dialog_speed_resume_allowed,
    name_submit_disposition,
)
from rimplayer.blocking_dialog.models import DialogCategory
from rimplayer.blocking_dialog.naming import format_name
from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.grand_strategy.pause import PauseOwner
from rimplayer.intents import ActionIntent
from rimplayer.ledger import Ledger
from rimplayer.models import ActionResult, WindowCloseRequest
from rimplayer.reporting import report_from_ledger
from rimplayer.state import ColonyState

_ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer"


class _World:
    def __init__(self, windows: list[dict[str, object]]) -> None:
        self.windows = windows

    def state(self, tick: int = 100) -> ColonyState:
        return ColonyState(windows=list(self.windows), game_tick=tick, day=2, map_id=0)


class _Executor:
    def __init__(self, world: _World, result: ActionResult = ActionResult.SUCCESS) -> None:
        self.world = world
        self.result = result
        self.intents: list[ActionIntent] = []
        self.last_api_error: str | None = None

    async def execute(self, item: ActionIntent) -> ActionResult:
        self.intents.append(item)
        if self.result != ActionResult.SUCCESS:
            return self.result
        if item.semantic.startswith("name_"):
            return ActionResult.SUCCESS
        if item.semantic == "close_window":
            types = item.args["body"]["window_types"]
            self.world.windows = [row for row in self.world.windows if row.get("window_type") not in types]
            return ActionResult.SUCCESS
        return self.result


def _manager(ledger: Ledger, run_id: str, *, attempts: int = 3) -> BlockingDialogManager:
    return BlockingDialogManager(ledger, run_id=run_id, timeline_id="tl-1", max_attempts=attempts)


def _naming() -> dict[str, object]:
    return {
        "window_type": "Dialog_NamePlayerSettlement",
        "force_pause": True,
        "title": "Name settlement",
        "text": "Name your colony",
        "buttons": ["OK"],
    }


def _info() -> dict[str, object]:
    return {
        "window_type": "Dialog_MessageBox",
        "force_pause": True,
        "title": "Letter",
        "text": "A trade caravan has left the map.",
        "buttons": ["OK"],
    }


def _unknown() -> dict[str, object]:
    return {
        "window_type": "Dialog_MessageBox",
        "force_pause": True,
        "title": "Confirm",
        "text": "Destroy the colony?",
        "buttons": ["Yes", "No"],
    }


def _run(manager: BlockingDialogManager, world: _World, executor: _Executor):
    return asyncio.run(manager.handle(world.state(), executor, refresh=world.state))


def test_fingerprint_is_stable_and_deduped() -> None:
    left = {
        "window_type": "Dialog_MessageBox",
        "title": "Hi",
        "text": "Hello",
        "buttons": ["OK", "Close"],
        "force_pause": True,
    }
    right = {
        "window_type": "Dialog_MessageBox",
        "title": "Hi",
        "text": "Hello",
        "buttons": ["Close", "OK"],
        "force_pause": True,
    }
    changed = {
        "window_type": "Dialog_MessageBox",
        "title": "Hi",
        "text": "Hello!",
        "buttons": ["OK"],
        "force_pause": True,
    }
    assert fingerprint_of(left) == fingerprint_of(right)
    assert fingerprint_of(left) != fingerprint_of(changed)
    assert len(fingerprint_of(left)) == 24


def test_classification_allowlist_and_refusal() -> None:
    naming = classify_window(_naming())
    info = classify_window(_info())
    tutorial = classify_window(
        {
            "window_type": "Dialog_Tutorial",
            "force_pause": True,
            "title": "Tutorial",
            "text": "Next lesson",
            "buttons": ["Close"],
        }
    )
    letter = classify_window(
        {
            "window_type": "Letter",
            "force_pause": True,
            "title": "Cargo pod",
            "text": "Steel arrived.",
            "buttons": ["Close"],
        }
    )
    mod = classify_window(
        {
            "window_type": "Dialog_ModSettings",
            "force_pause": True,
            "title": "Mods",
            "text": "Harmony was already loaded. Duplicate.",
            "buttons": ["Close"],
        }
    )
    risky_mod = classify_window(
        {
            "window_type": "Dialog_ModSettings",
            "force_pause": True,
            "title": "Mods",
            "text": "Mod mismatch. Continue anyway?",
            "buttons": ["Continue anyway", "Quit"],
        }
    )
    unknown = classify_window(_unknown())
    silent = classify_window({"window_type": "Dialog_MessageBox", "force_pause": True})
    error = classify_window(
        {"window_type": "Dialog_MessageBox", "force_pause": True, "text": "NullReferenceException in the log"}
    )
    quest = classify_window(
        {
            "window_type": "Dialog_NodeTree",
            "force_pause": True,
            "title": "Quest",
            "text": "Accept the quest?",
            "buttons": ["Accept", "Reject"],
        }
    )
    inspect = classify_window({"window_type": "MainTabWindow_Inspect", "force_pause": False})
    assert naming.category == DialogCategory.NAMING and naming.safe_to_resolve
    assert info.category == DialogCategory.INFO and info.safe_to_resolve
    assert tutorial.category == DialogCategory.TUTORIAL and tutorial.safe_to_resolve
    assert letter.category == DialogCategory.LETTER and letter.safe_to_resolve
    assert mod.category == DialogCategory.MOD_WARNING and mod.safe_to_resolve
    assert risky_mod.safe_to_resolve is False
    assert unknown.category == DialogCategory.CONFIRMATION and unknown.safe_to_resolve is False
    assert silent.category == DialogCategory.UNKNOWN and silent.safe_to_resolve is False
    assert error.category == DialogCategory.ERROR and error.safe_to_resolve is False
    assert quest.category == DialogCategory.QUEST and quest.safe_to_resolve is False
    assert inspect.category == DialogCategory.NON_BLOCKING and inspect.blocking is False


def test_deterministic_names_survive_reload(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "names.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    world = _World([_naming()])
    first = _manager(ledger, run_id)
    cycle = _run(first, world, _Executor(world))
    assert cycle.blocks_planning is False
    assert ledger.list_dialog_names(run_id)[0]["assigned_name"] == "Colony-001"
    world.windows = [_naming()]
    _run(_manager(ledger, run_id), world, _Executor(world))
    assert [row["assigned_name"] for row in ledger.list_dialog_names(run_id)] == ["Colony-001"]
    site = {
        "window_type": "Dialog_NameSite",
        "force_pause": True,
        "title": "Name this site",
        "text": "Name this site",
        "buttons": ["OK"],
    }
    outpost = {
        "window_type": "Dialog_NameOutpost",
        "force_pause": True,
        "title": "Name this outpost",
        "text": "Name this outpost",
        "buttons": ["OK"],
    }
    other = {
        "window_type": "Dialog_NamePlayerSettlement",
        "force_pause": True,
        "title": "Second colony",
        "text": "Name your colony",
    }
    for window, expected in ((site, "Site-001"), (outpost, "Outpost-001"), (other, "Colony-002")):
        world.windows = [window]
        _run(_manager(ledger, run_id), world, _Executor(world))
        assert expected in [row["assigned_name"] for row in ledger.list_dialog_names(run_id)]
    assert format_name("colony", 1) == "Colony-001"
    ledger.close()


def test_retry_exhaustion_escalates_without_a_fourth_post(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "retry.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    world = _World([_info()])
    executor = _Executor(world, result=ActionResult.REJECTED)
    manager = _manager(ledger, run_id, attempts=3)
    for _ in range(3):
        _run(manager, world, executor)
    assert len(executor.intents) == 3
    cycle = _run(manager, world, executor)
    assert len(executor.intents) == 3
    assert cycle.should_pause is True
    assert cycle.pause_owner == PauseOwner.BLOCKING_DIALOG.value
    assert cycle.blocks_planning is True
    resolutions = ledger.list_dialog_resolutions(run_id)
    assert resolutions[-1]["status"] == "ESCALATED"
    assert resolutions[-1]["escalated"] == 1
    ledger.close()


def test_unknown_modal_is_not_auto_confirmed(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "unsafe.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    world = _World([_unknown()])
    executor = _Executor(world)
    cycle = _run(_manager(ledger, run_id), world, executor)
    assert executor.intents == []
    assert cycle.status == "ESCALATED"
    assert cycle.blocks_planning is True
    assert world.windows
    ledger.close()


def test_naming_plus_unknown_resolves_naming_and_stays_paused(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "multi.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    world = _World([_naming(), _unknown()])
    executor = _Executor(world)
    cycle = _run(_manager(ledger, run_id), world, executor)
    assert any(item.semantic.startswith("name_") for item in executor.intents)
    assert any(row.get("window_type") == "Dialog_MessageBox" for row in world.windows)
    assert cycle.should_pause is True
    assert cycle.pause_owner == PauseOwner.BLOCKING_DIALOG.value
    assert ledger.list_dialog_names(run_id)[0]["assigned_name"] == "Colony-001"
    ledger.close()


def test_close_intent_matches_allowlisted_window_dto(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "allow.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    world = _World([_info()])
    executor = _Executor(world)
    _run(_manager(ledger, run_id), world, executor)
    posted = executor.intents[0]
    assert posted.semantic == "close_window"
    _allowed, body, _query = authorize(
        "POST",
        "/api/v1/ui/window/close",
        semantic="close_window",
        body=posted.args["body"],
    )
    assert body["window_types"] == ["Dialog_MessageBox"]
    assert body["force_pause_only"] is True
    try:
        WindowCloseRequest.model_validate({"window_types": ["Dialog_MessageBox"], "name": "Colony-001"})
        raise AssertionError("name field was accepted")
    except ValidationError:
        pass
    assert mutation_for_semantic("submit_name") is None
    assert mutation_for_semantic("name_settlement") is not None
    assert name_submit_disposition() == "ok"
    ledger.close()


def test_fake_windows_name_info_and_escalate(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "fake.sqlite3")
    run_id = ledger.start_run(ai_mode="none")
    timeline = ledger.start_timeline(run_id)
    manager = BlockingDialogManager(ledger, run_id=run_id, timeline_id=timeline)
    world = _World([_naming()])
    executor = _Executor(world)
    named = _run(manager, world, executor)
    assert named.resolved == 1
    assert world.windows == []
    assert executor.intents[0].semantic == "name_settlement"
    assert executor.intents[1].semantic == "close_window"
    attempts = ledger.list_dialog_attempts(run_id)
    assert any(row["action"] == "name_settlement" and row["success"] == 1 for row in attempts) or any(
        row["action"] == "close_window" and row["success"] == 1 for row in attempts
    )
    assert any(row["action"] == "close_window" and row["success"] == 1 for row in attempts)
    assert ledger.list_dialog_names(run_id)[0]["assigned_name"] == "Colony-001"
    world.windows = [_info()]
    info = _run(manager, world, executor)
    assert info.resolved == 1
    world.windows = [_unknown()]
    escalated = _run(manager, world, executor)
    assert escalated.escalated == 1
    assert escalated.blocks_planning is True
    assert all(item.semantic != "submit_name" for item in executor.intents)
    events = ledger.list_dialog_events(run_id)
    assert {row["category"] for row in events} >= {"NAMING", "INFO", "CONFIRMATION"}
    labels = {str(row["label"]) for row in ledger._conn.execute("SELECT label FROM alerts WHERE run_id = ?", (run_id,))}
    assert "Blocking dialog detected" in labels
    assert "Naming dialog auto-resolved" in labels
    assert "Unknown dialog escalated" in labels
    report = report_from_ledger(ledger, run_id)
    assert report["blocking_dialogs"]["names"][0]["assigned_name"] == "Colony-001"
    assert any(row["escalated"] == 1 for row in report["blocking_dialogs"]["resolutions"])
    ledger.close()


def test_dashboard_projection_shows_dialog_state(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "dash.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    world = _World([_unknown()])
    _run(_manager(ledger, run_id), world, _Executor(world))
    state = DashboardProjection(DashboardRepository(ledger.path)).build(run_id)
    assert state.dialogs.instrumented is True
    assert state.dialogs.status == "ESCALATED"
    assert state.dialogs.title == "Confirm"
    assert state.dialogs.dialog_type == "CONFIRMATION"
    assert state.dialogs.dialog_class == "Dialog_MessageBox"
    assert state.dialogs.first_seen_tick == 100
    assert state.dialogs.retries == 0
    assert state.controller.blocking_dialog is not None
    assert any(item.category == "dialog" for item in state.timeline)
    client = TestClient(create_app(ledger.path))
    response = client.get(f"/api/dashboard/runs/{run_id}/dialogs")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ESCALATED"
    assert body["instrumented"] is True
    ledger.close()


def test_dialog_package_does_not_import_a_mutation_client() -> None:
    forbidden = ("httpx", "rimplayer.transport", "import requests", ".request(")
    offenders: list[str] = []
    for path in (_ROOT / "blocking_dialog").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{path.name}: {token}")
    dialogs = (_ROOT / "dialogs.py").read_text(encoding="utf-8")
    for token in ("httpx", "rimplayer.transport"):
        if token in dialogs:
            offenders.append(f"dialogs.py: {token}")
    assert offenders == []
    loop = (_ROOT / "loop.py").read_text(encoding="utf-8")
    assert loop.index("await self._execute_immediate") < loop.index("await dialogs.handle")
    assert loop.index("await dialogs.handle") < loop.index("await self._grand_boundary")
    assert loop.index("await dialogs.handle") < loop.index("await graph_plan")


def test_retries_must_stay_between_one_and_three(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "bounds.sqlite3")
    for attempts in (0, 4):
        try:
            BlockingDialogManager(ledger, run_id="r", timeline_id=None, max_attempts=attempts)
            raise AssertionError(f"expected ValueError for {attempts}")
        except ValueError:
            pass
    ledger.close()


def test_dialog_speed_resume_respects_other_pause_owner() -> None:
    """H029: dialog owner must not resume while Grand/Commander still owns pause."""
    assert dialog_speed_resume_allowed(
        held_pause=True,
        blocks_planning=False,
        still_blocking=False,
        other_pause_owner=True,
    ) is False
    assert dialog_speed_resume_allowed(
        held_pause=True,
        blocks_planning=False,
        still_blocking=False,
        other_pause_owner=False,
    ) is True
