"""MINIMAL-CORE-02A discovery: static reachability + classifications."""
from __future__ import annotations

import ast
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("src/rimplayer")
STAMP = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
OUT = Path(f"artifacts/minimal_core_02/{STAMP}/discovery")
OUT.mkdir(parents=True, exist_ok=True)
print("STAMP", STAMP)

py_files = sorted(ROOT.rglob("*.py"))
mod_of: dict[Path, str] = {}
for p in py_files:
    rel = p.relative_to("src").with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    mod_of[p] = ".".join(parts)

path_of = {v: k for k, v in mod_of.items()}
all_mods = sorted(mod_of.values())


def parse_imports2(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return set()
    cur = mod_of[path]
    if path.name == "__init__.py":
        pkg_parts = cur.split(".")
    else:
        pkg_parts = cur.split(".")[:-1]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level > len(pkg_parts):
                    continue
                base = pkg_parts[: len(pkg_parts) - node.level]
                if node.module:
                    abs_mod = ".".join([*base, *node.module.split(".")])
                else:
                    abs_mod = ".".join(base)
                if abs_mod:
                    found.add(abs_mod)
            elif node.module:
                found.add(node.module)
    return found


imports_of: dict[str, set[str]] = {}
importers: dict[str, set[str]] = defaultdict(set)
for p, mod in mod_of.items():
    raw = parse_imports2(p)
    resolved: set[str] = set()
    for imp in raw:
        if not imp.startswith("rimplayer"):
            continue
        if imp in path_of:
            resolved.add(imp)
        else:
            parts = imp.split(".")
            for i in range(len(parts), 0, -1):
                cand = ".".join(parts[:i])
                if cand in path_of:
                    resolved.add(cand)
                    break
    imports_of[mod] = resolved
    for dep in resolved:
        importers[dep].add(mod)

PRODUCT_ROOTS = [
    "rimplayer.cli",
    "rimplayer.lifecycle",
    "rimplayer.loop",
    "rimplayer.observer",
    "rimplayer.reflexes",
    "rimplayer.executor",
    "rimplayer.grand_strategy",
    "rimplayer.planner",
    "rimplayer.dashboard.app",
    "rimplayer.dashboard.routes",
    "rimplayer.ledger",
    "rimplayer.config",
    "rimplayer.strategy",
    "rimplayer.combat",
    "rimplayer.medical",
    "rimplayer.production",
    "rimplayer.power",
    "rimplayer.temperature_safety",
    "rimplayer.launcher",
    "rimplayer.saves",
    "rimplayer.transport",
    "rimplayer.intents",
    "rimplayer.authorization",
    "rimplayer.watchdog",
    "rimplayer.playbooks",
]
PRODUCT_ROOTS = [
    r
    for r in PRODUCT_ROOTS
    if r in path_of or any(m.startswith(r + ".") for m in all_mods)
]

prod_seeds = {
    "rimplayer.loop",
    "rimplayer.lifecycle",
    "rimplayer.observer",
    "rimplayer.dashboard.app",
    "rimplayer.executor",
    "rimplayer.reflexes",
    "rimplayer.launcher",
    "rimplayer.config",
    "rimplayer.ledger",
}
prod_reachable: set[str] = set()
stack = [s for s in prod_seeds if s in path_of]
while stack:
    m = stack.pop()
    if m in prod_reachable:
        continue
    prod_reachable.add(m)
    for dep in imports_of.get(m, ()):
        stack.append(dep)

cli_reachable: set[str] = set()
stack = ["rimplayer.cli"] if "rimplayer.cli" in path_of else []
while stack:
    m = stack.pop()
    if m in cli_reachable:
        continue
    if m not in path_of:
        continue
    cli_reachable.add(m)
    for dep in imports_of.get(m, ()):
        stack.append(dep)

print(
    "all",
    len(all_mods),
    "prod_reachable",
    len(prod_reachable),
    "cli_reachable",
    len(cli_reachable),
)

dyn_patterns = [
    (r"importlib\.import_module\s*\(\s*['\"]([^'\"]+)['\"]", "importlib.import_module"),
    (r"__import__\s*\(\s*['\"]([^'\"]+)['\"]", "__import__"),
    (r"python\s+-m\s+(rimplayer(?:\.\w+)*)", "python -m"),
]
allowlist: list[dict[str, object]] = []
for p in py_files:
    text = p.read_text(encoding="utf-8", errors="replace")
    for pat, kind in dyn_patterns:
        for m in re.finditer(pat, text):
            allowlist.append(
                {
                    "file": str(p.as_posix()),
                    "kind": kind,
                    "target": m.group(1),
                    "line": text[: m.start()].count("\n") + 1,
                }
            )
    for m in re.finditer(r"['\"](rimplayer(?:\.\w+)+)['\"]", text):
        tgt = m.group(1)
        if tgt not in path_of and not any(x.startswith(tgt + ".") for x in all_mods):
            continue
        line_no = text[: m.start()].count("\n") + 1
        lines = text.splitlines()
        line = lines[line_no - 1] if line_no <= len(lines) else ""
        if "import " in line and "importlib" not in line and "__import__" not in line:
            continue
        allowlist.append(
            {
                "file": str(p.as_posix()),
                "kind": "string_module_ref",
                "target": tgt,
                "line": line_no,
            }
        )

seen: set[tuple[object, ...]] = set()
allowlist_dedup: list[dict[str, object]] = []
for a in allowlist:
    key = (a["file"], a["kind"], a["target"], a["line"])
    if key in seen:
        continue
    seen.add(key)
    allowlist_dedup.append(a)

dyn_targets = {str(a["target"]) for a in allowlist_dedup if str(a["target"]).startswith("rimplayer")}

tests_root = Path("tests")
test_refs: dict[str, int] = defaultdict(int)
test_files = list(tests_root.rglob("*.py")) if tests_root.exists() else []
for tf in test_files:
    t = tf.read_text(encoding="utf-8", errors="replace")
    for mod in all_mods:
        if re.search(rf"(?:from|import)\s+{re.escape(mod)}\b", t):
            test_refs[mod] += 1

CLI_CLASS = {
    "doctor": ("PRODUCT", "connectivity check for operators"),
    "probe": ("VALIDATION", "RIMAPI discovery / live-write probes"),
    "observe": ("PRODUCT", "observer-only poll"),
    "smoke": ("VALIDATION", "suite smokes"),
    "planner-eval": ("VALIDATION", "planner eval harness"),
    "run": ("PRODUCT", "main unattended play entry"),
    "benchmark": ("VALIDATION", "Gate 9B/9C series runner"),
    "report": ("PRODUCT", "post-run reporting"),
    "dashboard": ("PRODUCT", "local command center"),
    "dashboard-check": ("VALIDATION", "SQLite truth check"),
    "qualify": ("VALIDATION", "pre-Gate-9B qualification campaign"),
    "diagnose": ("VALIDATION", "diagnostic campaign"),
    "latency": ("VALIDATION", "offline model latency benchmarks"),
    "capabilities": ("VALIDATION", "endpoint dump classification"),
    "kb": ("RESEARCH", "knowledge corpus tooling; runtime KB separate"),
    "rag": ("RESEARCH", "hybrid RAG tooling; shadow runtime separate"),
}

SMOKE_OR_VALIDATION_MODULES = {
    "rimplayer.cloud_smoke",
    "rimplayer.hybrid_smoke",
    "rimplayer.combat_smoke",
    "rimplayer.planner_smoke",
    "rimplayer.random_smoke",
    "rimplayer.regression_smoke",
    "rimplayer.demo_start",
    "rimplayer.write_probe",
    "rimplayer.benchmark",
    "rimplayer.benchmark_runner",
    "rimplayer.planner.eval",
    "rimplayer.intelligence.qualify_runtime",
    "rimplayer.intelligence.fixtures_runtime",
    "rimplayer.dashboard.perf_fixture",
    "rimplayer.dashboard.check",
    "rimplayer.knowledge.cli",
    "rimplayer.knowledge.rag.cli",
    "rimplayer.knowledge.rag.eval",
}

# Ambiguous — need prod-importer check; default UNKNOWN_KEEP if unsure
AMBIGUOUS = {
    "rimplayer.day0_start",
    "rimplayer.tile_select",
    "rimplayer.replay",
    "rimplayer.observer_day",
    "rimplayer.regressions",
    "rimplayer.bind_facts",
    "rimplayer.capabilities",
    "rimplayer.capability_catalog",
    "rimplayer.reporting",
}


def is_under(mod: str, prefixes: list[str]) -> bool:
    for p in prefixes:
        base = p.rstrip(".")
        if mod == base or mod.startswith(base + "."):
            return True
    return False


CORE_EXACT = {
    "rimplayer.loop",
    "rimplayer.lifecycle",
    "rimplayer.observer",
    "rimplayer.executor",
    "rimplayer.reflexes",
    "rimplayer.combat",
    "rimplayer.medical",
    "rimplayer.config",
    "rimplayer.ledger",
    "rimplayer.intents",
    "rimplayer.authorization",
    "rimplayer.transport",
    "rimplayer.models",
    "rimplayer.state",
    "rimplayer.cli",
    "rimplayer.__main__",
    "rimplayer.__init__",
    "rimplayer.launcher",
    "rimplayer.saves",
    "rimplayer.arbiter",
    "rimplayer.failures",
    "rimplayer.logging",
    "rimplayer.classify",
    "rimplayer.verification",
    "rimplayer.work_policy",
    "rimplayer.queue_health",
    "rimplayer.world_cache",
    "rimplayer.dialogs",
    "rimplayer.production",
    "rimplayer.power",
    "rimplayer.temperature_safety",
    "rimplayer.farm",
    "rimplayer.map_analyst",
    "rimplayer.watchdog",
    "rimplayer.alert_kinds",
}

classifications: dict[str, dict[str, object]] = {}
for mod in all_mods:
    imps = sorted(importers.get(mod, []))
    prod_imps = [i for i in imps if i in prod_reachable]
    in_prod = mod in prod_reachable
    tests_n = test_refs.get(mod, 0)

    classification = "UNKNOWN_KEEP"
    action = "KEEP"
    confidence = "LOW"
    responsibility = "unclassified"
    reason = "insufficient evidence"

    if is_under(mod, ["rimplayer.qualification", "rimplayer.diagnostic", "rimplayer.latency"]):
        classification = "ACTIVE_VALIDATION"
        action = "RELOCATE"
        confidence = "HIGH"
        responsibility = "validation/qualification tooling"
        reason = "only used via validation CLI; not on production run/dashboard path"
        if prod_imps:
            classification = "UNKNOWN_KEEP"
            action = "KEEP"
            confidence = "MEDIUM"
            reason = f"validation package but prod importers {prod_imps[:5]}"
    elif mod in SMOKE_OR_VALIDATION_MODULES or mod.endswith("_smoke"):
        if not prod_imps and not in_prod:
            classification = "ACTIVE_VALIDATION"
            action = "RELOCATE"
            confidence = "HIGH"
            responsibility = "smoke/validation/research CLI helper"
            reason = "CLI smoke/benchmark/eval only; not imported by production loop"
        else:
            classification = "UNKNOWN_KEEP"
            action = "KEEP"
            confidence = "MEDIUM"
            responsibility = "smoke helper also reachable from production"
            reason = f"production importers or reachable: {prod_imps[:5]}"
    elif mod in AMBIGUOUS:
        classification = "UNKNOWN_KEEP"
        action = "KEEP"
        confidence = "LOW" if not prod_imps else "MEDIUM"
        responsibility = "shared helper; product vs validation unclear"
        reason = (
            f"ambiguous role; prod_imps={prod_imps[:5]}; "
            "static absence alone is not archive evidence"
        )
        if in_prod or prod_imps:
            classification = "ACTIVE_SUPPORT"
            action = "KEEP"
            confidence = "MEDIUM"
            reason = f"reachable/imported by production: {prod_imps[:5] or 'in prod graph'}"
    elif in_prod:
        if mod.startswith("rimplayer.knowledge.rag"):
            classification = "ACTIVE_SUPPORT"
            action = "KEEP"
            confidence = "MEDIUM"
            responsibility = "shadow/active RAG; shadow does not inject prompts"
            reason = (
                "wired in loop for shadow retrieval/ledger; "
                "leave wiring this pass (PRODUCT_REVIEW for shadow removal)"
            )
        elif mod in CORE_EXACT or (
            (mod.startswith("rimplayer.planner.") and mod != "rimplayer.planner.eval")
            or mod.startswith("rimplayer.grand_strategy.")
            or mod.startswith("rimplayer.strategy.")
            or mod.startswith("rimplayer.dashboard.")
            or mod.startswith("rimplayer.alerts.")
            or mod.startswith("rimplayer.blocking_dialog.")
            or mod.startswith("rimplayer.watchdogs.")
            or mod.startswith("rimplayer.playbooks.")
            or mod.startswith("rimplayer.intelligence.")
            or mod.startswith("rimplayer.knowledge.")
            or mod.startswith("rimplayer.cloud.")
        ):
            classification = "CORE_PRODUCTION"
            action = "KEEP"
            confidence = "HIGH"
            responsibility = "product runtime / planner / dashboard / intelligence"
            reason = "on production reachability graph from loop/lifecycle/dashboard"
        else:
            classification = "ACTIVE_SUPPORT"
            action = "KEEP"
            confidence = "HIGH"
            responsibility = "production-reachable support"
            reason = "reachable from production seeds"
    elif mod in cli_reachable:
        classification = "ACTIVE_SUPPORT"
        action = "KEEP"
        confidence = "MEDIUM"
        responsibility = "CLI-reachable but not production loop"
        reason = "reachable from CLI; leave unless HIGH validation"
        if "cli" in mod.split(".")[-1] or mod.endswith(".eval"):
            if not prod_imps:
                classification = "NOT_PRODUCT_RUNTIME_RESIDENT"
                action = "RELOCATE"
                confidence = "HIGH"
                responsibility = "research/validation CLI module"
                reason = "CLI tooling only; not production-reachable"
    else:
        classification = "UNKNOWN_KEEP"
        action = "KEEP"
        confidence = "LOW"
        responsibility = "not on prod/cli static graph"
        reason = (
            f"importers={imps[:8]}; static-graph absence ≠ archive evidence → UNKNOWN_KEEP"
        )

    classifications[mod] = {
        "module": mod,
        "path": str(path_of[mod].as_posix()),
        "classification": classification,
        "action": action,
        "confidence": confidence,
        "responsibility": responsibility,
        "reason": reason,
        "importers": imps[:40],
        "importer_count": len(imps),
        "in_prod_reachable": in_prod,
        "in_cli_reachable": mod in cli_reachable,
        "tests_reference_count": tests_n,
        "cli_exposure": None,
    }

# Sanity prints for ambiguous
for special in sorted(AMBIGUOUS | SMOKE_OR_VALIDATION_MODULES):
    if special not in classifications:
        continue
    c = classifications[special]
    print(
        special,
        c["classification"],
        c["confidence"],
        "prod",
        c["in_prod_reachable"],
        "imps",
        c["importers"][:6],
    )

(OUT / "PRODUCT_ROOTS.json").write_text(
    json.dumps(
        {
            "stamp": STAMP,
            "roots": sorted(PRODUCT_ROOTS),
            "production_seeds": sorted(prod_seeds),
            "notes": (
                "Reachability BFS from production seeds "
                "(loop/lifecycle/dashboard/executor/reflexes/launcher)."
            ),
        },
        indent=2,
    ),
    encoding="utf-8",
)

(OUT / "RUNTIME_REACHABILITY.json").write_text(
    json.dumps(
        {
            "stamp": STAMP,
            "production_reachable_count": len(prod_reachable),
            "cli_reachable_count": len(cli_reachable),
            "production_reachable": sorted(prod_reachable),
            "cli_only": sorted(cli_reachable - prod_reachable),
            "unreachable_from_cli": sorted(set(all_mods) - cli_reachable),
        },
        indent=2,
    ),
    encoding="utf-8",
)

(OUT / "DYNAMIC_IMPORT_ALLOWLIST.json").write_text(
    json.dumps(
        {
            "stamp": STAMP,
            "entries": allowlist_dedup,
            "confirmed_runtime_targets": sorted(dyn_targets),
            "rule": (
                "Absence from static graph alone is never archive evidence. "
                "Confirmed dynamic refs are allowlisted."
            ),
        },
        indent=2,
    ),
    encoding="utf-8",
)

(OUT / "MODULE_CLASSIFICATION.json").write_text(
    json.dumps(
        {"stamp": STAMP, "modules": [classifications[m] for m in sorted(classifications)]},
        indent=2,
    ),
    encoding="utf-8",
)

cli_out = [
    {"command": cmd, "classification": cls, "reason": reason}
    for cmd, (cls, reason) in CLI_CLASS.items()
]
(OUT / "CLI_CLASSIFICATION.json").write_text(
    json.dumps({"stamp": STAMP, "commands": cli_out}, indent=2),
    encoding="utf-8",
)

db_tables = [
    ("runs", "PRODUCT_CURRENT"),
    ("timelines", "PRODUCT_CURRENT"),
    ("actions", "PRODUCT_CURRENT"),
    ("pending_actions", "PRODUCT_CURRENT"),
    ("planner_decisions", "PRODUCT_CURRENT"),
    ("capability_probes", "PRODUCT_OBSERVABILITY"),
    ("save_checkpoints", "PRODUCT_CURRENT"),
    ("failures", "PRODUCT_CURRENT"),
    ("alerts", "PRODUCT_CURRENT"),
    ("alert_events", "PRODUCT_CURRENT"),
    ("strategic_memory", "PRODUCT_CURRENT"),
    ("dashboard_snapshots", "PRODUCT_OBSERVABILITY"),
    ("controller_heartbeats", "PRODUCT_OBSERVABILITY"),
    ("dashboard_metric_samples", "PRODUCT_OBSERVABILITY"),
    ("strategic_epochs", "PRODUCT_CURRENT"),
    ("strategic_objectives", "PRODUCT_CURRENT"),
    ("strategy_review_requests", "PRODUCT_CURRENT"),
    ("grand_strategy_cycles", "PRODUCT_CURRENT"),
    ("grand_strategy_objectives", "PRODUCT_CURRENT"),
    ("grand_strategy_reviews", "PRODUCT_CURRENT"),
    ("grand_strategy_requests", "PRODUCT_CURRENT"),
    ("blocking_dialog_events", "PRODUCT_CURRENT"),
    ("blocking_dialog_attempts", "PRODUCT_CURRENT"),
    ("blocking_dialog_resolutions", "PRODUCT_CURRENT"),
    ("blocking_dialog_names", "PRODUCT_CURRENT"),
    ("controller_config_requests", "PRODUCT_CURRENT"),
    ("run_controller_config", "PRODUCT_CURRENT"),
    ("knowledge_retrievals", "PRODUCT_OBSERVABILITY"),
    ("rag_retrievals", "PRODUCT_OBSERVABILITY"),
]
(OUT / "DATABASE_INVENTORY.json").write_text(
    json.dumps(
        {
            "stamp": STAMP,
            "tables": [
                {
                    "table": t,
                    "classification": c,
                    "action": "KEEP",
                    "note": "Do not drop tables",
                }
                for t, c in db_tables
            ],
        },
        indent=2,
    ),
    encoding="utf-8",
)

cc = Counter(str(c["classification"]) for c in classifications.values())
high_reloc = [
    c
    for c in classifications.values()
    if c["action"] == "RELOCATE" and c["confidence"] == "HIGH"
]
high_arch = [
    c
    for c in classifications.values()
    if c["action"] == "ARCHIVE" and c["confidence"] == "HIGH"
]
unknown = [c for c in classifications.values() if c["classification"] == "UNKNOWN_KEEP"]

# Conservative 02B proposal: small safe set first
# Prefer relocating latency (small) + smoke modules + planner.eval
# Defer mass qualification/diagnostic move if too large for one safe batch —
# but plan allows HIGH relocate of ACTIVE_VALIDATION. Prefer small batch:
# latency package + clear smoke modules + write_probe + benchmark* + planner.eval
# + knowledge CLI modules. Leave qualification/diagnostic as HIGH but note
# mass-move risk → still do if HIGH and plan says one batch.

small_batch_prefixes = (
    "rimplayer.latency",
)
small_batch_exact = {
    "rimplayer.cloud_smoke",
    "rimplayer.hybrid_smoke",
    "rimplayer.combat_smoke",
    "rimplayer.planner_smoke",
    "rimplayer.random_smoke",
    "rimplayer.regression_smoke",
    "rimplayer.write_probe",
    "rimplayer.benchmark",
    "rimplayer.benchmark_runner",
    "rimplayer.planner.eval",
    "rimplayer.demo_start",
    "rimplayer.dashboard.perf_fixture",
    "rimplayer.knowledge.cli",
    "rimplayer.knowledge.rag.cli",
    "rimplayer.knowledge.rag.eval",
    "rimplayer.intelligence.qualify_runtime",
    "rimplayer.intelligence.fixtures_runtime",
}

# Mark large packages: still HIGH relocate but recommend as primary batch
# Plan: "A small safe reduction beats a large unsafe one."
# We'll relocate: latency/, smoke modules, benchmarks, planner.eval, research CLIs,
# dashboard.perf_fixture, and DROP CLI commands that only serve those —
# BUT keep qualify/diagnose CLI and packages in place as MEDIUM deferral?
# No — they're HIGH ACTIVE_VALIDATION. Relocating qualification is ~80 files
# and breaks many tests that import rimplayer.qualification.
# Safer: relocate only small_batch this pass; reclassify qualification/diagnostic
# as KEEP/MEDIUM for later pass to avoid mass unsafe move.

for mod, c in classifications.items():
    if is_under(mod, ["rimplayer.qualification", "rimplayer.diagnostic"]):
        if c["action"] == "RELOCATE" and c["confidence"] == "HIGH":
            c["confidence"] = "MEDIUM"
            c["action"] = "KEEP"
            c["reason"] = (
                "HIGH evidence as validation-only, but mass relocate deferred: "
                "small-safe batch preferred; leave in place for later pass"
            )
            c["classification"] = "ACTIVE_VALIDATION"

high_reloc = [
    c
    for c in classifications.values()
    if c["action"] == "RELOCATE" and c["confidence"] == "HIGH"
]

# Ensure small batch members that are HIGH stay
proposed = []
for c in high_reloc:
    mod = str(c["module"])
    if is_under(mod, list(small_batch_prefixes)) or mod in small_batch_exact:
        dest = "tools/validation/" if "knowledge" not in mod else "research/tools/"
        if is_under(mod, ["rimplayer.latency"]):
            dest = "tools/latency/"
        elif mod.startswith("rimplayer.knowledge"):
            dest = "research/kb_cli/"
        elif "smoke" in mod or mod in {
            "rimplayer.benchmark",
            "rimplayer.benchmark_runner",
            "rimplayer.planner.eval",
            "rimplayer.write_probe",
            "rimplayer.demo_start",
        }:
            dest = "tools/validation/"
        elif "intelligence" in mod or "perf_fixture" in mod:
            dest = "tools/validation/"
        proposed.append({**c, "proposed_dest_root": dest})

summary = f"""# DISCOVERY_SUMMARY — MINIMAL-CORE-02A

Stamp: `{STAMP}`

## Before counts
- Python modules in `src/rimplayer`: **{len(all_mods)}**
- Production-reachable (static from loop/lifecycle/dashboard seeds): **{len(prod_reachable)}**
- CLI-reachable: **{len(cli_reachable)}**
- CLI commands: **{len(CLI_CLASS)}**

## Classification counts
{chr(10).join(f"- {k}: {v}" for k, v in sorted(cc.items()))}

## 02B proposed HIGH-confidence batch (small/safe)
Relocate **{len(proposed)}** modules (latency package, smoke/benchmark/eval helpers, research CLIs).
Defer mass `qualification/` + `diagnostic/` relocate (MEDIUM keep-in-place despite validation-only evidence).

Proposed:
{chr(10).join(f"- `{p['module']}` → `{p['proposed_dest_root']}`" for p in proposed)}

## UNKNOWN_KEEP: {len(unknown)}
Left in place. Highlights: ambiguous shared helpers (`day0_start`, `tile_select`, `capabilities`, …).

## RAG note
Shadow RAG is wired in `loop.py` but injects prompt text only when `RagMode.ACTIVE`.
**02B:** leave RAG package + loop wiring (MEDIUM / product-review). No shadow startup removal this pass.

## Database
All ledger tables classified KEEP. Do not drop tables.

## Budget
One discovery done. Next: 02B one HIGH-only prune batch.
"""
(OUT / "DISCOVERY_SUMMARY.md").write_text(summary, encoding="utf-8")
(OUT / "PROPOSED_BATCH.json").write_text(
    json.dumps({"stamp": STAMP, "proposed": proposed}, indent=2),
    encoding="utf-8",
)

lines = ["# MODULE_CLASSIFICATION", "", f"Stamp: {STAMP}", ""]
for c in sorted(classifications.values(), key=lambda x: (str(x["classification"]), str(x["module"]))):
    lines.append(f"## `{c['module']}`")
    lines.append(f"- classification: **{c['classification']}**")
    lines.append(f"- action: {c['action']} ({c['confidence']})")
    lines.append(f"- responsibility: {c['responsibility']}")
    lines.append(f"- reason: {c['reason']}")
    lines.append(f"- tests_reference_count: {c['tests_reference_count']} (context only)")
    lines.append("")
(OUT / "MODULE_CLASSIFICATION.md").write_text("\n".join(lines), encoding="utf-8")

# Recompute after deferral
cc2 = Counter(str(c["classification"]) for c in classifications.values())
(OUT / "MODULE_CLASSIFICATION.json").write_text(
    json.dumps(
        {"stamp": STAMP, "modules": [classifications[m] for m in sorted(classifications)]},
        indent=2,
    ),
    encoding="utf-8",
)

print("OUT", OUT)
print("counts", dict(cc2))
print("HIGH relocate", len(high_reloc))
print("proposed batch", len(proposed))
print("UNKNOWN", len(unknown))
for p in proposed:
    print(" RELOC", p["module"], "->", p["proposed_dest_root"])
