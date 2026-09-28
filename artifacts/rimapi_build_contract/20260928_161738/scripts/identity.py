"""Pin the on-disk build identity before any launch and compare with the Gate B freeze.

Read-only: hashes files, parses XML. No RIMAPI call, no RimWorld launch.
Usage: identity.py <out_json>   (exit 3 if identity differs from Gate B FREEZE)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def main(out: Path) -> int:
    freeze = json.loads((C.GATE_B / "FREEZE.json").read_text(encoding="utf-8"))
    rimapi_files = C.tree_hashes(C.RIMAPI_DIR)
    dlls = {
        "1.5/Assemblies/RIMAPI.dll": rimapi_files.get("1.5/Assemblies/RIMAPI.dll"),
        "1.6/Assemblies/RIMAPI.dll": rimapi_files.get("1.6/Assemblies/RIMAPI.dll"),
        "1.5/Assemblies/Newtonsoft.Json.dll": rimapi_files.get("1.5/Assemblies/Newtonsoft.Json.dll"),
        "1.6/Assemblies/Newtonsoft.Json.dll": rimapi_files.get("1.6/Assemblies/Newtonsoft.Json.dll"),
        "Libraries/Newtonsoft.Json.dll": rimapi_files.get("Libraries/Newtonsoft.Json.dll"),
        "1.5/Assemblies/RIMAPI.pdb": rimapi_files.get("1.5/Assemblies/RIMAPI.pdb"),
    }
    version_txt = C.GAME_DIR / "Version.txt"
    mods_order = C.modsconfig_order()
    rec = {
        "schema": "rimplayer/phase1c/build_identity/1",
        "utc": C.utc(),
        "source": "on-disk files (pre-launch); live /api/v1/version recorded separately in LIVE_IDENTITY",
        "rimapi": {
            "mod_dir": str(C.RIMAPI_DIR),
            "about": C.about(C.RIMAPI_DIR / "About" / "About.xml"),
            "manifest_xml": (C.RIMAPI_DIR / "About" / "Manifest.xml").read_text(encoding="utf-8-sig"),
            "manifest_sha256": C.sha256_file(C.RIMAPI_DIR / "About" / "Manifest.xml"),
            "assemblies_sha256": dlls,
            "loaded_assembly_for_rimworld_1_5": "1.5/Assemblies/RIMAPI.dll",
            "loaded_assembly_basis": "RimWorld 1.5 loads the version-matching 1.5/ folder; confirmed post-launch from Player.log when present (see LIVE_IDENTITY)",
            "mod_tree_file_count": len(rimapi_files),
            "mod_tree_sha256": C.tree_digest(rimapi_files),
            "mod_tree_files": rimapi_files,
        },
        "rimworld": {
            "version_txt": version_txt.read_text(encoding="utf-8-sig").strip() if version_txt.is_file() else None,
            "exe_sha256": C.sha256_file(C.GAME_DIR / "RimWorldWin64.exe"),
            "assembly_csharp_sha256": C.sha256_file(C.GAME_DIR / "RimWorldWin64_Data" / "Managed" / "Assembly-CSharp.dll"),
        },
        "companion_mods_present": {
            "harmony": {"about": C.about(C.HARMONY_DIR / "About" / "About.xml"),
                        "tree_sha256": C.tree_digest(C.tree_hashes(C.HARMONY_DIR))},
            "rimplayer_bridge": {"about": C.about(C.BRIDGE_DIR / "About" / "About.xml"),
                                 "dll_sha256": C.sha256_file(C.BRIDGE_DIR / "1.5" / "Assemblies" / "RimPlayerBridge.dll"),
                                 "note": "pre-existing RimPlayerBridge mod (naming/test extension routes); read-only hash, not modified in Phase 1C"},
        },
        "isolated_modsconfig": {
            "path": str(C.MODSCONFIG),
            "order": mods_order,
            "order_exact": tuple(mods_order) == C.EXPECTED_MODS,
            "sha256": C.sha256_file(C.MODSCONFIG),
        },
        "isolated_prefs": {"path": str(C.PREFS), "sha256": C.sha256_file(C.PREFS), "values": C.prefs_values()},
        "code": {"git_head": C.git_head(), "src_tree_hash": C.src_tree_hash()},
    }
    fz = freeze["rimapi"]["dll_sha256"]
    cmp = {
        "rimapi_1_5_dll": dlls["1.5/Assemblies/RIMAPI.dll"] == fz[r"D:\Games\RimWorld\Mods\RIMAPI\1.5\Assemblies\RIMAPI.dll"],
        "rimapi_1_6_dll": dlls["1.6/Assemblies/RIMAPI.dll"] == fz[r"D:\Games\RimWorld\Mods\RIMAPI\1.6\Assemblies\RIMAPI.dll"],
        "mod_version": rec["rimapi"]["about"].get("modVersion") == freeze["rimapi"]["version_live"]["mod_version"],
        "rimworld_version": (rec["rimworld"]["version_txt"] or "").startswith(freeze["rimworld_version"]),
        "modsconfig_order": mods_order == freeze["isolated_modsconfig"]["order"],
        "modsconfig_sha256": rec["isolated_modsconfig"]["sha256"] == freeze["isolated_modsconfig"]["sha256"],
        "prefs_values": rec["isolated_prefs"]["values"] == freeze["isolated_prefs"]["values"],
        "prefs_sha256": rec["isolated_prefs"]["sha256"] == freeze["isolated_prefs"]["sha256"],
        "src_tree_hash": rec["code"]["src_tree_hash"] == freeze["code"]["src_tree_hash"],
    }
    rec["gate_b_freeze_comparison"] = {
        "freeze_file": str(C.GATE_B / "FREEZE.json"),
        "checks": cmp,
        "build_identity_matches": all(cmp[k] for k in ("rimapi_1_5_dll", "rimapi_1_6_dll", "mod_version",
                                                      "rimworld_version", "modsconfig_order")),
        "all_match": all(cmp.values()),
    }
    C.write_json(out, rec)
    print(json.dumps(rec["gate_b_freeze_comparison"], indent=1))
    return 0 if rec["gate_b_freeze_comparison"]["build_identity_matches"] else 3


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
