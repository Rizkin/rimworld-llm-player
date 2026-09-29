"""Pre-night live checks (2026-09-29), each run <= 10 min wall after the lock.

Modes
  zone_meal  RUN 1 (+1b): disposable v21_base_worktable, FOOD_THAW_02_ENABLED + NEEDLE_MEAL_BILL_ENABLED, real
             16L Needle, controller = zone_meal_controller.py (cli.main run --local-ai; see its docstring for
             the test seams). Evidence: FOOD-THAW-02 §14 check-zone gate + HIERARCHY-THAW-05 §9.2 meal trigger.
  fire       RUN 2: disposable v21_base_manualprio, FIRE_THAW_ENABLED, controller = python -m rimplayer run
             --no-ai. TEST SETUP ONLY, after the controller's Day-0 work policy was delivered: one allowlisted
             set_work_priority (Firefighter=3, one capable colonist) through a harness ActionExecutor with its own
             ledger, then the test-only RimPlayerBridge ignition on a bush cell (as fire_thaw L2 attempt 4).
             Neither is a controller mutation; neither is visible to any model.

Reuses scripts/night_run (launch_load, tps_probe, stop_rw, common, harvest) and the fire_thaw harness
(artifacts/fire_thaw/20260929_145322/scripts/fire_live.py). Isolated BOT_DISPOSABLE_TEST only; base saves are
copied, never written; only the RimWorld this run launched is ever force-stopped; the lock is removed only
after the game has stopped. Hard stop: the run refuses to start if it cannot finish by DEADLINE_LOCAL.

Usage: pnc_live.py --mode zone_meal|fire --out DIR
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
NIGHT = REPO / "scripts" / "night_run"
sys.path.insert(0, str(NIGHT))
sys.path.insert(0, str(REPO / "src"))
import common as C  # noqa: E402
import harvest as H  # noqa: E402

PY = sys.executable
LOCK = REPO / "runtime" / "LIVE_RUN.lock"
LOCK_POLL_S = 60.0
LOCK_WAIT_S = 10 * 60.0
WALL_CAP_S = 600.0
STOP_RESERVE_S = 150.0
LAUNCH_TIMEOUT_S = 300.0
TPS_WINDOW_S = 30.0
CONTROLLER_GRACE_S = 45.0
DEADLINE_LOCAL = dt.time(20, 45)
FIRE_ROUTE = "/api/extensions/rimplayer-test/fire"
FIRES_ROUTE = "/api/extensions/rimplayer-test/fires"
HEALTH_ROUTE = "/api/extensions/rimplayer-test/health"
PLANTS_ROUTE = "/api/v1/map/plants"
MODES: dict[str, dict[str, Any]] = {
    "zone_meal": {
        "base": "v21_base_worktable",
        "prefix": "nightpncZ_",
        "flags": {"FOOD_THAW_02_ENABLED": "true", "NEEDLE_MEAL_BILL_ENABLED": "true", "AI_MODE": "needle",
                  "NEEDLE_ENABLED": "true", "CLOUD_ENABLED": "false", "COUNCIL_ENABLED": "false",
                  "COMMITMENTS_ENABLED": "false", "COMMITMENT_ACTIONS_ENABLED": "false",
                  "NEEDLE_COMMITMENT_SCHEMA_ENABLED": "false", "MONITORING_ENABLED": "false",
                  "FIRE_THAW_ENABLED": "false"},
        "cmd": [PY, "-u", str(HERE / "zone_meal_controller.py")],
    },
    "fire": {
        "base": "v21_base_manualprio",
        "prefix": "nightpncF_",
        "flags": {"FIRE_THAW_ENABLED": "true", "MONITORING_ENABLED": "true", "COUNCIL_ENABLED": "false",
                  "COMMITMENTS_ENABLED": "false", "COMMITMENT_ACTIONS_ENABLED": "false",
                  "NEEDLE_COMMITMENT_SCHEMA_ENABLED": "false", "FOOD_THAW_02_ENABLED": "false",
                  "NEEDLE_MEAL_BILL_ENABLED": "false"},
        "cmd": [PY, "-u", "-m", "rimplayer", "run", "--no-ai", "--max-days", "50"],
    },
}
MODES["zone_notclear"] = {**MODES["zone_meal"], "prefix": "nightpncN_",
                          "flags": {**MODES["zone_meal"]["flags"], "PNC_SEED_SYNC": "1"}}
SEED_SIZE = 3
ENV_STRIP = ("RIMPLAYER_DB", "INTELLIGENCE_DB_PATH", "RIMPLAYER_SAVE_PREFIX", "NEEDLE_TOOL_INDEX_PATH",
             *{k for m in MODES.values() for k in m["flags"]})
FIRE_SIZE = 1.0
PLANT_MIN_R, PLANT_MAX_R = 2, 12
LOWER_TO = 3
DAY0_WAIT_S = 90.0
# > strategic_min_wall_interval_seconds (20 s): the controller's colonist readback must refresh after the lower.
HOLD_S = 30.0


def log(msg: str) -> None:
    C.log(msg)


def deadline_ok(needed_s: float) -> tuple[bool, str]:
    now = dt.datetime.now()
    limit = dt.datetime.combine(now.date(), DEADLINE_LOCAL)
    return now + dt.timedelta(seconds=needed_s) <= limit, now.strftime("%H:%M:%S")


def acquire_lock(task: str) -> dict[str, Any]:
    t0 = time.monotonic()
    polls: list[dict[str, Any]] = []
    while True:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = LOCK.read_text(encoding="utf-8", errors="replace")[:300] if LOCK.exists() else ""
            polls.append({"utc": C.utc(), "holder": holder})
            if time.monotonic() - t0 >= LOCK_WAIT_S:
                return {"acquired": False, "polls": polls, "waited_s": round(time.monotonic() - t0, 1)}
            log(f"LIVE_RUN.lock busy; poll {len(polls)} holder={holder!r}")
            time.sleep(LOCK_POLL_S)
            continue
        body = json.dumps({"task": task, "pid": os.getpid(), "start_utc": C.utc(),
                           "start_local": dt.datetime.now().isoformat(timespec="seconds")})
        os.write(fd, body.encode())
        os.close(fd)
        return {"acquired": True, "polls": polls, "waited_s": round(time.monotonic() - t0, 1), "body": body}


def release_lock() -> bool:
    try:
        data = json.loads(LOCK.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if data.get("pid") != os.getpid():
        return False
    LOCK.unlink(missing_ok=True)
    return True


def sub(args: list[str], env: dict[str, str], timeout: float, log_path: Path) -> int | None:
    with log_path.open("w", encoding="utf-8") as fh:
        try:
            return subprocess.run(args, cwd=str(REPO), env=env, stdout=fh, stderr=subprocess.STDOUT,
                                  timeout=max(5.0, timeout), creationflags=C.CREATE_NO_WINDOW).returncode
        except subprocess.TimeoutExpired:
            return None


def env_for(out: Path, prefix: str) -> dict[str, str]:
    env = os.environ.copy()
    for k in ENV_STRIP:
        env.pop(k, None)
    (out / "ledger").mkdir(parents=True, exist_ok=True)
    env["PYTHONUNBUFFERED"] = "1"
    env["RIMPLAYER_DB"] = str(out / "ledger" / "rimplayer.sqlite3")
    env["INTELLIGENCE_DB_PATH"] = str(out / "ledger" / "intelligence.db")
    env["RIMPLAYER_SAVE_PREFIX"] = prefix
    env["NEEDLE_TOOL_INDEX_PATH"] = str(out / "ledger" / "tools.idx")
    env["PNC_OUT"] = str(out)
    return env


def static_checks() -> dict[str, Any]:
    return {
        "modsconfig_order": C.modsconfig_order(),
        "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
        "prefs": C.prefs_values(),
        "prefs_pinned": C.prefs_values() == C.PREFS_EXPECTED,
        "rimapi_dll_pinned": C.sha256_file(C.RIMAPI_DLL) == C.PINNED_RIMAPI_DLL_SHA,
        "base_saves_sha": {n: C.sha256_file(C.isolated_save_path(n)) for n in C.BASE_SAVES},
        "base_saves_match": {n: C.sha256_file(C.isolated_save_path(n)) == s for n, s in C.BASE_SAVES.items()},
        "normal_profile_sha": C.normal_profile_hashes()["protected_set_sha256"],
        "git_head": C.git_head(),
        "cpu_busy_pct": C.cpu_busy_pct(),
        "memory": C.memory_status(),
    }


def delete_disposables(prefix: str) -> list[str]:
    removed = []
    for p in C.SAVES.glob(f"{prefix}*.rws"):
        C.assert_disposable_name(p.name)
        p.unlink()
        removed.append(p.name)
    return removed


def ledger_actions(db: Path) -> list[dict[str, Any]]:
    try:
        return H.action_rows(db)
    except sqlite3.Error:
        return []


# ---------------------------------------------------------------- fire harness (test setup + read-only samples)
class FireHarness:
    def __init__(self, out: Path) -> None:
        from rimplayer.arbiter import IntentArbiter
        from rimplayer.config import get_settings
        from rimplayer.executor import ActionExecutor
        from rimplayer.ledger import Ledger
        from rimplayer.observer import Observer
        from rimplayer.transport import Transport
        from rimplayer.verification import Verifier
        from rimplayer.world_cache import WorldCache

        self.settings = get_settings()
        self.transport = Transport(self.settings.rimapi_url)
        self.observer = Observer(self.transport, WorldCache(self.transport), self.settings)
        self.ledger = Ledger(out / "ledger" / "harness_setup.sqlite3", self.settings)

        async def observe(*, lifecycle: bool = False) -> Any:
            await self.observer.poll_fast(lifecycle=True)
            return self.observer.state

        async def readback(item: Any) -> Any:
            return await self.observer.refresh_readback(item.semantic, query=item.args.get("query"), lifecycle=True)

        self.executor = ActionExecutor(self.transport, self.ledger, IntentArbiter(), Verifier(), observe,
                                       readback=readback)
        self.executor.context.run_id = "pnc-fire-test-setup"

    async def close(self) -> None:
        await self.transport.aclose()
        self.ledger.close()

    async def get(self, route: str, query: dict[str, Any] | None = None, timeout: float = 8.0) -> Any:
        res = await self.transport.request("GET", route, query=query, timeout=timeout, max_read_retries=0,
                                           quiet_network=True)
        return res.envelope.data if (res.ok and res.envelope) else {"_error": res.error_message,
                                                                    "_status": res.http_status}

    def guard(self) -> dict[str, Any]:
        from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session
        from rimplayer.qualification.scenarios.guards import is_loopback_url

        savedata = self.settings.isolated_savedata_dir()
        rec = {"isolated_ne_user_profile": savedata.resolve() != USER_LUDEON_CONFIG.resolve(),
               "bot_disposable_session": bool(is_bot_disposable_session(savedata)),
               "loopback": is_loopback_url(self.settings.rimapi_url)}
        rec["ok"] = all(rec.values())
        return rec

    async def pawns_ff(self) -> list[dict[str, Any]]:
        from rimplayer.observer import flatten_colonist_rows
        from rimplayer.qualification.scenarios.fire_helpers import current_job_label
        from rimplayer.work_policy import work_priority_readback

        colonists = await self.get("/api/v1/colonists/detailed")
        pawns = []
        for flat in flatten_colonist_rows(colonists):
            work = flat.get("colonist_work_info") or flat.get("work_info")
            job = current_job_label(flat) or (current_job_label(work) if isinstance(work, dict) else None)
            pawns.append({"id": flat.get("id") or flat.get("pawn_id"), "job": job,
                          "firefighter": work_priority_readback(flat, "Firefighter")})
        return pawns

    async def sample(self) -> dict[str, Any]:
        alerts = await self.get("/api/v1/ui/alerts")
        fires = await self.get(FIRES_ROUTE, {"map_id": 0})
        state = await self.get("/api/v1/game/state")
        return {"utc": C.utc(), "tick": state.get("game_tick") if isinstance(state, dict) else None,
                "paused": state.get("is_paused") if isinstance(state, dict) else None,
                "speed": state.get("speed") if isinstance(state, dict) else None,
                "alerts": alerts, "fire_count": fires.get("fire_count") if isinstance(fires, dict) else None,
                "fires": (fires.get("fires") or [])[:20] if isinstance(fires, dict) else fires,
                "pawns": await self.pawns_ff()}

    async def lower_firefighter(self, prefer: set[int]) -> dict[str, Any]:
        """TEST SETUP: one allowlisted set_work_priority through ActionExecutor (harness ledger)."""
        from rimplayer.intents import intent
        from rimplayer.models import Priority
        from rimplayer.reflexes import _work_blocked
        from rimplayer.work_policy import work_priority_readback

        await self.observer.poll_config(lifecycle=True)
        await self.observer.poll_fast(lifecycle=True)
        await self.observer.poll_strategic(force=True, lifecycle=True)
        st = self.observer.state
        detailed = {p["id"]: p["firefighter"] for p in await self.pawns_ff() if p.get("id") is not None}
        cands = []
        for pawn in st.living():
            pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
            ff = work_priority_readback(pawn, "Firefighter")
            if ff is None:
                ff = detailed.get(pid)
            cands.append({"id": pid, "firefighter": ff, "blocked": _work_blocked(pawn, "Firefighter"),
                          "day0_ff_row": pid in prefer})
        rec: dict[str, Any] = {"log_tag": "TEST_SCENARIO_SETUP", "via_action_executor": True,
                               "candidates": cands, "tick": st.game_tick}
        chosen = next((c for c in sorted(cands, key=lambda c: (not c["day0_ff_row"], c["id"]))
                       if c["id"] and not c["blocked"] and c["firefighter"] == 1), None)
        if chosen is None:
            rec["refused"] = "no capable colonist with Firefighter=1"
            return rec
        item = intent(source="test_setup", priority=Priority.P8_STRATEGIC, kind="set_work_priority",
                      semantic="set_work_priority",
                      args={"body": {"id": chosen["id"], "work": "Firefighter", "priority": LOWER_TO}},
                      created_game_tick=st.game_tick, target_pawn_ids=[chosen["id"]],
                      idempotency_key=f"pnc-test-setup:ff:{chosen['id']}:{LOWER_TO}", claim_ownership=False)
        result = await self.executor.execute(item)
        outcome = self.executor.last_outcome
        rec.update({"pawn_id": chosen["id"], "body": item.args["body"], "result": result.value,
                    "outcome_class": outcome.value if outcome is not None else None,
                    "api_error": self.executor.last_api_error, "response": self.executor.last_response_data})
        rec["readback_after"] = await self.pawns_ff()
        return rec

    async def seed_stockpile(self, body: dict[str, Any]) -> dict[str, Any]:
        """RUN 1c TEST SETUP: a SEED_SIZE x SEED_SIZE stockpile at the centre of the controller's pending
        check rectangle, via this harness's ActionExecutor (allowlisted stockpile_create), so the controller's
        real check-zone sees a zone it did not plan around."""
        from rimplayer.intents import intent
        from rimplayer.models import ActionClass, Priority

        a, b = body["point_a"], body["point_b"]
        cx = (int(a["x"]) + int(b["x"])) // 2
        cz = (int(a["z"]) + int(b["z"])) // 2
        pa = {"x": cx - 1, "y": 0, "z": cz - 1}
        pb = {"x": cx - 1 + SEED_SIZE - 1, "y": 0, "z": cz - 1 + SEED_SIZE - 1}
        await self.observer.poll_config(lifecycle=True)
        await self.observer.poll_fast(lifecycle=True)
        st = self.observer.state
        zones_before = await self.get("/api/v1/map/zones", {"map_id": 0})
        seed_body = {"map_id": int(body["map_id"]), "point_a": pa, "point_b": pb, "name": "pnc_seed_notclear"}
        item = intent(source="test_setup", priority=Priority.P8_STRATEGIC, kind="stockpile_create",
                      semantic="stockpile_create", args={"body": seed_body}, created_game_tick=st.game_tick,
                      action_class=ActionClass.DESIGNATION, idempotency_key="pnc-test-setup:seed-stockpile")
        result = await self.executor.execute(item)
        outcome = self.executor.last_outcome
        zones_after = await self.get("/api/v1/map/zones", {"map_id": 0})

        def brief(z: Any) -> Any:
            rows = z.get("zones") if isinstance(z, dict) else z
            return [{k: r.get(k) for k in ("id", "type", "label", "cells_count")} for r in rows or []
                    if isinstance(r, dict)] if isinstance(rows, list) else z

        return {"log_tag": "TEST_SCENARIO_SETUP", "via_action_executor": True, "check_rect_body": body,
                "seed_body": seed_body, "tick": st.game_tick, "result": result.value,
                "outcome_class": outcome.value if outcome is not None else None,
                "api_error": self.executor.last_api_error, "zones_before": brief(zones_before),
                "zones_after": brief(zones_after)}

    async def probe_plants(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        t = time.monotonic()
        raw = await self.get(PLANTS_ROUTE, {"map_id": 0}, timeout=60.0)
        rows: Any = raw
        if isinstance(raw, dict):
            rows = raw.get("plants") or raw.get("things") or raw.get("items") or []
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        return {"route": PLANTS_ROUTE, "elapsed_s": round(time.monotonic() - t, 1), "rows": len(rows)}, rows

    async def ignite(self, out: Path, save: str, plant_rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Operator test setup (FIRE-DOMAIN-01 §12.2). Never ActionExecutor; never visible to any model."""
        from rimplayer.qualification.scenarios.dto import FireIgniteRequest
        from rimplayer.qualification.scenarios.fire_helpers import (
            _building_cells,
            _cell_from_pos,
            _colony_centroid,
            _hazard_cells,
            _pawn_cells,
            _zone_cells,
        )

        rec: dict[str, Any] = {"log_tag": "TEST_SCENARIO_SETUP", "via_action_executor": False,
                               "route": FIRE_ROUTE, "guard": self.guard(), "save": save}
        if not rec["guard"]["ok"] or not save.startswith("night"):
            rec["refused"] = "guard failed"
            return rec
        rec["health"] = await self.get(HEALTH_ROUTE)
        rec["fires_before"] = await self.get(FIRES_ROUTE, {"map_id": 0})
        await self.observer.poll_fast(lifecycle=True)
        await self.observer.poll_strategic(lifecycle=True)
        st = self.observer.state
        plant_def: dict[tuple[int, int], str] = {}
        for row in plant_rows:
            cell = _cell_from_pos(row)
            if cell:
                plant_def[cell] = str(row.get("def_name") or row.get("defName") or row.get("def") or "")
        center = _colony_centroid(st.pawns)
        blocked = (_pawn_cells(st.pawns) | _building_cells(st.buildings) | _zone_cells(st.zones)
                   | _hazard_cells(st.things))

        def rank(cell: tuple[int, int]) -> tuple[int, int]:
            name = plant_def[cell].lower()
            cls = 0 if "bush" in name else (1 if "tree" in name else (3 if "grass" in name else 2))
            dist = max(abs(cell[0] - center[0]), abs(cell[1] - center[1])) if center else 99
            return cls, dist

        cands = []
        if center is not None:
            near = [c for c in plant_def if c not in blocked
                    and PLANT_MIN_R <= max(abs(c[0] - center[0]), abs(c[1] - center[1])) <= PLANT_MAX_R]
            cands = [{"x": c[0], "z": c[1], "plant": plant_def[c]} for c in sorted(near, key=rank)]
        rec["plant_candidates"] = len(cands)
        rec["first_candidates"] = cands[:5]
        attempts = []
        for cand in cands[:8]:
            req = FireIgniteRequest(x=int(cand["x"]), z=int(cand["z"]), map_id=0, size=FIRE_SIZE)
            res = await self.transport.request("POST", FIRE_ROUTE, json_body=req.to_rimapi_body(), timeout=10.0)
            attempts.append({"body": req.to_rimapi_body(), "ok": res.ok, "http_status": res.http_status,
                             "error": res.error_message, "response": res.envelope.data if res.envelope else None,
                             "plant": cand["plant"]})
            if res.ok:
                break
        rec["attempts"] = attempts
        rec["ignited"] = any(a["ok"] for a in attempts)
        rec["utc"] = C.utc()
        C.write_json(out / "IGNITE.json", rec)
        return rec


def day0_ff_delivered(db: Path) -> list[dict[str, Any]]:
    """Day-0 Firefighter=1 rows (the ledger has no idempotency-key column: source + body identify them)."""
    rows = ledger_actions(db)
    return [{"pawn": (r.get("body") or {}).get("id"), "result": r.get("result"), "game_tick": r.get("game_tick"),
             "outcome_class": r.get("outcome_class")} for r in rows
            if r.get("source") == "day0" and r.get("kind") == "set_work_priority"
            and (r.get("body") or {}).get("work") == "Firefighter" and (r.get("body") or {}).get("priority") == 1]


# ---------------------------------------------------------------- controller
def run_controller(out: Path, env: dict[str, str], budget_s: float, mode: str,
                   plant_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cfg = MODES[mode]
    samples_path = out / "LIVE_SAMPLES.jsonl"
    so = (out / "controller_stdout.log").open("w", encoding="utf-8")
    se = (out / "controller_stderr.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(cfg["cmd"], cwd=str(REPO), env={**env, **cfg["flags"]}, stdout=so, stderr=se,
                            creationflags=C.CREATE_NO_WINDOW)
    rec: dict[str, Any] = {"pid": proc.pid, "spawn_utc": C.utc(), "cmd": " ".join(cfg["cmd"][1:]),
                           "flags": cfg["flags"], "budget_s": round(budget_s, 1)}
    t = time.monotonic()
    stop_reason = "BUDGET_REACHED"
    setup: dict[str, Any] = {}

    async def fire_loop() -> None:
        nonlocal stop_reason
        harness = FireHarness(out)
        db = out / "ledger" / "rimplayer.sqlite3"
        try:
            # Sequenced after Day-0: wait until its Firefighter rows stop growing (3 polls unchanged) or time out.
            last_n, stable = -1, 0
            while time.monotonic() - t < DAY0_WAIT_S:
                if proc.poll() is not None:
                    stop_reason = "CONTROLLER_EXIT"
                    return
                rows = day0_ff_delivered(db)
                stable = stable + 1 if (rows and len(rows) == last_n) else 0
                last_n = len(rows)
                if stable >= 3 and all(r["result"] in {"SUCCESS", "ALREADY_SATISFIED"} for r in rows):
                    break
                await asyncio.sleep(3.0)
            setup["day0_wait_s"] = round(time.monotonic() - t, 1)
            setup["day0_ff_rows"] = day0_ff_delivered(db)
            await asyncio.sleep(3.0)
            prefer = {int(r["pawn"]) for r in setup["day0_ff_rows"] if r.get("pawn") is not None}
            setup["lower"] = await harness.lower_firefighter(prefer)
            C.write_json(out / "SETUP_LOWER.json", setup["lower"])
            if setup["lower"].get("result") != "SUCCESS":
                stop_reason = "SETUP_LOWER_FAILED"
                return
            pid = setup["lower"]["pawn_id"]
            holds = []
            t_hold = time.monotonic()
            while time.monotonic() - t_hold < HOLD_S:
                s = await harness.sample()
                s["elapsed_s"] = round(time.monotonic() - t, 1)
                s["phase"] = "hold"
                C.append_jsonl(samples_path, s)
                holds.append(next((p["firefighter"] for p in s["pawns"] if p["id"] == pid), None))
                await asyncio.sleep(3.0)
            setup["hold_readbacks"] = holds
            if not holds or holds[-1] != LOWER_TO:
                stop_reason = "SETUP_RESET_BEFORE_FIRE"
                return
            setup["ignite"] = await harness.ignite(out, env["RIMPLAYER_SAVE_PREFIX"] + "A", plant_rows or [])
            if not setup["ignite"].get("ignited"):
                stop_reason = "IGNITE_FAILED"
                return
            fire_seen = False
            out_streak = 0
            while True:
                el = time.monotonic() - t
                if proc.poll() is not None:
                    stop_reason = "CONTROLLER_EXIT"
                    return
                if el >= budget_s:
                    return
                s = await harness.sample()
                s["elapsed_s"] = round(el, 1)
                s["phase"] = "fire"
                C.append_jsonl(samples_path, s)
                count = s.get("fire_count")
                if isinstance(count, int) and count > 0:
                    fire_seen = True
                    out_streak = 0
                elif fire_seen and count == 0:
                    out_streak += 1
                    if out_streak >= 2:
                        # A few more samples so the controller's episode-end observation is in the ledger.
                        for _ in range(3):
                            await asyncio.sleep(2.0)
                            s2 = await harness.sample()
                            s2["elapsed_s"] = round(time.monotonic() - t, 1)
                            s2["phase"] = "after"
                            C.append_jsonl(samples_path, s2)
                        stop_reason = "FIRE_OUT_CONFIRMED"
                        return
                await asyncio.sleep(2.0)
        finally:
            await harness.close()

    async def zone_loop() -> None:
        nonlocal stop_reason
        trace = out / "TRACE.jsonl"
        seeded = mode != "zone_notclear"
        while True:
            el = time.monotonic() - t
            if proc.poll() is not None:
                stop_reason = "CONTROLLER_EXIT"
                return
            if el >= budget_s:
                return
            if not seeded and (out / "SEED_REQUEST.json").is_file():
                seeded = True
                req = json.loads((out / "SEED_REQUEST.json").read_text(encoding="utf-8"))
                harness = FireHarness(out)
                try:
                    setup["seed"] = await harness.seed_stockpile(req["body"])
                finally:
                    await harness.close()
                C.write_json(out / "SEED_DONE.json", setup["seed"])
            if mode == "zone_notclear" and trace.is_file():
                text = trace.read_text(encoding="utf-8")
                n_plans = text.count('"event": "plan"')
                if "GROWING_ZONE_CHECK_NOT_CLEAR" in text and n_plans >= 3:
                    stop_reason = "EVIDENCE_COLLECTED"
                    return
                await asyncio.sleep(1.0)
                continue
            if trace.is_file():
                plans = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()
                         if line.strip() and '"event": "plan"' in line]
                # Enough evidence: 8 planning cycles, injections done and a controller check-zone sent.
                if len(plans) >= 8 and any(p.get("test_injection") for p in plans):
                    text = trace.read_text(encoding="utf-8")
                    if '"event": "execute"' in text:
                        stop_reason = "EVIDENCE_COLLECTED"
                        return
            await asyncio.sleep(5.0)

    try:
        asyncio.run(fire_loop() if mode == "fire" else zone_loop())
    except Exception as exc:  # noqa: BLE001
        rec["harness_error"] = f"{type(exc).__name__}: {exc}"
        rec["harness_traceback"] = traceback.format_exc()
        stop_reason = "HARNESS_ERROR"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=CONTROLLER_GRACE_S)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=30)
                stop_reason += "_KILLED"
        so.close()
        se.close()
    rec.update({"exit_code": proc.returncode, "stop_reason": stop_reason, "wall_s": round(time.monotonic() - t, 1),
                "end_utc": C.utc(), "setup": setup})
    return rec


def main(ns: argparse.Namespace) -> int:
    mode = ns.mode
    cfg = MODES[mode]
    out = Path(ns.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    base = cfg["base"]
    prefix = cfg["prefix"]
    rec: dict[str, Any] = {"mode": mode, "started_utc": C.utc(), "started_local": dt.datetime.now().isoformat(
        timespec="seconds"), "wall_cap_s": WALL_CAP_S, "base_save": base,
        "base_save_sha256_pinned": C.BASE_SAVES[base], "prefix": prefix, "flags": cfg["flags"]}
    ok, now = deadline_ok(WALL_CAP_S + LOCK_WAIT_S * 0 + 120)
    rec["deadline_check"] = {"now_local": now, "deadline_local": DEADLINE_LOCAL.isoformat(), "ok": ok}
    if not ok:
        rec["verdict"] = "NOT_EXERCISED_DEADLINE"
        C.write_json(out / "CLOSEOUT.json", rec)
        return 0
    rec["static_before"] = static_checks()
    sb = rec["static_before"]
    if not (sb["modsconfig_exact"] and sb["prefs_pinned"] and sb["rimapi_dll_pinned"]
            and all(sb["base_saves_match"].values())):
        rec["verdict"] = "NOT_EXERCISED_PREFLIGHT"
        C.write_json(out / "CLOSEOUT.json", rec)
        return 1
    rec["lock"] = acquire_lock(f"pre_night_checks_{mode}")
    if not rec["lock"]["acquired"]:
        rec["verdict"] = "NOT_EXERCISED_LOCK_BUSY"
        C.write_json(out / "CLOSEOUT.json", rec)
        return 0
    ok, now = deadline_ok(WALL_CAP_S + 60)
    if not ok:
        release_lock()
        rec["verdict"] = "NOT_EXERCISED_DEADLINE"
        rec["deadline_check_after_lock"] = now
        C.write_json(out / "CLOSEOUT.json", rec)
        return 0
    t0 = time.monotonic()
    env = env_for(out, prefix)
    started_rw = False
    try:
        foreign = [p for p in C.rimworld_processes() if isinstance(p.get("pid"), int)]
        if foreign:
            rec["verdict"] = "NOT_EXERCISED_FOREIGN_RIMWORLD"
            rec["foreign"] = foreign
            return 0
        name = f"{prefix}A"
        C.assert_disposable_name(name)
        delete_disposables(prefix)
        src = C.isolated_save_path(base)
        if C.sha256_file(src) != C.BASE_SAVES[base]:
            raise RuntimeError("base save sha changed")
        shutil.copy2(src, C.isolated_save_path(name))
        rec["disposable_save"] = name
        started_rw = True
        code = sub([PY, str(NIGHT / "launch_load.py"), "--save", name, "--sha", C.BASE_SAVES[base],
                    "--out", str(out / "LAUNCH_LOAD.json"), "--run-id", f"pnc-{mode}-launch"],
                   env, LAUNCH_TIMEOUT_S, out / "launch_load.log")
        rec["launch_load"] = {"exit_code": code, **{k: v for k, v in (C.read_json(out / "LAUNCH_LOAD.json") or {})
                                                     .items() if k in ("ok", "blocker", "popen_pid", "elapsed_s")}}
        if code != 0 or not (C.read_json(out / "LAUNCH_LOAD.json") or {}).get("ok"):
            rec["verdict"] = "NOT_EXERCISED_START_FAILURE"
            return 0
        if tuple(C.modsconfig_order()) != C.EXPECTED_MODS:
            raise RuntimeError("isolated ModsConfig drifted during launch")
        code = sub([PY, str(NIGHT / "tps_probe.py"), "--out", str(out / "TPS_pre.json"), "--window-s",
                    str(TPS_WINDOW_S), "--run-id", f"pnc-{mode}-tps", "--recheck"],
                   env, TPS_WINDOW_S + 90.0, out / "tps_pre.log")
        tps_rec = C.read_json(out / "TPS_pre.json") or {}
        rec["tps_pre"] = {"exit_code": code, **{k: tps_rec.get(k) for k in ("decision", "tps", "window_s", "ticks",
                                                                             "set_speed_result")}}
        plant_rows: list[dict[str, Any]] = []
        if mode == "fire":
            async def plants() -> tuple[dict[str, Any], list[dict[str, Any]]]:
                h = FireHarness(out)
                try:
                    return await h.probe_plants()
                finally:
                    await h.close()

            rec["plants_probe"], plant_rows = asyncio.run(plants())
        budget = WALL_CAP_S - (time.monotonic() - t0) - STOP_RESERVE_S
        if budget < 120.0:
            rec["verdict"] = "NOT_EXERCISED_WALL_BUDGET"
            return 0
        rec["controller"] = run_controller(out, env, budget, mode, plant_rows)
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc()
    finally:
        if started_rw:
            code = sub([PY, str(NIGHT / "stop_rw.py"), "--out", str(out / "STOP_after.json"), "--probe-s", "15",
                        "--run-id", f"pnc-{mode}-stop"], env, 200.0, out / "stop_after.log")
            stop = C.read_json(out / "STOP_after.json") or {}
            rec["stop_after"] = {"exit_code": code, "tps_post": (stop.get("tick_probe") or {}).get("tps")}
            from rimplayer.launcher import rimworld_pids

            if rimworld_pids():
                launch = C.read_json(out / "LAUNCH_LOAD.json") or {}
                own = launch.get("popen_pid")
                procs = C.rimworld_processes()
                mine = [p for p in procs if p.get("isolated") and (own is None or p.get("pid") == own)]
                for p in mine:
                    subprocess.run(["taskkill", "/PID", str(p["pid"]), "/F"], capture_output=True, check=False)
                rec["kill_fallback"] = {"own_pid": own, "killed": [p["pid"] for p in mine]}
                time.sleep(5)
            rec["rimworld_pids_after"] = rimworld_pids()
            rec["disposables_deleted"] = delete_disposables(prefix)
        rec["lock_released"] = release_lock() if not rec.get("rimworld_pids_after") else False
        rec["static_after"] = static_checks()
        rec["profile_unchanged"] = rec["static_after"]["normal_profile_sha"] == sb["normal_profile_sha"]
        rec["base_saves_unchanged"] = all(rec["static_after"]["base_saves_match"].values())
        rec["wall_s_after_lock"] = round(time.monotonic() - t0, 1)
        rec["finished_utc"] = C.utc()
        rec["finished_local"] = dt.datetime.now().isoformat(timespec="seconds")
        C.write_json(out / "CLOSEOUT.json", rec)
        secrets = C.secret_values()
        for p in list(out.glob("*.json")) + list(out.glob("*.jsonl")) + list(out.glob("*.log")):
            text = p.read_text(encoding="utf-8", errors="replace")
            clean = text
            for value in secrets:
                clean = clean.replace(value, "<redacted>")
            if clean != text:
                p.write_text(clean, encoding="utf-8")
        log(json.dumps({"mode": mode, "stop": (rec.get("controller") or {}).get("stop_reason"),
                        "tps": (rec.get("tps_pre") or {}).get("tps"), "lock_released": rec["lock_released"],
                        "wall_s": rec["wall_s_after_lock"]}, default=str))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=sorted(MODES), required=True)
    ap.add_argument("--out", required=True)
    raise SystemExit(main(ap.parse_args()))
