"""Phase 0 — freeze snapshot into 00_preflight/ and CURRENT_STATE.json."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.diagnostic.run import DiagnosticRun


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    return _sha256_bytes(path.read_bytes())


def _run_git(repo_root: Path, *args: str) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": str(exc), "stdout": "", "stderr": "", "exit_code": -1}
    return {
        "ok": completed.returncode == 0,
        "exit_code": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def _env_hashes(repo_root: Path) -> dict[str, Any]:
    """Hash .env keys and values without recording secrets."""
    path = repo_root / ".env"
    if not path.is_file():
        return {"present": False, "path": str(path), "keys": {}, "file_sha256": None}
    raw = path.read_bytes()
    keys: dict[str, str] = {}
    for line in raw.decode("utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        if not key:
            continue
        keys[key] = _sha256_bytes(value.encode("utf-8"))[:16]
    return {
        "present": True,
        "path": str(path),
        "file_sha256": _sha256_bytes(raw),
        "key_count": len(keys),
        "keys": keys,
        "note": "values are sha256[:16] only; secrets are not stored",
    }


def _modsconfig_snapshot(savedata: Path) -> dict[str, Any]:
    path = savedata / "Config" / "ModsConfig.xml"
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    return {
        "path": str(path),
        "present": path.is_file(),
        "sha256": _sha256_file(path),
        "bytes": path.stat().st_size if path.is_file() else 0,
        "preview_active_mods": _active_mods(text) if text else [],
    }


def _active_mods(text: str) -> list[str]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    mods = root.find("activeMods")
    if mods is None:
        return []
    return [(item.text or "").strip() for item in mods.findall("li") if (item.text or "").strip()]


def _json_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"present": False, "path": str(path)}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"present": True, "path": str(path), "error": str(exc), "sha256": _sha256_file(path)}
    return {
        "present": True,
        "path": str(path),
        "sha256": _sha256_file(path),
        "payload": payload,
    }


def _try_psutil() -> Any | None:
    try:
        import psutil  # type: ignore[import-untyped]

        return psutil
    except ImportError:
        return None


def _process_named(names: tuple[str, ...]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    psutil = _try_psutil()
    if psutil is None:
        return _process_named_fallback(names)
    name_set = {name.lower() for name in names}
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            info = proc.info
        except (psutil.Error, OSError):
            continue
        pname = str(info.get("name") or "").lower()
        if pname not in name_set and not any(n in pname for n in name_set):
            continue
        found.append(
            {
                "pid": info.get("pid"),
                "name": info.get("name"),
                "exe": info.get("exe"),
                "cmdline": info.get("cmdline"),
            }
        )
    return found


def _process_named_fallback(names: tuple[str, ...]) -> list[dict[str, Any]]:
    """Windows tasklist fallback when psutil is unavailable."""
    if not sys.platform.startswith("win"):
        return []
    found: list[dict[str, Any]] = []
    for name in names:
        try:
            completed = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in completed.stdout.splitlines():
            parts = [p.strip().strip('"') for p in line.split(",")]
            if len(parts) >= 2 and parts[0].lower() == name.lower():
                try:
                    pid = int(parts[1])
                except ValueError:
                    continue
                found.append({"pid": pid, "name": parts[0], "exe": None, "cmdline": None})
    return found


def _port_owners(ports: tuple[int, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {str(port): [] for port in ports}
    psutil = _try_psutil()
    if psutil is None:
        return _port_owners_fallback(ports)
    for conn in psutil.net_connections(kind="inet"):
        if conn.laddr is None:
            continue
        port = int(conn.laddr.port)
        if port not in ports:
            continue
        entry = {
            "pid": conn.pid,
            "status": conn.status,
            "laddr": f"{conn.laddr.ip}:{conn.laddr.port}",
        }
        result[str(port)].append(entry)
    return result


def _port_owners_fallback(ports: tuple[int, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {str(port): [] for port in ports}
    if not sys.platform.startswith("win"):
        return result
    try:
        completed = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc), **result}
    for line in completed.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        local = parts[1]
        if ":" not in local:
            continue
        try:
            port = int(local.rsplit(":", 1)[-1])
        except ValueError:
            continue
        if port not in ports:
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            pid = None
        result[str(port)].append({"pid": pid, "status": parts[3], "laddr": local})
    return result


def _db_snapshot(db_path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "path": str(db_path.resolve()) if db_path.exists() else str(db_path),
        "present": db_path.is_file(),
        "bytes": db_path.stat().st_size if db_path.is_file() else 0,
        "latest_run": None,
        "latest_timeline": None,
    }
    if not db_path.is_file():
        return info
    try:
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT run_id, started_at, ai_mode, outcome FROM runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if row is not None:
                info["latest_run"] = dict(row)
            trow = conn.execute(
                "SELECT timeline_id, run_id, created_at FROM timelines ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if trow is not None:
                info["latest_timeline"] = dict(trow)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        info["error"] = str(exc)
    return info


def _dashboard_dist(repo_root: Path) -> dict[str, Any]:
    dist = repo_root / "dashboard" / "dist"
    if not dist.is_dir():
        return {"present": False, "path": str(dist), "bundles": []}
    bundles: list[dict[str, Any]] = []
    newest_mtime = 0.0
    for path in sorted(dist.rglob("*")):
        if not path.is_file():
            continue
        mtime = path.stat().st_mtime
        newest_mtime = max(newest_mtime, mtime)
        bundles.append(
            {
                "name": path.name,
                "relative": str(path.relative_to(dist).as_posix()),
                "bytes": path.stat().st_size,
                "mtime_utc": datetime.fromtimestamp(mtime, UTC).isoformat(),
            }
        )
    return {
        "present": True,
        "path": str(dist),
        "bundles": bundles,
        "bundle_names": [item["name"] for item in bundles],
        "newest_mtime_utc": datetime.fromtimestamp(newest_mtime, UTC).isoformat() if newest_mtime else None,
    }


def _controller_pids() -> list[dict[str, Any]]:
    """Best-effort: python processes whose cmdline mentions rimplayer."""
    found: list[dict[str, Any]] = []
    psutil = _try_psutil()
    if psutil is None:
        return found
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
        except (psutil.Error, OSError):
            continue
        joined = " ".join(str(part) for part in cmdline).lower()
        if "rimplayer" not in joined:
            continue
        if "diagnose" in joined:
            continue
        found.append(
            {
                "pid": proc.info.get("pid"),
                "name": proc.info.get("name"),
                "cmdline": cmdline,
            }
        )
    return found


def run_preflight(run: DiagnosticRun, *, settings: Settings, repo_root: Path) -> dict[str, Any]:
    pre = run.phase_dir("00_preflight")
    (pre / "NOT_RUN.json").unlink(missing_ok=True)

    git_status = _run_git(repo_root, "status", "--short", "--branch")
    git_diff = _run_git(repo_root, "diff")
    git_head = _run_git(repo_root, "rev-parse", "HEAD")
    git_diff_check = _run_git(repo_root, "diff", "--check")

    (pre / "git_status.txt").write_text(git_status.get("stdout") or git_status.get("stderr") or "", encoding="utf-8")
    diff_text = git_diff.get("stdout") or ""
    # Cap huge diffs in the freeze file; full hash still recorded.
    if len(diff_text) > 500_000:
        (pre / "git_diff.txt").write_text(diff_text[:500_000] + "\n\n...truncated...\n", encoding="utf-8")
    else:
        (pre / "git_diff.txt").write_text(diff_text, encoding="utf-8")

    savedata = settings.rimworld_savedata_dir
    if not savedata.is_absolute():
        savedata = (repo_root / savedata).resolve()
    else:
        savedata = savedata.resolve()

    db_path = settings.rimplayer_db
    if not db_path.is_absolute():
        db_path = (repo_root / db_path).resolve()

    lock_path = repo_root / "artifacts" / "runs" / "benchmark_lock.json"
    series_path = repo_root / "artifacts" / "runs" / "series3" / "SERIES.json"

    state: dict[str, Any] = {
        "run_id": run.run_id,
        "run_path": str(run.root.resolve()),
        "frozen_at": datetime.now(UTC).isoformat(),
        "cwd": str(Path.cwd()),
        "repo_root": str(repo_root),
        "git": {
            "head": (git_head.get("stdout") or "").strip() or None,
            "head_ok": bool(git_head.get("ok")),
            "status_exit": git_status.get("exit_code"),
            "diff_sha256": _sha256_bytes(diff_text.encode("utf-8")),
            "diff_check_ok": bool(git_diff_check.get("ok")),
            "diff_check_stderr": git_diff_check.get("stderr") or "",
        },
        "env": _env_hashes(repo_root),
        "modsconfig": _modsconfig_snapshot(savedata),
        "benchmark_lock": _json_file(lock_path),
        "series3": _json_file(series_path),
        "pids": {
            "rimworld": _process_named(("RimWorldWin64.exe", "RimWorld.exe")),
            "dashboard": _process_named(("node.exe", "node")),
            "controller": _controller_pids(),
            "note": "dashboard PIDs are node processes; filter by port 8787 for certainty",
        },
        "ports": _port_owners((8765, 8787)),
        "versions": {
            "rimworld_version_setting": settings.rimworld_version,
            "rimapi_url": settings.rimapi_url,
            "python": sys.version,
            "pid_self": os.getpid(),
        },
        "database": _db_snapshot(db_path),
        "dashboard_dist": _dashboard_dist(repo_root),
        "settings_snapshot": {
            "ai_mode": settings.ai_mode.value if hasattr(settings.ai_mode, "value") else str(settings.ai_mode),
            "rimworld_savedata_dir": str(savedata),
            "rimplayer_db": str(db_path),
            "artifacts_dir": str(settings.artifacts_dir),
        },
    }

    run.write_json("00_preflight/CURRENT_STATE.json", state)
    run.write_json("CURRENT_STATE.json", state)
    (pre / "summary.json").write_text(
        json.dumps({"ok": True, "run_id": run.run_id, "path": str(run.root.resolve())}, indent=2),
        encoding="utf-8",
    )
    run.preflight_done = True
    run.persist_state()
    return state
