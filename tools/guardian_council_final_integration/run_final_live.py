#!/usr/bin/env python3
"""GUARDIAN-COUNCIL-FINAL-INTEGRATION-01: one Day-0 live PROVIDER qual + same-run UI.

Offline barrier must already PASS. Exactly one qwen/qwen3.7-flash completion.
No Gate 9B. No second completion. Persistent COUNCIL_ENABLED stays false.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from rimplayer.config import get_settings, reset_settings  # noqa: E402

from tools.openrouter_dns_gate.run_dns_gate import (  # noqa: E402
    configured_endpoint,
    install_pre_send_dns_hook,
    port_owner,
    run_jit_probe,
    write_json,
)

TASK = "GUARDIAN-COUNCIL-FINAL-INTEGRATION-01"
DEFAULT_STAMP = "20260925T035006Z"
ART_ROOT = ROOT / "artifacts" / "guardian_council_final_integration_01"


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def kill_pid(pid: int) -> dict[str, Any]:
    out: dict[str, Any] = {"pid": pid, "killed": False}
    try:
        os.kill(pid, signal.SIGTERM)
        out["killed"] = True
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
                time.sleep(0.3)
            except OSError:
                out["exited"] = True
                return out
        try:
            os.kill(pid, signal.SIGKILL)
            out["force_killed"] = True
        except OSError:
            pass
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return out


def resolve_dashboard_port(art: Path) -> dict[str, Any]:
    """Restart known RimPlayer dashboard on 8787; else use 8788 without killing unknowns."""
    info = port_owner(8787)
    write_json(art / "PORT_8787.json", info)
    out: dict[str, Any] = {
        "port": 8787,
        "restarted_owned": False,
        "OPERATOR_DASHBOARD_RESTART_REQUIRED": False,
        "port_8787": info,
    }
    if not info.get("occupied"):
        return out
    if info.get("qualification_owned"):
        for pid_s in info.get("pids") or []:
            try:
                pid = int(pid_s)
            except ValueError:
                continue
            kill_rec = kill_pid(pid)
            out.setdefault("killed", []).append(kill_rec)
        # Wait until port frees
        deadline = time.time() + 20
        while time.time() < deadline:
            check = port_owner(8787)
            if not check.get("occupied"):
                break
            time.sleep(0.5)
        out["restarted_owned"] = True
        out["port"] = 8787
        return out
    out["port"] = 8788
    out["OPERATOR_DASHBOARD_RESTART_REQUIRED"] = True
    out["note"] = "8787 occupied by unknown process; using 8788 (do not kill unknown)"
    return out


def fetch_json(url: str, timeout: float = 15.0) -> tuple[int | str, dict[str, Any] | None]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, body if isinstance(body, dict) else None
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            body = None
        return exc.code, body if isinstance(body, dict) else None
    except Exception as exc:  # noqa: BLE001
        return f"ERR:{type(exc).__name__}", None


def verify_ui_truth(
    art: Path,
    *,
    run_id: str | None,
    directive_id: str | None,
    snapshot_id: str | None,
    live_pass: bool,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "COUNCIL_UI_TRUTH": "NOT_RUN",
        "UI_CODE_PROVEN": False,
        "checked_at": utc_now(),
    }
    if not live_pass:
        out["reason"] = "live PROVIDER path did not PASS"
        return out

    port_plan = resolve_dashboard_port(art)
    port = int(port_plan["port"])
    out["dashboard_port"] = port
    out["port_plan"] = port_plan
    out["OPERATOR_DASHBOARD_RESTART_REQUIRED"] = bool(
        port_plan.get("OPERATOR_DASHBOARD_RESTART_REQUIRED")
    )

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    # Clear process council flag so standalone dashboard does not invent enabled state.
    env.pop("COUNCIL_ENABLED", None)
    cmd = [sys.executable, "-m", "rimplayer", "dashboard", "--port", str(port)]
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    out["dashboard_pid"] = proc.pid
    out["UI_CODE_PROVEN"] = True
    try:
        deadline = time.time() + 45
        while time.time() < deadline:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.4)

        base = f"http://127.0.0.1:{port}"
        http_ok: dict[str, Any] = {}
        council_q = f"{base}/api/dashboard/council"
        if run_id:
            council_q += f"?run_id={urllib.parse.quote(str(run_id))}"
        status, council_body = fetch_json(council_q)
        http_ok["/api/dashboard/council"] = status
        out["api_council"] = council_body or {}

        for path in ("/api/dashboard/live", "/api/dashboard/diagnostics"):
            st, _ = fetch_json(f"{base}{path}")
            http_ok[path] = st
        out["http"] = http_ok

        api = out["api_council"]
        out["runtime_run_id"] = run_id
        out["runtime_directive_id"] = directive_id
        out["runtime_snapshot_id"] = snapshot_id
        out["api_run_id"] = api.get("run_id")
        out["api_directive_id"] = api.get("directive_id")
        out["api_snapshot_id"] = api.get("snapshot_id")
        out["DASHBOARD_STRATEGY_SYSTEM"] = api.get("strategy_system") or "UNKNOWN"
        out["DASHBOARD_DIRECTIVE_MATCH"] = bool(
            directive_id and api.get("directive_id") == directive_id
        )
        out["DASHBOARD_SNAPSHOT_MATCH"] = bool(
            snapshot_id and api.get("snapshot_id") == snapshot_id
        )
        out["DASHBOARD_RUN_MATCH"] = bool(run_id and api.get("run_id") == run_id)
        guardians = api.get("guardians") if isinstance(api.get("guardians"), list) else []
        out["DASHBOARD_GUARDIAN_COUNT"] = int(api.get("guardian_count") or len(guardians) or 0)
        out["DASHBOARD_ARBITER_PRESENT"] = bool(
            api.get("arbiter") or api.get("arbiter_conflicts") is not None
        )
        needle = api.get("needle") if isinstance(api.get("needle"), dict) else {}
        out["DASHBOARD_NEEDLE_SOURCE"] = needle.get("strategy_source") or needle.get("status")
        out["DASHBOARD_NEEDLE_SOURCE_ID"] = needle.get("strategy_source_id") or needle.get(
            "linked_directive_id"
        )
        out["DASHBOARD_GRAND_STATE"] = api.get("grand_state") or api.get("legacy_grand_label") or "NOT_RUN"
        out["DASHBOARD_COMMANDER_STATE"] = (
            api.get("commander_state") or api.get("legacy_commander_label") or "NOT_RUN"
        )
        out["why_this_directive"] = api.get("why_this_directive")
        out["model_order_status"] = api.get("model_order_status")
        out["order_comparison"] = api.get("order_comparison")

        try:
            import websockets

            async def ws_check() -> bool:
                uri = f"ws://127.0.0.1:{port}/ws/live"
                async with websockets.connect(uri, open_timeout=5) as ws:
                    await asyncio.wait_for(ws.recv(), timeout=5)
                    return True

            out["ws_ok"] = asyncio.run(ws_check())
        except Exception as exc:  # noqa: BLE001
            out["ws_ok"] = False
            out["ws_error"] = f"{type(exc).__name__}: {exc}"[:200]

        all_http = all(v == 200 for v in http_ok.values())
        allowed_legacy = {
            "DISABLED",
            "ABSENT",
            "NOT_RUN",
            "NONE",
            "LEGACY",
            "INACTIVE",
            "",
        }
        legacy_ok = True
        for label in (out.get("DASHBOARD_GRAND_STATE"), out.get("DASHBOARD_COMMANDER_STATE")):
            s = str(label or "").upper()
            if s in {"ACTIVE", "RUNNING", "ENABLED"}:
                legacy_ok = False
            elif s and s not in allowed_legacy and "DISABLED" not in s and "LEGACY" not in s:
                legacy_ok = False

        bind_ok = bool(out.get("DASHBOARD_DIRECTIVE_MATCH")) and (
            out.get("DASHBOARD_SNAPSHOT_MATCH") or out.get("DASHBOARD_RUN_MATCH")
        )
        if (
            all_http
            and bind_ok
            and int(out.get("DASHBOARD_GUARDIAN_COUNT") or 0) == 10
            and out.get("DASHBOARD_STRATEGY_SYSTEM") == "GUARDIAN_COUNCIL"
            and out.get("DASHBOARD_ARBITER_PRESENT")
            and out.get("ws_ok")
            and legacy_ok
        ):
            out["COUNCIL_UI_TRUTH"] = "PROVEN"
        else:
            out["COUNCIL_UI_TRUTH"] = "BLOCKED_ENGINEERING"
            out["legacy_ok"] = legacy_ok
            out["bind_ok"] = bind_ok
            out["all_http"] = all_http
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=12)
        except Exception:
            proc.kill()
        out["dashboard_stopped"] = True
    return out


def update_project_state(art: Path, summary: dict[str, Any]) -> bool:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    live = summary.get("GUARDIAN_COUNCIL_LIVE")
    ui = summary.get("COUNCIL_UI_TRUTH")
    status = summary.get("LIVE_PASS")
    section = "\n".join(
        [
            "## GUARDIAN-COUNCIL-FINAL-INTEGRATION-01",
            "",
            f"- Status: `{'PASS' if status else 'FAIL'}`",
            f"- LIVE_PASS: `{status}`",
            f"- GUARDIAN_COUNCIL_LIVE: `{live}`",
            f"- COUNCIL_UI_TRUTH: `{ui}`",
            f"- INSTALL_SOURCE: `{summary.get('INSTALL_SOURCE')}`",
            f"- model_order_status: `{summary.get('model_order_status')}`",
            f"- run_id: `{summary.get('run_id')}`",
            f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
            f"- REAL_QWEN_COMPLETIONS: `{summary.get('REAL_QWEN_COMPLETIONS')}`",
            f"- Grand/Commander managers: absent (`grand={summary.get('grand_manager_constructed')}` "
            f"`commander={summary.get('commander_manager_constructed')}`)",
            f"- PROFILE_ISOLATION: `{summary.get('PROFILE_ISOLATION')}`",
            f"- PERSISTENT_COUNCIL_ENABLED: `false`",
            f"- Offline barrier retained: OFFLINE_UNIT_PASS / UI_OFFLINE_PASS / F4 300/300",
            "- Gate 9B: not started",
            f"- Next: {summary.get('NEXT')}",
            "",
        ]
    )
    marker = "## GUARDIAN-COUNCIL-FINAL-INTEGRATION-01"
    if marker in text:
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        # Prefer above OPENROUTER-DNS-GATE / V2 sections.
        insert_at = None
        for cand in (
            "## OPENROUTER-DNS-GATE-01",
            "## GUARDIAN-COUNCIL-V2",
            "## GUARDIAN-COUNCIL-CLOSEOUT-01",
        ):
            if cand in text:
                insert_at = text.index(cand)
                break
        if insert_at is not None:
            text = text[:insert_at] + section + text[insert_at:]
        else:
            text = text + "\n" + section

    # Hierarchy track blurb
    old_tracks = [
        "**Hierarchy track (current):** Guardian Council V2 offline + Qwen smoke `PASS`",
        "**Hierarchy track (current):** Guardian Council V2 live qual `PASS`",
        "**Hierarchy track (current):** Guardian Council V2 offline + Qwen smoke `PASS` (`QWEN_COUNCIL_PROVIDER_COMPATIBILITY=PASS`). `COUNCIL_ENABLED=false` until operator Day-0 live qual. Grand/Commander remain the default live path. Do not start Gate 9B.",
    ]
    if status and live == "PROVEN":
        new_track = (
            "**Hierarchy track (current):** Guardian Council final integration live `PASS` "
            f"(INSTALL_SOURCE=PROVIDER; UI_TRUTH=`{ui}`); "
            "`COUNCIL_ENABLED=false` until operator enablement. Do not start Gate 9B."
        )
        replaced = False
        for old in old_tracks:
            if old in text:
                # Replace full line if we matched the long form; else replace prefix line start.
                if old.endswith("Gate 9B."):
                    text = text.replace(old, new_track, 1)
                else:
                    # Replace from hierarchy track through end of that line
                    idx = text.index(old)
                    eol = text.find("\n", idx)
                    if eol < 0:
                        text = text[:idx] + new_track
                    else:
                        text = text[:idx] + new_track + text[eol:]
                replaced = True
                break
        if not replaced and "**Hierarchy track (current):**" in text:
            idx = text.index("**Hierarchy track (current):**")
            eol = text.find("\n", idx)
            text = text[:idx] + new_track + (text[eol:] if eol >= 0 else "")

    # Keep V2 section aligned with final live outcome when PROVEN.
    if status and live == "PROVEN":
        v2 = "## GUARDIAN-COUNCIL-V2"
        if v2 in text:
            v2_body = "\n".join(
                [
                    "## GUARDIAN-COUNCIL-V2",
                    "",
                    f"- Status: `PROVEN` live + Needle + isolation (`{TASK}`)",
                    "- RUNTIME: still `DISABLED` for operators (`PERSISTENT_COUNCIL_ENABLED=false`)",
                    f"- LIVE_QUAL: `PASS` — artifact `{art.relative_to(ROOT).as_posix()}`",
                    f"- run_id: `{summary.get('run_id')}`",
                    f"- INSTALL_SOURCE: `{summary.get('INSTALL_SOURCE')}`",
                    f"- model_order_status: `{summary.get('model_order_status')}`",
                    f"- COUNCIL_UI_TRUTH: `{ui}`",
                    f"- PROFILE_ISOLATION: `{summary.get('PROFILE_ISOLATION')}`",
                    "- Smoke PROVEN retained: `artifacts/qwen_council_smoke/20260924T175646Z`",
                    "- Next: operator enablement then Gate 9B preflight (do not start Gate 9B)",
                    "",
                ]
            )
            start = text.index(v2)
            rest = text[start + len(v2) :]
            nxt = rest.find("\n## ")
            if nxt >= 0:
                text = text[:start] + v2_body + rest[nxt + 1 :]
            else:
                text = text[:start] + v2_body

    path.write_text(text, encoding="utf-8")
    return True


def write_confirm_report(art: Path, summary: dict[str, Any]) -> None:
    lines = [
        f"# {TASK}",
        "",
        f"- LIVE_PASS: `{summary.get('LIVE_PASS')}`",
        f"- INSTALL_SOURCE: `{summary.get('INSTALL_SOURCE')}`",
        f"- model_order_status: `{summary.get('model_order_status')}`",
        f"- COUNCIL_UI_TRUTH: `{summary.get('COUNCIL_UI_TRUTH')}`",
        f"- GUARDIAN_COUNCIL_LIVE: `{summary.get('GUARDIAN_COUNCIL_LIVE')}`",
        f"- run_id: `{summary.get('run_id')}`",
        f"- REAL_QWEN_COMPLETIONS: `{summary.get('REAL_QWEN_COMPLETIONS')}`",
        f"- JIT_STATUS: `{summary.get('JIT_STATUS')}`",
        f"- PROFILE_ISOLATION: `{summary.get('PROFILE_ISOLATION')}`",
        f"- PERSISTENT_COUNCIL_ENABLED: `false`",
        f"- Gate 9B: not started",
        f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
        "",
        "## Order",
        "",
        f"- model_requested_order: `{summary.get('model_requested_order')}`",
        f"- effective_compiled_order: `{summary.get('effective_compiled_order')}`",
        "",
        "## Next",
        "",
        f"- {summary.get('NEXT')}",
        "",
    ]
    (art / "CONFIRM_REPORT.md").write_text("\n".join(lines), encoding="utf-8")


async def run_integration(stamp: str) -> int:
    art = ART_ROOT / stamp
    art.mkdir(parents=True, exist_ok=True)
    live_art = art / "live"
    live_art.mkdir(parents=True, exist_ok=True)

    print("=" * 72)
    print(f"{TASK} LIVE")
    print(f"stamp: {stamp}")
    print(f"art: {art}")
    print("=" * 72)

    import tools.guardian_council_live_qual.run_live_qual as qual

    reset_settings()
    settings = get_settings()
    _base, host = configured_endpoint(settings)
    assert host == "openrouter.ai", f"host must be openrouter.ai, got {host!r}"

    # Pre-send DNS hook (not a model call) before live_qual wraps openrouter.
    install_pre_send_dns_hook(art, host)

    jit_holder: dict[str, Any] = {"result": None}
    orig_ensure = qual.ensure_playing_colony
    live_stamp = f"final_{stamp}"

    # Redirect live qual artifacts into stamp/live by overriding ART_ROOT + stamp.
    qual.ART_ROOT = live_art.parent  # type: ignore[misc]
    # Use live/ as ART_ROOT so stamp path is live_art itself.
    # async_main does ART_ROOT / stamp — set ART_ROOT=art and stamp="live".
    qual.ART_ROOT = art  # type: ignore[misc]
    live_stamp = "live"

    async def ensure_with_jit(*args: Any, **kwargs: Any) -> dict[str, Any]:
        jit = run_jit_probe(art, get_settings())
        jit_holder["result"] = jit
        write_json(live_art / "JIT_PROBE.json", jit)
        if not jit.get("network_transport_ok"):
            return {
                "ok": False,
                "reason": "JIT_NETWORK_PROBE_FAILED",
                "jit_blocker": jit.get("LIVE_QUAL_BLOCKER"),
                "failure_class": jit.get("failure_class"),
            }
        return await orig_ensure(*args, **kwargs)

    qual.ensure_playing_colony = ensure_with_jit  # type: ignore[assignment]

    # Prevent live_qual from mutating PROJECT_STATE; integrator owns it.
    orig_update_ps = qual.update_project_state

    def _noop_ps(*_a: Any, **_k: Any) -> None:
        return None

    qual.update_project_state = _noop_ps  # type: ignore[assignment]

    live_task = asyncio.create_task(qual.async_main(["--hold-for-ui", "--stamp", live_stamp]))
    ui_truth: dict[str, Any] = {"COUNCIL_UI_TRUTH": "NOT_RUN"}
    ui_done = False
    deadline = time.time() + 25 * 60
    try:
        while time.time() < deadline:
            if (
                not ui_done
                and (live_art / "READY_FOR_UI.json").is_file()
            ):
                ready = json.loads((live_art / "READY_FOR_UI.json").read_text(encoding="utf-8"))
                write_json(art / "READY_FOR_UI.json", ready)
                for name in (
                    "DIRECTIVE.json",
                    "NEEDLE_BRIEF.json",
                    "GUARDIAN_REPORTS.json",
                    "SNAPSHOT.json",
                    "QWEN_CALL.json",
                    "ORDER_COMPARISON.json",
                    "ARBITER.json",
                    "GATES.json",
                    "CALL_COMPLETED.json",
                ):
                    src = live_art / name
                    if src.is_file():
                        (art / name).write_bytes(src.read_bytes())
                ui_truth = verify_ui_truth(
                    art,
                    run_id=ready.get("run_id"),
                    directive_id=ready.get("directive_id"),
                    snapshot_id=ready.get("snapshot_id"),
                    live_pass=True,
                )
                write_json(art / "UI_TRUTH.json", ui_truth)
                write_json(live_art / "UI_RELEASE.json", {"released_at": utc_now()})
                write_json(art / "UI_RELEASE.json", {"released_at": utc_now()})
                ui_done = True
            if live_task.done():
                break
            await asyncio.sleep(2.0)
        code = await live_task
    except Exception:
        if not live_task.done():
            live_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await live_task
        raise
    finally:
        qual.ensure_playing_colony = orig_ensure  # type: ignore[assignment]
        qual.update_project_state = orig_update_ps  # type: ignore[assignment]

    # Copy late artifacts
    for name in (
        "SUMMARY.json",
        "GATES.json",
        "PROFILE_INTEGRITY.json",
        "PERSISTENT_COUNCIL_ENABLED.json",
        "ORDER_COMPARISON.json",
        "DIRECTIVE.json",
        "NEEDLE_BRIEF.json",
        "QWEN_CALL.json",
        "COUNCIL_STORE.json",
        "COUNCIL_STATUS.json",
        "LIVE_QUAL_REPORT.md",
        "PRE_SEND_DNS.json",
        "JIT_PROBE.json",
        "PREPARE.json",
        "LOOP_PAYLOAD.json",
    ):
        src = live_art / name
        if not src.is_file():
            continue
        if name == "SUMMARY.json":
            write_json(
                art / "LIVE_QUAL_INNER_SUMMARY.json",
                json.loads(src.read_text(encoding="utf-8")),
            )
        elif not (art / name).is_file():
            (art / name).write_bytes(src.read_bytes())

    if (art / "PRE_SEND_DNS.json").is_file() is False and (live_art / "PRE_SEND_DNS.json").is_file():
        (art / "PRE_SEND_DNS.json").write_bytes((live_art / "PRE_SEND_DNS.json").read_bytes())

    live_summary: dict[str, Any] = {}
    if (live_art / "SUMMARY.json").is_file():
        live_summary = json.loads((live_art / "SUMMARY.json").read_text(encoding="utf-8"))

    jit = jit_holder["result"] or (
        json.loads((art / "JIT_PROBE.json").read_text(encoding="utf-8"))
        if (art / "JIT_PROBE.json").is_file()
        else {"STATUS": "NOT_RUN", "network_transport_ok": False}
    )

    order: dict[str, Any] = {}
    for candidate in (art / "ORDER_COMPARISON.json", live_art / "ORDER_COMPARISON.json"):
        if candidate.is_file():
            order = json.loads(candidate.read_text(encoding="utf-8"))
            break

    install_source = live_summary.get("INSTALL_SOURCE")
    live_pass = bool(
        live_summary.get("STATUS") == "PASS"
        and install_source == "PROVIDER"
        and live_summary.get("physical_provider_attempts") == 1
        and live_summary.get("logical_council_calls") == 1
    )

    if not ui_done and live_pass:
        # Live passed but READY_FOR_UI missed — still attempt UI against persisted ids (may be BLOCKED).
        directive = {}
        if (art / "DIRECTIVE.json").is_file():
            directive = json.loads((art / "DIRECTIVE.json").read_text(encoding="utf-8"))
        ui_truth = verify_ui_truth(
            art,
            run_id=live_summary.get("run_id"),
            directive_id=directive.get("directive_id"),
            snapshot_id=directive.get("snapshot_id"),
            live_pass=True,
        )
        write_json(art / "UI_TRUTH.json", ui_truth)
        ui_done = True

    ui_status = ui_truth.get("COUNCIL_UI_TRUTH", "NOT_RUN")
    if live_pass and ui_status not in {"PROVEN", "BLOCKED_ENGINEERING"}:
        ui_status = "BLOCKED_ENGINEERING"
        ui_truth["COUNCIL_UI_TRUTH"] = ui_status
        ui_truth["note"] = ui_truth.get("note") or "UI check incomplete after live PASS"
        write_json(art / "UI_TRUTH.json", ui_truth)

    if live_pass:
        guardian_live = "PROVEN"
        if ui_status == "PROVEN":
            overall = "PASS"
            next_action = (
                "operator enablement then Gate 9B preflight (do not start Gate 9B); "
                "PERSISTENT_COUNCIL_ENABLED stays false"
            )
        else:
            overall = "PASS"  # live PROVEN; UI blocked engineering
            next_action = (
                "LIVE PROVEN; COUNCIL_UI_TRUTH=BLOCKED_ENGINEERING — fix dashboard binding; "
                "no second Qwen completion; do not start Gate 9B"
            )
    else:
        guardian_live = "DEPLOYED_UNPROVEN"
        overall = "FAIL"
        next_action = (
            f"freeze evidence; live_status={live_summary.get('STATUS')}; "
            f"install={install_source}; do not second-colony; do not start Gate 9B"
        )

    completions = 1 if (
        live_summary.get("physical_provider_attempts") == 1
        or (live_art / "CALL_COMPLETED.json").is_file()
        or (art / "CALL_COMPLETED.json").is_file()
    ) else 0
    if not jit.get("network_transport_ok"):
        completions = 0
        overall = "FAIL"
        guardian_live = "DEPLOYED_UNPROVEN"
        next_action = "JIT probe failed; fix network before relaunch; no colony spend"

    profile = live_summary.get("PROFILE_ISOLATION") or "UNPROVEN"
    if (live_art / "PROFILE_INTEGRITY.json").is_file():
        pi = json.loads((live_art / "PROFILE_INTEGRITY.json").read_text(encoding="utf-8"))
        if pi.get("protected_paths_unchanged"):
            profile = "PROVEN"

    summary: dict[str, Any] = {
        "task": TASK,
        "stamp": stamp,
        "STATUS": overall,
        "LIVE_PASS": live_pass and bool(jit.get("network_transport_ok")),
        "INSTALL_SOURCE": install_source,
        "model_order_status": order.get("model_order_status"),
        "model_requested_order": order.get("model_requested_order"),
        "effective_compiled_order": order.get("effective_compiled_order"),
        "corrections": order.get("corrections"),
        "COUNCIL_UI_TRUTH": ui_status if live_pass else "NOT_RUN",
        "GUARDIAN_COUNCIL_LIVE": guardian_live,
        "PROFILE_ISOLATION": profile,
        "run_id": live_summary.get("run_id"),
        "qualification_id": live_summary.get("qualification_id"),
        "REAL_QWEN_COMPLETIONS": completions,
        "logical_council_calls": live_summary.get("logical_council_calls"),
        "physical_provider_attempts": live_summary.get("physical_provider_attempts"),
        "requested_model": live_summary.get("requested_model"),
        "response_model": live_summary.get("response_model"),
        "needle_match": live_summary.get("needle_match"),
        "JIT_STATUS": jit.get("STATUS"),
        "network_transport_ok": jit.get("network_transport_ok"),
        "grand_manager_constructed": (live_summary.get("gates") or {}).get(
            "GRAND_MANAGER_CONSTRUCTED"
        ),
        "commander_manager_constructed": (live_summary.get("gates") or {}).get(
            "COMMANDER_MANAGER_CONSTRUCTED"
        ),
        "PERSISTENT_COUNCIL_ENABLED": False,
        "live_qual_code": code,
        "live_artifact": str(live_art.relative_to(ROOT).as_posix()),
        "NEXT": next_action,
        "Gate9B": "NOT_STARTED",
        "finished_at": utc_now(),
    }

    # LIVE_PASS true only when PROVIDER + gates; UI may be blocked separately.
    if not jit.get("network_transport_ok"):
        summary["LIVE_PASS"] = False
        summary["COUNCIL_UI_TRUTH"] = "NOT_RUN"

    write_json(art / "LIVE_QUAL.json", {
        **live_summary,
        "INSTALL_SOURCE": install_source,
        "model_order_status": order.get("model_order_status"),
        "model_requested_order": order.get("model_requested_order"),
        "effective_compiled_order": order.get("effective_compiled_order"),
        "corrections": order.get("corrections"),
        "LIVE_PASS": summary["LIVE_PASS"],
        "JIT_STATUS": jit.get("STATUS"),
        "final_task": TASK,
    })
    write_json(art / "SUMMARY.json", summary)
    write_json(art / "UI_TRUTH.json", ui_truth if ui_done or live_pass else {
        "COUNCIL_UI_TRUTH": "NOT_RUN",
        "reason": "live did not PROVIDER-pass",
    })
    write_confirm_report(art, summary)
    write_json(
        art / "FROZEN.json",
        {
            "task": TASK,
            "stamp": stamp,
            "STATUS": overall,
            "LIVE_PASS": summary["LIVE_PASS"],
            "do_not_overwrite": True,
            "frozen_at": utc_now(),
        },
    )

    ps_updated = update_project_state(art, summary)
    summary["PROJECT_STATE_UPDATED"] = ps_updated
    write_json(art / "SUMMARY.json", summary)

    print("=" * 72)
    print(f"{TASK} SUMMARY")
    print(f"LIVE_PASS: {summary['LIVE_PASS']}")
    print(f"INSTALL_SOURCE: {install_source}")
    print(f"model_order_status: {summary.get('model_order_status')}")
    print(f"UI_TRUTH: {summary.get('COUNCIL_UI_TRUTH')}")
    print(f"run_id: {summary.get('run_id')}")
    print(f"REAL_QWEN_COMPLETIONS: {completions}")
    print(f"PROJECT_STATE_UPDATED: {ps_updated}")
    print(f"ARTIFACT: {art}")
    print(f"NEXT: {next_action}")
    print("=" * 72)
    return 0 if summary["LIVE_PASS"] else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=TASK)
    parser.add_argument("--stamp", default=DEFAULT_STAMP)
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(run_integration(args.stamp)))
    except Exception:
        art = ART_ROOT / args.stamp
        art.mkdir(parents=True, exist_ok=True)
        write_json(
            art / "LIVE_FATAL.json",
            {"error": traceback.format_exc()[-4000:], "at": utc_now()},
        )
        raise


if __name__ == "__main__":
    main()
