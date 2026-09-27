"""MINIMAL-CORE-02B: one HIGH-only relocate batch + drop non-product CLI."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STAMP = "20260924T103038Z"  # match 02A discovery stamp
ART = REPO / "artifacts" / "minimal_core_02" / STAMP
ART.mkdir(parents=True, exist_ok=True)

manifest: list[dict[str, str]] = []


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def move_file(src: Path, dest: Path, classification: str, reason: str) -> None:
    if not src.is_file():
        raise FileNotFoundError(src)
    digest = sha256(src)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError(dest)
    shutil.move(str(src), str(dest))
    rel_src = src.relative_to(REPO).as_posix()
    rel_dest = dest.relative_to(REPO).as_posix()
    manifest.append(
        {
            "source_path": rel_src,
            "destination_path": rel_dest,
            "sha256_before": digest,
            "classification": classification,
            "reason": reason,
        }
    )
    print(f"MOVE {rel_src} -> {rel_dest}")


# --- destinations ---
tools_val = REPO / "tools" / "validation"
tools_lat = REPO / "tools" / "latency"
research_kb = REPO / "research" / "kb_cli"

for d in (tools_val, tools_lat, research_kb, REPO / "tools", REPO / "research"):
    d.mkdir(parents=True, exist_ok=True)

# package markers
for init in (
    REPO / "tools" / "__init__.py",
    tools_val / "__init__.py",
    tools_lat / "__init__.py",
    REPO / "research" / "__init__.py",
    research_kb / "__init__.py",
):
    if not init.exists():
        init.write_text('"""Relocated non-product tooling (MINIMAL-CORE-02)."""\n', encoding="utf-8")

SRC = REPO / "src" / "rimplayer"

SMOKES = [
    "cloud_smoke.py",
    "hybrid_smoke.py",
    "combat_smoke.py",
    "planner_smoke.py",
    "random_smoke.py",
    "regression_smoke.py",
]
for name in SMOKES:
    move_file(
        SRC / name,
        tools_val / name,
        "ACTIVE_VALIDATION",
        "CLI smoke suite only; not on production loop path",
    )

move_file(
    SRC / "dashboard" / "perf_fixture.py",
    tools_val / "perf_fixture.py",
    "ACTIVE_VALIDATION",
    "dashboard perf fixture; no production importers",
)

move_file(
    SRC / "planner" / "eval.py",
    tools_val / "planner_eval.py",
    "ACTIVE_VALIDATION",
    "planner-eval / latency scenarios only",
)

# latency except depth_models (production needle imports depth_models)
LATENCY_MOVE = [
    "commander_cases.py",
    "openrouter_report.py",
    "openrouter_runner.py",
    "openrouter_stats.py",
    "report.py",
    "runner.py",
    "scenarios.py",
    "stats.py",
]
for name in LATENCY_MOVE:
    move_file(
        SRC / "latency" / name,
        tools_lat / name,
        "ACTIVE_VALIDATION",
        "offline latency CLI tooling; depth_models stays (needle import)",
    )

move_file(
    SRC / "knowledge" / "cli.py",
    research_kb / "knowledge_cli.py",
    "NOT_PRODUCT_RUNTIME_RESIDENT",
    "kb research CLI; not production-resident",
)
move_file(
    SRC / "knowledge" / "rag" / "cli.py",
    research_kb / "rag_cli.py",
    "NOT_PRODUCT_RUNTIME_RESIDENT",
    "rag research CLI; not production-resident",
)
move_file(
    SRC / "knowledge" / "rag" / "eval.py",
    research_kb / "rag_eval.py",
    "NOT_PRODUCT_RUNTIME_RESIDENT",
    "rag eval corpus tooling",
)

# Rewrite imports inside moved tools/latency and tools/validation
replacements = [
    (r"from rimplayer\.latency\.", "from tools.latency."),
    (r"import rimplayer\.latency\.", "import tools.latency."),
    (r"from rimplayer\.planner\.eval import", "from tools.validation.planner_eval import"),
    (r"import rimplayer\.planner\.eval", "import tools.validation.planner_eval"),
    (r"from rimplayer\.knowledge\.rag\.eval import", "from research.kb_cli.rag_eval import"),
    (r"from rimplayer\.cloud_smoke import", "from tools.validation.cloud_smoke import"),
    (r"from rimplayer\.hybrid_smoke import", "from tools.validation.hybrid_smoke import"),
    (r"from rimplayer\.combat_smoke import", "from tools.validation.combat_smoke import"),
    (r"from rimplayer\.planner_smoke import", "from tools.validation.planner_smoke import"),
    (r"from rimplayer\.random_smoke import", "from tools.validation.random_smoke import"),
    (r"from rimplayer\.regression_smoke import", "from tools.validation.regression_smoke import"),
    (r"monkeypatch\.setattr\(\"rimplayer\.cloud_smoke\.", 'monkeypatch.setattr("tools.validation.cloud_smoke.'),
    (r"monkeypatch\.setattr\(\"rimplayer\.hybrid_smoke\.", 'monkeypatch.setattr("tools.validation.hybrid_smoke.'),
    (r"monkeypatch\.setattr\(\"rimplayer\.combat_smoke\.", 'monkeypatch.setattr("tools.validation.combat_smoke.'),
    (r"monkeypatch\.setattr\(\"rimplayer\.planner_smoke\.", 'monkeypatch.setattr("tools.validation.planner_smoke.'),
    (r"monkeypatch\.setattr\(\"rimplayer\.random_smoke\.", 'monkeypatch.setattr("tools.validation.random_smoke.'),
    (r"monkeypatch\.setattr\(\"rimplayer\.regression_smoke\.", 'monkeypatch.setattr("tools.validation.regression_smoke.'),
]


def rewrite_text(text: str) -> str:
    out = text
    for pat, repl in replacements:
        out = re.sub(pat, repl, out)
    # knowledge cli internal: still uses rimplayer.knowledge.* — OK
    # rag_cli may import eval
    out = out.replace(
        "from rimplayer.knowledge.rag.eval import",
        "from research.kb_cli.rag_eval import",
    )
    return out


for folder in (tools_val, tools_lat, research_kb):
    for path in folder.rglob("*.py"):
        if path.name == "__init__.py":
            continue
        original = path.read_text(encoding="utf-8")
        updated = rewrite_text(original)
        # self-package relative for latency
        if folder == tools_lat:
            updated = updated.replace("from tools.latency.", "from tools.latency.")
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            print(f"REWRITE {path.relative_to(REPO).as_posix()}")

# Keep minimal latency package for depth_models
lat_init = SRC / "latency" / "__init__.py"
lat_init.write_text(
    '"""Production-safe latency helpers. Offline runners live in tools.latency."""\n',
    encoding="utf-8",
)

(ART / "MOVE_MANIFEST.json").write_text(
    json.dumps(
        {
            "stamp": STAMP,
            "moved_count": len(manifest),
            "moves": manifest,
            "kept_in_package": [
                {
                    "path": "src/rimplayer/latency/depth_models.py",
                    "reason": "imported by rimplayer.planner.needle (production)",
                }
            ],
            "deferred_medium": [
                "src/rimplayer/qualification/**",
                "src/rimplayer/diagnostic/**",
                "src/rimplayer/benchmark.py",
                "src/rimplayer/benchmark_runner.py",
                "src/rimplayer/write_probe.py",
                "src/rimplayer/dashboard/check.py",
                "src/rimplayer/intelligence/qualify_runtime.py",
                "shadow RAG loop wiring",
            ],
        },
        indent=2,
    ),
    encoding="utf-8",
)
print(f"MANIFEST {len(manifest)} moves -> {ART / 'MOVE_MANIFEST.json'}")
