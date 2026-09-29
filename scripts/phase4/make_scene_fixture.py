"""Freeze the SceneGraph live fixture from the Phase 1C RIMAPI read probe (real data_sample rows).

Usage: python scripts/phase4/make_scene_fixture.py [PROBE_RESULTS.json]
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = Path(r"D:\Rim_worldplayer\artifacts\rimapi_build_contract\20260928_161738\work\PROBE_RESULTS.json")
TARGET = ROOT / "tests" / "fixtures" / "scene_probe_v1.json"
ROUTES = {
    "colonists": "/api/v1/colonists",
    "colonists_detailed": "/api/v2/colonists/detailed",
    "buildings": "/api/v1/map/buildings?map_id=0",
    "rooms": "/api/v1/map/rooms?map_id=0",
    "zones": "/api/v1/map/zones?map_id=0",
    "creatures": "/api/v1/map/creatures/summary?map_id=0",
    "alerts": "/api/v1/ui/alerts",
    "power": "/api/v1/map/power/info?map_id=0",
    "game_state": "/api/v1/game/state",
}


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    raw = source.read_bytes()
    results = json.loads(raw)["read_probe"]["results"]
    payload: dict[str, object] = {
        "schema": "rimplayer.phase4.scene_fixture.v1",
        "source": source.name,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
    }
    for key, route in ROUTES.items():
        row = results.get(route)
        payload[key] = None if not isinstance(row, dict) else row.get("data_sample")
        payload[f"{key}_utc"] = None if not isinstance(row, dict) else row.get("utc")
    TARGET.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(TARGET, TARGET.stat().st_size, {k: payload[k] is not None for k in ROUTES})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
