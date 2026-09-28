"""Create a late disposable save (byte copy, sha verified, never overwrite) and record it.
Usage: make_disposable.py NAME
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

name = sys.argv[1]
source, origin_key = C.LATE_DISPOSABLE[name]
src = C.SAVES / source
dst = C.SAVES / f"{name}.rws"
if dst.exists():
    raise SystemExit(f"refusing to overwrite {dst}")
before = json.loads((C.STAMP / "work" / "GUARD_BEFORE.json").read_text(encoding="utf-8"))
origin = before["disposable_saves"][origin_key]
src_sha = C.sha256_file(src)
if src_sha != origin["copied_from_sha256"]:
    raise SystemExit(f"{source} differs from original {origin['copied_from']} ({src_sha}); refusing")
shutil.copyfile(src, dst)
dst_sha = C.sha256_file(dst)
if dst_sha != src_sha:
    raise SystemExit("copy sha mismatch")
rec = {"utc": C.utc(), "name": name, "path": str(dst), "sha256": dst_sha, "copied_from": source,
       "copied_from_sha256": src_sha, "original_gate_b_save": origin["copied_from"],
       "matches_original_gate_b_save_sha": True}
C.write_json(C.STAMP / "work" / f"DISPOSABLE_{name}.json", rec)
print(json.dumps(rec))
