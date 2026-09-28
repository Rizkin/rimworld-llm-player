"""Read-only: category / forbidden histogram of GET /api/v1/map/things?map_id=0."""

from __future__ import annotations

import asyncio
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_lib as L  # noqa: E402


async def main() -> None:
    s = L.Session("thingscan")
    try:
        things = (await s.get("/api/v1/map/things", {"map_id": 0}))["data"] or []
    finally:
        await s.close()
    hist = collections.Counter((tuple(t.get("categories") or []), t.get("is_forbidden")) for t in things)
    for key, n in hist.most_common(25):
        print(n, key)
    for t in things[:3]:
        print(t)


asyncio.run(main())
