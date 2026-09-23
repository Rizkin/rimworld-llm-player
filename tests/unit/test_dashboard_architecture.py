from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "dashboard"
_FORBIDDEN = (
    "rimplayer.executor",
    "rimplayer.authorization",
    "rimplayer.transport",
    "ActionExecutor",
    "httpx",
)


def test_dashboard_package_cannot_mutate_rimapi() -> None:
    offenders: list[str] = []
    for path in _ROOT.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in _FORBIDDEN:
            if token in text:
                offenders.append(f"{path.name}: {token}")
    assert offenders == []
