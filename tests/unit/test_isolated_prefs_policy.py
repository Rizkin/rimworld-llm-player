"""ADR-V2.1-002: isolated Prefs.xml pause policy is pinned + verified; normal profile refused."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rimplayer.config import Settings
from rimplayer.launcher import (
    ISOLATED_PREFS_POLICY,
    SESSION_MARKER,
    IsolatedSession,
    Launcher,
    PrefsPolicyError,
    ensure_isolated_prefs_policy,
    prepare_isolated_data,
)
from rimplayer.models import SessionProvenance

BASELINE_PREFS = """<?xml version="1.0" encoding="utf-8"?>
<PrefsData>
  <version>1</version>
  <volumeMaster>0.8</volumeMaster>
  <runInBackground>True</runInBackground>
  <automaticPauseMode>MajorThreat</automaticPauseMode>
  <pauseOnLoad>False</pauseOnLoad>
  <devMode>True</devMode>
</PrefsData>
"""


def _savedata(tmp_path: Path, prefs: str | None = BASELINE_PREFS) -> Path:
    savedata = tmp_path / "rimworld_data"
    (savedata / "Config").mkdir(parents=True)
    (savedata / "rimplayer_session.txt").write_text(SESSION_MARKER + "\n", encoding="utf-8")
    if prefs is not None:
        (savedata / "Config" / "Prefs.xml").write_text(prefs, encoding="utf-8")
    return savedata


def _root(savedata: Path) -> ET.Element:
    return ET.parse(savedata / "Config" / "Prefs.xml").getroot()


def test_policy_uses_only_phase1a_verified_values() -> None:
    assert dict(ISOLATED_PREFS_POLICY) == {
        "automaticPauseMode": "Never",
        "pauseOnLoad": "False",
        "runInBackground": "True",
    }


def test_pins_policy_and_preserves_other_prefs(tmp_path: Path) -> None:
    savedata = _savedata(tmp_path)
    report = ensure_isolated_prefs_policy(savedata)
    assert report["changed"] is True
    assert report["changed_keys"] == ["automaticPauseMode"]
    assert report["before"]["automaticPauseMode"] == "MajorThreat"
    root = _root(savedata)
    assert root.findtext("automaticPauseMode") == "Never"
    assert root.findtext("pauseOnLoad") == "False"
    assert root.findtext("runInBackground") == "True"
    assert root.findtext("devMode") == "True"
    assert root.findtext("volumeMaster") == "0.8"
    text = (savedata / "Config" / "Prefs.xml").read_text(encoding="utf-8")
    assert text == BASELINE_PREFS.replace(
        "<automaticPauseMode>MajorThreat</automaticPauseMode>",
        "<automaticPauseMode>Never</automaticPauseMode>",
    )


def test_idempotent_no_rewrite_when_already_pinned(tmp_path: Path) -> None:
    savedata = _savedata(tmp_path)
    ensure_isolated_prefs_policy(savedata)
    path = savedata / "Config" / "Prefs.xml"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    again = ensure_isolated_prefs_policy(savedata)
    assert again["changed"] is False
    assert again["sha256"] == digest
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_drift_is_rewritten(tmp_path: Path) -> None:
    drifted = BASELINE_PREFS.replace(
        "<pauseOnLoad>False</pauseOnLoad>", "<pauseOnLoad>True</pauseOnLoad>"
    ).replace("<runInBackground>True</runInBackground>", "<runInBackground>False</runInBackground>")
    savedata = _savedata(tmp_path, drifted)
    report = ensure_isolated_prefs_policy(savedata)
    assert set(report["changed_keys"]) == {"automaticPauseMode", "pauseOnLoad", "runInBackground"}
    assert report["after"] == dict(ISOLATED_PREFS_POLICY)


def test_missing_elements_are_added(tmp_path: Path) -> None:
    savedata = _savedata(
        tmp_path, '<?xml version="1.0" encoding="utf-8"?>\n<PrefsData>\n  <devMode>True</devMode>\n</PrefsData>\n'
    )
    report = ensure_isolated_prefs_policy(savedata)
    assert report["after"] == dict(ISOLATED_PREFS_POLICY)
    assert _root(savedata).findtext("devMode") == "True"


def test_missing_file_is_created(tmp_path: Path) -> None:
    savedata = _savedata(tmp_path, None)
    report = ensure_isolated_prefs_policy(savedata)
    assert report["created"] is True
    assert report["after"] == dict(ISOLATED_PREFS_POLICY)


def test_unverified_enum_value_refused(tmp_path: Path) -> None:
    savedata = _savedata(tmp_path)
    before = (savedata / "Config" / "Prefs.xml").read_bytes()
    with pytest.raises(PrefsPolicyError, match="unverified"):
        ensure_isolated_prefs_policy(savedata, (("automaticPauseMode", "Off"),))
    with pytest.raises(PrefsPolicyError, match="unverified"):
        ensure_isolated_prefs_policy(savedata, (("devMode", "False"),))
    assert (savedata / "Config" / "Prefs.xml").read_bytes() == before


def test_requires_disposable_marker(tmp_path: Path) -> None:
    savedata = tmp_path / "plain"
    (savedata / "Config").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="BOT_DISPOSABLE_TEST"):
        ensure_isolated_prefs_policy(savedata)
    assert not (savedata / "Config" / "Prefs.xml").exists()


def test_normal_profile_path_refused_and_untouched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_user = _savedata(tmp_path)
    monkeypatch.setattr("rimplayer.launcher.USER_LUDEON_CONFIG", fake_user)
    path = fake_user / "Config" / "Prefs.xml"
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="user's normal RimWorld profile"):
        ensure_isolated_prefs_policy(fake_user)
    assert path.read_bytes() == before


def test_path_inside_normal_profile_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_user = tmp_path / "Ludeon"
    fake_user.mkdir()
    monkeypatch.setattr("rimplayer.launcher.USER_LUDEON_CONFIG", fake_user)
    nested = _savedata(fake_user)
    before = (nested / "Config" / "Prefs.xml").read_bytes()
    with pytest.raises(RuntimeError, match="user's normal RimWorld profile"):
        ensure_isolated_prefs_policy(nested)
    assert (nested / "Config" / "Prefs.xml").read_bytes() == before


def test_launch_pins_policy_before_popen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    exe = tmp_path / "RimWorldWin64.exe"
    exe.write_bytes(b"MZ")
    savedata = tmp_path / "rimworld_data"
    prepare_isolated_data(savedata)
    (savedata / "Config" / "Prefs.xml").write_text(BASELINE_PREFS, encoding="utf-8")
    monkeypatch.setattr("rimplayer.launcher.windows_compat_runas_admin", lambda _path: False)
    monkeypatch.setattr("rimplayer.launcher.rimworld_process_running", lambda: False)
    seen: dict[str, str | None] = {}

    def fake_popen(_cmd: object) -> None:
        seen["mode"] = _root(savedata).findtext("automaticPauseMode")
        raise OSError("stop before real launch")

    monkeypatch.setattr("rimplayer.launcher.subprocess.Popen", fake_popen)
    launcher = Launcher(Settings(rimworld_executable=str(exe), rimworld_savedata_dir=savedata))
    with pytest.raises(OSError, match="stop before real launch"):
        launcher.launch(IsolatedSession(savedata, SessionProvenance.BOT_DISPOSABLE_TEST))
    assert seen["mode"] == "Never"
    assert launcher.last_prefs_policy is not None
    assert launcher.last_prefs_policy["after"] == dict(ISOLATED_PREFS_POLICY)
