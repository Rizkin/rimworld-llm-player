"""Offline check of the v21_base_worktable save (no game launch, read-only).

Checks: sha256 (and match with --sha if given), a Building_WorkTable* thing in the save (logic.worktable_defs_in_save),
no leftover stove blueprint/frame, useWorkPriorities True, isolated ModsConfig order exact, Prefs exact, the
save lives in the isolated profile only, and the source base save is unchanged.

Usage: verify_worktable_save.py --save v21_base_worktable --out OUT_JSON [--sha SHA]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "scripts" / "night_run"))
import common as C  # noqa: E402
import logic as L  # noqa: E402


def main(ns: argparse.Namespace) -> int:
    path = C.isolated_save_path(ns.save)
    rec: dict[str, object] = {"schema": "WORKTABLE_SAVE_VERIFY_V1", "utc": C.utc(), "save": ns.save,
                              "path": str(path.relative_to(REPO)), "exists": path.is_file()}
    if not path.is_file():
        rec["verdict"] = "FAIL_MISSING"
        C.write_json(Path(ns.out), rec)
        print(json.dumps(rec), flush=True)
        return 1
    text = path.read_text(encoding="utf-8", errors="replace")
    sha = C.sha256_file(path)
    defs = L.worktable_defs_in_save(path.read_bytes())
    checks = {
        "sha256_matches_expected": ns.sha is None or sha == ns.sha,
        "work_table_present": bool(defs["worktable_defs"]) and defs["bill_capable"] is True,
        "no_stove_blueprint_or_frame": not re.search(r"<def>(Blueprint|Frame)_FueledStove</def>", text),
        "use_work_priorities_true": re.findall(r"<useWorkPriorities>(\w+)</useWorkPriorities>", text) == ["True"],
        "modsconfig_exact": tuple(C.modsconfig_order()) == C.EXPECTED_MODS,
        "prefs_exact": C.prefs_values() == C.PREFS_EXPECTED,
        "isolated_profile": path.resolve().is_relative_to((REPO / "runtime" / "rimworld_data").resolve()),
        "source_base_unchanged": C.sha256_file(C.isolated_save_path("v21_base_manualprio"))
        == C.BASE_SAVES["v21_base_manualprio"],
    }
    rec.update({"sha256": sha, "bytes": path.stat().st_size, "worktable_defs": defs,
                "bill_stacks": text.count("<billStack>"), "modsconfig_order": C.modsconfig_order(),
                "prefs": C.prefs_values(), "checks": checks,
                "verdict": "PASS" if all(checks.values()) else "FAIL"})
    C.write_json(Path(ns.out), rec)
    print(json.dumps({"verdict": rec["verdict"], "sha256": sha, "worktable_defs": defs, "checks": checks}),
          flush=True)
    return 0 if rec["verdict"] == "PASS" else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sha", default=None)
    raise SystemExit(main(ap.parse_args()))
