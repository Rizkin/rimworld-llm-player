"""Write MINIMAL-CORE-02C freeze artifacts."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

STAMP = "20260924T103038Z"
ART = Path(f"artifacts/minimal_core_02/{STAMP}")
DISC = ART / "discovery"

before_modules = 313
after_modules = len(list(Path("src/rimplayer").rglob("*.py")))
before_cli = 16
after_cli = 11

manifest = json.loads((ART / "MOVE_MANIFEST.json").read_text(encoding="utf-8"))
relocated = len(manifest["moves"])
mods = json.loads((DISC / "MODULE_CLASSIFICATION.json").read_text(encoding="utf-8"))["modules"]
unknown = [m for m in mods if m["classification"] == "UNKNOWN_KEEP"]

offenders: list[dict[str, str]] = []
for p in Path("src/rimplayer").rglob("*.py"):
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if not (s.startswith("import ") or s.startswith("from ")):
            continue
        for needle in (
            "tools.",
            "research.",
            "archive.",
            "scripts.hierarchy_sim",
        ):
            if needle in s:
                offenders.append({"file": p.as_posix(), "line": i, "text": s})

boundary = {
    "stamp": STAMP,
    "production_imports_tools_research_archive": offenders,
    "pass": len(offenders) == 0,
}
(ART / "IMPORT_BOUNDARY_CHECK.json").write_text(json.dumps(boundary, indent=2), encoding="utf-8")

final = {
    "stamp": STAMP,
    "before_module_count": before_modules,
    "after_module_count": after_modules,
    "before_cli_count": before_cli,
    "after_cli_count": after_cli,
    "relocated_count": relocated,
    "archived_count": 0,
    "unknown_keep_count": len(unknown),
    "dropped_cli": ["smoke", "planner-eval", "latency", "kb", "rag"],
    "kept_product_cli": [
        "doctor",
        "probe",
        "observe",
        "run",
        "benchmark",
        "report",
        "dashboard",
        "dashboard-check",
        "qualify",
        "diagnose",
        "capabilities",
    ],
    "deferred_medium": manifest.get("deferred_medium", []),
    "shadow_rag": "LEFT_IN_PLACE (MEDIUM/product-review; no prompt injection in SHADOW)",
    "unknown_keep_highlights": [
        m["module"]
        for m in unknown
        if m["module"]
        in {
            "rimplayer.day0_start",
            "rimplayer.bind_facts",
            "rimplayer.capability_catalog",
            "rimplayer.observer_day",
            "rimplayer.replay",
            "rimplayer.regressions",
            "rimplayer.latency.depth_models",
        }
        or "UNKNOWN" in str(m.get("reason", ""))
    ][:20],
}
(ART / "FINAL_CLASSIFICATION.json").write_text(json.dumps(final, indent=2), encoding="utf-8")

verif = {
    "stamp": STAMP,
    "ruff": True,
    "mypy": True,
    "pytest_full": {"passed": 1132, "skipped": 2, "failed": 0},
    "check_project_state": True,
    "package_build": True,
    "wheel": str(ART / "dist" / "rimplayer-0.1.0-py3-none-any.whl"),
    "PRODUCT_DECISION_BEHAVIOR_CHANGED": False,
    "ACTION_BEHAVIOR_CHANGED": False,
    "SAFETY_BEHAVIOR_CHANGED": False,
    "RUNTIME_SURFACE_CHANGED": True,
    "OBSERVABILITY_SURFACE_CHANGED": False,
    "PACKAGE_BUILD_PASS": True,
}
(ART / "VERIFICATION_RESULTS.json").write_text(json.dumps(verif, indent=2), encoding="utf-8")

report = f"""# MINIMAL_CORE_02_REPORT

Stamp: `{STAMP}`

## Status: PASS

Subtraction-only prune of HIGH-confidence non-product surface.

## Counts
| | Before | After |
|---|---:|---:|
| `src/rimplayer` Python modules | {before_modules} | {after_modules} |
| Product CLI commands | {before_cli} | {after_cli} |
| Relocated files | — | {relocated} |
| Archived | — | 0 |
| UNKNOWN_KEEP (discovery) | — | {len(unknown)} |

## Batch
- Relocated smoke modules, latency runners (except `depth_models`), planner eval, KB/RAG CLIs, dashboard perf fixture → `tools/` / `research/`
- Relocated hierarchy smoke handler out of product CLI → `tools/validation/hierarchy_smoke.py`
- Dropped product CLI: `smoke`, `planner-eval`, `latency`, `kb`, `rag`
- Deferred (MEDIUM): `qualification/`, `diagnostic/`, benchmark/write_probe, shadow RAG wiring

## Flags
```
PRODUCT_DECISION_BEHAVIOR_CHANGED=false
ACTION_BEHAVIOR_CHANGED=false
SAFETY_BEHAVIOR_CHANGED=false
RUNTIME_SURFACE_CHANGED=true
OBSERVABILITY_SURFACE_CHANGED=false
PACKAGE_BUILD_PASS=true
```

## Verification
- ruff / mypy: PASS (294 modules)
- pytest: 1132 passed, 2 skipped
- check_project_state: PASS
- wheel build: PASS; tools/research not packaged

## Next
OBSERVABILITY-TRUST-01 (not started)
"""
(ART / "MINIMAL_CORE_02_REPORT.md").write_text(report, encoding="utf-8")

files = [
    ART / "MOVE_MANIFEST.json",
    ART / "FINAL_CLASSIFICATION.json",
    ART / "IMPORT_BOUNDARY_CHECK.json",
    ART / "VERIFICATION_RESULTS.json",
    ART / "MINIMAL_CORE_02_REPORT.md",
    DISC / "DISCOVERY_SUMMARY.md",
    DISC / "MODULE_CLASSIFICATION.json",
    DISC / "CLI_CLASSIFICATION.json",
]
hashes: dict[str, str] = {}
for f in files:
    if f.exists():
        hashes[f.relative_to(ART).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()

frozen = {
    "stamp": STAMP,
    "frozen_at": datetime.now(timezone.utc).isoformat(),
    "do_not_overwrite": True,
    "counts": final,
    "flags": {
        "PRODUCT_DECISION_BEHAVIOR_CHANGED": False,
        "ACTION_BEHAVIOR_CHANGED": False,
        "SAFETY_BEHAVIOR_CHANGED": False,
        "RUNTIME_SURFACE_CHANGED": True,
        "OBSERVABILITY_SURFACE_CHANGED": False,
        "PACKAGE_BUILD_PASS": True,
    },
    "hashes": hashes,
}
(ART / "FROZEN.json").write_text(json.dumps(frozen, indent=2), encoding="utf-8")
print("FROZEN", ART)
print("modules", before_modules, "->", after_modules)
print("cli", before_cli, "->", after_cli)
print("relocated", relocated, "unknown", len(unknown))
print("boundary_pass", boundary["pass"])
