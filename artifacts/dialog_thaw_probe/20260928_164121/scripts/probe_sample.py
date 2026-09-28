"""Read-only: print Phase 1C probe samples for given route paths (truncated)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
P1C = REPO / "artifacts" / "rimapi_build_contract" / "20260928_161738"

data = json.loads((P1C / "work" / "PROBE_RESULTS.json").read_text(encoding="utf-8"))
results = data["read_probe"]["results"]
limit = int(sys.argv[1])
for path in sys.argv[2:]:
    for key, row in results.items():
        if key == path or key.split("?")[0] == path:
            print("====", key)
            print(json.dumps(row, default=str)[:limit])
