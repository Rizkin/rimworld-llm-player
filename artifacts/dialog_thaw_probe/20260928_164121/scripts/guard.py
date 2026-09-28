"""Profile / save / mod-tree guard snapshots around the dialog-thaw probe.

before: hash normal-profile protected set, isolated saves, RIMAPI mod tree, bridge DLL, ModsConfig,
        Prefs; create disposable saves as byte copies (sha verified; never overwrite).
after : re-hash and compare. Allowed isolated-save changes: disposable copies and RimWorld's own
        rolling Autosave-N files.
Usage: guard.py before|after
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
        "rimapi_dll_1_5_sha256": rimapi.get("1.5/Assemblies/RIMAPI.dll"),
        "bridge_dll_sha256": C.sha256_file(C.BRIDGE_DIR / "1.5" / "Assemblies" / "RimPlayerBridge.dll"),
        "modsconfig": {"order": C.modsconfig_order(), "sha256": C.sha256_file(C.MODSCONFIG)},
        "prefs": {"values": C.prefs_values(), "sha256": C.sha256_file(C.PREFS)},
        "git_head": C.git_head(),
        "src_tree_hash": C.src_tree_hash(),
        "git_status_tracked": C.git_status_porcelain(),
    }


def main(mode: str) -> int:
    work = C.STAMP / "work"
    if mode == "before":
        snap = snapshot()
        if snap["rimapi_dll_1_5_sha256"] != C.PINNED_RIMAPI_DLL_SHA:
            print("RIMAPI DLL differs from pinned identity; STOP")
            return 3
        if tuple(snap["modsconfig"]["order"]) != C.EXPECTED_MODS:  # type: ignore[index]
            print("isolated ModsConfig order drifted; STOP")
            return 3
        copies: dict[str, object] = {}
        for name, source in C.DISPOSABLE.items():
            src = C.SAVES / source
            dst = C.SAVES / f"{name}.rws"
            if dst.exists():
                print(f"disposable save already exists: {dst}; refusing to overwrite")
                return 3
            src_sha = C.sha256_file(src)
            shutil.copyfile(src, dst)
            dst_sha = C.sha256_file(dst)
            if dst_sha != src_sha:
                print(f"disposable copy sha mismatch for {name}; STOP")
                return 3
            copies[name] = {"path": str(dst), "sha256": dst_sha, "copied_from": source, "copied_from_sha256": src_sha}
        snap["disposable_saves"] = copies
        C.write_json(work / "GUARD_BEFORE.json", snap)
        C.write_json(C.STAMP / "PROFILE_HASHES_BEFORE.json", {"utc": snap["utc"], **snap["normal_profile"]})  # type: ignore[dict-item]
        print(json.dumps({"normal_profile_sha": snap["normal_profile"]["protected_set_sha256"],  # type: ignore[index]
                          "disposable": copies}, indent=1))
        return 0
    before = json.loads((work / "GUARD_BEFORE.json").read_text(encoding="utf-8"))
    after = snapshot()
    base_before = before["isolated_saves"]
    base_after = after["isolated_saves"]
    changed = sorted(k for k, v in base_before.items() if base_after.get(k) != v)  # type: ignore[union-attr]
    new = sorted(k for k in base_after if k not in base_before)  # type: ignore[union-attr]
    allowed_change = ({f"{n}.rws" for n in C.DISPOSABLE} | {f"{n}.rws" for n in C.LATE_DISPOSABLE}
                      | {f"Autosave-{i}.rws" for i in range(1, 6)})
    checks = {
        "normal_profile_unchanged": before["normal_profile"]["protected_set_sha256"]
        == after["normal_profile"]["protected_set_sha256"],  # type: ignore[index]
        "protected_saves_unchanged": all(base_after.get(s) == base_before.get(s) for s in C.PROTECTED_SAVES),  # type: ignore[union-attr]
        "other_isolated_saves_unchanged": [s for s in changed if s not in allowed_change] == [],
        "rimapi_mod_tree_unchanged": before["rimapi_mod_tree_sha256"] == after["rimapi_mod_tree_sha256"],
        "rimapi_dll_pinned": after["rimapi_dll_1_5_sha256"] == C.PINNED_RIMAPI_DLL_SHA,
        "bridge_dll_unchanged": before["bridge_dll_sha256"] == after["bridge_dll_sha256"],
        "modsconfig_unchanged": before["modsconfig"] == after["modsconfig"],
        "modsconfig_order_exact": tuple(after["modsconfig"]["order"]) == C.EXPECTED_MODS,  # type: ignore[index]
        "prefs_unchanged": before["prefs"] == after["prefs"],
        "src_tree_unchanged": before["src_tree_hash"] == after["src_tree_hash"],
        "git_head_unchanged": before["git_head"] == after["git_head"],
    }
    rec = {"utc": after["utc"], "checks": checks, "all_ok": all(bool(v) for v in checks.values()),
           "changed_isolated_saves": changed, "new_isolated_saves": new,
           "protected_saves": {s: {"before": base_before.get(s), "after": base_after.get(s)} for s in C.PROTECTED_SAVES},  # type: ignore[union-attr]
           "normal_profile_sha_before": before["normal_profile"]["protected_set_sha256"],
           "normal_profile_sha_after": after["normal_profile"]["protected_set_sha256"]}  # type: ignore[index]
    C.write_json(work / "GUARD_AFTER.json", {**after, "comparison": rec})
    C.write_json(C.STAMP / "PROFILE_HASHES_AFTER.json", {"utc": after["utc"], **after["normal_profile"]})  # type: ignore[dict-item]
    print(json.dumps(rec, indent=1))
    return 0 if rec["all_ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
