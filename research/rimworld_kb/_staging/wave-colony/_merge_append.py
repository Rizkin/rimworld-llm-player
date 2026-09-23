#!/usr/bin/env python3
"""Append wave-colony records without wiping other agents' overlapping lines."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(r"D:/Rim_worldplayer/research/rimworld_kb")
GEN_PATH = ROOT / "_staging" / "wave-colony" / "_gen_wave_colony.py"

spec = importlib.util.spec_from_file_location("gen", GEN_PATH)
gen = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(gen)


def existing_ids(path: Path) -> set[str]:
    ids: set[str] = set()
    if not path.exists():
        return ids
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            ids.add(json.loads(line)["id"])
    return ids


def remap(records: list[dict], path: Path) -> list[dict]:
    have = existing_ids(path)
    out: list[dict] = []
    reserved = set(have)
    for r in records:
        rid = r["id"]
        if rid not in reserved:
            out.append(r)
            reserved.add(rid)
            continue
        prefix = "-".join(rid.split("-")[:-1]) + "-"
        n = 1
        while True:
            cand = f"{prefix}{n:04d}"
            if cand not in reserved:
                nr = dict(r)
                nr["id"] = cand
                out.append(nr)
                reserved.add(cand)
                print(f"  remap {rid} -> {cand}")
                break
            n += 1
    return out


def append_unique(path: Path, records: list[dict]) -> None:
    have = existing_ids(path)
    added: list[str] = []
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for r in records:
            if r["id"] in have:
                continue
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
            added.append(r["id"])
            have.add(r["id"])
    print(f"{path.relative_to(ROOT)}: +{len(added)}")
    if added:
        print("   ", ", ".join(added[:12]), ("..." if len(added) > 12 else ""))


pairs = [
    (ROOT / "mechanics" / "mood_mechanics.jsonl", gen.MOOD),
    (ROOT / "mechanics" / "power_mechanics.jsonl", gen.POWER),
    (ROOT / "mechanics" / "raid_mechanics.jsonl", gen.RAID),
    (ROOT / "mechanics" / "research_mechanics.jsonl", gen.RESEARCH),
    (ROOT / "mechanics" / "temperature_mechanics.jsonl", gen.TEMPERATURE),
    (ROOT / "mechanics" / "work_mechanics.jsonl", gen.WORK),
    (ROOT / "mechanics" / "food_mechanics.jsonl", gen.FOOD),
    (ROOT / "strategy" / "power.jsonl", gen.STRAT_POWER),
    (ROOT / "mechanics" / "health_mechanics.jsonl", gen.HEALTH),
    (ROOT / "mechanics" / "combat_mechanics.jsonl", gen.COMBAT),
    (ROOT / "mechanics" / "wealth_mechanics.jsonl", gen.WEALTH),
    (ROOT / "strategy" / "combat.jsonl", gen.STRAT_COMBAT),
    (ROOT / "strategy" / "defense.jsonl", gen.STRAT_DEFENSE),
    (ROOT / "strategy" / "research.jsonl", gen.STRAT_RESEARCH),
    (ROOT / "strategy" / "wealth_control.jsonl", gen.STRAT_WEALTH),
    (ROOT / "strategy" / "health.jsonl", gen.STRAT_HEALTH),
    (ROOT / "strategy" / "mood.jsonl", gen.STRAT_MOOD),
]

for path, recs in pairs:
    remapped = remap(recs, path)
    append_unique(path, remapped)

# Ensure pawns fully present
pawn_pairs = [
    (ROOT / "pawns" / "pawn_selection.jsonl", gen.PAWN_SELECTION),
    (ROOT / "pawns" / "skills.jsonl", gen.SKILLS),
    (ROOT / "pawns" / "traits.jsonl", gen.TRAITS),
    (ROOT / "pawns" / "work_types.jsonl", gen.WORK_TYPES),
    (ROOT / "pawns" / "incapabilities.jsonl", gen.INCAP),
    (ROOT / "pawns" / "passions.jsonl", gen.PASSIONS),
    (ROOT / "pawns" / "roles.jsonl", gen.ROLES),
    (ROOT / "pawns" / "recruitment.jsonl", gen.RECRUITMENT),
    (ROOT / "pawns" / "combat_roles.jsonl", gen.COMBAT_ROLES),
    (ROOT / "pawns" / "medical_roles.jsonl", gen.MEDICAL_ROLES),
    (ROOT / "pawns" / "specialist_roles.jsonl", gen.SPECIALIST),
]
for path, recs in pawn_pairs:
    append_unique(path, remap(recs, path))

spath = ROOT / "_staging" / "wave-colony" / "sources.jsonl"
have_urls: set[str] = set()
if spath.exists():
    for line in spath.read_text(encoding="utf-8").splitlines():
        if line.strip():
            have_urls.add(json.loads(line)["url"])
added = 0
with spath.open("a", encoding="utf-8", newline="\n") as f:
    for s in gen.SOURCES:
        if s["url"] in have_urls:
            continue
        f.write(json.dumps(s, ensure_ascii=False, separators=(",", ":")) + "\n")
        added += 1
print(f"sources: +{added}")
