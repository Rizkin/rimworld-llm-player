from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rimplayer.models import ActionResult

WRITE_PROBE_KEYS = (
    "run_in_background",
    "unfocused_api_safe",
    "draft",
    "undraft",
    "work_priority",
    "work_priority_effectiveness",
    "growing",
    "blueprint",
    "stockpile",
    "equip",
    "goto",
    "medical",
    "bills",
    "pause",
    "save_load",
    "sse",
    "tree_harvest",
    "speed",
)

DONE_STATUSES = frozenset({"PASS", "ALREADY_SATISFIED", "SKIPPED", "FAIL_UPSTREAM"})


def empty_write_capabilities() -> dict[str, Any]:
    return {key: {"status": "NOT_RUN"} for key in WRITE_PROBE_KEYS}


def write_probe_path(artifacts_dir: Path) -> Path:
    return artifacts_dir / "probes" / "capabilities.json"


def load_write_capabilities(path: Path) -> dict[str, Any]:
    if not path.exists():
        return empty_write_capabilities()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return empty_write_capabilities()
    caps = empty_write_capabilities()
    for key, value in raw.items():
        caps[key] = value
    rib = caps.get("run_in_background")
    if isinstance(rib, dict):
        caps["run_in_background"] = normalize_run_in_background_entry(rib)
    return caps


def persist_write_capabilities(path: Path, caps: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(caps, indent=2, default=str), encoding="utf-8")


def step_done(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    return str(entry.get("status") or "") in DONE_STATUSES


def status_for_action(result: ActionResult) -> str:
    if result == ActionResult.ALREADY_SATISFIED:
        return "ALREADY_SATISFIED"
    if result in {ActionResult.SUCCESS, ActionResult.ACCEPTED_PENDING, ActionResult.PARTIAL_ACCEPTANCE}:
        return "PASS"
    return "FAIL"


def getter_enabled(data: object) -> bool:
    return data is True


def classify_run_in_background_verify(
    *,
    post_accepted: bool,
    getter_after: bool | None,
    cache_flushed: bool,
) -> str:
    """POST success + cached GET false is not a setter failure."""
    if not post_accepted:
        return "FAIL"
    if getter_after is True:
        return "PASS"
    if getter_after is False and cache_flushed:
        return "FALLBACK_PREFS"
    return "UNVERIFIED_CACHE_STALE"


def normalize_run_in_background_entry(entry: dict[str, Any]) -> dict[str, Any]:
    if (
        entry.get("status") == "FAIL"
        and entry.get("result") == "SUCCESS"
        and entry.get("run_in_background") is False
        and not entry.get("cache_flushed")
    ):
        updated = dict(entry)
        updated["status"] = "UNVERIFIED_CACHE_STALE"
        updated["reason"] = "POST accepted; getter false before uncached verify"
        return updated
    return entry


def unfocused_probe_record(ok_flags: list[bool]) -> dict[str, Any]:
    passed = len(ok_flags) >= 3 and all(ok_flags)
    return {
        "status": "PASS" if passed else "FAIL",
        "unfocused_api_safe": passed,
        "samples": list(ok_flags),
    }


def enabled_work_type(colonists: object, pawn_id: int) -> str | None:
    """Pick a live work type the pawn can actually receive a priority for."""
    if not isinstance(colonists, list):
        return None
    for item in colonists:
        if not isinstance(item, dict):
            continue
        pawn = item.get("pawn") or item.get("colonist") or {}
        if not isinstance(pawn, dict) or int(pawn.get("id") or 0) != pawn_id:
            continue
        info = item.get("detailes") or item.get("details") or item
        if not isinstance(info, dict):
            continue
        work_info = info.get("work_info") or info
        if not isinstance(work_info, dict):
            continue
        prios = work_info.get("work_priorities") or []
        if not isinstance(prios, list):
            continue
        for row in prios:
            if not isinstance(row, dict) or row.get("is_totally_disabled"):
                continue
            name = row.get("work_type") or row.get("work")
            if name:
                return str(name)
    return None
