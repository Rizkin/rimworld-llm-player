"""Read-only COLONY_SYSTEMS collectors (matrix #80–#95; economy slices via economy.py).

Ingests already-observed ColonyState only. Never calls RIMAPI or ActionExecutor.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.colony_systems import (
    AnimalsSystemSlice,
    ApparelStoresSlice,
    ColonySystemsDossier,
    DrugsSlice,
    HousingSlice,
    MoodSlice,
    PolicyIdsSlice,
    ResearchSlice,
    RoomsSlice,
    SchedulesSlice,
    TemperatureSlice,
)
from rimplayer.intelligence.models.common import FieldProvenance, ProvenancedFloat, ProvenancedInt, ProvenancedStr
from rimplayer.state import ColonyState


def _pf(
    value: float | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedFloat:
    return ProvenancedFloat(value=value, provenance=provenance, source_path=source_path)


def _pi(
    value: int | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedInt:
    return ProvenancedInt(value=value, provenance=provenance, source_path=source_path)


def _ps(
    value: str | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedStr:
    return ProvenancedStr(value=value, provenance=provenance, source_path=source_path)


def _as_float(raw: object) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return None
    return None


def _mood_from_pawn(pawn: dict[str, Any]) -> float | None:
    for key in ("mood", "mood_level", "Mood"):
        if key in pawn:
            value = _as_float(pawn.get(key))
            if value is not None:
                return value
    needs = pawn.get("needs")
    if isinstance(needs, dict):
        for key in ("mood", "Mood"):
            if key in needs:
                value = _as_float(needs.get(key))
                if value is not None:
                    return value
        mood_obj = needs.get("mood")
        if isinstance(mood_obj, dict):
            return _as_float(mood_obj.get("level") or mood_obj.get("curLevel") or mood_obj.get("value"))
    return None


def _break_risk_alerts(state: ColonyState) -> int:
    count = 0
    for alert in state.alerts or []:
        if not isinstance(alert, dict):
            continue
        label = str(alert.get("label") or "").lower()
        kind = str(alert.get("kind") or alert.get("alert_kind") or "").lower()
        if "break" in label or "mental" in label or "break_risk" in kind or "break" in kind:
            count += 1
    return count


def _outdoor_temp(state: ColonyState) -> tuple[float | None, FieldProvenance, str]:
    weather = state.weather if isinstance(state.weather, dict) else {}
    for key in ("temperature", "outdoor_temp", "outdoor_temperature", "outdoorTemp"):
        if key not in weather:
            continue
        value = _as_float(weather.get(key))
        if value is not None:
            return value, FieldProvenance.OBSERVED, f"weather.{key}"
    return None, FieldProvenance.UNKNOWN, "weather.temperature"


def _research_project(research: dict[str, Any]) -> tuple[str | None, FieldProvenance, str]:
    current = research.get("current")
    if isinstance(current, str) and current.strip():
        return current.strip(), FieldProvenance.OBSERVED, "research.current"
    if isinstance(current, dict):
        for key in ("name", "def_name", "label", "project"):
            text = current.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip(), FieldProvenance.OBSERVED, f"research.current.{key}"
    progress = research.get("progress")
    if isinstance(progress, dict):
        for key in ("name", "def_name", "label", "project"):
            text = progress.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip(), FieldProvenance.OBSERVED, f"research.progress.{key}"
    project = research.get("project")
    if isinstance(project, str) and project.strip():
        return project.strip(), FieldProvenance.OBSERVED, "research.project"
    return None, FieldProvenance.UNKNOWN, "research.current"


def _research_progress(research: dict[str, Any]) -> tuple[float | None, FieldProvenance, str]:
    progress = research.get("progress")
    if isinstance(progress, (int, float)) and not isinstance(progress, bool):
        return float(progress), FieldProvenance.OBSERVED, "research.progress"
    if isinstance(progress, dict):
        for key in ("progress", "percent", "fraction", "finishedPercent", "progress_pct"):
            if key not in progress:
                continue
            value = _as_float(progress.get(key))
            if value is not None:
                return value, FieldProvenance.OBSERVED, f"research.progress.{key}"
    return None, FieldProvenance.UNKNOWN, "research.progress"


def _finished_research_count(research: dict[str, Any]) -> tuple[int | None, FieldProvenance, str]:
    finished = research.get("finished") or research.get("finished_projects")
    if isinstance(finished, list):
        return len(finished), FieldProvenance.OBSERVED, "research.finished"
    if isinstance(finished, int):
        return finished, FieldProvenance.OBSERVED, "research.finished"
    return None, FieldProvenance.UNKNOWN, "research.finished"


def _policy_ids(state: ColonyState) -> PolicyIdsSlice:
    food_ids: set[int] = set()
    med_ids: set[int] = set()
    hostility: set[str] = set()
    seen = False
    for pawn in state.pawns or []:
        if not isinstance(pawn, dict):
            continue
        info = pawn.get("policies_info") or pawn.get("policies")
        if not isinstance(info, dict):
            continue
        seen = True
        fid = info.get("food_policy_id")
        mid = info.get("medical_policy_id")
        host = info.get("hostility_response")
        if isinstance(fid, int):
            food_ids.add(fid)
        if isinstance(mid, int):
            med_ids.add(mid)
        if isinstance(host, str) and host.strip():
            hostility.add(host.strip())
    return PolicyIdsSlice(
        food_policy_ids=sorted(food_ids),
        medical_policy_ids=sorted(med_ids),
        hostility_responses=sorted(hostility),
        provenance=FieldProvenance.OBSERVED if seen else FieldProvenance.UNKNOWN,
    )


def _animals(state: ColonyState) -> AnimalsSystemSlice:
    raw = state.raw_strategic.get("/api/v1/map/animals")
    if not isinstance(raw, list):
        return AnimalsSystemSlice(
            owned_animal_count=_pi(None, FieldProvenance.UNKNOWN, "/api/v1/map/animals"),
            total_animal_rows=_pi(None, FieldProvenance.UNKNOWN, "/api/v1/map/animals"),
            notes=["map/animals absent from snapshot; owned-economy details owned by Agent D."],
        )
    total = 0
    owned = 0
    for row in raw:
        if not isinstance(row, dict):
            continue
        total += 1
        if row.get("faction") in {"PlayerColony", "Colony", "player"} or row.get(
            "is_tame"
        ) is True or row.get("tamed") is True:
            owned += 1
        elif row.get("faction_id") == 0 or row.get("is_colony_animal") is True:
            owned += 1
    return AnimalsSystemSlice(
        owned_animal_count=_pi(owned, FieldProvenance.DERIVED, "map/animals owned flags"),
        total_animal_rows=_pi(total, FieldProvenance.OBSERVED, "/api/v1/map/animals"),
        notes=["Food-burden / AnimalEconomyDossier deferred to Agent D wildlife package."],
    )


def _apparel_count(state: ColonyState) -> ApparelStoresSlice:
    things = state.things
    if things is None:
        return ApparelStoresSlice(
            apparel_thing_count=_pi(None, FieldProvenance.UNKNOWN, "map/things"),
            notes=["things absent; outfits GET unprobed (matrix #91)."],
        )
    count = 0
    for row in things:
        if not isinstance(row, dict):
            continue
        cats = row.get("categories")
        if isinstance(cats, list) and any("apparel" in str(c).lower() for c in cats):
            count += 1
            continue
        def_name = str(row.get("def_name") or row.get("def") or "").lower()
        # Do not invent apparel DefNames — only count explicit Apparel category.
        if "apparel" in def_name:
            count += 1
    return ApparelStoresSlice(
        apparel_thing_count=_pi(count, FieldProvenance.DERIVED, "things[categories*=Apparel]"),
        notes=["Outfits endpoint not polled; DefName guessing avoided."],
    )


def collect_colony_systems(state: ColonyState) -> ColonySystemsDossier:
    """Build ColonySystemsDossier from an already-observed ColonyState snapshot."""
    tick = int(state.game_tick or 0)
    degraded: list[str] = []
    derived = state.derived

    moods: list[float] = []
    for pawn in state.living():
        value = _mood_from_pawn(pawn)
        if value is not None:
            moods.append(value)
    avg = sum(moods) / len(moods) if moods else None
    mood = MoodSlice(
        average_mood=_pf(
            avg,
            FieldProvenance.DERIVED if moods else FieldProvenance.UNKNOWN,
            "colonists[].mood aggregate",
        ),
        mood_sample_count=_pi(
            len(moods) if moods else None,
            FieldProvenance.DERIVED if moods else FieldProvenance.UNKNOWN,
            "colonists with mood field",
        ),
        break_risk_alert_count=_pi(
            _break_risk_alerts(state),
            FieldProvenance.DERIVED,
            "alerts break/mental",
        ),
        notes=["No separate colony mood endpoint (matrix #82 PARTIAL)."],
    )
    if not moods:
        degraded.append("MOOD_UNKNOWN")

    housing = HousingSlice(
        bed_capacity=_pi(int(derived.bed_capacity), FieldProvenance.DERIVED, "derived.bed_capacity"),
        shelter_capacity=_pi(
            int(derived.shelter_capacity), FieldProvenance.DERIVED, "derived.shelter_capacity"
        ),
        living_colonists=_pi(
            int(derived.living_colonists), FieldProvenance.DERIVED, "derived.living_colonists"
        ),
    )

    temp_value, temp_prov, temp_path = _outdoor_temp(state)
    temperature = TemperatureSlice(
        outdoor_temperature=_pf(temp_value, temp_prov, temp_path),
        temperature_emergency=bool(derived.temperature_emergency),
        temperature_emergency_provenance=FieldProvenance.DERIVED,
        notes=["temperature_emergency thresholds from compute_derived (state.py)."],
    )
    if temp_value is None:
        degraded.append("TEMPERATURE_UNKNOWN")

    research_payload = state.research if isinstance(state.research, dict) else {}
    proj, proj_prov, proj_path = _research_project(research_payload)
    prog, prog_prov, prog_path = _research_progress(research_payload)
    fin, fin_prov, fin_path = _finished_research_count(research_payload)
    research = ResearchSlice(
        current_project=_ps(proj, proj_prov, proj_path),
        progress=_pf(prog, prog_prov, prog_path),
        finished_count=_pi(fin, fin_prov, fin_path),
    )
    if not research_payload:
        degraded.append("RESEARCH_PAYLOAD_ABSENT")

    indoor = 0
    for room in state.rooms or []:
        if not isinstance(room, dict):
            continue
        if room.get("is_outdoors") is False:
            indoor += 1
        elif room.get("is_outdoors") is None and int(room.get("cells_count") or 0) > 0:
            if room.get("is_doorway") is not True:
                indoor += 1
    rooms_present = bool(state.rooms)
    rooms = RoomsSlice(
        room_count=_pi(
            len(state.rooms) if rooms_present else None,
            FieldProvenance.OBSERVED if rooms_present else FieldProvenance.UNKNOWN,
            "map/rooms",
        ),
        indoor_room_count=_pi(
            indoor if rooms_present else None,
            FieldProvenance.DERIVED if rooms_present else FieldProvenance.UNKNOWN,
            "rooms[!is_outdoors]",
        ),
    )

    return ColonySystemsDossier(
        observation_tick=tick,
        mood=mood,
        housing=housing,
        temperature=temperature,
        research=research,
        rooms=rooms,
        policies=_policy_ids(state),
        animals=_animals(state),
        apparel=_apparel_count(state),
        drugs=DrugsSlice(),
        schedules=SchedulesSlice(),
        degraded=degraded,
        notes=[
            "Food/medicine/power/production/storage/logistics live in EconomyDossier.",
            "Schedules/policies mutation is out of scope; IDs only.",
        ],
    )
