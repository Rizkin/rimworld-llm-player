from __future__ import annotations

import ast
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from rimplayer.config import Settings
from rimplayer.ledger import Ledger
from rimplayer.loop import GameLoop

ROOT = Path(__file__).resolve().parents[2]
LOOP = ROOT / "src" / "rimplayer" / "loop.py"
FLAG_ENV = ("COMMITMENTS_ENABLED", "MONITORING_ENABLED")
GUARDS = {"CommitmentRuntime": "commitments_enabled", "MonitoringRuntime": "monitoring_enabled"}


def test_settings_default_phase2_flags_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FLAG_ENV:
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.commitments_enabled is False
    assert settings.monitoring_enabled is False


@pytest.mark.parametrize("name", [".env.example", ".env.p50", ".env"])
def test_committed_env_files_do_not_enable_phase2(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} absent")
    text = path.read_text(encoding="utf-8", errors="replace")
    for flag in FLAG_ENV:
        enabled = re.search(rf"^\s*{flag}\s*=\s*(1|true|yes|on)\s*$", text, flags=re.IGNORECASE | re.MULTILINE)
        assert enabled is None, f"{name} enables {flag}"


def _guarded_constructions() -> dict[str, list[bool]]:
    tree = ast.parse(LOOP.read_text(encoding="utf-8"))
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    found: dict[str, list[bool]] = {name: [] for name in GUARDS}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in GUARDS):
            continue
        flag = GUARDS[node.func.id]
        guarded = False
        cursor: ast.AST | None = node
        while cursor is not None:
            parent = parents.get(cursor)
            if isinstance(parent, ast.If) and cursor in parent.body:
                test = ast.unparse(parent.test)
                if test == f"settings.{flag}":
                    guarded = True
                    break
            cursor = parent
        found[node.func.id].append(guarded)
    return found


def test_loop_constructs_phase2_runtimes_only_behind_flags() -> None:
    found = _guarded_constructions()
    for name, guards in found.items():
        assert guards, f"{name} not constructed in loop"
        assert all(guards), f"{name} constructed outside its flag guard"


def test_loop_starts_with_phase2_runtimes_absent(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "flags.sqlite3", settings=Settings())
    loop = GameLoop(
        observer=MagicMock(),
        executor=MagicMock(),
        lifecycle=MagicMock(),
        saves=MagicMock(),
        ledger=ledger,
        watchdog=MagicMock(),
        analyst=MagicMock(),
        settings=Settings(),
    )
    assert loop._commitments is None
    assert loop._monitoring is None


def test_loop_phase2_hooks_are_none_guarded() -> None:
    text = LOOP.read_text(encoding="utf-8")
    for attr in ("_commitments", "_monitoring"):
        uses = [m.start() for m in re.finditer(rf"self\.{attr}\.", text)]
        assert uses, attr
        for index in uses:
            window = text[max(0, index - 400) : index]
            guards = (f"self.{attr} is not None", f"self.{attr} is None", f"self.{attr} = ")
            assert any(guard in window for guard in guards), (
                f"unguarded self.{attr} use near offset {index}"
            )
