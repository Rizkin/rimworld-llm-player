"""Classify the live RIMAPI endpoint dump into a player-bot capability catalogue.

Authority is the installed endpoint list (GET /api/v1/dev/endpoints, saved as
artifacts/rimapi_live/endpoints.json). Docs are not consulted. A route is a player
action only when it is an allowlisted AllowedMutation, and admin/cheat only when it
is on FORBIDDEN_ROUTES. Anything else that writes is UNKNOWN: present in RIMAPI,
not yet a bot action and not yet forbidden.

This module never calls RIMAPI.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rimplayer.alert_kinds import AlertKind
from rimplayer.authorization import FORBIDDEN_ROUTES, allowed_mutations
from rimplayer.state import DerivedMetrics

CLASS_READ = "READ"
CLASS_PLAYER = "PLAYER_ACTION"
CLASS_ADMIN = "ADMIN_FORBIDDEN"
CLASS_SYSTEM = "SYSTEM_INTERNAL"
CLASS_UNKNOWN = "UNKNOWN"

# Limitations that are properties of our allowlist/DTO, not guessed upstream behavior.
_LIMITATIONS: dict[str, str] = {
    "set_draft": "DraftStatusRequest allows only pawn_id and is_drafted.",
    "bill_add": "Allowlisted with BillAddQuery.building_id; meal tools stay hidden until P005 EFFECT_VERIFIED.",
    "direct_pawn_job": "job_def is limited to Goto, Equip, AttackMelee, AttackStatic, Wait_Combat.",
    "equip_generic_job": "job_def Equip on POST /pawn/job; specialized /jobs/make/equip is a separate semantic.",
    "designate_area": "type is limited to harvest, hunt, mine, deconstruct.",
    "toggle_building_power": "BuildingPowerQuery.buildingId is StrictStr (allowlist exception to integer ids).",
    "cache_clear": "diagnostic_only; not a gameplay action.",
    "cache_disable": "diagnostic_only; not a gameplay action.",
    "cache_enable": "diagnostic_only; not a gameplay action.",
}


def load_endpoint_dump(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"endpoint dump {path} is not a list")
    rows = [row for row in payload if isinstance(row, dict) and row.get("method") and row.get("path")]
    if not rows:
        raise ValueError(f"endpoint dump {path} has no method/path rows")
    return rows


def classify_endpoint(method: str, path: str) -> str:
    key = (method.upper(), path)
    if key in FORBIDDEN_ROUTES:
        return CLASS_ADMIN
    if key in allowed_mutations():
        return CLASS_PLAYER
    if method.upper() == "GET":
        return CLASS_READ
    if path.startswith("/api/v1/dev/"):
        return CLASS_SYSTEM
    return CLASS_UNKNOWN


def build_catalogue(endpoints: list[dict[str, Any]], *, source: str) -> dict[str, Any]:
    classified: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in endpoints:
        method = str(row["method"]).upper()
        path = str(row["path"])
        seen.add((method, path))
        classified.append(
            {
                "method": method,
                "path": path,
                "description": row.get("description"),
                "category": row.get("category"),
                "classification": classify_endpoint(method, path),
                "deprecated": bool(row.get("is_deprecated")),
            }
        )
    for method, path in sorted(FORBIDDEN_ROUTES):
        if (method, path) not in seen:
            classified.append(
                {
                    "method": method,
                    "path": path,
                    "description": None,
                    "category": None,
                    "classification": CLASS_ADMIN,
                    "deprecated": False,
                    "in_live_dump": False,
                }
            )
    for key, mutation in sorted(allowed_mutations().items()):
        if key not in seen:
            classified.append(
                {
                    "method": mutation.method,
                    "path": mutation.route,
                    "description": None,
                    "category": None,
                    "classification": CLASS_PLAYER,
                    "deprecated": False,
                    "in_live_dump": False,
                }
            )
    counts: dict[str, int] = {}
    for row in classified:
        counts[row["classification"]] = counts.get(row["classification"], 0) + 1
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "source": source,
        "authority": "live GET /api/v1/dev/endpoints dump; classification from the allowlist and FORBIDDEN_ROUTES",
        "endpoint_rows_in_dump": len(endpoints),
        "class_counts": counts,
        "endpoints": classified,
        "player_actions": _player_actions(),
    }


def _player_actions() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for mutation in allowed_mutations().values():
        for semantic in sorted(mutation.semantics):
            rows.append(
                {
                    "semantic": semantic,
                    "read_or_write": "write",
                    "method": mutation.method,
                    "path": mutation.route,
                    "request_dto": mutation.request_model.__name__,
                    "query_dto": mutation.query_model.__name__ if mutation.query_model else None,
                    "allowed_enums": (
                        {key: sorted(values) for key, values in mutation.allowed_enums.items()}
                        if mutation.allowed_enums
                        else None
                    ),
                    "diagnostic_only": mutation.diagnostic_only,
                    "player_equivalent": not mutation.diagnostic_only,
                    "allowed_by_bot": True,
                    "live_tested": False,
                    "known_limitations": _LIMITATIONS.get(semantic),
                    "certification": "NOT_TESTABLE",
                }
            )
    return rows


def observation_catalogue(endpoints: list[dict[str, Any]]) -> dict[str, Any]:
    reads: dict[str, list[str]] = {}
    for row in endpoints:
        if str(row.get("method") or "").upper() != "GET":
            continue
        category = str(row.get("category") or "uncategorized")
        reads.setdefault(category, []).append(str(row["path"]))
    return {
        "reads_by_category": {key: sorted(set(paths)) for key, paths in sorted(reads.items())},
        "derived_facts": sorted(DerivedMetrics.model_fields),
        "alert_kinds": [kind.value for kind in AlertKind],
        "note": (
            "Derived facts are computed by compute_derived from normalized observations. They are not RIMAPI fields."
        ),
    }


def render_matrix(catalogue: dict[str, Any]) -> str:
    counts = catalogue["class_counts"]
    lines = [
        "# Capability matrix",
        "",
        f"Generated {catalogue['generated_at']} from `{catalogue['source']}`.",
        f"Dump rows: {catalogue['endpoint_rows_in_dump']}.",
        "",
        "| Class | Count | Meaning |",
        "| --- | --- | --- |",
        f"| READ | {counts.get(CLASS_READ, 0)} | GET in the live dump |",
        f"| PLAYER_ACTION | {counts.get(CLASS_PLAYER, 0)} | allowlisted mutation the bot may perform |",
        f"| ADMIN_FORBIDDEN | {counts.get(CLASS_ADMIN, 0)} | present or policy-forbidden; the bot must not call |",
        f"| SYSTEM_INTERNAL | {counts.get(CLASS_SYSTEM, 0)} | `/dev/` write that is not a gameplay cheat |",
        f"| UNKNOWN | {counts.get(CLASS_UNKNOWN, 0)} | write in the dump that is neither allowlisted nor forbidden |",
        "",
        "UNKNOWN routes need a decision before any controller uses them. They are not player actions.",
        "",
        "## Player actions",
        "",
        "| Semantic | Route | DTO | Bot | Live certified | Limitation |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for action in catalogue["player_actions"]:
        lines.append(
            "| {semantic} | `{method} {path}` | {dto} | allow | {cert} | {limit} |".format(
                semantic=action["semantic"],
                method=action["method"],
                path=action["path"],
                dto=action["request_dto"],
                cert=action["certification"],
                limit=action["known_limitations"] or "",
            )
        )
    lines.extend(["", "## Admin / cheat (bot must not call)", ""])
    for row in catalogue["endpoints"]:
        if row["classification"] != CLASS_ADMIN:
            continue
        missing = "" if row.get("in_live_dump", True) else " (not in this dump)"
        lines.append(f"- `{row['method']} {row['path']}`{missing}")
    lines.extend(["", "## Unknown writes (not a player action, not yet forbidden)", ""])
    for row in catalogue["endpoints"]:
        if row["classification"] != CLASS_UNKNOWN:
            continue
        lines.append(f"- `{row['method']} {row['path']}` — {row.get('description') or row.get('category') or ''}")
    lines.append("")
    return "\n".join(lines)


def evidence_certification(catalogue: dict[str, Any], artifacts_dir: Path) -> dict[str, Any]:
    """Grade actions from saved route_counts. Does not call RIMAPI and never returns PASS."""
    observed = _observed_routes(artifacts_dir / "rimapi_live")
    actions: list[dict[str, Any]] = []
    for action in catalogue["player_actions"]:
        hits = observed.get(str(action["path"]), [])
        if hits:
            status = "OBSERVED"
            reason = f"a saved report counted this route in {hits[0]}"
        else:
            status = "NOT_TESTABLE"
            reason = "no saved route_counts for this route; certify does not POST"
        actions.append(
            {
                "semantic": action["semantic"],
                "status": status,
                "reason": reason,
                "evidence": hits[:3],
            }
        )
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "mode": "artifact_evidence",
        "reason": (
            "OBSERVED means a previous live report counted the route. "
            "It is not a staged arrange/read/act/verify pass. This command does not POST."
        ),
        "actions": actions,
    }


def _observed_routes(directory: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("*.json")):
        if path.name in {"endpoints.json"} or "docs" in path.name or path.stat().st_size > 1_000_000:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for route, count in _route_count_items(payload):
            if count > 0:
                found.setdefault(route, []).append(path.name)
    return found


def _route_count_items(payload: Any) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    if isinstance(payload, dict):
        counts = payload.get("route_counts")
        if isinstance(counts, dict):
            for route, count in counts.items():
                if isinstance(route, str) and isinstance(count, int):
                    found.append((route, count))
        for value in payload.values():
            found.extend(_route_count_items(value))
    elif isinstance(payload, list):
        for item in payload:
            found.extend(_route_count_items(item))
    return found


def certification_stub(catalogue: dict[str, Any]) -> dict[str, Any]:
    """Record that this pass did not perform actions.

    A PASS here would require arrange / read-before / ActionExecutor / independent
    read-after / replay. That is a live colony procedure, not a classification.
    """
    return {
        "generated_at": catalogue["generated_at"],
        "mode": "not_executed",
        "reason": ("capabilities certify was not run against a colony. Classification is not certification."),
        "actions": [
            {
                "semantic": action["semantic"],
                "status": "NOT_TESTABLE",
                "reason": "no staged colony in this pass",
            }
            for action in catalogue["player_actions"]
        ],
    }


def write_catalogue(artifacts_dir: Path, dump_path: Path, *, matrix_path: Path | None = None) -> dict[str, Any]:
    endpoints = load_endpoint_dump(dump_path)
    catalogue = build_catalogue(endpoints, source=str(dump_path))
    out = artifacts_dir / "capabilities"
    out.mkdir(parents=True, exist_ok=True)
    (out / "action_catalog.json").write_text(
        json.dumps(
            {
                "generated_at": catalogue["generated_at"],
                "source": catalogue["source"],
                "authority": catalogue["authority"],
                "class_counts": catalogue["class_counts"],
                "player_actions": catalogue["player_actions"],
                "endpoints": catalogue["endpoints"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "observation_catalog.json").write_text(
        json.dumps(observation_catalogue(endpoints), indent=2),
        encoding="utf-8",
    )
    (out / "certification.json").write_text(
        json.dumps(certification_stub(catalogue), indent=2),
        encoding="utf-8",
    )
    matrix = matrix_path or (out / "CAPABILITY_MATRIX.md")
    matrix.write_text(render_matrix(catalogue), encoding="utf-8")
    return catalogue
