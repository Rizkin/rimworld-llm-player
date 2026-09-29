"""Phase 4 offline ablation (plan §17/§35): StrategicDigest and SceneGraph OFF vs ON on frozen cases.

Digest arm: the 225-case frozen ledger corpus. OFF = the recorded Council request; ON = the same request with
the strategic_digest field and the context addendum added. Measures size, critical recall, determinism.

Scene arm: the live RIMAPI probe fixture plus deterministic variants derived from it. OFF = the Council packet
and Needle context built from the same ColonyState; ON = OFF + scene relation lines. Measures which spatial
questions become answerable (and correct), size, build cost and determinism. No model calls.

Usage: python scripts/phase4/ablation.py --corpus <stamp>/corpus --out <stamp>/ablation
"""

from __future__ import annotations

import argparse
import copy
import gzip
import json
import random
import re
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rimplayer.council.analysts import run_guardian_analysts  # noqa: E402
from rimplayer.council.arbiter import arbitrate  # noqa: E402
from rimplayer.council.candidates import collect_report_candidates  # noqa: E402
from rimplayer.council.client import (  # noqa: E402
    COUNCIL_CONTEXT_ADDENDUM,
    COUNCIL_MODEL,
    build_council_packet,
    council_request_body,
)
from rimplayer.council.digest import build_execution_digest  # noqa: E402
from rimplayer.council.snapshot import build_council_snapshot  # noqa: E402
from rimplayer.council.synthesis import build_synthesis_packet  # noqa: E402
from rimplayer.digest import DigestInputs, build_strategic_digest  # noqa: E402
from rimplayer.digest.models import DIGEST_BYTES_PER_TOKEN  # noqa: E402
from rimplayer.digest.recall import critical_facts, digest_recall, packet_recall  # noqa: E402
from rimplayer.grand_strategy.dossier import build_dossier  # noqa: E402
from rimplayer.observer import flatten_colonist_rows, hostiles_from_creatures  # noqa: E402
from rimplayer.planner.router import build_observation  # noqa: E402
from rimplayer.scene import BLOCKED_RELATIONS, BUILT_RELATIONS, build_scene_graph  # noqa: E402
from rimplayer.state import ColonyState  # noqa: E402
from rimplayer.strategy.models import PersonalityPreset  # noqa: E402
from rimplayer.strategy.needle_context import NeedleContextBuilder, request_from_observation  # noqa: E402
from rimplayer.strategy.profiles import preset_profile  # noqa: E402

SCENE_FIXTURE = ROOT / "tests" / "fixtures" / "scene_probe_v1.json"


def dist(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)
    return {
        "n": len(values),
        "min": round(ordered[0], 2),
        "median": round(statistics.median(ordered), 2),
        "p95": round(ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))], 2),
        "max": round(ordered[-1], 2),
    }


# --- digest arm ---------------------------------------------------------------------------------


def digest_arm(corpus: Path) -> dict[str, Any]:
    with gzip.open(corpus / "cases.jsonl.gz", "rt", encoding="utf-8") as fh:
        cases = [json.loads(line) for line in fh if line.strip()]
    addendum = len(COUNCIL_CONTEXT_ADDENDUM.encode("utf-8"))
    off_bytes: list[float] = []
    on_bytes: list[float] = []
    delta_tokens: list[float] = []
    recall = {"facts": 0, "off_hits": 0, "on_hits": 0}
    recall_all = {"facts": 0, "on_hits": 0}
    families: dict[str, dict[str, int]] = {}
    nondeterministic: list[str] = []
    needle_chars: list[float] = []
    for case in cases:
        inputs = DigestInputs.model_validate(case["inputs"])
        hashes = set()
        for seed in range(3):
            mixed = inputs.model_copy(deep=True)
            rng = random.Random(seed)
            for field in ("alerts", "monitoring", "commitments", "history", "actions", "dialogs"):
                rows = list(getattr(mixed, field))
                rng.shuffle(rows)
                setattr(mixed, field, rows)
            hashes.add(build_strategic_digest(mixed).digest_hash())
        digest = build_strategic_digest(inputs)
        hashes.add(digest.digest_hash())
        if len(hashes) != 1:
            nondeterministic.append(case["case_id"])
        needle_chars.append(float(sum(len(line) + 1 for line in digest.needle_lines())))
        facts = critical_facts(inputs)
        d_hit = digest_recall(digest, facts)
        recall_all["facts"] += len(facts)
        recall_all["on_hits"] += sum(d_hit.values())
        packet = case.get("packet")
        if not packet:
            continue
        digest_json = json.dumps(digest.packet_dict(), separators=(",", ":"), ensure_ascii=False)
        extra = len(b',"strategic_digest":') + len(digest_json.encode("utf-8"))
        off = packet["system_bytes"] + packet["user_bytes"]
        on = off + extra + addendum
        off_bytes.append(float(off))
        on_bytes.append(float(on))
        delta_tokens.append((extra + addendum) / DIGEST_BYTES_PER_TOKEN)
        p_hit = packet_recall(packet["user_text"], facts, inputs)
        for fact in facts:
            family = fact.split(":", 1)[0]
            row = families.setdefault(family, {"facts": 0, "off_hits": 0, "on_hits": 0})
            row["facts"] += 1
            row["off_hits"] += int(p_hit[fact])
            row["on_hits"] += int(p_hit[fact] or d_hit[fact])
            recall["facts"] += 1
            recall["off_hits"] += int(p_hit[fact])
            recall["on_hits"] += int(p_hit[fact] or d_hit[fact])
    return {
        "cases": len(cases),
        "council_cases": len(off_bytes),
        "council_request_bytes_off": dist(off_bytes),
        "council_request_bytes_on": dist(on_bytes),
        "added_tokens_est": dist(delta_tokens),
        "added_fraction": dist([(b - a) / a for a, b in zip(off_bytes, on_bytes, strict=True)]),
        "critical_recall_council_cases": {**recall, "by_family": families},
        "critical_recall_all_cases_digest": recall_all,
        "needle_digest_chars": dist(needle_chars),
        "determinism": {"builds_per_case": 4, "nondeterministic": nondeterministic},
    }


# --- scene arm ----------------------------------------------------------------------------------


def probe_state(data: dict[str, Any]) -> ColonyState:
    state = ColonyState(game_tick=int(data["game_state"]["game_tick"]), map_id=0)
    state.pawns = flatten_colonist_rows(data["colonists"])
    state.buildings = list(data["buildings"])
    state.rooms = list(data["rooms"]["rooms"])
    state.zones = list(data["zones"]["zones"])
    state.hostiles = hostiles_from_creatures(data["creatures"])
    state.power = dict(data["power"])
    state.derived.living_colonists = len(state.pawns)
    state.derived.bed_capacity = sum(1 for b in state.buildings if b.get("type") == "Building_Bed")
    return state


def _room(room_id: int, temp: float, *, beds: list[int] | None = None) -> dict[str, Any]:
    return {
        "id": room_id,
        "role_label": "room",
        "temperature": temp,
        "cells_count": 30,
        "touches_map_edge": False,
        "is_doorway": False,
        "open_roof_count": 0,
        "contained_beds_ids": beds or [],
    }


def _truth(
    beds: int = 0, freezer: bool = False, downed: bool | None = None, bench: bool | None = None
) -> dict[str, Any]:
    return {"beds_enclosed": beds, "freezer": freezer, "downed_near_bed": downed, "near_bench": bench}


def variants(base: dict[str, Any]) -> dict[str, tuple[ColonyState, dict[str, Any]]]:
    """Each variant changes one observed field of the live fixture; truth is set by construction."""
    beds = [b for b in base["buildings"] if b.get("type") == "Building_Bed"]
    out: dict[str, tuple[ColonyState, dict[str, Any]]] = {"live_probe": (probe_state(base), _truth())}

    data = copy.deepcopy(base)
    data["colonists"][0]["position"] = {"x": beds[0]["position"]["x"] + 1, "y": 0, "z": beds[0]["position"]["z"]}
    state = probe_state(data)
    state.pawns[0]["medical_info"] = {"is_downed": True}
    out["downed_near_bed"] = (state, _truth(downed=True))

    data = copy.deepcopy(base)
    data["colonists"][0]["position"] = {"x": 1, "y": 0, "z": 1}
    state = probe_state(data)
    state.pawns[0]["medical_info"] = {"is_downed": True}
    out["downed_far_from_bed"] = (state, _truth(downed=False))

    data = copy.deepcopy(base)
    data["rooms"]["rooms"].append(_room(99, -8.0))
    out["freezer_present"] = (probe_state(data), _truth(freezer=True))

    data = copy.deepcopy(base)
    bed_ids = [int(b["id"]) for b in beds]
    for room in data["rooms"]["rooms"]:
        room["contained_beds_ids"] = [i for i in room.get("contained_beds_ids") or [] if i not in bed_ids]
    data["rooms"]["rooms"].append(_room(98, 18.0, beds=bed_ids))
    out["enclosed_bedroom"] = (probe_state(data), _truth(beds=len(bed_ids)))

    data = copy.deepcopy(base)
    pos = data["colonists"][1]["position"]
    data["buildings"].append({"id": 9002, "def": "ElectricStove", "type": "Building_WorkTable", "position": pos})
    data["buildings"].append({"id": 9001, "def": "WoodFiredGenerator", "type": "Building", "position": pos})
    out["bench_and_power"] = (probe_state(data), _truth(bench=True))

    data = copy.deepcopy(base)
    data["creatures"]["enemies_count"] = 3
    state = probe_state(data)
    state.derived.hostile_count = 3
    state.derived.fire_emergency = True
    out["raid_and_fire"] = (state, _truth())
    return out


def council_text(state: ColonyState) -> str:
    dossier = build_dossier(
        run_id="p4-ablation",
        timeline_id="p4-ablation",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )
    snap = build_council_snapshot(
        state=state,
        run_id="p4-ablation",
        cycle_id="c0",
        timeline_id="p4-ablation",
        personality_version_value="moderate",
        dossier=dossier,
    )
    reports = run_guardian_analysts(snap)
    arbiter = arbitrate(reports)
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    digest = build_execution_digest(previous=None)
    synthesis = build_synthesis_packet(
        snapshot=snap,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id="p4-ablation",
        cycle_id="c0",
    )
    packet = build_council_packet(
        snapshot=snap,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        pruned_candidates=pruned,
        synthesis=synthesis,
    )
    body = council_request_body(model=COUNCIL_MODEL, packet=packet)
    return str(body["messages"][1]["content"])


def needle_text(state: ColonyState) -> str:
    obs = build_observation(state, [], [])
    return NeedleContextBuilder().build(request_from_observation(obs)).text


Question = tuple[str, str, Callable[[str], Any]]


def _beds_enclosed(text: str) -> Any:
    m = re.search(r"SCENE beds \d+: (\d+) in enclosed roofed rooms", text)
    return None if m is None else int(m.group(1))


def _freezer(text: str) -> Any:
    if "SCENE freezer present" in text:
        return True
    if "SCENE no freezer" in text:
        return False
    return None


def _downed_near_bed(text: str) -> Any:
    if "SCENE downed colonist NEAR bed" in text:
        return True
    if "SCENE downed colonist, no bed within" in text:
        return False
    return None


def _near_bench(text: str) -> Any:
    m = re.search(r"SCENE production benches \d+; colonists near one (\d+)", text)
    return None if m is None else int(m.group(1)) > 0


# (id, OFF answerability regex over current Council/Needle text, ON extractor over scene lines)
QUESTIONS: list[tuple[str, str, Callable[[str], Any]]] = [
    (
        "beds_enclosed",
        r"(?i)bed\w*[^\"\n]{0,40}(roof|enclos|indoor|outdoor)|(roof|enclos|indoor|outdoor)[^\"\n]{0,40}bed",
        _beds_enclosed,
    ),
    ("freezer", r"(?i)freez|cold (room|storage)", _freezer),
    ("downed_near_bed", r"(?i)downed[^\"\n]{0,40}bed|bed[^\"\n]{0,40}downed", _downed_near_bed),
    ("near_bench", r"(?i)(bench|work ?table)[^\"\n]{0,30}near|near[^\"\n]{0,30}(bench|work ?table)", _near_bench),
]
BLOCKED_QUESTIONS = {
    "hostile_threatens_colonist": "THREATENS(hostile)",
    "fire_threatens_room": "THREATENS(fire)",
    "food_reachable": "REACHABLE",
    "freezer_supplies_kitchen": "SUPPLIES",
    "generator_powers_freezer": "POWER_CONNECTED",
}


def _windows(pattern: str, text: str) -> frozenset[str]:
    return frozenset(text[max(0, m.start() - 60) : m.end() + 60] for m in re.finditer(pattern, text))


def off_discriminates(rows: list[tuple[Any, frozenset[str]]]) -> bool:
    """OFF answers a question only if its matching text differs between variants whose truth differs.

    Constant mentions (e.g. a guardian goal "Maintain roofed beds") match the pattern but carry no fact.
    """
    pairs = [(a, b) for i, a in enumerate(rows) for b in rows[i + 1 :] if a[0] != b[0]]
    return bool(pairs) and all(a[1] and b[1] and a[1] != b[1] for a, b in pairs)


def scene_arm() -> dict[str, Any]:
    base = json.loads(SCENE_FIXTURE.read_text(encoding="utf-8"))
    cases: dict[str, Any] = {}
    totals = {"questions": 0, "off_answerable": 0, "on_answerable": 0, "on_correct": 0}
    off_rows: dict[str, list[tuple[Any, frozenset[str]]]] = {qid: [] for qid, _p, _e in QUESTIONS}
    for _name, (state, truth) in variants(base).items():
        off_text = council_text(state) + "\n" + needle_text(state)
        for qid, off_pattern, _extract in QUESTIONS:
            if truth[qid] is not None:
                off_rows[qid].append((truth[qid], _windows(off_pattern, off_text)))
    off_ok_by_q = {qid: off_discriminates(rows) for qid, rows in off_rows.items()}
    for name, (state, truth) in variants(base).items():
        off_council = council_text(state)
        off_needle = needle_text(state)
        graph = build_scene_graph(state)
        lines = graph.relation_lines()
        scene_text = "\n".join(lines)
        answers: dict[str, Any] = {}
        for qid, off_pattern, extract in QUESTIONS:
            expected = truth[qid]
            if expected is None:
                continue
            mentioned = bool(re.search(off_pattern, off_council) or re.search(off_pattern, off_needle))
            off_ok = off_ok_by_q[qid]
            got = extract(scene_text)
            answers[qid] = {
                "expected": expected,
                "off_mentions_topic": mentioned,
                "off_answerable": off_ok,
                "on_answer": got,
                "on_correct": got == expected,
            }
            totals["questions"] += 1
            totals["off_answerable"] += int(off_ok)
            totals["on_answerable"] += int(got is not None)
            totals["on_correct"] += int(got == expected)
        hashes = set()
        for seed in range(5):
            mixed = state.model_copy(deep=True)
            rng = random.Random(seed)
            rng.shuffle(mixed.buildings)
            rng.shuffle(mixed.rooms)
            rng.shuffle(mixed.pawns)
            hashes.add(build_scene_graph(mixed).graph_hash())
        cases[name] = {
            "relation_lines": lines,
            "council_relations_bytes": len(json.dumps(lines, separators=(",", ":"), ensure_ascii=False).encode()),
            "needle_scene_chars": sum(len(line) + 1 for line in lines[:3]),
            "nodes": len(graph.nodes),
            "edges": {kind.value: len(graph.edges_of(kind)) for kind in BUILT_RELATIONS},
            "answers": answers,
            "deterministic": len(hashes | {graph.graph_hash()}) == 1,
            "off_council_bytes": len(off_council.encode()),
            "off_needle_chars": len(off_needle),
        }
    return {
        "fixture": SCENE_FIXTURE.name,
        "fixture_source_sha256": base.get("source_sha256"),
        "built_relations": [kind.value for kind in BUILT_RELATIONS],
        "blocked_relations": BLOCKED_RELATIONS,
        "blocked_questions": BLOCKED_QUESTIONS,
        "totals": totals,
        "cases": cases,
        "cost": scene_cost(base),
    }


def scene_cost(base: dict[str, Any]) -> dict[str, Any]:
    live = probe_state(base)
    stress = probe_state(base)
    template = stress.pawns[0]
    stress.pawns = [
        {**template, "id": 1000 + i, "position": {"x": 20 + i % 15, "y": 0, "z": 20 + i // 15}} for i in range(30)
    ]
    stress.buildings = [
        {"id": 5000 + i, "def": "Wall", "type": "Building", "position": {"x": i % 60, "y": 0, "z": i // 60}}
        for i in range(600)
    ] + [
        {
            "id": 7000 + i,
            "def": "Bed",
            "type": ("Building_Bed", "Building_Door", "Building_WorkTable")[i % 3],
            "position": {"x": 15 + i % 30, "y": 0, "z": 15 + i // 30},
        }
        for i in range(120)
    ]
    stress.rooms = [_room(i, 10.0 - i % 20, beds=[7000 + i * 3]) for i in range(80)]

    def timed(state: ColonyState) -> dict[str, float]:
        samples = []
        for _ in range(25):
            started = time.perf_counter()
            build_scene_graph(state).relation_lines()
            samples.append((time.perf_counter() - started) * 1000.0)
        return {"median_ms": round(statistics.median(samples), 3), "max_ms": round(max(samples), 3)}

    stress_graph = build_scene_graph(stress)
    return {
        "live_fixture": timed(live),
        "stress_30_colonists_720_buildings_80_rooms": {
            **timed(stress),
            "nodes": len(stress_graph.nodes),
            "edges": len(stress_graph.edges),
            "relation_bytes": len(json.dumps(stress_graph.relation_lines(), separators=(",", ":")).encode()),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": "rimplayer.phase4.ablation.v1",
        "model_calls": 0,
        "digest": digest_arm(Path(args.corpus)),
        "scene": scene_arm(),
    }
    (out / "ABLATION.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    d = report["digest"]
    s = report["scene"]
    print(json.dumps({k: d[k] for k in d if k != "critical_recall_council_cases"}, indent=1))
    print(json.dumps(d["critical_recall_council_cases"], indent=1))
    print(json.dumps(s["totals"], indent=1), json.dumps(s["cost"], indent=1))
    for name, case in s["cases"].items():
        print(name, case["deterministic"], case["answers"], case["relation_lines"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
