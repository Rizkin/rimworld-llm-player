"""Survival-pack suite: food → combat-waves → temperature → power (one launch).

Functional FAIL is catalogued and the suite continues. RESET_FAIL stops the pack.
Does not run Gate 9B, five-day, or benchmark.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.config import Settings
from rimplayer.qualification.scenarios.artifacts import write_json, write_report_md
from rimplayer.qualification.scenarios.driver import (
    SURVIVAL_PACK_BASELINE_SAVE,
    ScenarioDriver,
)
from rimplayer.qualification.scenarios.phases import RunnerVerdict

SCENARIO_SLOTS: list[tuple[str, str, str]] = [
    ("food", "food", "run_food"),
    ("combat-waves", "combat", "run_combat_waves"),
    ("temperature", "temperature", "run_temperature"),
    ("power", "power", "run_power"),
]

# PRE50 survival-open: food / temperature / power only. Combat stays FROZEN.
SURVIVAL_OPEN_SLOTS: list[tuple[str, str, str]] = [
    ("food", "food", "run_food"),
    ("temperature", "temperature", "run_temperature"),
    ("power", "power", "run_power"),
]


def _severity_for(defect_id: str) -> str:
    if defect_id in {"SCENARIO_RESET_FAILED", "executor_firewall_broken"}:
        return "P0"
    if defect_id in {
        "FOOD_NOT_DETECTED",
        "FOOD_NO_RESPONSE",
        "FOOD_NO_EFFECT",
        "TEMP_NOT_DETECTED",
        "TEMP_NO_RESPONSE",
        "TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION",
        "POWER_DETECTION_TIMEOUT",
        "POWER_SETUP_FAILED",
    }:
        return "P1"
    if defect_id in {
        "FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE",
        "POWER_RECOVERY_NOT_IMPLEMENTED",
        "POWER_NO_SOURCE_ON_MAP",
        "BLOCKED_API_CAPABILITY",
        "BLOCKED_CAPABILITY",
        "BASELINE_BLOCKED_DIALOG",
    }:
        return "P2"
    return "P3"


def _defect_rows_from_catalogue(catalogue: object, *, source: str) -> list[dict[str, Any]]:
    """Real defect occurrences only.

    A descriptive legend dict (id → explanation) must never be ingested — iterating a
    dict yields keys and falsely catalogued FOOD_NOT_DETECTED / CTRL-001 / etc.
    """
    if not isinstance(catalogue, list):
        return []
    rows: list[dict[str, Any]] = []
    for row in catalogue:
        if isinstance(row, dict):
            defect_id = row.get("id") or row.get("defect")
            if defect_id:
                rows.append({"id": str(defect_id), "source": source, "meta": row})
        elif isinstance(row, str) and row.strip():
            rows.append({"id": row.strip(), "source": source})
    return rows


def _collect_defects(scenario: str, result: dict[str, Any], defects: dict[str, Any]) -> None:
    entries: list[dict[str, Any]] = []
    reason = str(result.get("reason") or "")
    verdict = str(result.get("verdict") or "")
    if verdict in {"FAIL", "BLOCKED", "BLOCKED_API_CAPABILITY", "BLOCKED_CLEANUP_CAPABILITY"}:
        if reason:
            entries.append({"id": reason, "source": "reason"})
    for row in result.get("failures") or []:
        if isinstance(row, dict) and row.get("category"):
            entries.append({"id": str(row["category"]), "source": "failures"})
    entries.extend(_defect_rows_from_catalogue(result.get("catalogue"), source="catalogue"))
    ctrl = result.get("controller_response") or {}
    entries.extend(_defect_rows_from_catalogue(ctrl.get("catalogue"), source="controller"))

    for item in entries:
        defect_id = item["id"]
        bucket = defects.setdefault(
            defect_id,
            {
                "id": defect_id,
                "severity": _severity_for(defect_id),
                "occurrence_count": 0,
                "scenarios": [],
                "ticks": [],
                "notes": [],
            },
        )
        bucket["occurrence_count"] = int(bucket["occurrence_count"]) + 1
        if scenario not in bucket["scenarios"]:
            bucket["scenarios"].append(scenario)
        ctrl = result.get("controller_response") or {}
        for key in ("detect_ticks", "response_ticks", "effect_ticks"):
            if ctrl.get(key) is not None:
                bucket["ticks"].append({key: ctrl.get(key), "scenario": scenario})


async def run_survival_pack_async(
    settings: Settings,
    *,
    slots: list[tuple[str, str, str]] | None = None,
    pack_name: str = "survival-pack",
) -> dict[str, Any]:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    pack_root = Path(settings.artifacts_dir) / "scenarios" / stamp / pack_name
    pack_root.mkdir(parents=True, exist_ok=True)
    selected = list(slots) if slots is not None else list(SCENARIO_SLOTS)
    total = len(selected)

    suite: dict[str, Any] = {
        "pack": pack_name,
        "stamp": stamp,
        "baseline_save": SURVIVAL_PACK_BASELINE_SAVE,
        "scenarios": [],
        "stopped_early": False,
        "stop_reason": None,
        "gate_9b_touched": False,
        "normal_profile_touched": False,
        "artifact_dir": str(pack_root),
        "slots": [name for name, _, _ in selected],
    }
    defects: dict[str, Any] = {}
    results: list[dict[str, Any]] = []

    driver = ScenarioDriver(settings)
    driver.survival_pack_mode = True
    driver.pack_baseline_name = SURVIVAL_PACK_BASELINE_SAVE

    for index, (name, subdir, method_name) in enumerate(selected, start=1):
        print(f"[{index}/{total}] {pack_name} -> {name}", flush=True)
        slot_dir = pack_root / subdir
        slot_dir.mkdir(parents=True, exist_ok=True)
        driver.artifact_dir = slot_dir
        run_fn: Callable[[], Awaitable[dict[str, Any]]] = getattr(driver, method_name)
        result = await run_fn()
        results.append(result)
        slot = {
            "index": index,
            "scenario": name,
            "subdir": subdir,
            "runner_verdict": result.get("runner_verdict"),
            "functional_verdict": result.get("verdict"),
            "reason": result.get("reason"),
            "suite_continue": result.get("suite_continue"),
            "reset_ok": (result.get("reset") or {}).get("ok"),
            "artifact_dir": str(slot_dir),
            "gate_9b_touched": bool(result.get("gate_9b_touched")),
            "normal_profile_touched": bool(result.get("normal_profile_touched")),
        }
        suite["scenarios"].append(slot)
        suite["gate_9b_touched"] = suite["gate_9b_touched"] or slot["gate_9b_touched"]
        suite["normal_profile_touched"] = (
            suite["normal_profile_touched"] or slot["normal_profile_touched"]
        )
        _collect_defects(name, result, defects)

        runner = str(result.get("runner_verdict") or "")
        if runner == RunnerVerdict.RESET_FAIL.value or result.get("suite_continue") is False:
            suite["stopped_early"] = True
            suite["stop_reason"] = "RESET_FAIL"
            print(f"STOP {pack_name} at {name}: RESET_FAIL", flush=True)
            break

    # Runner PASS iff every completed scenario had runner PASS, no profile/gate9b touch,
    # and no early stop.
    runners = [str(s.get("runner_verdict") or "") for s in suite["scenarios"]]
    all_runner_pass = bool(runners) and all(r == RunnerVerdict.PASS.value for r in runners)
    runner_verdict = (
        RunnerVerdict.PASS.value
        if all_runner_pass
        and not suite["stopped_early"]
        and not suite["gate_9b_touched"]
        and not suite["normal_profile_touched"]
        and len(suite["scenarios"]) == total
        else (
            RunnerVerdict.RESET_FAIL.value
            if suite["stop_reason"] == "RESET_FAIL"
            else RunnerVerdict.FAIL.value
        )
    )
    suite["runner_verdict"] = runner_verdict
    suite["functional_results"] = {
        s["scenario"]: s["functional_verdict"] for s in suite["scenarios"]
    }

    defects_list = sorted(defects.values(), key=lambda d: (d["severity"], d["id"]))
    write_json(pack_root / "suite.json", suite)
    write_json(pack_root / "DEFECTS.json", {"defects": defects_list, "count": len(defects_list)})

    title = pack_name.upper().replace("-", "-")
    summary_lines = [
        f"# {title} FINAL SUMMARY",
        "",
        f"- runner_verdict: `{runner_verdict}`",
        f"- scenarios_completed: `{len(suite['scenarios'])}/{total}`",
        f"- stopped_early: `{str(suite['stopped_early']).lower()}`",
        f"- stop_reason: `{suite.get('stop_reason')}`",
        f"- Gate 9B touched: `{str(suite['gate_9b_touched']).lower()}`",
        f"- Normal profile touched: `{str(suite['normal_profile_touched']).lower()}`",
        f"- baseline_save: `{SURVIVAL_PACK_BASELINE_SAVE}`",
        f"- artifact: `{pack_root}`",
        "",
        "## Per-scenario",
        "",
    ]
    for s in suite["scenarios"]:
        summary_lines.append(
            f"- [{s['index']}/{total}] `{s['scenario']}` runner=`{s['runner_verdict']}` "
            f"functional=`{s['functional_verdict']}` reason=`{s.get('reason')}` "
            f"reset_ok=`{s.get('reset_ok')}`"
        )
    summary_lines.extend(["", "## Defects", ""])
    if not defects_list:
        summary_lines.append("- (none)")
    else:
        for d in defects_list:
            summary_lines.append(
                f"- `{d['id']}` severity=`{d['severity']}` "
                f"count=`{d['occurrence_count']}` scenarios=`{d['scenarios']}`"
            )
    write_report_md(pack_root / "SUMMARY.md", summary_lines)

    return {
        "pack": pack_name,
        "verdict": runner_verdict,
        "runner_verdict": runner_verdict,
        "functional_results": suite["functional_results"],
        "scenarios": suite["scenarios"],
        "defects": defects_list,
        "stopped_early": suite["stopped_early"],
        "stop_reason": suite.get("stop_reason"),
        "gate_9b_touched": suite["gate_9b_touched"],
        "normal_profile_touched": suite["normal_profile_touched"],
        "artifact_dir": str(pack_root),
        "baseline_save": SURVIVAL_PACK_BASELINE_SAVE,
        "suite": suite,
    }


def run_survival_pack(settings: Settings) -> dict[str, Any]:
    return asyncio.run(run_survival_pack_async(settings))


def run_survival_open(settings: Settings) -> dict[str, Any]:
    """Food / temperature / power only. Combat frozen — not re-run."""
    return asyncio.run(
        run_survival_pack_async(
            settings,
            slots=SURVIVAL_OPEN_SLOTS,
            pack_name="survival-open",
        )
    )


def format_survival_pack_banner(verdict: str) -> str:
    bar = "=" * 52
    return f"{bar}\n  QUALIFICATION SURVIVAL-PACK  [{verdict}]\n{bar}"


def format_survival_open_banner(verdict: str) -> str:
    bar = "=" * 52
    return f"{bar}\n  QUALIFICATION SURVIVAL-OPEN  [{verdict}]\n{bar}"


__all__ = [
    "SURVIVAL_OPEN_SLOTS",
    "format_survival_open_banner",
    "format_survival_pack_banner",
    "run_survival_open",
    "run_survival_pack",
    "run_survival_pack_async",
]
