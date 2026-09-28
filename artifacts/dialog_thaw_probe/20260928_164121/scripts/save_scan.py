"""Read-only scan of isolated saves: game tick, world seed, quest markers. Never writes saves."""

from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SAVES = REPO / "runtime" / "rimworld_data" / "Saves"


def scan(path: Path) -> dict[str, object]:
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8", "replace")
    tick = re.search(r"<ticksGame>(\d+)</ticksGame>", text)
    seed = re.search(r"<seedString>([^<]*)</seedString>", text)
    return {
        "name": path.name,
        "bytes": path.stat().st_size,
        "ticks_game": int(tick.group(1)) if tick else None,
        "seed": seed.group(1) if seed else None,
        "mentions_fischer": "Fischer" in text,
        "mentions_refugee_pod_crash": "RefugeePodCrash" in text,
        "mentions_node_tree_with_faction_info": "NodeTreeWithFactionInfo" in text,
    }


if __name__ == "__main__":
    names = sys.argv[1:]
    paths = [SAVES / n for n in names] if names else sorted(SAVES.glob("*.rws"), key=lambda p: p.stat().st_mtime)[-9:]
    for p in paths:
        print(json.dumps(scan(p)))
