"""Shared helpers for Phase 1C RIMAPI build contract (artifact-local, not product code).

Adapted from artifacts/gate_b_reliability/20260927_234603/scripts/common.py (same protected
normal-profile set, same secret handling).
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

STAMP = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[4]
ISOLATED = REPO / "runtime" / "rimworld_data"
SAVES = ISOLATED / "Saves"
PREFS = ISOLATED / "Config" / "Prefs.xml"
MODSCONFIG = ISOLATED / "Config" / "ModsConfig.xml"
NORMAL = Path(os.environ["USERPROFILE"]) / "AppData" / "LocalLow" / "Ludeon Studios" / "RimWorld by Ludeon Studios"
ENV_FILE = REPO / ".env"
GAME_DIR = Path(r"D:\Games\RimWorld")
RIMAPI_DIR = GAME_DIR / "Mods" / "RIMAPI"
BRIDGE_DIR = GAME_DIR / "Mods" / "RimPlayerBridge"
HARMONY_DIR = GAME_DIR / "Mods" / "HarmonyMod"
GATE_B = REPO / "artifacts" / "gate_b_reliability" / "20260927_234603"
FROZEN_SAVE_NAME = "gateb_frozen_base"
FROZEN_SAVE = SAVES / f"{FROZEN_SAVE_NAME}.rws"
DISPOSABLE_SAVE_NAME = "phase1c_contract_A"
RIMAPI_URL = "http://localhost:8765"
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
PROTECTED_NORMAL = [
    "Config/Prefs.xml",
    "Config/ModsConfig.xml",
    "Config/KeyPrefs.xml",
    "Config/Knowledge.xml",
    "Config/LastPlayedVersion.txt",
]
SECRET_KEYS = {"OPENROUTER_API_KEY"}
PREFS_KEYS = ("automaticPauseMode", "pauseOnLoad", "runInBackground")


def utc() -> str:
    return datetime.now(UTC).isoformat()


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


def tree_hashes(root: Path) -> dict[str, str | None]:
    return {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}


def tree_digest(files: dict[str, str | None]) -> str:
    return sha256_bytes(json.dumps(files, sort_keys=True).encode())


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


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


def isolated_save_hashes() -> dict[str, str | None]:
    return {p.name: sha256_file(p) for p in sorted(SAVES.glob("*.rws"))}


def modsconfig_order() -> list[str]:
    root = ET.fromstring(MODSCONFIG.read_text(encoding="utf-8"))
    mods = root.find("activeMods")
    return [(li.text or "").strip() for li in (mods.findall("li") if mods is not None else [])]


def prefs_values() -> dict[str, str | None]:
    root = ET.fromstring(PREFS.read_text(encoding="utf-8-sig"))
    return {k: (root.findtext(k) or None) for k in PREFS_KEYS}


def about(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"path": str(path), "exists": False}
    root = ET.fromstring(path.read_text(encoding="utf-8-sig"))
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "name": root.findtext("name"),
        "packageId": root.findtext("packageId"),
        "author": root.findtext("author"),
        "modVersion": root.findtext("modVersion"),
        "url": root.findtext("url"),
        "supportedVersions": [li.text for li in root.findall("supportedVersions/li")],
    }


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=str(REPO), text=True, encoding="utf-8",
                                       errors="replace").strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "UNKNOWN"


def src_tree_hash() -> str:
    """Same production-surface definition as the Gate B freeze fingerprint."""
    h = hashlib.sha256()
    roots = [REPO / "src", REPO / "pyproject.toml", REPO / "uv.lock", REPO / "poetry.lock", REPO / "requirements.txt"]
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
        elif root.is_dir():
            files.extend(sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                                and p.suffix not in {".pyc", ".pyo"}))
    for path in files:
        h.update(path.relative_to(REPO).as_posix().encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def git_head() -> str:
    return _git("rev-parse", "HEAD")


def git_status_porcelain() -> list[str]:
    return [ln for ln in _git("status", "--porcelain", "--untracked-files=no").splitlines() if ln.strip()]


def secret_values() -> list[str]:
    out: list[str] = []
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if "=" not in s or s.startswith("#"):
            continue
        k, v = s.split("=", 1)
        k = k.strip().upper()
        v = v.strip().strip('"').strip("'")
        if (k in SECRET_KEYS or "KEY" in k or "TOKEN" in k or "SECRET" in k) and len(v) >= 12:
            out.append(v)
    return out


def scan_for_secrets(root: Path, secrets: list[str]) -> list[str]:
    if not secrets:
        return []
    needles = [s.encode() for s in secrets]
    hits: list[str] = []
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() in {".png", ".jpg", ".rws"}:
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if any(n in data for n in needles):
            hits.append(str(p))
    return hits
