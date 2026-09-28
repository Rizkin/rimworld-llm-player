"""Profile / save / mod-tree guard snapshots around the Phase 1C live window.

before: hash normal-profile protected set, isolated base saves, RIMAPI mod tree; create the
        disposable save as a byte copy of gateb_frozen_base (sha verified).
after : re-hash and compare (normal profile unchanged, base saves unchanged, RIMAPI mod tree
        unchanged, ModsConfig/Prefs unchanged, git src tree unchanged).
Usage: guard.py before|after <stamp_dir>
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def snapshot() -> dict[str, object]:
    rimapi = C.tree_hashes(C.RIMAPI_DIR)
    return {
        "utc": C.utc(),
        "normal_profile": C.normal_profile_hashes(),
        "isolated_saves": C.isolated_save_hashes(),
        "rimapi_mod_tree_sha256": C.tree_digest(rimapi),
        "rimapi_mod_tree_files": rimapi,
        "bridge_dll_sha256": C.sha256_file(C.BRIDGE_DIR / "1.5" / "Assemblies" / "RimPlayerBridge.dll"),
        "modsconfig": {"order": C.modsconfig_order(), "sha256": C.sha256_file(C.MODSCONFIG)},
        "prefs": {"values": C.prefs_values(), "sha256": C.sha256_file(C.PREFS)},
        "git_head": C.git_head(),
        "src_tree_hash": C.src_tree_hash(),
        "git_status_tracked": C.git_status_porcelain(),
    }


def main(mode: str, stamp: Path) -> int:
    work = stamp / "work"
    if mode == "before":
        snap = snapshot()
        frozen_sha = C.sha256_file(C.FROZEN_SAVE)
        freeze = json.loads((C.GATE_B / "FREEZE.json").read_text(encoding="utf-8"))
        if frozen_sha != freeze["frozen_base_save"]["sha256"]:
            print("frozen base save sha differs from Gate B FREEZE; STOP")
            return 3
        dst = C.SAVES / f"{C.DISPOSABLE_SAVE_NAME}.rws"
        if dst.exists():
            print(f"disposable save already exists: {dst}; refusing to overwrite")
            return 3
        shutil.copyfile(C.FROZEN_SAVE, dst)
        snap["disposable_save"] = {"name": C.DISPOSABLE_SAVE_NAME, "path": str(dst), "sha256": C.sha256_file(dst),
                                   "copied_from": str(C.FROZEN_SAVE), "copied_from_sha256": frozen_sha}
        if snap["disposable_save"]["sha256"] != frozen_sha:  # type: ignore[index]
            print("disposable copy sha mismatch; STOP")
            return 3
        C.write_json(work / "GUARD_BEFORE.json", snap)
        C.write_json(stamp / "PROFILE_HASHES_BEFORE.json", {"utc": snap["utc"], **snap["normal_profile"]})  # type: ignore[dict-item]
        print(json.dumps({"normal_profile_sha": snap["normal_profile"]["protected_set_sha256"],  # type: ignore[index]
                          "disposable": snap["disposable_save"]}, indent=1))
        return 0
    before = json.loads((work / "GUARD_BEFORE.json").read_text(encoding="utf-8"))
    after = snapshot()
    base_before = {k: v for k, v in before["isolated_saves"].items()}
    base_after = after["isolated_saves"]
    changed_saves = sorted(k for k, v in base_before.items() if base_after.get(k) != v)  # type: ignore[union-attr]
    new_saves = sorted(k for k in base_after if k not in base_before)  # type: ignore[union-attr]
    checks = {
        "normal_profile_unchanged": before["normal_profile"]["protected_set_sha256"]
        == after["normal_profile"]["protected_set_sha256"],  # type: ignore[index]
        "frozen_base_save_unchanged": base_after.get(f"{C.FROZEN_SAVE_NAME}.rws")  # type: ignore[union-attr]
        == before["isolated_saves"].get(f"{C.FROZEN_SAVE_NAME}.rws"),
        "pre_existing_isolated_saves_unchanged_except_disposable": [s for s in changed_saves
                                                                   if s != f"{C.DISPOSABLE_SAVE_NAME}.rws"] == [],
        "rimapi_mod_tree_unchanged": before["rimapi_mod_tree_sha256"] == after["rimapi_mod_tree_sha256"],
        "bridge_dll_unchanged": before["bridge_dll_sha256"] == after["bridge_dll_sha256"],
        "modsconfig_unchanged": before["modsconfig"] == after["modsconfig"],
        "prefs_unchanged": before["prefs"] == after["prefs"],
        "src_tree_unchanged": before["src_tree_hash"] == after["src_tree_hash"],
        "git_head_unchanged": before["git_head"] == after["git_head"],
    }
    rec = {"utc": after["utc"], "checks": checks, "all_ok": all(bool(v) for v in checks.values()),
           "changed_isolated_saves": changed_saves, "new_isolated_saves": new_saves,
           "normal_profile_sha_before": before["normal_profile"]["protected_set_sha256"],
           "normal_profile_sha_after": after["normal_profile"]["protected_set_sha256"]}  # type: ignore[index]
    C.write_json(work / "GUARD_AFTER.json", {**after, "comparison": rec})
    C.write_json(stamp / "PROFILE_HASHES_AFTER.json", {"utc": after["utc"], **after["normal_profile"]})  # type: ignore[dict-item]
    print(json.dumps(rec, indent=1))
    return 0 if rec["all_ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], Path(sys.argv[2]).resolve()))
