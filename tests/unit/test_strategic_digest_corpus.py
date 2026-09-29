"""Phase 4 frozen live-snapshot fixture: budget, critical recall, determinism, golden digest hashes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from rimplayer.digest import DIGEST_BYTE_BUDGET, DigestInputs, build_strategic_digest
from rimplayer.digest.recall import critical_facts, digest_recall

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "digest_corpus_v1.json"
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"].split("/")[-1] for c in CASES])
def test_fixture_case(case: dict[str, Any]) -> None:
    inputs = DigestInputs.model_validate(case["inputs"])
    digest = build_strategic_digest(inputs)
    assert digest.packet_bytes() <= DIGEST_BYTE_BUDGET
    facts = critical_facts(inputs)
    assert sorted(facts) == case["facts"]
    recall = digest_recall(digest, facts)
    assert all(recall.values()), {k: v for k, v in recall.items() if not v}
    if case["packet"] is not None:
        packet_hits = sum(case["packet"]["recall"].values())
        assert sum(recall.values()) >= packet_hits
        assert digest.packet_bytes() < case["packet"]["user_bytes"]
    assert digest.digest_hash() == case["digest_sha256"]


def test_fixture_covers_every_safety_family() -> None:
    families = {f for case in CASES for f in case["facts"] if not f.startswith("ALERT:")}
    assert {"FIRE", "DIALOG", "STARVATION", "TEMPERATURE", "MEDICAL", "DOWNED", "HOSTILES"} <= families
    assert {"FOOD_CRITICAL", "COMMITMENTS_OPEN"} <= families
    assert sum(1 for c in CASES if c["kind"] == "council_cycle") >= 3


def test_fixture_digest_has_no_raw_ids() -> None:
    for case in CASES:
        inputs = DigestInputs.model_validate(case["inputs"])
        blob = build_strategic_digest(inputs).packet_json()
        assert "/api/" not in blob
        assert "thing_id" not in blob and "pawn_id" not in blob
