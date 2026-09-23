"""Track E — grand_brief_for / commander_brief_for adapters."""

from __future__ import annotations

from rimplayer.intelligence.adapters import (
    brief_identity_dict,
    check_freshness,
    commander_brief_for,
    grand_brief_for,
    snapshot_ref_from_parts,
)
from rimplayer.intelligence.analyzers.synthesis import synthesize
from rimplayer.intelligence.diagnostics import INTEL_STALE_FOR_PLANNER
from rimplayer.intelligence.fixtures_runtime import T1_STARTUP, build_scenario


def test_freshness_check() -> None:
    ok, code = check_freshness(intel_tick=100, planner_tick=200)
    assert ok and code is None
    bad, code2 = check_freshness(intel_tick=300, planner_tick=200)
    assert not bad and code2 == INTEL_STALE_FOR_PLANNER


def test_briefs_carry_ids_and_degraded() -> None:
    built = build_scenario(T1_STARTUP)
    synth = synthesize(built["bundle"])
    ref = snapshot_ref_from_parts(
        intelligence_snapshot_id="snap-abc",
        strategic_synthesis_id="synth-xyz",
        observation_tick=60_000,
        game_tick=60_000,
        bundle=built["bundle"],
        synthesis=synth,
        run_id="r1",
        timeline_id="tl1",
    )
    grand = grand_brief_for(ref, planner_tick=60_000)
    commander = commander_brief_for(ref, planner_tick=60_000)
    assert grand.intelligence_snapshot_id == "snap-abc"
    assert grand.strategic_synthesis_id == "synth-xyz"
    assert commander.intelligence_snapshot_id == "snap-abc"
    assert grand.freshness_ok is True
    assert isinstance(grand.degraded_domains, list)
    identity = brief_identity_dict(grand)
    assert identity["intelligence_snapshot_id"] == "snap-abc"

    stale = grand_brief_for(ref, planner_tick=1)
    assert stale.freshness_ok is False
    assert stale.freshness_code == INTEL_STALE_FOR_PLANNER
    assert stale.degraded is True
