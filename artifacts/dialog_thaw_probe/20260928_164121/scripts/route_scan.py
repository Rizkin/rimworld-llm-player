"""Read-only: list Phase 1C READ routes relevant to the probe with their live probe shapes."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
P1C = REPO / "artifacts" / "rimapi_build_contract" / "20260928_161738"

pattern = re.compile(sys.argv[1] if len(sys.argv) > 1 else "faction|quest|incident|letter|research|things|colonist|draft|work")
norm = json.loads((P1C / "NORMALIZED_ENDPOINTS.json").read_text(encoding="utf-8"))
for ep in norm["endpoints"]:
    if pattern.search(ep["path"]):
        probe = ep.get("probe") or {}
        calls = probe.get("calls") or []
        shapes = [(c.get("query"), c.get("http_status"), c.get("top_level_shape"), c.get("bytes")) for c in calls]
        print(ep["method"], ep["path"], ep["class"], "allowlisted" if ep["allowlisted"] else "", shapes[:2])
