"""Dashboard strategy settings. Writes controller-config requests only. Never calls RIMAPI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from rimplayer.dashboard.config_schema import (
    ActiveCadence,
    CadenceConfigBody,
    PersonalityConfigBody,
    reject_forbidden_keys,
)
from rimplayer.ledger import Ledger
from rimplayer.strategy.models import PersonalityPreset, StrategyProfile
from rimplayer.strategy.profiles import preset_profile


def load_active(directory: Path) -> StrategyProfile:
    path = directory / "active.json"
    if not path.exists():
        return preset_profile(PersonalityPreset.MODERATE)
    return StrategyProfile.model_validate(json.loads(path.read_text(encoding="utf-8")))


def save_active(directory: Path, profile: StrategyProfile) -> dict[str, object]:
    """Legacy file write used by GameLoop after it applies a PENDING personality request."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "active.json"
    path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    return {"review_required": True, "profile": profile.model_dump(mode="json")}


def profile_from_personality_body(body: PersonalityConfigBody) -> StrategyProfile:
    base = preset_profile(body.preset)
    updates: dict[str, object] = {}
    if body.vector is not None:
        updates["vector"] = body.vector
        updates["custom"] = True
    if body.emergency_reviews is not None:
        updates["emergency_reviews"] = body.emergency_reviews
    if body.plan_royalty is not None:
        updates["plan_royalty"] = body.plan_royalty
    if body.plan_ideology is not None:
        updates["plan_ideology"] = body.plan_ideology
    if body.plan_biotech is not None:
        updates["plan_biotech"] = body.plan_biotech
    if body.plan_anomaly is not None:
        updates["plan_anomaly"] = body.plan_anomaly
    return base.model_copy(update=updates) if updates else base


def enqueue_personality(
    ledger: Ledger,
    directory: Path,
    body: PersonalityConfigBody,
    *,
    raw: dict[str, Any],
) -> dict[str, object]:
    reject_forbidden_keys(raw)
    profile = profile_from_personality_body(body)
    # Desired personality is stored in the request only — GameLoop applies to active.
    desired = profile.model_dump(mode="json")
    request = ledger.enqueue_controller_config(
        request_id=f"cfg-{uuid4().hex[:12]}",
        run_id=body.run_id,
        config_type="personality",
        requested_value=desired,
    )
    active = _active_for_run(ledger, directory, body.run_id)
    return {
        "request_id": request["request_id"],
        "status": "PENDING",
        "active": active.model_dump(mode="json"),
        "desired": desired,
        "policy_change_pending": True,
        "review_required": True,
    }


def enqueue_cadence(
    ledger: Ledger,
    body: CadenceConfigBody,
    *,
    raw: dict[str, Any],
) -> dict[str, object]:
    reject_forbidden_keys(raw)
    # Persist cadence fields only — run_id is request metadata, not ActiveCadence.
    value = body.model_dump(mode="json", exclude={"run_id"})
    request = ledger.enqueue_controller_config(
        request_id=f"cfg-{uuid4().hex[:12]}",
        run_id=body.run_id,
        config_type="cadence",
        requested_value=value,
    )
    return {
        "request_id": request["request_id"],
        "status": "PENDING",
        "desired": value,
        "policy_change_pending": True,
    }


def strategy_panel_state(ledger: Ledger, directory: Path, run_id: str | None) -> dict[str, object]:
    active = _active_for_run(ledger, directory, run_id)
    cadence = _cadence_for_run(ledger, run_id)
    pending_personality = (
        None if run_id is None else ledger.latest_pending_config(run_id, "personality")
    )
    pending_cadence = None if run_id is None else ledger.latest_pending_config(run_id, "cadence")
    desired = None
    if pending_personality is not None:
        desired = json.loads(str(pending_personality["requested_value_json"]))
    return {
        "profile": active.model_dump(mode="json"),
        "active": active.model_dump(mode="json"),
        "desired": desired,
        "policy_change_pending": pending_personality is not None or pending_cadence is not None,
        "cadence": cadence.model_dump(mode="json"),
        "cadence_ticks": {
            "grand": cadence.grand_ticks,
            "strategist": cadence.strategist_ticks,
            "needle": cadence.needle_ticks,
        },
        "pending_personality_request_id": (
            None if pending_personality is None else pending_personality["request_id"]
        ),
        "pending_cadence_request_id": None if pending_cadence is None else pending_cadence["request_id"],
        "review_required": pending_personality is not None,
    }


def apply_personality_request(
    ledger: Ledger,
    directory: Path,
    request: dict[str, Any],
    *,
    tick: int,
) -> StrategyProfile:
    """GameLoop-only apply path. Dashboard must not call this."""
    payload = json.loads(str(request["requested_value_json"]))
    profile = StrategyProfile.model_validate(payload)
    save_active(directory, profile)
    run_id = str(request["run_id"])
    ledger.save_run_controller_config(run_id, personality=profile.model_dump(mode="json"))
    ledger.finish_controller_config(str(request["request_id"]), status="APPLIED", applied_tick=tick)
    ledger.store_memory(
        run_id=run_id,
        timeline_id=None,
        kind="PERSONALITY_CONFIG_APPLIED",
        payload={
            "request_id": request["request_id"],
            "preset": profile.preset.value,
            "applied_tick": tick,
        },
    )
    return profile


def apply_cadence_request(
    ledger: Ledger,
    request: dict[str, Any],
    *,
    tick: int,
) -> ActiveCadence:
    payload = json.loads(str(request["requested_value_json"]))
    if isinstance(payload, dict):
        payload.pop("run_id", None)
    cadence = ActiveCadence.model_validate(payload)
    run_id = str(request["run_id"])
    ledger.save_run_controller_config(run_id, cadence=cadence.model_dump(mode="json"))
    ledger.finish_controller_config(str(request["request_id"]), status="APPLIED", applied_tick=tick)
    ledger.store_memory(
        run_id=run_id,
        timeline_id=None,
        kind="CADENCE_CONFIG_APPLIED",
        payload={
            "request_id": request["request_id"],
            "cadence": cadence.model_dump(mode="json"),
            "applied_tick": tick,
        },
    )
    return cadence


def reject_config_request(ledger: Ledger, request: dict[str, Any], *, error: str, tick: int | None = None) -> None:
    ledger.finish_controller_config(
        str(request["request_id"]),
        status="REJECTED",
        applied_tick=tick,
        error=error,
    )


def _active_for_run(ledger: Ledger, directory: Path, run_id: str | None) -> StrategyProfile:
    if run_id:
        stored = ledger.load_run_controller_config(run_id)
        if stored and stored.get("personality"):
            return StrategyProfile.model_validate(stored["personality"])
    return load_active(directory)


def _cadence_for_run(ledger: Ledger, run_id: str | None) -> ActiveCadence:
    if run_id:
        stored = ledger.load_run_controller_config(run_id)
        if stored and stored.get("cadence"):
            return ActiveCadence.model_validate(stored["cadence"])
    return ActiveCadence()
