"""Offline qualify module for ``intelligence-runtime`` (P50-01).

Live run happens in Phase 3. This module exposes ``run_offline_selfcheck`` and
``cmd_qualify_intelligence_runtime`` for CLI SCR wiring:

  python -m rimplayer qualify intelligence-runtime

Never opens live RIMAPI. Never mutates. Gate 9B / soak untouched.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.intelligence.adapters import brief_identity_dict
from rimplayer.intelligence.fixtures_runtime import (
    T0_EMPTY,
    T1_STARTUP,
    T2_STRATEGIC,
    T3_NEW_PAWN,
    T4_COMMANDER,
    T5_GRAND,
    T6_MAP_CHANGE,
    build_scenario,
    run_fake_loop_cycles,
)
from rimplayer.intelligence.runtime import IntelligenceRuntime
from rimplayer.intelligence.store import IntelligenceStore

ARTIFACT_DIR = Path("artifacts") / "pre50" / "intelligence_runtime"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )


def run_offline_selfcheck(
    *,
    artifact_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """T0–T6 + fake-loop self-check. Returns summary dict (ok=True/False)."""
    out_dir = artifact_dir or ARTIFACT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    store_path = db_path or (out_dir / "intelligence_runtime_selfcheck.db")
    if store_path.exists():
        store_path.unlink()

    store = IntelligenceStore(store_path)
    runtime = IntelligenceRuntime(
        store, run_id="p50-01-offline", timeline_id="tl-offline"
    )
    checks: list[dict[str, str]] = []

    try:
        scenarios = [
            ("T0", T0_EMPTY, "on_startup_playing"),
            ("T1", T1_STARTUP, "on_startup_playing"),
            ("T2", T2_STRATEGIC, "on_strategic_poll"),
            ("T3", T3_NEW_PAWN, "on_event"),
            ("T4", T4_COMMANDER, "before_commander"),
            ("T5", T5_GRAND, "before_grand"),
            ("T6", T6_MAP_CHANGE, "on_startup_playing"),
        ]
        for label, name, hook in scenarios:
            built = build_scenario(name)
            state = built["state"]
            raw = built["raw"]
            fp = built["map_fingerprint"]
            if hook == "on_startup_playing":
                result = runtime.on_startup_playing(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            elif hook == "on_strategic_poll":
                result = runtime.on_strategic_poll(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            elif hook == "before_commander":
                result = runtime.before_commander(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            elif hook == "before_grand":
                result = runtime.before_grand(
                    state, raw=raw, map_fingerprint=fp, bundle=built.get("bundle")
                )
            else:
                from rimplayer.intelligence.models.persistence import RefreshTrigger

                result = runtime.on_event(
                    state,
                    [RefreshTrigger.NEW_PAWN],
                    raw=raw,
                    map_fingerprint=fp,
                    bundle=built.get("bundle"),
                )
            status = "PASS" if result.intelligence_snapshot_id else "FAIL"
            checks.append(
                {
                    "id": label,
                    "status": status,
                    "detail": (
                        f"class={result.refresh_class} "
                        f"domains={len(result.plan.domains)} "
                        f"rows={result.rows_written}"
                    ),
                }
            )

        loop = run_fake_loop_cycles(runtime, cycles=12)
        checks.append(
            {
                "id": "FAKE_LOOP",
                "status": "PASS" if loop["ok"] else "FAIL",
                "detail": (
                    f"cycles={loop['cycles']} deltas={loop['delta_count']} "
                    f"rows={loop['rows_written']}"
                ),
            }
        )

        grand = runtime.grand_brief(planner_tick=10_000_000)
        commander = runtime.commander_brief(planner_tick=10_000_000)
        checks.append(
            {
                "id": "BRIEFS",
                "status": "PASS" if grand.intelligence_snapshot_id else "FAIL",
                "detail": json.dumps(
                    {
                        "grand": brief_identity_dict(grand),
                        "commander": brief_identity_dict(commander),
                    },
                    default=str,
                )[:240],
            }
        )

        schema_ok = store.schema_version() >= 2
        checks.append(
            {
                "id": "SCHEMA_V2",
                "status": "PASS" if schema_ok else "FAIL",
                "detail": f"schema_version={store.schema_version()}",
            }
        )

        hard_fail = any(c["status"] == "FAIL" for c in checks)
        summary: dict[str, Any] = {
            "ok": not hard_fail,
            "suite": "qualify_intelligence_runtime",
            "mode": "OFFLINE_SELFCHECK",
            "started_at": _now(),
            "store_path": str(store_path),
            "checks": checks,
            "perf": runtime.perf.snapshot(),
            "live_rimapi": False,
            "mutations": 0,
            "gate9b_touched": False,
            "result": "OFFLINE_PASS" if not hard_fail else "OFFLINE_FAIL",
        }
        _write_json(out_dir / "OFFLINE_SELFCHECK.json", summary)
        return summary
    finally:
        store.close()


def cmd_qualify_intelligence_runtime() -> int:
    """CLI entry used after SCR wires ``qualify intelligence-runtime``."""
    summary = run_offline_selfcheck()
    print(
        f"intelligence-runtime {summary.get('result')} "
        f"ok={summary.get('ok')} artifact={ARTIFACT_DIR}"
    )
    for row in summary.get("checks") or []:
        print(f"  {row['id']} {row['status']}: {row['detail']}")
    return 0 if summary.get("ok") else 1
