from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rimplayer.cli import doctor_rimapi_candidate_urls, format_doctor_report
from rimplayer.config import Settings
from rimplayer.launcher import (
    DEFAULT_DIRECT_EXECUTABLE,
    SESSION_MARKER,
    USER_LUDEON_CONFIG,
    LaunchError,
    ensure_run_in_background_prelaunch,
    focus_rimworld_window,
    resolve_launch_command,
    unfocus_rimworld_window,
    validate_rimworld_executable,
    windows_compat_runas_admin,
)


def test_missing_executable_is_hard_error(tmp_path: Path) -> None:
    missing = tmp_path / "nope.exe"
    settings = Settings(rimworld_executable=str(missing))
    with pytest.raises(LaunchError, match="hard configuration error"):
        validate_rimworld_executable(settings)


def test_launch_prefers_direct_executable(tmp_path: Path) -> None:
    exe = tmp_path / "RimWorldWin64.exe"
    exe.write_bytes(b"")
    savedata = tmp_path / "data"
    savedata.mkdir()
    settings = Settings(rimworld_executable=str(exe))
    cmd = resolve_launch_command(settings, savedata)
    assert cmd[0] == str(exe)
    assert cmd[1].startswith("-savedatafolder=")
    assert "steam://" not in cmd[0]


def test_focus_rimworld_window_returns_bool() -> None:
    assert isinstance(focus_rimworld_window(), bool)


def test_unfocus_rimworld_window_returns_bool() -> None:
    assert isinstance(unfocus_rimworld_window(), bool)


def test_doctor_rimapi_candidate_order() -> None:
    urls = doctor_rimapi_candidate_urls("http://127.0.0.1:8765")
    assert urls == [
        "http://127.0.0.1:8765",
        "http://[::1]:8765",
        "http://localhost:8765",
    ]


def test_doctor_rimapi_candidates_keep_configured_first() -> None:
    urls = doctor_rimapi_candidate_urls("http://localhost:9000/")
    assert urls[0] == "http://localhost:9000"
    assert urls == [
        "http://localhost:9000",
        "http://127.0.0.1:9000",
        "http://[::1]:9000",
    ]


def test_doctor_report_format() -> None:
    text = format_doctor_report(
        {
            "rimworld_status": "running",
            "rimworld_version": "1.5.4063",
            "rimapi_status": "alternate_reachable",
            "rimapi_url": "http://127.0.0.1:8765",
            "rimapi_first_reachable_url": "http://localhost:8765",
            "harmony": "active",
            "rimapi_mod": "active",
            "savedatafolder": r"D:\Rim_worldplayer\runtime\rimworld_data",
            "executable": str(DEFAULT_DIRECT_EXECUTABLE),
        }
    )
    assert "RimWorld: running" in text
    assert "RIMAPI: alternate_reachable" in text
    assert "RIMAPI URL: http://127.0.0.1:8765" in text
    assert "RIMAPI first reachable: http://localhost:8765" in text
    assert "Harmony: active" in text
    assert "RIMAPI mod: active" in text


def test_ensure_run_in_background_parses_prefs_xml(tmp_path: Path) -> None:
    savedata = tmp_path / "rimworld_data"
    (savedata / "Config").mkdir(parents=True)
    (savedata / "rimplayer_session.txt").write_text(SESSION_MARKER + "\n", encoding="utf-8")
    prefs = savedata / "Config" / "Prefs.xml"
    prefs.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<PrefsData>
  <volumeMaster>0.8</volumeMaster>
  <runInBackground>False</runInBackground>
</PrefsData>
""",
        encoding="utf-8",
    )
    result = ensure_run_in_background_prelaunch(savedata)
    assert result["changed"] is True
    assert result["previous"] == "False"
    tree = ET.parse(prefs)
    assert tree.getroot().findtext("runInBackground") == "True"
    assert tree.getroot().findtext("volumeMaster") == "0.8"
    again = ensure_run_in_background_prelaunch(savedata)
    assert again["changed"] is False


def test_ensure_run_in_background_refuses_user_profile() -> None:
    with pytest.raises(RuntimeError, match="user's normal RimWorld profile"):
        ensure_run_in_background_prelaunch(USER_LUDEON_CONFIG)


def test_windows_compat_runas_admin_unknown_exe_is_false(tmp_path: Path) -> None:
    exe = tmp_path / "RimWorldWin64.exe"
    exe.write_bytes(b"")
    assert windows_compat_runas_admin(exe) is False


def test_launch_raises_on_runasadmin(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from rimplayer.launcher import IsolatedSession, Launcher, prepare_isolated_data
    from rimplayer.models import SessionProvenance

    exe = tmp_path / "RimWorldWin64.exe"
    exe.write_bytes(b"MZ")
    savedata = tmp_path / "rimworld_data"
    prepare_isolated_data(savedata)
    monkeypatch.setattr("rimplayer.launcher.windows_compat_runas_admin", lambda _path: True)
    monkeypatch.setattr("rimplayer.launcher.rimworld_process_running", lambda: False)
    settings = Settings(rimworld_executable=str(exe), rimworld_savedata_dir=savedata)
    launcher = Launcher(settings)
    session = IsolatedSession(savedata, SessionProvenance.BOT_DISPOSABLE_TEST)
    with pytest.raises(LaunchError, match="RUNASADMIN"):
        launcher.launch(session)


def test_launch_raises_on_winerror_740(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from rimplayer.launcher import IsolatedSession, Launcher, prepare_isolated_data
    from rimplayer.models import SessionProvenance

    exe = tmp_path / "RimWorldWin64.exe"
    exe.write_bytes(b"MZ")
    savedata = tmp_path / "rimworld_data"
    prepare_isolated_data(savedata)
    monkeypatch.setattr("rimplayer.launcher.windows_compat_runas_admin", lambda _path: False)
    monkeypatch.setattr("rimplayer.launcher.rimworld_process_running", lambda: False)

    def boom(_cmd: object) -> None:
        err = OSError("elevation required")
        err.winerror = 740  # type: ignore[attr-defined]
        raise err

    monkeypatch.setattr("rimplayer.launcher.subprocess.Popen", boom)
    settings = Settings(rimworld_executable=str(exe), rimworld_savedata_dir=savedata)
    launcher = Launcher(settings)
    session = IsolatedSession(savedata, SessionProvenance.BOT_DISPOSABLE_TEST)
    with pytest.raises(LaunchError, match="WinError 740"):
        launcher.launch(session)
