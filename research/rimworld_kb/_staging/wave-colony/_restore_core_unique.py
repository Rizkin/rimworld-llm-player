#!/usr/bin/env python3
"""Restore wave-core unique mechanics wiped by colony overwrite; keep colony unique topics."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(r"D:/Rim_worldplayer/research/rimworld_kb")
spec = importlib.util.spec_from_file_location(
    "core", ROOT / "_staging" / "wave-core" / "generate_wave_core.py"
)
core = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(core)

data = core.fix_mechanics_split()
# also need strat power from entities/strategy builders
bak_power = ROOT / "_staging" / "wave-core" / "backup_before_colony_merge" / "power.jsonl"


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(l)
        for l in path.read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]


def dump(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")


def merge_unique_by_name(dest: Path, incoming: list[dict]) -> list[str]:
    cur = load(dest)
    names = {r.get("name") for r in cur}
    ids = {r["id"] for r in cur}
    added: list[str] = []
    for r in incoming:
        if r.get("name") in names:
            continue
        rid = r["id"]
        if rid in ids:
            prefix = "-".join(rid.split("-")[:-1]) + "-"
            n = 1
            while True:
                cand = f"{prefix}{n:04d}"
                if cand not in ids:
                    r = dict(r)
                    r["id"] = cand
                    rid = cand
                    break
                n += 1
        cur.append(r)
        names.add(r.get("name"))
        ids.add(rid)
        added.append(rid)
    dump(dest, cur)
    return added


# Deduplicate food crop roles: keep longer description
food_path = ROOT / "mechanics" / "food_mechanics.jsonl"
food = load(food_path)
crop = [r for r in food if r.get("name") == "Crop roles rice corn potato"]
if len(crop) > 1:
    best = max(crop, key=lambda r: len(r.get("description") or ""))
    food = [r for r in food if r.get("name") != "Crop roles rice corn potato"] + [best]
    dump(food_path, food)
    print("food: deduped crop roles ->", best["id"])

pairs = [
    (ROOT / "mechanics" / "mood_mechanics.jsonl", data["mood_mechanics.jsonl"]),
    (ROOT / "mechanics" / "work_mechanics.jsonl", data["work_mechanics.jsonl"]),
    (ROOT / "mechanics" / "power_mechanics.jsonl", data["power_mechanics.jsonl"]),
    (ROOT / "mechanics" / "raid_mechanics.jsonl", data["raid_mechanics.jsonl"]),
    (ROOT / "mechanics" / "wealth_mechanics.jsonl", data["wealth_mechanics.jsonl"]),
    (ROOT / "mechanics" / "temperature_mechanics.jsonl", data["temperature_mechanics.jsonl"]),
    (ROOT / "mechanics" / "food_mechanics.jsonl", data["food_mechanics.jsonl"]),
    (ROOT / "mechanics" / "research_mechanics.jsonl", data["research_mechanics.jsonl"]),
]

for dest, incoming in pairs:
    added = merge_unique_by_name(dest, incoming)
    print(f"{dest.name}: +{len(added)} {added}")

# strategy power backup
if bak_power.exists():
    added = merge_unique_by_name(ROOT / "strategy" / "power.jsonl", load(bak_power))
    print(f"strategy/power.jsonl: +{len(added)} {added}")

# Drop near-duplicate research RES vs RESEARCH when same topic
res_path = ROOT / "mechanics" / "research_mechanics.jsonl"
res = load(res_path)
# Prefer MECH-RESEARCH-* over MECH-RES-* when descriptions overlap heavily
drop_ids = set()
research_rows = [r for r in res if r["id"].startswith("MECH-RESEARCH-")]
for r in res:
    if not r["id"].startswith("MECH-RES-"):
        continue
    for rr in research_rows:
        a = (r.get("description") or "")[:80]
        b = (rr.get("description") or "")[:80]
        # crude overlap: shared keywords
        if "0.00825" in (r.get("description") or "") and "0.00825" in (
            rr.get("description") or ""
        ):
            drop_ids.add(r["id"])
        if "1.5×" in (r.get("description") or "") or "1.5x" in (
            r.get("description") or ""
        ):
            if "1.5" in (rr.get("description") or "") and "Medieval" in (
                rr.get("description") or ""
            ):
                drop_ids.add(r["id"])
if drop_ids:
    res = [r for r in res if r["id"] not in drop_ids]
    dump(res_path, res)
    print("research: dropped overlapping", sorted(drop_ids))
