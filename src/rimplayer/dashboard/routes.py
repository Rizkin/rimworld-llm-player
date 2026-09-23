"""Dashboard HTTP routes. Config PUT writes controller requests only — never RIMAPI."""

from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import ValidationError

from rimplayer.dashboard.config_schema import CadenceConfigBody, PersonalityConfigBody, reject_forbidden_keys
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.dashboard.strategy_config import (
    enqueue_cadence,
    enqueue_personality,
    strategy_panel_state,
)
from rimplayer.ledger import Ledger
from rimplayer.strategy.profiles import all_presets

_RUN_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
router = APIRouter()
_projection: DashboardProjection | None = None
_dist: Path | None = None
_config_dir: Path | None = None
_db_path: Path | None = None
_controller_db_path: Path | None = None
_intelligence_db_path: Path | None = None

# Hard ban: dashboard package must never import mutation writers.
_BANNED_IMPORTS = frozenset(
    {
        "rimplayer." + "executor",
        "rimplayer." + "transport",
        "rimplayer." + "intents",
        "rimplayer." + "loop",
    }
)


def configure(
    db_path: Path,
    dist: Path | None,
    config_dir: Path | None = None,
    *,
    controller_db_path: Path | None = None,
    intelligence_db_path: Path | None = None,
) -> None:
    global _projection, _dist, _config_dir, _db_path, _controller_db_path, _intelligence_db_path
    resolved_controller = controller_db_path if controller_db_path is not None else db_path
    _intelligence_db_path = intelligence_db_path
    _projection = DashboardProjection(
        DashboardRepository(db_path),
        controller_db_path=resolved_controller,
        intelligence_db_path=intelligence_db_path,
    )
    _dist = dist
    _db_path = db_path
    _controller_db_path = resolved_controller
    _config_dir = config_dir if config_dir is not None else db_path.parent / "strategy_profiles"


def projection() -> DashboardProjection:
    if _projection is None:
        raise RuntimeError("dashboard routes are not configured")
    return _projection


def _limit(value: int) -> int:
    return max(1, min(value, 200))


def _run_or_404(run_id: str) -> str:
    if not _RUN_ID.match(run_id):
        raise HTTPException(status_code=404, detail="unknown run")
    if projection().repository.run(run_id) is None:
        raise HTTPException(status_code=404, detail="unknown run")
    return run_id


def _ledger() -> Ledger:
    if _db_path is None:
        raise RuntimeError("dashboard routes are not configured")
    return Ledger(_db_path)


@router.get("/api/dashboard/live")
def live() -> dict[str, object]:
    return projection().build_live().model_dump(mode="json")


@router.get("/api/dashboard/diagnostics")
def diagnostics(run_id: str | None = None) -> dict[str, object]:
    """Read-only SQLite truth vs projection. Never mutates RimWorld."""
    from rimplayer.dashboard.check import run_dashboard_check

    if _db_path is None:
        raise RuntimeError("dashboard routes are not configured")
    _code, report = run_dashboard_check(
        _db_path,
        controller_db_path=_controller_db_path,
        run_id=run_id,
    )
    return report


@router.get("/api/dashboard/runs")
def runs(limit: int = 50) -> list[dict[str, object]]:
    return [item.model_dump(mode="json") for item in projection().list_runs(_limit(limit))]


@router.get("/api/dashboard/runs/{run_id}")
def run_detail(run_id: str) -> dict[str, object]:
    return projection().build(_run_or_404(run_id)).model_dump(mode="json")


@router.get("/api/dashboard/runs/{run_id}/timeline")
def run_timeline(run_id: str) -> list[dict[str, object]]:
    state = projection().build(_run_or_404(run_id))
    return [item.model_dump(mode="json") for item in state.timeline]


@router.get("/api/dashboard/runs/{run_id}/alerts")
def run_alerts(run_id: str) -> list[dict[str, object]]:
    state = projection().build(_run_or_404(run_id))
    return [item.model_dump(mode="json") for item in state.alerts]


@router.get("/api/dashboard/alerts")
def all_alerts(limit: int = 100) -> dict[str, object]:
    """Compact active-alert projection for the live run (read-only)."""
    state = projection().build_live()
    panel = state.alert_panel.model_dump(mode="json")
    panel["alerts"] = [item.model_dump(mode="json") for item in state.alerts[: _limit(limit)]]
    return panel


@router.get("/api/dashboard/alerts/active")
def active_alerts(limit: int = 50) -> list[dict[str, object]]:
    state = projection().build_live()
    active = [item for item in state.alerts if item.active][: _limit(limit)]
    return [item.model_dump(mode="json") for item in active]


@router.get("/api/dashboard/alerts/{alert_instance_id}")
def alert_detail(alert_instance_id: str) -> dict[str, object]:
    if not _RUN_ID.match(alert_instance_id):
        raise HTTPException(status_code=404, detail="unknown alert")
    view = projection().alert_detail(alert_instance_id)
    if view is None:
        raise HTTPException(status_code=404, detail="unknown alert")
    return view.model_dump(mode="json")


@router.get("/api/dashboard/runs/{run_id}/actions")
def run_actions(run_id: str, limit: int = 100, offset: int = 0) -> list[dict[str, object]]:
    checked = _run_or_404(run_id)
    bounded = DashboardProjection(projection().repository, list_limit=_limit(limit))
    state = bounded.build(checked)
    start = max(0, offset)
    return [item.model_dump(mode="json") for item in state.actions[start:]]


@router.get("/api/dashboard/runs/{run_id}/planner")
def run_planner(run_id: str) -> dict[str, object]:
    state = projection().build(_run_or_404(run_id))
    return state.planner.model_dump(mode="json")


@router.get("/api/dashboard/runs/{run_id}/metrics")
def run_metrics(run_id: str) -> dict[str, object]:
    state = projection().build(_run_or_404(run_id))
    return state.metrics.model_dump(mode="json")


@router.get("/api/dashboard/runs/{run_id}/colonists")
def run_colonists(run_id: str) -> list[dict[str, object]]:
    state = projection().build(_run_or_404(run_id))
    return [item.model_dump(mode="json") for item in state.colonists]


@router.get("/api/dashboard/runs/{run_id}/saves")
def run_saves(run_id: str) -> dict[str, object]:
    state = projection().build(_run_or_404(run_id))
    return state.lifecycle.model_dump(mode="json")


@router.get("/api/dashboard/runs/{run_id}/failures")
def run_failures(run_id: str) -> dict[str, object]:
    state = projection().build(_run_or_404(run_id))
    return state.watchdog.model_dump(mode="json")


@router.get("/api/dashboard/runs/{run_id}/dialogs")
def run_dialogs(run_id: str) -> dict[str, object]:
    state = projection().build(_run_or_404(run_id))
    return state.dialogs.model_dump(mode="json")


@router.websocket("/ws/live")
async def live_socket(websocket: WebSocket) -> None:
    await websocket.accept()
    previous: str | None = None
    try:
        while True:
            payload = projection().build_live().model_dump(mode="json")
            encoded = str(payload)
            if encoded != previous:
                kind = "snapshot" if previous is None else "state_update"
                await websocket.send_json({"type": kind, "data": payload})
                previous = encoded
            await asyncio.sleep(1.5)
    except WebSocketDisconnect:
        return


def _config_dir_or_raise() -> Path:
    if _config_dir is None:
        raise RuntimeError("dashboard routes are not configured")
    return _config_dir


@router.get("/api/dashboard/strategy")
def strategy_state(run_id: str | None = None) -> dict[str, object]:
    ledger = _ledger()
    try:
        resolved = run_id
        if resolved is None:
            live_state = projection().build_live()
            resolved = live_state.run.run_id
        if resolved is not None and projection().repository.run(resolved) is None:
            resolved = None
        return strategy_panel_state(ledger, _config_dir_or_raise(), resolved)
    finally:
        ledger.close()


@router.get("/api/dashboard/intelligence")
def intelligence_state(run_id: str | None = None) -> dict[str, object]:
    """Read-only intelligence panel. Never mutates RimWorld or exposes raw RIMAPI."""
    from rimplayer.dashboard.intelligence_panel import build_intelligence_panel

    resolved = run_id
    if resolved is None:
        resolved = projection().build_live().run.run_id
    path = _intelligence_db_path
    if path is None and _db_path is not None:
        path = _db_path.parent / "intelligence.db"
    panel = build_intelligence_panel(path, run_id=resolved)
    return panel.model_dump(mode="json")


@router.get("/api/dashboard/strategy/profiles")
def strategy_profiles() -> list[dict[str, object]]:
    return [item.model_dump(mode="json") for item in all_presets()]


@router.get("/api/dashboard/strategy/epochs")
def strategy_epochs(run_id: str) -> list[dict[str, object]]:
    ledger = _ledger()
    try:
        return ledger.list_epochs(run_id)
    finally:
        ledger.close()


@router.put("/api/dashboard/config/personality")
def put_personality(body: dict[str, object]) -> dict[str, object]:
    """Enqueue a personality change. GameLoop applies — never RimWorld mutation writers."""
    try:
        reject_forbidden_keys(body)
        parsed = PersonalityConfigBody.model_validate(body)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _run_or_404(parsed.run_id)
    ledger = _ledger()
    try:
        return enqueue_personality(ledger, _config_dir_or_raise(), parsed, raw=body)
    finally:
        ledger.close()


@router.put("/api/dashboard/config/cadence")
def put_cadence(body: dict[str, object]) -> dict[str, object]:
    """Enqueue a cadence change. GameLoop applies — never RimWorld mutation writers."""
    try:
        reject_forbidden_keys(body)
        parsed = CadenceConfigBody.model_validate(body)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _run_or_404(parsed.run_id)
    ledger = _ledger()
    try:
        return enqueue_cadence(ledger, parsed, raw=body)
    finally:
        ledger.close()


@router.put("/api/dashboard/config/strategy-profile")
def put_strategy_profile(body: dict[str, object]) -> dict[str, object]:
    """Backward-compatible alias: requires run_id and enqueues a personality request."""
    payload = dict(body)
    if "run_id" not in payload:
        live_state = projection().build_live()
        if live_state.run.run_id:
            payload["run_id"] = live_state.run.run_id
    if "preset" not in payload and "name" in payload:
        payload["preset"] = payload["name"]
    return put_personality(payload)


def assert_dashboard_mutation_isolation(package_root: Path | None = None) -> None:
    """Offline guard: dashboard modules must not import mutation writers."""
    root = package_root or Path(__file__).resolve().parent
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in _BANNED_IMPORTS:
                raise AssertionError(f"{path.name} imports {node.module}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in _BANNED_IMPORTS:
                        raise AssertionError(f"{path.name} imports {alias.name}")


def index_file() -> FileResponse | None:
    if _dist is None:
        return None
    index = _dist / "index.html"
    if not index.exists():
        return None
    return FileResponse(index)
