"""Offline dossier construction for Space Bunny cases (NOT_PRODUCT)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# Reuse SYN-REPLAY field adapter without importing product loop.
_SYN = Path(__file__).resolve().parents[2] / "scripts" / "hierarchy_sim"
if str(_SYN) not in sys.path:
    sys.path.insert(0, str(_SYN))

from syn_replay_01 import fields_to_colony_state  # noqa: E402

from tools.grand_model_space_bunny.manifest import dossier_input_hash
from tools.grand_model_space_bunny.paths import (
    F4_SQLITE,
    load_scenario,
    open_ro,
    sha256_text,
    write_json,
)


def build_one_dossier(case: dict[str, Any]) -> dict[str, Any]:
    from rimplayer.grand_strategy.dossier import build_dossier, stamp_from_dossier
    from rimplayer.strategy.models import PersonalityPreset
    from rimplayer.strategy.profiles import preset_profile

    con = open_ro(F4_SQLITE)
    try:
        _scenario, states = load_scenario(con, case["scenario_id"])
    finally:
        con.close()
    tick = int(case["grand_fire_tick"])
    fields = None
    for s in states:
        if int(s["game_tick"]) <= tick:
            fields = s["fields"]
        else:
            break
    if fields is None:
        fields = states[0]["fields"]
    state = fields_to_colony_state(fields, tick)
    profile = preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2.0)
    sid = case["scenario_id"]
    dossier = build_dossier(
        run_id=f"sb-{sid}",
        timeline_id=f"tl-{sid}",
        state=state,
        profile=profile,
    )
    dossier_json = dossier.model_dump_json()
    stamp = stamp_from_dossier(dossier, map_id=state.map_id)
    return {
        "case_id": case["case_id"],
        "dossier": dossier,
        "dossier_json": dossier_json,
        "input_hash": dossier_input_hash(dossier_json),
        "stamp": stamp.model_dump(),
        "tick": tick,
        "map_id": state.map_id,
    }


def build_all_dossiers(
    cases: list[dict[str, Any]], out_dir: Path
) -> dict[str, Any]:
    dossier_dir = out_dir / "dossiers"
    dossier_dir.mkdir(parents=True, exist_ok=True)
    built = 0
    failures: list[dict[str, Any]] = []
    index: list[dict[str, Any]] = []
    for case in cases:
        try:
            row = build_one_dossier(case)
            path = dossier_dir / f"{case['case_id']}.json"
            path.write_text(row["dossier_json"] + "\n", encoding="utf-8")
            meta = {
                "case_id": case["case_id"],
                "input_hash": row["input_hash"],
                "stamp": row["stamp"],
                "tick": row["tick"],
                "dossier_path": path.name,
                "dossier_sha256": sha256_text(row["dossier_json"] + "\n"),
            }
            index.append(meta)
            built += 1
        except Exception as exc:  # noqa: BLE001 — capture build failures per case
            failures.append(
                {
                    "case_id": case["case_id"],
                    "error": f"{type(exc).__name__}: {exc}"[:500],
                }
            )
    summary = {
        "DOSSIERS_BUILT": built,
        "expected": len(cases),
        "failures": failures,
        "ok": built == len(cases) and not failures,
    }
    write_json(out_dir / "DOSSIER_INDEX.json", {"cases": index, **summary})
    write_json(out_dir / "DOSSIERS_SUMMARY.json", summary)
    return summary
