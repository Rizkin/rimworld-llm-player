"""Guard: production/tests must not import or load archive/pre_pod code."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
SIBLING_WORKTREE_MARKERS = (
    r"D:\Rim_worldplayer-p50-01",
    r"D:\Rim_worldplayer-p50-02",
    r"D:\Rim_worldplayer-p50-03",
    r"D:\Rim_worldplayer-p50-04",
    "Rim_worldplayer-p50-01",
    "Rim_worldplayer-p50-02",
    "Rim_worldplayer-p50-03",
    "Rim_worldplayer-p50-04",
)


def _iter_py_files(*roots: Path) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            if "archive" in path.parts:
                continue
            files.append(path)
    return files


def test_no_pre_pod_imports_in_src_or_tests() -> None:
    offenders: list[str] = []
    for path in _iter_py_files(SRC, TESTS):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name
                    if "pre_pod" in name or name.startswith("archive."):
                        offenders.append(f"{path.relative_to(ROOT)}: import {name}")
            if isinstance(node, ast.ImportFrom) and node.module:
                if "pre_pod" in node.module or node.module.startswith("archive."):
                    offenders.append(f"{path.relative_to(ROOT)}: from {node.module}")
    assert offenders == [], "\n".join(offenders)


def test_no_filesystem_load_of_archive_pre_pod() -> None:
    """Reject Path/open literals that point at archive/pre_pod (except this guard)."""
    offenders: list[str] = []
    for path in _iter_py_files(SRC, TESTS):
        if path.name == "test_no_pre_pod_imports.py":
            continue
        text = path.read_text(encoding="utf-8").replace("\\", "/")
        if "archive/pre_pod" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], "\n".join(offenders)


def test_no_sibling_p50_worktree_path_deps() -> None:
    offenders: list[str] = []
    files = _iter_py_files(SRC, TESTS)
    for extra in (ROOT / "pyproject.toml", ROOT / ".env.example"):
        if extra.is_file():
            files.append(extra)
    for path in files:
        if path.name == "test_no_pre_pod_imports.py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for marker in SIBLING_WORKTREE_MARKERS:
            if marker in text:
                offenders.append(f"{path.relative_to(ROOT)}: {marker}")
    assert offenders == [], "\n".join(offenders)


def test_archived_high_modules_absent_from_package() -> None:
    """HIGH Phase-2 modules must not remain under src/rimplayer."""
    missing_ok = [
        SRC / "rimplayer" / "intelligence" / "rag_queries.py",
        SRC / "rimplayer" / "knowledge" / "rag" / "phase4_runner.py",
        SRC / "rimplayer" / "latency" / "depth.py",
        SRC / "rimplayer" / "latency" / "depth_worker.py",
        SRC / "rimplayer" / "latency" / "depth_cases.py",
        SRC / "rimplayer" / "latency" / "depth_compare.py",
        SRC / "rimplayer" / "latency" / "depth_report.py",
        SRC / "rimplayer" / "latency" / "optimization.py",
        SRC / "rimplayer" / "planner" / "memory.py",
    ]
    still_present = [str(p.relative_to(ROOT)) for p in missing_ok if p.is_file()]
    assert still_present == [], still_present
    assert (SRC / "rimplayer" / "latency" / "depth_models.py").is_file()
    graph_src = (SRC / "rimplayer" / "planner" / "graph.py").read_text(encoding="utf-8")
    assert "async def plan(" in graph_src
    assert "def compile_graph" not in graph_src


@pytest.mark.parametrize(
    "mod",
    [
        "rimplayer.intelligence.rag_queries",
        "rimplayer.knowledge.rag.phase4_runner",
        "rimplayer.latency.depth",
        "rimplayer.latency.optimization",
        "rimplayer.planner.memory",
    ],
)
def test_archived_modules_not_importable(mod: str) -> None:
    with pytest.raises(ModuleNotFoundError):
        __import__(mod)
