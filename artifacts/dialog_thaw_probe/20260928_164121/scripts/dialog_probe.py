"""Advance a loaded disposable save with allowlisted set_speed until the faction-info dialog shows,
then capture readbacks + screenshot and send ONE close_faction_info_dialog through ActionExecutor.

Bounded: wall budget per save, <=10 set_speed re-issues, <=2 close attempts, <=1 post-close resume.
Stops (no close) if a different force-pause window blocks progress: only the faction-info dialog
is authorized by ADR-V2_1-DIALOGS-THAW-01.
Usage: dialog_probe.py --save NAME --budget-s 900
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import probe_lib as L  # noqa: E402

SOURCE = "dialog_qualification"
POLL_S = 2.0
PLAY_SPEED = 3
MAX_SPEED_REISSUE = 10
MAX_CLOSE_ATTEMPTS = 2
STALL_S = 45.0


def desk_state() -> dict[str, Any]:
    from idle_probe import idle_seconds
    from rimplayer.stall_incident import find_rimworld_window_meta

    meta = find_rimworld_window_meta()
    return {"utc": C.utc(), "monotonic": time.monotonic(), "idle_s": round(idle_seconds(), 3),
            "rw_foreground": meta.is_foreground, "rw_iconic": meta.is_iconic}


def control_validity(rec: dict[str, Any]) -> dict[str, Any]:
    """Desk input could have reached RimWorld during the trial if the window was foreground and the
    system saw user input after the dialog was detected."""
    samples = rec.get("desk_samples") or []
    t_detect = (rec.get("detected") or {}).get("monotonic")
    if t_detect is None or not samples:
        return {"control_valid": None, "reason": "no desk samples"}
    breaches = [s for s in samples if s.get("rw_foreground") and s["monotonic"] - s["idle_s"] >= t_detect - 1.0]
    return {"control_valid": not breaches, "breaches": breaches[:5],
            "reason": "no user input reached a foreground RimWorld window after detection" if not breaches
            else "user input observed while RimWorld was foreground during the trial"}


def screenshot(label: str) -> dict[str, Any]:
    from rimplayer.stall_incident import capture_rimworld_window, find_rimworld_window_meta

    meta = find_rimworld_window_meta()
    rec: dict[str, Any] = {"label": label, "utc": C.utc(), "hwnd": meta.hwnd, "pid": meta.pid,
                           "is_iconic": meta.is_iconic, "is_foreground": meta.is_foreground, "rect": meta.rect,
                           "focus_calls": 0}
    if meta.hwnd is None:
        rec.update(ok=False, unavailable_reason=f"no RimWorld window: {meta.reject_reason}")
        return rec
    if meta.is_iconic:
        rec.update(ok=False, unavailable_reason="window minimized (IsIconic); not restored by policy")
        return rec
    path = C.STAMP / f"{label}.png"
    cap = capture_rimworld_window(path)
    rec.update(ok=cap.ok, path=str(path) if cap.ok else None, method=cap.capture_method, error=cap.error,
               png_sha256=cap.png_sha256, width=cap.png_width, height=cap.png_height)
    return rec


POSTED_RESULTS = {"SUCCESS", "ACCEPTED_PENDING", "PARTIAL_ACCEPTANCE", "FAILED_VERIFIED", "TIMED_OUT",
                  "UNKNOWN_RESULT"}


def classify_close(rec: dict[str, Any]) -> str:
    """VERIFIED_EFFECT only when a close POST actually left the executor and the readback shows the
    window gone. A window that vanishes while the executor skipped the POST (precondition false) is
    not our effect."""
    posted = [a for a in rec.get("close_attempts", []) if a["mutation"]["result"] in POSTED_RESULTS]
    if rec.get("dialog_gone") and posted:
        return "VERIFIED_EFFECT"
    if rec.get("dialog_gone"):
        return "NOT_ATTRIBUTABLE_NO_POST"
    if posted:
        return "NO_EFFECT"
    return "INCONCLUSIVE"


def has_dialog(windows: list[dict[str, Any]] | None) -> bool | None:
    if windows is None:
        return None
    return any(isinstance(w, dict) and w.get("window_type") == L.FACTION_DIALOG for w in windows)


async def main(ns: argparse.Namespace) -> int:
    save = ns.save
    out = C.STAMP / "work" / f"DIALOG_PROBE_{save}.json"
    s = L.Session(f"dialogthaw-{C.STAMP.name}-{save}")
    rec: dict[str, Any] = {"save": save, "started_utc": C.utc(), "budget_s": ns.budget_s, "source": SOURCE,
                           "focus_calls": 0, "mouse_keyboard_input": 0, "speed_issues": [], "close_attempts": [],
                           "other_blocking_windows_seen": [], "desk_samples": [], "status": "RUNNING"}

    def write() -> None:
        C.write_json(out, rec)

    t0 = time.monotonic()
    try:
        L.log("dialog_probe_start", save=save)
        first = await s.snapshot(f"{save}_00_after_load")
        rec["after_load"] = L.summarize(first)
        windows = await s.windows()
        found = has_dialog(windows)
        if not found:
            rec["speed_issues"].append(await s.execute(source=SOURCE, kind="set_speed",
                                                       args={"query": {"speed": PLAY_SPEED}}, key="speed-initial"))
        last_tick: int | None = None
        last_tick_change = time.monotonic()
        polls = 0
        while not found and time.monotonic() - t0 < ns.budget_s:
            await asyncio.sleep(POLL_S)
            polls += 1
            windows = await s.windows()
            game = await s.game()
            tick = game.get("game_tick")
            if isinstance(tick, int) and tick != last_tick:
                last_tick, last_tick_change = tick, time.monotonic()
            found = has_dialog(windows)
            if found:
                rec["detected"] = {"utc": C.utc(), "monotonic": time.monotonic(), "tick": tick,
                                   "is_paused": game.get("is_paused"),
                                   "elapsed_s": round(time.monotonic() - t0, 1), "windows": windows}
                rec["desk_samples"].append(desk_state())
                break
            fp = [w.get("window_type") for w in (windows or []) if isinstance(w, dict) and w.get("force_pause")]
            if polls % 15 == 0:
                L.log("advance_poll", save=save, tick=tick, paused=game.get("is_paused"), force_pause=fp)
            if fp:
                seen = {"utc": C.utc(), "tick": tick, "force_pause_windows": fp, "windows": windows}
                rec["other_blocking_windows_seen"].append(seen)
                if time.monotonic() - last_tick_change > STALL_S:
                    rec["status"] = "BLOCKED_BY_OTHER_DIALOG"
                    rec["blocked_snapshot"] = L.summarize(await s.snapshot(f"{save}_blocked_other_dialog"))
                    rec["blocked_screenshot"] = screenshot(f"{save}_blocked_other_dialog")
                    break
                continue
            if game.get("is_paused") is True or time.monotonic() - last_tick_change > STALL_S:
                if len(rec["speed_issues"]) > MAX_SPEED_REISSUE:
                    rec["status"] = "SPEED_REISSUE_BUDGET_EXHAUSTED"
                    break
                rec["speed_issues"].append(await s.execute(source=SOURCE, kind="set_speed",
                                                           args={"query": {"speed": PLAY_SPEED}},
                                                           key=f"speed-reissue-{len(rec['speed_issues'])}"))
                last_tick_change = time.monotonic()
        rec["advance_elapsed_s"] = round(time.monotonic() - t0, 1)
        rec["last_tick_seen"] = last_tick
        if not found:
            if rec["status"] == "RUNNING":
                rec["status"] = "NOT_REPRODUCED"
            rec["final_snapshot"] = L.summarize(await s.snapshot(f"{save}_final_not_reproduced"))
            write()
            print(json.dumps({k: rec.get(k) for k in ("save", "status", "last_tick_seen", "advance_elapsed_s")}))
            return 0

        before = await s.snapshot(f"{save}_10_before_close")
        rec["before"] = L.summarize(before)
        rec["screenshot_before"] = screenshot(f"{save}_dialog_before_close")
        rec["desk_samples"].append(desk_state())
        for attempt in range(1, MAX_CLOSE_ATTEMPTS + 1):
            m = await s.execute(source=SOURCE, kind="close_faction_info_dialog",
                                args={"body": {"window_types": [L.FACTION_DIALOG], "force_pause_only": True}},
                                key=f"close-{attempt}")
            post_t = m["monotonic_done"]
            snaps: dict[str, Any] = {}
            for offset in (1, 5, 30):
                await asyncio.sleep(max(0.0, post_t + offset - time.monotonic()))
                snap = await s.snapshot(f"{save}_2{attempt}_after_close_{offset}s")
                rec["desk_samples"].append(desk_state())
                summ = L.summarize(snap)
                snaps[f"+{offset}s"] = {"summary": summ, "diff_vs_before": L.diff_summaries(rec["before"], summ)}
            shot = screenshot(f"{save}_after_close_attempt{attempt}")
            gone = L.FACTION_DIALOG not in (snaps["+30s"]["summary"]["windows"] or [L.FACTION_DIALOG])
            rec["close_attempts"].append({"attempt": attempt, "mutation": m, "readbacks": snaps,
                                          "screenshot_after": shot, "dialog_gone_at_30s": gone})
            write()
            if gone:
                break
        final = rec["close_attempts"][-1]["readbacks"]["+30s"]["summary"]
        rec["dialog_gone"] = rec["close_attempts"][-1]["dialog_gone_at_30s"]
        if rec["dialog_gone"] and final.get("is_paused") is True and not final.get("force_pause_windows"):
            rec["post_close_resume"] = await s.execute(source=SOURCE, kind="set_speed",
                                                       args={"query": {"speed": PLAY_SPEED}}, key="resume-after-close")
        g1 = await s.game()
        await asyncio.sleep(10.0)
        g2 = await s.game()
        rec["post_close_tick_check"] = {"t0": g1.get("game_tick"), "t10s": g2.get("game_tick"),
                                        "paused_t10s": g2.get("is_paused"),
                                        "advancing": isinstance(g1.get("game_tick"), int)
                                        and isinstance(g2.get("game_tick"), int)
                                        and g2["game_tick"] > g1["game_tick"]}
        end = await s.snapshot(f"{save}_30_after_resume_check")
        rec["end_summary"] = L.summarize(end)
        rec["end_diff_vs_before"] = L.diff_summaries(rec["before"], rec["end_summary"])
        rec["desk_samples"].append(desk_state())
        rec["route_status"] = classify_close(rec)
        rec["control"] = control_validity(rec)
        rec["status"] = ("OPERATOR_INTERVENTION_OBSERVED" if rec["control"]["control_valid"] is False
                         else rec["route_status"])
    except Exception as exc:  # noqa: BLE001
        import traceback

        rec["status"] = "HARNESS_ERROR"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        rec["mutations_sent_by_this_script"] = s.mutations
        rec["finished_utc"] = C.utc()
        write()
        await s.close()
    print(json.dumps({k: rec.get(k) for k in ("save", "status", "detected", "dialog_gone", "post_close_tick_check")},
                     default=str)[:3000])
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", required=True)
    ap.add_argument("--budget-s", type=float, default=900.0)
    raise SystemExit(asyncio.run(main(ap.parse_args())))
