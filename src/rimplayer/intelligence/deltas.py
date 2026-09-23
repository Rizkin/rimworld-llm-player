"""Meaningful intelligence deltas (WAVE 2 / Agent J — J201–J203).

Hunger / sleep / comfort ticks alone never produce deltas.
"""

from __future__ import annotations

import uuid
from typing import Any

from rimplayer.intelligence.models.persistence import (
    DeltaKind,
    DossierMeta,
    IntelDomain,
    IntelligenceDelta,
    IntelligenceDeltaBatch,
    SnapshotSignature,
)
from rimplayer.state import ColonyState

# Qualitative thresholds — relative, not invented raid math.
_WEALTH_DELTA_MIN = 50.0
_FOOD_DAYS_SHORTAGE = 2.0
_MEDICINE_SHORTAGE = 1.0
_STEEL_SHORTAGE = 10.0


def _pawn_ids(state: ColonyState) -> list[int]:
    ids: list[int] = []
    for pawn in state.living():
        raw = pawn.get("id") if pawn.get("id") is not None else pawn.get("pawn_id")
        if raw is None:
            continue
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    return sorted(set(ids))


def _research_fingerprint(state: ColonyState) -> str | None:
    research = state.research if isinstance(state.research, dict) else {}
    current = (
        research.get("current")
        or research.get("current_project")
        or research.get("project")
        or research.get("finished")
    )
    if current is None and not research:
        return None
    return repr(current)[:200]


def _resource_amount(state: ColonyState, *keys: str) -> float | None:
    resources = state.resources if isinstance(state.resources, dict) else {}
    for key in keys:
        if key in resources and resources[key] is not None:
            try:
                return float(resources[key])
            except (TypeError, ValueError):
                continue
        # Nested summary forms.
        summary = resources.get("summary")
        if isinstance(summary, dict) and key in summary and summary[key] is not None:
            try:
                return float(summary[key])
            except (TypeError, ValueError):
                continue
    return None


def _wealth(state: ColonyState) -> float | None:
    raw = state.raw_fast.get("colony_wealth") if isinstance(state.raw_fast, dict) else None
    if raw is None and isinstance(state.raw_strategic, dict):
        raw = state.raw_strategic.get("colony_wealth")
    game = None
    if isinstance(state.raw_fast, dict):
        game = state.raw_fast.get("/api/v1/game/state") or state.raw_fast.get("game_state")
    if isinstance(game, dict) and game.get("colony_wealth") is not None:
        raw = game.get("colony_wealth")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _food_band(state: ColonyState) -> str | None:
    band = state.derived.food_band
    return band.value if band is not None else None


def build_signature(
    state: ColonyState,
    *,
    map_fingerprint: str | None = None,
) -> SnapshotSignature:
    """Compact prior signature — never embeds cell grids or need ticks."""
    bleeding = int(state.derived.bleeding_count or 0)
    downed = 0
    for pawn in state.living():
        health_raw = pawn.get("health")
        health = health_raw if isinstance(health_raw, dict) else {}
        if pawn.get("is_downed") is True or health.get("is_downed") is True:
            downed += 1
    return SnapshotSignature(
        pawn_ids=_pawn_ids(state),
        downed_or_bleeding=bleeding + downed,
        living_count=int(state.derived.living_colonists or len(state.living())),
        building_count=len(state.buildings or []),
        research_fingerprint=_research_fingerprint(state),
        wealth=_wealth(state),
        food_band=_food_band(state),
        food_days=float(state.derived.food_days)
        if state.derived.food_days is not None
        else None,
        medicine=float(state.derived.medicine)
        if state.derived.medicine is not None
        else None,
        steel=_resource_amount(state, "steel", "Steel"),
        map_fingerprint=map_fingerprint,
        game_tick=int(state.game_tick or 0),
    )


def _delta(
    *,
    kind: DeltaKind,
    domain: IntelDomain,
    summary: str,
    game_tick: int,
    before: Any = None,
    after: Any = None,
    evidence: list[str] | None = None,
    severity: str = "MEDIUM",
) -> IntelligenceDelta:
    return IntelligenceDelta(
        delta_id=str(uuid.uuid4()),
        kind=kind,
        domain=domain,
        severity=severity,
        summary=summary,
        evidence=list(evidence or []),
        before=None if before is None else str(before),
        after=None if after is None else str(after),
        game_tick=game_tick,
        observation_tick=game_tick,
    )


def compute_deltas(
    previous: SnapshotSignature | None,
    current: SnapshotSignature,
    *,
    meta: DossierMeta | None = None,
) -> IntelligenceDeltaBatch:
    """Emit meaningful deltas only. Need-bar noise is recorded under ignored_noise."""
    tick = current.game_tick
    batch = IntelligenceDeltaBatch(
        meta=meta
        or DossierMeta(
            game_tick=tick,
            map_fingerprint=current.map_fingerprint,
            observation_tick=tick,
        ),
        ignored_noise=[
            "hunger_tick",
            "sleep_tick",
            "comfort_tick",
            "joy_tick",
            "position_jitter",
        ],
    )
    if previous is None:
        return batch

    prev_ids = set(previous.pawn_ids)
    cur_ids = set(current.pawn_ids)
    for pawn_id in sorted(cur_ids - prev_ids):
        batch.deltas.append(
            _delta(
                kind=DeltaKind.PAWN_JOINED,
                domain=IntelDomain.PAWNS,
                summary=f"Pawn {pawn_id} joined colony roster",
                game_tick=tick,
                before=None,
                after=pawn_id,
                evidence=[f"pawn_id={pawn_id}"],
                severity="HIGH",
            )
        )
    for pawn_id in sorted(prev_ids - cur_ids):
        batch.deltas.append(
            _delta(
                kind=DeltaKind.PAWN_DIED,
                domain=IntelDomain.PAWNS,
                summary=f"Pawn {pawn_id} left living roster",
                game_tick=tick,
                before=pawn_id,
                after=None,
                evidence=[f"pawn_id={pawn_id}"],
                severity="CRITICAL",
            )
        )

    if current.downed_or_bleeding > previous.downed_or_bleeding:
        batch.deltas.append(
            _delta(
                kind=DeltaKind.MAJOR_INJURY,
                domain=IntelDomain.PAWNS,
                summary="Downed/bleeding colonist count increased",
                game_tick=tick,
                before=previous.downed_or_bleeding,
                after=current.downed_or_bleeding,
                severity="HIGH",
            )
        )

    if (
        previous.wealth is not None
        and current.wealth is not None
        and abs(current.wealth - previous.wealth) >= _WEALTH_DELTA_MIN
    ):
        batch.deltas.append(
            _delta(
                kind=DeltaKind.WEALTH_CHANGED,
                domain=IntelDomain.ECONOMY,
                summary="Colony wealth changed beyond noise floor",
                game_tick=tick,
                before=previous.wealth,
                after=current.wealth,
                evidence=[f"threshold={_WEALTH_DELTA_MIN}"],
            )
        )

    if (
        previous.food_band is not None
        and current.food_band is not None
        and previous.food_band != current.food_band
    ):
        batch.deltas.append(
            _delta(
                kind=DeltaKind.FOOD_BAND_CHANGED,
                domain=IntelDomain.COLONY_SYSTEMS,
                summary="Food band changed",
                game_tick=tick,
                before=previous.food_band,
                after=current.food_band,
                severity="HIGH",
            )
        )

    if previous.research_fingerprint != current.research_fingerprint and (
        previous.research_fingerprint is not None or current.research_fingerprint is not None
    ):
        batch.deltas.append(
            _delta(
                kind=DeltaKind.RESEARCH_CHANGED,
                domain=IntelDomain.COLONY_SYSTEMS,
                summary="Research state changed",
                game_tick=tick,
                before=previous.research_fingerprint,
                after=current.research_fingerprint,
            )
        )

    if current.building_count != previous.building_count:
        batch.deltas.append(
            _delta(
                kind=DeltaKind.BUILDING_COUNT_CHANGED,
                domain=IntelDomain.CONSTRUCTION,
                summary="Building count changed",
                game_tick=tick,
                before=previous.building_count,
                after=current.building_count,
            )
        )

    if (
        current.map_fingerprint
        and previous.map_fingerprint
        and current.map_fingerprint != previous.map_fingerprint
    ):
        batch.deltas.append(
            _delta(
                kind=DeltaKind.MAP_CHANGED,
                domain=IntelDomain.LOCAL_MAP,
                summary="Map fingerprint changed — static map invalidation",
                game_tick=tick,
                before=previous.map_fingerprint,
                after=current.map_fingerprint,
                severity="HIGH",
            )
        )

    shortage_bits: list[str] = []
    if current.food_days is not None and current.food_days < _FOOD_DAYS_SHORTAGE:
        if previous.food_days is None or previous.food_days >= _FOOD_DAYS_SHORTAGE:
            shortage_bits.append(f"food_days={current.food_days}")
    if current.medicine is not None and current.medicine < _MEDICINE_SHORTAGE:
        if previous.medicine is None or previous.medicine >= _MEDICINE_SHORTAGE:
            shortage_bits.append(f"medicine={current.medicine}")
    if current.steel is not None and current.steel < _STEEL_SHORTAGE:
        if previous.steel is None or previous.steel >= _STEEL_SHORTAGE:
            shortage_bits.append(f"steel={current.steel}")
    if shortage_bits:
        batch.deltas.append(
            _delta(
                kind=DeltaKind.SHORTAGE,
                domain=IntelDomain.ECONOMY,
                summary="Resource shortage threshold crossed",
                game_tick=tick,
                evidence=shortage_bits,
                severity="HIGH",
            )
        )

    return batch
