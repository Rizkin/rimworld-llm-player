"""Series-4 preflight: WebUI + OpenRouter gates, then launch 12x15 with watcher."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.benchmark import lock_path  # noqa: E402
from rimplayer.benchmark_runner import GATE9B_PARENT_SERIES, GATE9B_SERIES  # noqa: E402
from rimplayer.config import get_settings  # noqa: E402

CANONICAL_DB = ROOT / "runtime" / "data" / "rimplayer.sqlite3"
SERIES3_LOCK = ROOT / "artifacts" / "runs" / "benchmark_lock.json"


def _get(url: str, timeout: float = 10.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status), resp.read()


def webui_gate(port: int = 8787) -> dict:
    base = f"http://127.0.0.1:{port}"
    checks = {}
    # HTML shell + API truth endpoints used by the Colony operations deck.
    for path in (
        "/",
        "/overview",
        "/api/dashboard/live",
        "/api/dashboard/diagnostics",
        "/api/dashboard/council",
    ):
        try:
            status, body = _get(base + path, timeout=8)
            checks[path] = {"status": status, "bytes": len(body)}
        except Exception as exc:  # noqa: BLE001
            checks[path] = {"error": str(exc)}
    ws_ok = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            ws_ok = True
        checks["ws"] = {"tcp_ok": True, "path": "/ws/live"}
    except OSError as exc:
        checks["ws"] = {"error": str(exc)}
    else:
        ws_ok = True
    settings = get_settings()
    db = Path(settings.db_path())
    http_ok = all(
        isinstance(v, dict) and v.get("status") == 200
        for k, v in checks.items()
        if k != "ws"
    )
    return {
        "port": port,
        "checks": checks,
        "canonical_db": str(CANONICAL_DB),
        "settings_db": str(db),
        "db_equals_canonical": db.resolve() == CANONICAL_DB.resolve(),
        "WEBUI_OK": bool(http_ok and ws_ok and db.resolve() == CANONICAL_DB.resolve()),
    }


def openrouter_gate() -> dict:
    host = "openrouter.ai"
    out: dict = {"host": host, "port": 443, "checked_at": datetime.now(UTC).isoformat()}
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addrs = sorted({item[4][0] for item in infos})
        out["dns_ok"] = True
        out["addrs"] = addrs
    except OSError as exc:
        out["dns_ok"] = False
        out["error"] = str(exc)
        out["OPENROUTER_PRECHECK_OK"] = False
        return out
    settings = get_settings()
    key = (settings.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY") or "").strip()
    out["key_present"] = bool(key)
    try:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            headers=headers,
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            out["models_status"] = int(resp.status)
            out["models_bytes"] = len(body)
            try:
                payload = json.loads(body.decode("utf-8"))
                data = payload.get("data") if isinstance(payload, dict) else None
                out["models_count"] = len(data) if isinstance(data, list) else None
                out["has_qwen_flash"] = bool(
                    isinstance(data, list)
                    and any(
                        "qwen3.7-flash" in str(item.get("id") or "")
                        for item in data
                        if isinstance(item, dict)
                    )
                )
            except json.JSONDecodeError:
                out["models_count"] = None
    except Exception as exc:  # noqa: BLE001
        out["models_error"] = str(exc)
        out["OPENROUTER_PRECHECK_OK"] = False
        return out
    out["completion_called"] = False
    out["OPENROUTER_PRECHECK_OK"] = bool(
        out.get("dns_ok") and out.get("key_present") and out.get("models_status") == 200
    )
    return out


def main() -> int:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    art = ROOT / "artifacts" / "gate9b_run_02" / stamp
    art.mkdir(parents=True, exist_ok=True)

    series3_sha = hashlib.sha256(SERIES3_LOCK.read_bytes()).hexdigest()
    settings = get_settings()
    s4_lock = lock_path(settings, series=GATE9B_SERIES)

    routing = {
        "effective_series": GATE9B_SERIES,
        "effective_lock": str(s4_lock).replace("\\", "/"),
        "parent_series": GATE9B_PARENT_SERIES,
        "runs_started": False,
        "series3_sha256": series3_sha,
        "series4_lock_exists": s4_lock.is_file(),
    }
    (art / "ROUTING_ASSERT.json").write_text(json.dumps(routing, indent=2), encoding="utf-8")
    if not (
        GATE9B_SERIES == 4
        and GATE9B_PARENT_SERIES == 3
        and s4_lock.is_file()
        and series3_sha == "257fb005ca0236a211b7a762af969f8dedc106f0c282c077dfd30d8099809ba3"
    ):
        print(json.dumps({"ok": False, "reason": "routing_assert_failed", **routing}, indent=2))
        return 2

    webui = webui_gate(8787)
    if not webui.get("WEBUI_OK"):
        webui = webui_gate(8788)
    (art / "WEBUI_STAGE0.json").write_text(json.dumps(webui, indent=2), encoding="utf-8")
    if not webui.get("WEBUI_OK"):
        print(json.dumps({"ok": False, "reason": "webui_gate_failed", "webui": webui}, indent=2))
        return 2

    openrouter = openrouter_gate()
    (art / "OPENROUTER_PRECHECK.json").write_text(
        json.dumps(openrouter, indent=2), encoding="utf-8"
    )
    if not openrouter.get("OPENROUTER_PRECHECK_OK"):
        print(
            json.dumps(
                {"ok": False, "reason": "openrouter_gate_failed", "openrouter": openrouter},
                indent=2,
            )
        )
        return 2

    launch_meta = {
        "launched_at": datetime.now(UTC).isoformat(),
        "command": "python -m rimplayer benchmark --runs 12 --random-tiles",
        "series": GATE9B_SERIES,
        "lock_path": str(s4_lock).replace("\\", "/"),
        "series3_sha256": series3_sha,
        "webui": webui,
        "openrouter": openrouter,
        "settings": {
            "ai_mode": settings.ai_mode.value,
            "council_enabled": bool(settings.council_enabled),
            "model": settings.openrouter_model,
        },
    }
    (art / "LAUNCH_META.json").write_text(json.dumps(launch_meta, indent=2), encoding="utf-8")
    (ROOT / "artifacts" / "gate9b_run_02" / "LATEST_SERIES4_STAMP.txt").write_text(
        stamp, encoding="utf-8"
    )

    stdout_path = art / "benchmark_stdout.log"
    stderr_path = art / "benchmark_stderr.log"
    with stdout_path.open("w", encoding="utf-8") as out, stderr_path.open(
        "w", encoding="utf-8"
    ) as err:
        proc = subprocess.Popen(
            [sys.executable, "-m", "rimplayer", "benchmark", "--runs", "12", "--random-tiles"],
            cwd=str(ROOT),
            stdout=out,
            stderr=err,
            env=os.environ.copy(),
        )
    (art / "BENCHMARK_PID.json").write_text(
        json.dumps({"pid": proc.pid, "stamp": stamp}, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "ok": True,
                "stamp": stamp,
                "pid": proc.pid,
                "artifact": str(art).replace("\\", "/"),
                "series": 4,
                "WEBUI_OK": True,
                "OPENROUTER_PRECHECK_OK": True,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
