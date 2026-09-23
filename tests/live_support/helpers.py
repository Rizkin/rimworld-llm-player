from __future__ import annotations

import json
from pathlib import Path


def live_write_allowed(savedata: Path) -> bool:
    marker = savedata / "rimplayer_session.txt"
    if not marker.exists():
        return False
    return "BOT_DISPOSABLE_TEST" in marker.read_text(encoding="utf-8")


def dump_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
