"""Dashboard HTTP routes. Config PUT writes controller requests only — never RIMAPI."""

from __future__ import annotations

import ast
import asyncio
import json
import re
from pathlib import Path
from typing import Any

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


def _ledger_council_reader(ledger: Ledger) -> Any | None:
    """Prefer LedgerCouncilStore; else duck-type planned Ledger cycle methods.

    Lane A owns the writer/API surface. Lane B only reads via this contract.
    """
    try:
        from rimplayer.council.store import LedgerCouncilStore

        return LedgerCouncilStore(ledger)
    except ImportError:
        pass

    get_fn: Any = getattr(ledger, "get_council_cycle", None) or getattr(ledger, "get_cycle", None)
    latest_fn: Any = getattr(ledger, "latest_council_cycle", None) or getattr(
        ledger, "latest_cycle", None
    )
    list_fn: Any = getattr(ledger, "list_council_cycles", None) or getattr(
        ledger, "list_cycles", None
    )
    if not callable(get_fn) or not callable(latest_fn):
        return None

    class _LedgerCouncilAlias:
        def get_cycle(self, run_id: str, cycle_id: str) -> Any:
            return get_fn(run_id, cycle_id)

        def latest_cycle(self, run_id: str | None = None) -> Any:
            if run_id is None:
                return None
            return latest_fn(run_id)

        def list_cycles(self, run_id: str | None = None) -> list[Any]:
            if run_id is None or not callable(list_fn):
                return []
            return list(list_fn(run_id))

    return _LedgerCouncilAlias()


def _read_cycle_from_source(
    source: Any,
    *,
    run_id: str | None,
    cycle_id: str | None,
) -> Any | None:
    """Load one cycle from a store/ledger reader. Exact (run_id, cycle_id) never substitutes."""
    if source is None:
        return None
    if run_id is not None and cycle_id is not None:
        getter = getattr(source, "get_cycle", None)
        if callable(getter):
            return getter(run_id, cycle_id)
        return None
    if run_id is not None:
        latest = getattr(source, "latest_cycle", None)
        if callable(latest):
            return latest(run_id)
        return None
    # No run_id: only process-local stores can answer latest(None); ledger requires a run.
    latest = getattr(source, "latest_cycle", None)
    if callable(latest):
        return latest(None)
    return None


def _default_run_id(live: dict[str, object]) -> str | None:
    """Resolve a run for default latest-cycle reads without inventing identity."""
    live_run = live.get("run_id")
    if isinstance(live_run, str) and live_run.strip():
        return live_run
    try:
        projected = projection().build_live().run.run_id
    except Exception:
        return None
    if isinstance(projected, str) and projected.strip():
        return projected
    return None


def _attach_openrouter_detail(block: dict[str, object], *, cycle: Any | None = None) -> dict[str, object]:
    """Attach sanitized OpenRouter Feed fields from existing cycle call_record / raw_response."""
    from rimplayer.dashboard.projection import _openrouter_call_view

    if not isinstance(block, dict):
        return block
    enriched = dict(block)
    if cycle is not None:
        call_json = getattr(cycle, "call_record_json", None)
        if isinstance(call_json, str) and call_json.strip() and "call_record" not in enriched:
            try:
                parsed = json.loads(call_json)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                enriched["call_record"] = parsed
        raw_response = getattr(cycle, "raw_response", None)
    else:
        raw_response = enriched.get("raw_response")
    view = _openrouter_call_view(
        enriched,
        raw_response=raw_response if isinstance(raw_response, str) else None,
    )
    if view.present:
        enriched["openrouter"] = view.model_dump(mode="json")
    return enriched


@router.get("/api/dashboard/council")
def council_status(run_id: str | None = None, cycle_id: str | None = None) -> dict[str, object]:
    """Read-only Guardian Council status from the shared ledger when available.

    Prefer durable ledger cycles over process-local MemoryCouncilStore / module-global
    status for historical reconstruction. Explicit ``run_id`` + ``cycle_id`` returns that
    row or a clear not-found body — never another run. ``CURRENT`` only when this
    process's live status matches; otherwise ``HISTORICAL`` or ``LAST KNOWN``.
    """
    from rimplayer.council.dashboard_view import (
        council_block_from_cycle,
        council_not_found_block,
        enrich_council_dashboard_block,
        live_council_is_controlling,
        resolve_council_view_label,
    )
    from rimplayer.council.status import council_store, read_council_status

    live = enrich_council_dashboard_block(read_council_status())
    enabled_setting = bool(live.get("enabled_setting"))
    explicit = run_id is not None or cycle_id is not None
    # Explicit cycle_id without run_id: bind to live run only when live has one;
    # never invent a run or fall through across runs.
    target_run = run_id
    if target_run is None and cycle_id is not None:
        live_run = live.get("run_id")
        target_run = str(live_run) if isinstance(live_run, str) and live_run else None
    elif target_run is None and cycle_id is None:
        # Default view: resolve run from live status or projection, then latest cycle.
        target_run = _default_run_id(live)

    record: Any | None = None
    source_kind = "none"
    ledger = _ledger()
    try:
        reader = _ledger_council_reader(ledger)
        if reader is not None:
            if cycle_id is not None and target_run is None:
                # Cannot resolve an explicit cycle without a run — clear not-found.
                return council_not_found_block(
                    run_id=None, cycle_id=cycle_id, enabled_setting=enabled_setting
                )
            record = _read_cycle_from_source(
                reader, run_id=target_run, cycle_id=cycle_id
            )
            if record is not None:
                source_kind = "ledger"
    finally:
        ledger.close()

    if record is None:
        memory = council_store()
        if memory is not None:
            if cycle_id is not None and target_run is None and explicit:
                return council_not_found_block(
                    run_id=None, cycle_id=cycle_id, enabled_setting=enabled_setting
                )
            record = _read_cycle_from_source(
                memory, run_id=target_run, cycle_id=cycle_id
            )
            if record is None and not explicit:
                # Default: process-local store may still answer latest(None).
                record = _read_cycle_from_source(
                    memory, run_id=None, cycle_id=None
                )
            if record is not None:
                source_kind = "memory"

    if record is None and explicit:
        # Exact request missed ledger and process-local store — never substitute another run.
        return council_not_found_block(
            run_id=target_run if target_run is not None else run_id,
            cycle_id=cycle_id,
            enabled_setting=enabled_setting,
        )

    if record is not None:
        rec_run = str(getattr(record, "run_id", target_run) or "")
        rec_cycle = str(getattr(record, "cycle_id", cycle_id) or "")
        # Belt-and-suspenders: never return a row for a different requested run.
        if run_id is not None and rec_run and rec_run != run_id:
            return council_not_found_block(
                run_id=run_id,
                cycle_id=cycle_id,
                enabled_setting=enabled_setting,
            )
        if cycle_id is not None and rec_cycle and rec_cycle != cycle_id:
            return council_not_found_block(
                run_id=target_run,
                cycle_id=cycle_id,
                enabled_setting=enabled_setting,
            )
        view_label = resolve_council_view_label(
            record_run_id=rec_run,
            record_cycle_id=rec_cycle,
            live=live,
            explicit_request=explicit,
        )
        block = council_block_from_cycle(
            run_id=rec_run or target_run,
            cycle=record,
            enabled_setting=enabled_setting,
            status_label=str(live.get("status_label") or "STORED"),
            view_label=view_label,
        )
        block["source"] = source_kind
        return _attach_openrouter_detail(block, cycle=record)

    # No durable/memory cycle: live status only when it matches the request filter.
    if live.get("directive_id") or live.get("snapshot_id") or live.get("enabled_setting"):
        live_run = live.get("run_id")
        live_cycle = live.get("cycle_id")
        if run_id is not None and live_run not in {None, run_id}:
            return council_not_found_block(
                run_id=run_id, cycle_id=cycle_id, enabled_setting=enabled_setting
            )
        if cycle_id is not None and live_cycle not in {None, cycle_id}:
            return council_not_found_block(
                run_id=target_run, cycle_id=cycle_id, enabled_setting=enabled_setting
            )
        if not explicit:
            live["view_label"] = (
                "CURRENT" if live_council_is_controlling(live) else "LAST KNOWN"
            )
            live["source"] = "live"
            return _attach_openrouter_detail(enrich_council_dashboard_block(live))
        live["view_label"] = (
            "CURRENT" if live_council_is_controlling(live) else "HISTORICAL"
        )
        live["source"] = "live"
        return _attach_openrouter_detail(enrich_council_dashboard_block(live))

    # Last resort: dashboard snapshot projection (may lack full cycle story).
    if explicit and run_id is not None:
        state = projection().build(run_id)
        panel = state.council.model_dump(mode="json")
        raw = panel.get("raw") if isinstance(panel.get("raw"), dict) else panel
        if not state.council.present:
            return council_not_found_block(
                run_id=run_id, cycle_id=cycle_id, enabled_setting=enabled_setting
            )
        if isinstance(raw, dict):
            raw = {
                **raw,
                "run_id": run_id,
                "view_label": "HISTORICAL",
                "source": "snapshot",
                "openrouter": panel.get("openrouter") or {},
            }
            if cycle_id is not None and raw.get("cycle_id") not in {None, cycle_id}:
                return council_not_found_block(
                    run_id=run_id, cycle_id=cycle_id, enabled_setting=enabled_setting
                )
            return _attach_openrouter_detail(enrich_council_dashboard_block(raw))
        return _attach_openrouter_detail(enrich_council_dashboard_block(panel))

    state = projection().build_live()
    panel = state.council.model_dump(mode="json")
    raw = panel.get("raw") if isinstance(panel.get("raw"), dict) else panel
    if isinstance(raw, dict):
        raw = {
            **raw,
            "view_label": "LAST KNOWN",
            "source": "snapshot",
            "openrouter": panel.get("openrouter") or {},
        }
    return _attach_openrouter_detail(
        enrich_council_dashboard_block(raw if isinstance(raw, dict) else panel)
    )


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
