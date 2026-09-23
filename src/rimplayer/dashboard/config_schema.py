"""Controller-config mutation schemas. Dashboard writes requests only — never RIMAPI."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rimplayer.grand_strategy.cadence import (
    DEFAULT_GRAND_STRATEGY_DAYS,
    NEEDLE_INTERVAL_HOURS,
    STRATEGIC_EPOCH_DAYS,
    TICKS_PER_DAY,
    TICKS_PER_HOUR,
    cadence_ordering_ok,
    grand_strategy_ticks,
    needle_interval_ticks,
    strategic_epoch_ticks,
)
from rimplayer.strategy.models import PersonalityPreset, PolicyVector

ConfigType = Literal["personality", "cadence"]
ConfigRequestStatus = Literal["PENDING", "APPLIED", "REJECTED"]


class PersonalityConfigBody(BaseModel):
    """Strict personality PUT body. Forbidden game/RIMAPI fields fail validation."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=80)
    preset: PersonalityPreset
    vector: PolicyVector | None = None
    emergency_reviews: bool | None = None
    plan_royalty: bool | None = None
    plan_ideology: bool | None = None
    plan_biotech: bool | None = None
    plan_anomaly: bool | None = None


class CadenceConfigBody(BaseModel):
    """Strict cadence PUT body. Bounds: Grand 2–60d, Strategist 0.5–10d, Needle 1–24h."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=80)
    grand_strategy_days: float = Field(default=DEFAULT_GRAND_STRATEGY_DAYS, ge=2, le=60)
    strategic_epoch_days: float = Field(default=STRATEGIC_EPOCH_DAYS, ge=0.5, le=10)
    needle_interval_hours: float = Field(default=NEEDLE_INTERVAL_HOURS, ge=1, le=24)

    @model_validator(mode="after")
    def _ordering(self) -> CadenceConfigBody:
        if not cadence_ordering_ok(
            grand_days=self.grand_strategy_days,
            epoch_days=self.strategic_epoch_days,
            needle_hours=self.needle_interval_hours,
        ):
            raise ValueError(
                "cadence must satisfy Grand > Strategist > Needle, "
                "Grand≥2×Strategist, and Strategist≥2×Needle"
            )
        return self


class ControllerConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    run_id: str
    config_type: ConfigType
    requested_value_json: str
    created_at: str
    status: ConfigRequestStatus = "PENDING"
    applied_tick: int | None = None
    error: str | None = None


class ActiveCadence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grand_strategy_days: float = DEFAULT_GRAND_STRATEGY_DAYS
    strategic_epoch_days: float = STRATEGIC_EPOCH_DAYS
    needle_interval_hours: float = NEEDLE_INTERVAL_HOURS

    @property
    def grand_ticks(self) -> int:
        return grand_strategy_ticks(self.grand_strategy_days)

    @property
    def strategist_ticks(self) -> int:
        return strategic_epoch_ticks(self.strategic_epoch_days)

    @property
    def needle_ticks(self) -> int:
        return needle_interval_ticks(self.needle_interval_hours)


class ScheduleRail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    game_tick: int = 0
    next_needle_tick: int | None = None
    next_strategist_tick: int | None = None
    next_grand_tick: int | None = None
    needle_countdown_ticks: int | None = None
    strategist_countdown_ticks: int | None = None
    grand_countdown_ticks: int | None = None
    state: Literal["WAITING", "REVIEWING", "SUSPENDED"] = "WAITING"


class AiCallMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grand_scheduled: int = 0
    grand_event: int = 0
    strategist_scheduled: int = 0
    strategist_event: int = 0
    needle_scheduled: int = 0
    needle_event: int = 0
    needle_coalesced: int = 0
    cloud_cost_usd: float | None = None


def ticks_to_hours(ticks: int) -> float:
    return round(ticks / TICKS_PER_HOUR, 4)


def ticks_to_days(ticks: int) -> float:
    return round(ticks / TICKS_PER_DAY, 4)


def reject_forbidden_keys(payload: dict[str, Any]) -> None:
    """Raise ValueError when a client smuggles gameplay / RIMAPI fields."""
    banned = {
        "route",
        "method",
        "pawn_id",
        "coordinates",
        "action",
        "rimapi_url",
        "rimapi",
        "url",
        "body",
        "intent",
        "action_intent",
        "x",
        "y",
        "map_id",
        "game_speed",
        "pause",
        "draft",
        "build",
        "research",
        "work_priority",
    }
    found = sorted(banned.intersection(payload))
    if found:
        raise ValueError(f"forbidden fields: {', '.join(found)}")


class PersonalityConfigBodyStrict(PersonalityConfigBody):
    """Alias kept for import clarity in routes/tests."""

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("run_id is required")
        return text
