#!/usr/bin/env python3
"""GRAND-INSTALL-CONFIRM-01 Stage B — one Day-0 identity confirm after stamp repair."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import tools.live_hierarchy_confirm.run_live_hierarchy_confirm as confirm  # noqa: E402

confirm.TASK = "GRAND-INSTALL-CONFIRM-01"
confirm.ART_ROOT = ROOT / "artifacts" / "grand_install_confirm_01"


def main() -> int:
    return asyncio.run(confirm.async_main())


if __name__ == "__main__":
    raise SystemExit(main())
