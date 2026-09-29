"""Resolve controller Settings in a clean subprocess with the step's env (no network, no RIMAPI).

Proves that every requested flag name is a real ``Settings`` field and that the process env actually turns
it on or off (pydantic BaseSettings: no prefix, case-insensitive, env var = field name upper-cased).
Secret values are never printed; only their presence.

Usage: settings_probe.py --flags a,b,c   (reads the flag values from the inherited environment)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--flags", default="")
    ns = ap.parse_args()
    from rimplayer.config import Settings

    fields = set(Settings.model_fields)
    names = [n.strip() for n in ns.flags.split(",") if n.strip()]
    s = Settings()
    repo = Path(__file__).resolve().parents[2]
    needle = Path(s.needle_model_path)
    if not needle.is_absolute():
        needle = repo / needle
    out = {
        "flags_present": {n: n in fields for n in names},
        "flags_resolved": {n: getattr(s, n, None) for n in names if n in fields},
        "needle_model_path": str(s.needle_model_path),
        "needle_model_exists": needle.is_file(),
        "openrouter_key_present": bool(getattr(s, "openrouter_api_key", "")),
        "cloud_enabled": getattr(s, "cloud_enabled", None),
        "needle_enabled": getattr(s, "needle_enabled", None),
        "isolated_savedata_dir": str(s.isolated_savedata_dir()),
        "db_path": str(s.db_path()),
    }
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
