"""P50-04 live HTTP/WS truth probe (no browser MCP available)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

BASE = "http://127.0.0.1:8787"
OUT = Path("artifacts/pre50/dashboard")
OUT.mkdir(parents=True, exist_ok=True)


def get(path: str) -> tuple[int, Any]:
    req = urllib.request.Request(BASE + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        body = r.read().decode("utf-8", errors="replace")
        if body and body.lstrip().startswith(("{", "[")):
            return r.status, json.loads(body)
        return r.status, body


def main() -> None:
    report: dict[str, Any] = {
        "base": BASE,
        "browser_mcp": False,
        "method": "HTTP_WS_dashboard_check",
        "checks": {},
        "manual_ui_checklist": [],
    }

    st, live = get("/api/dashboard/live")
    run = live.get("run") or {}
    game = live.get("game") or {}
    ctrl = live.get("controller") or {}
    run_id = run.get("run_id")
    timeline_id = run.get("timeline_id")
    tick1 = game.get("game_tick")
    report["checks"]["live_http"] = {
        "status": st,
        "run_id": run_id,
        "timeline_id": timeline_id,
        "badge": run.get("badge"),
        "game_tick": tick1,
        "population": game.get("population"),
        "food_days": game.get("food_days"),
        "connectivity": ctrl.get("connectivity_state"),
        "needle_runtime": ctrl.get("needle_runtime"),
        "commander_status": ctrl.get("commander_status"),
        "grand_strategy_phase": ctrl.get("grand_strategy_phase"),
        "actions": len(live.get("actions") or []),
        "alerts": len(
            (live.get("alert_panel") or {}).get("active") or live.get("alerts") or []
        ),
        "last_verified_save": ctrl.get("last_verified_save"),
        "failures": (live.get("watchdog") or {}).get("failure_count"),
    }

    time.sleep(8)
    _st2, live2 = get("/api/dashboard/live")
    tick2 = (live2.get("game") or {}).get("game_tick")
    report["checks"]["tick_updates"] = {
        "tick1": tick1,
        "tick2": tick2,
        "advanced": tick2 is not None and tick1 is not None and tick2 > tick1,
    }

    st, diag = get("/api/dashboard/diagnostics")
    truth = (diag.get("truth") if isinstance(diag, dict) else {}) or {}
    mismatches = truth.get("mismatches") or []
    db_match = truth.get("db_paths_match")
    health_obj = truth.get("data_health") if isinstance(truth.get("data_health"), dict) else {}
    health = health_obj.get("status") if isinstance(health_obj, dict) else None
    has_db_mismatch = (
        (not db_match)
        or any("DASHBOARD_DB_MISMATCH" in str(m) for m in mismatches)
        or health == "DASHBOARD_DB_MISMATCH"
    )
    report["checks"]["diagnostics"] = {
        "status": st,
        "ok": diag.get("ok") if isinstance(diag, dict) else None,
        "db_paths_match": db_match,
        "db_path": truth.get("db_path"),
        "controller_db_path": truth.get("controller_db_path"),
        "mismatches": mismatches,
        "DASHBOARD_DB_MISMATCH": has_db_mismatch,
        "data_health": health,
        "heartbeat_age_seconds": truth.get("heartbeat_age_seconds"),
        "snapshot_age_seconds": truth.get("snapshot_age_seconds"),
    }

    st, intel = get("/api/dashboard/intelligence")
    report["checks"]["intelligence"] = {
        "status": st,
        "keys": list(intel.keys())[:20] if isinstance(intel, dict) else type(intel).__name__,
        "ok": isinstance(intel, dict) and st == 200,
    }

    for path, key in [
        ("/api/dashboard/strategy", "strategy"),
        (f"/api/dashboard/runs/{run_id}/planner", "planner"),
        (f"/api/dashboard/runs/{run_id}/failures", "failures"),
        (f"/api/dashboard/runs/{run_id}/saves", "saves"),
        (f"/api/dashboard/runs/{run_id}/actions", "actions"),
        (f"/api/dashboard/runs/{run_id}/alerts", "alerts"),
        (f"/api/dashboard/runs/{run_id}/colonists", "colonists"),
        (f"/api/dashboard/runs/{run_id}/dialogs", "dialogs"),
    ]:
        try:
            st, body = get(path)
            summary: dict[str, Any] = {"status": st}
            if isinstance(body, dict):
                summary["keys"] = list(body.keys())[:12]
                for field in ("actions", "alerts", "failures", "saves", "colonists"):
                    if field in body and isinstance(body[field], list):
                        summary["count"] = len(body[field])
            elif isinstance(body, list):
                summary["count"] = len(body)
            report["checks"][key] = summary
        except Exception as exc:  # noqa: BLE001
            report["checks"][key] = {"error": str(exc)[:200]}

    live_src = live2 if live2 else live
    report["checks"]["grand"] = {
        "doctrine_present": (live_src.get("doctrine") or {}).get("present"),
        "grand_strategy_phase": (live_src.get("controller") or {}).get("grand_strategy_phase"),
        "title": (live_src.get("doctrine") or {}).get("title"),
    }
    report["checks"]["commander"] = {
        "epoch_present": (live_src.get("epoch") or {}).get("present"),
        "commander_status": (live_src.get("controller") or {}).get("commander_status"),
        "epoch_phase": (live_src.get("controller") or {}).get("epoch_phase"),
    }
    report["checks"]["needle"] = {
        "needle_runtime": (live_src.get("controller") or {}).get("needle_runtime"),
        "planner_route": (live_src.get("controller") or {}).get("planner_route"),
        "needle_layers": (live_src.get("controller") or {}).get("needle_layers"),
    }

    st, runs = get("/api/dashboard/runs")
    report["checks"]["runs_list"] = {
        "status": st,
        "count": len(runs) if isinstance(runs, list) else None,
        "ids": [r.get("run_id") for r in (runs if isinstance(runs, list) else [])][:5],
        "badges": [r.get("badge") for r in (runs if isinstance(runs, list) else [])][:5],
    }
    hist_id = None
    if isinstance(runs, list):
        for r in runs:
            if r.get("run_id") and r.get("run_id") != run_id:
                hist_id = r.get("run_id")
                break
        if hist_id is None and runs:
            hist_id = runs[-1].get("run_id")

    cross: dict[str, Any] = {
        "historical_fetch_ok": False,
        "historical_run_id": hist_id,
        "live_unchanged": False,
        "no_cross_contamination": False,
    }
    if hist_id:
        st_h, hist = get(f"/api/dashboard/runs/{hist_id}")
        hist_run = (hist.get("run") if isinstance(hist, dict) else {}) or {}
        _st_l, live_after = get("/api/dashboard/live")
        live_run = live_after.get("run") or {}
        cross.update(
            {
                "historical_fetch_ok": st_h == 200 and hist_run.get("run_id") == hist_id,
                "historical_returned_run_id": hist_run.get("run_id"),
                "live_after_run_id": live_run.get("run_id"),
                "live_unchanged": live_run.get("run_id") == run_id,
                "no_cross_contamination": (
                    st_h == 200
                    and hist_run.get("run_id") == hist_id
                    and live_run.get("run_id") == run_id
                ),
            }
        )
    report["checks"]["runs_navigation"] = cross

    ui: dict[str, Any] = {}
    for path in ["/", "/runs", "/strategy", "/colonists", f"/run/{run_id}"]:
        try:
            req = urllib.request.Request(BASE + path)
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read(500).decode("utf-8", errors="replace")
                ui[path] = {"status": r.status, "html_snippet_ok": "<" in body}
        except Exception as exc:  # noqa: BLE001
            ui[path] = {"error": str(exc)[:160]}
    report["checks"]["ui_routes"] = ui

    ws_info: dict[str, Any] = {"ok": False}
    try:
        from websocket import create_connection

        ws = create_connection("ws://127.0.0.1:8787/ws/live", timeout=15)
        ws.settimeout(20)
        msg = ws.recv()
        data = json.loads(msg)
        payload = data.get("data") if isinstance(data, dict) else None
        g = (payload or {}).get("game") if isinstance(payload, dict) else {}
        rr = (payload or {}).get("run") if isinstance(payload, dict) else {}
        ws_info = {
            "ok": True,
            "type": data.get("type") if isinstance(data, dict) else None,
            "run_id": (rr or {}).get("run_id"),
            "game_tick": (g or {}).get("game_tick"),
            "population": (g or {}).get("population"),
            "food_days": (g or {}).get("food_days"),
            "matches_live_run": (rr or {}).get("run_id") == run_id,
        }
        try:
            msg2 = ws.recv()
            data2 = json.loads(msg2)
            payload2 = data2.get("data") if isinstance(data2, dict) else None
            g2 = (payload2 or {}).get("game") if isinstance(payload2, dict) else {}
            ws_info["second_tick"] = (g2 or {}).get("game_tick")
            ws_info["ws_tick_advanced"] = (
                ws_info.get("game_tick") is not None
                and g2.get("game_tick") is not None
                and g2.get("game_tick") != ws_info.get("game_tick")
            )
        except Exception as exc:  # noqa: BLE001
            ws_info["second_msg"] = f"none:{type(exc).__name__}"
        ws.close()
    except Exception as exc:  # noqa: BLE001
        # Fallback: asyncio websockets via stdlib only — mark missing dep.
        ws_info = {"ok": False, "error": f"{type(exc).__name__}:{exc}"[:240]}
        try:
            import asyncio

            import websockets

            async def _ws() -> dict[str, Any]:
                async with websockets.connect("ws://127.0.0.1:8787/ws/live", open_timeout=15) as sock:
                    raw = await asyncio.wait_for(sock.recv(), timeout=20)
                    data = json.loads(raw)
                    payload = data.get("data") if isinstance(data, dict) else None
                    g = (payload or {}).get("game") if isinstance(payload, dict) else {}
                    rr = (payload or {}).get("run") if isinstance(payload, dict) else {}
                    return {
                        "ok": True,
                        "type": data.get("type") if isinstance(data, dict) else None,
                        "run_id": (rr or {}).get("run_id"),
                        "game_tick": (g or {}).get("game_tick"),
                        "population": (g or {}).get("population"),
                        "food_days": (g or {}).get("food_days"),
                        "matches_live_run": (rr or {}).get("run_id") == run_id,
                        "via": "websockets",
                    }

            ws_info = asyncio.run(_ws())
        except Exception as exc2:  # noqa: BLE001
            ws_info["fallback_error"] = f"{type(exc2).__name__}:{exc2}"[:240]

    report["checks"]["websocket"] = ws_info
    report["manual_ui_checklist"] = [
        "Open http://127.0.0.1:8787 — confirm LIVE badge, run id, tick, population, food",
        "Confirm Actions / Alerts panels populate",
        "Confirm Grand / Commander / Needle status cards",
        "Confirm Intelligence panel",
        "Confirm Failures + Saves sections",
        "Navigate /runs → open historical run → return to live (no cross-contamination)",
    ]

    out_path = OUT / "LIVE_BROWSER_PROBE.json"
    out_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(
        json.dumps(
            {
                "run_id": run_id,
                "tick_advanced": report["checks"]["tick_updates"]["advanced"],
                "db_mismatch": has_db_mismatch,
                "ws_ok": ws_info.get("ok"),
                "cross": cross.get("no_cross_contamination"),
                "needle": report["checks"]["needle"],
                "path": str(out_path),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as exc:
        raise SystemExit(f"probe failed: {exc}") from exc
