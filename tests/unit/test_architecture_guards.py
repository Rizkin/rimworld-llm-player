"""Architecture import guards for single-writer invariant."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer"

# Modules that may import the mutation transport / ActionExecutor write path.
ALLOWED_TRANSPORT_IMPORTERS = frozenset(
    {
        "executor.py",
        "transport.py",
        "cli.py",
        "loop.py",
        "lifecycle.py",
        "write_probe.py",
        "demo_start.py",
        "combat_smoke.py",
        "planner_smoke.py",
        "cloud_smoke.py",
        "hybrid_smoke.py",
        "regression_smoke.py",
        "random_smoke.py",
        "hierarchy_smoke.py",
        "attach.py",
        "watchdog.py",
        "saves.py",
        "observer.py",
    }
)

BANNED_PACKAGES = (
    ROOT / "grand_strategy",
    ROOT / "blocking_dialog",
    ROOT / "dashboard",
    ROOT / "planner",
    ROOT / "strategy",
    ROOT / "alerts",
    ROOT / "playbooks",
    ROOT / "reflexes.py",
    ROOT / "combat.py",
    ROOT / "medical.py",
    ROOT / "production.py",
    ROOT / "map_analyst.py",
    ROOT / "brain.py",
)


def _imports_transport(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "rimplayer.transport" or alias.name.startswith("rimplayer.transport."):
                    return True
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "rimplayer.transport" or node.module.startswith("rimplayer.transport."):
                return True
            if node.module == "rimplayer" and any(alias.name == "transport" for alias in node.names):
                return True
    return False


def test_only_action_executor_owns_mutation_transport() -> None:
    offenders: list[str] = []
    for package in BANNED_PACKAGES:
        paths = [package] if package.is_file() else sorted(package.rglob("*.py"))
        for path in paths:
            if not path.is_file():
                continue
            if path.name in ALLOWED_TRANSPORT_IMPORTERS:
                continue
            if path.name.startswith("test_"):
                continue
            if _imports_transport(path):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"non-executor modules imported transport: {offenders}"


def test_executor_module_exists_as_writer() -> None:
    assert (ROOT / "executor.py").is_file()
    text = (ROOT / "executor.py").read_text(encoding="utf-8")
    assert "class ActionExecutor" in text
    assert "transport.request" in text or "self.transport.request" in text
