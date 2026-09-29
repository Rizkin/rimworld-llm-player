"""Launch isolated RimWorld and load a commitments-act micro-run disposable save.

Copied from artifacts/v2_phase2_fix/20260928_231206/scripts/launch_load.py; only change is the run id
label. Stamp-local ledger (RIMPLAYER_DB). Launcher.create_session + Launcher.launch (isolated -savedatafolder, pinned
Prefs), SaveManager.load -> ActionExecutor (load_game allowlist), Observer.wait_until_playable (GET).
Never focuses/restores/moves windows, never sends input, never dismisses dialogs.

Usage: launch_load.py --save NAME --sha SHA --out OUT_JSON
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import socket
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("RIMPLAYER_DB", str(Path(__file__).resolve().parents[1] / "ledger" / "rimplayer.sqlite3"))
Path(os.environ["RIMPLAYER_DB"]).parent.mkdir(parents=True, exist_ok=True)

TOTAL_BUDGET_S = 600.0
MAP_LOAD_TIMEOUT_S = 300.0
POLL_S = 2.0


def _utc() -> str:
    return datetime.now(UTC).isoformat()


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tcp_8765_listening_os() -> bool:
    for family, host in ((socket.AF_INET6, "::1"), (socket.AF_INET, "127.0.0.1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.5)
                if sock.connect_ex((host, 8765)) == 0:
                    return True
        except OSError:
            continue
    return False


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.arbiter import IntentArbiter
    from rimplayer.config import get_settings
    from rimplayer.executor import ActionExecutor
    from rimplayer.launcher import (
        ISOLATED_ACTIVE_MODS,
        USER_LUDEON_CONFIG,
        Launcher,
        _active_mods_from_xml,
        read_prefs_values,
        rimworld_pids,
    )
    from rimplayer.ledger import Ledger
    from rimplayer.models import SessionProvenance
    from rimplayer.observer import Observer
    from rimplayer.saves import SaveManager
    from rimplayer.state import ColonyState
    from rimplayer.stall_incident import find_rimworld_window_meta
    from rimplayer.transport import Transport
    from rimplayer.verification import Verifier
    from rimplayer.world_cache import WorldCache

    out = Path(ns.out).resolve()

    def write(rec: dict[str, Any]) -> None:
        out.write_text(json.dumps(rec, indent=2, default=str) + "\n", encoding="utf-8")

    settings = get_settings()
    savedata = settings.isolated_savedata_dir()
    prefs_path = savedata / "Config" / "Prefs.xml"
    mods_path = savedata / "Config" / "ModsConfig.xml"
    t_begin = time.monotonic()
    rec: dict[str, Any] = {
        "started_utc": _utc(),
        "save_name": ns.save,
        "ledger_db": str(settings.db_path()),
        "focus_calls": 0,
        "mouse_keyboard_input": 0,
        "window_restore_minimize_move": 0,
        "dialog_dismiss": 0,
        "isolated_ne_user_profile": savedata.resolve() != USER_LUDEON_CONFIG.resolve(),
        "ok": False,
    }
    save_path = savedata / "Saves" / f"{ns.save}.rws"
    rec["save_sha256_before_launch"] = _sha256_file(save_path)
    if not rec["isolated_ne_user_profile"]:
        rec["blocker"] = "isolated savedata equals user Ludeon profile"
        write(rec)
        return 2
    if rec["save_sha256_before_launch"] != ns.sha:
        rec["blocker"] = "save sha256 mismatch"
        write(rec)
        return 2
    if rimworld_pids():
        rec["blocker"] = "RimWorld already running; refusing second instance"
        write(rec)
        return 2

    launcher = Launcher(settings)
    try:
        launcher.assert_unattended_executable()
        session = launcher.create_session(SessionProvenance.BOT_DISPOSABLE_TEST)
        mods = _active_mods_from_xml(mods_path.read_text(encoding="utf-8"))
        rec["modsconfig_order_exact"] = tuple(mods) == ISOLATED_ACTIVE_MODS
        if not rec["modsconfig_order_exact"]:
            rec["blocker"] = f"isolated ModsConfig order not exact: {mods}"
            write(rec)
            return 2
        rec["launch_utc"] = _utc()
        launcher.launch(session)
        rec["prefs_policy"] = launcher.last_prefs_policy
    except Exception as exc:  # noqa: BLE001
        rec["blocker"] = f"launch failed: {type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
        write(rec)
        return 2
    pid = session.pid
    rec["popen_pid"] = pid
    phase: dict[str, float | None] = {"pid": None, "port": None, "window": None}
    deadline = t_begin + TOTAL_BUDGET_S
    while time.monotonic() < deadline:
        pids = rimworld_pids()
        if pid in pids and phase["pid"] is None:
            phase["pid"] = round(time.monotonic() - t_begin, 1)
        if phase["port"] is None and tcp_8765_listening_os():
            phase["port"] = round(time.monotonic() - t_begin, 1)
        meta = find_rimworld_window_meta()
        if phase["window"] is None and meta.hwnd is not None and meta.pid == pid:
            phase["window"] = round(time.monotonic() - t_begin, 1)
        if pid not in pids and phase["pid"] is not None:
            rec["blocker"] = "launched RimWorld PID exited during startup wait"
            break
        if all(v is not None for v in phase.values()):
            break
        await asyncio.sleep(POLL_S)
    rec["phase_elapsed_s"] = phase
    if rec.get("blocker") or not all(v is not None for v in phase.values()):
        rec.setdefault("blocker", f"bounded startup wait exhausted: {phase}")
        write(rec)
        return 2

    transport = Transport(settings.rimapi_url)
    ledger = Ledger(settings.db_path(), settings)
    observer = Observer(transport, WorldCache(transport), settings)

    async def observe(*, lifecycle: bool = False) -> ColonyState:
        if observer.paused and not lifecycle:
            return observer.state
        await observer.poll_fast(lifecycle=lifecycle)
        return observer.state

    executor = ActionExecutor(transport, ledger, IntentArbiter(), Verifier(), observe)
    executor.context.run_id = f"v2cact-launch-{ns.save}"
    saves = SaveManager(ledger, settings)
    try:
        api_ok = False
        while time.monotonic() < deadline:
            res = await transport.request("GET", "/api/v1/version", timeout=5.0, max_read_retries=0,
                                          health_probe=True, lifecycle=True, quiet_network=True)
            if res.ok:
                api_ok = True
                rec["rimapi_version"] = res.envelope.data if res.envelope else None
                break
            await asyncio.sleep(POLL_S)
        rec["rimapi_ready"] = api_ok
        rec["rimapi_ready_elapsed_s"] = round(time.monotonic() - t_begin, 1)
        if not api_ok:
            rec["blocker"] = "RIMAPI /version not ready within bounded wait"
            write(rec)
            return 2
        rec["playable_before_load"] = await observer.wait_until_playable(
            timeout=10.0, lifecycle=False, raise_on_timeout=False
        )
        rec["load_begin_utc"] = _utc()
        t_load = time.monotonic()
        load_result = await saves.load(ns.save, executor)
        rec["load_result"] = load_result.value
        rec["load_api_error"] = executor.last_api_error
        remaining = max(1.0, min(MAP_LOAD_TIMEOUT_S, deadline - time.monotonic()))
        playable = await observer.wait_until_playable(timeout=remaining, lifecycle=False, raise_on_timeout=False)
        rec["playable_after_load"] = playable
        rec["load_to_playable_s"] = round(time.monotonic() - t_load, 1)
        state = await observer.poll_fast()
        game = state.raw_fast.get("/api/v1/game/state")
        rec["post_load_state"] = {
            "game_tick": state.game_tick,
            "living_colonists": state.derived.living_colonists,
            "paused": state.paused,
            "program_state": game.get("program_state") if isinstance(game, dict) else None,
            "windows": [w.get("window_type") if isinstance(w, dict) else str(w)[:80] for w in (state.windows or [])][:12],
        }
        if not playable or state.derived.living_colonists <= 0:
            rec["blocker"] = "map not playable / no living colonists after load within bounded wait"
            write(rec)
            return 2
    finally:
        await transport.aclose()
        ledger.close()

    pids_now = rimworld_pids()
    if pids_now == [pid]:
        launcher.create_session(SessionProvenance.BOT_DISPOSABLE_TEST)
        rec["provenance_reasserted_for_pid"] = pid
    else:
        rec["blocker"] = f"PID set changed before provenance re-assert: {pids_now}"
        write(rec)
        return 2
    rec["prefs_values_after_load"] = read_prefs_values(prefs_path, ("automaticPauseMode", "pauseOnLoad", "runInBackground"))
    rec["prefs_sha256_after_load"] = _sha256_file(prefs_path)
    rec["save_sha256_after_load"] = _sha256_file(save_path)
    meta = find_rimworld_window_meta()
    rec["window_final"] = {"hwnd": meta.hwnd, "pid": meta.pid, "is_iconic": meta.is_iconic,
                           "is_foreground": meta.is_foreground, "rect": meta.rect}
    rec["finished_utc"] = _utc()
    rec["elapsed_s"] = round(time.monotonic() - t_begin, 1)
    rec["ok"] = True
    write(rec)
    print(json.dumps({k: rec.get(k) for k in ("ok", "popen_pid", "load_result", "load_to_playable_s",
                                              "post_load_state", "elapsed_s")}, default=str)[:3000], flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--out", required=True)
    raise SystemExit(asyncio.run(main(ap.parse_args())))
