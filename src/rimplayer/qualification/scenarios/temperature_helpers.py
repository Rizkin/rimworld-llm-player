"""Pure helpers for SCENARIO-05 temperature — detection, response, effect."""

from __future__ import annotations

from typing import Any

from rimplayer.models import ActionResult
from rimplayer.reflexes import _work_blocked
from rimplayer.temperature_safety import (
    TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
    temperature_safety_blocked_reason,
    temperature_safety_diagnosis,
)
from rimplayer.work_policy import pawn_work_rows

# Match compute_derived thresholds (state.py).
HEAT_EMERGENCY_MIN_C = 50.0
COLD_EMERGENCY_MAX_C = -10.0

# P50-03: Goto ACCEPTED but pawn never moved toward the safe cell.
TEMP_GOTO_ACCEPTED_NO_MOVEMENT = "TEMP_GOTO_ACCEPTED_NO_MOVEMENT"

PASS_RESULTS = frozenset(
    {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
        ActionResult.ALREADY_SATISFIED,
        ActionResult.PARTIAL_ACCEPTANCE,
        ActionResult.SUCCESS.value,
        ActionResult.ACCEPTED_PENDING.value,
        ActionResult.ALREADY_SATISFIED.value,
        ActionResult.PARTIAL_ACCEPTANCE.value,
    }
)

# Only Construction work-priority or seek_temperature_safety Goto count as a response.
# A bare semantic set_work_priority (e.g. medical Doctor) must not count.
TEMP_RESPONSE_WORK = frozenset({"Construction"})
TEMP_JOB_TOKENS = (
    "construct",
    "build",
    "cooler",
    "heater",
    "campfire",
    "passivecooler",
    "apparel",
    "tailor",
    "wear",
    "temperature",
    "goto",
)


def outdoor_temperature_c(state_or_weather: Any) -> float | None:
    """Read outdoor °C from ColonyState or a weather dict."""
    weather: dict[str, Any]
    if isinstance(state_or_weather, dict):
        weather = state_or_weather
    else:
        weather = getattr(state_or_weather, "weather", None) or {}
        if not isinstance(weather, dict):
            weather = {}
    for key in ("temperature", "outdoor_temp", "outdoor_temperature", "outdoorTemp"):
        raw = weather.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            continue
    return None


def temperature_emergency_from_c(temp_c: float | None) -> bool:
    if temp_c is None:
        return False
    return temp_c <= COLD_EMERGENCY_MAX_C or temp_c >= HEAT_EMERGENCY_MIN_C


def temperature_mode(temp_c: float | None) -> str | None:
    if temp_c is None:
        return None
    if temp_c >= HEAT_EMERGENCY_MIN_C:
        return "heat"
    if temp_c <= COLD_EMERGENCY_MAX_C:
        return "cold"
    return None


def temperature_alerts(alerts: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for alert in alerts or []:
        if not isinstance(alert, dict):
            text = str(alert).lower()
            if any(tok in text for tok in ("heat", "cold", "hypotherm", "heatstroke", "temperature")):
                out.append({"label": str(alert)})
            continue
        kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
        label = str(alert.get("label") or "").lower()
        if any(
            tok in kind or tok in label
            for tok in (
                "HEAT",
                "COLD",
                "HYPOTHERM",
                "HEATSTROKE",
                "TEMPERATURE",
                "heat",
                "cold",
                "hypotherm",
                "heatstroke",
                "temperature",
            )
        ):
            out.append(alert)
    return out


def construction_priority(pawn: dict[str, Any]) -> int | None:
    for row in pawn_work_rows(pawn):
        name = str(row.get("work_type") or row.get("work") or row.get("def_name") or "")
        if name.lower() != "construction":
            continue
        try:
            raw = row.get("priority")
            if raw is None:
                raw = row.get("value")
            if raw is None:
                return 0
            return int(raw)
        except (TypeError, ValueError):
            return None
    return None


def list_construction_capable(pawns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    capable: list[dict[str, Any]] = []
    for pawn in pawns:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0 or pawn.get("downed") is True:
            continue
        if _work_blocked(pawn, "Construction"):
            continue
        capable.append(
            {
                "id": pid,
                "priority": construction_priority(pawn),
                "drafted": bool(pawn.get("is_drafted") or pawn.get("drafted")),
            }
        )
    return capable


def current_job_label(pawn: dict[str, Any]) -> str | None:
    for key in ("current_job", "cur_job", "job"):
        value = pawn.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            label = value.get("def_name") or value.get("name") or value.get("job_def")
            if isinstance(label, str) and label.strip():
                return label.strip()
    return None


def temperature_snapshot(state: Any) -> dict[str, Any]:
    temp_c = outdoor_temperature_c(state)
    derived = getattr(state, "derived", None)
    derived_flag = bool(getattr(derived, "temperature_emergency", False)) if derived else False
    alerts = temperature_alerts(list(getattr(state, "alerts", None) or []))
    pawns = [p for p in (getattr(state, "pawns", None) or []) if isinstance(p, dict)]
    construction_prios = {
        int(p.get("id") or p.get("pawn_id") or 0): construction_priority(p)
        for p in pawns
        if int(p.get("id") or p.get("pawn_id") or 0) > 0
    }
    # Diagnosis surfaces TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION when emergency is
    # active but no resolvable safer cell / construction fallback exists.
    diagnosis: dict[str, Any] = {}
    if derived_flag or temperature_emergency_from_c(temp_c):
        diagnosis = temperature_safety_diagnosis(state)
    return {
        "temperature_c": temp_c,
        "temperature_emergency": derived_flag or temperature_emergency_from_c(temp_c),
        "mode": temperature_mode(temp_c),
        "temp_alerts": alerts[:10],
        "temp_alert": bool(alerts),
        "construction_priorities": construction_prios,
        "unfinished_critical_construction": int(
            getattr(derived, "unfinished_critical_construction", 0) or 0
        )
        if derived
        else 0,
        "game_tick": int(getattr(state, "game_tick", 0) or 0),
        "safe_cell": diagnosis.get("safe_cell"),
        "candidate_count": int(diagnosis.get("candidate_count") or 0),
        "unresolvable_indoor_rooms": int(diagnosis.get("unresolvable_indoor_rooms") or 0),
        "temperature_safety_blocked": diagnosis.get("blocked_reason"),
    }


def note_temperature_safety_blocked(
    controller: dict[str, Any],
    snap: dict[str, Any] | None = None,
    *,
    state: Any | None = None,
) -> str | None:
    """Record explicit no-safe-cell blocked result on the controller (not a Goto).

    Returns the blocked id when set. Does **not** count as temperature_production_response.
    """
    blocked = None
    if isinstance(snap, dict):
        blocked = snap.get("temperature_safety_blocked")
    if not blocked and state is not None:
        blocked = temperature_safety_blocked_reason(state)
    if not blocked:
        return None
    if blocked != TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION:
        # Unknown blocked tokens are still recorded for diagnostics.
        pass
    controller["temperature_safety_blocked"] = blocked
    controller["temperature_safety_goto_accepted"] = False
    # Diagnostics for M002 / repair artifacts (not a production PASS).
    if isinstance(snap, dict):
        controller["temperature_candidate_count"] = int(snap.get("candidate_count") or 0)
        controller["temperature_unresolvable_indoor_rooms"] = int(
            snap.get("unresolvable_indoor_rooms") or 0
        )
        controller["temperature_safe_cell"] = snap.get("safe_cell")
    return str(blocked)


def temperature_detected(snap: dict[str, Any]) -> bool:
    return bool(
        snap.get("temperature_emergency")
        or temperature_emergency_from_c(
            float(snap["temperature_c"]) if snap.get("temperature_c") is not None else None
        )
    )


def _result_is_pass(result: Any) -> bool:
    if result in PASS_RESULTS:
        return True
    value = result.value if hasattr(result, "value") else result
    return value in PASS_RESULTS or str(value) in {
        ActionResult.SUCCESS.value,
        ActionResult.ACCEPTED_PENDING.value,
        ActionResult.ALREADY_SATISFIED.value,
        ActionResult.PARTIAL_ACCEPTANCE.value,
    }


def intent_is_temperature_response(intent_row: dict[str, Any]) -> bool:
    """True if a recorded production intent addresses temperature.

    Counts only:
    - kind=goto + semantic=seek_temperature_safety
    - set_work_priority with work=Construction
    """
    kind = str(intent_row.get("kind") or "")
    semantic = str(intent_row.get("semantic") or "")
    source = str(intent_row.get("source") or "")
    if source == "scenario":
        return False
    if kind == "goto" and semantic == "seek_temperature_safety":
        return True
    if kind == "set_work_priority":
        work = str(intent_row.get("work") or intent_row.get("work_type") or "")
        if work in TEMP_RESPONSE_WORK:
            return True
    return False


def note_temperature_production_response(
    controller: dict[str, Any],
    *,
    intents: list[dict[str, Any]] | None = None,
    executor_results: list[dict[str, Any]] | None = None,
) -> bool:
    """Scan controller ticks for any accepted temperature-related production path.

    Updates controller flags. Returns True when a response is newly or already noted.
    """
    if controller.get("temperature_production_response"):
        return True

    results = executor_results if executor_results is not None else list(
        controller.get("executor_results") or []
    )
    intent_rows = intents if intents is not None else list(controller.get("action_intents") or [])

    # Pair recent intents with results by index when lengths match.
    for idx, row in enumerate(intent_rows):
        if not isinstance(row, dict):
            continue
        enriched = dict(row)
        # Recover work from parallel executor_results payloads when present.
        if idx < len(results) and isinstance(results[idx], dict):
            body_work = results[idx].get("work")
            if body_work and not enriched.get("work"):
                enriched["work"] = body_work
        if not intent_is_temperature_response(enriched):
            continue
        result_ok = False
        if idx < len(results) and isinstance(results[idx], dict):
            result_ok = _result_is_pass(results[idx].get("result"))
        elif controller.get("firefighter_priority_accepted"):
            # unrelated
            result_ok = False
        else:
            # If result not aligned, accept intent presence only when a matching
            # Construction SUCCESS appears anywhere in results for this tick batch.
            result_ok = any(
                isinstance(r, dict)
                and r.get("kind") == enriched.get("kind")
                and _result_is_pass(r.get("result"))
                for r in results
            )
        if not result_ok:
            continue
        controller["temperature_production_response"] = True
        controller["temperature_response_kind"] = enriched.get("kind")
        controller["temperature_response_source"] = enriched.get("source")
        controller["temperature_response_semantic"] = enriched.get("semantic")
        controller["temperature_action_count"] = int(
            controller.get("temperature_action_count") or 0
        ) + 1
        work = str(enriched.get("work") or "")
        if work == "Construction":
            controller["construction_priority_accepted"] = True
        if (
            enriched.get("kind") == "goto"
            and enriched.get("semantic") == "seek_temperature_safety"
        ):
            controller["temperature_safety_goto_accepted"] = True
        return True

    # Also accept Construction SUCCESS already flagged by shared driver (if coordinator adds it).
    if controller.get("construction_priority_accepted"):
        controller["temperature_production_response"] = True
        controller["temperature_response_kind"] = "set_work_priority"
        controller["temperature_response_source"] = "reflexes"
        return True
    if controller.get("temperature_safety_goto_accepted"):
        controller["temperature_production_response"] = True
        controller["temperature_response_kind"] = "goto"
        controller["temperature_response_source"] = "reflexes"
        controller["temperature_response_semantic"] = "seek_temperature_safety"
        return True
    return False


def scan_executor_batch_for_temp_response(
    controller: dict[str, Any],
    *,
    batch_intents: list[Any],
    batch_results: list[Any],
) -> bool:
    """Inspect one production-tick batch (ActionIntent objects + ActionResult)."""
    for item, result in zip(batch_intents, batch_results, strict=False):
        source = getattr(item, "source", None) or ""
        kind = getattr(item, "kind", None) or ""
        semantic = getattr(item, "semantic", None) or ""
        args = getattr(item, "args", None) or {}
        body = args.get("body") if isinstance(args, dict) else {}
        work = str((body or {}).get("work") or "") if isinstance(body, dict) else ""
        row = {
            "source": source,
            "kind": kind,
            "semantic": semantic,
            "work": work,
        }
        if source == "scenario":
            # Harness must not count as production response / must not move pawns.
            if kind in {"goto", "direct_pawn_job", "set_draft"} or work:
                if kind in {"goto", "direct_pawn_job"} or (
                    kind == "set_draft" and isinstance(body, dict)
                ):
                    controller["harness_moved_pawns"] = True
            continue
        if not intent_is_temperature_response(row):
            continue
        if not _result_is_pass(result):
            continue
        controller["temperature_production_response"] = True
        controller["temperature_response_kind"] = kind
        controller["temperature_response_source"] = source
        controller["temperature_response_semantic"] = semantic
        controller["temperature_action_count"] = int(
            controller.get("temperature_action_count") or 0
        ) + 1
        if work == "Construction":
            controller["construction_priority_accepted"] = True
        if kind == "goto" and semantic == "seek_temperature_safety":
            controller["temperature_safety_goto_accepted"] = True
        return True
    return bool(controller.get("temperature_production_response"))


def _pawn_xy(pawn: dict[str, Any]) -> tuple[int, int] | None:
    pos = pawn.get("position") or pawn.get("pos") or pawn.get("cell") or pawn
    if isinstance(pos, (list, tuple)) and len(pos) >= 3:
        try:
            return (int(pos[0]), int(pos[2]))
        except (TypeError, ValueError):
            return None
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        try:
            return (int(pos[0]), int(pos[1]))
        except (TypeError, ValueError):
            return None
    if not isinstance(pos, dict):
        return None
    raw_x = pos.get("x")
    raw_z = pos.get("z") if pos.get("z") is not None else pos.get("y")
    if raw_x is None or raw_z is None:
        return None
    try:
        return (int(raw_x), int(raw_z))
    except (TypeError, ValueError):
        return None


def _safe_cell_xy(snap: dict[str, Any] | None) -> tuple[int, int] | None:
    if not isinstance(snap, dict):
        return None
    cell = snap.get("safe_cell") or snap.get("temperature_safe_cell")
    if not isinstance(cell, dict):
        return None
    try:
        return (int(cell["x"]), int(cell["z"]))
    except (TypeError, ValueError, KeyError):
        return None


def _pawn_moved_toward_safe(
    pawns_before: list[dict[str, Any]],
    pawns_after: list[dict[str, Any]],
    safe: tuple[int, int],
) -> bool:
    """True when any pawn shortened Manhattan distance to safe or arrived (radius 1)."""
    before_by_id: dict[int, tuple[int, int]] = {}
    for pawn in pawns_before:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        xy = _pawn_xy(pawn)
        if pid > 0 and xy is not None:
            before_by_id[pid] = xy
    for pawn in pawns_after:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        xy = _pawn_xy(pawn)
        if pid <= 0 or xy is None:
            continue
        after_dist = abs(xy[0] - safe[0]) + abs(xy[1] - safe[1])
        if after_dist <= 1:
            return True
        before_xy = before_by_id.get(pid)
        if before_xy is None:
            continue
        before_dist = abs(before_xy[0] - safe[0]) + abs(before_xy[1] - safe[1])
        if after_dist < before_dist:
            return True
    return False


def shelter_fixture_ids_from_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Extract safe-cell / bed ids from create-temperature-shelter-fixture body."""
    if not isinstance(payload, dict):
        return {
            "bed_building_id": None,
            "safe_x": None,
            "safe_z": None,
            "reachable": None,
            "room_temperature_c": None,
        }
    nested = payload.get("response") if isinstance(payload.get("response"), dict) else None
    if nested and payload.get("bed_building_id") is None:
        return shelter_fixture_ids_from_payload(nested)
    bed_id = payload.get("bed_building_id") or payload.get("shelter_building_id")
    try:
        bed_i = int(bed_id) if bed_id is not None else None
    except (TypeError, ValueError):
        bed_i = None
    try:
        sx = int(payload["safe_x"]) if payload.get("safe_x") is not None else None
        sz = int(payload["safe_z"]) if payload.get("safe_z") is not None else None
    except (TypeError, ValueError, KeyError):
        sx, sz = None, None
    reachable = payload.get("reachable")
    if reachable is None:
        reachable = True
    room_c = payload.get("room_temperature_c")
    try:
        room_f = float(room_c) if room_c is not None else None
    except (TypeError, ValueError):
        room_f = None
    return {
        "bed_building_id": bed_i,
        "safe_x": sx,
        "safe_z": sz,
        "reachable": bool(reachable),
        "room_temperature_c": room_f,
        "def_name": payload.get("bed_def_name") or payload.get("def_name"),
    }


def temperature_effect_observed(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    pawns_before: list[dict[str, Any]],
    pawns_after: list[dict[str, Any]],
    safe_cell: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Accepted ActionResult alone is not PASS — need an observed colony effect.

    Administrative Construction priority with pawns still in temperature danger is
    not a functional PASS (TEMP_NO_EFFECT). Accepted Goto with a stationary pawn
    is also not PASS — need movement toward the safe cell, arrival, or clearer exposure.
    """
    reasons: list[str] = []
    job_labels: list[str] = []

    before_alert = bool(before.get("temp_alert") or before.get("temp_alerts"))
    after_alert = bool(after.get("temp_alert") or after.get("temp_alerts"))
    before_targets = _temp_alert_targets(before)
    after_targets = _temp_alert_targets(after)
    still_unsafe = bool(
        after.get("temperature_emergency")
        or after_alert
        or after_targets
    )

    before_prios = before.get("construction_priorities") or {}
    after_prios = after.get("construction_priorities") or {}
    admin_priority_boost = False
    for pid, after_prio in after_prios.items():
        if after_prio is None:
            continue
        before_prio = before_prios.get(pid)
        try:
            after_i = int(after_prio)
        except (TypeError, ValueError):
            continue
        # RimWorld: 1 = highest priority. Treat new/raised Construction as admin signal only.
        if before_prio is None and after_i > 0:
            admin_priority_boost = True
            break
        try:
            before_i = int(before_prio) if before_prio is not None else 4
        except (TypeError, ValueError):
            before_i = 4
        if after_i > 0 and (before_i == 0 or after_i < before_i or after_i == 1):
            if after_i == 1 and before_i != 1:
                admin_priority_boost = True
                break
            if before_i == 0 and after_i > 0:
                admin_priority_boost = True
                break

    for pawn in pawns_after:
        if not isinstance(pawn, dict):
            continue
        label = current_job_label(pawn)
        if not label:
            continue
        job_labels.append(label)
        low = label.lower()
        if any(tok in low for tok in TEMP_JOB_TOKENS):
            reasons.append("temperature_related_job")
            break

    before_uc = int(before.get("unfinished_critical_construction") or 0)
    after_uc = int(after.get("unfinished_critical_construction") or 0)
    if after_uc > before_uc:
        reasons.append("construction_started")

    # Emergency cleared (rare without real climate buildings, but valid effect).
    if before.get("temperature_emergency") and not after.get("temperature_emergency"):
        reasons.append("temperature_emergency_cleared")

    if before_alert and not after_alert:
        reasons.append("temp_alert_cleared")
    if before_targets and len(after_targets) < len(before_targets):
        after_ids = {
            int(p.get("id") or p.get("pawn_id") or 0)
            for p in pawns_after
            if isinstance(p, dict)
        }
        recovered_alive = (before_targets - after_targets) & after_ids
        if recovered_alive:
            reasons.append("heatstroke_targets_reduced")

    before_t = before.get("temperature_c")
    after_t = after.get("temperature_c")
    if (
        before_t is not None
        and after_t is not None
        and before.get("mode") == "heat"
        and float(after_t) < float(before_t) - 1.0
    ):
        reasons.append("outdoor_temp_down")
    if (
        before_t is not None
        and after_t is not None
        and before.get("mode") == "cold"
        and float(after_t) > float(before_t) + 1.0
    ):
        reasons.append("outdoor_temp_up")

    safe_xy = None
    if isinstance(safe_cell, dict):
        try:
            safe_xy = (int(safe_cell["x"]), int(safe_cell["z"]))
        except (TypeError, ValueError, KeyError):
            safe_xy = None
    if safe_xy is None:
        safe_xy = _safe_cell_xy(after) or _safe_cell_xy(before)
    moved_toward = False
    if safe_xy is not None:
        moved_toward = _pawn_moved_toward_safe(pawns_before, pawns_after, safe_xy)
        if moved_toward:
            reasons.append("moved_toward_safe_cell")

    # Admin-only Construction priority is never enough while pawns remain unsafe.
    if admin_priority_boost and not still_unsafe:
        reasons.append("construction_priority_boosted")
    elif admin_priority_boost and still_unsafe and not reasons:
        # Explicit non-pass marker for tests / artifacts.
        pass

    return {
        "ok": bool(reasons),
        "reasons": reasons,
        "job_labels_seen": job_labels[:8],
        "accepted_action_result_alone_not_pass": True,
        "admin_priority_alone_not_pass": bool(admin_priority_boost and still_unsafe and not reasons),
        "stationary_goto_not_pass": bool(
            still_unsafe and safe_xy is not None and not moved_toward and not reasons
        ),
        "pawns_before_count": len(pawns_before),
        "pawns_after_count": len(pawns_after),
        "still_unsafe": still_unsafe,
    }


def classify_temperature_effect_miss(
    *,
    effect: dict[str, Any] | None,
    controller: dict[str, Any] | None = None,
    blocked: str | None = None,
) -> dict[str, Any]:
    """Name temperature effect misses (blocked vs stationary Goto vs generic)."""
    effect = effect or {}
    controller = controller or {}
    if blocked == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION or controller.get(
        "temperature_safety_blocked"
    ) == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION:
        return {
            "classification": TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
            "functional": "TEMP_NO_EFFECT",
            "note": "no resolvable safer cell — do not invent Goto",
        }
    goto_accepted = bool(controller.get("temperature_safety_goto_accepted"))
    stationary = bool(effect.get("stationary_goto_not_pass"))
    if goto_accepted and (stationary or (not effect.get("ok") and effect.get("still_unsafe"))):
        moved = "moved_toward_safe_cell" in (effect.get("reasons") or [])
        if not moved:
            return {
                "classification": TEMP_GOTO_ACCEPTED_NO_MOVEMENT,
                "functional": "TEMP_NO_EFFECT",
                "note": "seek_temperature_safety Goto accepted but pawn did not move",
            }
    return {
        "classification": "TEMP_NO_EFFECT",
        "functional": "TEMP_NO_EFFECT",
        "note": "temperature response without observed colony effect",
    }


def _temp_alert_targets(snap: dict[str, Any]) -> set[int]:
    ids: set[int] = set()
    for alert in snap.get("temp_alerts") or []:
        if not isinstance(alert, dict):
            continue
        for raw in alert.get("targets") or []:
            try:
                pid = int(raw)
            except (TypeError, ValueError):
                continue
            if pid > 0:
                ids.add(pid)
    return ids
