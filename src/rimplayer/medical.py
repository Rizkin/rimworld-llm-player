from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rimplayer.alert_kinds import AlertKind
from rimplayer.alerts import lethal_needs_targets
from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, Priority
from rimplayer.state import ColonyState, _has_bleed, pawn_hediffs

DraftedFn = Callable[[dict[str, Any]], bool]

_MEDICAL_KINDS = {
    AlertKind.MEDICAL_REQUIRED.value,
    AlertKind.NEEDS_TREATMENT.value,
    AlertKind.RESCUE_REQUIRED.value,
    AlertKind.COLONIST_DOWNED.value,
    AlertKind.MEDICAL_EMERGENCY.value,
    AlertKind.BLEEDING.value,
}
_RESCUE_KINDS = {AlertKind.RESCUE_REQUIRED.value, AlertKind.COLONIST_DOWNED.value}
UNDRAFT_REPOST_TICKS = 600


def medical_intents(state: ColonyState, is_drafted: DraftedFn | None = None) -> list[ActionIntent]:
    """Tend, rest and rescue support. Only an active attack (fresh wounds) suspends tending.

    Patients require bleeding, downed, or needs_tending — a sticky medical letter alone does not
    claim anyone. medical_tend owns the patient only; Doctor work priority does not claim the
    doctor, so a food-capable colonist stays eligible at P4 while tending.
    """
    intents: list[ActionIntent] = []
    tick = state.game_tick
    if state.derived.under_attack:
        return intents
    living = state.living()
    alert_targets = {
        pid: kinds
        for pid, kinds in lethal_needs_targets(state).items()
        if any(k in _MEDICAL_KINDS for k in kinds)
    }
    # Flags only: sticky "Medical treatment needed" without bleed/downed/needs_tending must not
    # keep renewing P3 ownership and starve food (P4) on a two-colonist map.
    patients = [pawn for pawn in living if _is_patient(pawn)]
    if not patients:
        return intents
    patient_ids = {int(p.get("id") or p.get("pawn_id") or 0) for p in patients}
    patients.sort(key=lambda p: (-_bleed_rate(p), not bool(p.get("downed"))))
    doctor = _pick_doctor(living, patient_ids)
    doctor_id = int(doctor.get("id") or 0) if doctor else None
    rescue_needed = any(any(k in _RESCUE_KINDS for k in kinds) for kinds in alert_targets.values())
    if doctor is not None and doctor_id and is_drafted is not None and is_drafted(doctor):
        intents.append(_undraft(doctor_id, tick))
    if rescue_needed and doctor_id:
        intents.append(
            intent(
                source="medical",
                priority=Priority.P3_MEDICAL,
                kind="set_work_priority",
                semantic="set_work_priority",
                args={"body": {"id": doctor_id, "work": "Doctor", "priority": 1}},
                created_game_tick=tick,
                target_pawn_ids=[doctor_id],
                idempotency_key=f"rescue-doctor:{doctor_id}:{tick // 2500}",
                claim_ownership=False,
            )
        )
    for patient in patients:
        patient_id = int(patient.get("id") or patient.get("pawn_id") or 0)
        if not patient_id:
            continue
        if is_drafted is not None and is_drafted(patient):
            intents.append(_undraft(patient_id, tick))
        intents.append(
            intent(
                source="medical",
                priority=Priority.P3_MEDICAL,
                kind="medical_tend",
                semantic="medical_tend",
                args={"body": {"patient_pawn_id": patient_id, "doctor_pawn_id": doctor_id}},
                created_game_tick=tick,
                target_pawn_ids=[patient_id],
                action_class=ActionClass.JOB,
                idempotency_key=f"tend:{patient_id}:{tick // 2500}",
            )
        )
        kinds = alert_targets.get(patient_id, [])
        if patient.get("downed") or patient.get("needs_bed_rest") or any(k in _RESCUE_KINDS for k in kinds):
            intents.append(
                intent(
                    source="medical",
                    priority=Priority.P3_MEDICAL,
                    kind="bed_rest",
                    semantic="bed_rest",
                    args={"body": {"patient_pawn_id": patient_id}},
                    created_game_tick=tick,
                    target_pawn_ids=[patient_id],
                    action_class=ActionClass.JOB,
                    idempotency_key=f"bedrest:{patient_id}:{tick // 2500}",
                )
            )
            intents.append(
                intent(
                    source="medical",
                    priority=Priority.P3_MEDICAL,
                    kind="set_work_priority",
                    semantic="set_work_priority",
                    args={"body": {"id": patient_id, "work": "Patient", "priority": 1}},
                    created_game_tick=tick,
                    target_pawn_ids=[patient_id],
                    idempotency_key=f"patient-prio:{patient_id}",
                )
            )
    return intents


def _undraft(pawn_id: int, tick: int) -> ActionIntent:
    return intent(
        source="medical",
        priority=Priority.P3_MEDICAL,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": pawn_id, "is_drafted": False}},
        created_game_tick=tick,
        target_pawn_ids=[pawn_id],
        idempotency_key=f"medundraft:{pawn_id}:{tick // UNDRAFT_REPOST_TICKS}",
        claim_ownership=False,
    )


def _is_patient(pawn: dict[str, Any]) -> bool:
    return bool(
        pawn.get("bleeding") or pawn.get("downed") or pawn.get("needs_tending") or _has_bleed(pawn)
    )


def _bleed_rate(pawn: dict[str, Any]) -> float:
    total = 0.0
    for hediff in pawn_hediffs(pawn):
        try:
            total += float(hediff.get("bleed_rate") or 0)
        except (TypeError, ValueError):
            continue
    if pawn.get("bleeding") and total == 0.0:
        total = 0.01
    return total


def _pick_doctor(living: list[dict[str, Any]], patient_ids: set[int]) -> dict[str, Any] | None:
    """Best Medicine skill; falls back to any able pawn since live rows may omit skills."""
    candidates = [
        pawn
        for pawn in living
        if pawn.get("downed") is not True
        and int(pawn.get("id") or pawn.get("pawn_id") or 0) not in patient_ids
        and "Caring" not in set(pawn.get("incapabilities") or pawn.get("incapable_of") or [])
    ]
    if not candidates:
        candidates = [
            pawn
            for pawn in living
            if pawn.get("downed") is not True
            and "Caring" not in set(pawn.get("incapabilities") or pawn.get("incapable_of") or [])
        ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: -_medicine(p))
    return candidates[0]


def _medicine(pawn: dict[str, Any]) -> int:
    skills = pawn.get("skills") if isinstance(pawn, dict) else None
    if isinstance(skills, dict):
        value = skills.get("Medicine") or {}
        if isinstance(value, dict):
            return int(value.get("level") or 0)
        if value:
            return int(value)
    return 0
