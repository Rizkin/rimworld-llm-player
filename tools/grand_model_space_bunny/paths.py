"""Shared paths and hashing for Space Bunny Grand benchmark (NOT_PRODUCT)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tools.grand_model_space_bunny import DATASET_SHA256

ROOT = Path(__file__).resolve().parents[2]
F4_DIR = ROOT / "artifacts" / "hierarchy_sim" / "f4" / "20260924T092834Z"
F4_SQLITE = F4_DIR / "synthetic.sqlite"
ARTIFACTS_ROOT = ROOT / "artifacts" / "grand_model_space_bunny_01"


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


def verify_f4_lock() -> dict[str, Any]:
    lock_path = F4_DIR / "SCENARIO_LOCK.json"
    frozen_path = F4_DIR / "FROZEN.json"
    if not F4_SQLITE.is_file():
        raise SystemExit(f"F4 sqlite missing: {F4_SQLITE}")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    ds = lock.get("scenario_dataset_sha256") or frozen.get("headline", {}).get("dataset_sha256")
    if ds != DATASET_SHA256:
        raise SystemExit(f"F4 dataset hash mismatch: {ds}")
    if int(lock.get("scenario_count") or 0) != 300:
        raise SystemExit(f"F4 scenario_count != 300: {lock.get('scenario_count')}")
    return {
        "f4_dir": F4_DIR.relative_to(ROOT).as_posix(),
        "dataset_sha256": DATASET_SHA256,
        "scenario_count": 300,
        "state_count": lock.get("state_count"),
        "sqlite_sha256": sha256_file(F4_SQLITE),
        "lock_sha256": sha256_file(lock_path),
        "verified_at": now_iso(),
    }


def load_scenario(
    con: sqlite3.Connection, scenario_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    srow = con.execute(
        "SELECT * FROM scenarios WHERE scenario_id=?", (scenario_id,)
    ).fetchone()
    if srow is None:
        raise KeyError(scenario_id)
    scenario = dict(srow)
    states = [
        {
            "state_index": r["state_index"],
            "game_tick": int(r["game_tick"]),
            "fields": json.loads(r["fields_json"]),
            "source_state_id": r["source_state_id"],
        }
        for r in con.execute(
            "SELECT * FROM scenario_states WHERE scenario_id=? ORDER BY state_index",
            (scenario_id,),
        )
    ]
    return scenario, states


def list_scenario_ids(con: sqlite3.Connection) -> list[str]:
    return [
        str(r["scenario_id"])
        for r in con.execute("SELECT scenario_id FROM scenarios ORDER BY scenario_id")
    ]
