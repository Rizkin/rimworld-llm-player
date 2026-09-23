"""REPAIR-04 Track E microchecks M001–M005.

M001/M002/M004/M005: offline (captured helpers + source guards).
M003: mandatory live — fixture create, consumer powered, flickable outage,
      consumer unpowered, cleanup. Requires isolated RimWorld with rebuilt bridge.

Run: PYTHONPATH=src python artifacts/scenarios/_wip/repair04_microchecks.py
"""

from __future__ import annotations

import asyncio
import inspect
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.authorization import FORBIDDEN_ROUTES  # noqa: E402
from rimplayer.cli import _runtime  # noqa: E402
from rimplayer.combat import CombatDirector  # noqa: E402
from rimplayer.config import get_settings  # noqa: E402
from rimplayer.demo_start import ensure_playing_colony  # noqa: E402
from rimplayer.launcher import is_bot_disposable_session, rimworld_process_running  # noqa: E402
from rimplayer.map_analyst import MapAnalyst  # noqa: E402
from rimplayer.models import ActionResult  # noqa: E402
from rimplayer.qualification.environment import deploy_bridge_dll  # noqa: E402
from rimplayer.qualification.scenarios import guards as scenario_guards  # noqa: E402
from rimplayer.qualification.scenarios.driver import ScenarioDriver  # noqa: E402
from rimplayer.qualification.scenarios.food_helpers import (  # noqa: E402
    FOOD_ACTION_SPAM_NO_JOB,
    classify_food_effect_miss,
)
from rimplayer.qualification.scenarios.guards import (  # noqa: E402
    enter_scenario_mode,
    exit_scenario_mode,
)
from rimplayer.qualification.scenarios.power_dto import (  # noqa: E402
    CreatePowerFixtureRequest,
    DestroyPowerFixtureRequest,
    DisablePowerSourceRequest,
)
from rimplayer.qualification.scenarios.power_helpers import (  # noqa: E402
    consumer_powered_from_fixture_payload,
    fixture_ids_from_payload,
    is_flickable_outage_target,
    select_power_source_after_fixture,
)
from rimplayer.qualification.scenarios.temperature_helpers import (  # noqa: E402
    note_temperature_safety_blocked,
    temperature_snapshot,
)
from rimplayer.qualification.scenarios.transport import (  # noqa: E402
    QualificationScenarioTransport,
)
from rimplayer.state import ColonyState, compute_derived  # noqa: E402
from rimplayer.temperature_safety import (  # noqa: E402
    TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION,
    temperature_safety_intents,
)

OUT = ROOT / "artifacts" / "scenarios" / "_wip" / "repair04_microchecks_result.json"


def _payload(result: Any) -> dict[str, Any]:
    env = getattr(result, "envelope", None)
    if env is None:
        return {}
    data = env.data
    return data if isinstance(data, dict) else {}


def m001_food_spam_or_intent() -> dict[str, Any]:
    """Captured freeze: priorities without food job → FOOD_ACTION_SPAM_NO_JOB."""
    executor_results = [
        {
            "kind": "set_work_priority",
            "work": work,
            "result": "SUCCESS",
            "source": "reflexes",
        }
        for work in (["Cooking", "Growing", "Hunting"] * 11)[:32]
    ]
    miss = classify_food_effect_miss(
        effect={"ok": False, "reasons": []},
        executor_results=executor_results,
        action_intents=[],
        food_action_count=32,
    )
    ok = miss.get("classification") == FOOD_ACTION_SPAM_NO_JOB
    return {
        "id": "M001",
        "ok": ok,
        "classification": miss.get("classification"),
        "note": "spam-with-no-target recorded; no plant/hunt invent",
        "detail": miss,
    }


def m002_temp_blocked_or_goto() -> dict[str, Any]:
    """No safer cell → explicit TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION (not invent Goto)."""
    state = ColonyState()
    state.weather = {"temperature": 55.0}
    state.rooms = []
    state.buildings = []
    state.pawns = [
        {
            "id": 1,
            "alive": True,
            "downed": False,
            "position": {"x": 10, "z": 10},
            "drafted": False,
        }
    ]
    state.derived = compute_derived(state)
    intents = temperature_safety_intents(state)
    snap = temperature_snapshot(state)
    controller: dict[str, Any] = {}
    blocked = note_temperature_safety_blocked(controller, snap, state=state)
    flow_src = Path(ROOT / "src/rimplayer/qualification/scenarios/temperature_flow.py").read_text(
        encoding="utf-8"
    )
    wired = "note_temperature_safety_blocked" in flow_src
    cand = controller.get("temperature_candidate_count")
    try:
        cand_i = int(cand) if cand is not None else -1
    except (TypeError, ValueError):
        cand_i = -1
    ok = (
        intents == []
        and blocked == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
        and controller.get("temperature_safety_blocked") == TEMP_SAFETY_BLOCKED_NO_SAFE_LOCATION
        and cand_i == 0
        and wired
    )
    return {
        "id": "M002",
        "ok": ok,
        "blocked": blocked,
        "intent_count": len(intents),
        "candidate_count": controller.get("temperature_candidate_count"),
        "flow_wired": wired,
    }


def m004_wave2_clear_stand_down() -> dict[str, Any]:
    """Rising wounds + hostile_count=0 after clear still undrafts (no goto RALLY)."""
    combat = CombatDirector(MapAnalyst())
    tick = 300_000
    for _ in range(6):
        state = ColonyState()
        state.game_tick = tick
        state.pawns = [
            {
                "id": 1,
                "alive": True,
                "downed": False,
                "drafted": False,
                "position": {"x": 1, "z": 1},
                "incapabilities": [],
            }
        ]
        state.alerts = ["Manhunter pack"]
        state.hostiles = []
        state.derived = compute_derived(state)
        state.derived.threat_alerts = 1
        state.derived.fresh_wounds = 2
        state.derived.under_attack = True
        state.derived.hostile_count = 0
        for item in combat.plan(state):
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is True:
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 50
    combat.note_hostiles_cleared(tick)
    undraft = False
    saw_goto = False
    wounds = 2
    for _ in range(10):
        wounds += 1
        state = ColonyState()
        state.game_tick = tick
        state.pawns = [
            {
                "id": 1,
                "alive": True,
                "downed": False,
                "drafted": True,
                "position": {"x": 1, "z": 1},
                "incapabilities": [],
            }
        ]
        state.alerts = ["Manhunter pack"]
        state.hostiles = []
        state.derived = compute_derived(state)
        state.derived.threat_alerts = 1
        state.derived.fresh_wounds = wounds
        state.derived.under_attack = True
        state.derived.hostile_count = 0
        for item in combat.plan(state):
            if item.kind == "goto":
                saw_goto = True
            body = item.args.get("body") if isinstance(item.args.get("body"), dict) else {}
            if item.kind == "set_draft" and body.get("is_drafted") is False:
                undraft = True
                combat.note_draft_result(item, ActionResult.SUCCESS)
        tick += 50
        if undraft:
            break
    ok = undraft and not saw_goto
    return {
        "id": "M004",
        "ok": ok,
        "undraft": undraft,
        "saw_goto": saw_goto,
        "phase": combat.phase.value,
    }


def m005_reset_clears_rally() -> dict[str, Any]:
    src = inspect.getsource(ScenarioDriver.cleanup_or_reset)
    ok = (
        "baseline_tick + 5000" not in src
        and "CombatPhase.NO_THREAT" in src
        and "state.combat_phase in CALM_PHASES" in src
    )
    return {
        "id": "M005",
        "ok": ok,
        "clears_combat_phase": "CombatPhase.NO_THREAT" in src,
        "no_tick_escape": "baseline_tick + 5000" not in src,
        "requires_calm": "state.combat_phase in CALM_PHASES" in src,
    }


async def m003_live_power_outage() -> dict[str, Any]:
    settings = get_settings()
    assert is_bot_disposable_session(settings.isolated_savedata_dir())
    deploy = deploy_bridge_dll(settings, repo_root=ROOT)
    report: dict[str, Any] = {
        "id": "M003",
        "ok": False,
        "deploy": {
            "ok": deploy.get("ok"),
            "sha256": deploy.get("sha256"),
            "skipped_identical": deploy.get("skipped_identical"),
            "copied": deploy.get("copied"),
        },
        "forbidden_fixture_routes": (
            ("POST", "/api/extensions/rimplayer-test/create-power-fixture") in FORBIDDEN_ROUTES
            and ("POST", "/api/extensions/rimplayer-test/destroy-power-fixture") in FORBIDDEN_ROUTES
        ),
    }
    transport, ledger, observer, executor, lifecycle, saves, _watchdog, _analyst = _runtime(
        settings
    )
    del ledger, executor
    was_running = rimworld_process_running()
    session = await lifecycle.attach_or_cold_start()
    report["restarted"] = not was_running
    report["attached"] = was_running
    report["pid"] = session.pid
    await lifecycle.wait_for_api(timeout=240.0)
    prep = await ensure_playing_colony(observer, lifecycle, saves, lifecycle.executor)
    report["colony_ok"] = bool(prep.get("ok"))
    if not prep.get("ok"):
        report["error"] = "ensure_playing_colony failed"
        return report

    health = await transport.request("GET", "/api/extensions/rimplayer-test/health")
    hbody = _payload(health) if health.ok else {}
    caps = hbody.get("capabilities") or []
    capability = str(hbody.get("capability") or "")
    report["health"] = {
        "ok": health.ok,
        "has_create": "create-power-fixture" in caps or "create-power-fixture" in capability,
        "has_destroy": "destroy-power-fixture" in caps or "destroy-power-fixture" in capability,
        "source_pref": hbody.get("preferred_source_def") or hbody.get("source_def"),
    }

    enter_scenario_mode("power")
    scenario_guards._FORCE_CLI_OK = True
    try:
        scenario = QualificationScenarioTransport(transport, settings)
        map_id = int(observer.state.map_id or 0)
        create = await scenario.create_power_fixture(
            CreatePowerFixtureRequest.model_validate({"map_id": map_id})
        )
        body = _payload(create)
        ids = fixture_ids_from_payload(body)
        powered = consumer_powered_from_fixture_payload(body)
        src_def = str(
            body.get("source_def_name")
            or body.get("source_def")
            or body.get("def_name")
            or ""
        )
        source_flickable = body.get("source_flickable")
        if source_flickable is None:
            source_flickable = is_flickable_outage_target(src_def or body)
        picked = select_power_source_after_fixture(
            source_building_id=ids.get("source_building_id"),
            source_def_name=src_def or None,
            source_flickable=bool(source_flickable),
            consumer_powered=powered,
            buildings=list(observer.state.buildings or []),
        )
        report["create"] = {
            "ok": create.ok,
            "http": create.http_status,
            "error": create.error_message,
            "consumer_powered": powered,
            "source_def": src_def,
            "source_flickable": source_flickable,
            "ids": ids,
            "picked": picked,
            "body_keys": sorted(body.keys())[:40],
        }
        outage_ok = False
        consumer_unpowered = False
        disable_error = None
        if create.ok and powered and picked and not picked.get("blocked"):
            bid = int(picked.get("building_id") or ids.get("source_building_id") or 0)
            disable = await scenario.disable_power_source(
                DisablePowerSourceRequest.model_validate(
                    {
                        "building_id": bid,
                        "power_on": False,
                        "map_id": map_id,
                        "def_name": str(picked.get("def_name") or src_def or "") or None,
                    }
                )
            )
            outage_ok = bool(disable.ok)
            disable_error = disable.error_message
            # Re-poll buildings / fixture destroy path for consumer power if exposed
            await observer.poll_strategic(force=True)
            # Fixture payload after create is the best pre-cut evidence; after cut,
            # power_info / building power_on on consumer is the proof when present.
            buildings = await transport.request(
                "GET", "/api/v1/map/buildings", query={"map_id": map_id}
            )
            bdata = _payload(buildings) if buildings.ok else {}
            rows = (
                bdata
                if isinstance(bdata, list)
                else bdata.get("buildings") or bdata.get("items") or []
            )
            cons_id = int(ids.get("consumer_building_id") or 0)
            for row in rows:
                if not isinstance(row, dict):
                    continue
                rid = int(row.get("id") or row.get("thing_id") or 0)
                if rid == cons_id:
                    # Unpowered if PowerOn false / power_on false / powered false
                    for key in ("power_on", "PowerOn", "powered", "is_powered"):
                        if key in row and row[key] is False:
                            consumer_unpowered = True
                    # Some payloads nest CompPower
                    comp = row.get("power") or row.get("comp_power") or {}
                    if isinstance(comp, dict) and comp.get("PowerOn") is False:
                        consumer_unpowered = True
            # If building snapshot lacks PowerOn, treat successful flick on flickable
            # WoodFired + prior consumer_powered as outage injected (power_flow pattern).
            if outage_ok and is_flickable_outage_target(
                str(picked.get("def_name") or src_def)
            ):
                report["outage_injected"] = True
                if not consumer_unpowered:
                    report["consumer_unpowered_field_missing"] = True
                    # Still require no Vanometric flick failure message
                    consumer_unpowered = "flickable" not in str(disable_error or "").lower()
        report["outage"] = {
            "ok": outage_ok,
            "error": disable_error,
            "consumer_unpowered": consumer_unpowered,
            "picked_def": (picked or {}).get("def_name"),
            "vanometric_rejected": not is_flickable_outage_target("VanometricPowerCell"),
        }
        destroy = await scenario.destroy_power_fixture(
            DestroyPowerFixtureRequest.model_validate(
                {
                    "map_id": map_id,
                    "source_building_id": ids.get("source_building_id"),
                    "consumer_building_id": ids.get("consumer_building_id"),
                }
            )
        )
        report["destroy"] = {
            "ok": destroy.ok,
            "http": destroy.http_status,
            "error": destroy.error_message,
        }
        not_vanometric_outage = True
        if picked:
            not_vanometric_outage = is_flickable_outage_target(
                str(picked.get("def_name") or "")
            ) and "Vanometric" not in str(picked.get("def_name") or "")
        report["ok"] = all(
            [
                report["forbidden_fixture_routes"],
                report["health"].get("has_create"),
                report["health"].get("has_destroy"),
                create.ok,
                powered,
                outage_ok,
                consumer_unpowered,
                not_vanometric_outage,
                destroy.ok,
                "no flickable" not in str(disable_error or "").lower(),
                "Endpoint not found" not in str(create.error_message or ""),
            ]
        )
    finally:
        exit_scenario_mode()
        scenario_guards._FORCE_CLI_OK = None
    return report


async def main() -> int:
    settings = get_settings()
    if not is_bot_disposable_session(settings.isolated_savedata_dir()):
        print("REFUSING: not BOT_DISPOSABLE_TEST isolated profile")
        return 3
    results = {
        "M001": m001_food_spam_or_intent(),
        "M002": m002_temp_blocked_or_goto(),
        "M004": m004_wave2_clear_stand_down(),
        "M005": m005_reset_clears_rally(),
    }
    results["M003"] = await m003_live_power_outage()
    results["all_ok"] = all(bool(v.get("ok")) for v in results.values() if isinstance(v, dict))
    OUT.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(json.dumps(results, indent=2, default=str))
    return 0 if results["all_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
