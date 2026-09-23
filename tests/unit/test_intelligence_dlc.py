"""Focused tests for WAVE 1 Agent I DLC surfaces (P50-02 updated).

Assert NOT_EXPOSED fields stay null, installs observe mods/list only,
insectoid_count is NOT an Anomaly engagement proxy, progression posture
defaults to DEFER, and auto_progress stays disabled (I105).
"""

from __future__ import annotations

import ast
from pathlib import Path

from rimplayer.intelligence.analyzers.dlc import analyze_dlc_semantics
from rimplayer.intelligence.collectors.dlc import (
    collect_dlc_from_state,
    collect_dlc_surfaces,
)
from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance
from rimplayer.intelligence.models.dlc import ProgressionPosture
from rimplayer.state import ColonyState, DerivedMetrics, ObservationProvenance

ROOT = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "intelligence"

LIVE_MODS_FIXTURE = [
    {"name": "Core", "package_id": "ludeon.rimworld"},
    {"name": "Royalty", "package_id": "ludeon.rimworld.royalty"},
    {"name": "Ideology", "package_id": "ludeon.rimworld.ideology"},
    {"name": "Biotech", "package_id": "ludeon.rimworld.biotech"},
    {"name": "Anomaly", "package_id": "ludeon.rimworld.anomaly"},
]


def test_missing_mods_installs_unknown_and_details_not_exposed() -> None:
    surfaces = collect_dlc_surfaces()
    assert surfaces.auto_progress_disabled is True
    assert all(row.installed is None for row in surfaces.installs)
    assert all(row.provenance is FieldProvenance.UNKNOWN for row in surfaces.installs)
    assert surfaces.ideology.ideoligion is None
    assert surfaces.ideology.memes is None
    assert surfaces.ideology.precepts is None
    assert surfaces.ideology.availability is AvailabilityStatus.NOT_EXPOSED
    assert surfaces.royalty.titles is None
    assert surfaces.biotech.genes is None
    assert surfaces.biotech.pollution is None
    assert surfaces.anomaly.monolith_progression is None
    assert surfaces.anomaly.containment is None
    assert surfaces.ideology.progression_posture is ProgressionPosture.DEFER
    assert surfaces.royalty.progression_posture is ProgressionPosture.DEFER
    assert surfaces.biotech.progression_posture is ProgressionPosture.DEFER
    assert surfaces.anomaly.progression_posture is ProgressionPosture.DEFER


def test_mods_list_marks_installs_observed_without_inventing_details() -> None:
    surfaces = collect_dlc_surfaces(mods=LIVE_MODS_FIXTURE, observation_tick=100)
    by_dlc = {row.dlc.value: row for row in surfaces.installs}
    assert by_dlc["Ideology"].installed is True
    assert by_dlc["Royalty"].installed is True
    assert by_dlc["Biotech"].installed is True
    assert by_dlc["Anomaly"].installed is True
    assert by_dlc["Ideology"].provenance is FieldProvenance.OBSERVED
    # Install flag must not invent ideology wiki fields.
    assert surfaces.ideology.dlc_installed is True
    assert surfaces.ideology.ideoligion is None
    assert surfaces.ideology.memes is None
    assert surfaces.ideology.constraints == []
    assert surfaces.ideology.role_opportunities == []
    assert surfaces.ideology.ritual_opportunities == []
    assert surfaces.ideology.provenance.get("memes") is FieldProvenance.NOT_EXPOSED
    assert surfaces.royalty.honor is None
    assert surfaces.royalty.psycasts is None
    assert surfaces.biotech.xenotypes is None
    assert surfaces.biotech.mechanitor is None
    assert surfaces.biotech.mechanitor_availability is AvailabilityStatus.NEEDS_PROBE
    assert surfaces.observation_tick == 100


def test_partial_mods_list_absent_dlc_false() -> None:
    surfaces = collect_dlc_surfaces(
        mods=[{"package_id": "ludeon.rimworld"}, {"package_id": "ludeon.rimworld.royalty"}]
    )
    by_dlc = {row.dlc.value: row.installed for row in surfaces.installs}
    assert by_dlc["Royalty"] is True
    assert by_dlc["Ideology"] is False
    assert by_dlc["Biotech"] is False
    assert by_dlc["Anomaly"] is False
    assert surfaces.ideology.dlc_installed is False


def test_insectoid_count_not_anomaly_proxy() -> None:
    """P50-02: insectoids are ignored for Anomaly engagement/progression."""
    surfaces = collect_dlc_surfaces(
        mods=LIVE_MODS_FIXTURE,
        insectoid_count=3,
    )
    assert surfaces.anomaly.insectoid_count is None
    assert surfaces.anomaly.provenance.get("insectoid_count") is FieldProvenance.NOT_EXPOSED
    assert surfaces.anomaly.insectoid_availability is AvailabilityStatus.NOT_EXPOSED
    assert surfaces.anomaly.monolith_progression is None
    assert surfaces.anomaly.containment is None
    assert surfaces.anomaly.availability is AvailabilityStatus.NOT_EXPOSED
    assert any("not an Anomaly proxy" in note for note in surfaces.anomaly.notes)
    sem = analyze_dlc_semantics(surfaces)
    assert sem["by_dlc"]["Anomaly"]["insectoid_count_ignored_for_anomaly"] is True
    assert sem["by_dlc"]["Anomaly"]["bands"]["observed_engagement"] == "UNKNOWN"


def test_creatures_summary_does_not_feed_anomaly() -> None:
    surfaces = collect_dlc_surfaces(
        creatures_summary={"insectoids_count": 2, "enemies_count": 0}
    )
    assert surfaces.anomaly.insectoid_count is None


def test_collect_from_state_ignores_insectoid_derived() -> None:
    state = ColonyState(
        game_tick=50,
        derived=DerivedMetrics(insectoid_count=9),
        observation=ObservationProvenance(observed_game_tick=50, fresh=True),
        raw_strategic={
            "/api/v1/map/creatures/summary": {"insectoids_count": 4},
        },
    )
    surfaces = collect_dlc_from_state(state, mods=LIVE_MODS_FIXTURE)
    assert surfaces.anomaly.insectoid_count is None
    assert surfaces.observation_tick == 50
    assert surfaces.auto_progress_disabled is True


def test_dlc_modules_do_not_import_transport_or_executor() -> None:
    offenders: list[str] = []
    for path in (
        ROOT / "models" / "dlc.py",
        ROOT / "collectors" / "dlc.py",
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "transport" in alias.name or "executor" in alias.name:
                        offenders.append(f"{path.name}:{alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if "transport" in node.module or "executor" in node.module:
                    offenders.append(f"{path.name}:{node.module}")
                if node.module == "rimplayer" and any(
                    a.name in {"transport", "executor"} for a in node.names
                ):
                    offenders.append(f"{path.name}:rimplayer.{node.names}")
    assert offenders == []


def test_never_sets_focused_posture_without_exposed_data() -> None:
    surfaces = collect_dlc_surfaces(mods=LIVE_MODS_FIXTURE, insectoid_count=99)
    postures = [
        surfaces.ideology.progression_posture,
        surfaces.royalty.progression_posture,
        surfaces.biotech.progression_posture,
        surfaces.anomaly.progression_posture,
    ]
    assert postures == [ProgressionPosture.DEFER] * 4
