"""DLC semantic analyzer (P50-02).

Publishes installed / observed_engagement / progression / UNKNOWN bands.
Insectoid map counts are wildlife/map evidence — never Anomaly progression.
"""

from __future__ import annotations

from enum import StrEnum

from rimplayer.intelligence.models.dlc import (
    AnomalyDossier,
    BiotechDossier,
    DlcId,
    DlcSurfaces,
    IdeologyDossier,
    ProgressionPosture,
    RoyaltyDossier,
)


class DlcSemanticBand(StrEnum):
    """P50-02 DLC semantic layers."""

    INSTALLED = "installed"
    OBSERVED_ENGAGEMENT = "observed_engagement"
    PROGRESSION = "progression"
    UNKNOWN = "UNKNOWN"


def _install_band(installed: bool | None) -> DlcSemanticBand:
    if installed is True:
        return DlcSemanticBand.INSTALLED
    if installed is False:
        return DlcSemanticBand.UNKNOWN  # absent ≠ progression unknown; treat as not engaged
    return DlcSemanticBand.UNKNOWN


def ideology_semantics(dossier: IdeologyDossier) -> dict[str, object]:
    installed = _install_band(dossier.dlc_installed)
    engagement = DlcSemanticBand.UNKNOWN
    if dossier.ideoligion or dossier.memes or dossier.roles or dossier.rituals:
        engagement = DlcSemanticBand.OBSERVED_ENGAGEMENT
    progression = DlcSemanticBand.UNKNOWN
    if dossier.progression_posture != ProgressionPosture.DEFER and engagement is DlcSemanticBand.OBSERVED_ENGAGEMENT:
        progression = DlcSemanticBand.PROGRESSION
    return {
        "dlc": DlcId.IDEOLOGY.value,
        "installed": dossier.dlc_installed,
        "bands": {
            "installed": installed.value if dossier.dlc_installed is True else DlcSemanticBand.UNKNOWN.value,
            "observed_engagement": engagement.value,
            "progression": progression.value,
        },
        "notes": list(dossier.notes),
    }


def royalty_semantics(dossier: RoyaltyDossier) -> dict[str, object]:
    engagement = DlcSemanticBand.UNKNOWN
    if dossier.titles or dossier.honor is not None or dossier.psylinks or dossier.psycasts:
        engagement = DlcSemanticBand.OBSERVED_ENGAGEMENT
    progression = DlcSemanticBand.UNKNOWN
    if dossier.progression_posture != ProgressionPosture.DEFER and engagement is DlcSemanticBand.OBSERVED_ENGAGEMENT:
        progression = DlcSemanticBand.PROGRESSION
    return {
        "dlc": DlcId.ROYALTY.value,
        "installed": dossier.dlc_installed,
        "bands": {
            "installed": (
                DlcSemanticBand.INSTALLED.value
                if dossier.dlc_installed is True
                else DlcSemanticBand.UNKNOWN.value
            ),
            "observed_engagement": engagement.value,
            "progression": progression.value,
        },
        "notes": list(dossier.notes),
    }


def biotech_semantics(dossier: BiotechDossier) -> dict[str, object]:
    engagement = DlcSemanticBand.UNKNOWN
    if (
        dossier.mechanitor is True
        or dossier.genes
        or dossier.xenotypes
        or dossier.mechs
        or dossier.children_count is not None
    ):
        engagement = DlcSemanticBand.OBSERVED_ENGAGEMENT
    progression = DlcSemanticBand.UNKNOWN
    if dossier.progression_posture != ProgressionPosture.DEFER and engagement is DlcSemanticBand.OBSERVED_ENGAGEMENT:
        progression = DlcSemanticBand.PROGRESSION
    return {
        "dlc": DlcId.BIOTECH.value,
        "installed": dossier.dlc_installed,
        "bands": {
            "installed": (
                DlcSemanticBand.INSTALLED.value
                if dossier.dlc_installed is True
                else DlcSemanticBand.UNKNOWN.value
            ),
            "observed_engagement": engagement.value,
            "progression": progression.value,
        },
        "notes": list(dossier.notes),
    }


def anomaly_semantics(dossier: AnomalyDossier) -> dict[str, object]:
    """Anomaly semantics without insectoid-as-progression proxy."""
    engagement = DlcSemanticBand.UNKNOWN
    # Real Anomaly engagement signals only — never insectoid_count.
    if (
        dossier.monolith_progression
        or dossier.entities
        or dossier.containment
        or dossier.research
        or dossier.rituals
        or dossier.anomaly_hediff_def_names
    ):
        engagement = DlcSemanticBand.OBSERVED_ENGAGEMENT
    progression = DlcSemanticBand.UNKNOWN
    if dossier.monolith_progression or (
        dossier.progression_posture != ProgressionPosture.DEFER
        and engagement is DlcSemanticBand.OBSERVED_ENGAGEMENT
    ):
        progression = DlcSemanticBand.PROGRESSION
    notes = [
        n
        for n in dossier.notes
        if "insectoid" not in n.lower() or "not monolith" in n.lower() or "not anomaly" in n.lower()
    ]
    notes.append(
        "insectoid_count is map wildlife/combat warning evidence — not Anomaly engagement "
        "(P50-02 removed insectoid-as-Anomaly proxy)."
    )
    return {
        "dlc": DlcId.ANOMALY.value,
        "installed": dossier.dlc_installed,
        "bands": {
            "installed": (
                DlcSemanticBand.INSTALLED.value
                if dossier.dlc_installed is True
                else DlcSemanticBand.UNKNOWN.value
            ),
            "observed_engagement": engagement.value,
            "progression": progression.value,
        },
        "insectoid_count_ignored_for_anomaly": True,
        "insectoid_count_observed": dossier.insectoid_count,
        "notes": notes,
    }


def analyze_dlc_semantics(surfaces: DlcSurfaces) -> dict[str, object]:
    """Full DLC semantic summary for planners."""
    return {
        "auto_progress_disabled": surfaces.auto_progress_disabled,
        "observation_tick": surfaces.observation_tick,
        "by_dlc": {
            DlcId.IDEOLOGY.value: ideology_semantics(surfaces.ideology),
            DlcId.ROYALTY.value: royalty_semantics(surfaces.royalty),
            DlcId.BIOTECH.value: biotech_semantics(surfaces.biotech),
            DlcId.ANOMALY.value: anomaly_semantics(surfaces.anomaly),
        },
        "installs": [
            {
                "dlc": row.dlc.value,
                "package_id": row.package_id,
                "installed": row.installed,
            }
            for row in surfaces.installs
        ],
    }
