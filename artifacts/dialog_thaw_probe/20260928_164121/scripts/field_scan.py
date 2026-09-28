"""Read-only: find Phase 1C probed GET routes whose shape/sample mentions a field substring."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
P1C = REPO / "artifacts" / "rimapi_build_contract" / "20260928_161738"

needle = sys.argv[1].lower()
data = json.loads((P1C / "work" / "PROBE_RESULTS.json").read_text(encoding="utf-8"))
for route, row in data["read_probe"]["results"].items():
    text = json.dumps({"shape": row.get("data_shape"), "sample": row.get("data_sample")})
    keys = sorted(set(re.findall(r'"([A-Za-z_]*' + re.escape(needle) + r'[A-Za-z_]*)"', text, flags=re.I)))
    if keys:
        print(route, keys[:8])
