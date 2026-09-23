"""Dashboard subprocess for soak (I024–I028). Failure must not mutate the game."""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from rimplayer.qualification.soak.constants import (
    DASHBOARD_HEALTH_TIMEOUT_S,
    DASHBOARD_RESTART_BUDGET,
    DEFAULT_DASHBOARD_PORT,
)


@dataclass
class DashboardProcess:
    """Owns one dashboard child process. At most one restart near start."""

    port: int = DEFAULT_DASHBOARD_PORT
    proc: subprocess.Popen[Any] | None = None
    restarts_used: int = 0
    restart_budget: int = DASHBOARD_RESTART_BUDGET
    health_log: list[dict[str, Any]] = field(default_factory=list)
    _command: list[str] | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, *, command: list[str] | None = None) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        cmd = command or [
            sys.executable,
            "-m",
            "rimplayer",
            "dashboard",
            "--port",
            str(self.port),
        ]
        self._command = list(cmd)
        self.proc = subprocess.Popen(  # noqa: S603 — fixed local module entry
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc = None

    def pid(self) -> int | None:
        if self.proc is None:
            return None
        return self.proc.pid

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def health_check(self, *, timeout_s: float = 2.0) -> dict[str, Any]:
        # Prefer read-only dashboard API; fall back to SPA root. No dedicated /health yet.
        for path in ("/api/dashboard/runs", "/"):
            row = self._probe(path, timeout_s=timeout_s)
            if row.get("ok"):
                self.health_log.append(row)
                return row
        self.health_log.append(row)
        return row

    def _probe(self, path: str, *, timeout_s: float) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        row: dict[str, Any] = {
            "wall_time": time.time(),
            "url": url,
            "ok": False,
            "status_code": None,
            "error": None,
            "pid": self.pid(),
            "alive": self.alive(),
        }
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 — localhost
                row["status_code"] = int(resp.status)
                row["ok"] = 200 <= int(resp.status) < 300
        except urllib.error.HTTPError as exc:
            row["status_code"] = int(exc.code)
            row["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 — health probe
            row["error"] = f"{type(exc).__name__}: {exc}"
        return row

    def wait_healthy(
        self,
        *,
        timeout_s: float = DASHBOARD_HEALTH_TIMEOUT_S,
        poll_s: float = 0.5,
    ) -> dict[str, Any]:
        deadline = time.time() + timeout_s
        last: dict[str, Any] = {"ok": False, "error": "not_started"}
        while time.time() < deadline:
            last = self.health_check()
            if last.get("ok"):
                return last
            time.sleep(poll_s)
        last["timed_out"] = True
        return last

    def restart_once_if_unhealthy(self) -> dict[str, Any]:
        """I027: one bounded dashboard-only restart. Never mutates the game."""
        health = self.health_check()
        if health.get("ok"):
            return {"ok": True, "restarted": False, "health": health}
        if self.restarts_used >= self.restart_budget:
            return {
                "ok": False,
                "restarted": False,
                "health": health,
                "reason": "dashboard_restart_budget_exhausted",
            }
        self.stop()
        self.restarts_used += 1
        self.start(command=self._command)
        health = self.wait_healthy()
        return {
            "ok": bool(health.get("ok")),
            "restarted": True,
            "restarts_used": self.restarts_used,
            "health": health,
            "reason": None if health.get("ok") else "dashboard_unhealthy_after_restart",
        }

    def rss_mb(self) -> float | None:
        if not self.alive() or self.proc is None:
            return None
        try:
            import psutil  # type: ignore[import-untyped]

            return round(float(psutil.Process(self.proc.pid).memory_info().rss) / (1024 * 1024), 1)
        except Exception:  # noqa: BLE001
            return None


def ensure_dashboard_before_timer(
    dash: DashboardProcess,
    *,
    timeout_s: float = DASHBOARD_HEALTH_TIMEOUT_S,
) -> dict[str, Any]:
    """I024–I028: start dashboard, confirm health before game timer; stop early if unrecovered."""
    dash.start()
    health = dash.wait_healthy(timeout_s=timeout_s)
    if health.get("ok"):
        return {"ok": True, "health": health, "restarts_used": dash.restarts_used}
    recovered = dash.restart_once_if_unhealthy()
    if recovered.get("ok"):
        return {
            "ok": True,
            "health": recovered.get("health"),
            "restarts_used": dash.restarts_used,
            "recovered": True,
        }
    return {
        "ok": False,
        "health": recovered.get("health") or health,
        "restarts_used": dash.restarts_used,
        "reason": recovered.get("reason") or "dashboard_unhealthy_at_start",
        "stop_before_game_timer": True,
    }
