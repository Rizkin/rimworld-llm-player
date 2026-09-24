"""Pure helpers for SCENARIO-08 power — source pick, outage detection, recovery classify."""

from __future__ import annotations

from typing import Any

from rimplayer.models import ActionResult
from rimplayer.power import (
    current_power_from_payload,
    margin_from_power_payload,
    produce_building_ids,
)
from rimplayer.qualification.scenarios.power_contract import (
    POWER_DETECTION_TIMEOUT,
    POWER_NO_SOURCE_ON_MAP,
    POWER_RECOVERY_NOT_IMPLEMENTED,
    POWER_SETUP_FAILED,
    power_recovery_implemented,
)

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

# Prefer fuel-based generators so day/night solar swings do not confound the outage.
# Vanometric is a POWER_SOURCE but not an OUTAGE_INJECTION_TARGET (no CompFlickable).
_PREFERRED_SOURCE_TOKENS = (
    "woodfiredgenerator",
    "chemfuelpoweredgenerator",
    "geothermalgenerator",
)
_SOURCE_TOKENS = (
    "generator",
    "turbine",
    "solargenerator",
    "windturbine",
    "geothermal",
    "vanometric",
    "powercell",
)
# Known non-flickable generators — SetBuildingPower cannot cut these.
_NON_FLICKABLE_SOURCE_TOKENS = (
    "vanometric",
)
# Consumers / storage — never pick as the "controlled source" to disable for setup.
_NON_SOURCE_TOKENS = (
    "battery",
    "cooler",
    "heater",
    "lamp",
    "floodlight",
    "stove",
    "smelter",
    "fabricator",
    "machining",
    "hi-techresearchbench",
    "electrictailoringbench",
    "electricsmithy",
    "nutrientpastedispenser",
)

POWER_RESPONSE_SEMANTICS = frozenset(
    {
        "toggle_building_power",
        "increase_generation",
        "increase_storage",
        "reduce_power_load",
        "add_power_redundancy",
        "prioritize_power_repairs",
        "prioritize_power",
    }
)
POWER_RESPONSE_KINDS = frozenset(
    {
        "toggle_building_power",
        "set_work_priority",
        "designate_building",
        "place_blueprint",
    }
)
POWER_RESPONSE_WORK = frozenset({"Construction", "Crafting", "Hauling"})
POWER_JOB_TOKENS = (
    "power",
    "generator",
    "battery",
    "conduit",
    "flick",
    "repair",
    "construct",
)


def _def_name(row: dict[str, Any]) -> str:
    return str(
        row.get("def_name")
        or row.get("defName")
        or row.get("name")
        or row.get("thing_def")
        or ""
    )


def _building_id(row: dict[str, Any]) -> int | None:
    for key in ("id", "building_id", "buildingId", "thing_id", "thingId"):
        raw = row.get(key)
        if raw is None:
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None


def is_power_source_building(row: dict[str, Any]) -> bool:
    """True for generation buildings (POWER_SOURCE), including non-flickable cells."""
    if not isinstance(row, dict):
        return False
    name = _def_name(row).lower()
    if not name:
        return False
    if any(tok in name for tok in _NON_SOURCE_TOKENS):
        return False
    if any(tok in name for tok in _SOURCE_TOKENS):
        return True
    # Explicit flags when exposed by map/buildings.
    if row.get("is_power_source") is True or row.get("produces_power") is True:
        return True
    return False


def is_flickable_outage_target(row: dict[str, Any] | str | None) -> bool:
    """True when SetBuildingPower can cut this building (OUTAGE_INJECTION_TARGET).

    VanometricPowerCell is a POWER_SOURCE but has no CompFlickable — never select
    it for power_on=false setup.
    """
    if isinstance(row, str):
        name = row.lower()
        probe: dict[str, Any] = {"def_name": row}
    elif isinstance(row, dict):
        name = _def_name(row).lower()
        probe = row
    else:
        return False
    if not name:
        return False
    if any(tok in name for tok in _NON_FLICKABLE_SOURCE_TOKENS):
        return False
    # Explicit payload flags from create-power-fixture.
    if probe.get("source_flickable") is False or probe.get("flickable") is False:
        return False
    if probe.get("source_flickable") is True or probe.get("flickable") is True:
        return is_power_source_building(probe) if isinstance(row, dict) else True
    if not is_power_source_building(probe if isinstance(row, dict) else {"def_name": name}):
        return False
    return True


def source_preference_rank(row: dict[str, Any]) -> int:
    """Lower is better. Fuel/geo preferred over solar/wind. Non-flickable last."""
    name = _def_name(row).lower()
    if any(tok in name for tok in _NON_FLICKABLE_SOURCE_TOKENS):
        return 90
    for idx, tok in enumerate(_PREFERRED_SOURCE_TOKENS):
        if tok in name:
            return idx
    if "solar" in name or "wind" in name:
        return 50
    return 25


def list_power_sources(buildings: list[Any] | None) -> list[dict[str, Any]]:
    """All POWER_SOURCE buildings (may include non-flickable Vanometric)."""
    out: list[dict[str, Any]] = []
    for row in buildings or []:
        if not isinstance(row, dict) or not is_power_source_building(row):
            continue
        bid = _building_id(row)
        if bid is None:
            continue
        flickable = is_flickable_outage_target(row)
        out.append(
            {
                "id": bid,
                "def_name": _def_name(row),
                "rank": source_preference_rank(row),
                "flickable": flickable,
                "power_on": row.get("power_on")
                if row.get("power_on") is not None
                else row.get("powerOn"),
                "raw": row,
            }
        )
    out.sort(key=lambda r: (int(r["rank"]), int(r["id"])))
    return out


def list_outage_injection_targets(buildings: list[Any] | None) -> list[dict[str, Any]]:
    """POWER_SOURCE rows that SetBuildingPower can disable (flickable only)."""
    return [s for s in list_power_sources(buildings) if s.get("flickable") is True]


def pick_controlled_power_source(buildings: list[Any] | None) -> dict[str, Any]:
    """Pick one flickable OUTAGE_INJECTION_TARGET, or BLOCKED_CAPABILITY payload."""
    sources = list_outage_injection_targets(buildings)
    if not sources:
        return {
            "ok": False,
            "blocked": True,
            "defect": POWER_NO_SOURCE_ON_MAP,
            "reason": "No flickable power source building found on map",
        }
    chosen = sources[0]
    return {
        "ok": True,
        "blocked": False,
        "building_id": int(chosen["id"]),
        "def_name": str(chosen["def_name"]),
        "candidates": len(sources),
        "power_on": chosen.get("power_on"),
        "from_fixture": False,
        "flickable": True,
        "role": "OUTAGE_INJECTION_TARGET",
        "power_source_id": int(chosen["id"]),
        "power_source_def_name": str(chosen["def_name"]),
    }


def select_power_source_after_fixture(
    *,
    source_building_id: int | None,
    source_def_name: str | None,
    consumer_powered: bool,
    buildings: list[Any] | None = None,
    source_flickable: bool | None = None,
) -> dict[str, Any]:
    """Resolve OUTAGE_INJECTION_TARGET after fixture create.

    POWER_SOURCE (powers the lamp) and OUTAGE_INJECTION_TARGET (what we flick)
    are separated: never select a non-flickable Vanometric for power_on=false.

    Prefer a flickable fixture id when create reports id + powered consumer.
    Else fall back to a natural flickable map source. A non-flickable fixture
    alone is POWER_SETUP_FAILED (cannot inject outage), not a recovery miss.
    """
    natural = pick_controlled_power_source(buildings)

    fixture_bid = 0
    if source_building_id is not None:
        try:
            fixture_bid = int(source_building_id)
        except (TypeError, ValueError):
            fixture_bid = 0
    def_name = str(source_def_name or "").strip()
    probe: dict[str, Any] = {"id": fixture_bid, "def_name": def_name or "WoodFiredGenerator"}
    if source_flickable is not None:
        probe["source_flickable"] = bool(source_flickable)

    fixture_is_source = (
        consumer_powered
        and fixture_bid > 0
        and is_power_source_building(probe)
    )
    fixture_flickable = fixture_is_source and is_flickable_outage_target(probe)

    if fixture_flickable:
        return {
            "ok": True,
            "blocked": False,
            "building_id": fixture_bid,
            "def_name": def_name or "WoodFiredGenerator",
            "candidates": 1,
            "from_fixture": True,
            "power_on": True,
            "flickable": True,
            "role": "OUTAGE_INJECTION_TARGET",
            "power_source_id": fixture_bid,
            "power_source_def_name": def_name or "WoodFiredGenerator",
        }

    if natural.get("ok"):
        # Natural flickable may cut the grid even if a non-flickable fixture
        # cell also exists; outage target is the natural generator.
        result = dict(natural)
        if fixture_is_source and not fixture_flickable:
            result["power_source_id"] = fixture_bid
            result["power_source_def_name"] = def_name or "VanometricPowerCell"
            result["note"] = (
                "Fixture POWER_SOURCE is non-flickable; using natural "
                "OUTAGE_INJECTION_TARGET"
            )
        return result

    if fixture_is_source and not fixture_flickable:
        return {
            "ok": False,
            "blocked": True,
            "defect": POWER_SETUP_FAILED,
            "reason": (
                f"Building {fixture_bid} ({def_name or 'unknown'}) is a POWER_SOURCE "
                "but not flickable; cannot inject outage via SetBuildingPower"
            ),
            "from_fixture": True,
            "flickable": False,
            "power_source_id": fixture_bid,
            "power_source_def_name": def_name or "VanometricPowerCell",
            "role": "POWER_SOURCE",
        }

    return natural


def power_margin(state_or_power: Any) -> float | None:
    """Read net power margin from ColonyState or a power dict.

    Prefer live GetMapPowerInfo keys over derived.power_margin (which historically
    defaulted to 0.0 when margin/net were absent — masking outages).
    """
    power: dict[str, Any]
    derived_margin: float | None = None
    if isinstance(state_or_power, dict):
        live_keys = (
            "margin",
            "net",
            "current",
            "needed",
            "current_power",
            "total_consumption",
            "power_margin",
        )
        if any(k in state_or_power for k in live_keys):
            power = state_or_power
        else:
            nested = state_or_power.get("power")
            power = nested if isinstance(nested, dict) else {}
    else:
        power = getattr(state_or_power, "power", None) or {}
        if not isinstance(power, dict):
            power = {}
        derived = getattr(state_or_power, "derived", None)
        if derived is not None and getattr(derived, "power_margin", None) is not None:
            try:
                derived_margin = float(derived.power_margin)
            except (TypeError, ValueError):
                derived_margin = None
    live = margin_from_power_payload(power)
    if live is not None:
        return live
    return derived_margin


def power_alerts(alerts: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for alert in alerts or []:
        if not isinstance(alert, dict):
            text = str(alert).lower()
            if any(tok in text for tok in ("power", "electricity", "battery")):
                out.append({"label": str(alert)})
            continue
        kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
        label = str(alert.get("label") or "").lower()
        if (
            "POWER" in kind
            or any(tok in label for tok in ("power", "electricity", "no power", "low power"))
        ):
            out.append(alert)
    return out


def power_snapshot(state: Any) -> dict[str, Any]:
    margin = power_margin(state)
    alerts = power_alerts(list(getattr(state, "alerts", None) or []))
    power = getattr(state, "power", None) or {}
    if not isinstance(power, dict):
        power = {}
    current = current_power_from_payload(power)
    consumption = power.get("total_consumption")
    try:
        consumption_f = float(consumption) if consumption is not None else None
    except (TypeError, ValueError):
        consumption_f = None
    return {
        "power_margin": margin,
        "power_alert": bool(alerts),
        "power_alerts": alerts[:10],
        "current_power": current,
        "total_consumption": consumption_f,
        "produce_power_buildings": sorted(produce_building_ids(power)),
        "power_raw_keys": sorted(str(k) for k in power.keys())[:20],
        "game_tick": int(getattr(state, "game_tick", 0) or 0),
    }


def power_outage_detected(
    snap: dict[str, Any],
    *,
    baseline: dict[str, Any] | None = None,
    source_disabled: bool = False,
) -> bool:
    """True when the controlled outage is observable.

    Detection is required by the pack. Prefer margin drop / alerts / generation
    collapse against the powered baseline. Missing fields are UNKNOWN, not healthy.
    """
    if snap.get("power_alert"):
        return True
    margin = snap.get("power_margin")
    if baseline is not None:
        before = baseline.get("power_margin")
        if before is not None and margin is not None:
            try:
                before_f = float(before)
                after_f = float(margin)
            except (TypeError, ValueError):
                pass
            else:
                # Working grid → deficit, or any material drop after disable.
                if before_f >= 0 and after_f < 0:
                    return True
                if after_f < before_f - 50.0:
                    return True
        before_cur = baseline.get("current_power")
        after_cur = snap.get("current_power")
        if before_cur is not None and after_cur is not None:
            try:
                before_c = float(before_cur)
                after_c = float(after_cur)
            except (TypeError, ValueError):
                pass
            else:
                # Powered baseline generation collapses after the controlled cut.
                if before_c > 50.0 and after_c < before_c * 0.1:
                    return True
                if source_disabled and before_c > 0 and after_c <= 0:
                    return True
        before_produce = baseline.get("produce_power_buildings")
        after_produce = snap.get("produce_power_buildings")
        if (
            source_disabled
            and isinstance(before_produce, list)
            and before_produce
            and isinstance(after_produce, list)
            and len(after_produce) < len(before_produce)
        ):
            return True
    if source_disabled and margin is not None:
        try:
            if float(margin) < 0:
                return True
        except (TypeError, ValueError):
            pass
    if source_disabled:
        after_cur = snap.get("current_power")
        consumption = snap.get("total_consumption")
        try:
            if after_cur is not None and float(after_cur) <= 0 and (
                consumption is None or float(consumption) > 0
            ):
                return True
        except (TypeError, ValueError):
            pass
    return False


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


def intent_is_power_response(intent_row: dict[str, Any]) -> bool:
    """True if a recorded production intent addresses power recovery."""
    kind = str(intent_row.get("kind") or "")
    semantic = str(intent_row.get("semantic") or "")
    source = str(intent_row.get("source") or "")
    if source == "scenario":
        return False
    if semantic in POWER_RESPONSE_SEMANTICS:
        return True
    if kind in POWER_RESPONSE_KINDS and kind != "set_work_priority":
        return True
    if kind == "set_work_priority":
        work = str(intent_row.get("work") or intent_row.get("work_type") or "")
        if work in POWER_RESPONSE_WORK and source in {
            "reflexes",
            "needle",
            "planner",
            "playbook",
        }:
            # Only count Construction when explicitly power-tagged.
            if semantic in POWER_RESPONSE_SEMANTICS or "power" in semantic.lower():
                return True
    return False


def note_power_production_response(
    controller: dict[str, Any],
    *,
    intents: list[dict[str, Any]] | None = None,
    executor_results: list[dict[str, Any]] | None = None,
) -> bool:
    if controller.get("power_production_response"):
        return True
    results = executor_results if executor_results is not None else list(
        controller.get("executor_results") or []
    )
    intent_rows = intents if intents is not None else list(controller.get("action_intents") or [])
    for idx, row in enumerate(intent_rows):
        if not isinstance(row, dict) or not intent_is_power_response(row):
            continue
        result_ok = False
        if idx < len(results) and isinstance(results[idx], dict):
            result_ok = _result_is_pass(results[idx].get("result"))
        else:
            result_ok = any(
                isinstance(r, dict)
                and r.get("kind") == row.get("kind")
                and _result_is_pass(r.get("result"))
                for r in results
            )
        if not result_ok:
            continue
        controller["power_production_response"] = True
        controller["power_response_kind"] = row.get("kind")
        controller["power_response_source"] = row.get("source")
        controller["power_response_semantic"] = row.get("semantic")
        controller["power_action_count"] = int(controller.get("power_action_count") or 0) + 1
        return True
    return False


def power_effect_observed(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    source_restored: bool = False,
) -> dict[str, Any]:
    """Accepted ActionResult alone is not PASS — need margin/generation recovery."""
    reasons: list[str] = []
    before_m = before.get("power_margin")
    after_m = after.get("power_margin")
    if before_m is not None and after_m is not None:
        try:
            if float(after_m) > float(before_m) + 50.0:
                reasons.append("margin_improved")
            if float(before_m) < 0 <= float(after_m):
                reasons.append("margin_non_negative")
        except (TypeError, ValueError):
            pass
    before_cur = before.get("current_power")
    after_cur = after.get("current_power")
    if before_cur is not None and after_cur is not None:
        try:
            if float(after_cur) > float(before_cur) + 50.0:
                reasons.append("generation_restored")
            if float(before_cur) <= 0 < float(after_cur):
                reasons.append("generation_positive")
        except (TypeError, ValueError):
            pass
    before_prod = before.get("produce_power_buildings")
    after_prod = after.get("produce_power_buildings")
    if (
        isinstance(before_prod, list)
        and isinstance(after_prod, list)
        and len(after_prod) > len(before_prod)
    ):
        reasons.append("produce_list_grew")
    if before.get("power_alert") and not after.get("power_alert"):
        reasons.append("power_alert_cleared")
    if source_restored:
        reasons.append("source_restored")
    return {
        "ok": bool(reasons),
        "reasons": reasons,
        "accepted_action_result_alone_not_pass": True,
    }


def classify_power_outcome(
    *,
    detected: bool,
    response: bool,
    effect: bool,
    setup_ok: bool,
    source_available: bool,
    recovery_implemented: bool | None = None,
) -> dict[str, Any]:
    """Map phase outcomes to catalogue / blocked / functional ids.

    Suite continues on POWER_RECOVERY_NOT_IMPLEMENTED (not RESET_FAIL).
    """
    implemented = (
        power_recovery_implemented()
        if recovery_implemented is None
        else bool(recovery_implemented)
    )
    if not source_available:
        return {
            "verdict": "BLOCKED",
            "defect": POWER_NO_SOURCE_ON_MAP,
            "suite_continue": True,
            "functional": "BLOCKED_CAPABILITY",
        }
    if not setup_ok:
        return {
            "verdict": "BLOCKED",
            "defect": POWER_SETUP_FAILED,
            "suite_continue": True,
            "functional": "BLOCKED_CAPABILITY",
        }
    if not detected:
        return {
            "verdict": "FAIL",
            "defect": POWER_DETECTION_TIMEOUT,
            "suite_continue": True,
            "functional": "FAIL_DETECTION",
        }
    if not implemented:
        return {
            "verdict": "FAIL",
            "defect": POWER_RECOVERY_NOT_IMPLEMENTED,
            "suite_continue": True,
            "functional": "CATALOGUED_CONTINUE",
            "note": "Outage detected; production recovery path not implemented",
        }
    if not response:
        return {
            "verdict": "FAIL",
            "defect": "POWER_NO_RESPONSE",
            "suite_continue": True,
            "functional": "FAIL_RESPONSE",
        }
    if not effect:
        return {
            "verdict": "FAIL",
            "defect": "POWER_NO_EFFECT",
            "suite_continue": True,
            "functional": "FAIL_EFFECT",
        }
    return {
        "verdict": "PASS",
        "defect": None,
        "suite_continue": True,
        "functional": "PASS",
    }


def reconcile_power_calm_reset(reset: dict[str, Any]) -> dict[str, Any]:
    """Upgrade sticky / ambient-hostile false RESET after a calm power restore.

    Live 155211Z: hostile_after=0, combat_phase=NO_THREAT, no drafts, but
    hostile_presence_after=true (alert/wound sensor) → RESET_FAIL stopped the suite
    after functional recovery PASS. Power injects no hostiles; treat count=0 + calm
    phase as ok and record the sticky flag.

    Live 185018Z: pre_baseline already had hostile_count=1 (ambient map enemy,
    combat_phase=NO_THREAT). Reload correctly restored that same count → RESET_FAIL
    despite detection+recovery PASS. Accept when hostile_after matches the
    baseline-recorded ambient count and the colony is otherwise calm.
    """
    out = dict(reset)
    if out.get("ok") is True:
        return out
    hostile_after = int(out.get("hostile_after") or 0)
    presence = bool(out.get("hostile_presence_after"))
    phase = str(out.get("combat_phase_after") or "")
    drafted = list(out.get("drafted_after") or [])
    blocking = bool(out.get("blocking_dialog"))
    population = int(out.get("population_after") or 0)
    baseline_hostile = out.get("baseline_hostile_count")
    try:
        baseline_hostile_n = int(baseline_hostile) if baseline_hostile is not None else None
    except (TypeError, ValueError):
        baseline_hostile_n = None
    calm_phases = {"NO_THREAT", "THREAT_CLEAR", "RECOVERY"}
    calm_colony = (
        phase in calm_phases
        and not drafted
        and not blocking
        and population > 0
    )
    if calm_colony and hostile_after == 0 and presence:
        out["ok"] = True
        out["sticky_hostile_presence_ignored"] = True
        out["reconcile"] = "power_calm_reset_ignore_sticky_presence"
        out["note"] = (
            "hostile_count=0 and calm combat_phase; sticky hostile_presence "
            "from alerts/wounds must not RESET_FAIL power suite"
        )
        return out
    if (
        calm_colony
        and baseline_hostile_n is not None
        and hostile_after == baseline_hostile_n
        and hostile_after > 0
    ):
        out["ok"] = True
        out["ambient_baseline_hostile_accepted"] = True
        out["reconcile"] = "power_calm_reset_accept_baseline_ambient_hostile"
        out["note"] = (
            f"hostile_after={hostile_after} matches baseline_hostile_count; "
            "power injects no hostiles — ambient map enemy restored by reload "
            "must not RESET_FAIL after functional recovery PASS"
        )
    return out


def empty_power_controller() -> dict[str, Any]:
    return {
        "outage_observed": False,
        "power_alert": False,
        "action_intents": [],
        "executor_results": [],
        "executor_routes": [],
        "power_production_response": False,
        "harness_toggled_via_executor": False,
        "forbidden_route_via_executor": False,
        "power_action_count": 0,
        "disabled_building_id": None,
        "disabled_def_name": None,
        "detect_ticks": None,
        "response_ticks": None,
        "recovery_ticks": None,
        "catalogue": [],
        "fixture_created": False,
        "fixture_source_id": None,
        "fixture_consumer_id": None,
    }


def consumer_powered_from_fixture_payload(payload: dict[str, Any] | None) -> bool:
    """True when create-power-fixture reports the lamp/consumer is PowerOn."""
    if not isinstance(payload, dict):
        return False
    if payload.get("consumer_powered") is True:
        return True
    if payload.get("consumer_power_on") is True:
        return True
    nested = payload.get("data")
    if isinstance(nested, dict):
        return consumer_powered_from_fixture_payload(nested)
    return False


def fixture_ids_from_payload(payload: dict[str, Any] | None) -> dict[str, int | None]:
    """Extract source/consumer building ids from create-power-fixture success body."""
    if not isinstance(payload, dict):
        return {"source_building_id": None, "consumer_building_id": None}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(data, dict):
        return {"source_building_id": None, "consumer_building_id": None}

    def _id(*keys: str) -> int | None:
        for key in keys:
            raw = data.get(key)
            if raw is None:
                continue
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if value > 0:
                return value
        return None

    return {
        "source_building_id": _id("source_building_id", "source_id", "building_id"),
        "consumer_building_id": _id("consumer_building_id", "consumer_id"),
    }
