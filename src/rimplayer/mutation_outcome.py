"""Mutation outcome truth labels (RP2-020 / ADR-007).

``ActionResult`` drives executor control flow and treats an HTTP 2xx as success. The
outcome class recorded here is the evidence label: an effect is VERIFIED only when a
state readback taken before submit lacked it and a readback after submit shows it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from rimplayer.models import ActionResult, TransportCategory, TransportResult


class MutationOutcome(StrEnum):
    VERIFIED_EFFECT = "VERIFIED_EFFECT"
    SUBMITTED_UNVERIFIED = "SUBMITTED_UNVERIFIED"
    NO_EFFECT = "NO_EFFECT"
    UNCHANGED = "UNCHANGED"
    AMBIGUOUS_TIMEOUT = "AMBIGUOUS_TIMEOUT"
    REJECTED_PRECONDITION = "REJECTED_PRECONDITION"
    TRANSPORT_FAILURE = "TRANSPORT_FAILURE"
    GAME_REJECTED = "GAME_REJECTED"


NO_READBACK = "none"

IMMEDIATE_TIMEOUT_TICKS = 600
JOB_TIMEOUT_TICKS = 2500
DESIGNATION_TIMEOUT_TICKS = 15000
LIFECYCLE_TIMEOUT_TICKS = 10000


@dataclass(frozen=True)
class ReadbackSpec:
    """What state proves the effect and how long (game ticks) it may take to appear."""

    source: str
    timeout_ticks: int

    @property
    def has_readback(self) -> bool:
        return self.source != NO_READBACK


def _spec(source: str, timeout_ticks: int) -> ReadbackSpec:
    return ReadbackSpec(source=source, timeout_ticks=timeout_ticks)


_IMMEDIATE_NONE = _spec(NO_READBACK, IMMEDIATE_TIMEOUT_TICKS)
_JOB_NONE = _spec(NO_READBACK, JOB_TIMEOUT_TICKS)
_DESIGNATION_NONE = _spec(NO_READBACK, DESIGNATION_TIMEOUT_TICKS)
_LIFECYCLE_NONE = _spec(NO_READBACK, LIFECYCLE_TIMEOUT_TICKS)

# Every allowlisted semantic must declare a spec; tests enforce coverage.
READBACK_SPECS: dict[str, ReadbackSpec] = {
    "set_draft": _spec("pawn.draft_flag", IMMEDIATE_TIMEOUT_TICKS),
    "toggle_building_power": _spec("building.power_on", IMMEDIATE_TIMEOUT_TICKS),
    "stockpile_create": _spec("map.zones[name]", IMMEDIATE_TIMEOUT_TICKS),
    "growing_zone_create": _spec("map.zones[name|Zone_Growing]", IMMEDIATE_TIMEOUT_TICKS),
    "bill_add": _spec("buildings.bills[recipe_def_name]", IMMEDIATE_TIMEOUT_TICKS),
    "blueprint_place": _spec("buildings[Wall blueprint]", DESIGNATION_TIMEOUT_TICKS),
    "goto": _spec("pawn.position within radius", JOB_TIMEOUT_TICKS),
    "medical_tend": _spec("patient.bleeding cleared", JOB_TIMEOUT_TICKS),
    "equip_generic_job": _spec("pawn.equipment non-empty", JOB_TIMEOUT_TICKS),
    "equip_specialized": _spec("pawn.equipment non-empty", JOB_TIMEOUT_TICKS),
    "pause": _spec("game.is_paused", IMMEDIATE_TIMEOUT_TICKS),
    "set_speed": _spec("game.is_paused (speed level unobservable)", IMMEDIATE_TIMEOUT_TICKS),
    "attack": _JOB_NONE,
    "direct_pawn_job": _JOB_NONE,
    "seek_temperature_safety": _JOB_NONE,
    "bed_rest": _JOB_NONE,
    "designate_area": _DESIGNATION_NONE,
    "tree_harvest": _DESIGNATION_NONE,
    "safe_hunt": _DESIGNATION_NONE,
    "bill_delete": _spec(
        "buildings.bills[building_id] row load_id==bill_id absent (fresh before/after)",
        IMMEDIATE_TIMEOUT_TICKS,
    ),
    "bill_suspend": _spec(
        "buildings.bills[building_id] row load_id==bill_id suspended (fresh before/after)",
        IMMEDIATE_TIMEOUT_TICKS,
    ),
    "bill_update": _spec(
        "buildings.bills[building_id] row load_id==bill_id requested fields (fresh before/after)",
        IMMEDIATE_TIMEOUT_TICKS,
    ),
    "stockpile_delete": _IMMEDIATE_NONE,
    "stockpile_update": _IMMEDIATE_NONE,
    "set_forbidden": _spec("map.things[thing_id].is_forbidden (fresh)", IMMEDIATE_TIMEOUT_TICKS),
    "set_research": _spec("research.progress.name (fresh)", IMMEDIATE_TIMEOUT_TICKS),
    "stop_research": _IMMEDIATE_NONE,
    "set_work_priority": _spec(
        "colonists.detailed work_priorities row, absent=0, mode-aware (fresh)",
        IMMEDIATE_TIMEOUT_TICKS,
    ),
    "close_window": _IMMEDIATE_NONE,
    "close_faction_info_dialog": _spec(
        "ui.windows[Dialog_NodeTreeWithFactionInfo] absent", IMMEDIATE_TIMEOUT_TICKS
    ),
    "run_in_background": _IMMEDIATE_NONE,
    "zone_validate": _IMMEDIATE_NONE,
    "name_faction": _IMMEDIATE_NONE,
    "name_settlement": _IMMEDIATE_NONE,
    "name_faction_and_settlement": _IMMEDIATE_NONE,
    "cache_clear": _IMMEDIATE_NONE,
    "cache_disable": _IMMEDIATE_NONE,
    "cache_enable": _IMMEDIATE_NONE,
    "save_game": _LIFECYCLE_NONE,
    "load_game": _LIFECYCLE_NONE,
    "start_game": _LIFECYCLE_NONE,
    "main_menu": _LIFECYCLE_NONE,
    "quit_game": _LIFECYCLE_NONE,
}


def readback_spec(semantic: str) -> ReadbackSpec:
    return READBACK_SPECS.get(semantic, _IMMEDIATE_NONE)


def classify_outcome(
    *,
    result: ActionResult,
    transport: TransportResult | None,
    effect_before: bool | None = None,
    effect_after: bool | None = None,
    immediate: bool = False,
) -> MutationOutcome:
    """Label one executor attempt. ``transport`` is None when nothing was sent."""
    if transport is None:
        if result == ActionResult.ALREADY_SATISFIED:
            return MutationOutcome.UNCHANGED
        return MutationOutcome.REJECTED_PRECONDITION
    category = transport.category
    if transport.request_delivered is False:
        if category == TransportCategory.API_FAILURE:
            return MutationOutcome.REJECTED_PRECONDITION
        return MutationOutcome.TRANSPORT_FAILURE
    if category == TransportCategory.API_FAILURE:
        if result == ActionResult.ALREADY_SATISFIED:
            return MutationOutcome.UNCHANGED
        return MutationOutcome.GAME_REJECTED
    verified = effect_before is False and effect_after is True
    if category == TransportCategory.NETWORK_FAILURE:
        return MutationOutcome.VERIFIED_EFFECT if verified else MutationOutcome.AMBIGUOUS_TIMEOUT
    if category not in {
        TransportCategory.TRANSPORT_SUCCESS,
        TransportCategory.PARTIAL_ACCEPTANCE,
    }:
        return MutationOutcome.SUBMITTED_UNVERIFIED
    if effect_before is None or effect_after is None:
        return MutationOutcome.SUBMITTED_UNVERIFIED
    if effect_before:
        return MutationOutcome.UNCHANGED
    if effect_after:
        return MutationOutcome.VERIFIED_EFFECT
    return MutationOutcome.NO_EFFECT if immediate else MutationOutcome.SUBMITTED_UNVERIFIED
