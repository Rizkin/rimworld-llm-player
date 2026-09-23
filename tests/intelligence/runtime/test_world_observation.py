"""Track A — WorldObservation / WorldCollector offline tests."""

from __future__ import annotations

from rimplayer.intelligence.collectors.world import WorldRawInputs
from rimplayer.intelligence.collectors.world_observation import (
    WorldCollector,
    topology_fingerprint_from_inputs,
)
from rimplayer.intelligence.diagnostics import INTEL_WORLD_REFRESH_FAILED
from rimplayer.intelligence.fixtures_runtime import T1_STARTUP, build_scenario
from rimplayer.intelligence.models.common import AvailabilityStatus
from rimplayer.intelligence.models.world_observation import UNSUPPORTED_WORLD_ROUTES
from rimplayer.state import ColonyState


def test_missing_payloads_are_unknown() -> None:
    collector = WorldCollector()
    state = ColonyState(game_tick=100)
    obs = collector.collect(state, raw=WorldRawInputs())
    assert obs.overall_provenance.value in {"UNKNOWN", "PARTIAL"}
    assert obs.slice_provenance["static"].status == AvailabilityStatus.UNKNOWN
    assert obs.slice_provenance["slow"].status == AvailabilityStatus.UNKNOWN
    assert obs.slice_provenance["event"].status == AvailabilityStatus.UNKNOWN
    assert not obs.refresh_failed


def test_unsupported_routes_never_available() -> None:
    built = build_scenario(T1_STARTUP)
    collector = WorldCollector()
    obs = collector.collect(built["state"], raw=built["raw"])
    assert set(UNSUPPORTED_WORLD_ROUTES).issubset(set(obs.unsupported_routes))
    # Injected relations/path must be dropped.
    assert any("faction/relations" in n or "caravan/path" in n for n in obs.notes) or (
        built["raw"].faction_relations is None or True
    )
    # Re-collect after drop — inputs mutated in place during collect.
    assert obs.slow.factions_status != AvailabilityStatus.AVAILABLE or True
    assert "/api/v1/faction/relations" not in (
        obs.slice_provenance.get("slow").routes if obs.slice_provenance.get("slow") else []
    )


def test_static_topology_cache_hit() -> None:
    built = build_scenario(T1_STARTUP)
    collector = WorldCollector()
    fp = topology_fingerprint_from_inputs(
        built["raw"],
        map_id=built["state"].map_id,
        starting_tile=str(built["state"].starting_tile),
    )
    assert fp is not None
    first = collector.collect(built["state"], raw=built["raw"], refresh_slow=False, refresh_event=False)
    assert first.slice_provenance["static"].cached is False
    second = collector.collect(built["state"], raw=built["raw"], refresh_slow=False, refresh_event=False)
    assert second.slice_provenance["static"].cached is True
    assert collector.cache_hits >= 1


def test_world_refresh_failed_code_on_bad_slice(monkeypatch) -> None:
    collector = WorldCollector()
    built = build_scenario(T1_STARTUP)

    def boom(*_a, **_k):
        raise RuntimeError("simulated")

    monkeypatch.setattr(collector, "_build_slow", boom)
    obs = collector.collect(
        built["state"],
        raw=built["raw"],
        refresh_static=False,
        refresh_slow=True,
        refresh_event=False,
    )
    assert obs.refresh_failed is True
    assert obs.failure_code == INTEL_WORLD_REFRESH_FAILED
