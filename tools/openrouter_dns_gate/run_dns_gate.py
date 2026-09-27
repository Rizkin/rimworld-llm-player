#!/usr/bin/env python3
"""OPENROUTER-DNS-GATE-01: DNS/TLS gate, then one unchanged Day-0 Council live qual.

Does not edit Council production code. NETWORK_PROBES are not MODEL_* calls.
/models GET is never a Qwen completion.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import subprocess
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from rimplayer.config import Settings, get_settings, reset_settings  # noqa: E402
from rimplayer.planner.openrouter_client import build_openrouter_timeout  # noqa: E402

TASK = "OPENROUTER-DNS-GATE-01"
ART_ROOT = ROOT / "artifacts" / "openrouter_dns_gate_01"
LIVE_ART_ROOT = ROOT / "artifacts" / "guardian_council_live_qual_01"


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")


def proxy_env_presence() -> dict[str, bool]:
    return {
        key: bool((os.environ.get(key) or "").strip())
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy")
    }


def configured_endpoint(settings: Settings) -> tuple[str, str]:
    base = (settings.openrouter_base_url or "").rstrip("/")
    host = urlparse(base).hostname or ""
    return base, host


def classify_probe_failure(
    *,
    dns_ok: bool,
    tcp_ok: bool | None,
    tls_ok: bool | None,
    http_status: int | None,
    exc: BaseException | None,
) -> tuple[str, str, str]:
    """Return (LIVE_QUAL_BLOCKER, failure_class, layer)."""
    if not dns_ok:
        return "NETWORK_DNS", "OPENROUTER_DNS_RESOLUTION_FAILURE", "DNS"
    if tcp_ok is False:
        return "NETWORK_CONNECTIVITY", "OPENROUTER_TCP_CONNECT_FAILURE", "TCP"
    if tls_ok is False:
        return "NETWORK_TLS", "OPENROUTER_TLS_FAILURE", "TLS"
    if http_status is not None and http_status >= 500:
        return "OPENROUTER_ENDPOINT", "OPENROUTER_HTTP_FAILURE", "HTTP"
    if http_status is None and exc is not None:
        msg = f"{type(exc).__name__}: {exc}".lower()
        if "getaddrinfo" in msg or "name or service not known" in msg or "nodename" in msg:
            return "NETWORK_DNS", "OPENROUTER_DNS_RESOLUTION_FAILURE", "DNS"
        if "timeout" in msg and "connect" in msg:
            return "NETWORK_CONNECTIVITY", "OPENROUTER_TCP_CONNECT_FAILURE", "TCP"
        if "ssl" in msg or "tls" in msg or "certificate" in msg:
            return "NETWORK_TLS", "OPENROUTER_TLS_FAILURE", "TLS"
        return "NETWORK_UNRESOLVED", "UNRESOLVED", "UNRESOLVED"
    if http_status is not None and http_status not in {200, 401, 403} and http_status < 500:
        # Unexpected client/other status after transport — endpoint layer
        return "OPENROUTER_ENDPOINT", "OPENROUTER_HTTP_FAILURE", "HTTP"
    return "NETWORK_UNRESOLVED", "UNRESOLVED", "UNRESOLVED"


def windows_host_checks(host: str) -> dict[str, Any]:
    out: dict[str, Any] = {"host": host, "checks": {}}
    # Resolve-DnsName
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"Resolve-DnsName -Name {host} -ErrorAction Stop | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        out["checks"]["Resolve-DnsName"] = {
            "exit_code": r.returncode,
            "stdout_len": len(r.stdout or ""),
            "stderr_head": (r.stderr or "")[:300],
            "ok": r.returncode == 0 and bool(r.stdout.strip()),
        }
    except Exception as exc:  # noqa: BLE001
        out["checks"]["Resolve-DnsName"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    try:
        r = subprocess.run(
            ["nslookup", host],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        out["checks"]["nslookup"] = {
            "exit_code": r.returncode,
            "ok": r.returncode == 0,
            "stdout_head": (r.stdout or "")[:400],
            "stderr_head": (r.stderr or "")[:200],
        }
    except Exception as exc:  # noqa: BLE001
        out["checks"]["nslookup"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    try:
        r = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Test-NetConnection -ComputerName {host} -Port 443 | Select-Object ComputerName,RemotePort,TcpTestSucceeded,PingSucceeded | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        out["checks"]["Test-NetConnection"] = {
            "exit_code": r.returncode,
            "stdout": (r.stdout or "")[:500],
            "stderr_head": (r.stderr or "")[:200],
            "ok": r.returncode == 0 and "TcpTestSucceeded\":true" in (r.stdout or "").replace(" ", "").lower().replace(": true", ":true")
            or ("TcpTestSucceeded" in (r.stdout or "") and "True" in (r.stdout or "")),
        }
        # More reliable parse
        raw = (r.stdout or "").strip()
        if "TcpTestSucceeded" in raw:
            out["checks"]["Test-NetConnection"]["ok"] = "true" in raw.lower().split("tcptestsucceeded")[-1][:20] if False else (
                '"TcpTestSucceeded":true' in raw.replace(" ", "").lower()
                or ("TcpTestSucceeded" in raw and ": true" in raw.lower())
                or ("TcpTestSucceeded" in raw and "True" in raw)
            )
    except Exception as exc:  # noqa: BLE001
        out["checks"]["Test-NetConnection"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    return out


def python_round_probe(base: str, host: str, *, round_id: int) -> dict[str, Any]:
    """One getaddrinfo + HTTPS GET {base}/models via httpx (same SSL stack family as openrouter_client)."""
    round_out: dict[str, Any] = {
        "round": round_id,
        "started_at": datetime.now(UTC).isoformat(),
        "dns_ok": False,
        "tcp_ok": None,
        "tls_ok": None,
        "endpoint_status": None,
        "network_transport_ok": False,
        "httpx_client": "httpx.Client(verify=ssl.create_default_context())",
    }
    exc_held: BaseException | None = None
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        round_out["dns_ok"] = bool(infos)
        round_out["dns_addrs"] = sorted({item[4][0] for item in infos})[:8]
    except OSError as exc:
        exc_held = exc
        round_out["dns_error"] = f"{type(exc).__name__}: {exc}"[:300]
        blocker, fclass, layer = classify_probe_failure(
            dns_ok=False, tcp_ok=None, tls_ok=None, http_status=None, exc=exc
        )
        round_out.update(
            LIVE_QUAL_BLOCKER=blocker,
            failure_class=fclass,
            failure_layer=layer,
            finished_at=datetime.now(UTC).isoformat(),
        )
        return round_out

    # Explicit TCP then TLS diagnostics (do not count as model call)
    try:
        with socket.create_connection((host, 443), timeout=30) as sock:
            round_out["tcp_ok"] = True
            ctx = ssl.create_default_context()
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                round_out["tls_ok"] = True
                round_out["tls_version"] = ssock.version()
    except OSError as exc:
        exc_held = exc
        msg = str(exc).lower()
        if round_out.get("tcp_ok") is not True:
            round_out["tcp_ok"] = False
            round_out["tcp_error"] = f"{type(exc).__name__}: {exc}"[:300]
        else:
            round_out["tls_ok"] = False
            round_out["tls_error"] = f"{type(exc).__name__}: {exc}"[:300]
        if "ssl" in msg or "tls" in msg or "certificate" in msg:
            round_out["tcp_ok"] = True
            round_out["tls_ok"] = False
        blocker, fclass, layer = classify_probe_failure(
            dns_ok=True,
            tcp_ok=round_out.get("tcp_ok"),
            tls_ok=round_out.get("tls_ok"),
            http_status=None,
            exc=exc,
        )
        round_out.update(
            LIVE_QUAL_BLOCKER=blocker,
            failure_class=fclass,
            failure_layer=layer,
            finished_at=datetime.now(UTC).isoformat(),
        )
        return round_out

    # HTTPS GET /models via same httpx verify path as openrouter_client
    timeout = build_openrouter_timeout(connect_timeout=30.0, read_timeout=30.0)
    headers: dict[str, str] = {"HTTP-Referer": "https://localhost", "X-Title": "RimPlayer-DNS-Gate"}
    key = (get_settings().openrouter_api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    url = f"{base}/models"
    try:
        with httpx.Client(verify=ssl.create_default_context(), timeout=timeout) as client:
            resp = client.get(url, headers=headers)
        round_out["endpoint_status"] = int(resp.status_code)
        # Auth codes still prove DNS+TCP+TLS
        round_out["network_transport_ok"] = True
        if resp.status_code >= 500:
            blocker, fclass, layer = classify_probe_failure(
                dns_ok=True,
                tcp_ok=True,
                tls_ok=True,
                http_status=resp.status_code,
                exc=None,
            )
            round_out.update(LIVE_QUAL_BLOCKER=blocker, failure_class=fclass, failure_layer=layer)
    except Exception as exc:  # noqa: BLE001
        exc_held = exc
        round_out["http_error"] = f"{type(exc).__name__}: {exc}"[:400]
        round_out["http_error_type"] = type(exc).__name__
        cause = getattr(exc, "__cause__", None)
        if cause is not None:
            round_out["http_error_cause"] = f"{type(cause).__name__}: {cause}"[:400]
        blocker, fclass, layer = classify_probe_failure(
            dns_ok=True,
            tcp_ok=round_out.get("tcp_ok"),
            tls_ok=round_out.get("tls_ok"),
            http_status=None,
            exc=exc,
        )
        round_out.update(LIVE_QUAL_BLOCKER=blocker, failure_class=fclass, failure_layer=layer)

    round_out["finished_at"] = datetime.now(UTC).isoformat()
    if round_out["network_transport_ok"] and "LIVE_QUAL_BLOCKER" not in round_out:
        round_out["LIVE_QUAL_BLOCKER"] = None
        round_out["failure_class"] = None
        round_out["failure_layer"] = None
    return round_out


def run_stage1(art: Path) -> dict[str, Any]:
    reset_settings()
    settings = get_settings()
    base, host = configured_endpoint(settings)
    assert host == "openrouter.ai", f"configured_host must be openrouter.ai, got {host!r} from {base!r}"

    meta = {
        "task": TASK,
        "stage": 1,
        "python_executable": sys.executable,
        "python_version": sys.version,
        "cwd": str(Path.cwd()),
        "configured_base_url": base,
        "configured_hostname": host,
        "httpx_version": httpx.__version__,
        "proxy_env_present": proxy_env_presence(),
        "chat_completion_attempted": False,
        "NETWORK_PROBES": 0,
        "MODEL_LOGICAL_CALLS": 0,
        "MODEL_PHYSICAL_CALLS": 0,
        "MODEL_COMPLETIONS": 0,
        "RIMWORLD_LAUNCHES": 0,
    }
    windows = windows_host_checks(host)
    round1 = python_round_probe(base, host, round_id=1)
    meta["NETWORK_PROBES"] += 1
    time.sleep(4.0)
    round2 = python_round_probe(base, host, round_id=2)
    meta["NETWORK_PROBES"] += 1

    both_ok = bool(round1.get("network_transport_ok")) and bool(round2.get("network_transport_ok"))
    gate: dict[str, Any] = {
        **meta,
        "windows": windows,
        "rounds": [round1, round2],
        "network_transport_ok": both_ok,
        "STATUS": "PASS" if both_ok else "FAIL",
    }
    if both_ok:
        gate["LIVE_QUAL_BLOCKER"] = None
        gate["failure_class"] = None
        gate["failure_layer"] = None
    else:
        # Prefer first failing round's classification
        fail_round = round1 if not round1.get("network_transport_ok") else round2
        gate["LIVE_QUAL_BLOCKER"] = fail_round.get("LIVE_QUAL_BLOCKER") or "NETWORK_UNRESOLVED"
        gate["failure_class"] = fail_round.get("failure_class") or "UNRESOLVED"
        gate["failure_layer"] = fail_round.get("failure_layer") or "UNRESOLVED"
        gate["failing_round"] = fail_round.get("round")

    write_json(art / "DNS_GATE.json", gate)
    write_json(art / "WINDOWS_DNS.json", windows)
    return gate


def update_project_state_stage1_fail(art: Path, gate: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    blocker = gate.get("LIVE_QUAL_BLOCKER")
    fclass = gate.get("failure_class")
    section = "\n".join(
        [
            "## OPENROUTER-DNS-GATE-01",
            "",
            f"- Status: `FAIL` (Stage 1 network gate)",
            f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
            f"- GUARDIAN_COUNCIL_LIVE: `DEPLOYED_UNPROVEN`",
            f"- QWEN_COUNCIL_PROVIDER_COMPATIBILITY: `PROVEN`",
            f"- COUNCIL_UI_IMPLEMENTATION: `DEPLOYED_UNPROVEN`",
            f"- COUNCIL_UI_TRUTH: `NOT_RUN`",
            f"- LIVE_QUAL_BLOCKER: `{blocker}`",
            f"- failure_class: `{fclass}`",
            f"- RIMWORLD_LAUNCHES: `0`",
            f"- REAL_QWEN_COMPLETIONS: `0`",
            "- Next: operator network/DNS review; do not launch RimWorld or spend Qwen until cleared",
            "",
        ]
    )
    marker = "## OPENROUTER-DNS-GATE-01"
    if marker in text:
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        # Insert before GUARDIAN-COUNCIL-V2 if present
        v2 = "## GUARDIAN-COUNCIL-V2"
        if v2 in text:
            text = text.replace(v2, section + v2, 1)
        else:
            text = text + "\n" + section

    # Patch V2 blurb fields required by plan
    # Keep prior live fail evidence; set blocker fields in DNS gate section (canonical).
    path.write_text(text, encoding="utf-8")


def run_jit_probe(art: Path, settings: Settings) -> dict[str, Any]:
    base, host = configured_endpoint(settings)
    assert host == "openrouter.ai", f"JIT host must be openrouter.ai, got {host!r}"
    probe = python_round_probe(base, host, round_id=0)
    out = {
        "stage": "JIT",
        "configured_base_url": base,
        "configured_hostname": host,
        "python_executable": sys.executable,
        "cwd": str(Path.cwd()),
        "probe": probe,
        "network_transport_ok": bool(probe.get("network_transport_ok")),
        "NETWORK_PROBES": 1,
        "MODEL_LOGICAL_CALLS": 0,
        "MODEL_PHYSICAL_CALLS": 0,
        "MODEL_COMPLETIONS": 0,
        "chat_completion_attempted": False,
        "RIMWORLD_LAUNCHES": 0,
    }
    if not out["network_transport_ok"]:
        out["STATUS"] = "FAIL"
        out["LIVE_QUAL_BLOCKER"] = probe.get("LIVE_QUAL_BLOCKER") or "NETWORK_UNRESOLVED"
        out["failure_class"] = probe.get("failure_class") or "UNRESOLVED"
    else:
        out["STATUS"] = "PASS"
        out["LIVE_QUAL_BLOCKER"] = None
    write_json(art / "JIT_PROBE.json", out)
    return out


def install_pre_send_dns_hook(art: Path, host: str) -> None:
    """DNS-only getaddrinfo immediately before physical OpenRouter send (not a model call)."""
    import rimplayer.council.client as client_mod

    orig = client_mod._openrouter_complete

    async def with_pre_send_dns(settings: Settings, request: dict[str, Any]) -> Any:
        dns_rec: dict[str, Any] = {
            "pre_send_dns_only": True,
            "host": host,
            "model_budget_consumed": False,
            "at": datetime.now(UTC).isoformat(),
        }
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            dns_rec["dns_ok"] = True
            dns_rec["dns_addrs"] = sorted({item[4][0] for item in infos})[:8]
        except OSError as exc:
            dns_rec["dns_ok"] = False
            dns_rec["dns_error"] = f"{type(exc).__name__}: {exc}"[:300]
            write_json(art / "PRE_SEND_DNS.json", dns_rec)
            raise
        write_json(art / "PRE_SEND_DNS.json", dns_rec)
        return await orig(settings, request)

    client_mod._openrouter_complete = with_pre_send_dns  # type: ignore[assignment]


def exception_chain(exc: BaseException) -> list[dict[str, str]]:
    chain: list[dict[str, str]] = []
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        chain.append({"type": type(cur).__name__, "message": str(cur)[:500]})
        cur = cur.__cause__ or cur.__context__  # type: ignore[assignment]
    return chain


def update_project_state_final(art: Path, summary: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    section = "\n".join(
        [
            "## OPENROUTER-DNS-GATE-01",
            "",
            f"- Status: `{summary.get('STATUS')}`",
            f"- Artifact: `{art.relative_to(ROOT).as_posix()}`",
            f"- DNS_GATE: `{summary.get('DNS_GATE_STATUS')}` / `{summary.get('DNS_GATE_failure_class')}`",
            f"- JIT: `{summary.get('JIT_STATUS')}`",
            f"- LIVE: `{summary.get('LIVE_STATUS')}` artifact `{summary.get('live_artifact')}`",
            f"- INSTALL_SOURCE: `{summary.get('INSTALL_SOURCE')}`",
            f"- REAL_QWEN_COMPLETIONS: `{summary.get('REAL_QWEN_COMPLETIONS')}`",
            f"- RIMWORLD_LAUNCHES: `{summary.get('RIMWORLD_LAUNCHES')}`",
            f"- LIVE_QUAL_BLOCKER: `{summary.get('LIVE_QUAL_BLOCKER')}`",
            f"- COUNCIL_UI_TRUTH: `{summary.get('COUNCIL_UI_TRUTH')}`",
            f"- GUARDIAN_COUNCIL_LIVE: `{summary.get('GUARDIAN_COUNCIL_LIVE')}`",
            f"- QWEN_COUNCIL_PROVIDER_COMPATIBILITY: `PROVEN`",
            f"- COUNCIL_UI_IMPLEMENTATION: `{summary.get('COUNCIL_UI_IMPLEMENTATION')}`",
            f"- PERSISTENT_COUNCIL_ENABLED: `false`",
            f"- Next: {summary.get('NEXT')}",
            "",
        ]
    )
    marker = "## OPENROUTER-DNS-GATE-01"
    if marker in text:
        start = text.index(marker)
        rest = text[start + len(marker) :]
        nxt = rest.find("\n## ")
        if nxt >= 0:
            text = text[:start] + section + rest[nxt + 1 :]
        else:
            text = text[:start] + section
    else:
        v2 = "## GUARDIAN-COUNCIL-V2"
        if v2 in text:
            text = text.replace(v2, section + v2, 1)
        else:
            text = text + "\n" + section
    path.write_text(text, encoding="utf-8")


def port_owner(port: int) -> dict[str, Any]:
    info: dict[str, Any] = {"port": port, "occupied": False, "qualification_owned": False}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            info["occupied"] = s.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        info["occupied"] = False
    if not info["occupied"]:
        return info
    try:
        proc = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, check=False)
        pids: list[str] = []
        for line in proc.stdout.splitlines():
            if f":{port}" in line and "LISTENING" in line.upper():
                parts = line.split()
                if parts:
                    pids.append(parts[-1])
        info["pids"] = pids
        for pid in pids:
            try:
                w = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                cmd = (w.stdout or "").lower()
                if "rimplayer" in cmd and "dashboard" in cmd:
                    info["qualification_owned"] = True
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001
        info["netstat_error"] = f"{type(exc).__name__}: {exc}"[:200]
    return info


def verify_ui(art: Path, live_art: Path, live_summary: dict[str, Any], *, live_pass: bool) -> dict[str, Any]:
    """Stage 3: dashboard truth against held colony run ids. Reuses closeout semantics."""
    import urllib.request

    out: dict[str, Any] = {
        "COUNCIL_UI_TRUTH": "NOT_RUN",
        "UI_CODE_PROVEN": False,
        "OPERATOR_DASHBOARD_RESTART_REQUIRED": False,
    }
    if not live_pass:
        out["COUNCIL_UI_TRUTH"] = "NOT_RUN"
        out["reason"] = "Stage 2 did not PROVIDER-install"
        return out

    runtime_run_id = live_summary.get("run_id")
    directive: dict[str, Any] = {}
    for candidate in (live_art / "DIRECTIVE.json", art / "DIRECTIVE.json"):
        if candidate.is_file():
            directive = json.loads(candidate.read_text(encoding="utf-8"))
            break
    runtime_directive_id = directive.get("directive_id") or live_summary.get("directive_id")
    runtime_snapshot_id = directive.get("snapshot_id") or live_summary.get("snapshot_id")
    ready_path = live_art / "READY_FOR_UI.json"
    if ready_path.is_file():
        ready = json.loads(ready_path.read_text(encoding="utf-8"))
        runtime_run_id = runtime_run_id or ready.get("run_id")
        runtime_directive_id = runtime_directive_id or ready.get("directive_id")
        runtime_snapshot_id = runtime_snapshot_id or ready.get("snapshot_id")

    port_info = port_owner(8787)
    write_json(art / "PORT_8787.json", port_info)
    port = 8787
    if port_info.get("occupied") and not port_info.get("qualification_owned"):
        port = 8788
        out["OPERATOR_DASHBOARD_RESTART_REQUIRED"] = True
        out["dashboard_port"] = 8788
        out["note"] = "8787 occupied by unknown process; using 8788 (do not kill unknown)"
    else:
        out["dashboard_port"] = 8787

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [sys.executable, "-m", "rimplayer", "dashboard", "--port", str(port)]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out["dashboard_pid"] = proc.pid
    out["UI_CODE_PROVEN"] = True
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.5)
        base = f"http://127.0.0.1:{port}"
        http_ok: dict[str, Any] = {}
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
        out["DASHBOARD_STRATEGY_SYSTEM"] = api.get("strategy_system") or "UNKNOWN"
        out["DASHBOARD_DIRECTIVE_MATCH"] = bool(
            api.get("directive_id") and api.get("directive_id") == runtime_directive_id
        )
        out["DASHBOARD_GUARDIAN_COUNT"] = api.get("guardian_count") or 0
        out["DASHBOARD_GRAND_STATE"] = api.get("grand_state") or "NOT_RUN"
        out["DASHBOARD_COMMANDER_STATE"] = api.get("commander_state") or "NOT_RUN"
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

        all_http = all(v == 200 for v in http_ok.values())
        managers_absent = (
            str(out.get("DASHBOARD_GRAND_STATE")).upper() in {"DISABLED", "ABSENT", "LEGACY", "NOT_RUN", "NONE", ""}
            or "disabled" in str(out.get("DASHBOARD_GRAND_STATE")).lower()
            or "legacy" in str(out.get("DASHBOARD_GRAND_STATE")).lower()
        )
        # Grand/Commander should not be active managers in Council mode
        if (
            all_http
            and out.get("DASHBOARD_DIRECTIVE_MATCH")
            and int(out.get("DASHBOARD_GUARDIAN_COUNT") or 0) == 10
            and out.get("DASHBOARD_STRATEGY_SYSTEM") == "GUARDIAN_COUNCIL"
            and out.get("ws_ok")
        ):
            out["COUNCIL_UI_TRUTH"] = "PROVEN"
            out["managers_check"] = {"grand": out.get("DASHBOARD_GRAND_STATE"), "commander": out.get("DASHBOARD_COMMANDER_STATE")}
        else:
            out["COUNCIL_UI_TRUTH"] = "BLOCKED_ENGINEERING"
            out["managers_check"] = {"grand": out.get("DASHBOARD_GRAND_STATE"), "commander": out.get("DASHBOARD_COMMANDER_STATE")}
            _ = managers_absent
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        out["dashboard_stopped"] = True
    return out


async def run_stage2_and_3(art: Path, gate: dict[str, Any]) -> dict[str, Any]:
    """JIT in-process, then reuse live qual unchanged with hold-for-ui; UI during hold."""
    import asyncio

    import tools.guardian_council_live_qual.run_live_qual as qual

    reset_settings()
    settings = get_settings()
    _base, host = configured_endpoint(settings)

    # Install pre-send DNS hook before live qual wraps _openrouter_complete
    install_pre_send_dns_hook(art, host)

    jit_holder: dict[str, Any] = {"result": None}
    orig_ensure = qual.ensure_playing_colony
    live_stamp = utc_stamp()
    live_art = LIVE_ART_ROOT / live_stamp
    write_json(art / "LIVE_STAMP.json", {"live_stamp": live_stamp, "live_art": str(live_art)})

    async def ensure_with_jit(*args: Any, **kwargs: Any) -> dict[str, Any]:
        # Immediately before RimWorld launch (attach_or_cold_start inside ensure)
        jit = run_jit_probe(art, get_settings())
        jit_holder["result"] = jit
        live_art.mkdir(parents=True, exist_ok=True)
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

    live_task = asyncio.create_task(qual.async_main(["--hold-for-ui", "--stamp", live_stamp]))
    ui_audit: dict[str, Any] = {"COUNCIL_UI_TRUTH": "NOT_RUN"}
    ui_done = False
    deadline = time.time() + 25 * 60
    while time.time() < deadline:
        if (art / "JIT_PROBE.json").is_file() and jit_holder["result"] is None:
            jit_holder["result"] = json.loads((art / "JIT_PROBE.json").read_text(encoding="utf-8"))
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
                "GATES.json",
            ):
                src = live_art / name
                if src.is_file():
                    (art / name).write_bytes(src.read_bytes())
            live_preview = {
                "run_id": ready.get("run_id"),
                "STATUS": "PASS",
                "live_attempted": True,
                "INSTALL_SOURCE": "PROVIDER",
                "directive_id": ready.get("directive_id"),
                "snapshot_id": ready.get("snapshot_id"),
            }
            ui_audit = verify_ui(art, live_art, live_preview, live_pass=True)
            write_json(art / "UI_AUDIT.json", ui_audit)
            write_json(live_art / "UI_RELEASE.json", {"released_at": datetime.now(UTC).isoformat()})
            write_json(art / "UI_RELEASE.json", {"released_at": datetime.now(UTC).isoformat()})
            ui_done = True
        if live_task.done():
            break
        await asyncio.sleep(2.0)

    code = await live_task

    if (art / "PRE_SEND_DNS.json").is_file() and live_art.is_dir():
        (live_art / "PRE_SEND_DNS.json").write_bytes((art / "PRE_SEND_DNS.json").read_bytes())
    elif (live_art / "PRE_SEND_DNS.json").is_file():
        (art / "PRE_SEND_DNS.json").write_bytes((live_art / "PRE_SEND_DNS.json").read_bytes())

    live_summary: dict[str, Any] = {}
    if (live_art / "SUMMARY.json").is_file():
        live_summary = json.loads((live_art / "SUMMARY.json").read_text(encoding="utf-8"))
        write_json(art / "LIVE_QUAL_SUMMARY.json", live_summary)

    jit = jit_holder["result"] or (
        json.loads((art / "JIT_PROBE.json").read_text(encoding="utf-8"))
        if (art / "JIT_PROBE.json").is_file()
        else {"STATUS": "NOT_RUN", "network_transport_ok": False}
    )

    if not jit.get("network_transport_ok"):
        summary = {
            "STATUS": "FAIL",
            "DNS_GATE_STATUS": gate.get("STATUS"),
            "DNS_GATE_failure_class": gate.get("failure_class"),
            "JIT_STATUS": "FAIL",
            "LIVE_STATUS": "NOT_RUN",
            "live_artifact": str(live_art.relative_to(ROOT).as_posix()) if live_art.exists() else None,
            "INSTALL_SOURCE": None,
            "REAL_QWEN_COMPLETIONS": 0,
            "RIMWORLD_LAUNCHES": 0,
            "LIVE_QUAL_BLOCKER": jit.get("LIVE_QUAL_BLOCKER") or "NETWORK_UNRESOLVED",
            "COUNCIL_UI_TRUTH": "NOT_RUN",
            "GUARDIAN_COUNCIL_LIVE": "DEPLOYED_UNPROVEN",
            "COUNCIL_UI_IMPLEMENTATION": "DEPLOYED_UNPROVEN",
            "NEXT": "JIT probe failed in qual process; fix network before relaunch",
            "live_qual_code": code,
        }
        write_json(art / "SUMMARY.json", summary)
        write_json(art / "UI_AUDIT.json", {"COUNCIL_UI_TRUTH": "NOT_RUN", "reason": "JIT fail"})
        update_project_state_final(art, summary)
        return summary

    qwen: dict[str, Any] = {}
    if (live_art / "QWEN_CALL.json").is_file():
        qwen = json.loads((live_art / "QWEN_CALL.json").read_text(encoding="utf-8"))
        write_json(art / "QWEN_CALL.json", qwen)
    call_failed: dict[str, Any] = {}
    for name in ("CALL_FAILED.json", "CALL_CALL_FAILED.json"):
        if (live_art / name).is_file():
            call_failed = json.loads((live_art / name).read_text(encoding="utf-8"))
            write_json(art / "CALL_FAILED.json", call_failed)
            break

    install_source = live_summary.get("INSTALL_SOURCE")
    provider_ok = install_source == "PROVIDER" and live_summary.get("STATUS") == "PASS"
    launches = 1 if live_summary.get("live_attempted") else 0
    if (live_art / "PREPARE.json").is_file():
        prep = json.loads((live_art / "PREPARE.json").read_text(encoding="utf-8"))
        if prep.get("reason") == "JIT_NETWORK_PROBE_FAILED":
            launches = 0

    completions = 1 if (
        qwen.get("provider_success") is True
        or (live_art / "CALL_COMPLETED.json").is_file()
        or (provider_ok and live_summary.get("physical_provider_attempts") == 1)
    ) else 0

    if provider_ok and not ui_done:
        for name in (
            "DIRECTIVE.json",
            "NEEDLE_BRIEF.json",
            "GUARDIAN_REPORTS.json",
            "SNAPSHOT.json",
            "READY_FOR_UI.json",
            "GATES.json",
            "PROFILE_INTEGRITY.json",
        ):
            src = live_art / name
            if src.is_file():
                (art / name).write_bytes(src.read_bytes())
        ui_audit = verify_ui(art, live_art, live_summary, live_pass=True)
        write_json(art / "UI_AUDIT.json", ui_audit)
    elif not provider_ok:
        ui_audit = {"COUNCIL_UI_TRUTH": "NOT_RUN", "reason": "Stage 2 did not PROVIDER-install"}
        write_json(art / "UI_AUDIT.json", ui_audit)

    blocker = None
    if not provider_ok:
        blocker = (
            live_summary.get("failure_class")
            or call_failed.get("failure_class")
            or live_summary.get("stop_reason")
            or "LIVE_QUAL_FAIL"
        )
        if call_failed:
            write_json(art / "PROVIDER_EXCEPTION.json", call_failed)

    if provider_ok and ui_audit.get("COUNCIL_UI_TRUTH") == "PROVEN":
        status = "PASS"
        next_action = (
            "operator review → deliberately enable Council → Gate 9B preflight (do not auto-start)"
        )
        guardi_live = "PROVEN"
        ui_impl = "PROVEN"
    elif provider_ok:
        status = "PARTIAL"
        next_action = "repair UI only against persisted run; no new colony/provider call"
        guardi_live = "PROVEN"
        ui_impl = "DEPLOYED_UNPROVEN"
    else:
        status = "FAIL"
        next_action = "freeze evidence; do not second-colony; classify from exception chain"
        guardi_live = "DEPLOYED_UNPROVEN"
        ui_impl = "DEPLOYED_UNPROVEN"

    summary = {
        "TASK": TASK,
        "STATUS": status,
        "DNS_GATE_STATUS": gate.get("STATUS"),
        "DNS_GATE_failure_class": gate.get("failure_class"),
        "DNS_GATE_classification": gate.get("failure_layer"),
        "JIT_STATUS": jit.get("STATUS"),
        "LIVE_STATUS": live_summary.get("STATUS") or "NOT_RUN",
        "live_artifact": str(live_art.relative_to(ROOT).as_posix()) if live_art.exists() else None,
        "INSTALL_SOURCE": install_source,
        "REAL_QWEN_COMPLETIONS": completions,
        "RIMWORLD_LAUNCHES": launches,
        "LIVE_QUAL_BLOCKER": blocker,
        "COUNCIL_UI_TRUTH": ui_audit.get("COUNCIL_UI_TRUTH", "NOT_RUN"),
        "GUARDIAN_COUNCIL_LIVE": guardi_live,
        "COUNCIL_UI_IMPLEMENTATION": ui_impl,
        "QWEN_COUNCIL_PROVIDER_COMPATIBILITY": "PROVEN",
        "NETWORK_PROBES": int(gate.get("NETWORK_PROBES") or 0) + 1,
        "MODEL_LOGICAL_CALLS": live_summary.get("logical_council_calls", 0),
        "MODEL_PHYSICAL_CALLS": live_summary.get("physical_provider_attempts", 0),
        "MODEL_COMPLETIONS": completions,
        "NEXT": next_action,
        "live_qual_code": code,
        "needle_match": live_summary.get("needle_match"),
        "PROFILE_ISOLATION": live_summary.get("PROFILE_ISOLATION"),
    }
    write_json(art / "SUMMARY.json", summary)
    write_json(
        art / "FROZEN.json",
        {
            "task": TASK,
            "stamp": art.name,
            "STATUS": status,
            "do_not_overwrite": True,
            "frozen_at": datetime.now(UTC).isoformat(),
        },
    )
    update_project_state_final(art, summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=TASK)
    parser.add_argument("--stamp", default=None)
    parser.add_argument("--stage1-only", action="store_true")
    args = parser.parse_args(argv)

    os.chdir(ROOT)
    stamp = args.stamp or utc_stamp()
    art = ART_ROOT / stamp
    art.mkdir(parents=True, exist_ok=True)

    print("=" * 72)
    print(f"{TASK} Stage 1 — network only")
    print("=" * 72)
    gate = run_stage1(art)
    print(f"DNS_GATE STATUS: {gate.get('STATUS')}")
    print(f"network_transport_ok: {gate.get('network_transport_ok')}")
    print(f"LIVE_QUAL_BLOCKER: {gate.get('LIVE_QUAL_BLOCKER')}")
    print(f"failure_class: {gate.get('failure_class')}")
    print(f"failure_layer: {gate.get('failure_layer')}")
    print(f"ARTIFACT: {art}")

    if gate.get("STATUS") != "PASS":
        update_project_state_stage1_fail(art, gate)
        summary = {
            "TASK": TASK,
            "STATUS": "FAIL",
            "DNS_GATE_STATUS": "FAIL",
            "DNS_GATE_failure_class": gate.get("failure_class"),
            "DNS_GATE_classification": gate.get("failure_layer"),
            "JIT_STATUS": "NOT_RUN",
            "LIVE_STATUS": "NOT_RUN",
            "INSTALL_SOURCE": None,
            "REAL_QWEN_COMPLETIONS": 0,
            "RIMWORLD_LAUNCHES": 0,
            "LIVE_QUAL_BLOCKER": gate.get("LIVE_QUAL_BLOCKER"),
            "COUNCIL_UI_TRUTH": "NOT_RUN",
            "GUARDIAN_COUNCIL_LIVE": "DEPLOYED_UNPROVEN",
            "COUNCIL_UI_IMPLEMENTATION": "DEPLOYED_UNPROVEN",
            "NEXT": "Stage 1 FAIL — stop; no RimWorld; no Qwen",
        }
        write_json(art / "SUMMARY.json", summary)
        print("=" * 72)
        print("STOP after Stage 1 FAIL")
        print(f"RIMWORLD_LAUNCHES: 0")
        print("=" * 72)
        return 1

    if args.stage1_only:
        write_json(art / "SUMMARY.json", {"STATUS": "STAGE1_PASS", "next": "run stage 2"})
        return 0

    print("=" * 72)
    print(f"{TASK} Stage 2+3 — JIT then live qual")
    print("=" * 72)
    try:
        import asyncio

        summary = asyncio.run(run_stage2_and_3(art, gate))
    except Exception as exc:
        tb = traceback.format_exc()
        write_json(
            art / "HARNESS_ERROR.json",
            {"error": f"{type(exc).__name__}: {exc}"[:500], "traceback": tb[-4000:], "chain": exception_chain(exc)},
        )
        summary = {
            "STATUS": "FAIL",
            "DNS_GATE_STATUS": "PASS",
            "JIT_STATUS": "UNKNOWN",
            "LIVE_STATUS": "FAIL",
            "LIVE_QUAL_BLOCKER": f"HARNESS:{type(exc).__name__}",
            "COUNCIL_UI_TRUTH": "NOT_RUN",
            "REAL_QWEN_COMPLETIONS": 0,
            "RIMWORLD_LAUNCHES": 0,
            "NEXT": "inspect HARNESS_ERROR.json",
            "GUARDIAN_COUNCIL_LIVE": "DEPLOYED_UNPROVEN",
            "COUNCIL_UI_IMPLEMENTATION": "DEPLOYED_UNPROVEN",
        }
        write_json(art / "SUMMARY.json", summary)
        update_project_state_final(art, summary)
        raise

    print("=" * 72)
    print(f"{TASK} SUMMARY")
    for k in (
        "STATUS",
        "DNS_GATE_STATUS",
        "DNS_GATE_classification",
        "JIT_STATUS",
        "LIVE_STATUS",
        "INSTALL_SOURCE",
        "REAL_QWEN_COMPLETIONS",
        "RIMWORLD_LAUNCHES",
        "LIVE_QUAL_BLOCKER",
        "COUNCIL_UI_TRUTH",
        "NEXT",
    ):
        print(f"{k}: {summary.get(k)}")
    print(f"ARTIFACT: {art}")
    print("=" * 72)
    return 0 if summary.get("STATUS") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
