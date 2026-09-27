"""Surgery on cli.py: drop smoke, planner-eval, latency, kb, rag."""
from __future__ import annotations

import re
from pathlib import Path

CLI = Path("src/rimplayer/cli.py")
text = CLI.read_text(encoding="utf-8")

# --- parser: remove smoke block ---
text = re.sub(
    r"\n    smoke = sub\.add_parser\(\"smoke\"\).*?(?=\n    peval = sub\.add_parser)",
    "\n",
    text,
    count=1,
    flags=re.S,
)

# --- parser: remove planner-eval ---
text = re.sub(
    r"\n    peval = sub\.add_parser\(\"planner-eval\"\).*?(?=\n    run = sub\.add_parser)",
    "\n",
    text,
    count=1,
    flags=re.S,
)

# --- parser: remove latency ---
text = re.sub(
    r"\n    latency = sub\.add_parser\(\"latency\".*?(?=\n    caps = sub\.add_parser)",
    "\n",
    text,
    count=1,
    flags=re.S,
)

# --- parser: remove kb + rag ---
text = re.sub(
    r"\n    kb = sub\.add_parser\(\"kb\".*?(?=\n    return parser)",
    "\n",
    text,
    count=1,
    flags=re.S,
)

# --- remove cmd_planner_eval ---
text = re.sub(
    r"\nasync def cmd_planner_eval\(.*?(?=\nasync def cmd_benchmark)",
    "\n",
    text,
    count=1,
    flags=re.S,
)

# --- remove smoke handlers from cmd_smoke_observer through end of cmd_smoke (before cmd_latency) ---
# First find cmd_smoke_observer - but leave cmd_benchmark and other stuff before observer
# Actually order is: cmd_planner_eval (gone), cmd_benchmark, ... then smoke observers...
# Remove from cmd_smoke_observer through cmd_latency inclusive (keep cmd_capabilities)

text = re.sub(
    r"\nasync def cmd_smoke_observer\(.*?(?=\ndef cmd_capabilities)",
    "\n",
    text,
    count=1,
    flags=re.S,
)

# --- main(): remove smoke / planner-eval / latency / kb / rag branches ---
text = re.sub(
    r"\n    if ns\.command == \"smoke\":\n(?:.*?\n)*?        \)\n",
    "\n",
    text,
    count=1,
)
text = re.sub(
    r"\n    if ns\.command == \"planner-eval\":\n        return asyncio\.run\(cmd_planner_eval\(settings, ns\.target\)\)\n",
    "\n",
    text,
    count=1,
)
text = re.sub(
    r"\n    if ns\.command == \"latency\":\n        return cmd_latency\(settings, ns\)\n",
    "\n",
    text,
    count=1,
)
text = re.sub(
    r"\n    if ns\.command == \"kb\":\n        from rimplayer\.knowledge\.cli import cmd_kb\n\n        return cmd_kb\(ns, settings\)\n"
    r"    if ns\.command == \"rag\":\n        from rimplayer\.knowledge\.rag\.cli import cmd_rag\n\n        return cmd_rag\(ns, settings\)\n",
    "\n",
    text,
    count=1,
)

CLI.write_text(text, encoding="utf-8")
print("cli.py surgically updated")

# sanity: no stale imports
for bad in (
    "rimplayer.combat_smoke",
    "rimplayer.planner_smoke",
    "rimplayer.cloud_smoke",
    "rimplayer.hybrid_smoke",
    "rimplayer.regression_smoke",
    "rimplayer.random_smoke",
    "rimplayer.planner.eval",
    "rimplayer.latency.runner",
    "rimplayer.latency.openrouter",
    "rimplayer.knowledge.cli",
    "rimplayer.knowledge.rag.cli",
    'command == "smoke"',
    'command == "latency"',
    'command == "kb"',
    'command == "rag"',
    'command == "planner-eval"',
    "cmd_latency",
    "cmd_planner_eval",
    "cmd_smoke",
):
    if bad in text:
        print("WARN still present:", bad)
print("done")
