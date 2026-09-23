"""Pure helpers for SCENARIO-03 medical — observation and treatment verification."""

from __future__ import annotations

from typing import Any

from rimplayer.alert_kinds import AlertKind
from rimplayer.state import _has_bleed, pawn_hediffs

_URGENT_MEDICAL = frozenset(
    {
        AlertKind.MEDICAL_REQUIRED.value,
        AlertKind.NEEDS_TREATMENT.value,
        AlertKind.MEDICAL_EMERGENCY.value,
        AlertKind.BLEEDING.value,
        AlertKind.RESCUE_REQUIRED.value,
        AlertKind.COLONIST_DOWNED.value,
    }
)


def _medicine_level(pawn: dict[str, Any]) -> int:
    skills = pawn.get("skills") if isinstance(pawn, dict) else None
    if isinstance(skills, dict):
        value = skills.get("Medicine") or {}
        if isinstance(value, dict):
            return int(value.get("level") or 0)
        if value:
            return int(value)
    return 0


def bleed_rate_total(pawn: dict[str, Any]) -> float:
    total = 0.0
    for hediff in pawn_hediffs(pawn):
        try:
            total += float(hediff.get("bleed_rate") or 0)
        except (TypeError, ValueError):
            continue
    if pawn.get("bleeding") and total == 0.0:
        total = 0.01
    return total


def patient_is_bleeding(pawn: dict[str, Any]) -> bool:
    return bool(pawn.get("bleeding") or _has_bleed(pawn) or bleed_rate_total(pawn) > 0)


def urgent_medical_alerts(alerts: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for alert in alerts or []:
        if not isinstance(alert, dict):
            continue
        kind = str(alert.get("kind") or alert.get("normalized_kind") or "").upper()
        label = str(alert.get("label") or "").lower()
        if kind in _URGENT_MEDICAL:
            out.append(alert)
            continue
        if any(
            tok in label
            for tok in (
                "medical treatment needed",
                "needs treatment",
                "medical emergency",
                "bleeding",
                "needs rescue",
                "colonist downed",
            )
        ):
            out.append(alert)
    return out


def medical_alert_for_patient(alerts: list[Any] | None, patient_id: int) -> bool:
    for alert in urgent_medical_alerts(alerts):
        targets = alert.get("targets") or alert.get("pawn_ids") or []
        if isinstance(targets, list) and patient_id in {
            int(t) if not isinstance(t, dict) else int(t.get("id") or t.get("pawn_id") or 0)
            for t in targets
            if t is not None
        }:
            return True
        # Some alert rows lack targets; presence of urgent medical is still detection signal.
        if not targets:
            return True
    return False


def pick_patient(pawns: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Prefer able non-bleeding colonist with lowest Medicine (leave doctors free)."""
    candidates = [
        p
        for p in pawns
        if isinstance(p, dict)
        and int(p.get("id") or p.get("pawn_id") or 0) > 0
        and p.get("downed") is not True
        and not patient_is_bleeding(p)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (_medicine_level(p), int(p.get("id") or 0)))
    return candidates[0]


def list_doctors(pawns: list[dict[str, Any]], patient_id: int) -> list[dict[str, Any]]:
    doctors: list[dict[str, Any]] = []
    for pawn in pawns:
        if not isinstance(pawn, dict):
            continue
        pid = int(pawn.get("id") or pawn.get("pawn_id") or 0)
        if pid <= 0 or pid == patient_id:
            continue
        if pawn.get("downed") is True:
            continue
        caps = set(pawn.get("incapabilities") or pawn.get("incapable_of") or [])
        if "Caring" in caps:
            continue
        doctors.append(
            {
                "id": pid,
                "medicine": _medicine_level(pawn),
                "drafted": bool(pawn.get("is_drafted") or pawn.get("drafted")),
            }
        )
    doctors.sort(key=lambda row: -int(row["medicine"]))
    return doctors


def patient_snapshot(state: Any, patient_id: int) -> dict[str, Any]:
    pawn = None
    for row in state.pawns or []:
        if isinstance(row, dict) and int(row.get("id") or row.get("pawn_id") or 0) == patient_id:
            pawn = row
            break
    if pawn is None:
        return {
            "patient_id": patient_id,
            "found": False,
            "bleeding": False,
            "bleed_rate": 0.0,
            "downed": False,
            "drafted": False,
            "is_tended": False,
            "tendable_now": False,
            "hediffs": [],
            "urgent_medical_alert": False,
            "game_tick": getattr(state, "game_tick", 0),
        }
    hediffs = pawn_hediffs(pawn)
    tended = any(h.get("is_tended") is True for h in hediffs)
    tendable = any(h.get("tendable_now") is True for h in hediffs)
    return {
        "patient_id": patient_id,
        "found": True,
        "bleeding": patient_is_bleeding(pawn),
        "bleed_rate": bleed_rate_total(pawn),
        "downed": bool(pawn.get("downed")),
        "drafted": bool(pawn.get("is_drafted") or pawn.get("drafted")),
        "is_tended": tended,
        "tendable_now": tendable,
        "hediffs": [
            {
                "def_name": h.get("def_name"),
                "bleeding": h.get("bleeding"),
                "bleed_rate": h.get("bleed_rate"),
                "is_tended": h.get("is_tended"),
                "tendable_now": h.get("tendable_now"),
                "age_ticks": h.get("age_ticks"),
            }
            for h in hediffs[:12]
        ],
        "urgent_medical_alert": medical_alert_for_patient(list(state.alerts or []), patient_id),
        "game_tick": getattr(state, "game_tick", 0),
    }


def treatment_effect_observed(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Fresh observation must show a real treatment effect — accepted ActionResult alone is not enough."""
    reasons: list[str] = []
    if not after.get("found"):
        return {"ok": False, "reasons": ["patient_missing"]}
    before_rate = float(before.get("bleed_rate") or 0)
    after_rate = float(after.get("bleed_rate") or 0)
    if before.get("bleeding") and not after.get("bleeding"):
        reasons.append("bleeding_cleared")
    if before_rate > 0 and after_rate < before_rate * 0.85:
        reasons.append("bleed_rate_reduced")
    if after.get("is_tended") and not before.get("is_tended"):
        reasons.append("hediff_tended")
    if before.get("urgent_medical_alert") and not after.get("urgent_medical_alert"):
        reasons.append("medical_alert_cleared")
    # Tended while still bleeding (bandage applied) still counts.
    if after.get("is_tended") and before.get("bleeding"):
        if "hediff_tended" not in reasons:
            reasons.append("hediff_tended_while_bleeding")
    return {"ok": bool(reasons), "reasons": reasons}


def medical_detected(snap: dict[str, Any]) -> bool:
    return bool(snap.get("found") and (snap.get("bleeding") or snap.get("urgent_medical_alert")))
