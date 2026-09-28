"""Print content, finish reason and the commitment-related part of the reasoning for each transcript."""

from __future__ import annotations

import json
import sys
from pathlib import Path

T = Path(__file__).resolve().parents[1] / "work" / "transcripts"


def main() -> int:
    for path in sorted(T.glob("c*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        usage = json.loads(rec["usage_json"] or "{}")
        raw = usage.get("http_response_raw", {}).get("raw", {})
        choice = (raw.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        reasoning = msg.get("reasoning") or ""
        user = rec["request"]["messages"][1]["content"]
        system = rec["request"]["messages"][0]["content"]
        packet = json.loads(user)
        print("=" * 80)
        print(path.name, "finish:", choice.get("finish_reason"), "provider:", raw.get("provider"))
        print("in/out tokens:", rec["input_tokens"], rec["output_tokens"], "cost", rec["reported_cost_usd"])
        print("system chars", len(system), "user chars", len(user))
        sizes = {k: len(json.dumps(v, separators=(",", ":"))) for k, v in packet.items()}
        print("packet section bytes:", json.dumps(sizes))
        print("content chars", len(rec["raw_response"]), "reasoning chars", len(reasoning))
        print("commitment_candidates:", json.dumps(packet.get("commitment_candidates")))
        print("monitoring_signals:", packet.get("monitoring_signals"))
        print("CONTENT:", rec["raw_response"][:2500])
        if "--reasoning" in sys.argv:
            idx = reasoning.lower().find("commitment")
            print("REASONING (from first 'commitment'):", reasoning[max(0, idx - 200): idx + 3500])
            print("REASONING tail:", reasoning[-800:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
