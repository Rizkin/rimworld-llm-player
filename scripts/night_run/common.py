"""Shared paths, hashes and guards for the night run.

Adapted from artifacts/v2_commitments_act/20260929_105845/scripts/common.py (same protected
normal-profile set, pinned RIMAPI DLL, base-save hashes and secret handling), but tracked in the repo
and parameterised by the run's own output directory instead of an artifact stamp.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
# CODE is this checkout (imported rimplayer, git identity, src hash). REPO holds the shared data (runtime/,
# .env, artifacts/); RIMPLAYER_DATA_ROOT lets a frozen code checkout drive the main tree's isolated profile.
CODE = HERE.parents[1]
REPO = Path(os.environ["RIMPLAYER_DATA_ROOT"]).resolve() if os.environ.get("RIMPLAYER_DATA_ROOT") else CODE
ISOLATED = REPO / "runtime" / "rimworld_data"
SAVES = ISOLATED / "Saves"
PREFS = ISOLATED / "Config" / "Prefs.xml"
MODSCONFIG = ISOLATED / "Config" / "ModsConfig.xml"
NORMAL = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "AppData" / "LocalLow" / "Ludeon Studios" / \
    "RimWorld by Ludeon Studios"
ENV_FILE = REPO / ".env"
GAME_DIR = Path(r"D:\Games\RimWorld")
RIMAPI_DLL = GAME_DIR / "Mods" / "RIMAPI" / "1.5" / "Assemblies" / "RIMAPI.dll"
BRIDGE_DIR = GAME_DIR / "Mods" / "RimPlayerBridge"
PINNED_RIMAPI_DLL_SHA = "daa5163cddef2521de391ada07ef63b3ebe03879774230ac97cb4d14e7387304"
BASE_SAVES = {
    "gateb_frozen_base": "af6a572e51ee2120e7eff438f666fe6940e0d7abba967d85a0cb11705efc87ff",
    "v21_base_manualprio": "6e487aef8da536aa6375a71880b2754122f09402ccc55b91dff0578da6694941",
    # v21_base_manualprio + one colonist-built FueledStove (id 35200), no bills; built via ActionExecutor
    # blueprint_place, see artifacts/worktable_bill_probe/20260929_171829/.
    "v21_base_worktable": "e37febb67d5118d07e4e550322ee7d2994c7d54946338c18cf5c9d8a2d1c2f12",
}
PROTECTED_SAVES = frozenset({"gateb_frozen_base.rws", "v21_base_manualprio.rws", "v21_base_worktable.rws",
                             "rimplayer_A.rws", "rimplayer_B.rws"})
EXPECTED_MODS = (
    "brrainz.harmony",
    "ludeon.rimworld",
    "ludeon.rimworld.royalty",
    "ludeon.rimworld.ideology",
    "ludeon.rimworld.biotech",
    "ludeon.rimworld.anomaly",
    "redeyedev.rimapi",
    "rimplayer.bridge",
)
PROTECTED_NORMAL = (
    "Config/Prefs.xml",
    "Config/ModsConfig.xml",
    "Config/KeyPrefs.xml",
    "Config/Knowledge.xml",
    "Config/LastPlayedVersion.txt",
)
PREFS_EXPECTED = {"automaticPauseMode": "Never", "pauseOnLoad": "False", "runInBackground": "True"}
SECRET_KEY_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
CLOSEOUT_ROOT = REPO / "artifacts" / "run_closeout"
STALL_ROOTS = (REPO / "artifacts" / "stall_incidents", REPO / "runtime" / "stall_incidents")
RIM_LOG = REPO / "runtime" / "logs" / "rimplayer.log"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def utc() -> str:
    return datetime.now(UTC).isoformat()


def log(msg: str) -> None:
    print(f"{utc()} {msg}", flush=True)


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, default=str) + "\n")


def normal_profile_hashes() -> dict[str, Any]:
    protected: dict[str, str | None] = {rel: sha256_file(NORMAL / rel) for rel in PROTECTED_NORMAL}
    saves_dir = NORMAL / "Saves"
    if saves_dir.is_dir():
        for p in sorted(saves_dir.rglob("*")):
            if p.is_file():
                protected["Saves/" + p.relative_to(saves_dir).as_posix()] = sha256_file(p)
    return {
        "path": str(NORMAL),
        "exists": NORMAL.is_dir(),
        "protected_set": protected,
        "protected_set_sha256": sha256_bytes(json.dumps(protected, sort_keys=True).encode()),
        "excluded": ["Player.log", "Player-prev.log"],
    }


def modsconfig_order() -> list[str]:
    if not MODSCONFIG.is_file():
        return []
    try:
        root = ET.fromstring(MODSCONFIG.read_text(encoding="utf-8"))
    except ET.ParseError:
        return []
    mods = root.find("activeMods")
    return [(li.text or "").strip() for li in (mods.findall("li") if mods is not None else [])]


def prefs_values() -> dict[str, str | None]:
    if not PREFS.is_file():
        return dict.fromkeys(PREFS_EXPECTED)
    try:
        root = ET.fromstring(PREFS.read_text(encoding="utf-8-sig"))
    except ET.ParseError:
        return dict.fromkeys(PREFS_EXPECTED)
    return {k: (root.findtext(k) or None) for k in PREFS_EXPECTED}


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=str(CODE), text=True, encoding="utf-8",
                                       errors="replace", stderr=subprocess.DEVNULL).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "UNKNOWN"


def git_head() -> str:
    return _git("rev-parse", "HEAD")


def git_status_tracked() -> list[str]:
    return [ln for ln in _git("status", "--porcelain", "--untracked-files=no").splitlines() if ln.strip()]


def src_tree_hash() -> str:
    h = hashlib.sha256()
    roots = [CODE / "src", CODE / "pyproject.toml", CODE / "uv.lock", CODE / "requirements.txt"]
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
        elif root.is_dir():
            files.extend(sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                                and p.suffix not in {".pyc", ".pyo"}))
    for path in files:
        h.update(path.relative_to(CODE).as_posix().encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def env_sha256() -> str | None:
    return sha256_bytes(ENV_FILE.read_bytes()) if ENV_FILE.is_file() else None


def secret_values() -> list[str]:
    """Values of .env keys that look secret (never logged; used only for redaction/scans)."""
    if not ENV_FILE.is_file():
        return []
    out: list[str] = []
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if "=" not in s or s.startswith("#"):
            continue
        k, v = s.split("=", 1)
        k = k.strip().upper()
        v = v.strip().strip('"').strip("'")
        if any(hint in k for hint in SECRET_KEY_HINTS) and len(v) >= 12:
            out.append(v)
    return out


def env_key_present(name: str) -> bool:
    if os.environ.get(name):
        return True
    if not ENV_FILE.is_file():
        return False
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        if k.strip().upper() == name.upper() and v.strip().strip('"').strip("'"):
            return True
    return False


def _powershell_json(script: str, timeout: float = 30.0) -> Any:
    try:
        cp = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=timeout, check=False, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    out = (cp.stdout or "").strip()
    if not out:
        return []
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return {"error": "unparseable powershell output"}
    return data if isinstance(data, list) else [data]


def rimworld_processes() -> list[dict[str, Any]]:
    """RimWorld processes with their command line; ``isolated`` is True only when the process was
    started with our isolated -savedatafolder (so it is safe for the night run to stop it)."""
    data = _powershell_json(
        "Get-CimInstance Win32_Process -Filter \"Name='RimWorldWin64.exe'\" | "
        "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")
    if isinstance(data, dict):
        return [{"error": data.get("error")}]
    iso = str(ISOLATED.resolve()).lower().rstrip("\\")
    out = []
    for row in data:
        if not isinstance(row, dict):
            continue
        cmd = str(row.get("CommandLine") or "")
        out.append({"pid": row.get("ProcessId"), "isolated": iso in cmd.lower().replace("/", "\\"),
                    "cmdline_known": bool(cmd)})
    return out


def kill_isolated_rimworld() -> dict[str, Any]:
    """taskkill only PIDs whose command line proves they are the isolated instance."""
    procs = rimworld_processes()
    killed, refused = [], []
    for p in procs:
        pid = p.get("pid")
        if not isinstance(pid, int):
            continue
        if not p.get("isolated"):
            refused.append(pid)
            continue
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False,
                       creationflags=CREATE_NO_WINDOW)
        killed.append(pid)
    return {"killed": killed, "refused_foreign": refused}


def heavy_processes(top: int = 12) -> Any:
    """Top processes by CPU seconds and working set; reported only, never touched."""
    return _powershell_json(
        "Get-Process | Sort-Object -Property CPU -Descending | Select-Object -First "
        f"{int(top)} Name,Id,@{{n='cpu_s';e={{[math]::Round($_.CPU,1)}}}},"
        "@{n='ws_mb';e={[math]::Round($_.WorkingSet64/1MB)}} | ConvertTo-Json -Compress")


def memory_status() -> dict[str, Any]:
    if os.name != "nt":
        return {"available": False}
    import ctypes
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return {"available": False}
    return {"available": True, "memory_load_pct": st.dwMemoryLoad,
            "total_gb": round(st.ullTotalPhys / 2**30, 1), "free_gb": round(st.ullAvailPhys / 2**30, 1)}


def cpu_busy_pct(sample_s: float = 2.0) -> float | None:
    if os.name != "nt":
        return None
    import ctypes
    import time
    from ctypes import wintypes

    def snap() -> tuple[int, int, int]:
        idle, kern, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))

        def v(ft: wintypes.FILETIME) -> int:
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        return v(idle), v(kern), v(user)

    i1, k1, u1 = snap()
    time.sleep(sample_s)
    i2, k2, u2 = snap()
    total = (k2 - k1) + (u2 - u1)
    if total <= 0:
        return None
    return round(100.0 * (total - (i2 - i1)) / total, 1)


def idle_seconds() -> float | None:
    """Seconds since last user input system-wide (GetLastInputInfo); read-only."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return None
    now = int(ctypes.windll.kernel32.GetTickCount()) & 0xFFFFFFFF
    return float(((now - int(lii.dwTime)) & 0xFFFFFFFF) / 1000.0)


def isolated_save_path(stem: str) -> Path:
    return SAVES / f"{stem}.rws"


def assert_disposable_name(name: str) -> None:
    """Refuse to create or delete anything that is a protected save or a base save."""
    fname = name if name.endswith(".rws") else f"{name}.rws"
    stem = fname[:-4]
    if fname in PROTECTED_SAVES or stem in BASE_SAVES:
        raise RuntimeError(f"refusing to touch protected save {fname}")
    if not stem.startswith("night"):
        raise RuntimeError(f"night-run disposable saves must start with 'night': {fname}")
