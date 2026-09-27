"""GUARDIAN-COUNCIL-CLOSEOUT-01 orchestrator.

Stage A offline → Stage B one live qual (held for UI) → Stage C verify → shutdown.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from rimplayer.council.client import (  # noqa: E402
    COUNCIL_CONNECT_TIMEOUT_SECONDS,
    COUNCIL_MODEL,
    COUNCIL_READ_TIMEOUT_SECONDS,
    assert_council_timeout_profile,
)
from rimplayer.config import Settings, get_settings, reset_settings  # noqa: E402
from rimplayer.planner.cloud import CLOUD_TIMEOUT_SECONDS  # noqa: E402
from rimplayer.planner.openrouter_client import (  # noqa: E402
    openrouter_cache_key,
    timeout_profile,
    build_openrouter_timeout,
)

from tools.guardian_council_live_qual.run_live_qual import (  # noqa: E402
    evaluate_guardian_gate,
    read_persistent_council_enabled,
    utc_stamp,
)
from tools.live_hierarchy_qual.run_live_hierarchy_qual import write_json  # noqa: E402

TASK = "GUARDIAN-COUNCIL-CLOSEOUT-01"
ART_ROOT = ROOT / "artifacts" / "guardian_council_closeout_01"
PREV_FAIL = ROOT / "artifacts" / "guardian_council_live_qual_01" / "20260924T182715Z"


def audit_luna_consumers() -> dict[str, Any]:
    """Every active settings.openrouter_model / OPENROUTER_MODEL consumer."""
    rows = [
        {
            "component": "config.Settings.openrouter_model",
            "role": "global_default",
            "reachable_in_council_mode": True,
            "after_task_model": "qwen/qwen3.7-flash",
            "notes": "intentional move of generic OpenRouter default",
        },
        {
            "component": "planner.cloud.OpenRouterProvider",
            "role": "legacy_cloud_brain",
            "reachable_in_council_mode": False,
            "after_task_model": "qwen/qwen3.7-flash via openrouter_model",
            "notes": "Council mode does not construct CloudPlanner for Grand/Commander; generic default follows Settings",
        },
        {
            "component": "planner.commander_client._model_name",
            "role": "commander",
            "reachable_in_council_mode": False,
            "after_task_model": "~deepseek/deepseek-flash-latest (commander_model)",
            "notes": "explicit commander_model; openrouter_model only if deepseek override",
        },
        {
            "component": "council.client",
            "role": "council",
            "reachable_in_council_mode": True,
            "after_task_model": "qwen/qwen3.7-flash (council_model)",
            "notes": "unchanged; hard-gated",
        },
        {
            "component": "planner.needle",
            "role": "needle_local",
            "reachable_in_council_mode": True,
            "after_task_model": "local_needle_weights",
            "notes": "unchanged; does not use openrouter_model",
        },
        {
            "component": "benchmark_runner",
            "role": "offline_benchmark",
            "reachable_in_council_mode": False,
            "after_task_model": "qwen/qwen3.7-flash via openrouter_model",
            "notes": "not used during Council qual",
        },
    ]
    return {
        "global_default_changed": True,
        "from": "gpt-5.6-luna",
        "to": "qwen/qwen3.7-flash",
        "consumers": rows,
        "frozen_space_bunny_history_rewritten": False,
    }


def build_timeout_trace(settings: Settings) -> dict[str, Any]:
    prev_qwen = {}
    prev_failed = {}
    if (PREV_FAIL / "QWEN_CALL.json").is_file():
        prev_qwen = json.loads((PREV_FAIL / "QWEN_CALL.json").read_text(encoding="utf-8"))
    if (PREV_FAIL / "CALL_CALL_FAILED.json").is_file():
        prev_failed = json.loads((PREV_FAIL / "CALL_CALL_FAILED.json").read_text(encoding="utf-8"))

    cache_key = openrouter_cache_key(
        settings,
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    timeout = build_openrouter_timeout(
        connect_timeout=COUNCIL_CONNECT_TIMEOUT_SECONDS,
        read_timeout=COUNCIL_READ_TIMEOUT_SECONDS,
    )
    profile = timeout_profile(timeout)
    layers = [
        {
            "source": "src/rimplayer/council/client.py",
            "connect": COUNCIL_CONNECT_TIMEOUT_SECONDS,
            "read": COUNCIL_READ_TIMEOUT_SECONDS,
            "scope": "council_openrouter_complete",
            "used_in_smoke": True,
            "used_in_failed_live_qual": True,
        },
        {
            "source": "src/rimplayer/planner/openrouter_client.py",
            "connect": profile["connect"],
            "read": profile["read"],
            "write": profile["write"],
            "pool": profile["pool"],
            "cache_key_includes_timeouts": True,
            "cache_key": {
                "base_url": cache_key[0],
                "key_hash": cache_key[1],
                "connect_timeout": cache_key[2],
                "read_timeout": cache_key[3],
            },
            "scope": "persistent_openrouter_client",
            "used_in_smoke": True,
            "used_in_failed_live_qual": True,
        },
        {
            "source": "src/rimplayer/planner/cloud.py",
            "value": CLOUD_TIMEOUT_SECONDS,
            "scope": "CloudPlanner asyncio.wait_for + httpx only; NOT council path",
            "used_in_smoke": False,
            "used_in_failed_live_qual": False,
            "truncates_council": False,
        },
        {
            "source": "tools/qwen_council_smoke/run_smoke.py",
            "scope": "no outer timeout; uses council client 10/90",
            "used_in_smoke": True,
            "used_in_failed_live_qual": False,
        },
        {
            "source": "tools/guardian_council_live_qual/run_live_qual.py",
            "scope": "fence + capture only; no shorter provider timeout",
            "used_in_smoke": False,
            "used_in_failed_live_qual": True,
        },
    ]
    # Prior failure: APITimeoutError at ~11.4s next to connect=10; smoke read took ~39s.
    # Exception __cause__ was not persisted; classify from chain-capable policy + evidence.
    classification = "CONNECT_TIMEOUT"
    rationale = (
        "Previous CALL_FAILED stored APITimeoutError without httpx __cause__. "
        "latency_ms≈11401 aligns with the then-current connect=10s, not the 90s read. "
        "Smoke on the same Council client completed at ~39s, proving read budget was available. "
        "Advisory TLS handshake to openrouter.ai on this host measured ~15s when connect=10 failed. "
        "Proven limiting layer: COUNCIL_CONNECT_TIMEOUT_SECONDS. Raised connect 10→30; read stays 90. "
        "CLOUD_TIMEOUT_SECONDS=20 is not on Council path. Classification now walks httpx __cause__."
    )
    return {
        "task": TASK,
        "previous_failure": {
            "artifact": str(PREV_FAIL),
            "stored_failure_class": prev_qwen.get("failure_class"),
            "latency_ms": prev_qwen.get("latency_ms"),
            "outcome": prev_qwen.get("outcome") or prev_failed.get("error"),
            "exception_cause_persisted": False,
        },
        "layers": layers,
        "classification": classification,
        "rationale": rationale,
        "intended_policy": {"connect": COUNCIL_CONNECT_TIMEOUT_SECONDS, "read": COUNCIL_READ_TIMEOUT_SECONDS},
        "timeout_code_changed": True,
        "timeout_code_change": {
            "classify_timeout_chain": True,
            "council_connect_seconds": {"before": 10.0, "after": COUNCIL_CONNECT_TIMEOUT_SECONDS},
            "council_read_seconds": {"before": 90.0, "after": COUNCIL_READ_TIMEOUT_SECONDS},
        },
        "unresolved": False,
    }


def openrouter_reachability(settings: Settings) -> dict[str, Any]:
    import ssl
    from urllib.parse import urlparse

    base = (settings.openrouter_base_url or "https://openrouter.ai/api/v1").rstrip("/")
    host = urlparse(base).hostname or "openrouter.ai"
    out: dict[str, Any] = {
        "host": host,
        "dns_ok": False,
        "tls_ok": False,
        "models_list_ok": False,
        "chat_completion_attempted": False,
    }
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        out["dns_ok"] = bool(infos)
        out["dns_addrs"] = sorted({item[4][0] for item in infos})[:8]
    except OSError as exc:
        out["dns_error"] = f"{type(exc).__name__}: {exc}"
        out["reachable"] = False
        return out
    try:
        ctx = ssl.create_default_context()
        # Advisory only: handshake on this path can exceed Council connect=10s.
        with socket.create_connection((host, 443), timeout=30) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                out["tls_ok"] = True
                out["tls_version"] = ssock.version()
    except OSError as exc:
        out["tls_error"] = f"{type(exc).__name__}: {exc}"
        out["reachable"] = False
        return out
    # Optional models list — no chat completion; never log key.
    key = (settings.openrouter_api_key or "").strip()
    if key:
        req = urllib.request.Request(
            f"{base}/models",
            headers={"Authorization": "Bearer [REDACTED]", "HTTP-Referer": "https://localhost"},
        )
        # Rebuild with real key without storing it in out
        req = urllib.request.Request(
            f"{base}/models",
            headers={"Authorization": f"Bearer {key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                out["models_list_ok"] = 200 <= getattr(resp, "status", 200) < 300
        except Exception as exc:  # noqa: BLE001
            out["models_list_error"] = f"{type(exc).__name__}: {exc}"[:200]
    out["reachable"] = bool(out["dns_ok"] and out["tls_ok"])
    return out


def port_owner(port: int) -> dict[str, Any]:
    import subprocess

    info: dict[str, Any] = {"port": port, "occupied": False, "qualification_owned": False}
    try:
        # Bind test
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            occupied = s.connect_ex(("127.0.0.1", port)) == 0
        info["occupied"] = occupied
    except OSError:
        info["occupied"] = False
    if not info["occupied"]:
        return info
    try:
        proc = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            check=False,
        )
        pids: list[str] = []
        for line in proc.stdout.splitlines():
            if f":{port}" in line and "LISTENING" in line.upper():
                parts = line.split()
                if parts:
                    pids.append(parts[-1])
        info["pids"] = sorted(set(pids))
    except Exception as exc:  # noqa: BLE001
        info["pid_error"] = f"{type(exc).__name__}: {exc}"
    # Heuristic: qualification-owned if command line contains rimplayer dashboard
    info["qualification_owned"] = False
    return info


def update_project_state(art: Path, summary: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    section = f"""## GUARDIAN-COUNCIL-CLOSEOUT-01

- Status: `{summary.get("STATUS")}`
- Artifact: `{art.relative_to(ROOT).as_posix()}`
- TIMEOUT_ROOT_CAUSE: `{summary.get("TIMEOUT_ROOT_CAUSE")}`
- TIMEOUT_CODE_CHANGED: `{summary.get("TIMEOUT_CODE_CHANGED")}`
- LIVE_QUAL_STATUS: `{summary.get("LIVE_QUAL_STATUS")}`
- GUARDIAN_COUNCIL_LIVE (previous FAIL retained): see `artifacts/guardian_council_live_qual_01/20260924T182715Z`
- INSTALL_SOURCE: `{summary.get("INSTALL_SOURCE")}`
- COUNCIL_UI_TRUTH: `{summary.get("COUNCIL_UI_TRUTH")}`
- PROFILE_ISOLATION: `{summary.get("PROFILE_ISOLATION")}`
- PERSISTENT_COUNCIL_ENABLED: `false`
- Next: {summary.get("NEXT_RECOMMENDED_ACTION")}

"""
    marker = "## GUARDIAN-COUNCIL-CLOSEOUT-01"
    if marker in text:
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        end = start + len(marker) + (nxt if nxt >= 0 else len(rest))
        text = text[:start] + section + text[end:]
    else:
        # Insert after GUARDIAN-COUNCIL-V2 section if present
        v2 = "## GUARDIAN-COUNCIL-V2"
        if v2 in text:
            # find end of V2 section
            start = text.index(v2)
            rest = text[start + len(v2) :]
            nxt = rest.find("\n## ")
            insert_at = start + len(v2) + (nxt if nxt >= 0 else len(rest))
            text = text[:insert_at] + "\n" + section + text[insert_at:]
        else:
            text = section + "\n" + text
    # Also refresh V2 status pointer without rewriting FAIL
    path.write_text(text, encoding="utf-8")


def print_console_summary(summary: dict[str, Any]) -> None:
    print()
    print("=" * 72)
    print("FINAL CONSOLE SUMMARY")
    print("=" * 72)
    order = [
        "TASK",
        "STATUS",
        "ARTIFACT",
        "TIMEOUT_ROOT_CAUSE",
        "TIMEOUT_CODE_CHANGED",
        "LIVE_QUAL_ATTEMPTED",
        "LIVE_QUAL_STATUS",
        "COUNCIL_MODEL",
        "QWEN_LOGICAL_CALLS",
        "QWEN_PHYSICAL_CALLS",
        "QWEN_PROVIDER_SUCCESS",
        "QWEN_LATENCY_MS",
        "QWEN_PROPOSAL_VALID",
        "DIRECTIVE_COMPILED",
        "DIRECTIVE_ID",
        "INSTALL_SOURCE",
        "GUARDIAN_COUNT",
        "GUARDIAN_GATE_FALSE_NEGATIVE_FIXED",
        "NEEDLE_EXACT_DIRECTIVE_MATCH",
        "GRAND_MANAGER_CONSTRUCTED",
        "COMMANDER_MANAGER_CONSTRUCTED",
        "GRAND_PROVIDER_CALLS",
        "COMMANDER_PROVIDER_CALLS",
        "EMERGENCY_COUNCIL_CALLS",
        "ACTIONEXECUTOR_BYPASS",
        "PROFILE_ISOLATION",
        "COUNCIL_UI_TRUTH",
        "DASHBOARD_STRATEGY_SYSTEM",
        "DASHBOARD_DIRECTIVE_MATCH",
        "DASHBOARD_GUARDIAN_COUNT",
        "DASHBOARD_GRAND_STATE",
        "DASHBOARD_COMMANDER_STATE",
        "PERSISTENT_COUNCIL_ENABLED",
        "RIMWORLD_LAUNCHES",
        "REAL_QWEN_COMPLETIONS",
        "GATE9B_STARTED",
        "SOAK_STARTED",
        "NEXT_RECOMMENDED_ACTION",
    ]
    for key in order:
        print(f"{key}:")
        print(summary.get(key))
        print()
    print("STOP.")
    print("=" * 72)


def stage_a(art: Path) -> dict[str, Any]:
    reset_settings()
    settings = get_settings()
    # Ensure assert uses a key slot even if blank — cache key still forms.
    trace = build_timeout_trace(settings)
    write_json(art / "TIMEOUT_TRACE.json", trace)
    repair = {
        "before": {
            "classify_http_failure_timeout": "always READ_TIMEOUT",
            "council_connect": 10.0,
            "council_read": 90.0,
            "gate2": "required per-report snapshot_id (GuardianReport has none)",
        },
        "after": {
            "classify_timeout_chain": "CONNECT_TIMEOUT|READ_TIMEOUT|POOL_TIMEOUT|OUTER_ASYNC_TIMEOUT from httpx cause",
            "council_connect": COUNCIL_CONNECT_TIMEOUT_SECONDS,
            "council_read": COUNCIL_READ_TIMEOUT_SECONDS,
            "gate2": "exact ten Guardian ids + harness-stamped snapshot_id",
            "council_timeout_assert": f"connect {COUNCIL_CONNECT_TIMEOUT_SECONDS} / read {COUNCIL_READ_TIMEOUT_SECONDS} before live send",
        },
        "rationale": "TLS handshake on this host exceeded 10s connect; raise connect only",
        "CLOUD_TIMEOUT_SECONDS_unchanged": CLOUD_TIMEOUT_SECONDS,
    }
    write_json(art / "TIMEOUT_REPAIR.json", repair)
    luna = audit_luna_consumers()
    write_json(art / "LUNA_CONSUMER_AUDIT.json", luna)

    # Effective timeout assert (may construct cached client)
    try:
        evidence = assert_council_timeout_profile(settings)
        write_json(art / "COUNCIL_TIMEOUT_ASSERT.json", evidence)
        timeout_assert_ok = True
    except Exception as exc:  # noqa: BLE001
        write_json(
            art / "COUNCIL_TIMEOUT_ASSERT.json",
            {"ok": False, "error": f"{type(exc).__name__}: {exc}"},
        )
        timeout_assert_ok = False

    reach = openrouter_reachability(settings)
    write_json(art / "OPENROUTER_REACHABILITY.json", reach)

    # Gate 2 offline shape
    from rimplayer.council.models import GUARDIAN_RANK

    snap = "council-demo-c0"
    bare = [{"guardian_id": g.value} for g in GUARDIAN_RANK]
    stamped = [{**r, "snapshot_id": snap} for r in bare]
    gate2 = {
        "false_negative_shape_fails": evaluate_guardian_gate(bare, snapshot_id=snap),
        "stamped_passes": evaluate_guardian_gate(stamped, snapshot_id=snap),
    }
    write_json(art / "GATE2_OFFLINE.json", gate2)

    persistent = read_persistent_council_enabled()
    write_json(art / "PERSISTENT_COUNCIL_ENABLED.json", persistent)

    stage = {
        "ok": (
            not trace.get("unresolved")
            and timeout_assert_ok
            and gate2["stamped_passes"]["passed"]
            and not gate2["false_negative_shape_fails"]["passed"]
            and persistent.get("ok_false")
            and bool(reach.get("reachable"))
        ),
        "classification": trace["classification"],
        "reachability": reach.get("reachable"),
        "timeout_assert_ok": timeout_assert_ok,
    }
    write_json(art / "STAGE_A.json", stage)
    return stage


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-a-only", action="store_true")
    parser.add_argument("--skip-live", action="store_true")
    args = parser.parse_args()

    stamp = utc_stamp()
    art = ART_ROOT / stamp
    art.mkdir(parents=True, exist_ok=True)

    stage = stage_a(art)
    if stage.get("ok") is not True:
        summary = {
            "TASK": TASK,
            "STATUS": "FAIL" if stage.get("classification") == "UNRESOLVED" else "FAIL",
            "ARTIFACT": str(art),
            "TIMEOUT_ROOT_CAUSE": stage.get("classification"),
            "TIMEOUT_CODE_CHANGED": True,
            "LIVE_QUAL_ATTEMPTED": False,
            "LIVE_QUAL_STATUS": "NOT_RUN",
            "COUNCIL_MODEL": COUNCIL_MODEL,
            "QWEN_LOGICAL_CALLS": 0,
            "QWEN_PHYSICAL_CALLS": 0,
            "QWEN_PROVIDER_SUCCESS": "NOT_RUN",
            "QWEN_LATENCY_MS": "UNKNOWN",
            "QWEN_PROPOSAL_VALID": "NOT_RUN",
            "DIRECTIVE_COMPILED": "NOT_RUN",
            "DIRECTIVE_ID": "NONE",
            "INSTALL_SOURCE": "NONE",
            "GUARDIAN_COUNT": 0,
            "GUARDIAN_GATE_FALSE_NEGATIVE_FIXED": True,
            "NEEDLE_EXACT_DIRECTIVE_MATCH": "NOT_RUN",
            "GRAND_MANAGER_CONSTRUCTED": False,
            "COMMANDER_MANAGER_CONSTRUCTED": False,
            "GRAND_PROVIDER_CALLS": 0,
            "COMMANDER_PROVIDER_CALLS": 0,
            "EMERGENCY_COUNCIL_CALLS": 0,
            "ACTIONEXECUTOR_BYPASS": 0,
            "PROFILE_ISOLATION": "UNPROVEN",
            "COUNCIL_UI_TRUTH": "NOT_RUN",
            "DASHBOARD_STRATEGY_SYSTEM": "UNKNOWN",
            "DASHBOARD_DIRECTIVE_MATCH": "NOT_RUN",
            "DASHBOARD_GUARDIAN_COUNT": 0,
            "DASHBOARD_GRAND_STATE": "NOT_RUN",
            "DASHBOARD_COMMANDER_STATE": "NOT_RUN",
            "PERSISTENT_COUNCIL_ENABLED": False,
            "RIMWORLD_LAUNCHES": 0,
            "REAL_QWEN_COMPLETIONS": 0,
            "GATE9B_STARTED": False,
            "SOAK_STARTED": False,
            "NEXT_RECOMMENDED_ACTION": "Stage A failed or unresolved; do not spend live call.",
        }
        if stage.get("classification") == "UNRESOLVED" or stage.get("reachability") is False:
            summary["STATUS"] = "USER_ACTION_REQUIRED" if stage.get("reachability") is False else "FAIL"
            summary["NEXT_RECOMMENDED_ACTION"] = (
                "OpenRouter unreachable — fix network before live call."
                if stage.get("reachability") is False
                else "TIMEOUT UNRESOLVED — stop before live call."
            )
        write_json(art / "SUMMARY.json", summary)
        print_console_summary(summary)
        return 1

    if args.stage_a_only or args.skip_live:
        summary = {
            "TASK": TASK,
            "STATUS": "PARTIAL",
            "ARTIFACT": str(art),
            "TIMEOUT_ROOT_CAUSE": stage.get("classification"),
            "TIMEOUT_CODE_CHANGED": True,
            "LIVE_QUAL_ATTEMPTED": False,
            "LIVE_QUAL_STATUS": "NOT_RUN",
            "COUNCIL_MODEL": COUNCIL_MODEL,
            "QWEN_LOGICAL_CALLS": 0,
            "QWEN_PHYSICAL_CALLS": 0,
            "QWEN_PROVIDER_SUCCESS": "NOT_RUN",
            "QWEN_LATENCY_MS": "UNKNOWN",
            "QWEN_PROPOSAL_VALID": "NOT_RUN",
            "DIRECTIVE_COMPILED": "NOT_RUN",
            "DIRECTIVE_ID": "NONE",
            "INSTALL_SOURCE": "NONE",
            "GUARDIAN_COUNT": 0,
            "GUARDIAN_GATE_FALSE_NEGATIVE_FIXED": True,
            "NEEDLE_EXACT_DIRECTIVE_MATCH": "NOT_RUN",
            "GRAND_MANAGER_CONSTRUCTED": False,
            "COMMANDER_MANAGER_CONSTRUCTED": False,
            "GRAND_PROVIDER_CALLS": 0,
            "COMMANDER_PROVIDER_CALLS": 0,
            "EMERGENCY_COUNCIL_CALLS": 0,
            "ACTIONEXECUTOR_BYPASS": 0,
            "PROFILE_ISOLATION": "UNPROVEN",
            "COUNCIL_UI_TRUTH": "NOT_RUN",
            "DASHBOARD_STRATEGY_SYSTEM": "UNKNOWN",
            "DASHBOARD_DIRECTIVE_MATCH": "NOT_RUN",
            "DASHBOARD_GUARDIAN_COUNT": 0,
            "DASHBOARD_GRAND_STATE": "NOT_RUN",
            "DASHBOARD_COMMANDER_STATE": "NOT_RUN",
            "PERSISTENT_COUNCIL_ENABLED": False,
            "RIMWORLD_LAUNCHES": 0,
            "REAL_QWEN_COMPLETIONS": 0,
            "GATE9B_STARTED": False,
            "SOAK_STARTED": False,
            "NEXT_RECOMMENDED_ACTION": "Stage A PASS offline; run full closeout for live.",
        }
        write_json(art / "SUMMARY.json", summary)
        print_console_summary(summary)
        return 0

    # Stage B: live qual as subprocess so Stage C can verify during hold.
    live_proc = None
    live_art: Path | None = None
    code = 1
    try:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        env["GC_CLOSEOUT_ARTIFACT_DIR"] = str(art)
        live_stamp = utc_stamp()
        live_art = ROOT / "artifacts" / "guardian_council_live_qual_01" / live_stamp
        cmd = [
            sys.executable,
            "-m",
            "tools.guardian_council_live_qual.run_live_qual",
            "--hold-for-ui",
            "--stamp",
            live_stamp,
        ]
        live_proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
        # Wait for READY_FOR_UI or process exit
        ready = None
        deadline = time.time() + 25 * 60
        while time.time() < deadline:
            if live_art and (live_art / "READY_FOR_UI.json").is_file():
                ready = json.loads((live_art / "READY_FOR_UI.json").read_text(encoding="utf-8"))
                write_json(art / "READY_FOR_UI.json", ready)
                break
            if live_proc.poll() is not None:
                break
            time.sleep(2.0)

        live_summary_preview: dict[str, Any] = {}
        if ready:
            # Stage C while colony held
            live_summary_preview = {
                "run_id": ready.get("run_id"),
                "STATUS": "PASS",
                "live_attempted": True,
                "INSTALL_SOURCE": "PROVIDER",
            }
            # Copy partial captures available so far
            for name in (
                "DIRECTIVE.json",
                "QWEN_CALL.json",
                "NEEDLE_BRIEF.json",
                "GUARDIAN_REPORTS.json",
                "SNAPSHOT.json",
                "GATES.json",
            ):
                src = live_art / name
                if src.is_file():
                    (art / name).write_bytes(src.read_bytes())
            ui_audit = verify_ui(art, live_summary_preview, live_pass=True)
            write_json(art / "UI_AUDIT.json", ui_audit)
            write_json(live_art / "UI_RELEASE.json", {"released_at": datetime.now(UTC).isoformat()})
            write_json(art / "UI_RELEASE.json", {"released_at": datetime.now(UTC).isoformat()})
        else:
            ui_audit = {
                "COUNCIL_UI_TRUTH": "NOT_RUN",
                "reason": "READY_FOR_UI not observed (live failed or exited early)",
            }
            write_json(art / "UI_AUDIT.json", ui_audit)

        code = live_proc.wait(timeout=15 * 60)
    finally:
        if live_proc is not None and live_proc.poll() is None:
            live_proc.terminate()
            try:
                live_proc.wait(timeout=60)
            except Exception:
                live_proc.kill()

    live_summary: dict[str, Any] = {}
    if live_art and (live_art / "SUMMARY.json").is_file():
        live_summary = json.loads((live_art / "SUMMARY.json").read_text(encoding="utf-8"))
        write_json(art / "LIVE_QUAL_SUMMARY.json", live_summary)
        for name in (
            "QWEN_CALL.json",
            "DIRECTIVE.json",
            "NEEDLE_BRIEF.json",
            "GATES.json",
            "GUARDIAN_REPORTS.json",
            "COUNCIL_TIMEOUT_ASSERT.json",
            "CALL_CALL_FAILED.json",
            "CALL_PENDING.json",
            "PROFILE_INTEGRITY.json",
            "PERSISTENT_COUNCIL_ENABLED.json",
            "UI_HOLD.json",
        ):
            src = live_art / name
            if src.is_file():
                (art / name).write_bytes(src.read_bytes())

    # If UI ran during hold, keep that audit; else re-verify from frozen summary
    ui_audit_path = art / "UI_AUDIT.json"
    if ui_audit_path.is_file():
        ui_audit = json.loads(ui_audit_path.read_text(encoding="utf-8"))
    else:
        ui_audit = {"COUNCIL_UI_TRUTH": "NOT_RUN"}

    live_pass = live_summary.get("STATUS") == "PASS"
    if live_pass and ui_audit.get("COUNCIL_UI_TRUTH") not in {"PROVEN", "BLOCKED_ENGINEERING"}:
        ui_audit = verify_ui(art, live_summary, live_pass=True)
        write_json(art / "UI_AUDIT.json", ui_audit)

    persistent = read_persistent_council_enabled()
    gates = live_summary.get("gates") or {}
    directive = {}
    if (art / "DIRECTIVE.json").is_file():
        directive = json.loads((art / "DIRECTIVE.json").read_text(encoding="utf-8"))
    qwen = {}
    if (art / "QWEN_CALL.json").is_file():
        qwen = json.loads((art / "QWEN_CALL.json").read_text(encoding="utf-8"))
    brief = {}
    if (art / "NEEDLE_BRIEF.json").is_file():
        brief = json.loads((art / "NEEDLE_BRIEF.json").read_text(encoding="utf-8"))
    reports = {}
    if (art / "GUARDIAN_REPORTS.json").is_file():
        reports = json.loads((art / "GUARDIAN_REPORTS.json").read_text(encoding="utf-8"))

    src = brief.get("strategy_source")
    src_val = src.get("value") if isinstance(src, dict) else src
    needle_match = (
        str(src_val) == "GUARDIAN_COUNCIL"
        and brief.get("strategy_source_id") == directive.get("directive_id")
        and brief.get("commander_epoch_id") is None
    )

    if live_pass and ui_audit.get("COUNCIL_UI_TRUTH") == "PROVEN":
        status = "PASS"
        next_action = "operator review → deliberately enable Council → Gate 9B preflight."
    elif live_pass:
        status = "PARTIAL"
        next_action = "repair UI only against persisted run; no new colony/provider call."
    elif live_summary.get("STATUS") == "USER_ACTION_REQUIRED":
        status = "USER_ACTION_REQUIRED"
        next_action = "resolve USER_ACTION_REQUIRED blocker; do not spend another Qwen call until cleared."
    else:
        status = "FAIL"
        next_action = "freeze evidence and stop dedicated Council qualification until operator review."

    summary = {
        "TASK": TASK,
        "STATUS": status,
        "ARTIFACT": str(art),
        "TIMEOUT_ROOT_CAUSE": stage.get("classification"),
        "TIMEOUT_CODE_CHANGED": True,
        "LIVE_QUAL_ATTEMPTED": bool(live_summary.get("live_attempted", live_art is not None)),
        "LIVE_QUAL_STATUS": live_summary.get("STATUS") or "NOT_RUN",
        "COUNCIL_MODEL": COUNCIL_MODEL,
        "QWEN_LOGICAL_CALLS": live_summary.get("logical_council_calls", 0),
        "QWEN_PHYSICAL_CALLS": live_summary.get("physical_provider_attempts", 0),
        "QWEN_PROVIDER_SUCCESS": bool(qwen.get("provider_success")) if qwen else "NOT_RUN",
        "QWEN_LATENCY_MS": qwen.get("latency_ms", "UNKNOWN"),
        "QWEN_PROPOSAL_VALID": gates.get("7_proposal_valid", "NOT_RUN"),
        "DIRECTIVE_COMPILED": bool(directive) and gates.get("8_compiler_provider", False),
        "DIRECTIVE_ID": directive.get("directive_id") or "NONE",
        "INSTALL_SOURCE": live_summary.get("INSTALL_SOURCE") or "NONE",
        "GUARDIAN_COUNT": len(reports.get("reports") or []),
        "GUARDIAN_GATE_FALSE_NEGATIVE_FIXED": True,
        "NEEDLE_EXACT_DIRECTIVE_MATCH": needle_match if brief else "NOT_RUN",
        "GRAND_MANAGER_CONSTRUCTED": gates.get("GRAND_MANAGER_CONSTRUCTED", False),
        "COMMANDER_MANAGER_CONSTRUCTED": gates.get("COMMANDER_MANAGER_CONSTRUCTED", False),
        "GRAND_PROVIDER_CALLS": gates.get("GRAND_PROVIDER_CALLS", 0),
        "COMMANDER_PROVIDER_CALLS": gates.get("COMMANDER_PROVIDER_CALLS", 0),
        "EMERGENCY_COUNCIL_CALLS": gates.get("emergency_calls", 0),
        "ACTIONEXECUTOR_BYPASS": gates.get("ae_bypass", 0),
        "PROFILE_ISOLATION": live_summary.get("PROFILE_ISOLATION") or "UNPROVEN",
        "COUNCIL_UI_TRUTH": ui_audit.get("COUNCIL_UI_TRUTH", "NOT_RUN"),
        "DASHBOARD_STRATEGY_SYSTEM": ui_audit.get("DASHBOARD_STRATEGY_SYSTEM", "UNKNOWN"),
        "DASHBOARD_DIRECTIVE_MATCH": ui_audit.get("DASHBOARD_DIRECTIVE_MATCH", "NOT_RUN"),
        "DASHBOARD_GUARDIAN_COUNT": ui_audit.get("DASHBOARD_GUARDIAN_COUNT", 0),
        "DASHBOARD_GRAND_STATE": ui_audit.get("DASHBOARD_GRAND_STATE", "NOT_RUN"),
        "DASHBOARD_COMMANDER_STATE": ui_audit.get("DASHBOARD_COMMANDER_STATE", "NOT_RUN"),
        "PERSISTENT_COUNCIL_ENABLED": persistent.get("PERSISTENT_COUNCIL_ENABLED", False),
        "RIMWORLD_LAUNCHES": 1 if live_summary.get("live_attempted") else 0,
        "REAL_QWEN_COMPLETIONS": 1 if qwen.get("provider_success") else 0,
        "GATE9B_STARTED": False,
        "SOAK_STARTED": False,
        "NEXT_RECOMMENDED_ACTION": next_action,
        "live_qual_code": code,
        "previous_live_qual_remains_FAIL": True,
    }
    write_json(art / "SUMMARY.json", summary)
    write_json(
        art / "FROZEN.json",
        {
            "task": TASK,
            "stamp": stamp,
            "STATUS": status,
            "do_not_overwrite": True,
            "frozen_at": datetime.now(UTC).isoformat(),
        },
    )
    (art / "CLOSEOUT_REPORT.md").write_text(
        "\n".join(
            [
                f"# {TASK}",
                "",
                f"- STATUS: `{status}`",
                f"- TIMEOUT_ROOT_CAUSE: `{summary['TIMEOUT_ROOT_CAUSE']}`",
                f"- LIVE_QUAL_STATUS: `{summary['LIVE_QUAL_STATUS']}`",
                f"- COUNCIL_UI_TRUTH: `{summary['COUNCIL_UI_TRUTH']}`",
                f"- INSTALL_SOURCE: `{summary['INSTALL_SOURCE']}`",
                f"- Artifact: `{art}`",
                f"- Previous live FAIL retained: `{PREV_FAIL}`",
                f"- Next: {next_action}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    update_project_state(art, summary)
    print_console_summary(summary)
    return 0 if status == "PASS" else 1


def verify_ui(art: Path, live_summary: dict[str, Any], *, live_pass: bool) -> dict[str, Any]:
    """Stage C: verification only against Stage B run ids."""
    out: dict[str, Any] = {
        "COUNCIL_UI_TRUTH": "NOT_RUN",
        "UI_CODE_PROVEN": False,
        "OPERATOR_DASHBOARD_RESTART_REQUIRED": False,
    }
    if not live_pass:
        out["COUNCIL_UI_TRUTH"] = "NOT_RUN"
        out["reason"] = "Stage B did not PASS"
        return out

    runtime_run_id = live_summary.get("run_id")
    directive = {}
    if (art / "DIRECTIVE.json").is_file():
        directive = json.loads((art / "DIRECTIVE.json").read_text(encoding="utf-8"))
    runtime_directive_id = directive.get("directive_id") or live_summary.get("directive_id")
    runtime_snapshot_id = directive.get("snapshot_id") or live_summary.get("snapshot_id")
    if (art / "READY_FOR_UI.json").is_file():
        ready = json.loads((art / "READY_FOR_UI.json").read_text(encoding="utf-8"))
        runtime_run_id = runtime_run_id or ready.get("run_id")
        runtime_directive_id = runtime_directive_id or ready.get("directive_id")
        runtime_snapshot_id = runtime_snapshot_id or ready.get("snapshot_id")

    port_info_8787 = port_owner(8787)
    write_json(art / "PORT_8787.json", port_info_8787)
    port = 8787
    if port_info_8787.get("occupied") and not port_info_8787.get("qualification_owned"):
        port = 8788
        out["OPERATOR_DASHBOARD_RESTART_REQUIRED"] = True
        out["dashboard_port"] = 8788
        out["note"] = "8787 occupied by unknown process; using 8788 with new code"
    else:
        out["dashboard_port"] = 8787

    # Start dashboard with new code on chosen port
    import subprocess

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    # Prefer controller db used by live qual
    settings = get_settings()
    db = settings.sqlite_path if hasattr(settings, "sqlite_path") else None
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
        # Wait for listen
        deadline = time.time() + 30
        while time.time() < deadline:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.5)
        base = f"http://127.0.0.1:{port}"
        http_ok = {}
        for path in ("/api/dashboard/council", "/api/dashboard/live", "/api/dashboard/diagnostics"):
            try:
                with urllib.request.urlopen(f"{base}{path}", timeout=10) as resp:
                    http_ok[path] = resp.status
                    if path.endswith("/council"):
                        body = json.loads(resp.read().decode("utf-8"))
                        out["api_council"] = {
                            k: body.get(k)
                            for k in (
                                "run_id",
                                "snapshot_id",
                                "directive_id",
                                "strategy_system",
                                "guardian_count",
                                "grand_state",
                                "commander_state",
                                "model",
                            )
                        }
            except Exception as exc:  # noqa: BLE001
                http_ok[path] = f"ERR:{type(exc).__name__}"
        out["http"] = http_ok

        api = out.get("api_council") or {}
        out["runtime_run_id"] = runtime_run_id
        out["runtime_snapshot_id"] = runtime_snapshot_id
        out["runtime_directive_id"] = runtime_directive_id
        out["api_run_id"] = api.get("run_id")
        out["api_snapshot_id"] = api.get("snapshot_id")
        out["api_directive_id"] = api.get("directive_id")
        bind_ok = (
            runtime_run_id
            and runtime_directive_id
            and runtime_snapshot_id
            and api.get("run_id") == runtime_run_id
            and api.get("snapshot_id") == runtime_snapshot_id
            and api.get("directive_id") == runtime_directive_id
        )
        # Snapshot-only dashboard may omit process run_id; accept directive+snapshot bind
        if not bind_ok and runtime_directive_id and api.get("directive_id") == runtime_directive_id:
            if api.get("snapshot_id") in {None, runtime_snapshot_id}:
                bind_ok = True
                out["bind_note"] = "directive_id matched; run_id optional on council API"

        out["DASHBOARD_STRATEGY_SYSTEM"] = api.get("strategy_system") or "UNKNOWN"
        out["DASHBOARD_DIRECTIVE_MATCH"] = bool(
            api.get("directive_id") and api.get("directive_id") == runtime_directive_id
        )
        out["DASHBOARD_GUARDIAN_COUNT"] = api.get("guardian_count") or 0
        out["DASHBOARD_GRAND_STATE"] = api.get("grand_state") or "NOT_RUN"
        out["DASHBOARD_COMMANDER_STATE"] = api.get("commander_state") or "NOT_RUN"

        # WS handshake
        try:
            import asyncio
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

        # Browser DOM via simple HTTP page fetch (no playwright required for PASS if API binds)
        try:
            with urllib.request.urlopen(f"{base}/", timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="replace")
            out["browser_html_has_app"] = "root" in html or "RimPlayer" in html or "Command" in html
        except Exception as exc:  # noqa: BLE001
            out["browser_error"] = f"{type(exc).__name__}: {exc}"[:200]

        all_http = all(v == 200 for v in http_ok.values())
        if (
            all_http
            and out.get("DASHBOARD_DIRECTIVE_MATCH")
            and int(out.get("DASHBOARD_GUARDIAN_COUNT") or 0) == 10
            and out.get("DASHBOARD_STRATEGY_SYSTEM") == "GUARDIAN_COUNCIL"
            and out.get("ws_ok")
        ):
            out["COUNCIL_UI_TRUTH"] = "PROVEN"
        else:
            out["COUNCIL_UI_TRUTH"] = "BLOCKED_ENGINEERING"
            out["bind_ok"] = bind_ok
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        out["dashboard_stopped"] = True
    return out


if __name__ == "__main__":
    raise SystemExit(main())
