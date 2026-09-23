"""Pure helpers for SCENARIO-05 food — detection, response, effect verification."""

from __future__ import annotations

from typing import Any

from rimplayer.qualification.scenarios.food_contract import FOOD_RESPONSE_WORK
from rimplayer.reflexes import _work_blocked
from rimplayer.state import (
    VANILLA_FOOD_NUTRITION,
    food_band,
    is_food_thing,
    starving_from_alerts,
)
from rimplayer.work_policy import pawn_work_rows

_MEAL_MARKERS = ("meal",)
_RAW_MARKERS = ("raw", "meat_", "vegetables", "berries", "corn", "rice", "potato", "pemmican")
_FOOD_JOB_TOKENS = (
    "cook",
    "meal",
    "hunt",
    "slaughter",
    "sow",
    "grow",
    "harvest",
    "haul",
    "ingest",
    "eat",
    "food",
)
_FOOD_EXEC_PASS = frozenset({"SUCCESS", "ACCEPTED", "VERIFIED", "ALREADY_SATISFIED"})
_FOOD_PRODUCTIVE_KINDS = frozenset({"tree_harvest", "safe_hunt", "growing_zone_create"})
FOOD_ACTION_SPAM_NO_JOB = "FOOD_ACTION_SPAM_NO_JOB"
FOOD_BLOCKED_NO_FEASIBLE_SOURCE = "FOOD_BLOCKED_NO_FEASIBLE_SOURCE"
# Split layers (B012): RESPONSE may be priority; PRODUCTIVE_PROGRESS is harvest/hunt/job;
# EFFECT is world food state improvement.
FOOD_RESPONSE = "FOOD_RESPONSE"
FOOD_PRODUCTIVE_PROGRESS = "FOOD_PRODUCTIVE_PROGRESS"
FOOD_EFFECT = "FOOD_EFFECT"
# P50-03 named effect states (offline classification; live EFFECT reused from 161821Z).
FOOD_ADMIN_RESPONSE_ONLY = "FOOD_ADMIN_RESPONSE_ONLY"
FOOD_PRODUCTIVE_ACTION = "FOOD_PRODUCTIVE_ACTION"
FOOD_EFFECT_VERIFIED = "FOOD_EFFECT_VERIFIED"


def _thing_def(row: dict[str, Any]) -> str:
    return str(row.get("def_name") or row.get("defName") or row.get("name") or "")


def is_meal_thing(row: dict[str, Any]) -> bool:
    if not isinstance(row, dict) or not is_food_thing(row):
        # MealSurvivalPack etc. may lack categories in some fixtures — still count by def.
        name = _thing_def(row).lower()
        return any(m in name for m in _MEAL_MARKERS) and "raw" not in name
    name = _thing_def(row).lower()
    if any(m in name for m in _MEAL_MARKERS) and not name.startswith("raw"):
        return True
    return name in {
        k.lower()
        for k in VANILLA_FOOD_NUTRITION
        if k.lower().startswith("meal")
    }


def is_raw_food_thing(row: dict[str, Any]) -> bool:
    if not isinstance(row, dict):
        return False
    name = _thing_def(row).lower()
    if any(m in name for m in _MEAL_MARKERS) and "raw" not in name:
        return False
    if name.startswith("raw") or any(m in name for m in _RAW_MARKERS):
        return True
    if is_food_thing(row) and "meal" not in name:
        return True
    return False


def _stack_count(row: dict[str, Any]) -> int:
    for key in ("stack_count", "stackCount", "count", "quantity"):
        raw = row.get(key)
        if raw is None:
            continue
        try:
            return max(int(raw), 0)
        except (TypeError, ValueError):
            continue
    return 1


def meal_stack_count(things: list[dict[str, Any]] | None) -> int:
    total = 0
    for row in things or []:
        if isinstance(row, dict) and is_meal_thing(row) and row.get("is_forbidden") is not True:
            total += _stack_count(row)
    return total


def raw_food_stack_count(things: list[dict[str, Any]] | None) -> int:
    total = 0
    for row in things or []:
        if isinstance(row, dict) and is_raw_food_thing(row) and row.get("is_forbidden") is not True:
            total += _stack_count(row)
    return total


def food_alerts(alerts: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for alert in alerts or []:
        if not isinstance(alert, dict):
            text = str(alert).lower()
            if any(tok in text for tok in ("starvation", "low food", "need meal", "hungry")):
                out.append({"label": str(alert)})
            continue
        label = str(alert.get("label") or "").lower()
        kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
        if (
            "STARV" in kind
            or "FOOD" in kind
            or any(tok in label for tok in ("starvation", "low food", "need meal", "hungry"))
        ):
            out.append(alert)
    return out


def pawn_hunger(pawn: dict[str, Any]) -> float | None:
    """Need_Food.CurLevel style 0..1 when exposed; None if NOT_EXPOSED."""
    for key in ("hunger", "food", "food_level", "nutrition"):
        raw = pawn.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            continue
    needs = pawn.get("needs")
    if isinstance(needs, dict):
        for key in ("Food", "food", "Hunger", "hunger"):
            raw = needs.get(key)
            if isinstance(raw, dict):
                for nested in ("level", "cur_level", "curLevel", "value"):
                    if raw.get(nested) is not None:
                        try:
                            return float(raw[nested])
                        except (TypeError, ValueError):
                            continue
            elif raw is not None:
                try:
                    return float(raw)
                except (TypeError, ValueError):
                    continue
    return None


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


def work_priority(pawn: dict[str, Any], work: str) -> int | None:
    target = work.lower()
    for row in pawn_work_rows(pawn):
        name = str(row.get("work_type") or row.get("work") or row.get("def_name") or "")
        if name.lower() != target:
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


def list_food_capable(pawns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    capable: list[dict[str, Any]] = []
    for pawn in pawns:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0 or pawn.get("downed") is True:
            continue
        works = [
            w
            for w in FOOD_RESPONSE_WORK
            if not _work_blocked(pawn, w)
        ]
        if not works:
            continue
        capable.append(
            {
                "id": pid,
                "works": works,
                "priorities": {w: work_priority(pawn, w) for w in works},
                "hunger": pawn_hunger(pawn),
                "job": current_job_label(pawn),
            }
        )
    return capable


def food_snapshot(state: Any) -> dict[str, Any]:
    things = list(getattr(state, "things", None) or [])
    alerts = list(getattr(state, "alerts", None) or [])
    derived = getattr(state, "derived", None)
    food_days = float(getattr(derived, "food_days", 0.0) or 0.0) if derived else 0.0
    band = getattr(derived, "food_band", None) if derived else None
    if band is not None and hasattr(band, "value"):
        band_value = str(band.value)
    elif band is not None:
        band_value = str(band)
    else:
        band_value = str(food_band(food_days).value)
    starving = int(getattr(derived, "starving_colonists", 0) or 0) if derived else starving_from_alerts(
        alerts, len(getattr(state, "pawns", None) or [])
    )
    hungers: list[float] = []
    for pawn in getattr(state, "pawns", None) or []:
        if not isinstance(pawn, dict):
            continue
        level = pawn_hunger(pawn)
        if level is not None:
            hungers.append(level)
    food_alert_rows = food_alerts(alerts)
    return {
        "food_days": food_days,
        "food_band": band_value,
        "starving_colonists": starving,
        "meal_stacks": meal_stack_count(things),
        "raw_food_stacks": raw_food_stack_count(things),
        "accessible_food_stacks": int(getattr(derived, "accessible_food_stacks", 0) or 0)
        if derived
        else 0,
        "food_alert": bool(food_alert_rows) or starving > 0,
        "food_alerts": food_alert_rows[:10],
        "hunger_levels": hungers,
        "hunger_min": min(hungers) if hungers else None,
        "hunger_exposed": bool(hungers),
        "game_tick": int(getattr(state, "game_tick", 0) or 0),
    }


def food_pressure_detected(snap: dict[str, Any], *, baseline: dict[str, Any] | None = None) -> bool:
    """Low meals / food_days / food alerts / non-lethal hunger — not lethal starvation alone."""
    band = str(snap.get("food_band") or "").upper()
    if band in {"CRITICAL", "LOW"}:
        return True
    if float(snap.get("food_days") or 0) < 1.5:
        return True
    if snap.get("food_alert"):
        return True
    if int(snap.get("starving_colonists") or 0) > 0:
        return True
    if baseline is not None:
        before_meals = int(baseline.get("meal_stacks") or 0)
        after_meals = int(snap.get("meal_stacks") or 0)
        if before_meals > 0 and after_meals < before_meals:
            return True
        before_days = float(baseline.get("food_days") or 0)
        after_days = float(snap.get("food_days") or 0)
        if before_days >= 1.5 and after_days < before_days * 0.5:
            return True
    hunger_min = snap.get("hunger_min")
    if isinstance(hunger_min, (int, float)) and float(hunger_min) <= 0.45:
        return True
    return False


def food_response_observed(
    *,
    pawns_before: list[dict[str, Any]],
    pawns_after: list[dict[str, Any]],
    executor_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Production food labour priority raised, or food-related intent accepted.

    bill_add CAPABILITY_MISSING is catalogue-only — not a hang and not success.
    """
    reasons: list[str] = []
    catalogue: list[dict[str, Any]] = []
    before_pri: dict[int, dict[str, int | None]] = {}
    for pawn in pawns_before:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0:
            continue
        before_pri[pid] = {w: work_priority(pawn, w) for w in FOOD_RESPONSE_WORK}

    for pawn in pawns_after:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0:
            continue
        if all(_work_blocked(pawn, w) for w in FOOD_RESPONSE_WORK):
            continue
        prev = before_pri.get(pid) or {}
        for work in FOOD_RESPONSE_WORK:
            if _work_blocked(pawn, work):
                continue
            after = work_priority(pawn, work)
            before = prev.get(work)
            if after is not None and after == 1 and (before is None or before != 1):
                reasons.append(f"priority_{work.lower()}_to_1")

    _FOOD_EXEC_KINDS = {
        "tree_harvest",
        "safe_hunt",
        "designate_area",
        "growing_zone_create",
    }
    for row in executor_results or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "")
        result = str(row.get("result") or "")
        source = str(row.get("source") or "")
        work_name = str(row.get("work") or "")
        if kind == "bill_add" and result in {
            "CAPABILITY_MISSING",
            "REJECTED",
            "UNAUTHORIZED",
            "FAILED",
        }:
            catalogue.append(
                {
                    "defect": "FOOD_PRODUCTION_CAPABILITY_UNAVAILABLE",
                    "kind": kind,
                    "result": result,
                    "source": source,
                }
            )
            # Impossible / unsupported path — never counts as food response.
            continue
        if kind == "bill_add":
            # bill_add lacks building_id authorization; do not treat as progress.
            continue
        if (
            kind == "set_work_priority"
            and result in _FOOD_EXEC_PASS
            and work_name in FOOD_RESPONSE_WORK
            and source in {"reflexes", "production"}
        ):
            reasons.append(f"{source}_food_work_priority_{work_name.lower()}")
        if source == "production" and kind in _FOOD_EXEC_KINDS and result in _FOOD_EXEC_PASS:
            reasons.append(f"production_{kind}")
        # Executor rows often omit work — never treat bare set_work_priority as food
        # (Firefighter / Construction SUCCESS caused false food_production_response).

    return {
        "ok": bool(reasons),
        "reasons": list(dict.fromkeys(reasons)),
        "catalogue": catalogue,
        "food_production_capability_unavailable": bool(catalogue),
    }


def count_food_priority_actions(
    executor_results: list[dict[str, Any]] | None = None,
    *,
    action_intents: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Count admin food priorities vs productive designations (never equate them).

    Live driver executor rows often omit ``work`` — those are not counted here
    (Firefighter shares the same shape). Prefer ``food_action_count`` from the
    controller when classifying live spam.
    """
    priority_pass = 0
    productive_pass = 0
    for row in executor_results or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "")
        result = str(row.get("result") or "")
        work_name = str(row.get("work") or "")
        source = str(row.get("source") or "")
        if kind in _FOOD_PRODUCTIVE_KINDS and result in _FOOD_EXEC_PASS:
            productive_pass += 1
            continue
        if kind != "set_work_priority" or result not in _FOOD_EXEC_PASS:
            continue
        if work_name in FOOD_RESPONSE_WORK and source in {"reflexes", "production", ""}:
            priority_pass += 1
    intent_productive = 0
    for row in action_intents or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "")
        source = str(row.get("source") or "")
        if kind in _FOOD_PRODUCTIVE_KINDS and source == "production":
            intent_productive += 1
    return {
        "priority_pass": priority_pass,
        "productive_pass": productive_pass,
        "intent_priority": 0,
        "intent_productive": intent_productive,
    }


def food_productive_progress(
    *,
    effect: dict[str, Any] | None = None,
    executor_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Effect progress only: food job, harvest/hunt, inventory, or hunger — not priority SUCCESS."""
    reasons: list[str] = []
    effect = effect or {}
    for reason in effect.get("reasons") or []:
        token = str(reason)
        if token.startswith("priority_") or "work_priority" in token:
            continue
        if token in {
            "food_days_up",
            "meal_appeared",
            "raw_food_appeared",
            "hunger_improved",
            "pawn_ate_hunger_up",
            "starvation_cleared",
            "food_alert_cleared",
            "food_job",
        } or token.startswith("production_"):
            reasons.append(token)
    for row in executor_results or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "")
        result = str(row.get("result") or "")
        source = str(row.get("source") or "")
        if kind in _FOOD_PRODUCTIVE_KINDS and result in _FOOD_EXEC_PASS:
            if source in {"production", ""}:
                reasons.append(f"production_{kind}_progress")
    deduped = list(dict.fromkeys(reasons))
    return {"ok": bool(deduped), "reasons": deduped}


def classify_food_layers(
    *,
    response: dict[str, Any] | None = None,
    effect: dict[str, Any] | None = None,
    executor_results: list[dict[str, Any]] | None = None,
    feasibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """B012 + P50-03: split RESPONSE / PRODUCTIVE / EFFECT and name effect states."""
    response = response or {}
    effect = effect or {}
    productive = food_productive_progress(effect=effect, executor_results=executor_results)
    response_ok = bool(response.get("ok"))
    productive_ok = bool(productive.get("ok"))
    effect_ok = bool(effect.get("ok")) and productive_ok
    if feasibility and feasibility.get("blocker") == FOOD_BLOCKED_NO_FEASIBLE_SOURCE:
        effect_state = FOOD_BLOCKED_NO_FEASIBLE_SOURCE
    elif effect_ok:
        effect_state = FOOD_EFFECT_VERIFIED
    elif productive_ok:
        effect_state = FOOD_PRODUCTIVE_ACTION
    elif response_ok:
        effect_state = FOOD_ADMIN_RESPONSE_ONLY
    else:
        effect_state = None
    return {
        FOOD_RESPONSE: response_ok,
        FOOD_PRODUCTIVE_PROGRESS: productive_ok,
        FOOD_EFFECT: effect_ok,
        "productive": productive,
        "effect_state": effect_state,
        FOOD_ADMIN_RESPONSE_ONLY: effect_state == FOOD_ADMIN_RESPONSE_ONLY,
        FOOD_PRODUCTIVE_ACTION: effect_state == FOOD_PRODUCTIVE_ACTION,
        FOOD_EFFECT_VERIFIED: effect_state == FOOD_EFFECT_VERIFIED,
        FOOD_BLOCKED_NO_FEASIBLE_SOURCE: effect_state == FOOD_BLOCKED_NO_FEASIBLE_SOURCE,
    }


def classify_food_effect_miss(
    *,
    effect: dict[str, Any] | None,
    executor_results: list[dict[str, Any]] | None = None,
    action_intents: list[dict[str, Any]] | None = None,
    food_action_count: int = 0,
    feasibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Split response (priority OK) from effect miss. Spam ≠ productive progress."""
    effect = effect or {}
    productive = food_productive_progress(effect=effect, executor_results=executor_results)
    counts = count_food_priority_actions(
        executor_results, action_intents=action_intents
    )
    priority_n = max(
        int(food_action_count or 0),
        int(counts["priority_pass"]),
    )
    has_job = "food_job" in (effect.get("reasons") or [])
    if feasibility and feasibility.get("blocker") == FOOD_BLOCKED_NO_FEASIBLE_SOURCE:
        return {
            "classification": FOOD_BLOCKED_NO_FEASIBLE_SOURCE,
            "functional": "FOOD_NO_EFFECT",
            "effect_state": FOOD_BLOCKED_NO_FEASIBLE_SOURCE,
            "priority_actions": priority_n,
            "productive": productive,
            "note": "no feasible harvest/hunt/cook/grow path — stop looping",
        }
    if (
        not productive["ok"]
        and not has_job
        and counts["productive_pass"] == 0
        and counts["intent_productive"] == 0
        and priority_n > 0
    ):
        return {
            "classification": FOOD_ACTION_SPAM_NO_JOB,
            "functional": "FOOD_NO_EFFECT",
            "effect_state": FOOD_ADMIN_RESPONSE_ONLY,
            "priority_actions": priority_n,
            "productive": productive,
            "note": "set_work_priority SUCCESS is response, not effect",
        }
    if productive["ok"] and not effect.get("ok"):
        return {
            "classification": FOOD_PRODUCTIVE_ACTION,
            "functional": "FOOD_NO_EFFECT",
            "effect_state": FOOD_PRODUCTIVE_ACTION,
            "priority_actions": priority_n,
            "productive": productive,
            "note": "harvest/hunt/job accepted but world food metrics not yet improved",
        }
    return {
        "classification": "FOOD_NO_EFFECT",
        "functional": "FOOD_NO_EFFECT",
        "effect_state": FOOD_ADMIN_RESPONSE_ONLY if priority_n > 0 else None,
        "priority_actions": priority_n,
        "productive": productive,
        "note": "no food_days/meal/hunger/job/harvest/hunt progress",
    }


def food_effect_observed(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    pawns_before: list[dict[str, Any]],
    pawns_after: list[dict[str, Any]],
    executor_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """ActionResult alone is not PASS — need food_days/meals/hunger/job/harvest/hunt."""
    reasons: list[str] = []
    not_exposed: list[str] = []
    job_labels: list[str] = []

    before_days = float(before.get("food_days") or 0)
    after_days = float(after.get("food_days") or 0)
    if after_days > before_days + 0.05:
        reasons.append("food_days_up")

    before_meals = int(before.get("meal_stacks") or 0)
    after_meals = int(after.get("meal_stacks") or 0)
    if after_meals > before_meals:
        reasons.append("meal_appeared")

    before_raw = int(before.get("raw_food_stacks") or 0)
    after_raw = int(after.get("raw_food_stacks") or 0)
    if after_raw > before_raw:
        reasons.append("raw_food_appeared")

    before_hunger = before.get("hunger_min")
    after_hunger = after.get("hunger_min")
    if isinstance(before_hunger, (int, float)) and isinstance(after_hunger, (int, float)):
        # Higher CurLevel = less hungry.
        if float(after_hunger) > float(before_hunger) + 0.05:
            reasons.append("hunger_improved")
    elif not after.get("hunger_exposed"):
        not_exposed.append("hunger")

    before_starving = int(before.get("starving_colonists") or 0)
    after_starving = int(after.get("starving_colonists") or 0)
    if before_starving > 0 and after_starving < before_starving:
        reasons.append("starvation_cleared")

    if before.get("food_alert") and not after.get("food_alert") and before_starving > 0:
        reasons.append("food_alert_cleared")

    job_exposed = False
    for pawn in pawns_after:
        if not isinstance(pawn, dict):
            continue
        label = current_job_label(pawn)
        if label:
            job_exposed = True
            job_labels.append(label)
            low = label.lower()
            if any(tok in low for tok in _FOOD_JOB_TOKENS):
                reasons.append("food_job")
                break
    if not job_exposed:
        not_exposed.append("current_job")

    # Hunger improvement via eating also requires comparing per-pawn when exposed.
    before_map = {
        int(p.get("id") or 0): pawn_hunger(p)
        for p in pawns_before
        if isinstance(p, dict) and int(p.get("id") or 0) > 0
    }
    for pawn in pawns_after:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or 0)
        if pid <= 0:
            continue
        prev = before_map.get(pid)
        cur = pawn_hunger(pawn)
        if prev is not None and cur is not None and cur > prev + 0.05:
            if "hunger_improved" not in reasons:
                reasons.append("pawn_ate_hunger_up")
            break

    for row in executor_results or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "")
        result = str(row.get("result") or "")
        source = str(row.get("source") or "")
        if (
            kind in _FOOD_PRODUCTIVE_KINDS
            and result in _FOOD_EXEC_PASS
            and source in {"production", ""}
        ):
            reasons.append(f"production_{kind}_progress")

    productive = food_productive_progress(
        effect={"reasons": reasons}, executor_results=executor_results
    )

    if not productive["ok"] and not_exposed:
        return {
            "ok": False,
            "reasons": reasons,
            "NOT_EXPOSED": not_exposed,
            "job_labels_seen": job_labels[:8],
            "productive": productive,
            "note": "need food_days/meals/hunger/job observation — ActionResult alone is not PASS",
        }
    return {
        "ok": bool(productive["ok"]),
        "reasons": reasons,
        "NOT_EXPOSED": not_exposed,
        "job_labels_seen": job_labels[:8],
        "productive": productive,
    }
