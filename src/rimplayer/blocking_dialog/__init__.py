"""Blocking Dialog Manager. Emits allowlisted intents. Does not call RIMAPI."""

from rimplayer.blocking_dialog.classify import ClassifiedDialog, classify_window, fingerprint_of
from rimplayer.blocking_dialog.manager import (
    BlockingDialogManager,
    DialogCycle,
    dialog_speed_resume_allowed,
)
from rimplayer.blocking_dialog.models import DialogCategory, DialogSeverity, DialogState

__all__ = [
    "BlockingDialogManager",
    "ClassifiedDialog",
    "DialogCategory",
    "DialogCycle",
    "DialogSeverity",
    "DialogState",
    "classify_window",
    "dialog_speed_resume_allowed",
    "fingerprint_of",
]
