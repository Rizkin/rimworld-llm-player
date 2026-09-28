"""Rebuild the captured Phase 2 Council requests with the fixed packet/prompt and measure sizes.

Read-only over work/transcripts/c*.json; writes work/PACKET_MEASURE.json.
`rebuild_request(transcript)` is reused by replay.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

STAMP = Path(__file__).resolve().parents[1]
REPO = STAMP.parents[2]
sys.path.insert(0, str(REPO / "src"))

from rimplayer.council.client import COUNCIL_MODEL, council_request_body  # noqa: E402
from rimplayer.council.models import CouncilCommitmentContext, CouncilPacket  # noqa: E402

PHASE2 = ("commitment_candidates", "active_commitments", "monitoring_signals")


def _int_if_integral(value: float) -> float | int:
    return int(value) if float(value).is_integer() else value


def compact_candidate(row: dict[str, Any]) -> dict[str, Any]:
    low, high = row.get("horizon_h") or row["allowed_horizon_hours"]
    return {
        "objective_id": row["objective_id"],
        "domain": row["domain"],
        "summary": str(row.get("summary", ""))[:60],
        "horizon_h": [_int_if_integral(low), _int_if_integral(high)],
    }


def compact_active(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("objective_id", "status", "priority_order", "due_in_game_hours") if k in row}


def rebuild_request(transcript: dict[str, Any]) -> dict[str, Any]:
    old = json.loads(transcript["request"]["messages"][1]["content"])
    context = CouncilCommitmentContext(
        commitment_candidates=[compact_candidate(r) for r in old.get("commitment_candidates") or []],
        active_commitments=[compact_active(r) for r in old.get("active_commitments") or []],
        monitoring_signals=list(old.get("monitoring_signals") or []),
    ).bounded()
    base = {k: v for k, v in old.items() if k not in PHASE2}
    packet = CouncilPacket.model_validate({**base, **context.model_dump()})
    return council_request_body(model=COUNCIL_MODEL, packet=packet)


def _section_bytes(user: dict[str, Any]) -> int:
    return len(json.dumps({k: user.get(k) for k in PHASE2}, separators=(",", ":")).encode("utf-8"))


def measure(name: str, transcript: dict[str, Any]) -> dict[str, Any]:
    old_req = transcript["request"]
    new_req = rebuild_request(transcript)
    old_sys, old_user = (m["content"] for m in old_req["messages"])
    new_sys, new_user = (m["content"] for m in new_req["messages"])
    old_total = len(old_sys) + len(old_user)
    new_total = len(new_sys) + len(new_user)
    input_tokens = transcript.get("input_tokens")
    chars_per_token = old_total / input_tokens if input_tokens else None
    return {
        "call": name,
        "cycle_id": transcript["cycle_id"],
        "candidates": len(json.loads(old_user).get("commitment_candidates") or []),
        "phase2_section_bytes_before": _section_bytes(json.loads(old_user)),
        "phase2_section_bytes_after": _section_bytes(json.loads(new_user)),
        "system_chars_before": len(old_sys),
        "system_chars_after": len(new_sys),
        "request_chars_before": old_total,
        "request_chars_after": new_total,
        "input_tokens_before_measured": input_tokens,
        "input_tokens_after_estimated": None
        if chars_per_token is None
        else round(new_total / chars_per_token),
    }


def main() -> None:
    rows = []
    for path in sorted((STAMP / "work" / "transcripts").glob("c*.json")):
        rows.append(measure(path.stem, json.loads(path.read_text(encoding="utf-8"))))
    out = STAMP / "work" / "PACKET_MEASURE.json"
    out.write_text(json.dumps({"calls": rows}, indent=2), encoding="utf-8")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
