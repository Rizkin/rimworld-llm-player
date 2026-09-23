from __future__ import annotations

from rimplayer.dialogs import (
    blocking_windows,
    confirmable_startup_types,
    startup_dialog_decision,
    window_content,
)
from rimplayer.state import ColonyState


def test_window_classification() -> None:
    state = ColonyState(
        windows=[
            {"window_type": "Dialog_NamePlayerSettlement", "force_pause": True},
            {"window_type": "MainTabWindow_Inspect", "force_pause": False},
        ]
    )
    blocked = blocking_windows(state)
    assert len(blocked) == 1
    assert blocked[0]["window_type"] == "Dialog_NamePlayerSettlement"


def test_startup_dialogs_allowlist_does_not_blind_close_messagebox() -> None:
    name = {"window_type": "Dialog_NamePlayerSettlement", "force_pause": True}
    error = {
        "window_type": "Dialog_MessageBox",
        "force_pause": True,
        "text": "Failed to find RimWorld.DifficultyDef named Adventure Story",
    }
    silent = {"window_type": "Dialog_MessageBox", "force_pause": True}
    assert startup_dialog_decision(name) == "confirm"
    assert startup_dialog_decision(error) == "block"
    assert startup_dialog_decision(silent) == "block"
    assert confirmable_startup_types([name, error, silent]) == ["Dialog_NamePlayerSettlement"]
    assert "Adventure Story" in window_content(error)
