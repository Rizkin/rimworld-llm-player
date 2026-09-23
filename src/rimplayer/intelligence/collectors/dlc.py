"""DLC surface collector (WAVE 1 / Agent I).

Read-only: consumes already-observed mods/list payloads and ColonyState
derived insectoid_count. Never calls RIMAPI, never imports ActionExecutor,
never invents ideology/royalty/gene/anomaly progression fields.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance, ProvenanceMap
from rimplayer.intelligence.models.dlc import (
    AnomalyDossier,
    BiotechDossier,
    DlcId,
    DlcInstallStatus,
    DlcSurfaces,
    IdeologyDossier,
    ProgressionPosture,
    RoyaltyDossier,
)
from rimplayer.state import ColonyState, insectoids_from_creatures

# Official Ludeon DLC package IDs observed on live mods/list (artifacts/rimapi_live/mods.json).
DLC_PACKAGE_IDS: dict[str, DlcId] = {
    "ludeon.rimworld.royalty": DlcId.ROYALTY,
    "ludeon.rimworld.ideology": DlcId.IDEOLOGY,
    "ludeon.rimworld.biotech": DlcId.BIOTECH,
    "ludeon.rimworld.anomaly": DlcId.ANOMALY,
}

_NOT_EXPOSED_NOTE = (
    "RIMAPI has no ideology/royalty/biotech/anomaly GET surface in the verified "
    "endpoint dump; detail fields remain UNKNOWN (matrix NOT_EXPOSED)."
)
_INSECTOID_NOTE = (
    "insectoid_count is a creatures/summary map proxy only — not monolith/study/"
    "containment progression (matrix #120)."
)
_MECHANITOR_NOTE = (
    "Mechanitor/mechs have no dedicated GET; incidental creatures/buildings probe "
    "still required (matrix #117 NEEDS_PROBE)."
)


def _as_mod_rows(mods: object | None) -> list[dict[str, Any]] | None:
    """Normalize mods/list payload to row dicts, or None when absent/unusable."""
    if mods is None:
        return None
    if isinstance(mods, list):
        return [row for row in mods if isinstance(row, dict)]
    if isinstance(mods, dict):
        for key in ("mods", "items", "data", "list"):
            nested = mods.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        # Single mod object is not a list — treat as unknown list shape.
        return None
    return None


def _package_ids(rows: list[dict[str, Any]]) -> set[str]:
    found: set[str] = set()
    for row in rows:
        raw = row.get("package_id") or row.get("packageId") or row.get("id")
        if isinstance(raw, str) and raw.strip():
            found.add(raw.strip().lower())
    return found


def _install_statuses(mods: object | None) -> tuple[list[DlcInstallStatus], bool]:
    """Return (installs, mods_payload_present)."""
    rows = _as_mod_rows(mods)
    installs: list[DlcInstallStatus] = []
    if rows is None:
        for package_id, dlc in DLC_PACKAGE_IDS.items():
            installs.append(
                DlcInstallStatus(
                    dlc=dlc,
                    package_id=package_id,
                    installed=None,
                    provenance=FieldProvenance.UNKNOWN,
                    availability=AvailabilityStatus.UNKNOWN,
                )
            )
        return installs, False

    present = _package_ids(rows)
    for package_id, dlc in DLC_PACKAGE_IDS.items():
        installed = package_id in present
        installs.append(
            DlcInstallStatus(
                dlc=dlc,
                package_id=package_id,
                installed=installed,
                provenance=FieldProvenance.OBSERVED,
                availability=AvailabilityStatus.AVAILABLE,
            )
        )
    return installs, True


def _installed_map(installs: list[DlcInstallStatus]) -> dict[DlcId, bool | None]:
    return {row.dlc: row.installed for row in installs}


def _detail_provenance(*names: str) -> ProvenanceMap:
    return ProvenanceMap(fields={name: FieldProvenance.NOT_EXPOSED for name in names})


def _ideology_dossier(
    *,
    installed: bool | None,
    tick: int | None,
) -> IdeologyDossier:
    notes = [_NOT_EXPOSED_NOTE]
    if installed is True:
        notes.append(
            "Ideology DLC installed on mods/list, but ideoligion/memes/precepts/"
            "roles/rituals are NOT_EXPOSED — not invented from install flag."
        )
    elif installed is False:
        notes.append("Ideology package absent from mods/list.")
    return IdeologyDossier(
        dlc_installed=installed,
        ideoligion=None,
        memes=None,
        precepts=None,
        roles=None,
        rituals=None,
        certainty=None,
        preferred_xenotype=None,
        requirements=None,
        constraints=[],
        role_opportunities=[],
        ritual_opportunities=[],
        ritual_cooldown_ticks=None,
        progression_posture=ProgressionPosture.DEFER,
        availability=AvailabilityStatus.NOT_EXPOSED,
        provenance=_detail_provenance(
            "ideoligion",
            "memes",
            "precepts",
            "roles",
            "rituals",
            "certainty",
            "preferred_xenotype",
            "requirements",
            "ritual_cooldown_ticks",
        ),
        notes=notes,
        observation_tick=tick,
    )


def _royalty_dossier(*, installed: bool | None, tick: int | None) -> RoyaltyDossier:
    notes = [_NOT_EXPOSED_NOTE]
    if installed is True:
        notes.append(
            "Royalty DLC installed, but titles/honor/psycasts remain NOT_EXPOSED."
        )
    return RoyaltyDossier(
        dlc_installed=installed,
        titles=None,
        honor=None,
        permits=None,
        psylinks=None,
        psycasts=None,
        empire_relation=None,
        throne_requirements=None,
        progression_posture=ProgressionPosture.DEFER,
        availability=AvailabilityStatus.NOT_EXPOSED,
        provenance=_detail_provenance(
            "titles",
            "honor",
            "permits",
            "psylinks",
            "psycasts",
            "empire_relation",
            "throne_requirements",
        ),
        notes=notes,
        observation_tick=tick,
    )


def _biotech_dossier(*, installed: bool | None, tick: int | None) -> BiotechDossier:
    notes = [_NOT_EXPOSED_NOTE, _MECHANITOR_NOTE]
    if installed is True:
        notes.append(
            "Biotech DLC installed; genes/xenotypes/pollution stay NOT_EXPOSED."
        )
    return BiotechDossier(
        dlc_installed=installed,
        mechanitor=None,
        mechs=None,
        bandwidth=None,
        genes=None,
        xenotypes=None,
        children_count=None,
        pollution=None,
        waste=None,
        progression_posture=ProgressionPosture.DEFER,
        availability=AvailabilityStatus.NOT_EXPOSED,
        mechanitor_availability=AvailabilityStatus.NEEDS_PROBE,
        provenance=_detail_provenance(
            "genes",
            "xenotypes",
            "pollution",
            "waste",
            "bandwidth",
        ),
        notes=notes,
        observation_tick=tick,
    )


def _anomaly_dossier(
    *,
    installed: bool | None,
    insectoid_count: int | None,
    tick: int | None,
) -> AnomalyDossier:
    notes = [_NOT_EXPOSED_NOTE, _INSECTOID_NOTE]
    provenance = _detail_provenance(
        "monolith_progression",
        "entities",
        "containment",
        "research",
        "rituals",
        "escape_risk",
    )
    insectoid_availability = AvailabilityStatus.UNKNOWN
    if insectoid_count is not None:
        provenance.set("insectoid_count", FieldProvenance.OBSERVED)
        insectoid_availability = AvailabilityStatus.PARTIAL
        notes.append(f"Observed insectoid_count={insectoid_count} (proxy only).")
    else:
        provenance.set("insectoid_count", FieldProvenance.UNKNOWN)

    provenance.set("anomaly_hediff_def_names", FieldProvenance.NEEDS_PROBE)

    if installed is True:
        notes.append(
            "Anomaly DLC installed; monolith/containment/research remain NOT_EXPOSED."
        )

    return AnomalyDossier(
        dlc_installed=installed,
        monolith_progression=None,
        entities=None,
        containment=None,
        research=None,
        rituals=None,
        escape_risk=None,
        insectoid_count=insectoid_count,
        anomaly_hediff_def_names=None,
        progression_posture=ProgressionPosture.DEFER,
        availability=AvailabilityStatus.NOT_EXPOSED,
        insectoid_availability=insectoid_availability,
        hediff_probe_availability=AvailabilityStatus.NEEDS_PROBE,
        provenance=provenance,
        notes=notes,
        observation_tick=tick,
    )


def collect_dlc_surfaces(
    *,
    mods: object | None = None,
    insectoid_count: int | None = None,
    creatures_summary: object | None = None,
    observation_tick: int | None = None,
) -> DlcSurfaces:
    """Build DLC dossiers from optional mods/list + insectoid evidence.

    Passing ``creatures_summary`` uses ``insectoids_from_creatures`` when
    ``insectoid_count`` is omitted. Missing mods → install flags UNKNOWN.
    """
    installs, mods_present = _install_statuses(mods)
    by_dlc = _installed_map(installs)

    count = insectoid_count
    if count is None and creatures_summary is not None:
        count = insectoids_from_creatures(creatures_summary)

    surfaces = DlcSurfaces(
        installs=installs,
        ideology=_ideology_dossier(
            installed=by_dlc.get(DlcId.IDEOLOGY), tick=observation_tick
        ),
        royalty=_royalty_dossier(
            installed=by_dlc.get(DlcId.ROYALTY), tick=observation_tick
        ),
        biotech=_biotech_dossier(
            installed=by_dlc.get(DlcId.BIOTECH), tick=observation_tick
        ),
        anomaly=_anomaly_dossier(
            installed=by_dlc.get(DlcId.ANOMALY),
            insectoid_count=count,
            tick=observation_tick,
        ),
        auto_progress_disabled=True,
        observation_tick=observation_tick,
        notes=[],
    )
    if not mods_present:
        surfaces.notes.append(
            "mods/list not supplied — DLC install flags UNKNOWN "
            "(SCR: Observer STARTUP_ONCE poll)."
        )
    surfaces.notes.append("I105: auto DLC progression disabled on intelligence surfaces.")
    return surfaces


def collect_dlc_from_state(
    state: ColonyState,
    *,
    mods: object | None = None,
) -> DlcSurfaces:
    """Collect from ColonyState derived metrics + optional external mods payload.

    ColonyState does not currently carry mods/list (SHARED_CHANGE_REQUEST).
    """
    tick = state.observation.observed_game_tick or state.game_tick or None
    insectoid: int | None = None
    # derived.insectoid_count defaults to 0; treat as observed when strategic
    # creatures poll has run (raw_strategic key present) or count > 0.
    raw = state.raw_strategic or {}
    creatures = raw.get("/api/v1/map/creatures/summary")
    if creatures is not None:
        insectoid = insectoids_from_creatures(creatures)
    elif state.derived.insectoid_count > 0:
        insectoid = int(state.derived.insectoid_count)

    return collect_dlc_surfaces(
        mods=mods,
        insectoid_count=insectoid,
        observation_tick=tick if isinstance(tick, int) else None,
    )
