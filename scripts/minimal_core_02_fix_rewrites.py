"""Rewrite test imports after MINIMAL-CORE-02B relocation."""
from __future__ import annotations

import re
from pathlib import Path

REPLACEMENTS = [
    ("from rimplayer.cloud_smoke import", "from tools.validation.cloud_smoke import"),
    ("from rimplayer.hybrid_smoke import", "from tools.validation.hybrid_smoke import"),
    ("from rimplayer.combat_smoke import", "from tools.validation.combat_smoke import"),
    ("from rimplayer.planner_smoke import", "from tools.validation.planner_smoke import"),
    ("from rimplayer.random_smoke import", "from tools.validation.random_smoke import"),
    ("from rimplayer.regression_smoke import", "from tools.validation.regression_smoke import"),
    ("from rimplayer.planner.eval import", "from tools.validation.planner_eval import"),
    ("from rimplayer.dashboard.perf_fixture import", "from tools.validation.perf_fixture import"),
    ("from rimplayer.latency.report import", "from tools.latency.report import"),
    ("from rimplayer.latency.scenarios import", "from tools.latency.scenarios import"),
    ("from rimplayer.latency.stats import", "from tools.latency.stats import"),
    ("from rimplayer.latency.commander_cases import", "from tools.latency.commander_cases import"),
    ("from rimplayer.latency.openrouter_stats import", "from tools.latency.openrouter_stats import"),
    ("from rimplayer.latency.openrouter_runner import", "from tools.latency.openrouter_runner import"),
    ("from rimplayer.latency.openrouter_report import", "from tools.latency.openrouter_report import"),
    ("import rimplayer.knowledge.cli as kb_cli", "import research.kb_cli.knowledge_cli as kb_cli"),
    ("from rimplayer.knowledge.cli import", "from research.kb_cli.knowledge_cli import"),
    ("from rimplayer.knowledge.rag.eval import", "from research.kb_cli.rag_eval import"),
    ('monkeypatch.setattr("rimplayer.cloud_smoke.', 'monkeypatch.setattr("tools.validation.cloud_smoke.'),
    ('monkeypatch.setattr("rimplayer.hybrid_smoke.', 'monkeypatch.setattr("tools.validation.hybrid_smoke.'),
    ('monkeypatch.setattr("rimplayer.combat_smoke.', 'monkeypatch.setattr("tools.validation.combat_smoke.'),
    ('monkeypatch.setattr("rimplayer.planner_smoke.', 'monkeypatch.setattr("tools.validation.planner_smoke.'),
    ('monkeypatch.setattr("rimplayer.random_smoke.', 'monkeypatch.setattr("tools.validation.random_smoke.'),
    ('monkeypatch.setattr("rimplayer.regression_smoke.', 'monkeypatch.setattr("tools.validation.regression_smoke.'),
]

for path in Path("tests").rglob("*.py"):
    original = path.read_text(encoding="utf-8")
    updated = original
    for old, new in REPLACEMENTS:
        updated = updated.replace(old, new)
    if updated != original:
        path.write_text(updated, encoding="utf-8")
        print("updated", path.as_posix())

# Fix test_cli.py product surface expectations
cli_test = Path("tests/unit/test_cli.py")
text = cli_test.read_text(encoding="utf-8")
# Remove smoke and planner-eval lines from test_cli_surface
text2 = re.sub(
    r'    parser\.parse_args\(\["smoke".*?\]\)\n',
    "",
    text,
)
text2 = re.sub(
    r'    parser\.parse_args\(\["planner-eval".*?\]\)\n',
    "",
    text2,
)
if text2 != text:
    cli_test.write_text(text2, encoding="utf-8")
    print("updated tests/unit/test_cli.py surface")

# knowledge/rag CLI integration tests that assert product CLI has kb/rag —
# retarget to research standalone parsers where practical.
for rel in (
    "tests/knowledge/test_phase2_integration.py",
    "tests/rag/test_phase3_integration.py",
):
    p = Path(rel)
    if not p.exists():
        continue
    t = p.read_text(encoding="utf-8")
    # Replace product CLI kb/rag parse checks with research CLI if present
    if 'parse_args(["kb"' in t or "parse_args(['kb'" in t:
        print("NOTE needs manual review:", rel, "kb CLI assertions")
    if 'parse_args(["rag"' in t or "parse_args(['rag'" in t:
        print("NOTE needs manual review:", rel, "rag CLI assertions")

print("done")
