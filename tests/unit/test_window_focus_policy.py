"""RP2-004: no production window focus/restore once isolated runInBackground=True is enforced."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rimplayer import lifecycle as lifecycle_mod
from rimplayer.launcher import IsolatedSession, isolated_prefs_path
from rimplayer.lifecycle import Lifecycle
from rimplayer.models import SessionProvenance
from rimplayer.state import ColonyState

SRC = Path(__file__).resolve().parents[2] / "src" / "rimplayer"


def _prefs(savedata: Path, rib: str | None) -> None:
    path = isolated_prefs_path(savedata)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "" if rib is None else f"  <runInBackground>{rib}</runInBackground>\n"
    path.write_text(f'<?xml version="1.0" encoding="utf-8"?>\n<PrefsData>\n{body}</PrefsData>\n', "utf-8")


class Calls:
    def __init__(self) -> None:
        self.focus = 0
        self.inspect = 0

    def do_focus(self) -> bool:
        self.focus += 1
        return True

    def do_inspect(self) -> dict[str, Any]:
        self.inspect += 1
        return {"hwnd": 1, "window_foreground": False, "window_iconic": True}


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    tracker = Calls()
    monkeypatch.setattr(lifecycle_mod, "focus_rimworld_window", tracker.do_focus)
    monkeypatch.setattr(lifecycle_mod, "inspect_rimworld_window_state", tracker.do_inspect)
    return tracker


def _life(session: IsolatedSession) -> Lifecycle:
    observer = SimpleNamespace(state=ColonyState())

    async def wait_until_playable(**_kw: Any) -> bool:
        return False

    observer.wait_until_playable = wait_until_playable
    launcher = SimpleNamespace(
        create_session=lambda _p: session,
        process_running=lambda _s: True,
    )
    life = Lifecycle(
        SimpleNamespace(lifecycle_exclusive=False),  # type: ignore[arg-type]
        observer,  # type: ignore[arg-type]
        SimpleNamespace(context=SimpleNamespace()),  # type: ignore[arg-type]
        launcher,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
    )
    life.stall_recorder = None
    return life


def test_rib_true_never_focuses_but_records_window(tmp_path: Path, calls: Calls) -> None:
    session = IsolatedSession(tmp_path, SessionProvenance.BOT_DISPOSABLE_TEST)
    _prefs(tmp_path, "True")
    record = _life(session)._window_policy(session)
    assert calls.focus == 0
    assert calls.inspect == 1
    assert record["run_in_background_enforced"] is True
    assert record["focus_called"] is False
    assert record["window_state"]["window_iconic"] is True


@pytest.mark.parametrize("rib", [None, "False"])
def test_rib_not_enforced_keeps_focus_fallback(tmp_path: Path, calls: Calls, rib: str | None) -> None:
    session = IsolatedSession(tmp_path, SessionProvenance.BOT_DISPOSABLE_TEST)
    _prefs(tmp_path, rib)
    record = _life(session)._window_policy(session)
    assert calls.focus == 1
    assert record["focus_called"] is True


def test_missing_prefs_keeps_focus_fallback(tmp_path: Path, calls: Calls) -> None:
    session = IsolatedSession(tmp_path, SessionProvenance.BOT_DISPOSABLE_TEST)
    _life(session)._window_policy(session)
    assert calls.focus == 1


@pytest.mark.asyncio
async def test_attach_path_does_not_focus_under_rib(
    tmp_path: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = IsolatedSession(tmp_path, SessionProvenance.BOT_DISPOSABLE_TEST)
    _prefs(tmp_path, "True")
    life = _life(session)
    monkeypatch.setattr(lifecycle_mod, "rimworld_pid", lambda: 4242)

    async def wait_for_api(**_kw: Any) -> None:
        return None

    monkeypatch.setattr(life, "wait_for_api", wait_for_api)
    await life.attach_or_cold_start()
    assert calls.focus == 0
    assert life.last_window_policy is not None
    assert life.last_window_policy["run_in_background_enforced"] is True


def test_production_modules_do_not_call_os_focus_directly() -> None:
    allowed = {"launcher.py", "cli.py"}
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name in allowed:
            continue
        text = path.read_text("utf-8")
        if re.search(r"SetForegroundWindow|ShowWindow\(", text):
            offenders.append(str(path.relative_to(SRC)))
    assert offenders == []
    lifecycle_text = (SRC / "lifecycle.py").read_text("utf-8")
    assert lifecycle_text.count("focus_rimworld_window()") == 1
