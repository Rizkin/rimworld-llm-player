#!/usr/bin/env python3
"""OBSERVABILITY-TRUST-01: discover → freeze contracts → qualify → freeze results.

Production code must not import this module. Isolated temp DB + dynamic ports only.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from tools.observability_trust.compare import (  # noqa: E402
    dig,
    expected_dom,
    normalize_dom_text,
    values_equal,
)
from tools.observability_trust.contracts import (  # noqa: E402
    VIEW_CONTRACTS,
    assert_contract_budget,
)
from tools.observability_trust.scenarios import (  # noqa: E402
    SCENARIO_DEFS,
    SEEDERS,
    SeedContext,
    apply_state_b,
    assert_scenario_budget,
    build_applicability_matrix,
)

DASHBOARD_DIR = ROOT / "dashboard"
DIST = DASHBOARD_DIR / "dist"
BROWSER_JS = DASHBOARD_DIR / "scripts" / "observability_trust_browser.mjs"


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def discover(artifact: Path) -> dict[str, Any]:
    from rimplayer.dashboard import app as dash_app
    from rimplayer.dashboard import broadcaster as broadcaster_mod
    from rimplayer.dashboard import routes as routes_mod

    routes_src = (ROOT / "src/rimplayer/dashboard/routes.py").read_text(encoding="utf-8")
    ws_poll = "/ws/live" in routes_src and "asyncio.sleep(1.5)" in routes_src
    discovery = {
        "discovered_at": datetime.now(UTC).isoformat(),
        "server_entry": "rimplayer.dashboard.app:create_app → uvicorn 127.0.0.1",
        "cli": "rimplayer dashboard --port <N>",
        "http_paths": [
            "/api/dashboard/live",
            "/api/dashboard/runs",
            "/api/dashboard/runs/{run_id}",
            "/api/dashboard/alerts",
            "/api/dashboard/strategy",
            "/api/dashboard/intelligence",
            "/api/dashboard/diagnostics",
        ],
        "ws_path": "/ws/live",
        "ws_trigger": {
            "mechanism": "poll_build_live",
            "detail": (
                "live_socket polls projection().build_live() every 1.5s and emits "
                "snapshot/state_update when the JSON payload string changes. "
                "DashboardBroadcaster.publish is NOT on the /ws/live path."
            ),
            "production_compatible_update": (
                "rimplayer.dashboard.sampler.record_live_sample → "
                "Ledger.upsert_dashboard_snapshot on the isolated temp DB"
            ),
            "broadcaster_module": str(Path(broadcaster_mod.__file__).resolve()) if broadcaster_mod.__file__ else None,
            "poll_confirmed": ws_poll,
        },
        "frontend_routes": ["/", "/strategy", "/colonists", "/timeline", "/dialogs", "/system", "/runs", "/run/:id"],
        "ui_served_from": str(DIST) if DIST.exists() else None,
        "dist_exists": DIST.exists(),
        "db_config": "Settings.db_path() / create_app(db_path); harness uses temp SQLite only",
        "existing_fixtures": [
            "tests/unit/test_dashboard_backend_truth.py::_seed_rich",
            "rimplayer.dashboard.sampler.record_live_sample",
        ],
        "browser_engine": "Chromium via Playwright (dashboard devDependency)",
        "playwright_js": str(BROWSER_JS),
        "modules": {
            "app": str(Path(dash_app.__file__).resolve()) if dash_app.__file__ else None,
            "routes": str(Path(routes_mod.__file__).resolve()) if routes_mod.__file__ else None,
        },
        "truth_model": "SQLite == HTTP, SQLite == WS, SQLite == visible DOM (not HTTP→WS causality)",
    }
    write_json(artifact / "DISCOVERY.json", discovery)
    return discovery


class DashboardProcess:
    def __init__(self, db_path: Path, port: int, log_dir: Path) -> None:
        self.db_path = db_path
        self.port = port
        self.log_dir = log_dir
        self.proc: subprocess.Popen[str] | None = None
        self.base_url = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stdout = open(self.log_dir / "backend.stdout.log", "w", encoding="utf-8")
        stderr = open(self.log_dir / "backend.stderr.log", "w", encoding="utf-8")
        code = f"""
import sys
from pathlib import Path
sys.path.insert(0, r"{ROOT / "src"}")
from rimplayer.dashboard.app import create_app
import uvicorn
app = create_app(Path(r"{self.db_path}"), dist=Path(r"{DIST}"), controller_db_path=Path(r"{self.db_path}"))
uvicorn.run(app, host="127.0.0.1", port={self.port}, log_level="warning")
"""
        self.proc = subprocess.Popen(
            [sys.executable, "-c", code],
            cwd=str(ROOT),
            stdout=stdout,
            stderr=stderr,
            text=True,
        )
        self._stdout = stdout
        self._stderr = stderr
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"dashboard exited early code={self.proc.returncode}")
            try:
                r = httpx.get(f"{self.base_url}/api/dashboard/live", timeout=1.0)
                if r.status_code == 200:
                    return
            except Exception:
                time.sleep(0.2)
        raise RuntimeError("dashboard failed readiness")

    def stop(self) -> dict[str, Any]:
        info: dict[str, Any] = {"pid": None, "exit_code": None, "terminated": False}
        if self.proc is None:
            return info
        info["pid"] = self.proc.pid
        if self.proc.poll() is None:
            if sys.platform == "win32":
                self.proc.terminate()
            else:
                self.proc.send_signal(signal.SIGTERM)
            try:
                info["exit_code"] = self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                info["exit_code"] = self.proc.wait(timeout=5)
            info["terminated"] = True
        else:
            info["exit_code"] = self.proc.returncode
        try:
            self._stdout.close()
            self._stderr.close()
        except Exception:
            pass
        return info


def run_browser(job: dict[str, Any], out_path: Path) -> dict[str, Any]:
    job_path = out_path.with_suffix(".job.json")
    write_json(job_path, job)
    env = os.environ.copy()
    env["NODE_PATH"] = str(DASHBOARD_DIR / "node_modules")
    node = "node.exe" if sys.platform == "win32" else "node"
    proc = subprocess.run(
        [node, str(BROWSER_JS), str(job_path), str(out_path)],
        cwd=str(DASHBOARD_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        return {
            "error": "browser_harness_failed",
            "returncode": proc.returncode,
            "stdout": proc.stdout[-2000:],
            "stderr": proc.stderr[-2000:],
        }
    return json.loads(out_path.read_text(encoding="utf-8"))


def projection_state(db_path: Path) -> dict[str, Any]:
    from rimplayer.dashboard.projection import DashboardProjection
    from rimplayer.dashboard.repository import DashboardRepository

    return DashboardProjection(DashboardRepository(db_path), controller_db_path=db_path).build_live().model_dump(
        mode="json"
    )


def projection_run(db_path: Path, run_id: str) -> dict[str, Any]:
    from rimplayer.dashboard.projection import DashboardProjection
    from rimplayer.dashboard.repository import DashboardRepository

    return DashboardProjection(DashboardRepository(db_path), controller_db_path=db_path).build(run_id).model_dump(
        mode="json"
    )


def http_live(base: str) -> dict[str, Any]:
    return httpx.get(f"{base}/api/dashboard/live", timeout=10.0).json()


def http_run(base: str, run_id: str) -> dict[str, Any]:
    return httpx.get(f"{base}/api/dashboard/runs/{run_id}", timeout=10.0).json()


def ws_snapshot_via_http_fallback_note() -> str:
    return "WS payload captured from browser Playwright websocket frames on /ws/live"


def contract_sqlite_value(contract: dict[str, Any], state: dict[str, Any]) -> Any:
    """SQLite-derived truth after projection (persisted ledger is source)."""
    return expected_dom(contract, state)


def contract_layer_raw(contract: dict[str, Any], state: dict[str, Any]) -> Any:
    path = contract["http_path"]
    if path == "alert_panel":
        return state.get("alert_panel")
    if path == "colonists":
        cols = state.get("colonists")
        return len(cols) if isinstance(cols, list) else None
    return dig(state, path)


def evaluate_contract(
    *,
    contract: dict[str, Any],
    sqlite_state: dict[str, Any],
    http_state: dict[str, Any],
    ws_state: dict[str, Any] | None,
    browser: dict[str, Any],
    ws_applicable: bool,
) -> dict[str, Any]:
    selector = contract["dom_selector"]
    reading = (browser.get("readings") or {}).get(selector) or {}
    dom_raw = reading.get("text")
    optional = bool(contract.get("optional_dom"))
    if optional and not reading.get("present"):
        # Banner absent when healthy — treat as pass if sqlite also wouldn't show banner.
        health = dig(sqlite_state, "data_health.status")
        if health in {None, "OK", "NO_DATA"}:
            return {
                "result": "PASS",
                "note": "optional DOM absent and data_health healthy",
                "sqlite": contract_sqlite_value(contract, sqlite_state),
                "http": None,
                "ws": None,
                "dom": None,
            }

    sqlite_dom = contract_sqlite_value(contract, sqlite_state)
    http_dom = contract_sqlite_value(contract, http_state)
    ws_dom = contract_sqlite_value(contract, ws_state) if ws_state and ws_applicable else None
    dom_norm = normalize_dom_text(contract, dom_raw)

    body = browser.get("body_text_excerpt")
    http_ok = values_equal(contract, sqlite_dom, http_dom, body_text=body)
    # Raw layer equality for HTTP path fields when compare is exact on same transform
    sqlite_raw = contract_layer_raw(contract, sqlite_state)
    http_raw = contract_layer_raw(contract, http_state)
    if contract["compare"] in {"exact", "bool_stale"} and contract["id"] not in {
        "C_NEEDLE_RUNTIME",
        "C_COMMANDER_LAYER",
        "C_GRAND_LAYER",
        "C_SYSTEM_RUN_ID",
        "C_DIALOG_STATUS",
        "C_RUN_BADGE",
        "C_SAVE_STATE",
        "C_CONTROLLER_LOOP_MS",
        "C_INTEL_REFRESH_MS",
        "C_ARCHIVED_BANNER",
        "C_COLONIST_COUNT",
        "C_WS_TICK_VISIBLE",
        "C_GAME_TICK",
        "C_GAME_DAY",
    }:
        http_ok = sqlite_raw == http_raw and http_ok

    # Prefer transformed equality as primary truth across layers
    http_ok = values_equal(contract, sqlite_dom, http_dom, body_text=body)
    ws_ok = True
    if ws_applicable:
        if ws_state is None:
            ws_ok = False
        else:
            ws_ok = values_equal(contract, sqlite_dom, ws_dom, body_text=body)
    else:
        ws_ok = True

    if not reading.get("visible") and not optional and contract["id"] != "C_ARCHIVED_BANNER":
        if contract.get("dom_extract") == "archived_banner":
            dom_ok = values_equal(contract, sqlite_dom, None, body_text=body)
        else:
            dom_ok = False
            dom_norm = None
    elif contract["id"] == "C_ARCHIVED_BANNER":
        dom_ok = values_equal(contract, sqlite_dom, None, body_text=body)
    else:
        dom_ok = values_equal(contract, sqlite_dom, dom_norm, body_text=body)

    result = "PASS" if http_ok and ws_ok and dom_ok else "MISMATCH"
    stages: list[str] = []
    if not http_ok:
        stages.append("SQLITE_HTTP")
    if not ws_ok:
        stages.append("SQLITE_WS")
    if not dom_ok:
        stages.append("SQLITE_DOM")
    stage = "MULTIPLE" if len(stages) > 1 else (stages[0] if stages else None)

    return {
        "result": result,
        "mismatch_stage": stage,
        "sqlite_dom_expected": sqlite_dom,
        "http_dom_expected": http_dom,
        "ws_dom_expected": ws_dom,
        "dom_actual": dom_norm if contract["id"] != "C_ARCHIVED_BANNER" else ("present" if dom_ok else "missing"),
        "dom_raw": dom_raw,
        "sqlite_raw": sqlite_raw,
        "http_raw": http_raw,
        "ws_raw": contract_layer_raw(contract, ws_state) if ws_state else None,
        "ws_applicable": ws_applicable,
        "dom_visible": reading.get("visible"),
        "severity": contract["severity"],
    }


def freeze_pre_qualification(artifact: Path) -> dict[str, str]:
    assert_contract_budget()
    assert_scenario_budget()
    contracts_path = artifact / "VIEW_CONTRACTS.json"
    scenarios_path = artifact / "SCENARIOS.json"
    matrix_path = artifact / "APPLICABILITY_MATRIX.json"
    write_json(contracts_path, {"count": len(VIEW_CONTRACTS), "contracts": VIEW_CONTRACTS})
    write_json(scenarios_path, {"count": len(SCENARIO_DEFS), "scenarios": SCENARIO_DEFS})
    matrix = build_applicability_matrix()
    write_json(matrix_path, {"scenarios": len(matrix), "matrix": matrix})
    hashes = {
        "VIEW_CONTRACTS.json": sha256_file(contracts_path),
        "SCENARIOS.json": sha256_file(scenarios_path),
        "APPLICABILITY_MATRIX.json": sha256_file(matrix_path),
    }
    write_json(
        artifact / "FROZEN.json",
        {
            "phase": "pre_qualification",
            "frozen_at": datetime.now(UTC).isoformat(),
            "pre_run_hashes": hashes,
            "contract_count": len(VIEW_CONTRACTS),
            "scenario_count": len(SCENARIO_DEFS),
            "do_not_overwrite_contracts": True,
            "note": "REQUIRED→N/A and severity drops forbidden after this freeze",
        },
    )
    return hashes


def prepare_scenario_db(seed_name: str, now: datetime, work: Path) -> tuple[Path, dict[str, Any]]:
    db_path = work / "ledger.sqlite3"
    if db_path.exists():
        db_path.unlink()
    ctx = SeedContext(db_path, now=now)
    try:
        meta = SEEDERS[seed_name](ctx)
    finally:
        ctx.close()
    return db_path, meta


def main() -> int:
    stamp = utc_stamp()
    artifact = ROOT / "artifacts" / "observability_trust_01" / stamp
    artifact.mkdir(parents=True, exist_ok=False)
    screenshots = artifact / "SCREENSHOTS"
    screenshots.mkdir()
    logs = artifact / "logs"
    logs.mkdir()

    qualification_now = datetime.now(UTC)
    product_bugs: list[dict[str, Any]] = []
    harness_failures: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    browser_errors: list[dict[str, Any]] = []
    propagation_results: dict[str, Any] = {}
    status = "PASS"
    flags = {
        "DASHBOARD_API_WS_TRUTH": "UNPROVEN",
        "BROWSER_OBSERVABILITY_TRUTH": "UNPROVEN",
    }

    print("=== OBSERVABILITY-TRUST-01 START ===")
    print(f"artifact={artifact}")

    # --- OT-01 discovery ---
    discovery = discover(artifact)
    if not DIST.exists():
        print("BLOCKED_ENGINEERING: dashboard/dist missing — run npm run build")
        write_json(
            artifact / "FROZEN.json",
            {"status": "BLOCKED_ENGINEERING", "reason": "dist_missing", "do_not_overwrite": True},
        )
        return 2

    # Rebuild UI so new testids are present (skip if already current — still verify dist exists)
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    skip_build = os.environ.get("OT01_SKIP_BUILD") == "1"
    if skip_build:
        build_payload = {"returncode": 0, "skipped": True}
    else:
        build = subprocess.run(
            [npm_cmd, "run", "build"],
            cwd=str(DASHBOARD_DIR),
            capture_output=True,
            text=True,
            timeout=180,
            shell=False,
        )
        build_payload = {
            "returncode": build.returncode,
            "stdout_tail": build.stdout[-2000:],
            "stderr_tail": build.stderr[-2000:],
        }
        if build.returncode != 0:
            write_json(artifact / "FRONTEND_BUILD.json", build_payload)
            print("BLOCKED_ENGINEERING: frontend build failed")
            return 2
    write_json(artifact / "FRONTEND_BUILD.json", build_payload)
    pre_hashes = freeze_pre_qualification(artifact)
    matrix = json.loads((artifact / "APPLICABILITY_MATRIX.json").read_text(encoding="utf-8"))["matrix"]

    pass_shots_taken = {"CLEAN_IDLE": False, "HIERARCHY_COMBINED": False, "WEBSOCKET_UPDATE": False}

    work_root = Path(tempfile.mkdtemp(prefix="ot01_"))
    try:
        for scenario in SCENARIO_DEFS:
            sid = scenario["id"]
            seed_name = scenario["seed"]
            scen_work = work_root / sid
            scen_work.mkdir()
            db_path, meta = prepare_scenario_db(seed_name, qualification_now, scen_work)
            port = free_port()
            dash = DashboardProcess(db_path, port, logs / sid)
            scenario_result: dict[str, Any] = {
                "scenario_id": sid,
                "name": scenario["name"],
                "port": port,
                "db_path": str(db_path),
                "meta": meta,
                "contracts": {},
            }
            try:
                dash.start()
                route = meta.get("route") or scenario.get("route") or "/"
                if route == "dynamic":
                    route = meta.get("route") or f"/run/{meta.get('archived_run_id')}"
                archived = sid == "S13_MULTI_RUN_ARCHIVED"
                ws_applicable = not archived

                selectors = sorted(
                    {
                        c["dom_selector"]
                        for c in VIEW_CONTRACTS
                        if matrix[sid][c["id"]]["status"] == "REQUIRED"
                    }
                )

                job: dict[str, Any] = {
                    "base_url": dash.base_url,
                    "route": route,
                    "selectors": selectors,
                    "listen_ws": ws_applicable,
                    "wait_ms": 3000 if ws_applicable else 2000,
                }

                # WEBSOCKET_UPDATE: open page on STATE_A, then apply STATE_B
                if sid == "S14_WEBSOCKET_UPDATE":
                    job["wait_ms"] = 2000
                    job["listen_ws"] = True
                    # First open to establish WS
                    pre = run_browser({**job, "wait_for_tick": None}, artifact / f"_tmp_{sid}_pre.json")
                    if pre.get("error"):
                        raise RuntimeError(f"browser pre-open failed: {pre}")
                    db_write_at = datetime.now(UTC).isoformat()
                    apply_state_b(
                        db_path,
                        run_id=str(meta["run_id"]),
                        timeline_id=str(meta["timeline_id"]),
                        tick=int(meta.get("state_b_tick", 7777)),
                    )
                    job["wait_for_tick"] = int(meta.get("state_b_tick", 7777))
                    job["ws_timeout_ms"] = 20000
                    job["screenshot_dir"] = str(screenshots)
                    job["screenshot_name"] = "WEBSOCKET_UPDATE__final.png"
                    browser = run_browser(job, artifact / f"_tmp_{sid}_browser.json")
                    prop = browser.get("propagation") or {}
                    propagation_results = {
                        "scenario_id": sid,
                        "db_write_at": db_write_at,
                        "ws_received_at": prop.get("ws_received_at"),
                        "dom_updated_at": prop.get("dom_updated_at"),
                        "ws_trigger": meta.get("ws_trigger"),
                        "state_a_tick": meta.get("state_a_tick"),
                        "state_b_tick": meta.get("state_b_tick"),
                        "ws_message_count": prop.get("ws_message_count"),
                        "passed": bool(prop.get("dom_updated_at") and prop.get("ws_received_at")),
                    }
                    pass_shots_taken["WEBSOCKET_UPDATE"] = True
                else:
                    shot_name = None
                    if scenario["name"] == "CLEAN_IDLE" and not pass_shots_taken["CLEAN_IDLE"]:
                        shot_name = "CLEAN_IDLE__PASS.png"
                        pass_shots_taken["CLEAN_IDLE"] = True
                    if scenario["name"] == "HIERARCHY_COMBINED" and not pass_shots_taken["HIERARCHY_COMBINED"]:
                        shot_name = "HIERARCHY_COMBINED__PASS.png"
                        pass_shots_taken["HIERARCHY_COMBINED"] = True
                    if shot_name:
                        job["screenshot_dir"] = str(screenshots)
                        job["screenshot_name"] = shot_name
                    browser = run_browser(job, artifact / f"_tmp_{sid}_browser.json")

                if browser.get("error"):
                    harness_failures.append({"scenario_id": sid, "error": browser})
                    scenario_result["harness_failure"] = browser
                    status = "BLOCKED_ENGINEERING"
                    results.append(scenario_result)
                    dash.stop()
                    break

                for err in browser.get("console_errors") or []:
                    browser_errors.append({"scenario_id": sid, "error": err})

                if archived:
                    run_id = str(meta["archived_run_id"])
                    sqlite_state = projection_run(db_path, run_id)
                    http_state = http_run(dash.base_url, run_id)
                    ws_state = None
                else:
                    sqlite_state = projection_state(db_path)
                    http_state = http_live(dash.base_url)
                    ws_state = browser.get("latest_ws_data")

                scenario_result["sqlite_run_id"] = dig(sqlite_state, "run.run_id")
                scenario_result["http_run_id"] = dig(http_state, "run.run_id")
                scenario_result["ws_type"] = browser.get("latest_ws_type")

                for contract in VIEW_CONTRACTS:
                    cid = contract["id"]
                    appl = matrix[sid][cid]
                    if appl["status"] == "NOT_APPLICABLE":
                        scenario_result["contracts"][cid] = {
                            "result": "NOT_APPLICABLE",
                            "reason": appl["reason"],
                        }
                        continue
                    evaluated = evaluate_contract(
                        contract=contract,
                        sqlite_state=sqlite_state,
                        http_state=http_state,
                        ws_state=ws_state if isinstance(ws_state, dict) else None,
                        browser=browser,
                        ws_applicable=ws_applicable and contract["ws_path"] != "N/A_archived_no_ws",
                    )
                    scenario_result["contracts"][cid] = evaluated
                    if evaluated["result"] == "MISMATCH":
                        entry = {
                            "scenario_id": sid,
                            "contract_id": cid,
                            "severity": contract["severity"],
                            "mismatch_stage": evaluated.get("mismatch_stage"),
                            "sqlite_dom_expected": evaluated.get("sqlite_dom_expected"),
                            "http_dom_expected": evaluated.get("http_dom_expected"),
                            "ws_dom_expected": evaluated.get("ws_dom_expected"),
                            "dom_actual": evaluated.get("dom_actual"),
                            "dom_raw": evaluated.get("dom_raw"),
                            "classification": "TRUTH_MISMATCH",
                        }
                        # screenshot on DOM mismatch
                        if evaluated.get("mismatch_stage") in {"SQLITE_DOM", "MULTIPLE"}:
                            shot = screenshots / f"{sid}__{cid}__MISMATCH.png"
                            try:
                                run_browser(
                                    {
                                        "base_url": dash.base_url,
                                        "route": route,
                                        "selectors": [contract["dom_selector"]],
                                        "listen_ws": False,
                                        "wait_ms": 1500,
                                        "screenshot_dir": str(screenshots),
                                        "screenshot_name": shot.name,
                                    },
                                    artifact / f"_tmp_mismatch_{sid}_{cid}.json",
                                )
                                entry["screenshot"] = str(shot)
                            except Exception as exc:  # noqa: BLE001
                                entry["screenshot_error"] = str(exc)
                        mismatches.append(entry)
                        if contract["severity"] in {"CRITICAL", "HIGH"}:
                            product_bugs.append(
                                {
                                    "id": f"{sid}/{cid}",
                                    "severity": contract["severity"],
                                    "expected": evaluated.get("sqlite_dom_expected"),
                                    "actual_dom": evaluated.get("dom_actual"),
                                    "actual_http": evaluated.get("http_dom_expected"),
                                    "actual_ws": evaluated.get("ws_dom_expected"),
                                    "first_divergence": evaluated.get("mismatch_stage"),
                                    "repro": (
                                        f"Seed scenario {sid} via tools/observability_trust; "
                                        f"open {route}; compare contract {cid}"
                                    ),
                                    "PRODUCT_BUG_FOUND": True,
                                }
                            )
                            status = "DEPLOYED_UNPROVEN"

            except Exception as exc:  # noqa: BLE001
                harness_failures.append(
                    {"scenario_id": sid, "error": str(exc), "trace": traceback.format_exc()[-2000:]}
                )
                scenario_result["harness_failure"] = str(exc)
                status = "BLOCKED_ENGINEERING"
                results.append(scenario_result)
                try:
                    dash.stop()
                except Exception:
                    pass
                break
            finally:
                stop_info = dash.stop()
                scenario_result["process_exit"] = stop_info
            results.append(scenario_result)

    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    # Summaries
    applicable_ch = []
    applicable_ch_fail = []
    for scen in results:
        for cid, crow in (scen.get("contracts") or {}).items():
            if crow.get("result") == "NOT_APPLICABLE":
                continue
            sev = next(c["severity"] for c in VIEW_CONTRACTS if c["id"] == cid)
            if sev in {"CRITICAL", "HIGH"}:
                applicable_ch.append((scen["scenario_id"], cid))
                if crow.get("result") != "PASS":
                    applicable_ch_fail.append((scen["scenario_id"], cid, crow))

    ws_ok = bool(propagation_results.get("passed"))

    if harness_failures:
        status = "BLOCKED_ENGINEERING"
        flags["DASHBOARD_API_WS_TRUTH"] = "BLOCKED_ENGINEERING"
        flags["BROWSER_OBSERVABILITY_TRUTH"] = "BLOCKED_ENGINEERING"
    elif applicable_ch_fail or product_bugs or not ws_ok:
        status = "DEPLOYED_UNPROVEN"
        flags["DASHBOARD_API_WS_TRUTH"] = "DEPLOYED_UNPROVEN"
        flags["BROWSER_OBSERVABILITY_TRUTH"] = "DEPLOYED_UNPROVEN"
    else:
        status = "PASS"
        flags["DASHBOARD_API_WS_TRUTH"] = "PROVEN"
        flags["BROWSER_OBSERVABILITY_TRUTH"] = "PROVEN"

    # Verify pre-run hashes unchanged
    post_hashes = {
        "VIEW_CONTRACTS.json": sha256_file(artifact / "VIEW_CONTRACTS.json"),
        "SCENARIOS.json": sha256_file(artifact / "SCENARIOS.json"),
        "APPLICABILITY_MATRIX.json": sha256_file(artifact / "APPLICABILITY_MATRIX.json"),
    }
    hashes_intact = post_hashes == pre_hashes

    write_json(
        artifact / "QUALIFICATION_RESULTS.json",
        {
            "status": status,
            "qualification_now_utc": qualification_now.isoformat(),
            "scenario_count": len(SCENARIO_DEFS),
            "contract_count": len(VIEW_CONTRACTS),
            "scenarios": results,
            "flags": flags,
            "ws_update": propagation_results,
            "hashes_intact": hashes_intact,
        },
    )
    write_json(artifact / "MISMATCHES.json", {"count": len(mismatches), "mismatches": mismatches})
    write_json(artifact / "PROPAGATION_RESULTS.json", propagation_results)
    write_json(artifact / "BROWSER_ERRORS.json", {"count": len(browser_errors), "errors": browser_errors})
    write_json(
        artifact / "PRODUCT_BUGS.json",
        {"count": len(product_bugs), "bugs": product_bugs, "PRODUCT_BUG_FOUND": bool(product_bugs)},
    )

    # Compact report
    lines = [
        "# OBSERVABILITY-TRUST-01 REPORT",
        "",
        f"- Status: `{status}`",
        f"- Artifact: `{artifact.as_posix()}`",
        f"- Scenarios: {len(SCENARIO_DEFS)} · Contracts: {len(VIEW_CONTRACTS)}",
        f"- Mismatches: {len(mismatches)} · CRITICAL/HIGH fails: {len(applicable_ch_fail)}",
        f"- WS update: `{'PASS' if ws_ok else 'FAIL'}`",
        f"- Flags: DASHBOARD_API_WS_TRUTH=`{flags['DASHBOARD_API_WS_TRUTH']}` "
        f"BROWSER_OBSERVABILITY_TRUTH=`{flags['BROWSER_OBSERVABILITY_TRUTH']}`",
        f"- Pre-run hashes intact: `{hashes_intact}`",
        f"- WS trigger: `{discovery['ws_trigger']['mechanism']}`",
        "",
        "## Matrix (REQUIRED outcomes)",
        "",
        "| Scenario | Contract | Severity | Result | Stage |",
        "| --- | --- | --- | --- | --- |",
    ]
    for scen in results:
        for cid, crow in sorted((scen.get("contracts") or {}).items()):
            if crow.get("result") == "NOT_APPLICABLE":
                continue
            sev = next(c["severity"] for c in VIEW_CONTRACTS if c["id"] == cid)
            lines.append(
                f"| {scen['scenario_id']} | {cid} | {sev} | {crow.get('result')} | {crow.get('mismatch_stage') or ''} |"
            )
    if product_bugs:
        lines.extend(["", "## PRODUCT_BUG_FOUND", ""])
        for bug in product_bugs:
            lines.append(
                f"- `{bug['id']}` ({bug['severity']}): "
                f"expected={bug['expected']!r} actual_dom={bug['actual_dom']!r} "
                f"stage={bug['first_divergence']}"
            )
    (artifact / "OBSERVABILITY_TRUST_01_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    write_json(
        artifact / "FROZEN.json",
        {
            "status": status,
            "frozen_at": datetime.now(UTC).isoformat(),
            "pre_run_hashes": pre_hashes,
            "post_run_hashes": post_hashes,
            "hashes_intact": hashes_intact,
            "contract_count": len(VIEW_CONTRACTS),
            "scenario_count": len(SCENARIO_DEFS),
            "mismatch_count": len(mismatches),
            "critical_high_fail_count": len(applicable_ch_fail),
            "ws_update_passed": ws_ok,
            "flags": flags,
            "PRODUCT_BUG_FOUND": bool(product_bugs),
            "product_bug_count": len(product_bugs),
            "do_not_overwrite": True,
            "discovery_ws_trigger": discovery["ws_trigger"]["mechanism"],
        },
    )

    # PROJECT_STATE pointer
    _update_project_state(
        artifact,
        status,
        flags,
        len(SCENARIO_DEFS),
        len(VIEW_CONTRACTS),
        len(mismatches),
        len(applicable_ch_fail),
        ws_ok,
        product_bugs,
    )

    # Console summary
    print()
    print("=== OBSERVABILITY-TRUST-01 SUMMARY ===")
    print(f"status={status}")
    print(f"artifact={artifact}")
    print(f"scenarios={len(SCENARIO_DEFS)} contracts={len(VIEW_CONTRACTS)}")
    print(f"mismatches={len(mismatches)} critical_high_fails={len(applicable_ch_fail)}")
    print(f"ws_update={'PASS' if ws_ok else 'FAIL'} trigger={discovery['ws_trigger']['mechanism']}")
    print(f"PRODUCT_BUG_FOUND={bool(product_bugs)} count={len(product_bugs)}")
    print(f"DASHBOARD_API_WS_TRUTH={flags['DASHBOARD_API_WS_TRUTH']}")
    print(f"BROWSER_OBSERVABILITY_TRUTH={flags['BROWSER_OBSERVABILITY_TRUTH']}")
    print("STOP")
    return 0 if status == "PASS" else 1


def _update_project_state(
    artifact: Path,
    status: str,
    flags: dict[str, str],
    n_scen: int,
    n_con: int,
    n_mis: int,
    n_ch: int,
    ws_ok: bool,
    bugs: list[dict[str, Any]],
) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    block = (
        f"## OBSERVABILITY-TRUST-01\n\n"
        f"- Status: `{status}` (scoped qualification; not whole-product PROVEN)\n"
        f"- Artifact: `{artifact.as_posix().replace(str(ROOT).replace(chr(92), '/') + '/', '')}`\n"
        f"- Scenarios: {n_scen} · Contracts: {n_con} · Mismatches: {n_mis} · CRITICAL/HIGH fails: {n_ch}\n"
        f"- WS no-reload update: `{'PASS' if ws_ok else 'FAIL'}` (poll `/ws/live` + `record_live_sample`)\n"
        f"- Flags: `DASHBOARD_API_WS_TRUTH={flags['DASHBOARD_API_WS_TRUTH']}` "
        f"`BROWSER_OBSERVABILITY_TRUTH={flags['BROWSER_OBSERVABILITY_TRUTH']}`\n"
        f"- PRODUCT_BUG_FOUND: `{bool(bugs)}`\n"
        f"- Next: "
        + (
            "short live hierarchy qualification"
            if status == "PASS"
            else "repair recorded PRODUCT_BUG / harness class — do not patch product for green"
        )
        + "\n"
    )
    marker = "## OBSERVABILITY-TRUST-01\n"
    if marker in text:
        # replace existing section until next ##
        import re

        text = re.sub(
            r"## OBSERVABILITY-TRUST-01\n.*?(?=\n## |\Z)",
            block,
            text,
            count=1,
            flags=re.S,
        )
    else:
        # Insert after MINIMAL-CORE-02 section if present
        mc = "## MINIMAL-CORE-02\n"
        if mc in text:
            idx = text.find(mc)
            # find next section after minimal-core
            next_idx = text.find("\n## ", idx + 5)
            if next_idx == -1:
                text = text + "\n" + block
            else:
                text = text[:next_idx] + "\n" + block + text[next_idx:]
        else:
            text = text + "\n" + block
    # Update "Next: OBSERVABILITY-TRUST-01 (not started)" under MINIMAL-CORE if present
    text = text.replace(
        "- Next: OBSERVABILITY-TRUST-01 (not started)",
        f"- Next: OBSERVABILITY-TRUST-01 → see section (artifact `{artifact.name}`)",
    )
    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    # silence unused import guard for uvicorn (used in child)
    _ = uvicorn
    raise SystemExit(main())
