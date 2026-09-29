"""Read-only snapshot of every work table's bills (GET /api/v1/map/work-tables + /api/v1/buildings/bills).

Taken after the controller stopped and before the game is quit, as an independent readback of the final
bill state. Sends no mutation.

Usage: bills_read.py --out OUT_JSON
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "night_run"))
import common as C  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))


async def main(ns: argparse.Namespace) -> int:
    from rimplayer.config import get_settings
    from rimplayer.transport import Transport

    transport = Transport(get_settings().rimapi_url)
    rec: dict[str, Any] = {"schema": "STEWARD_3B_BILLS_READ_V1", "utc": C.utc(), "tables": []}

    async def get(route: str, query: dict[str, Any]) -> Any:
        res = await transport.request("GET", route, query=query, timeout=10.0, max_read_retries=0, lifecycle=True,
                                      quiet_network=True)
        return res.envelope.data if (res.ok and res.envelope) else None

    try:
        g = await get("/api/v1/game/state", {})
        rec["game_tick"] = g.get("game_tick") if isinstance(g, dict) else None
        tables = await get("/api/v1/map/work-tables", {"map_id": 0})
        for t in tables if isinstance(tables, list) else []:
            bid = t.get("id") if isinstance(t, dict) else None
            if not isinstance(bid, int):
                continue
            bills = await get("/api/v1/buildings/bills", {"building_id": bid})
            rec["tables"].append({"building_id": bid, "def_name": t.get("def_name"),
                                  "bills": bills if isinstance(bills, list) else None})
        rec["ok"] = True
    except Exception as exc:  # noqa: BLE001
        rec["ok"] = False
        rec["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        C.write_json(Path(ns.out).resolve(), rec)
        try:
            await transport.aclose()
        except Exception:  # noqa: BLE001
            pass
    print(json.dumps({"ok": rec.get("ok"), "tables": len(rec["tables"])}), flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    raise SystemExit(asyncio.run(main(ap.parse_args())))
