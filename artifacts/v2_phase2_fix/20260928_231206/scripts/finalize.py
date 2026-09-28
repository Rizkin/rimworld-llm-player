"""Phase 2 fix closeout finalizer: stamp CLOSEOUT finished_utc, secret scan, artifact manifest.

Binary ledgers (*.sqlite3*, *.db) stay local; the manifest records their size and sha256 only.
Usage: python finalize.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

STAMP = Path(__file__).resolve().parents[1]
BINARY = re.compile(r"\.(sqlite3(-shm|-wal)?|db(-shm|-wal)?)$", re.I)
TOKEN_PATTERNS = [re.compile(rb"sk-or-v1-[0-9a-f]{16,}"), re.compile(rb"sk-[A-Za-z0-9]{32,}")]


def committable(p: Path) -> bool:
    return p.is_file() and "__pycache__" not in p.parts and not BINARY.search(p.name)


def main() -> int:
    closeout = STAMP / "CLOSEOUT.json"
    data = json.loads(closeout.read_text(encoding="utf-8"))
    if data.get("finished_utc") in (None, "__FINISHED_UTC__"):
        data["finished_utc"] = C.utc()
        C.write_json(closeout, data)

    secrets = C.secret_values()
    exact_hits = C.scan_for_secrets(STAMP, secrets)
    pattern_hits = []
    for p in sorted(STAMP.rglob("*")):
        if not committable(p):
            continue
        blob = p.read_bytes()
        if any(rx.search(blob) for rx in TOKEN_PATTERNS):
            pattern_hits.append(p.relative_to(STAMP).as_posix())
    scan = {
        "scanned_root": STAMP.relative_to(C.REPO).as_posix(),
        "method": "exact .env secret values (KEY/TOKEN/SECRET, len>=12) over every file incl. local ledgers + token regex over committable files",
        "secret_values_checked": len(secrets),
        "exact_hits": [Path(h).relative_to(STAMP).as_posix() for h in exact_hits],
        "pattern_hits": pattern_hits,
        "clean": not exact_hits and not pattern_hits,
        "utc": C.utc(),
    }
    C.write_json(STAMP / "SECRET_SCAN.json", scan)

    files = []
    for p in sorted(STAMP.rglob("*")):
        if not committable(p) or p.name == "ARTIFACT_MANIFEST.json":
            continue
        files.append({"path": p.relative_to(STAMP).as_posix(), "bytes": p.stat().st_size, "sha256": C.sha256_file(p)})
    local_only = [
        {"path": p.relative_to(STAMP).as_posix(), "bytes": p.stat().st_size, "sha256": C.sha256_file(p)}
        for p in sorted(STAMP.rglob("*"))
        if p.is_file() and BINARY.search(p.name)
    ]
    C.write_json(
        STAMP / "ARTIFACT_MANIFEST.json",
        {
            "stamp": STAMP.name,
            "phase": "V2_1-PHASE2-FIX-COUNCIL-SELECTION-MONITORING-CADENCE-01",
            "file_count": len(files),
            "files": files,
            "local_only_binary_ledgers": local_only,
            "utc": C.utc(),
        },
    )
    print(json.dumps({"secret_clean": scan["clean"], "exact_hits": scan["exact_hits"], "pattern_hits": pattern_hits, "files": len(files), "local_only": local_only}, indent=2))
    return 0 if scan["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
