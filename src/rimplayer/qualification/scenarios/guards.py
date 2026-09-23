"""Hard guards for the qualification scenario harness."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rimplayer.benchmark import load_lock, progress_path
from rimplayer.config import Settings
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session

# Set only by `python -m rimplayer qualify scenario <name>` — not a loose env typo.
_ACTIVE_SCENARIO: str | None = None

# Test seams (never set by production CLI).
_FORCE_GATE_9B_ACTIVE: bool = False
_FORCE_CLI_OK: bool | None = None

ALLOWED_SCENARIOS = frozenset(
    {
        "raid",
        "medical",
        "fire",
        "food",
        "combat-waves",
        "temperature",
        "temperature-safe",
        "power",
        "survival-pack",
        "survival-open",
    }
)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ScenarioGuardError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def enter_scenario_mode(name: str) -> None:
    global _ACTIVE_SCENARIO
    if name not in ALLOWED_SCENARIOS:
        raise ScenarioGuardError("SCENARIO_UNKNOWN", f"unsupported scenario: {name}")
    _ACTIVE_SCENARIO = name


def exit_scenario_mode() -> None:
    global _ACTIVE_SCENARIO
    _ACTIVE_SCENARIO = None


def active_scenario() -> str | None:
    return _ACTIVE_SCENARIO


def scenario_mode_on() -> bool:
    return _ACTIVE_SCENARIO in ALLOWED_SCENARIOS


def is_loopback_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host in LOOPBACK_HOSTS


def gate_9b_is_active(settings: Settings) -> bool:
    """True only while a Gate 9B/9C attempt is in flight or an incomplete live series runs."""
    import json

    if _FORCE_GATE_9B_ACTIVE:
        return True
    path = progress_path(settings)
    if not path.is_file():
        return False
    try:
        progress: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return False
    if not isinstance(progress, dict):
        return False
    if progress.get("in_flight"):
        return True
    if progress.get("register_only"):
        return False
    n = int(progress.get("n") or 0)
    attempts = int(progress.get("attempts") or 0)
    if n >= 12 and attempts < n and progress.get("ok") is not True:
        return True
    # Stale lock alone (register_only) is not "active".
    _ = load_lock(settings)
    return False


def assert_cli_command(argv: list[str] | None = None) -> None:
    if _FORCE_CLI_OK is True:
        return
    if _FORCE_CLI_OK is False:
        raise ScenarioGuardError("CLI_PROVENANCE", "scenario CLI provenance missing")
    args = list(argv if argv is not None else sys.argv)
    lowered = [str(a).lower() for a in args]
    if "qualify" not in lowered or "scenario" not in lowered:
        raise ScenarioGuardError(
            "CLI_PROVENANCE",
            "scenario driver requires `python -m rimplayer qualify scenario <name>`",
        )
    # Require a known scenario token after "scenario".
    try:
        idx = lowered.index("scenario")
    except ValueError as exc:
        raise ScenarioGuardError("CLI_PROVENANCE", "scenario token missing") from exc
    if idx + 1 >= len(lowered) or lowered[idx + 1] not in ALLOWED_SCENARIOS:
        raise ScenarioGuardError(
            "CLI_PROVENANCE",
            "scenario name must be allowlisted "
            "(raid|medical|fire|food|combat-waves|temperature|temperature-safe|"
            "power|survival-pack|survival-open)",
        )


def assert_scenario_allowed(
    settings: Settings,
    *,
    argv: list[str] | None = None,
    require_cli: bool = True,
) -> None:
    """Refuse unless disposable isolated colony + scenario mode + loopback + CLI."""
    if not scenario_mode_on():
        raise ScenarioGuardError(
            "SCENARIO_MODE_OFF",
            "qualification scenario mode is not active",
        )
    savedata = settings.isolated_savedata_dir()
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        raise ScenarioGuardError(
            "USER_PROFILE_REFUSED",
            "refusing to use the user's normal RimWorld profile",
        )
    # Also refuse if configured savedata path points at Ludeon.
    configured = Path(settings.rimworld_savedata_dir)
    if not configured.is_absolute():
        configured = (Path.cwd() / configured).resolve()
    else:
        configured = configured.resolve()
    if configured == USER_LUDEON_CONFIG.resolve():
        raise ScenarioGuardError(
            "USER_PROFILE_REFUSED",
            "configured savedata is the Ludeon profile",
        )
    if not is_bot_disposable_session(savedata):
        raise ScenarioGuardError(
            "ISOLATION_REQUIRED",
            "isolated session_provenance=BOT_DISPOSABLE_TEST is missing",
        )
    if gate_9b_is_active(settings):
        raise ScenarioGuardError(
            "GATE_9B_ACTIVE",
            "Gate 9B/9C benchmark is active; refusing scenario harness",
        )
    if not is_loopback_url(settings.rimapi_url):
        raise ScenarioGuardError(
            "NON_LOOPBACK",
            f"RIMAPI host must be loopback, got {settings.rimapi_url!r}",
        )
    if require_cli:
        assert_cli_command(argv)
