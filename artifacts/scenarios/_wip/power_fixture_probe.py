"""Track D live probe: create/destroy power fixture (not full survival-pack).

Run: PYTHONPATH=src python artifacts/scenarios/_wip/power_fixture_probe.py
One intentional isolated RimWorld cold-start if process absent.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.cli import _runtime  # noqa: E402
from rimplayer.config import get_settings  # noqa: E402
from rimplayer.demo_start import ensure_playing_colony  # noqa: E402
from rimplayer.launcher import rimworld_process_running  # noqa: E402
from rimplayer.qualification.environment import (  # noqa: E402
    deploy_bridge_dll,
    inspect_modsconfig_and_bridge,
)
from rimplayer.qualification.scenarios import guards as scenario_guards  # noqa: E402
from rimplayer.qualification.scenarios.guards import (  # noqa: E402
    enter_scenario_mode,
    exit_scenario_mode,
)
from rimplayer.qualification.scenarios.power_dto import (  # noqa: E402
    CreatePowerFixtureRequest,
    DestroyPowerFixtureRequest,
)
from rimplayer.qualification.scenarios.power_helpers import (  # noqa: E402
    consumer_powered_from_fixture_payload,
    fixture_ids_from_payload,
)
from rimplayer.qualification.scenarios.transport import (  # noqa: E402
    QualificationScenarioTransport,
)

OUT = ROOT / "artifacts" / "scenarios" / "_wip" / "power_fixture_probe_result.json"


def _payload(result) -> dict:
    env = result.envelope
    if env is None:
        return {}
    data = env.data
    if isinstance(data, dict):
        return data
    return {}


async def _one_cycle(
    scenario: QualificationScenarioTransport,
    map_id: int,
    cycle: int,
) -> dict:
    create = await scenario.create_power_fixture(
        CreatePowerFixtureRequest.model_validate({"map_id": map_id})
    )
    body = _payload(create)
    ids = fixture_ids_from_payload(body)
    powered = consumer_powered_from_fixture_payload(body)
    # Observe via normal read APIs
    buildings = await scenario._transport.request(
        "GET", "/api/v1/map/buildings", query={"map_id": map_id}
    )
    power_info_body = await scenario.fetch_power_info(map_id=map_id)
    bdata = _payload(buildings) if buildings.ok else {}
    rows = bdata if isinstance(bdata, list) else bdata.get("buildings") or bdata.get("items") or []
    src_id = ids.get("source_building_id")
    cons_id = ids.get("consumer_building_id")

    def _bid(row: dict) -> int:
        return int(row.get("id") or row.get("thing_id") or row.get("thingId") or -1)

    found_src = any(isinstance(r, dict) and _bid(r) == src_id for r in rows)
    found_cons = any(isinstance(r, dict) and _bid(r) == cons_id for r in rows)
    # Prefer power/info (authoritative for D007) when map/buildings id shape is sparse.
    if power_info_body:
        produce = power_info_body.get("produce_power_buildings") or []
        consume = power_info_body.get("consume_power_buildings") or []
        if src_id in produce or src_id in consume:
            found_src = True
        if cons_id in consume:
            found_cons = True
    destroy = await scenario.destroy_power_fixture(
        DestroyPowerFixtureRequest.model_validate(
            {
                "map_id": map_id,
                "source_building_id": int(src_id),
                "consumer_building_id": int(cons_id),
            }
        )
    )
    after = await scenario._transport.request(
        "GET", "/api/v1/map/buildings", query={"map_id": map_id}
    )
    adata = _payload(after) if after.ok else {}
    arows = adata if isinstance(adata, list) else adata.get("buildings") or adata.get("items") or []
    orphan_src = any(isinstance(r, dict) and _bid(r) == src_id for r in arows)
    orphan_cons = any(isinstance(r, dict) and _bid(r) == cons_id for r in arows)
    return {
        "cycle": cycle,
        "create_ok": create.ok,
        "create_http": create.http_status,
        "create_error": create.error_message,
        "consumer_powered": powered,
        "source_building_id": src_id,
        "consumer_building_id": cons_id,
        "observed_source": found_src,
        "observed_consumer": found_cons,
        "power_info_ok": power_info_body is not None,
        "power_info": power_info_body,
        "destroy_ok": destroy.ok,
        "destroy_http": destroy.http_status,
        "destroy_error": destroy.error_message,
        "orphan_source": orphan_src,
        "orphan_consumer": orphan_cons,
        "create_body": body,
    }


async def main() -> int:
    settings = get_settings()
    report: dict = {
        "restarted": False,
        "attached": False,
        "d001_hash_match": None,
        "d005_test_health": None,
        "cycles": [],
        "ok": False,
    }
    env = inspect_modsconfig_and_bridge(settings, repo_root=ROOT)
    deploy = deploy_bridge_dll(settings, repo_root=ROOT)
    report["bridge_inspect"] = {
        "bridge_present": env.get("bridge_present"),
        "repo_present": env.get("bridge_repo_dll_present"),
        "deploy": {
            "ok": deploy.get("ok"),
            "sha256": deploy.get("sha256"),
            "copied": deploy.get("copied"),
            "skipped_identical": deploy.get("skipped_identical"),
        },
    }
    report["d001_hash_match"] = bool(deploy.get("skipped_identical") or deploy.get("copied"))

    transport, ledger, observer, executor, lifecycle, saves, _watchdog, _analyst = _runtime(
        settings
    )
    was_running = rimworld_process_running()
    session = await lifecycle.attach_or_cold_start()
    report["restarted"] = not was_running
    report["attached"] = was_running
    report["pid"] = session.pid
    await lifecycle.wait_for_api(timeout=180.0)

    prep = await ensure_playing_colony(observer, lifecycle, saves, executor)
    report["colony"] = prep
    if not prep.get("ok"):
        report["error"] = "ensure_playing_colony failed"
        OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 1

    # Bridge route registration evidence via test extension health
    health = await transport.request("GET", "/api/extensions/rimplayer-test/health")
    hbody = _payload(health) if health.ok else {}
    caps = hbody.get("capabilities") or []
    capability = str(hbody.get("capability") or "")
    report["d005_test_health"] = {
        "ok": health.ok,
        "http_status": health.http_status,
        "error": health.error_message,
        "capabilities": caps,
        "capability": capability,
        "has_create": "create-power-fixture" in caps or "create-power-fixture" in capability,
        "has_destroy": "destroy-power-fixture" in caps or "destroy-power-fixture" in capability,
    }

    enter_scenario_mode("power")
    scenario_guards._FORCE_CLI_OK = True
    try:
        scenario = QualificationScenarioTransport(transport, settings)
        map_id = int(observer.state.map_id or 0)
        for cycle in (1, 2):
            report["cycles"].append(await _one_cycle(scenario, map_id, cycle))
    finally:
        exit_scenario_mode()
        scenario_guards._FORCE_CLI_OK = None

    c1, c2 = report["cycles"][0], report["cycles"][1]
    report["ok"] = all(
        [
            report["d005_test_health"].get("has_create"),
            report["d005_test_health"].get("has_destroy"),
            c1["create_ok"],
            c1["consumer_powered"],
            c1["observed_source"],
            c1["observed_consumer"],
            c1["destroy_ok"],
            not c1["orphan_source"],
            not c1["orphan_consumer"],
            c2["create_ok"],
            c2["destroy_ok"],
            not c2["orphan_source"],
            not c2["orphan_consumer"],
            "Endpoint not found" not in str(c1.get("create_error") or ""),
        ]
    )
    OUT.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
