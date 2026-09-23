"""Calendar / schedule / policy analyzers (H201–H211, H301–H307).

No storyteller prediction. Ritual NOT_EXPOSED. Schedules NEEDS_PROBE until
time-assignments live probe. Policies plan-only (IDs observed).
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.calendar import (
    DeadlineKind,
    GrowingCalendarSlice,
    HorizonBand,
    PolicyDossier,
    SchedulePlan,
    StrategicCalendar,
    UpcomingDeadline,
)
from rimplayer.intelligence.models.common import (
    AvailabilityStatus,
    FieldProvenance,
    ProvenancedInt,
    ProvenancedStr,
    SeverityBand,
)
from rimplayer.intelligence.models.construction import ConstructionMasterPlan, PortfolioBucket
from rimplayer.intelligence.models.world import GameContext, QuestDossier
from rimplayer.state import ColonyState


def _ps(
    value: str | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedStr:
    return ProvenancedStr(value=value, provenance=provenance, source_path=source_path)


def _pi(
    value: int | None,
    provenance: FieldProvenance,
    source_path: str | None = None,
) -> ProvenancedInt:
    return ProvenancedInt(value=value, provenance=provenance, source_path=source_path)


def _season_text(game: GameContext | None, state: ColonyState) -> tuple[str | None, FieldProvenance]:
    if game is not None and game.season:
        return game.season, FieldProvenance.OBSERVED
    # Do not invent season from day-of-year math.
    return None, FieldProvenance.PARTIAL if state.day is not None else FieldProvenance.UNKNOWN


def _outdoor_temp(state: ColonyState) -> tuple[float | None, FieldProvenance]:
    weather = state.weather if isinstance(state.weather, dict) else {}
    for key in ("temperature", "outdoor_temp", "OutdoorTemp"):
        if key in weather and weather.get(key) is not None:
            try:
                return float(weather[key]), FieldProvenance.OBSERVED
            except (TypeError, ValueError):
                continue
    return None, FieldProvenance.UNKNOWN


def _growing_text(state: ColonyState) -> tuple[str | None, FieldProvenance]:
    """Pull growing-season text only from observed farms / raw map payloads — never invent."""
    holders: list[tuple[object, str]] = [
        (state.farms, "farms"),
        (
            state.raw_strategic.get("/api/v1/map/info")
            if isinstance(state.raw_strategic, dict)
            else None,
            "raw_strategic.map/info",
        ),
        (
            state.raw_fast.get("/api/v1/map/info") if isinstance(state.raw_fast, dict) else None,
            "raw_fast.map/info",
        ),
    ]
    for holder, _path in holders:
        if not isinstance(holder, dict):
            continue
        for key in ("growing_season", "GrowingSeason", "grow_days", "growingSeason"):
            if key in holder and holder.get(key) is not None:
                text = str(holder.get(key)).strip()
                if text:
                    return text, FieldProvenance.OBSERVED
    return None, FieldProvenance.UNKNOWN


def _season_implies_winter(season: str | None) -> bool:
    if not season:
        return False
    s = season.lower()
    return any(tok in s for tok in ("winter", "fall", "autumn", "quadrum4", "decemb", "januar", "februar"))


def _season_implies_heat(season: str | None) -> bool:
    if not season:
        return False
    s = season.lower()
    return any(tok in s for tok in ("summer", "quadrum2", "june", "july", "august"))


def analyze_calendar(
    state: ColonyState,
    *,
    game_context: GameContext | None = None,
    construction: ConstructionMasterPlan | None = None,
    quests: list[QuestDossier] | None = None,
    observation_tick: int | None = None,
) -> StrategicCalendar:
    """Build StrategicCalendar + UpcomingDeadline list (no storyteller prediction)."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    notes: list[str] = [
        "Storyteller event/raid prediction FORBIDDEN (H301).",
        "Ritual calendar NOT_EXPOSED (matrix #113/#134).",
    ]
    deadlines: list[UpcomingDeadline] = []

    season, season_p = _season_text(game_context, state)
    day = int(state.day) if state.day is not None else (game_context.current_day if game_context else None)
    grow_text, grow_p = _growing_text(state)
    temp, temp_p = _outdoor_temp(state)

    growing = GrowingCalendarSlice(
        season=_ps(season, season_p, "game_context.season|/api/v1/datetime"),
        current_day=_pi(
            day,
            FieldProvenance.OBSERVED if day is not None else FieldProvenance.UNKNOWN,
            "state.day",
        ),
        growing_season_text=_ps(grow_text, grow_p, "farms|map/info.growing_season"),
        outdoor_temperature=temp,
        outdoor_temperature_provenance=temp_p,
        notes=[
            "Full growing-day calendar UNKNOWN without confirmed season keys + KB.",
        ],
    )

    # Winter / cold deadline — qualitative; days_estimate only when temp evidence is strong.
    if _season_implies_winter(season) or (temp is not None and temp <= 0):
        horizon = HorizonBand.NEAR_TERM if (temp is not None and temp <= 0) else HorizonBand.MID_TERM
        days_est = None
        days_p = FieldProvenance.UNKNOWN
        evidence = []
        if season:
            evidence.append(f"season={season}")
        if temp is not None:
            evidence.append(f"outdoor_temp={temp}")
        deadlines.append(
            UpcomingDeadline(
                deadline_id="deadline.winter.cold",
                kind=DeadlineKind.WINTER,
                label="Cold / winter readiness",
                severity=SeverityBand.HIGH if (temp is not None and temp <= -5) else SeverityBand.MEDIUM,
                horizon=horizon,
                days_estimate=days_est,
                days_estimate_provenance=days_p,
                evidence=evidence,
                needle_near_term=horizon == HorizonBand.NEAR_TERM,
                provenance=FieldProvenance.DERIVED,
                status=AvailabilityStatus.PARTIAL,
            )
        )
    elif season is None and temp is None:
        deadlines.append(
            UpcomingDeadline(
                deadline_id="deadline.winter.cold",
                kind=DeadlineKind.WINTER,
                label="Cold / winter readiness",
                severity=SeverityBand.UNKNOWN,
                horizon=HorizonBand.UNKNOWN,
                evidence=["season UNKNOWN", "temperature UNKNOWN"],
                needle_near_term=False,
                provenance=FieldProvenance.UNKNOWN,
                status=AvailabilityStatus.PARTIAL,
            )
        )

    # Heat deadline
    if _season_implies_heat(season) or (temp is not None and temp >= 40):
        horizon = HorizonBand.NEAR_TERM if (temp is not None and temp >= 45) else HorizonBand.MID_TERM
        evidence = []
        if season:
            evidence.append(f"season={season}")
        if temp is not None:
            evidence.append(f"outdoor_temp={temp}")
        deadlines.append(
            UpcomingDeadline(
                deadline_id="deadline.heat.summer",
                kind=DeadlineKind.HEAT,
                label="Heat / summer readiness",
                severity=SeverityBand.HIGH if (temp is not None and temp >= 50) else SeverityBand.MEDIUM,
                horizon=horizon,
                evidence=evidence,
                needle_near_term=horizon == HorizonBand.NEAR_TERM,
                provenance=FieldProvenance.DERIVED,
                status=AvailabilityStatus.PARTIAL,
            )
        )

    # Growing end — only if growing_season text observed.
    if grow_text:
        deadlines.append(
            UpcomingDeadline(
                deadline_id="deadline.growing.end",
                kind=DeadlineKind.GROWING_END,
                label="Growing season horizon",
                severity=SeverityBand.MEDIUM,
                horizon=HorizonBand.MID_TERM,
                evidence=[f"growing_season={grow_text}"],
                needle_near_term=False,
                provenance=FieldProvenance.DERIVED,
                status=AvailabilityStatus.PARTIAL,
            )
        )

    # Construction soft deadlines from MUST unfinished / portfolio (no invented day counts).
    if construction is not None:
        must_ids = list(construction.portfolio.must)
        unfinished = construction.unfinished_observed.value
        if unfinished and unfinished > 0:
            deadlines.append(
                UpcomingDeadline(
                    deadline_id="deadline.construction.unfinished",
                    kind=DeadlineKind.CONSTRUCTION,
                    label="Finish critical unfinished construction",
                    severity=SeverityBand.HIGH,
                    horizon=HorizonBand.IMMEDIATE,
                    evidence=[f"unfinished={unfinished}", f"must={must_ids}"],
                    needle_near_term=True,
                    provenance=FieldProvenance.DERIVED,
                    status=AvailabilityStatus.AVAILABLE,
                )
            )
        elif must_ids:
            deadlines.append(
                UpcomingDeadline(
                    deadline_id="deadline.construction.must",
                    kind=DeadlineKind.CONSTRUCTION,
                    label="Construction MUST portfolio",
                    severity=SeverityBand.MEDIUM,
                    horizon=HorizonBand.NEAR_TERM,
                    evidence=[f"must={must_ids}"],
                    needle_near_term=True,
                    provenance=FieldProvenance.DERIVED,
                    status=AvailabilityStatus.AVAILABLE,
                )
            )
        # LATER items are not deadlines.

    # Quest expiry — NEEDS_PROBE; surface UNKNOWN stubs only if quests provided without expiry.
    quest_status = AvailabilityStatus.NEEDS_PROBE
    if quests is not None:
        any_expiry = False
        for q in quests:
            expiry = getattr(q, "expiry", None) or getattr(q, "expires_at", None)
            if expiry is not None:
                any_expiry = True
                deadlines.append(
                    UpcomingDeadline(
                        deadline_id=f"deadline.quest.{getattr(q, 'quest_id', 'unknown')}",
                        kind=DeadlineKind.QUEST_EXPIRY,
                        label=f"Quest expiry: {getattr(q, 'title', None) or getattr(q, 'quest_id', 'quest')}",
                        severity=SeverityBand.MEDIUM,
                        horizon=HorizonBand.NEAR_TERM,
                        evidence=[f"expiry={expiry}"],
                        needle_near_term=True,
                        provenance=FieldProvenance.OBSERVED,
                        status=AvailabilityStatus.AVAILABLE,
                    )
                )
        quest_status = AvailabilityStatus.AVAILABLE if any_expiry else AvailabilityStatus.NEEDS_PROBE
        if quests and not any_expiry:
            notes.append("Quests present but expiry fields not verified — NEEDS_PROBE")

    # Ritual — explicit NOT_EXPOSED marker deadline omitted; status on calendar only.
    # Research horizon — current project only (no invented completion days).
    research = state.research if isinstance(state.research, dict) else {}
    current = research.get("current") or research.get("project") or research.get("current_project")
    if current:
        deadlines.append(
            UpcomingDeadline(
                deadline_id="deadline.research.current",
                kind=DeadlineKind.RESEARCH,
                label=f"Research in progress: {current}",
                severity=SeverityBand.LOW,
                horizon=HorizonBand.MID_TERM,
                evidence=[f"research.current={current}"],
                needle_near_term=False,
                provenance=FieldProvenance.OBSERVED,
                status=AvailabilityStatus.PARTIAL,
            )
        )

    return StrategicCalendar(
        observation_tick=tick,
        growing=growing,
        deadlines=deadlines,
        ritual_calendar_status=AvailabilityStatus.NOT_EXPOSED,
        quest_expiry_status=quest_status,
        caravan_window_status=AvailabilityStatus.NEEDS_PROBE,
        degraded=False,
        notes=notes,
    )


def analyze_schedules(
    state: ColonyState,
    *,
    time_assignments_payload: object | None = None,
    observation_tick: int | None = None,
) -> SchedulePlan:
    """Schedules: NEEDS_PROBE unless a live GET payload is supplied (still plan-only)."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    if time_assignments_payload is None:
        return SchedulePlan(observation_tick=tick)

    # Accept list/dict shapes without guessing schema fields beyond counts.
    count: int | None = None
    if isinstance(time_assignments_payload, list):
        count = len(time_assignments_payload)
    elif isinstance(time_assignments_payload, dict):
        for key in ("assignments", "time_assignments", "items", "data"):
            rows = time_assignments_payload.get(key)
            if isinstance(rows, list):
                count = len(rows)
                break
        if count is None:
            count = 0

    return SchedulePlan(
        observation_tick=tick,
        status=AvailabilityStatus.PARTIAL,
        provenance=FieldProvenance.OBSERVED,
        observed_assignment_count=count,
        proposals=[],
        mutation_allowed=False,
        notes=[
            "time-assignments payload observed at call site — schema fields beyond count not assumed.",
            "POST colonist/time-assignment not allowlisted — plan-only.",
            "Avoid continuous schedule churn.",
        ],
    )


def analyze_policies(
    state: ColonyState,
    *,
    observation_tick: int | None = None,
) -> PolicyDossier:
    """Policy IDs from detailed colonists — contents PARTIAL, mutation plan-only."""
    tick = observation_tick if observation_tick is not None else int(state.game_tick or 0)
    food_ids: list[int] = []
    medical_ids: list[int] = []
    hostility: list[str] = []
    for pawn in state.living():
        if not isinstance(pawn, dict):
            continue
        info = pawn.get("policies_info")
        if not isinstance(info, dict):
            continue
        fid = info.get("food_policy_id")
        mid = info.get("medical_policy_id")
        host = info.get("hostility_response")
        try:
            if fid is not None:
                food_ids.append(int(fid))
        except (TypeError, ValueError):
            pass
        try:
            if mid is not None:
                medical_ids.append(int(mid))
        except (TypeError, ValueError):
            pass
        if host is not None and str(host).strip():
            hostility.append(str(host).strip())

    # Dedupe preserve order
    def _uniq_int(vals: list[int]) -> list[int]:
        out: list[int] = []
        seen: set[int] = set()
        for v in vals:
            if v not in seen:
                seen.add(v)
                out.append(v)
        return out

    def _uniq_str(vals: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for v in vals:
            if v not in seen:
                seen.add(v)
                out.append(v)
        return out

    has_any = bool(food_ids or medical_ids or hostility)
    return PolicyDossier(
        observation_tick=tick,
        food_policy_ids=_uniq_int(food_ids),
        medical_policy_ids=_uniq_int(medical_ids),
        hostility_responses=_uniq_str(hostility),
        policy_contents_status=AvailabilityStatus.PARTIAL,
        ideology_constraints=[],
        ideology_constraints_status=AvailabilityStatus.NOT_EXPOSED,
        mutation_allowed=False,
        plan_only=True,
        provenance=FieldProvenance.OBSERVED if has_any else FieldProvenance.UNKNOWN,
        notes=[
            "Policy IDs from colonists; full policy bodies not exposed.",
            "Ideology policy constraints NOT_EXPOSED until ideology GET exists.",
            "No policy mutation unless an allowlisted action exists.",
        ],
    )


def needle_near_term_deadlines(calendar: StrategicCalendar) -> list[dict[str, Any]]:
    """Needle compact: near-term deadlines only."""
    rows: list[dict[str, Any]] = []
    for d in calendar.deadlines:
        if not d.needle_near_term and d.horizon not in {HorizonBand.IMMEDIATE, HorizonBand.NEAR_TERM}:
            continue
        rows.append(
            {
                "deadline_id": d.deadline_id,
                "kind": d.kind.value,
                "label": d.label,
                "severity": d.severity.value,
                "horizon": d.horizon.value,
            }
        )
    return rows


def commander_deadline_list(calendar: StrategicCalendar) -> list[dict[str, Any]]:
    """Commander view: full deadline list without inventing days."""
    return [
        {
            "deadline_id": d.deadline_id,
            "kind": d.kind.value,
            "label": d.label,
            "severity": d.severity.value,
            "horizon": d.horizon.value,
            "days_estimate": d.days_estimate,
            "status": d.status.value,
            "evidence": list(d.evidence),
        }
        for d in calendar.deadlines
    ]


# Re-export PortfolioBucket for tests that assert construction→calendar linkage.
__all__ = [
    "PortfolioBucket",
    "analyze_calendar",
    "analyze_policies",
    "analyze_schedules",
    "commander_deadline_list",
    "needle_near_term_deadlines",
]
