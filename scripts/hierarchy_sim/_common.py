"""Shared helpers for SYN-FAST hierarchy_sim modules (NOT_PRODUCT)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

NOT_PRODUCT = True

ROOT = Path(__file__).resolve().parents[2]

SYN00_DIR = ROOT / "artifacts" / "hierarchy_sim" / "corpus" / "20260924T081707Z"
SYN01A_DIR = ROOT / "artifacts" / "hierarchy_sim" / "syn01a" / "20260924T083804Z"
SYN01A_R_DIR = ROOT / "artifacts" / "hierarchy_sim" / "syn01a_r" / "20260924T085110Z"
SYN01C1_DIR = ROOT / "artifacts" / "hierarchy_sim" / "syn01c1" / "20260924T091054Z"

EXPECTED = {
    "syn00_manifest": "9fcb29e9616b7bdcf8ffa5903f6dde491b861f8aaca486e9fb74a3a3fedbbf5b",
    "syn00_sqlite": "90bd27c5950877943b24738b34e0515c8636d2ba4f03304de677f1c03b3d4132",
    "syn01a_field_decisions": (
        "a20a39eb8eb921452ac825a0d94f152495f59f12004905ca25bf40a59109909c"
    ),
    "syn01a_coverage": "13a6a5b5b2c8ce9a63a300f2c5ed3557d7c7d5d47f5b8a2d18fd85445e17cca8",
    "syn01a_r_overlay": "bad173dcaeb99fedce2a9ae2ababf80272f9c274d4ce720165e139bd60479529",
    "syn01c1_intelligence_attribution": (
        "97e0808296e31b7affbf2795cd048e48fc5bf1beb4b13a02036b5bd8fac23931"
    ),
    "syn01c1_overlap": "9ed3b88acd9c3959fb3ef69f4c6d9dc47d7b4301a64c4fc9824693fd76f87970",
}


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path: Path, obj: Any) -> str:
    raw = (json.dumps(obj, indent=2, sort_keys=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return sha256_bytes(raw)


def open_ro(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


def verify_parent_hashes() -> dict[str, Any]:
    """Verify locked parent artifact hashes. Raises SystemExit on mismatch."""
    checks = {
        "syn00_manifest": SYN00_DIR / "SOURCE_INVENTORY.json",
        "syn00_sqlite": SYN00_DIR / "corpus.sqlite",
        "syn01a_field_decisions": SYN01A_DIR / "FIELD_DECISIONS.json",
        "syn01a_coverage": SYN01A_DIR / "COVERAGE_MATRIX.json",
        "syn01a_r_overlay": SYN01A_R_DIR / "OVERLAY.json",
        "syn01c1_intelligence_attribution": (
            SYN01C1_DIR / "INTELLIGENCE_ATTRIBUTION.json"
        ),
        "syn01c1_overlap": SYN01C1_DIR / "OVERLAP_ANALYSIS.json",
    }
    results: dict[str, Any] = {"ok": True, "hashes": {}, "errors": []}
    for key, path in checks.items():
        if not path.is_file():
            results["ok"] = False
            results["errors"].append(f"missing:{key}:{path}")
            continue
        got = sha256_file(path)
        results["hashes"][key] = got
        exp = EXPECTED[key]
        if got != exp:
            results["ok"] = False
            results["errors"].append(
                f"parent_hash_mismatch:{key}:expected={exp}:got={got}"
            )
    # Also verify FROZEN overlap field matches file
    frozen_01c1 = SYN01C1_DIR / "FROZEN.json"
    if frozen_01c1.is_file():
        frozen = json.loads(frozen_01c1.read_text(encoding="utf-8"))
        if (
            frozen.get("overlap_analysis_sha256") != EXPECTED["syn01c1_overlap"]
            or frozen.get("intelligence_attribution_sha256")
            != EXPECTED["syn01c1_intelligence_attribution"]
        ):
            results["ok"] = False
            results["errors"].append("syn01c1_frozen_hash_field_mismatch")
    return results


def assert_parents_ok(context: str) -> dict[str, Any]:
    results = verify_parent_hashes()
    if not results["ok"]:
        print(f"PARENT_HASH_FAILURE at {context}")
        for e in results["errors"]:
            print(f"  {e}")
        raise SystemExit(2)
    return results


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
