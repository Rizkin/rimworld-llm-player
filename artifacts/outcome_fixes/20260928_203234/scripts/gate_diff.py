"""Compare baseline vs final ruff/mypy error sets (line numbers stripped). Writes final/GATE_DIFF.json."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def read(p: Path) -> str:
    raw = p.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def mypy_set(p: Path) -> list[str]:
    out = []
    for ln in read(p).splitlines():
        m = re.match(r"^(.+?):\d+: error: (.*)$", ANSI.sub("", ln))
        if m:
            out.append(f"{m.group(1)}: {m.group(2)}")
    return sorted(out)


def ruff_stats(p: Path) -> list[str]:
    """`ruff check . --statistics` rows: '<count> <rule>'."""
    rows = [ln.split("\t") for ln in ANSI.sub("", read(p)).splitlines() if "\t" in ln]
    return sorted(f"{r[0].strip()} {r[1].strip()}" for r in rows)


res = {}
for name, fn, bfile, ffile in (("mypy", mypy_set, "mypy.txt", "mypy.txt"),
                               ("ruff_statistics", ruff_stats, "ruff.txt", "ruff_statistics.txt")):
    b, f = fn(C.STAMP / "baseline" / bfile), fn(C.STAMP / "final" / ffile)
    res[name] = {"baseline_count": len(b), "final_count": len(f),
                 "new": sorted(set(f) - set(b)), "resolved": sorted(set(b) - set(f)), "identical": b == f}
C.write_json(C.STAMP / "final" / "GATE_DIFF.json", res)
print(json.dumps(res, indent=1))
