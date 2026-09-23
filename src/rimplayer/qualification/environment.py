"""Phase 0 — read-only environment certification. No RimWorld launch.

`qualify environment --repair` may sync isolated ModsConfig / dirs / bridge DLL only.
Never touches the Ludeon user profile. Qualify never auto-edits Python/C# on failure.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from rimplayer.config import AiMode, Settings
from rimplayer.launcher import (
    ISOLATED_ACTIVE_MODS,
    USER_LUDEON_CONFIG,
    is_bot_disposable_session,
    isolated_modsconfig_xml,
    prepare_isolated_data,
)
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import MatrixRow, QualificationRun

SESSION_PROVENANCE = "BOT_DISPOSABLE_TEST"
EXPECTED_SAVEDATA = Path("D:/Rim_worldplayer/runtime/rimworld_data")
BRIDGE_PACKAGE_ID = "rimplayer.bridge"
BRIDGE_DLL_NAME = "RimPlayerBridge.dll"


class EnvironmentAbort(RuntimeError):
    """Campaign stop: isolation cannot be proven."""


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _git_status(repo_root: Path) -> dict[str, Any]:
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return {
            "head": (head.stdout or "").strip() or None,
            "porcelain": (status.stdout or "").strip().splitlines(),
            "exit_code": status.returncode,
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": str(exc)}


def _needle_layers(path: Path) -> int | None:
    name = path.name.lower()
    if "16l" in name:
        return 16
    if "20l" in name:
        return 20
    return None


def _package_version(name: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:
        return None


def _dashboard_build_hash(repo_root: Path) -> str | None:
    dist = repo_root / "dashboard" / "dist"
    if not dist.is_dir():
        return None
    digest = hashlib.sha256()
    files = sorted(path for path in dist.rglob("*") if path.is_file())
    if not files:
        return None
    for path in files[:200]:
        digest.update(path.relative_to(dist).as_posix().encode())
        file_hash = _sha256(path)
        digest.update((file_hash or "").encode())
    return digest.hexdigest()


def _ai_mode_value(mode: AiMode | str | None) -> str:
    if mode is None:
        return ""
    if hasattr(mode, "value"):
        return str(mode.value)
    return str(mode)


def _active_mods_from_xml(text: str) -> list[str]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    mods = root.find("activeMods")
    if mods is None:
        return []
    return [(item.text or "").strip() for item in mods.findall("li") if (item.text or "").strip()]


def _refuse_ludeon_profile(savedata: Path) -> None:
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        raise EnvironmentAbort("refusing to touch the normal Ludeon RimWorld profile")


def repo_bridge_mod_root(repo_root: Path) -> Path:
    return repo_root / "mods" / "RimPlayerBridge"


def repo_bridge_dll(repo_root: Path) -> Path:
    return repo_bridge_mod_root(repo_root) / "1.5" / "Assemblies" / BRIDGE_DLL_NAME


def isolated_bridge_mod_root(settings: Settings) -> Path:
    """RimWorld loads mods from <game>/Mods, not from -savedatafolder."""
    exe = Path(settings.rimworld_executable)
    return exe.parent / "Mods" / "RimPlayerBridge"


def isolated_bridge_dll(settings: Settings) -> Path:
    return isolated_bridge_mod_root(settings) / "1.5" / "Assemblies" / BRIDGE_DLL_NAME


def ensure_qualification_dirs(artifacts_dir: Path) -> list[str]:
    """Ensure campaign artifact root exists (no code edits)."""
    created: list[str] = []
    base = artifacts_dir / "qualification"
    if not base.exists():
        base.mkdir(parents=True, exist_ok=True)
        created.append(str(base))
    return created


def sync_isolated_modsconfig(savedata: Path) -> dict[str, Any]:
    """Rewrite isolated ModsConfig from ISOLATED_ACTIVE_MODS only."""
    _refuse_ludeon_profile(savedata)
    dest = savedata / "Config" / "ModsConfig.xml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    before = _active_mods_from_xml(dest.read_text(encoding="utf-8") if dest.is_file() else "")
    dest.write_text(isolated_modsconfig_xml(), encoding="utf-8")
    after = list(ISOLATED_ACTIVE_MODS)
    return {
        "path": str(dest),
        "before": before,
        "after": after,
        "changed": before != after,
    }


def deploy_bridge_dll(settings: Settings, *, repo_root: Path) -> dict[str, Any]:
    """Copy built bridge DLL (+ About.xml) into the game Mods path used by isolated launches."""
    savedata = settings.rimworld_savedata_dir.resolve()
    _refuse_ludeon_profile(savedata)
    source_dll = repo_bridge_dll(repo_root)
    source_about = repo_bridge_mod_root(repo_root) / "About" / "About.xml"
    dest_root = isolated_bridge_mod_root(settings)
    dest_dll = isolated_bridge_dll(settings)
    dest_about = dest_root / "About" / "About.xml"
    if not source_dll.is_file():
        return {
            "ok": False,
            "reason": f"built bridge DLL missing: {source_dll}",
            "source_dll": str(source_dll),
            "dest_dll": str(dest_dll),
            "bridge_present": False,
        }
    source_hash = _sha256(source_dll)
    dest_hash = _sha256(dest_dll) if dest_dll.is_file() else None
    copied = False
    skipped_identical = False
    if dest_hash is not None and dest_hash == source_hash:
        skipped_identical = True
    else:
        dest_dll.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(source_dll, dest_dll)
            copied = True
        except PermissionError as exc:
            # Destination may be locked by a running RimWorld process.
            if dest_dll.is_file() and _sha256(dest_dll) == source_hash:
                skipped_identical = True
            else:
                return {
                    "ok": False,
                    "reason": f"bridge DLL copy locked or failed: {exc}",
                    "source_dll": str(source_dll),
                    "dest_dll": str(dest_dll),
                    "bridge_present": dest_dll.is_file(),
                }
    about_copied = False
    if source_about.is_file():
        dest_about.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(source_about, dest_about)
            about_copied = True
        except PermissionError:
            about_copied = dest_about.is_file()
    present = dest_dll.is_file()
    return {
        "ok": present,
        "source_dll": str(source_dll),
        "dest_dll": str(dest_dll),
        "dest_about": str(dest_about) if dest_about.is_file() else None,
        "bridge_present": present,
        "sha256": _sha256(dest_dll) if present else None,
        "copied": copied,
        "skipped_identical": skipped_identical,
        "about_copied": about_copied,
    }


def repair_isolated_environment(settings: Settings, *, repo_root: Path) -> dict[str, Any]:
    """Disk-only repair: ModsConfig, qualification dirs, bridge DLL. No Ludeon profile."""
    savedata = settings.rimworld_savedata_dir.resolve()
    _refuse_ludeon_profile(savedata)
    prepare_isolated_data(savedata)
    modsconfig = sync_isolated_modsconfig(savedata)
    dirs = ensure_qualification_dirs(settings.artifacts_dir)
    bridge = deploy_bridge_dll(settings, repo_root=repo_root)
    return {
        "repaired": True,
        "modsconfig": modsconfig,
        "qualification_dirs_created": dirs,
        "bridge_deploy": bridge,
    }


def inspect_modsconfig_and_bridge(settings: Settings, *, repo_root: Path) -> dict[str, Any]:
    savedata = settings.rimworld_savedata_dir.resolve()
    _refuse_ludeon_profile(savedata)
    modsconfig_path = savedata / "Config" / "ModsConfig.xml"
    text = modsconfig_path.read_text(encoding="utf-8") if modsconfig_path.is_file() else ""
    actual = _active_mods_from_xml(text)
    expected = list(ISOLATED_ACTIVE_MODS)
    expected_set = set(expected)
    actual_set = set(actual)
    missing = [mod for mod in expected if mod not in actual_set]
    unexpected = [mod for mod in actual if mod not in expected_set]
    dest_dll = isolated_bridge_dll(settings)
    repo_dll = repo_bridge_dll(repo_root)
    bridge_present = dest_dll.is_file()
    return {
        "modsconfig_path": str(modsconfig_path),
        "modsconfig_present": modsconfig_path.is_file(),
        "modsconfig_expected": expected,
        "modsconfig_actual": actual,
        "missing_mods": missing,
        "unexpected_mods": unexpected,
        "bridge_present": bridge_present,
        "bridge_dll_path": str(dest_dll),
        "bridge_repo_dll_path": str(repo_dll),
        "bridge_repo_dll_present": repo_dll.is_file(),
        "modsconfig_contains_bridge": BRIDGE_PACKAGE_ID in actual,
    }


def certify_environment(
    settings: Settings,
    run: QualificationRun,
    *,
    repo_root: Path,
    configured_ai_mode: AiMode | str | None = None,
) -> dict[str, Any]:
    savedata = settings.rimworld_savedata_dir.resolve()
    expected = EXPECTED_SAVEDATA.resolve()
    user_profile = USER_LUDEON_CONFIG.resolve()
    provenance_ok = is_bot_disposable_session(savedata) or (
        (savedata / "rimplayer_session.txt").is_file()
        and SESSION_PROVENANCE in (savedata / "rimplayer_session.txt").read_text(encoding="utf-8")
    )
    # Fresh trees may not have the marker yet; require path isolation at minimum.
    path_isolated = savedata != user_profile and "rimworld_data" in savedata.as_posix().lower()
    if savedata == user_profile:
        raise EnvironmentAbort("savedatafolder points at the normal Ludeon profile")
    if not path_isolated:
        raise EnvironmentAbort("savedatafolder isolation could not be proven")

    needle_path = Path(settings.needle_model_path)
    if not needle_path.is_absolute():
        needle_path = (repo_root / needle_path).resolve()

    effective = settings.ai_mode
    configured = configured_ai_mode if configured_ai_mode is not None else effective
    configured_value = _ai_mode_value(configured)
    effective_value = _ai_mode_value(effective)
    mods = inspect_modsconfig_and_bridge(settings, repo_root=repo_root)

    payload: dict[str, Any] = {
        "rimworld_version": None,
        "rimapi_version": None,
        "python_version": sys.version,
        "platform": platform.platform(),
        "cactus_needle_version": _package_version("cactus-needle") or _package_version("cactus"),
        "needle_archive_path": str(needle_path),
        "needle_sha256": _sha256(needle_path),
        "needle_layers": _needle_layers(needle_path),
        "openrouter_configured": bool(
            settings.openai_api_key or os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENAI_API_KEY")
        ),
        "grand_requested_model": settings.grand_strategy_model or "openai/gpt-5.6-sol-pro",
        "commander_requested_model": settings.commander_model or "~deepseek/deepseek-flash-latest",
        "ai_mode": effective_value,
        "configured_ai_mode": configured_value,
        "effective_ai_mode": effective_value,
        "personality": getattr(settings, "personality_preset", None) or "Survivalist",
        "grand_cadence_days": settings.grand_strategy_days if settings.grand_strategy_days is not None else 10,
        "strategist_cadence_days": settings.strategic_epoch_days if settings.strategic_epoch_days is not None else 2,
        "needle_cadence_hours": 6,
        "modsconfig_expected": mods["modsconfig_expected"],
        "modsconfig_actual": mods["modsconfig_actual"],
        "missing_mods": mods["missing_mods"],
        "unexpected_mods": mods["unexpected_mods"],
        "modsconfig_present": mods["modsconfig_present"],
        "modsconfig_contains_bridge": mods["modsconfig_contains_bridge"],
        "bridge_present": mods["bridge_present"],
        "bridge_dll_path": mods["bridge_dll_path"],
        "savedatafolder": str(savedata),
        "savedatafolder_expected": str(expected),
        "session_provenance": SESSION_PROVENANCE if provenance_ok or path_isolated else "UNKNOWN",
        "session_provenance_marker_present": provenance_ok,
        "db_path": str(Path(settings.rimplayer_db).resolve()),
        "dashboard_build_hash": _dashboard_build_hash(repo_root),
        "git": _git_status(repo_root),
        "ai_mode_is_none": effective == AiMode.NONE,
    }
    if payload["ai_mode_is_none"]:
        run.add_failure(
            feature="environment.ai_mode",
            expected="hybrid or cloud-capable production mode",
            actual=str(payload["effective_ai_mode"]),
            classification="CONFIGURATION",
            artifact="00_environment/environment.json",
        )
        payload["result"] = EvidenceLevel.FAIL.value
        payload["isolation_result"] = EvidenceLevel.OFFLINE_PASS.value
    else:
        payload["result"] = EvidenceLevel.OFFLINE_PASS.value
        payload["isolation_result"] = EvidenceLevel.OFFLINE_PASS.value

    run.write_json("00_environment/environment.json", payload)
    (run.phase_dir("00_environment") / "NOT_RUN.json").unlink(missing_ok=True)
    run.upsert_row(
        MatrixRow(
            feature="Environment isolation / provenance",
            implemented=True,
            offline=str(payload["isolation_result"]),
            result=str(payload["isolation_result"]),
            artifact="00_environment/environment.json",
            run_id=run.run_id,
            known_limitation="" if provenance_ok else "session marker file may be created on first launch",
        )
    )
    if payload["ai_mode_is_none"]:
        run.upsert_row(
            MatrixRow(
                feature="Environment AI_MODE",
                implemented=True,
                offline=EvidenceLevel.FAIL.value,
                result=EvidenceLevel.FAIL.value,
                artifact="00_environment/environment.json",
                run_id=run.run_id,
                known_limitation="production qualify requires hybrid (or needle/cloud)",
            )
        )
    else:
        run.upsert_row(
            MatrixRow(
                feature="Environment AI_MODE",
                implemented=True,
                offline=EvidenceLevel.OFFLINE_PASS.value,
                result=EvidenceLevel.OFFLINE_PASS.value,
                artifact="00_environment/environment.json",
                run_id=run.run_id,
            )
        )
    return payload


def run_environment_phase(
    settings: Settings,
    run: QualificationRun,
    *,
    repo_root: Path,
    repair: bool = False,
    configured_ai_mode: AiMode | str | None = None,
) -> dict[str, Any]:
    """Inspect (default) or repair isolated ModsConfig / bridge disk state."""
    repair_payload: dict[str, Any] | None = None
    if repair:
        repair_payload = repair_isolated_environment(settings, repo_root=repo_root)
        run.write_json("00_environment/repair.json", repair_payload)

    mods = inspect_modsconfig_and_bridge(settings, repo_root=repo_root)
    effective = settings.ai_mode
    configured = configured_ai_mode if configured_ai_mode is not None else effective
    payload: dict[str, Any] = {
        **mods,
        "configured_ai_mode": _ai_mode_value(configured),
        "effective_ai_mode": _ai_mode_value(effective),
        "ai_mode": _ai_mode_value(effective),
        "repaired": bool(repair),
        "repair": repair_payload,
        "savedatafolder": str(settings.rimworld_savedata_dir.resolve()),
    }
    ok = bool(payload["bridge_present"]) and payload["missing_mods"] == []
    payload["result"] = EvidenceLevel.OFFLINE_PASS.value if ok else EvidenceLevel.FAIL.value
    if not ok:
        run.add_failure(
            feature="environment.modsconfig_bridge",
            expected="bridge_present=true and missing_mods=[]",
            actual=(
                f"bridge_present={payload['bridge_present']} "
                f"missing_mods={payload['missing_mods']}"
            ),
            classification="CONFIGURATION",
            artifact="00_environment/environment_sync.json",
        )
    run.write_json("00_environment/environment_sync.json", payload)
    (run.phase_dir("00_environment") / "NOT_RUN.json").unlink(missing_ok=True)
    run.upsert_row(
        MatrixRow(
            feature="Isolated ModsConfig / bridge disk",
            implemented=True,
            offline=str(payload["result"]),
            result=str(payload["result"]),
            artifact="00_environment/environment_sync.json",
            run_id=run.run_id,
            known_limitation="" if ok else "run qualify environment --repair",
        )
    )
    run.set_gate("environment", payload["result"])
    return payload
