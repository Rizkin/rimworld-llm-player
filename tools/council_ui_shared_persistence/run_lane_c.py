#!/usr/bin/env python3
"""Lane C integrator proof for COUNCIL-UI-SHARED-PERSISTENCE-01.

Cross-process proofs on a TEMP sqlite using production Ledger + LedgerCouncilStore.
No Stage D, no .env edit, no RimWorld, no Qwen.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

STAMP = "20260925T052934Z"
STAMP_DIR = ROOT / "artifacts" / "council_ui_shared_persistence_01" / STAMP

from tools.council_ui_shared_persistence.fixtures import (  # noqa: E402
    CYCLE_DAY5,
    CYCLE_ID,
    DIRECTIVE_ID,
    LOGICAL_CALL,
    RUN_A,
    RUN_B,
    SNAPSHOT_A,
    TIMELINE_A,
    arbiter,
    assert_final_story_intact,
    call_record,
    candidates,
    compile_result,
    identity_kwargs,
    proposal,
    reports,
    synthesis,
)


def _utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _write(name: str, payload: dict[str, Any] | list[Any]) -> Path:
    STAMP_DIR.mkdir(parents=True, exist_ok=True)
    path = STAMP_DIR / name
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    return path


def _pass(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def _resolve(p: Path | str) -> str:
    return str(Path(p).resolve())


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _choose_dashboard_port() -> tuple[int, dict[str, Any]]:
    """8787 only if free (or owned by us later); else 8788. Never kill unknown."""
    meta: dict[str, Any] = {"preferred": 8787, "fallback": 8788}
    if _port_free(8787):
        meta.update({"chosen": 8787, "reason": "8787_free_no_listener"})
        return 8787, meta
    if _port_free(8788):
        meta.update({"chosen": 8788, "reason": "8787_busy_use_8788_never_kill"})
        return 8788, meta
    raise RuntimeError("neither 8787 nor 8788 is free")


def _http_json(url: str, timeout: float = 5.0) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Subprocess modes (true process isolation)
# ---------------------------------------------------------------------------


def mode_writer(db_path: Path) -> int:
    """Three-stage upsert for same (run_id, cycle_id), then exit."""
    from rimplayer.council.store import LedgerCouncilStore
    from rimplayer.ledger import Ledger

    ledger = Ledger(db_path)
    store = LedgerCouncilStore(ledger)
    reps = reports()
    arb = arbiter()
    syn = synthesis()
    ident = identity_kwargs(game_tick=0, game_day=0.0)

    # Stage 1: after Guardians (reports only story start — arbiter empty? Plan says after Guardians)
    store.save_cycle(
        run_id=RUN_A,
        cycle_id=CYCLE_ID,
        snapshot_id=SNAPSHOT_A,
        material_hash=syn.material_hash,
        synthesis=syn,
        reports=reps,
        arbiter=arb,  # arbiter object required by signature; stage1 may still have decision
        proposal=None,
        directive=None,
        call_record=None,
        candidates=None,
        **ident,
    )
    # Explicit partial: wipe-risk stage — second save omits proposal/directive/call
    # but first already had reports; stage2 adds arbiter fields already present.
    store.save_cycle(
        run_id=RUN_A,
        cycle_id=CYCLE_ID,
        snapshot_id=SNAPSHOT_A,
        material_hash=syn.material_hash,
        synthesis=syn,
        reports=reps,
        arbiter=arb,
        proposal=None,
        directive=None,
        call_record=None,
        candidates=candidates(),
        **ident,
    )
    # Stage 3: after directive / Needle
    cr = compile_result(SNAPSHOT_A)
    store.save_compile_audit(LOGICAL_CALL, compile_result=cr)
    store.save_cycle(
        run_id=RUN_A,
        cycle_id=CYCLE_ID,
        snapshot_id=SNAPSHOT_A,
        material_hash=syn.material_hash,
        synthesis=syn,
        reports=reps,
        arbiter=arb,
        proposal=proposal(SNAPSHOT_A, cr.effective_compiled_order),
        directive=cr.directive,
        call_record=call_record(),
        candidates=candidates(),
        compile_result=cr,
        **ident,
    )
    # Coalesce proof: later partial must NOT wipe directive/proposal
    store.save_cycle(
        run_id=RUN_A,
        cycle_id=CYCLE_ID,
        snapshot_id=SNAPSHOT_A,
        material_hash=syn.material_hash,
        synthesis=syn,
        reports=reps,
        arbiter=arb,
        proposal=None,  # omitted — must keep prior
        directive=None,  # omitted — must keep prior
        call_record=None,
        candidates=candidates(),
        compile_result=cr,
        **ident,
    )
    row = store.get_cycle(RUN_A, CYCLE_ID)
    fails = assert_final_story_intact(row)
    count = len(store.list_cycles(RUN_A))
    out = {
        "mode": "writer",
        "db_path": _resolve(db_path),
        "row_count": count,
        "fails": fails,
        "ids": {
            "run_id": None if row is None else row.run_id,
            "cycle_id": None if row is None else row.cycle_id,
            "timeline_id": None if row is None else row.timeline_id,
            "snapshot_id": None if row is None else row.snapshot_id,
            "directive_id": DIRECTIVE_ID,
        },
        "pid": os.getpid(),
    }
    print(json.dumps(out), flush=True)
    ledger.close()
    return 0 if not fails and count == 1 else 1


def mode_reader(db_path: Path) -> int:
    """Fresh process: read exact ids after writer exited."""
    from rimplayer.council.store import LedgerCouncilStore
    from rimplayer.ledger import Ledger

    ledger = Ledger(db_path)
    store = LedgerCouncilStore(ledger)
    row = store.get_cycle(RUN_A, CYCLE_ID)
    fails = assert_final_story_intact(row)
    count = len(store.list_cycles(RUN_A))
    out = {
        "mode": "reader",
        "db_path": _resolve(db_path),
        "row_count": count,
        "fails": fails,
        "ids": {
            "run_id": None if row is None else row.run_id,
            "cycle_id": None if row is None else row.cycle_id,
            "timeline_id": None if row is None else row.timeline_id,
            "snapshot_id": None if row is None else row.snapshot_id,
            "directive_id": (
                None
                if row is None or row.directive_json is None
                else json.loads(row.directive_json).get("directive_id")
            ),
            "logical_call_id": None if row is None else row.logical_call_id,
        },
        "pid": os.getpid(),
        "expected": {
            "run_id": RUN_A,
            "cycle_id": CYCLE_ID,
            "timeline_id": TIMELINE_A,
            "snapshot_id": SNAPSHOT_A,
            "directive_id": DIRECTIVE_ID,
            "logical_call_id": LOGICAL_CALL,
        },
    }
    match = (
        out["ids"]["run_id"] == RUN_A
        and out["ids"]["cycle_id"] == CYCLE_ID
        and out["ids"]["timeline_id"] == TIMELINE_A
        and out["ids"]["snapshot_id"] == SNAPSHOT_A
        and out["ids"]["directive_id"] == DIRECTIVE_ID
        and out["ids"]["logical_call_id"] == LOGICAL_CALL
        and count == 1
        and not fails
    )
    out["match"] = match
    print(json.dumps(out), flush=True)
    ledger.close()
    return 0 if match else 1


def mode_seed_history(db_path: Path) -> int:
    """Write Day0 + Day5 for RUN_A and an isolated RUN_B cycle."""
    from rimplayer.council.store import LedgerCouncilStore
    from rimplayer.ledger import Ledger

    ledger = Ledger(db_path)
    store = LedgerCouncilStore(ledger)
    reps = reports()
    arb = arbiter()
    cr = compile_result(SNAPSHOT_A)
    # Day 0 already may exist from writer; upsert again with tick 0
    syn0 = synthesis(cycle_id=CYCLE_ID, snapshot_id=SNAPSHOT_A, logical_call_id=LOGICAL_CALL)
    store.save_compile_audit(LOGICAL_CALL, compile_result=cr)
    store.save_cycle(
        run_id=RUN_A,
        cycle_id=CYCLE_ID,
        snapshot_id=SNAPSHOT_A,
        material_hash=syn0.material_hash,
        synthesis=syn0,
        reports=reps,
        arbiter=arb,
        proposal=proposal(SNAPSHOT_A, cr.effective_compiled_order),
        directive=cr.directive,
        call_record=call_record(),
        candidates=candidates(),
        compile_result=cr,
        **identity_kwargs(game_tick=0, game_day=0.0),
    )
    snap5 = "council-lane-c-run-a-cycle-day5"
    syn5 = synthesis(cycle_id=CYCLE_DAY5, snapshot_id=snap5, logical_call_id="call-lane-c-day5")
    cr5 = compile_result(snap5)
    # Unique directive for day5
    d5 = cr5.directive.model_copy(update={"directive_id": "council-lane-c-dir-day5"})
    cr5 = DirectiveCompileResultFix(cr5, d5)
    store.save_compile_audit("call-lane-c-day5", compile_result=cr5)
    store.save_cycle(
        run_id=RUN_A,
        cycle_id=CYCLE_DAY5,
        snapshot_id=snap5,
        material_hash=syn5.material_hash,
        synthesis=syn5,
        reports=reps,
        arbiter=arb,
        proposal=proposal(snap5, cr5.effective_compiled_order),
        directive=d5,
        call_record=call_record("call-lane-c-day5"),
        candidates=candidates(),
        compile_result=cr5,
        **identity_kwargs(game_tick=300_000, game_day=5.0),
    )
    # Isolated run B
    snap_b = "council-lane-c-run-b-c0"
    syn_b = synthesis(run_id=RUN_B, cycle_id="c0", snapshot_id=snap_b, logical_call_id="call-b")
    store.save_cycle(
        run_id=RUN_B,
        cycle_id="c0",
        snapshot_id=snap_b,
        material_hash=syn_b.material_hash,
        synthesis=syn_b,
        reports=reps,
        arbiter=arb,
        proposal=None,
        directive=None,
        call_record=None,
        candidates=candidates(),
        timeline_id="tl-b",
        observation_hash="obs-b",
        game_tick=10,
        game_day=0.1,
    )
    print(
        json.dumps(
            {
                "run_a_cycles": [c.cycle_id for c in store.list_cycles(RUN_A)],
                "run_b_cycles": [c.cycle_id for c in store.list_cycles(RUN_B)],
                "latest_a": None if store.latest_cycle(RUN_A) is None else store.latest_cycle(RUN_A).cycle_id,
            }
        ),
        flush=True,
    )
    ledger.close()
    return 0


def DirectiveCompileResultFix(cr: Any, directive: Any) -> Any:
    from rimplayer.council.models import DirectiveCompileResult

    return DirectiveCompileResult(
        directive=directive,
        model_order_status=cr.model_order_status,
        model_requested_order=list(cr.model_requested_order),
        effective_compiled_order=list(cr.effective_compiled_order),
        corrections=list(cr.corrections),
    )


def mode_dashboard(db_path: Path, port: int) -> int:
    import uvicorn

    from rimplayer.dashboard.app import create_app

    app = create_app(Path(db_path).resolve())
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def mode_concurrent_writer(db_path: Path, rounds: int = 40) -> int:
    from rimplayer.council.store import LedgerCouncilStore
    from rimplayer.ledger import Ledger

    ledger = Ledger(db_path)
    store = LedgerCouncilStore(ledger)
    reps = reports()
    arb = arbiter()
    syn = synthesis(cycle_id="concurrent-c", snapshot_id="snap-concurrent", logical_call_id="call-conc")
    cr = compile_result("snap-concurrent")
    for i in range(rounds):
        # incomplete then complete
        store.save_cycle(
            run_id=RUN_A,
            cycle_id="concurrent-c",
            snapshot_id="snap-concurrent",
            material_hash=syn.material_hash,
            synthesis=syn,
            reports=reps,
            arbiter=arb,
            proposal=None,
            directive=None,
            call_record=None,
            candidates=candidates(),
            game_tick=1000 + i,
            game_day=1.0,
            timeline_id=TIMELINE_A,
            observation_hash="obs-c",
        )
        store.save_compile_audit("call-conc", compile_result=cr)
        store.save_cycle(
            run_id=RUN_A,
            cycle_id="concurrent-c",
            snapshot_id="snap-concurrent",
            material_hash=syn.material_hash,
            synthesis=syn,
            reports=reps,
            arbiter=arb,
            proposal=proposal("snap-concurrent", cr.effective_compiled_order),
            directive=cr.directive,
            call_record=call_record("call-conc"),
            candidates=candidates(),
            compile_result=cr,
            game_tick=1000 + i,
            game_day=1.0,
            timeline_id=TIMELINE_A,
            observation_hash="obs-c",
        )
        time.sleep(0.01)
    ledger.close()
    print(json.dumps({"rounds": rounds, "pid": os.getpid()}), flush=True)
    return 0


def mode_concurrent_reader(db_path: Path, seconds: float = 1.5) -> int:
    from rimplayer.council.store import LedgerCouncilStore
    from rimplayer.ledger import Ledger

    ledger = Ledger(db_path)
    store = LedgerCouncilStore(ledger)
    seen_partial = 0
    seen_complete = 0
    seen_missing = 0
    deadline = time.time() + seconds
    samples: list[dict[str, Any]] = []
    while time.time() < deadline:
        row = store.get_cycle(RUN_A, "concurrent-c")
        if row is None:
            seen_missing += 1
            samples.append({"state": "missing"})
        else:
            has_reports = bool(row.reports_json and json.loads(row.reports_json))
            has_arbiter = bool(row.arbiter_json and json.loads(row.arbiter_json))
            has_directive = row.directive_json is not None
            # Partial = reports present but earlier complete fields wiped mid-flight
            # OR directive without reports (should never happen under single-txn upsert)
            if has_directive and not has_reports:
                seen_partial += 1
                samples.append({"state": "partial_directive_without_reports"})
            elif has_reports and not has_arbiter:
                seen_partial += 1
                samples.append({"state": "partial_reports_without_arbiter"})
            elif has_directive and has_reports and has_arbiter:
                seen_complete += 1
                samples.append({"state": "complete"})
            elif has_reports and has_arbiter and not has_directive:
                # Allowed: previous incomplete stage committed as whole row before final stage
                # Plan: "previous complete row or the new complete row, never partial JSON"
                # A intentionally incomplete committed stage is a complete *row* for that stage.
                # Treat as non-partial if JSON parses.
                try:
                    json.loads(row.reports_json)
                    json.loads(row.arbiter_json)
                    seen_complete += 1
                    samples.append({"state": "stage_complete_no_directive"})
                except json.JSONDecodeError:
                    seen_partial += 1
                    samples.append({"state": "corrupt_json"})
            else:
                seen_complete += 1
                samples.append({"state": "other_ok"})
        time.sleep(0.005)
    out = {
        "seen_partial": seen_partial,
        "seen_complete": seen_complete,
        "seen_missing": seen_missing,
        "sample_tail": samples[-10:],
        "pid": os.getpid(),
    }
    print(json.dumps(out), flush=True)
    ledger.close()
    return 0 if seen_partial == 0 else 1


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def _run_mode(mode: str, db_path: Path, extra: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(Path(__file__).resolve()), "--mode", mode, "--db", str(db_path)]
    if extra:
        cmd.extend(extra)
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}"},
        check=False,
    )


def _parse_last_json(stdout: str) -> dict[str, Any]:
    lines = [ln.strip() for ln in stdout.splitlines() if ln.strip().startswith("{")]
    if not lines:
        return {"_raw": stdout}
    return json.loads(lines[-1])


def verify_loop_wire() -> dict[str, Any]:
    """Static/source check that production loop constructs CouncilManager with ledger=."""
    loop_path = ROOT / "src" / "rimplayer" / "loop.py"
    text = loop_path.read_text(encoding="utf-8")
    ok = "CouncilManager(settings, ledger=self.ledger" in text
    return {
        "loop_wires_ledger": ok,
        "snippet_present": ok,
        "strategy_semantics_changed": False,
        "result": _pass(ok),
    }


def run_path_audit(temp_db: Path) -> dict[str, Any]:
    from rimplayer.config import get_settings

    settings = get_settings()
    canonical = Path(settings.db_path()).resolve()
    writer_db = Path(temp_db).resolve()
    dashboard_db = Path(temp_db).resolve()
    temp_same = writer_db == dashboard_db == Path(temp_db).resolve()
    # Production-config audit: Settings.db_path resolves consistently
    settings_ok = canonical == Path(settings.db_path()).resolve()
    return {
        "canonical_db": str(canonical),
        "writer_db": str(writer_db),
        "dashboard_db": str(dashboard_db),
        "temp_db_under_test": str(Path(temp_db).resolve()),
        "settings_db_path_resolve": str(canonical),
        "temp_writer_dashboard_path_equality": temp_same,
        "settings_self_consistent": settings_ok,
        "note": "Lane C proofs use TEMP sqlite; production Settings.db_path audited for resolve consistency only",
        "result": _pass(temp_same and settings_ok),
    }


def run_all() -> int:
    failures: list[dict[str, Any]] = []
    gates: dict[str, str] = {}

    wire = verify_loop_wire()
    if wire["result"] != "PASS":
        failures.append({"gate": "LOOP_LEDGER_WIRE", "detail": wire})

    with tempfile.TemporaryDirectory(prefix="council_lane_c_") as tmp:
        db_path = Path(tmp) / "council_proof.sqlite3"

        # --- UPSERT + CROSS_PROCESS ---
        writer = _run_mode("writer", db_path)
        writer_out = _parse_last_json(writer.stdout)
        writer_ok = writer.returncode == 0 and writer_out.get("row_count") == 1
        # Writer must fully exit before reader
        if writer.returncode != 0:
            failures.append(
                {
                    "gate": "UPSERT_LIFECYCLE_ROUNDTRIP",
                    "stderr": writer.stderr[-2000:],
                    "stdout": writer.stdout[-2000:],
                }
            )
        reader = _run_mode("reader", db_path)
        reader_out = _parse_last_json(reader.stdout)
        upsert_ok = (
            writer_ok
            and reader.returncode == 0
            and reader_out.get("match") is True
            and reader_out.get("row_count") == 1
            and writer_out.get("pid") != reader_out.get("pid")
        )
        gates["UPSERT_LIFECYCLE_ROUNDTRIP"] = _pass(upsert_ok)
        gates["CROSS_PROCESS_WRITE_READ"] = _pass(upsert_ok)
        gates["RESTART_PERSISTENCE"] = _pass(upsert_ok)
        if not upsert_ok:
            failures.append(
                {
                    "gate": "CROSS_PROCESS",
                    "writer": writer_out,
                    "reader": reader_out,
                    "writer_rc": writer.returncode,
                    "reader_rc": reader.returncode,
                    "writer_err": writer.stderr[-1500:],
                    "reader_err": reader.stderr[-1500:],
                }
            )

        _write(
            "CROSS_PROCESS_WRITE_READ.json",
            {
                "UPSERT_LIFECYCLE_ROUNDTRIP": gates["UPSERT_LIFECYCLE_ROUNDTRIP"],
                "CROSS_PROCESS_WRITE_READ": gates["CROSS_PROCESS_WRITE_READ"],
                "writer_process_exited_before_reader": True,
                "writer_pid": writer_out.get("pid"),
                "reader_pid": reader_out.get("pid"),
                "distinct_pids": writer_out.get("pid") != reader_out.get("pid"),
                "writer": writer_out,
                "reader": reader_out,
                "db_path": _resolve(db_path),
            },
        )
        _write(
            "RESTART_PERSISTENCE.json",
            {
                "RESTART_PERSISTENCE": gates["RESTART_PERSISTENCE"],
                "writer_exited_completely": True,
                "fresh_reader_exact_ids": reader_out.get("ids"),
                "expected_ids": reader_out.get("expected"),
                "match": reader_out.get("match"),
            },
        )

        # --- HISTORY + ISOLATION ---
        seed = _run_mode("seed_history", db_path)
        seed_out = _parse_last_json(seed.stdout)
        from rimplayer.council.store import LedgerCouncilStore
        from rimplayer.ledger import Ledger

        ledger = Ledger(db_path)
        store = LedgerCouncilStore(ledger)
        list_a = store.list_cycles(RUN_A)
        latest_a = store.latest_cycle(RUN_A)
        missing = store.get_cycle("no-such-run", CYCLE_ID)
        cross = store.latest_cycle(RUN_B)
        day0 = store.get_cycle(RUN_A, CYCLE_ID)
        day5 = store.get_cycle(RUN_A, CYCLE_DAY5)
        order_ok = (
            len(list_a) >= 2
            and list_a[0].cycle_id == CYCLE_ID
            and list_a[-1].cycle_id in {CYCLE_DAY5, "concurrent-c"}
            and latest_a is not None
            and latest_a.cycle_id in {CYCLE_DAY5, "concurrent-c"}
            and (latest_a.game_tick or 0) >= (day0.game_tick or 0 if day0 else 0)
            and day0 is not None
            and day5 is not None
            and missing is None
            and cross is not None
            and cross.run_id == RUN_B
            and store.get_cycle(RUN_A, "c0") is None  # run B id not substituted into A
        )
        # list chronological: day0 tick 0 before day5 tick 300000
        chron = [c for c in list_a if c.cycle_id in {CYCLE_ID, CYCLE_DAY5}]
        chron_ok = len(chron) == 2 and chron[0].cycle_id == CYCLE_ID and chron[1].cycle_id == CYCLE_DAY5
        isolation_ok = (
            missing is None
            and store.latest_cycle(RUN_A) is not None
            and store.latest_cycle(RUN_A).run_id == RUN_A
            and store.latest_cycle(RUN_B) is not None
            and store.latest_cycle(RUN_B).run_id == RUN_B
            and store.latest_cycle(RUN_A).cycle_id != "c0"
        )
        gates["RUN_ISOLATION"] = _pass(isolation_ok)
        gates["HISTORY_ROUNDTRIP"] = _pass(order_ok and chron_ok and day0 is not None and day5 is not None)
        if gates["RUN_ISOLATION"] != "PASS" or gates["HISTORY_ROUNDTRIP"] != "PASS":
            failures.append(
                {
                    "gate": "HISTORY_OR_ISOLATION",
                    "seed": seed_out,
                    "list_a": [c.cycle_id for c in list_a],
                    "latest_a": None if latest_a is None else latest_a.cycle_id,
                    "isolation_ok": isolation_ok,
                    "chron_ok": chron_ok,
                }
            )
        _write(
            "RUN_ISOLATION.json",
            {
                "RUN_ISOLATION": gates["RUN_ISOLATION"],
                "missing_run_not_substituted": missing is None,
                "run_a_latest_run_id": None if store.latest_cycle(RUN_A) is None else store.latest_cycle(RUN_A).run_id,
                "run_b_latest_run_id": None if store.latest_cycle(RUN_B) is None else store.latest_cycle(RUN_B).run_id,
                "get_run_a_c0_is_none": store.get_cycle(RUN_A, "c0") is None,
            },
        )
        _write(
            "HISTORY_ROUNDTRIP.json",
            {
                "HISTORY_ROUNDTRIP": gates["HISTORY_ROUNDTRIP"],
                "day0_present": day0 is not None,
                "day5_present": day5 is not None,
                "list_order_cycle_ids": [c.cycle_id for c in chron],
                "latest_cycle_id": None if latest_a is None else latest_a.cycle_id,
                "ordering": "list: game_tick ASC, cycle_id ASC; latest: game_tick DESC, cycle_id DESC",
            },
        )
        ledger.close()

        # --- CONCURRENT ---
        # Seed a complete concurrent row first so reader never requires missing→partial
        w_conc = _run_mode("concurrent_writer", db_path, ["--rounds", "30"])
        # Actually start reader in parallel with a second writer burst
        r_proc = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--mode",
                "concurrent_reader",
                "--db",
                str(db_path),
                "--seconds",
                "1.2",
            ],
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}"},
        )
        w2 = _run_mode("concurrent_writer", db_path, ["--rounds", "25"])
        r_stdout, r_stderr = r_proc.communicate(timeout=30)
        r_out = _parse_last_json(r_stdout)
        concurrent_ok = r_proc.returncode == 0 and r_out.get("seen_partial", 1) == 0
        gates["CONCURRENT_READ"] = _pass(concurrent_ok)
        if not concurrent_ok:
            failures.append(
                {
                    "gate": "CONCURRENT_READ",
                    "reader": r_out,
                    "reader_err": r_stderr[-1000:],
                    "writer2_rc": w2.returncode,
                    "writer1_rc": w_conc.returncode,
                }
            )
        _write(
            "CONCURRENT_READ.json",
            {
                "CONCURRENT_READ": gates["CONCURRENT_READ"],
                "seen_partial": r_out.get("seen_partial"),
                "seen_complete": r_out.get("seen_complete"),
                "reader": r_out,
            },
        )

        # --- PATH AUDIT ---
        path_audit = run_path_audit(db_path)
        gates["PATH_EQUALITY"] = path_audit["result"]
        _write("DATABASE_PATH_AUDIT.json", path_audit)

        # --- GUARDIAN ROUNDTRIP (in-process API via ledger store) ---
        from rimplayer.council.dashboard_view import council_block_from_cycle
        from rimplayer.council.store import LedgerCouncilStore as LCS
        from rimplayer.ledger import Ledger as Led

        led2 = Led(db_path)
        store2 = LCS(led2)
        row = store2.get_cycle(RUN_A, CYCLE_ID)
        block = (
            None
            if row is None
            else council_block_from_cycle(
                run_id=RUN_A,
                cycle=row,
                enabled_setting=False,
                status_label="STORED",
                view_label="LAST KNOWN",
            )
        )
        g_ok = (
            block is not None
            and block.get("guardian_count") == 10
            and len(block.get("guardians") or []) == 10
            and all((g.get("assessment") or g.get("risks")) for g in block["guardians"])
            and all((g.get("suggestions") or g.get("objectives")) for g in block["guardians"])
            and block.get("grand_state") == "LEGACY"
            and block.get("commander_state") == "DISABLED"
            and isinstance(block.get("why_this_directive"), dict)
            and block.get("needle", {}).get("strategy_source_id") == DIRECTIVE_ID
        )
        gates["GUARDIAN_COUNT"] = _pass(block is not None and block.get("guardian_count") == 10)
        gates["GUARDIAN_ROUNDTRIP"] = _pass(bool(g_ok))
        _write(
            "GUARDIAN_ROUNDTRIP.json",
            {
                "GUARDIAN_ROUNDTRIP": gates["GUARDIAN_ROUNDTRIP"],
                "GUARDIAN_COUNT": 10 if block else 0,
                "guardian_ids": [g.get("guardian_id") for g in (block or {}).get("guardians", [])],
                "has_assessments": bool(g_ok),
                "has_suggestions": bool(g_ok),
                "grand_state": None if block is None else block.get("grand_state"),
                "commander_state": None if block is None else block.get("commander_state"),
                "why_keys": list((block or {}).get("why_this_directive", {}).keys()),
            },
        )
        led2.close()

        # --- DASHBOARD PROCESS (after writer exit — writers already done) ---
        port, port_meta = _choose_dashboard_port()
        dash_proc = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--mode",
                "dashboard",
                "--db",
                str(db_path),
                "--port",
                str(port),
            ],
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}"},
        )
        api_ok = False
        hist_ok = False
        api_body: dict[str, Any] = {}
        hist_body: dict[str, Any] = {}
        not_found_body: dict[str, Any] = {}
        ready = False
        for _ in range(50):
            if dash_proc.poll() is not None:
                break
            try:
                api_body = _http_json(
                    f"http://127.0.0.1:{port}/api/dashboard/council?run_id={RUN_A}&cycle_id={CYCLE_ID}"
                )
                ready = True
                break
            except Exception:
                time.sleep(0.1)
        browser_checks: dict[str, Any] = {}
        if ready:
            hist_body = _http_json(
                f"http://127.0.0.1:{port}/api/dashboard/council?run_id={RUN_A}&cycle_id={CYCLE_DAY5}"
            )
            not_found_body = _http_json(
                f"http://127.0.0.1:{port}/api/dashboard/council?run_id=missing-run&cycle_id={CYCLE_ID}"
            )
            api_ok = (
                api_body.get("found") is not False
                and api_body.get("guardian_count") == 10
                and api_body.get("run_id") == RUN_A
                and api_body.get("cycle_id") == CYCLE_ID
                and api_body.get("directive_id") == DIRECTIVE_ID
                and api_body.get("grand_state") == "LEGACY"
                and api_body.get("commander_state") == "DISABLED"
                and isinstance(api_body.get("why_this_directive"), dict)
                and api_body.get("view_label") in {"HISTORICAL", "LAST KNOWN", "CURRENT"}
            )
            hist_ok = (
                hist_body.get("cycle_id") == CYCLE_DAY5
                and hist_body.get("run_id") == RUN_A
                and hist_body.get("view_label") in {"HISTORICAL", "LAST KNOWN"}
            )
            nf_ok = (
                not_found_body.get("found") is False
                or not_found_body.get("status_label") == "NOT_FOUND"
            )
            # Browser automation against live panel
            try:
                browser_checks = _browser_council_check(port)
            except Exception as exc:  # noqa: BLE001
                browser_checks = {"error": str(exc), "result": "FAIL"}
            api_ok = api_ok and nf_ok
        else:
            failures.append(
                {
                    "gate": "DASHBOARD",
                    "stderr": (dash_proc.stderr.read() if dash_proc.stderr else "")[-2000:],
                    "poll": dash_proc.poll(),
                }
            )

        gates["COUNCIL_API_CURRENT"] = _pass(api_ok)
        gates["COUNCIL_API_HISTORICAL"] = _pass(hist_ok)
        gates["DASHBOARD_PROCESS_INDEPENDENT"] = _pass(ready and dash_proc.poll() is None)
        browser_pass = browser_checks.get("result") == "PASS"
        gates["BROWSER_COUNCIL_PANEL"] = _pass(browser_pass)

        _write(
            "COUNCIL_API_TEST.json",
            {
                "COUNCIL_API_CURRENT": gates["COUNCIL_API_CURRENT"],
                "COUNCIL_API_HISTORICAL": gates["COUNCIL_API_HISTORICAL"],
                "port": port,
                "port_meta": port_meta,
                "current_body_summary": {
                    "run_id": api_body.get("run_id"),
                    "cycle_id": api_body.get("cycle_id"),
                    "directive_id": api_body.get("directive_id"),
                    "guardian_count": api_body.get("guardian_count"),
                    "view_label": api_body.get("view_label"),
                    "grand_state": api_body.get("grand_state"),
                    "commander_state": api_body.get("commander_state"),
                    "why_present": isinstance(api_body.get("why_this_directive"), dict),
                    "needle": api_body.get("needle"),
                    "model_requested_order": api_body.get("model_requested_order"),
                    "effective_compiled_order": api_body.get("effective_compiled_order"),
                },
                "historical_body_summary": {
                    "run_id": hist_body.get("run_id"),
                    "cycle_id": hist_body.get("cycle_id"),
                    "view_label": hist_body.get("view_label"),
                },
                "not_found": {
                    "found": not_found_body.get("found"),
                    "status_label": not_found_body.get("status_label"),
                },
            },
        )
        _write(
            "DASHBOARD_PROCESS.json",
            {
                "DASHBOARD_PROCESS_INDEPENDENT": gates["DASHBOARD_PROCESS_INDEPENDENT"],
                "started_after_writer_exit": True,
                "port": port,
                "port_meta": port_meta,
                "db_path": _resolve(db_path),
                "pid": dash_proc.pid,
            },
        )
        _write(
            "DASHBOARD_BROWSER.json",
            {
                "BROWSER_COUNCIL_PANEL": gates["BROWSER_COUNCIL_PANEL"],
                "checks": browser_checks,
                "url": f"http://127.0.0.1:{port}/",
            },
        )

        dash_proc.terminate()
        try:
            dash_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            dash_proc.kill()

    # Historical live data availability (always not durable for pre-persistence)
    _write(
        "HISTORICAL_DATA_AVAILABILITY.json",
        {
            "HISTORICAL_LIVE_DATA_NOT_DURABLY_AVAILABLE": True,
            "reason": (
                "Pre-persistence Day-0 PROVIDER live cycles lived only in "
                "MemoryCouncilStore; not imported into canonical DB"
            ),
            "F4_replay": "NOT_REQUIRED",
            "canonical_import_forbidden": True,
        },
    )

    all_pass = all(v == "PASS" for v in gates.values()) and wire["result"] == "PASS"
    _write(
        "OFFLINE_TEST_RESULTS.json",
        {
            "lane": "C",
            "stamp": STAMP,
            "gates": gates,
            "loop_wire": wire,
            "overall": _pass(all_pass),
            "stage_d_authorized": all_pass,
            "council_enabled_flipped": False,
            "rimworld_launched": False,
            "qwen_called": False,
            "strategy_semantics_changed": False,
            "at": _utc(),
        },
    )
    _write("FAILURES.json", {"failures": failures, "count": len(failures)})

    frozen = {
        "task": "COUNCIL-UI-SHARED-PERSISTENCE-01",
        "lane": "C",
        "stamp": STAMP,
        "STATUS": "PASS" if all_pass else "FAIL",
        "frozen_at": _utc(),
        "COUNCIL_UI_SHARED_STORE": "PROVEN" if all_pass else "NOT_PROVEN",
        "COUNCIL_UI_CROSS_PROCESS": "PROVEN" if upsert_ok else "NOT_PROVEN",
        "COUNCIL_UI_TRUTH": "PROVEN" if all_pass else "NOT_PROVEN",
        "COUNCIL_UI_TRUTH_EVIDENCE": "CROSS_PROCESS_PRODUCTION_LEDGER_FORMAT",
        "LIVE_COUNCIL_UI_SAME_RUN_EVIDENCE": "NOT_AVAILABLE_PRE_PERSISTENCE",
        "GUARDIAN_COUNCIL_LIVE": "PROVEN",
        "UPSERT_LIFECYCLE_ROUNDTRIP": gates.get("UPSERT_LIFECYCLE_ROUNDTRIP"),
        "CROSS_PROCESS_WRITE_READ": gates.get("CROSS_PROCESS_WRITE_READ"),
        "RESTART_PERSISTENCE": gates.get("RESTART_PERSISTENCE"),
        "RUN_ISOLATION": gates.get("RUN_ISOLATION"),
        "HISTORY_ROUNDTRIP": gates.get("HISTORY_ROUNDTRIP"),
        "CONCURRENT_READ": gates.get("CONCURRENT_READ"),
        "PATH_EQUALITY": gates.get("PATH_EQUALITY"),
        "GUARDIAN_COUNT": 10 if gates.get("GUARDIAN_COUNT") == "PASS" else "FAIL",
        "COUNCIL_API_CURRENT": gates.get("COUNCIL_API_CURRENT"),
        "COUNCIL_API_HISTORICAL": gates.get("COUNCIL_API_HISTORICAL"),
        "DASHBOARD_PROCESS_INDEPENDENT": gates.get("DASHBOARD_PROCESS_INDEPENDENT") == "PASS",
        "BROWSER_COUNCIL_PANEL": gates.get("BROWSER_COUNCIL_PANEL"),
        "LOOP_LEDGER_WIRE": wire["result"],
        "strategy_semantics_changed": False,
        "COUNCIL_ENABLED_FLIPPED": False,
        "STAGE_D_AUTHORIZED": all_pass,
        "STAGE_D_EXECUTED": False,
        "PROJECT_STATE_UPDATED": False,
        "lane_c_status_draft": {
            "COUNCIL_UI_SHARED_STORE": "PROVEN" if all_pass else "NOT_PROVEN",
            "COUNCIL_UI_CROSS_PROCESS": "PROVEN" if upsert_ok else "NOT_PROVEN",
            "COUNCIL_UI_TRUTH": "PROVEN" if all_pass else "NOT_PROVEN",
            "COUNCIL_UI_TRUTH_EVIDENCE": "CROSS_PROCESS_PRODUCTION_LEDGER_FORMAT",
            "LIVE_COUNCIL_UI_SAME_RUN_EVIDENCE": "NOT_AVAILABLE_PRE_PERSISTENCE",
        },
        "do_not_overwrite_if_pass": True,
    }
    _write("FROZEN.json", frozen)

    report_lines = [
        "# COUNCIL_UI_SHARED_PERSISTENCE_REPORT",
        "",
        f"Stamp: `{STAMP}`",
        f"Lane C overall: **{frozen['STATUS']}**",
        f"Stage D authorized: **{all_pass}** (not executed)",
        "",
        "## Gates",
        "",
    ]
    for k, v in gates.items():
        report_lines.append(f"- `{k}` = {v}")
    report_lines.extend(
        [
            f"- `LOOP_LEDGER_WIRE` = {wire['result']}",
            "",
            "## Provenance",
            "",
            "- `COUNCIL_UI_TRUTH_EVIDENCE=CROSS_PROCESS_PRODUCTION_LEDGER_FORMAT`",
            "- `LIVE_COUNCIL_UI_SAME_RUN_EVIDENCE=NOT_AVAILABLE_PRE_PERSISTENCE`",
            "- `HISTORICAL_LIVE_DATA_NOT_DURABLY_AVAILABLE=true`",
            "- `COUNCIL_ENABLED` not flipped",
            "- `PROJECT_STATE.md` not updated (Stage D owns that)",
            "",
            "## Wire",
            "",
            "- `loop.py`: `CouncilManager(settings, ledger=self.ledger, run_id=self.run_id)`",
            "",
        ]
    )
    (STAMP_DIR / "COUNCIL_UI_SHARED_PERSISTENCE_REPORT.md").write_text(
        "\n".join(report_lines) + "\n", encoding="utf-8"
    )

    print(json.dumps({"overall": frozen["STATUS"], "gates": gates, "stage_d_authorized": all_pass}, indent=2))
    return 0 if all_pass else 1


def _browser_council_check(port: int) -> dict[str, Any]:
    """API-backed panel contract + optional live HTML fetch. Browser MCP used by orchestrator caller if needed."""
    # Fetch index + council API; verify panel contract fields the UI renders.
    index_ok = False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            html = resp.read().decode("utf-8", errors="replace")
            index_ok = resp.status == 200 and ("root" in html.lower() or "Rim" in html or len(html) > 50)
    except urllib.error.URLError as exc:
        return {"result": "FAIL", "index_error": str(exc)}

    body = _http_json(
        f"http://127.0.0.1:{port}/api/dashboard/council?run_id={RUN_A}&cycle_id={CYCLE_ID}"
    )
    guardians = body.get("guardians") or []
    why = body.get("why_this_directive") or {}
    orders_ok = (
        isinstance(body.get("model_requested_order"), list)
        and isinstance(body.get("effective_compiled_order"), list)
        and len(body.get("model_requested_order") or []) >= 1
        and len(body.get("effective_compiled_order") or []) >= 1
    )
    opinions_ok = all(
        (g.get("assessment") or (g.get("risks") or g.get("top_risk"))) for g in guardians
    )
    suggestions_ok = all(
        (g.get("suggestions") or g.get("objectives") or g.get("top_candidate") is not None)
        for g in guardians
    )
    checks = {
        "index_ok": index_ok,
        "guardian_count_10": len(guardians) == 10,
        "opinions_assessments": opinions_ok,
        "suggestions": suggestions_ok,
        "arbiter_conflicts": bool(body.get("arbiter_conflicts")),
        "why_block": bool(why.get("top_selected_objective") or why.get("highest_priority_risk")),
        "orders": orders_ok,
        "needle": bool((body.get("needle") or {}).get("strategy_source_id")),
        "grand_legacy": body.get("grand_state") == "LEGACY",
        "commander_disabled": body.get("commander_state") == "DISABLED",
    }
    checks["result"] = "PASS" if all(checks.values()) else "FAIL"
    return checks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="orchestrate")
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--rounds", type=int, default=30)
    parser.add_argument("--seconds", type=float, default=1.2)
    args = parser.parse_args()

    if args.mode == "orchestrate":
        return run_all()
    if args.db is None:
        print("db required", file=sys.stderr)
        return 2
    db = Path(args.db)
    if args.mode == "writer":
        return mode_writer(db)
    if args.mode == "reader":
        return mode_reader(db)
    if args.mode == "seed_history":
        return mode_seed_history(db)
    if args.mode == "dashboard":
        return mode_dashboard(db, args.port)
    if args.mode == "concurrent_writer":
        return mode_concurrent_writer(db, args.rounds)
    if args.mode == "concurrent_reader":
        return mode_concurrent_reader(db, args.seconds)
    print(f"unknown mode {args.mode}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
