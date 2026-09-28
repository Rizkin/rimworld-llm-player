"""Read-only XML scan of the Gate B base save: PlaySettings.useWorkPriorities, stored per-pawn
work priorities (Pawn_WorkSettings.priorities DefMap vals, ordered like DefDatabase<WorkTypeDef>),
and drafted flags. Scribe omits values equal to their default, so absent useWorkPriorities == false."""

from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path

PAWN_IDS = {"670", "25414"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    root = ET.parse(a.save).getroot()
    play = root.find(".//game/playSettings")
    play_settings = {c.tag: c.text for c in play} if play is not None else None

    pawns = {}
    for thing in root.iter("thing"):
        tid = thing.findtext("id") or ""
        num = "".join(ch for ch in tid if ch.isdigit())
        if num not in PAWN_IDS or thing.get("Class") != "Pawn":
            continue
        vals = [li.text for li in thing.findall("./workSettings/priorities/vals/li")]
        pawns[num] = {
            "id_string": tid,
            "stored_priority_vals": vals,
            "distinct_stored_values": sorted(set(vals)),
            "count_positive": sum(1 for v in vals if v and int(v) > 0),
            "drafted": thing.findtext("./drafter/drafted"),
        }

    out = {
        "schema": "RIMPLAYER_SILENT_SUCCESS_SAVE_SETTINGS_SCAN_V1",
        "save": a.save,
        "play_settings": play_settings,
        "use_work_priorities_element_present": bool(play is not None and play.find("useWorkPriorities") is not None),
        "use_work_priorities_value": None if play is None else play.findtext("useWorkPriorities"),
        "pawns": pawns,
    }
    Path(a.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
