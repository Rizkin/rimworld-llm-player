"""Hands-off BLOCKING_DIALOG trial with a harness-raised dialog (night-run step 4 criteria, one attempt).

Step 4 waits for a native quest dialog (Gate B: 4/60 x 15-min trials); tonight 3 x 15 min saw none. This harness
reuses the night-run orchestrator's controller session unchanged (gateb_frozen_base disposable copy, DIALOG step
flags, launch/TPS/stop/global checks, incident + desk harvesting, logic.dialog_step_verdict) and adds exactly one
TEST_SCENARIO_SETUP write: POST /api/v1/ui/dialog (RIMAPI 1.10.0 UIController, bundled docs: "Displays a dialog
window with a specified message and title") once, INJECT_AFTER_S into the controller run. It is UI-only: no pawn,
item, incident, weather, stat or faction change. The controller is not told; it must detect the window through
its own GET /api/v1/ui/windows and terminalize within T0+180 s with 0 dialog mutations (dialogs stay LOCKED).
The window type and force_pause the route produces are measured (WINDOWS_*.json), never assumed.

Run under runtime/scratch_night/with_lock.py (the orchestrator does not take runtime/LIVE_RUN.lock).
Usage: dialog_inject_live.py --out DIR
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parents[3]
NIGHT_DIR = REPO / "scripts" / "night_run"
sys.path.insert(0, str(NIGHT_DIR))
spec = importlib.util.spec_from_file_location("run_night", NIGHT_DIR / "run_night.py")
assert spec is not None and spec.loader is not None
N = importlib.util.module_from_spec(spec)
sys.modules["run_night"] = N
spec.loader.exec_module(N)
C = N.C
L = N.L

BASE = "gateb_frozen_base"
PREFIX = "nightdlgi_"
RUN_S = 9 * 60.0
INJECT_AFTER_S = 120.0
STEP_BUDGET_S = 30 * 60.0
DIALOG_BODY = {
    "text": "RimPlayer test scenario: harness-raised blocking dialog. No game effect. Operator: leave it open.",
    "options": [{"label": "OK", "action_id": "rimplayer_test_ack", "resolve_tree": True}],
}


def rimapi_url() -> str:
    from rimplayer.config import get_settings

    return str(get_settings().rimapi_url).rstrip("/")


def windows(client: httpx.Client) -> Any:
    try:
        r = client.get("/api/v1/ui/windows", timeout=10.0)
        return {"status": r.status_code, "body": r.json()}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


class InjectNight(N.Night):
    def __init__(self, ns: argparse.Namespace) -> None:
        super().__init__(ns)
        self.inject_dir: Path | None = None
        self.ctrl_t0: float | None = None
        self.injected: dict[str, Any] | None = None
        self.harness_requests: list[dict[str, Any]] = []

    def run_controller(self, step_dir: Path, env: dict[str, str], db: Path, budget_s: float) -> dict[str, Any]:
        self.inject_dir = step_dir
        self.ctrl_t0 = time.monotonic()
        return super().run_controller(step_dir, env, db, budget_s)

    def desk_sample(self) -> dict[str, Any]:
        s = super().desk_sample()
        if self.ctrl_t0 is None or self.inject_dir is None:
            return s
        el = time.monotonic() - self.ctrl_t0
        if self.injected is None and el >= INJECT_AFTER_S:
            self.injected = self.inject(self.inject_dir, el)
        elif self.injected is not None and len(self.harness_requests) < 12 and self.injected.get("posted"):
            with httpx.Client(base_url=rimapi_url()) as client:
                w = windows(client)
            self.harness_requests.append({"utc": C.utc(), "controller_elapsed_s": round(el, 1), "route":
                                          "GET /api/v1/ui/windows", "result": w})
            C.append_jsonl(self.inject_dir / "WINDOWS_AFTER.jsonl", self.harness_requests[-1])
        return s

    def inject(self, step_dir: Path, el: float) -> dict[str, Any]:
        rec: dict[str, Any] = {"log_tag": "TEST_SCENARIO_SETUP", "via_action_executor": False,
                               "route": "POST /api/v1/ui/dialog", "body": DIALOG_BODY,
                               "controller_elapsed_s": round(el, 1)}
        procs = C.rimworld_processes()
        rec["guard"] = {"rimworld_processes": procs, "all_isolated": bool(procs) and all(p.get("isolated")
                                                                                          for p in procs),
                        "loopback": rimapi_url().startswith(("http://localhost", "http://127.0.0.1"))}
        rec["guard"]["ok"] = rec["guard"]["all_isolated"] and rec["guard"]["loopback"]
        if not rec["guard"]["ok"]:
            rec["posted"] = False
            C.write_json(step_dir / "INJECT.json", rec)
            return rec
        with httpx.Client(base_url=rimapi_url()) as client:
            rec["windows_before"] = windows(client)
            rec["post_utc"] = C.utc()
            rec["post_epoch"] = time.time()
            try:
                r = client.post("/api/v1/ui/dialog", json=DIALOG_BODY, timeout=15.0)
                rec["post_status"] = r.status_code
                rec["post_response"] = r.json() if r.content else None
                rec["posted"] = r.status_code < 400
            except Exception as exc:  # noqa: BLE001
                rec["post_error"] = f"{type(exc).__name__}: {exc}"
                rec["posted"] = False
            time.sleep(1.0)
            rec["windows_after_1s"] = windows(client)
        C.write_json(step_dir / "INJECT.json", rec)
        C.log(f"dialog_inject posted={rec.get('posted')} status={rec.get('post_status')}")
        return rec


def main(ns: argparse.Namespace) -> int:
    out = Path(ns.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    night_ns = argparse.Namespace(out=str(out), dry_run=False, steps="4", total_budget_min=STEP_BUDGET_S / 60.0,
                                  commitment_flags=N.DEFAULT_COMMITMENT_FLAGS)
    night = InjectNight(night_ns)
    night.baseline = night.capture_baseline()
    if night.foreign_rimworld() or C.rimworld_processes():
        C.write_json(out / "CLOSEOUT.json", {"verdict": "NOT_EXERCISED_RIMWORLD_ALREADY_RUNNING"})
        return 0
    adir = out / "attempt_1"
    adir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + STEP_BUDGET_S
    rec: dict[str, Any] = {"task": "dialog_inject_trial", "base": BASE, "prefix": PREFIX, "run_s": RUN_S,
                           "inject_after_s": INJECT_AFTER_S, "flags": N.DIALOG_STEP_FLAGS, "git_head": C.git_head(),
                           "started_utc": C.utc()}
    try:
        sess = night.controller_session(4, adir, base=BASE, base_sha=C.BASE_SAVES[BASE], prefix=PREFIX,
                                        flags=N.DIALOG_STEP_FLAGS, run_s=RUN_S, step_deadline=deadline)
        C.write_json(adir / "RUN_RECORD.json", sess)
        incidents = night._dialog_attempt(adir, sess)
        verdict, reason = L.dialog_step_verdict(incidents)
        if night.injected is None or not night.injected.get("posted"):
            verdict, reason = "NOT_EXERCISED_INJECTION_FAILED", "dialog was not raised"
        rec.update({"classification": sess.get("classification"),
                    "tps_pre": (sess.get("tps_pre") or {}).get("tps"), "tps_post": sess.get("tps_post"),
                    "controller": sess.get("controller"), "engineering_closeout_outcome":
                    sess.get("engineering_closeout_outcome"), "incidents": incidents, "inject": night.injected,
                    "harness_reads_after_inject": len(night.harness_requests), "verdict": verdict, "reason": reason})
    except Exception as exc:  # noqa: BLE001
        import traceback

        rec.update({"verdict": "ERROR", "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()})
    finally:
        from rimplayer.launcher import rimworld_pids

        rec["rimworld_pids_after"] = rimworld_pids()
        rec["finished_utc"] = C.utc()
        C.write_json(out / "CLOSEOUT.json", rec)
        secrets = C.secret_values()
        for p in list(out.rglob("*.json")) + list(out.rglob("*.jsonl")) + list(out.rglob("*.log")):
            text = p.read_text(encoding="utf-8", errors="replace")
            clean = text
            for value in secrets:
                clean = clean.replace(value, "<redacted>")
            if clean != text:
                p.write_text(clean, encoding="utf-8")
    C.log(json.dumps({k: rec.get(k) for k in ("verdict", "reason", "classification", "tps_pre")}, default=str))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    raise SystemExit(main(ap.parse_args()))
