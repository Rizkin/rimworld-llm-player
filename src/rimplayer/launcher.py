from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from rimplayer.config import Settings, get_settings
from rimplayer.logging import get_logger
from rimplayer.models import SessionProvenance

log = get_logger(__name__)

STEAM_APP_ID = 294100
SESSION_MARKER = "session_provenance=BOT_DISPOSABLE_TEST"
DEFAULT_DIRECT_EXECUTABLE = Path(r"D:\Games\RimWorld\RimWorldWin64.exe")
USER_LUDEON_CONFIG = (
    Path.home() / "AppData" / "LocalLow" / "Ludeon Studios" / "RimWorld by Ludeon Studios"
)
# Isolated load order is fixed: Harmony, Core, Royalty, Ideology, Biotech, Anomaly, RIMAPI, RimPlayerBridge.
# Package IDs must be RimWorld PackageIdNonUnique (lowercase). About.xml may say
# RedEyeDev.RIMAPI; ModsConfig.xml must use redeyedev.rimapi. Mixed case makes
# 1.5 GetModWarnings Dictionary.Add throw: "same key has already been added".
ISOLATED_ACTIVE_MODS = (
    "brrainz.harmony",
    "ludeon.rimworld",
    "ludeon.rimworld.royalty",
    "ludeon.rimworld.ideology",
    "ludeon.rimworld.biotech",
    "ludeon.rimworld.anomaly",
    "redeyedev.rimapi",
    "rimplayer.bridge",
)
ISOLATED_DLC_PACKAGE_IDS = ISOLATED_ACTIVE_MODS[2:6]


class LaunchError(RuntimeError):
    pass


class IsolatedSession:
    def __init__(self, savedata: Path, provenance: SessionProvenance) -> None:
        self.savedata = savedata
        self.provenance = provenance
        self.process: subprocess.Popen[bytes] | None = None
        self.pid: int | None = None

    @property
    def is_disposable(self) -> bool:
        return self.provenance == SessionProvenance.BOT_DISPOSABLE_TEST


def configured_executable(settings: Settings) -> Path:
    raw = (settings.rimworld_executable or str(DEFAULT_DIRECT_EXECUTABLE)).strip()
    return Path(raw)


def windows_compat_runas_admin(executable: Path) -> bool:
    """True when Windows AppCompat RUNASADMIN is set on the executable."""
    if os.name != "nt":
        return False
    try:
        import winreg
    except ImportError:
        return False
    candidates = [str(executable)]
    try:
        candidates.append(str(executable.resolve()))
    except OSError:
        pass
    hives = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
    subkey = r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
    seen: set[str] = set()
    for target in candidates:
        if target in seen:
            continue
        seen.add(target)
        for hive in hives:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, target)
            except OSError:
                continue
            if "RUNASADMIN" in str(value).upper():
                return True
    return False


def validate_rimworld_executable(settings: Settings) -> Path:
    """Hard-fail if the configured direct executable is missing."""
    path = configured_executable(settings)
    if not path.is_file():
        raise LaunchError(
            f"hard configuration error: RimWorld executable does not exist: {path}"
        )
    return path


def default_steam_candidates(settings: Settings) -> list[Path]:
    candidates: list[Path] = []
    if settings.rimworld_steam_executable:
        candidates.append(Path(settings.rimworld_steam_executable))
    candidates.extend(
        [
            Path(r"C:\Program Files (x86)\Steam\steam.exe"),
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam" / "steam.exe",
        ]
    )
    return candidates


def resolve_launch_command(settings: Settings, savedata: Path) -> list[str]:
    """
    Launch preference:
    1. configured direct executable + -savedatafolder
    2. configured/found steam.exe -applaunch
    3. steam:// URI fallback only
    """
    save_arg = f"-savedatafolder={savedata}"
    try:
        exe = validate_rimworld_executable(settings)
        return [str(exe), save_arg]
    except LaunchError:
        pass
    steam = next((path for path in default_steam_candidates(settings) if path.is_file()), None)
    if steam is not None:
        return [
            str(steam),
            "-applaunch",
            str(settings.rimworld_steam_app_id),
            save_arg,
        ]
    return [f"steam://rungameid/{settings.rimworld_steam_app_id}"]


def prepare_isolated_data(savedata: Path) -> None:
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        raise RuntimeError("refusing to use the user's normal RimWorld profile")
    savedata.mkdir(parents=True, exist_ok=True)
    for name in ("Saves", "Config", "Prefs"):
        (savedata / name).mkdir(parents=True, exist_ok=True)
    marker = savedata / "rimplayer_session.txt"
    marker.write_text(SESSION_MARKER + "\n", encoding="utf-8")
    _seed_mod_config_if_missing(savedata)


def isolated_modsconfig_xml(*, version: str = "1.5.4063 rev1072") -> str:
    """Canonical isolated ModsConfig. Order is ISOLATED_ACTIVE_MODS only."""
    active = "\n".join(f"    <li>{mod}</li>" for mod in ISOLATED_ACTIVE_MODS)
    expansions = "\n".join(f"    <li>{mod}</li>" for mod in ISOLATED_DLC_PACKAGE_IDS)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<ModsConfigData>\n"
        f"  <version>{version}</version>\n"
        "  <activeMods>\n"
        f"{active}\n"
        "  </activeMods>\n"
        "  <knownExpansions>\n"
        f"{expansions}\n"
        "  </knownExpansions>\n"
        "</ModsConfigData>\n"
    )


def _active_mods_from_xml(text: str) -> list[str]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    mods = root.find("activeMods")
    if mods is None:
        return []
    return [(item.text or "").strip() for item in mods.findall("li") if (item.text or "").strip()]


def _seed_mod_config_if_missing(savedata: Path) -> None:
    """Write an isolated ModsConfig: Harmony, Core, 4 DLCs, RIMAPI, RimPlayerBridge.

    Never writes back to the user's normal RimWorld profile.
    """
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        raise RuntimeError("refusing to use the user's normal RimWorld profile")
    dest = savedata / "Config" / "ModsConfig.xml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    current = dest.read_text(encoding="utf-8") if dest.exists() else ""
    if tuple(_active_mods_from_xml(current)) == ISOLATED_ACTIVE_MODS:
        return
    dest.write_text(isolated_modsconfig_xml(), encoding="utf-8")
    log.info(
        "wrote isolated ModsConfig.xml order=%s",
        ",".join(ISOLATED_ACTIVE_MODS),
    )


def isolated_session_marker(savedata: Path) -> str | None:
    marker = savedata / "rimplayer_session.txt"
    if not marker.exists():
        return None
    return marker.read_text(encoding="utf-8").strip()


def is_bot_disposable_session(savedata: Path) -> bool:
    text = isolated_session_marker(savedata) or ""
    return SESSION_MARKER in text


def isolated_prefs_path(savedata: Path) -> Path:
    return savedata / "Config" / "Prefs.xml"


# ADR-V2.1-002 isolated bot-profile pause policy. Values are the serialized
# Verse enum / bool names verified live in Phase 1A (v2_pause_prefs_qual/20260927_210137):
# AutomaticPauseMode {Never=0, MajorThreat=1, AnyThreat=2, AnyLetter=3}.
ISOLATED_PREFS_POLICY: tuple[tuple[str, str], ...] = (
    ("automaticPauseMode", "Never"),
    ("pauseOnLoad", "False"),
    ("runInBackground", "True"),
)
_PREFS_ALLOWED_VALUES: dict[str, frozenset[str]] = {
    "automaticPauseMode": frozenset({"Never", "MajorThreat", "AnyThreat", "AnyLetter"}),
    "pauseOnLoad": frozenset({"True", "False"}),
    "runInBackground": frozenset({"True", "False"}),
}


class PrefsPolicyError(LaunchError):
    pass


def _refuse_normal_profile(path: Path) -> None:
    target = path.resolve()
    user = USER_LUDEON_CONFIG.resolve()
    if target == user or target.is_relative_to(user):
        raise RuntimeError("refusing to use the user's normal RimWorld profile")


def read_prefs_values(path: Path, keys: tuple[str, ...]) -> dict[str, str | None]:
    if not path.exists():
        return dict.fromkeys(keys)
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return dict.fromkeys(keys)
    values: dict[str, str | None] = {}
    for key in keys:
        elem = root.find(key)
        values[key] = None if elem is None else (elem.text or "").strip()
    return values


def _set_prefs_element(text: str, key: str, value: str) -> str:
    """Replace one top-level ``<key>..</key>`` element in place; append if missing."""
    pattern = re.compile(rf"<{key}\s*(?:/>|>[^<]*</{key}>)")
    replacement = f"<{key}>{value}</{key}>"
    if pattern.search(text):
        return pattern.sub(replacement, text, count=1)
    close = text.rfind("</PrefsData>")
    if close < 0:
        raise PrefsPolicyError("isolated Prefs.xml has no PrefsData root")
    return f"{text[:close]}  {replacement}\n{text[close:]}"


def ensure_isolated_prefs_policy(
    savedata: Path,
    policy: tuple[tuple[str, str], ...] = ISOLATED_PREFS_POLICY,
) -> dict[str, Any]:
    """Pin isolated Prefs.xml to ``policy`` and re-verify. Never touches the user profile."""
    _refuse_normal_profile(savedata)
    if not is_bot_disposable_session(savedata):
        raise RuntimeError("isolated Prefs.xml policy requires BOT_DISPOSABLE_TEST")
    for key, value in policy:
        allowed = _PREFS_ALLOWED_VALUES.get(key)
        if allowed is None or value not in allowed:
            raise PrefsPolicyError(f"unverified Prefs policy value {key}={value}")
    path = isolated_prefs_path(savedata)
    _refuse_normal_profile(path)
    keys = tuple(key for key, _ in policy)
    before = read_prefs_values(path, keys)
    created = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        '<?xml version="1.0" encoding="utf-8"?>\n<PrefsData>\n</PrefsData>\n'
        if created
        else path.read_text(encoding="utf-8")
    )
    changed_keys = [key for key, value in policy if before.get(key) != value]
    if created or changed_keys:
        for key, value in policy:
            text = _set_prefs_element(text, key, value)
        path.write_text(text, encoding="utf-8")
        log.info(
            "pinned isolated Prefs.xml policy %s (was %s)",
            ",".join(f"{k}={v}" for k, v in policy),
            ",".join(f"{k}={before.get(k)}" for k in keys),
        )
    after = read_prefs_values(path, keys)
    mismatched = {key: after.get(key) for key, value in policy if after.get(key) != value}
    if mismatched:
        raise PrefsPolicyError(f"isolated Prefs.xml policy not applied: {mismatched}")
    return {
        "path": str(path),
        "created": created,
        "changed": bool(created or changed_keys),
        "changed_keys": changed_keys,
        "before": before,
        "after": after,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def ensure_run_in_background_prelaunch(savedata: Path) -> dict[str, Any]:
    """Set isolated Prefs.xml runInBackground=True. Never touches the user profile."""
    report = ensure_isolated_prefs_policy(savedata, (("runInBackground", "True"),))
    return {
        "path": report["path"],
        "changed": report["changed"],
        "created": report["created"],
        "value": True,
        "previous": report["before"].get("runInBackground") or "",
    }


class Launcher:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.session: IsolatedSession | None = None
        self.last_prefs_policy: dict[str, Any] | None = None

    def savedata_dir(self) -> Path:
        return self.settings.isolated_savedata_dir()

    def create_session(
        self, provenance: SessionProvenance = SessionProvenance.BOT_DISPOSABLE_TEST
    ) -> IsolatedSession:
        savedata = self.savedata_dir()
        prepare_isolated_data(savedata)
        self.session = IsolatedSession(savedata, provenance)
        log.info("isolated savedatafolder=%s provenance=%s", savedata, provenance.value)
        return self.session

    def assert_not_user_profile(self, savedata: Path) -> None:
        user_profile = USER_LUDEON_CONFIG
        if savedata.resolve() == user_profile.resolve():
            raise RuntimeError("refusing to use the user's normal RimWorld profile")

    def launch(self, session: IsolatedSession, extra_args: list[str] | None = None) -> subprocess.Popen[bytes] | None:
        self.assert_not_user_profile(session.savedata)
        if session.is_disposable:
            self.last_prefs_policy = ensure_isolated_prefs_policy(session.savedata)
        cmd = resolve_launch_command(self.settings, session.savedata)
        if extra_args:
            cmd = [*cmd, *extra_args]
        if len(cmd) == 1 and cmd[0].startswith("steam://"):
            log.warning("using Steam URI fallback %s", cmd[0])
            if os.name == "nt":
                os.startfile(cmd[0])
            else:
                subprocess.Popen(["xdg-open", cmd[0]])
            raise LaunchError("Steam URI fallback used; process handle unavailable")
        if rimworld_process_running():
            raise LaunchError("RimWorld still running; refusing second instance")
        exe_path = Path(cmd[0])
        if windows_compat_runas_admin(exe_path):
            raise LaunchError(
                f"unattended configuration failure: Windows RUNASADMIN is set on {exe_path}. "
                "Disable 'Run this program as an administrator' on the Compatibility tab."
            )
        log.info("launching %s", cmd)
        try:
            session.process = subprocess.Popen(cmd)
        except OSError as exc:
            if os.name == "nt" and getattr(exc, "winerror", None) == 740:
                raise LaunchError(
                    "unattended configuration failure: Popen WinError 740 elevation required. "
                    "Disable RUNASADMIN; do not use a UAC Start-Process fallback."
                ) from exc
            raise
        session.pid = session.process.pid if session.process is not None else None
        return session.process

    def assert_unattended_executable(self) -> Path:
        exe = validate_rimworld_executable(self.settings)
        if windows_compat_runas_admin(exe):
            raise LaunchError(
                f"unattended configuration failure: Windows RUNASADMIN is set on {exe}. "
                "Disable 'Run this program as an administrator' on the Compatibility tab. "
                "Unattended mode will not prompt UAC."
            )
        return exe

    def process_running(self, session: IsolatedSession) -> bool:
        if session.process is None:
            return rimworld_process_running()
        return session.process.poll() is None

    def terminate(self, session: IsolatedSession, timeout: float = 20.0) -> None:
        if session.process is not None and session.process.poll() is None:
            session.process.terminate()
            deadline = time.time() + timeout
            while time.time() < deadline and session.process.poll() is None:
                time.sleep(0.2)
            if session.process.poll() is None:
                session.process.kill()
            return
        if os.name == "nt" and session.is_disposable and rimworld_process_running():
            log.warning("terminating isolated RimWorld via taskkill")
            completed = subprocess.run(
                ["taskkill", "/IM", "RimWorldWin64.exe", "/F"],
                capture_output=True,
                text=True,
                check=False,
            )
            if rimworld_process_running():
                log.warning(
                    "taskkill did not stop RimWorld (code=%s stderr=%s)",
                    completed.returncode,
                    (completed.stderr or "").strip(),
                )


def rimworld_process_running() -> bool:
    return bool(rimworld_pids())


def rimworld_pids() -> list[int]:
    if os.name != "nt":
        return []
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq RimWorldWin64.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return []
    pids: list[int] = []
    for line in (completed.stdout or "").splitlines():
        parts = [item.strip().strip('"') for item in line.split(",")]
        if len(parts) >= 2 and parts[0].lower().startswith("rimworld") and parts[1].isdigit():
            pids.append(int(parts[1]))
    return pids


def rimworld_pid() -> int | None:
    pids = rimworld_pids()
    return pids[0] if pids else None


def focus_rimworld_window() -> bool:
    """Foreground the RimWorld window so Unity Update() can drain RIMAPI.

    RIMAPI processes queued HTTP requests on the Unity main thread during Update(),
    so an unfocused window with run_in_background=false will time out.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return False
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[untyped-decorator]
    def _enum(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value or ""
        if "rimworld" in title.lower():
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
            found.append(int(hwnd))
        return True

    user32.EnumWindows(_enum, 0)
    if found:
        log.info("focused RimWorld window hwnd=%s", found[0])
        return True
    log.warning("could not find a RimWorld window to focus")
    return False


def unfocus_rimworld_window() -> bool:
    """Move Windows focus off RimWorld so the unfocused-API test is real."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    console = int(kernel32.GetConsoleWindow() or 0)
    if console and user32.IsWindowVisible(console):
        user32.ShowWindow(console, 9)
        if user32.SetForegroundWindow(console):
            log.info("unfocused RimWorld by foregrounding console hwnd=%s", console)
            return True
    pids = {os.getpid(), os.getppid()}
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[untyped-decorator]
    def _enum(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = (buf.value or "").lower()
        if "rimworld" in title:
            return True
        owned = int(pid.value) in pids
        cursor = "cursor" in title
        if not owned and not cursor:
            return True
        user32.ShowWindow(hwnd, 9)
        if user32.SetForegroundWindow(hwnd):
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(_enum, 0)
    if found:
        log.info("unfocused RimWorld by foregrounding hwnd=%s", found[0])
        return True
    log.warning("could not move focus off RimWorld")
    return False
