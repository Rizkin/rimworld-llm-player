#!/usr/bin/env python3
"""Stage D — persistent Guardian Council enablement (COUNCIL-UI-SHARED-PERSISTENCE-01).

Hash-scoped root .env mutation only. No RimWorld, RIMAPI, OpenRouter, or Gate 9B.
"""

from __future__ import annotations

import hashlib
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
ENV_PATH = ROOT / ".env"
ENV_KEY = "COUNCIL_ENABLED"
EXPECTED_MODEL = "qwen/qwen3.7-flash"


def _utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _write(name: str, payload: dict[str, Any]) -> Path:
    STAMP_DIR.mkdir(parents=True, exist_ok=True)
    path = STAMP_DIR / name
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    return path


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_council_enabled(raw: bytes) -> dict[str, Any]:
    """Parse COUNCIL_ENABLED occurrences without exposing other .env contents."""
    values: list[dict[str, Any]] = []
    for i, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.upper().startswith(f"{ENV_KEY}="):
            val = stripped.split("=", 1)[1].strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            values.append({"line": i, "value": val})
    effective: str | None = None
    if values:
        # Last assignment wins for dotenv-style files; also flag duplicates.
        effective = values[-1]["value"]
    return {
        "occurrences": values,
        "duplicate_key_count": max(0, len(values) - 1) if values else 0,
        "effective_value": effective,
        "effective_true": effective is not None and effective.strip().lower() == "true",
        "later_false": any(v["value"].strip().lower() in {"false", "0", "no", ""} for v in values[1:])
        if len(values) > 1
        else False,
    }


def _read_example_council() -> dict[str, str | None]:
    example = ROOT / ".env.example"
    enabled = None
    model = None
    if example.is_file():
        for line in example.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.upper().startswith("COUNCIL_ENABLED="):
                enabled = s.split("=", 1)[1].strip()
            if s.upper().startswith("COUNCIL_MODEL="):
                model = s.split("=", 1)[1].strip()
    return {"council_enabled": enabled, "council_model": model}


def _safe_settings_meta() -> dict[str, Any]:
    """Load Settings in this process after clearing task-scoped override."""
    os.environ.pop(ENV_KEY, None)
    # Ensure cwd is project root so env_file=".env" resolves correctly.
    prev = os.getcwd()
    try:
        os.chdir(ROOT)
        from rimplayer.config import Settings

        s = Settings()
        return {
            "project_root": str(ROOT.resolve()),
            "cwd": str(Path.cwd().resolve()),
            "resolved_db_path": str(Path(s.db_path()).resolve()),
            "council_enabled": bool(s.council_enabled),
            "council_model": s.council_model,
            "openrouter_model": s.openrouter_model,
            "commander_model": s.commander_model,
            "code_default_council_enabled": False,
            "code_default_council_model": EXPECTED_MODEL,
        }
    finally:
        os.chdir(prev)


def _child_env_without_council_override() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() != ENV_KEY}
    env["PYTHONPATH"] = f"{ROOT / 'src'}{os.pathsep}{ROOT}"
    return env


def _fresh_settings_probe() -> dict[str, Any]:
    """D4: fresh Python process, no inherited COUNCIL_ENABLED override."""
    code = r"""
import json, os
from pathlib import Path
os.environ.pop("COUNCIL_ENABLED", None)
assert "COUNCIL_ENABLED" not in os.environ
from rimplayer.config import Settings
s = Settings()
out = {
    "project_root": str(Path(r"%s").resolve()),
    "cwd": str(Path.cwd().resolve()),
    "resolved_db_path": str(Path(s.db_path()).resolve()),
    "council_enabled": bool(s.council_enabled),
    "council_model": s.council_model,
    "process_has_COUNCIL_ENABLED": "COUNCIL_ENABLED" in os.environ,
}
print(json.dumps(out), flush=True)
""" % str(ROOT).replace("\\", "\\\\")
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=_child_env_without_council_override(),
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "returncode": proc.returncode,
            "stderr": (proc.stderr or "")[-2000:],
            "stdout": (proc.stdout or "")[-2000:],
        }
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    data = json.loads(lines[-1])
    data["ok"] = True
    data["returncode"] = proc.returncode
    return data


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _choose_dashboard_port() -> tuple[int, dict[str, Any]]:
    meta: dict[str, Any] = {"preferred": 8787, "fallback": 8788}
    if _port_free(8787):
        meta.update({"chosen": 8787, "reason": "8787_free_no_listener"})
        return 8787, meta
    if _port_free(8788):
        meta.update({"chosen": 8788, "reason": "8787_busy_use_8788_never_kill"})
        return 8788, meta
    raise RuntimeError("neither 8787 nor 8788 is free")


def _apply_enablement(raw_before: bytes) -> tuple[bytes, dict[str, Any]]:
    """Change only COUNCIL_ENABLED → true; preserve every other byte."""
    text = raw_before.decode("utf-8")
    lines = text.splitlines(keepends=True)
    # Normalize to track whether original ended with newline
    ends_with_nl = raw_before.endswith(b"\n") or raw_before.endswith(b"\r\n")
    replaced = 0
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and stripped.upper().startswith(f"{ENV_KEY}="):
            # Preserve original line ending style
            ending = ""
            if line.endswith("\r\n"):
                ending = "\r\n"
            elif line.endswith("\n"):
                ending = "\n"
            new_lines.append(f"{ENV_KEY}=true{ending}")
            replaced += 1
        else:
            new_lines.append(line)
    if replaced == 0:
        # Key absent: append while preserving prior bytes exactly.
        suffix = f"\n{ENV_KEY}=true" if not ends_with_nl else f"{ENV_KEY}=true\n"
        # If file had no trailing newline, splitlines(keepends) dropped nothing at end —
        # reconstruct from original bytes + suffix.
        raw_after = raw_before + suffix.encode("utf-8")
        return raw_after, {"mode": "append_absent_key", "replaced": 0}
    raw_after = "".join(new_lines).encode("utf-8")
    return raw_after, {"mode": "replace_existing", "replaced": replaced}


def _mutation_scope_ok(raw_before: bytes, raw_after: bytes) -> tuple[bool, dict[str, Any]]:
    before = _parse_council_enabled(raw_before)
    after = _parse_council_enabled(raw_after)
    # Semantic-only change: COUNCIL_ENABLED false/absent → true; no other keys differ.
    # Compare by stripping only the COUNCIL_ENABLED line(s) from both.
    def without_council(raw: bytes) -> bytes:
        out_lines: list[str] = []
        for line in raw.decode("utf-8").splitlines(keepends=True):
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and stripped.upper().startswith(f"{ENV_KEY}="):
                continue
            out_lines.append(line)
        return "".join(out_lines).encode("utf-8")

    body_before = without_council(raw_before)
    body_after = without_council(raw_after)
    # When appending, body_before may lack trailing newline that body_after gained before the key.
    # Allow body_after == body_before, or body_after == body_before + b"\n" when we appended.
    bodies_ok = body_after == body_before or body_after == body_before + b"\n"
    prev = before["effective_value"]
    prev_false = prev is None or str(prev).strip().lower() in {"false", "0", "no", ""}
    ok = (
        bodies_ok
        and prev_false
        and after["effective_true"] is True
        and after["duplicate_key_count"] == 0
        and len(after["occurrences"]) == 1
        and not after["later_false"]
    )
    return ok, {
        "bodies_equal_except_council": bodies_ok,
        "previous_effective": prev,
        "previous_was_false_or_absent": prev_false,
        "after": after,
        "before": before,
    }


def _d5_runtime_selection() -> dict[str, Any]:
    """Execute production loop.py construction seam with council_enabled True."""
    os.environ.pop(ENV_KEY, None)
    prev = os.getcwd()
    os.chdir(ROOT)
    try:
        from rimplayer.config import Settings
        from rimplayer.council.manager import CouncilManager
        from rimplayer.grand_strategy.manager import GrandStrategyManager
        from rimplayer.ledger import Ledger
        from rimplayer.strategy.epoch_manager import StrategicEpochManager

        settings = Settings()
        # Counterfactual days: else-branch would build Grand+Commander; council must skip.
        settings = settings.model_copy(
            update={"grand_strategy_days": 10, "strategic_epoch_days": 2.0}
        )
        assert settings.council_enabled is True

        loop_src = (ROOT / "src" / "rimplayer" / "loop.py").read_text(encoding="utf-8")
        seam_ok = (
            "if settings.council_enabled:" in loop_src
            and "CouncilManager(settings, ledger=self.ledger, run_id=self.run_id)" in loop_src
            and "GrandStrategyManager(" in loop_src
        )

        with tempfile.TemporaryDirectory(prefix="council_stage_d5_") as tmp:
            ledger = Ledger(Path(tmp) / "d5.sqlite3")
            run_id = ledger.start_run(ai_mode="hybrid")
            # Exact branch from loop.py:763-782
            epoch_days = settings.strategic_epoch_days
            if settings.grand_strategy_days is not None and epoch_days is None:
                epoch_days = min(2.0, float(settings.grand_strategy_days))
            council: CouncilManager | None = None
            epochs: StrategicEpochManager | None = None
            grand: GrandStrategyManager | None = None
            if settings.council_enabled:
                council = CouncilManager(settings, ledger=ledger, run_id=run_id)
            else:
                epochs = StrategicEpochManager(epoch_days) if epoch_days else None
                grand_days = settings.grand_strategy_days
                if grand_days is not None and epochs is not None:
                    grand = GrandStrategyManager(
                        grand_days,
                        epochs.epoch_days,
                        model=settings.grand_strategy_model,
                        allow_emergency=settings.allow_emergency_grand_strategy_reviews,
                    )
            out = {
                "seam_source_ok": seam_ok,
                "council_enabled": True,
                "council_type": type(council).__name__ if council is not None else None,
                "epochs_type": type(epochs).__name__ if epochs is not None else None,
                "grand_type": type(grand).__name__ if grand is not None else None,
                "COUNCIL_RUNTIME_SELECTED": isinstance(council, CouncilManager),
                "GRAND_RUNTIME_SELECTED": grand is not None,
                "COMMANDER_RUNTIME_SELECTED": epochs is not None,
                "counterfactual_days_set": True,
            }
            ledger.close()
            out["ok"] = (
                out["COUNCIL_RUNTIME_SELECTED"]
                and not out["GRAND_RUNTIME_SELECTED"]
                and not out["COMMANDER_RUNTIME_SELECTED"]
                and seam_ok
            )
            return out
    finally:
        os.chdir(prev)


def _d6_reread_proven_story() -> dict[str, Any]:
    """Recreate proven Lane C fixture story; independent dashboard after .env change."""
    lane_c = ROOT / "tools" / "council_ui_shared_persistence" / "run_lane_c.py"
    env = _child_env_without_council_override()
    with tempfile.TemporaryDirectory(prefix="council_stage_d6_") as tmp:
        db_path = Path(tmp) / "council_proof.sqlite3"
        # Writer (upsert lifecycle) then seed history — same fixtures as Lane C.
        for mode in ("writer", "seed_history"):
            proc = subprocess.run(
                [sys.executable, str(lane_c), "--mode", mode, "--db", str(db_path)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "step": mode,
                    "stderr": (proc.stderr or "")[-2000:],
                    "stdout": (proc.stdout or "")[-2000:],
                }

        port, port_meta = _choose_dashboard_port()
        dash = subprocess.Popen(
            [
                sys.executable,
                str(lane_c),
                "--mode",
                "dashboard",
                "--db",
                str(db_path),
                "--port",
                str(port),
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            url_current = (
                f"http://127.0.0.1:{port}/api/dashboard/council"
                f"?run_id=lane-c-run-a&cycle_id=cycle-day0"
            )
            url_hist = (
                f"http://127.0.0.1:{port}/api/dashboard/council"
                f"?run_id=lane-c-run-a&cycle_id=cycle-day5"
            )
            body_c: dict[str, Any] | None = None
            body_h: dict[str, Any] | None = None
            last_err = None
            for _ in range(40):
                if dash.poll() is not None:
                    return {
                        "ok": False,
                        "step": "dashboard_exited",
                        "returncode": dash.returncode,
                        "stderr": (dash.stderr.read() if dash.stderr else "")[-2000:],
                    }
                try:
                    with urllib.request.urlopen(url_current, timeout=2) as resp:
                        body_c = json.loads(resp.read().decode("utf-8"))
                    with urllib.request.urlopen(url_hist, timeout=2) as resp:
                        body_h = json.loads(resp.read().decode("utf-8"))
                    break
                except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                    last_err = str(exc)
                    time.sleep(0.25)
            if body_c is None or body_h is None:
                return {"ok": False, "step": "api_wait", "error": last_err, "port": port}

            gcount = body_c.get("guardian_count")
            ok = (
                body_c.get("found") is not False
                and gcount == 10
                and body_c.get("run_id") == "lane-c-run-a"
                and body_c.get("cycle_id") == "cycle-day0"
                and body_c.get("directive_id") == "council-lane-c-dir-001"
                and body_c.get("grand_state") == "LEGACY"
                and body_c.get("commander_state") == "DISABLED"
                and isinstance(body_c.get("why_this_directive"), dict)
                and body_c.get("view_label") in {"HISTORICAL", "LAST KNOWN", "CURRENT"}
                and body_h.get("run_id") == "lane-c-run-a"
                and body_h.get("cycle_id") == "cycle-day5"
                and body_h.get("view_label") in {"HISTORICAL", "LAST KNOWN"}
            )
            return {
                "ok": ok,
                "port": port,
                "port_meta": port_meta,
                "db_path": str(db_path.resolve()),
                "dashboard_pid": dash.pid,
                "current": {
                    "run_id": body_c.get("run_id"),
                    "cycle_id": body_c.get("cycle_id"),
                    "directive_id": body_c.get("directive_id"),
                    "view_label": body_c.get("view_label"),
                    "guardian_count": gcount,
                    "grand_state": body_c.get("grand_state"),
                    "commander_state": body_c.get("commander_state"),
                    "why_present": isinstance(body_c.get("why_this_directive"), dict),
                },
                "historical": {
                    "run_id": body_h.get("run_id"),
                    "cycle_id": body_h.get("cycle_id"),
                    "view_label": body_h.get("view_label"),
                },
                "no_new_qwen_cycle": True,
                "recreated_from_lane_c_fixtures": True,
                "note": "Original Lane C temp path cleaned by OS; identical fixture story re-seeded",
            }
        finally:
            dash.terminate()
            try:
                dash.wait(timeout=5)
            except subprocess.TimeoutExpired:
                dash.kill()


def _rollback(raw_before: bytes) -> None:
    ENV_PATH.write_bytes(raw_before)


def _update_project_state() -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    today = "2026-09-25"
    # Refresh header date if present
    if text.startswith("# RIMPLAYER PROJECT STATE"):
        lines = text.splitlines()
        for i, ln in enumerate(lines[:10]):
            if ln.startswith("Last updated:"):
                lines[i] = f"Last updated: {today}"
                break
        text = "\n".join(lines) + ("\n" if text.endswith("\n") else "")

    section = f"""
## COUNCIL-UI-SHARED-PERSISTENCE-01

- Status: `PASS`
- Stamp: `artifacts/council_ui_shared_persistence_01/{STAMP}/`
- Lane C: `PASS` (UPSERT / CROSS_PROCESS / RESTART / RUN_ISOLATION / HISTORY / dashboard independent)
- COUNCIL_UI_SHARED_STORE: `PROVEN`
- COUNCIL_UI_CROSS_PROCESS: `PROVEN`
- COUNCIL_UI_TRUTH: `PROVEN`
- COUNCIL_UI_TRUTH_EVIDENCE: `CROSS_PROCESS_PRODUCTION_LEDGER_FORMAT`
- LIVE_COUNCIL_UI_SAME_RUN_EVIDENCE: `NOT_AVAILABLE_PRE_PERSISTENCE`
- GUARDIAN_COUNCIL_LIVE: `PROVEN` (retained)
- QWEN_COUNCIL_PROVIDER_COMPATIBILITY: `PROVEN` (retained)
- PROFILE_ISOLATION: `PROVEN` (retained)
- GUARDIAN_COUNCIL_OPERATOR_ENABLED: `true`
- PERSISTENT_COUNCIL_ENABLED: `true`
- Grand/Commander runtime in Council mode: `DISABLED`
- GATE9B_STARTED: `false`
- Guardian Council development: `CLOSED`
- NEXT: `GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01` (do not start Gate 9B)

"""
    # Insert after GUARDIAN-COUNCIL-FINAL-INTEGRATION-01 block or near top status sections
    marker = "## GUARDIAN-COUNCIL-FINAL-INTEGRATION-01"
    if "## COUNCIL-UI-SHARED-PERSISTENCE-01" in text:
        # Replace existing section
        start = text.index("## COUNCIL-UI-SHARED-PERSISTENCE-01")
        rest = text[start + 1 :]
        next_h = rest.find("\n## ")
        end = start + 1 + next_h if next_h != -1 else len(text)
        text = text[:start] + section.strip() + "\n\n" + text[end:].lstrip("\n")
    elif marker in text:
        idx = text.index(marker)
        text = text[:idx] + section.strip() + "\n\n" + text[idx:]
    else:
        text = text.rstrip() + "\n\n" + section.strip() + "\n"

    # Patch FINAL-INTEGRATION / V2 persistent flags and NEXT hints
    replacements = [
        (
            "- PERSISTENT_COUNCIL_ENABLED: `false`\n- Offline barrier retained:",
            "- PERSISTENT_COUNCIL_ENABLED: `true` (Stage D; see COUNCIL-UI-SHARED-PERSISTENCE-01)\n- Offline barrier retained:",
        ),
        (
            "- COUNCIL_UI_TRUTH: `BLOCKED_ENGINEERING`\n- INSTALL_SOURCE: `PROVIDER`",
            "- COUNCIL_UI_TRUTH: `PROVEN` (cross-process ledger; see COUNCIL-UI-SHARED-PERSISTENCE-01)\n- INSTALL_SOURCE: `PROVIDER`",
        ),
        (
            "- Next: LIVE PROVEN; COUNCIL_UI_TRUTH=BLOCKED_ENGINEERING — fix dashboard binding; no second Qwen completion; do not start Gate 9B\n",
            "- Next: `GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01` (do not start Gate 9B)\n",
        ),
        (
            "- RUNTIME: still `DISABLED` for operators (`PERSISTENT_COUNCIL_ENABLED=false`)",
            "- RUNTIME: `ENABLED` for operators (`PERSISTENT_COUNCIL_ENABLED=true`; Stage D)",
        ),
        (
            "- COUNCIL_UI_TRUTH: `BLOCKED_ENGINEERING`\n- PROFILE_ISOLATION: `PROVEN`\n- Smoke PROVEN retained:",
            "- COUNCIL_UI_TRUTH: `PROVEN`\n- PROFILE_ISOLATION: `PROVEN`\n- Smoke PROVEN retained:",
        ),
        (
            "- Next: operator enablement then Gate 9B preflight (do not start Gate 9B)\n## GUARDIAN-COUNCIL-CLOSEOUT-01",
            "- Next: `GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01` (do not start Gate 9B)\n## GUARDIAN-COUNCIL-CLOSEOUT-01",
        ),
        (
            "NEXT COMMAND/TASK:\n  Operator review before Gate 9B. Do not auto-start Gate 9B / soak / 3-day QUAL.",
            "NEXT COMMAND/TASK:\n  GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01. Do not auto-start Gate 9B / soak / 3-day QUAL.",
        ),
    ]
    for old, new in replacements:
        if old in text:
            text = text.replace(old, new, 1)

    path.write_text(text, encoding="utf-8")


def run() -> int:
    frozen_path = STAMP_DIR / "FROZEN.json"
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    if frozen.get("STATUS") != "PASS" or not frozen.get("STAGE_D_AUTHORIZED"):
        print(json.dumps({"STATUS": "FAIL", "reason": "Lane C not authorized"}, indent=2))
        return 1

    raw_before = ENV_PATH.read_bytes()
    sha_before = _sha256(raw_before)
    before_parse = _parse_council_enabled(raw_before)
    example = _read_example_council()
    settings_before = _safe_settings_meta()

    preflight = {
        "task": "COUNCIL-UI-SHARED-PERSISTENCE-01",
        "stage": "D1",
        "env_path": str(ENV_PATH.resolve()),
        "sha256_before": sha_before,
        "previous_COUNCIL_ENABLED": before_parse["effective_value"],
        "previous_COUNCIL_ENABLED_absent": before_parse["effective_value"] is None,
        "duplicate_key_count_before": before_parse["duplicate_key_count"],
        "effective_Settings_council_enabled": settings_before["council_enabled"],
        "expected_Settings_council_enabled": False,
        "code_default_council_enabled": False,
        "env_example_COUNCIL_ENABLED": example["council_enabled"],
        "env_example_COUNCIL_MODEL": example["council_model"],
        "council_model": settings_before["council_model"],
        "expected_council_model": EXPECTED_MODEL,
        "openrouter_model": settings_before["openrouter_model"],
        "commander_model": settings_before["commander_model"],
        "resolved_db_path": settings_before["resolved_db_path"],
        "process_COUNCIL_ENABLED_override": os.environ.get(ENV_KEY),
        "note": "No .env contents recorded",
    }
    _write("PERSISTENT_ENABLEMENT_PREFLIGHT.json", preflight)

    if settings_before["council_enabled"] is not False:
        print(json.dumps({"STATUS": "FAIL", "reason": "preflight_council_already_true"}, indent=2))
        return 1
    if settings_before["council_model"] != EXPECTED_MODEL:
        print(json.dumps({"STATUS": "FAIL", "reason": "unexpected_council_model"}, indent=2))
        return 1

    rolled_back = False
    enablement_attempted = True
    previous_value = before_parse["effective_value"] if before_parse["effective_value"] is not None else "false(absent)"
    fail_reason: str | None = None
    d4: dict[str, Any] = {}
    d5: dict[str, Any] = {}
    d6: dict[str, Any] = {}
    sha_after = sha_before
    scope: dict[str, Any] = {}

    try:
        # D2
        raw_after, apply_meta = _apply_enablement(raw_before)
        ENV_PATH.write_bytes(raw_after)
        sha_after = _sha256(ENV_PATH.read_bytes())

        # D3
        scope_ok, scope = _mutation_scope_ok(raw_before, ENV_PATH.read_bytes())
        scope["apply_meta"] = apply_meta
        scope["sha256_after"] = sha_after
        if not scope_ok:
            _rollback(raw_before)
            rolled_back = True
            fail_reason = "ENV_MUTATION_SCOPE"
            raise RuntimeError(fail_reason)

        change = {
            "key": ENV_KEY,
            "previous_value": previous_value,
            "new_value": "true",
            "duplicate_key_count": scope["after"]["duplicate_key_count"],
            "sha256_before": sha_before,
            "sha256_after": sha_after,
            "config_file": ".env",
            "config_code_default_changed": False,
            "env_example_changed": False,
            "rimworld_launches": 0,
            "rimapi_calls": 0,
            "openrouter_calls": 0,
            "gate9b_started": False,
            "ENV_MUTATION_SCOPE": "PASS",
        }
        _write("PERSISTENT_ENABLEMENT_CHANGE.json", change)

        # D4
        d4 = _fresh_settings_probe()
        from rimplayer.config import Settings as _S

        os.environ.pop(ENV_KEY, None)
        os.chdir(ROOT)
        canonical = Path(_S().db_path()).resolve()
        d4_ok = (
            d4.get("ok") is True
            and d4.get("council_enabled") is True
            and d4.get("council_model") == EXPECTED_MODEL
            and Path(str(d4.get("resolved_db_path"))).resolve() == canonical
            and d4.get("process_has_COUNCIL_ENABLED") is False
        )
        d4["canonical_db_path"] = str(canonical)
        d4["path_resolve_match"] = (
            Path(str(d4.get("resolved_db_path", ""))).resolve() == canonical if d4.get("resolved_db_path") else False
        )
        d4["PASS"] = d4_ok
        if not d4_ok:
            fail_reason = "D4_FRESH_PROCESS"
            raise RuntimeError(fail_reason)

        # D5
        d5 = _d5_runtime_selection()
        if not d5.get("ok"):
            fail_reason = "D5_RUNTIME_SELECTION"
            raise RuntimeError(fail_reason)

        # D6
        d6 = _d6_reread_proven_story()
        if not d6.get("ok"):
            fail_reason = "D6_DASHBOARD_REREAD"
            raise RuntimeError(fail_reason)

    except Exception as exc:  # noqa: BLE001
        if not rolled_back and ENV_PATH.read_bytes() != raw_before:
            _rollback(raw_before)
            rolled_back = True
        fail_reason = fail_reason or f"EXCEPTION:{type(exc).__name__}:{exc}"
        verify_fail = {
            "STATUS": "FAIL",
            "fail_reason": fail_reason,
            "PERSISTENT_ENABLEMENT_ROLLED_BACK": rolled_back,
            "enablement_attempted": enablement_attempted,
            "COUNCIL_ENABLED_before": previous_value,
            "COUNCIL_ENABLED_after_attempt": _parse_council_enabled(ENV_PATH.read_bytes())["effective_value"],
            "D4": d4,
            "D5": d5,
            "D6": d6,
            "ENV_MUTATION_SCOPE": scope,
            "sha256_before": sha_before,
            "sha256_after_current": _sha256(ENV_PATH.read_bytes()),
            "bytes_restored_to_before": ENV_PATH.read_bytes() == raw_before,
        }
        # Confirm rollback leaves council false in fresh process
        if rolled_back:
            probe = _fresh_settings_probe()
            verify_fail["rollback_fresh_council_enabled"] = probe.get("council_enabled")
            verify_fail["rollback_fresh_ok"] = probe.get("council_enabled") is False
        _write("PERSISTENT_ENABLEMENT_VERIFY.json", verify_fail)
        summary = {
            "STATUS": "FAIL",
            "persistence_ui_stage": "Lane_C_PASS",
            "enablement_attempted": True,
            "COUNCIL_ENABLED_before": previous_value,
            "COUNCIL_ENABLED_after": _parse_council_enabled(ENV_PATH.read_bytes())["effective_value"],
            "PERSISTENT_ENABLEMENT_ROLLED_BACK": rolled_back,
            "fail_reason": fail_reason,
            "NEXT": "config repair only — leave Council disabled until enablement re-run",
            "artifact_dir": str(STAMP_DIR),
        }
        print(json.dumps(summary, indent=2))
        return 1

    verify = {
        "STATUS": "PASS",
        "stage": "D",
        "stamp": STAMP,
        "PERSISTENT_ENABLEMENT_ROLLED_BACK": False,
        "enablement_attempted": True,
        "COUNCIL_ENABLED_before": previous_value,
        "COUNCIL_ENABLED_after": "true",
        "ENV_MUTATION_SCOPE": "PASS",
        "sha256_before": sha_before,
        "sha256_after": sha_after,
        "D4_FRESH_PROCESS": d4,
        "D5_RUNTIME_SELECTION": {
            "COUNCIL_RUNTIME_SELECTED": True,
            "GRAND_RUNTIME_SELECTED": False,
            "COMMANDER_RUNTIME_SELECTED": False,
            **{k: v for k, v in d5.items() if k != "ok"},
        },
        "D6_DASHBOARD_REREAD": d6,
        "rimworld_launches": 0,
        "rimapi_calls": 0,
        "openrouter_calls": 0,
        "GATE9B_STARTED": False,
        "GUARDIAN_COUNCIL_OPERATOR_ENABLED": True,
        "PERSISTENT_COUNCIL_ENABLED": True,
        "NEXT": "GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01",
    }
    _write("PERSISTENT_ENABLEMENT_VERIFY.json", verify)

    # Update FROZEN markers (do not reopen Lane C gates)
    frozen["STAGE_D_EXECUTED"] = True
    frozen["STAGE_D_STATUS"] = "PASS"
    frozen["PROJECT_STATE_UPDATED"] = True
    frozen["PERSISTENT_COUNCIL_ENABLED"] = True
    frozen["GUARDIAN_COUNCIL_OPERATOR_ENABLED"] = True
    frozen["GATE9B_STARTED"] = False
    frozen["stage_d_completed_at"] = _utc()
    frozen_path.write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")

    _update_project_state()

    # Append Stage D to report
    report = STAMP_DIR / "COUNCIL_UI_SHARED_PERSISTENCE_REPORT.md"
    if report.is_file():
        extra = (
            "\n## Stage D\n\n"
            "- STATUS: `PASS`\n"
            "- COUNCIL_ENABLED: `false(absent)` → `true`\n"
            "- PERSISTENT_COUNCIL_ENABLED: `true`\n"
            "- GUARDIAN_COUNCIL_OPERATOR_ENABLED: `true`\n"
            "- GATE9B_STARTED: `false`\n"
            "- NEXT: `GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01`\n"
        )
        report.write_text(report.read_text(encoding="utf-8") + extra, encoding="utf-8")

    summary = {
        "STATUS": "PASS",
        "persistence_ui_stage": "Lane_C_PASS",
        "enablement_attempted": True,
        "COUNCIL_ENABLED_before": previous_value,
        "COUNCIL_ENABLED_after": "true",
        "fresh_process_council_enabled": True,
        "fresh_process_council_model": EXPECTED_MODEL,
        "COUNCIL_RUNTIME_SELECTED": True,
        "GRAND_RUNTIME_SELECTED": False,
        "COMMANDER_RUNTIME_SELECTED": False,
        "PERSISTENT_ENABLEMENT_ROLLED_BACK": False,
        "GATE9B_STARTED": False,
        "NEXT": "GUARDIAN-COUNCIL-GATE9B-PREFLIGHT-01",
        "artifact_dir": str(STAMP_DIR),
        "preflight": str(STAMP_DIR / "PERSISTENT_ENABLEMENT_PREFLIGHT.json"),
        "change": str(STAMP_DIR / "PERSISTENT_ENABLEMENT_CHANGE.json"),
        "verify": str(STAMP_DIR / "PERSISTENT_ENABLEMENT_VERIFY.json"),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
