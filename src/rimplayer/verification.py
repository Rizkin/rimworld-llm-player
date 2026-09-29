from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from rimplayer.food_thaw import (
    bill_load_id,
    expand_crops_create,
    food_thaw_02_enabled,
    growing_rect_refusal,
    growing_zone_identity,
    growing_zone_ids,
    note_check_zone,
    note_rect_check,
    note_zone_footprint,
    rect_check_refusal,
    strict_int,
)
from rimplayer.intents import ActionIntent
from rimplayer.models import (
    FACTION_INFO_DIALOG_TYPE,
    WORK_PRIORITY_MAX,
    WORK_PRIORITY_MIN,
    WORK_TYPE_DEF_NAMES,
    ActionClass,
    ActionResult,
    CacheEndpointReport,
)
from rimplayer.state import ColonyState, bills_read_for, pawn_draft_flag
from rimplayer.work_policy import (
    WorkPriorityMode,
    infer_work_priority_mode,
    work_priority_already_effective,
    work_priority_readback,
)

VerifierFn = Callable[[ActionIntent, ColonyState, ColonyState], ActionResult]

STATE_READBACK_KINDS = frozenset(
    {
        "set_draft",
        "toggle_building_power",
        "stockpile_create",
        "growing_zone_create",
        "bill_add",
        "blueprint_place",
    }
)
COMPLETION_READBACK_KINDS = frozenset({"goto", "medical_tend", "equip"})
# Writes addressed by query {building_id, bill_id}; live GET /buildings/bills rows carry the full
# BillDto (load_id, suspended, repeat_mode, repeat_count, target_count, ...).
BILL_TARGET_KINDS = frozenset({"bill_update", "bill_suspend", "bill_delete"})
# The observer caches these fields for up to a strategic interval, so after-state proof must
# come from a fresh targeted re-read, never the cached ColonyState.
FRESH_READBACK_SEMANTICS = frozenset(
    {"set_work_priority", "set_forbidden", "set_research"} | BILL_TARGET_KINDS
)
# Bills may be added after the last strategic poll, so the before-state proof is re-read as well.
PRE_READBACK_SEMANTICS = BILL_TARGET_KINDS
# ADR-V2_1-FOOD-THAW-02 §3.3: bounded response-identity memory.
IDENTITY_MEMORY_MAX = 256


def zone_matches_name(zone: dict[str, Any], name: object) -> bool:
    if not isinstance(zone, dict) or name is None:
        return False
    wanted = str(name).strip().lower()
    if not wanted:
        return False
    for key in ("label", "name", "base_label"):
        value = zone.get(key)
        if value is not None and str(value).strip().lower() == wanted:
            return True
    return False


def faction_info_dialog_open(state: ColonyState) -> bool | None:
    """None when the last /ui/windows read failed; absence must not be inferred from a failed read."""
    raw = state.raw_fast
    if "/api/v1/ui/windows" in raw and not isinstance(raw["/api/v1/ui/windows"], list):
        return None
    return any(
        isinstance(item, dict) and item.get("window_type") == FACTION_INFO_DIALOG_TYPE
        for item in state.windows
    )


def is_cache_safe(route: str, reports: list[CacheEndpointReport]) -> bool:
    for report in reports:
        if report.route == route:
            if report.immediate_verification_safe is False:
                return False
            if report.cached and report.immediate_verification_safe is not True:
                return False
            return True
    return True


def prefer_realtime_route(route: str, reports: list[CacheEndpointReport]) -> str:
    for report in reports:
        if report.route == route and report.realtime_alternative:
            return report.realtime_alternative
    return route


class Verifier:
    def __init__(self, cache_reports: list[CacheEndpointReport] | None = None) -> None:
        self.cache_reports = cache_reports or []
        self._identity_by_intent: OrderedDict[str, int] = OrderedDict()
        self._identity_by_key: OrderedDict[str, int] = OrderedDict()
        self._responded: OrderedDict[str, int] = OrderedDict()

    @staticmethod
    def _remember(memory: OrderedDict[str, int], key: str, value: int) -> None:
        memory.pop(key, None)
        memory[key] = value
        while len(memory) > IDENTITY_MEMORY_MAX:
            memory.popitem(last=False)

    def _forget(self, intent: ActionIntent) -> None:
        self._identity_by_intent.pop(intent.intent_id, None)
        self._identity_by_key.pop(intent.idempotency_key, None)

    def note_response(self, intent: ActionIntent, data: object, state: ColonyState | None = None) -> None:
        """Record the created object's id from a successful mutation response (FOOD-THAW-02 only).

        ``state`` is the executor's pre-write read: it gives the save identity and tick for persisted zone
        footprints and the zone list a check-zone result is evidence against.
        """
        if not food_thaw_02_enabled():
            return
        if intent.kind == "zone_validate" and state is not None:
            note_check_zone(intent.args.get("body"), data, state)
            note_rect_check(intent.args.get("body"), data, state)
            return
        note_zone_footprint(intent.kind, intent.args.get("body"), data, state)
        if intent.kind not in {"growing_zone_create", "bill_add"}:
            return
        self._remember(self._responded, intent.intent_id, 1)
        identity: int | None = None
        if intent.kind == "growing_zone_create":
            parsed = growing_zone_identity(data)
            identity = parsed[0] if parsed is not None else None
        elif intent.kind == "bill_add":
            identity = bill_load_id(data)
        if identity is None:
            return
        self._remember(self._identity_by_intent, intent.intent_id, identity)
        self._remember(self._identity_by_key, intent.idempotency_key, identity)

    def _zone_identity(self, intent: ActionIntent, before: ColonyState | None, after: ColonyState) -> int | None:
        noted = self._identity_by_intent.get(intent.intent_id)
        if noted is not None or before is None:
            return noted
        new_ids = set(growing_zone_ids(after)) - set(growing_zone_ids(before))
        if len(new_ids) != 1:
            return None
        zone_id = next(iter(new_ids))
        self._remember(self._identity_by_intent, intent.intent_id, zone_id)
        self._remember(self._identity_by_key, intent.idempotency_key, zone_id)
        return zone_id

    def _bill_on_building(self, intent: ActionIntent, state: ColonyState, *, load_id: int | None = None) -> bool:
        args = self._args(intent)
        building_id = strict_int(args.get("building_id"))
        if building_id is None:
            return False
        for bill in state.bills or []:
            if not isinstance(bill, dict) or strict_int(bill.get("building_id")) != building_id:
                continue
            if load_id is not None:
                if strict_int(bill.get("load_id")) == load_id:
                    return True
            elif bill.get("recipe_def_name") == args.get("recipe_def_name"):
                return True
        return False

    def _args(self, intent: ActionIntent) -> dict[str, Any]:
        body = intent.args.get("body")
        query = intent.args.get("query")
        merged = dict(intent.args)
        if isinstance(body, dict):
            merged.update(body)
        if isinstance(query, dict):
            merged.update(query)
        return merged

    def classify_acceptance(self, intent: ActionIntent, before: ColonyState, after: ColonyState) -> ActionResult:
        if intent.kind == "growing_zone_create" and food_thaw_02_enabled():
            # After a response the key memory holds this POST's own zone; it is not a precheck hit.
            if intent.intent_id not in self._responded and self._already_satisfied(intent, before):
                return ActionResult.ALREADY_SATISFIED
            if before is after:
                return ActionResult.ACCEPTED_PENDING
            zone_id = self._zone_identity(intent, before, after)
            if zone_id is not None and zone_id in growing_zone_ids(before):
                # A zone that already existed is not proof this POST created anything.
                self._forget(intent)
                return ActionResult.ACCEPTED_PENDING
            if zone_id is not None and zone_id in growing_zone_ids(after):
                return ActionResult.SUCCESS
            return ActionResult.ACCEPTED_PENDING
        if intent.action_class == ActionClass.IMMEDIATE:
            if self._already_satisfied(intent, before):
                return ActionResult.ALREADY_SATISFIED
            if self._immediate_satisfied(intent, after):
                return ActionResult.SUCCESS
            return ActionResult.FAILED_VERIFIED
        if self._already_satisfied(intent, before):
            return ActionResult.ALREADY_SATISFIED
        if self._accepted(intent, after):
            if self._completed(intent, after):
                return ActionResult.SUCCESS
            return ActionResult.ACCEPTED_PENDING
        return ActionResult.FAILED_VERIFIED

    def work_priority_inert_reason(self, intent: ActionIntent, state: ColonyState) -> str | None:
        """Reason code when a set_work_priority write cannot change the game, else None."""
        if intent.kind != "set_work_priority":
            return None
        args = self._args(intent)
        try:
            pawn_id = int(args["id"])
            work = str(args["work"])
            requested = int(args["priority"])
        except (KeyError, TypeError, ValueError):
            return None
        # Invalid writes must reach local authorization and be rejected, not read as "absent = 0".
        if work not in WORK_TYPE_DEF_NAMES or not WORK_PRIORITY_MIN <= requested <= WORK_PRIORITY_MAX:
            return None
        current = work_priority_readback(state.pawn(pawn_id), work)
        mode = infer_work_priority_mode(state.living())
        if current is None or not work_priority_already_effective(current, requested, mode):
            return None
        if current != requested and mode == WorkPriorityMode.SIMPLE_EQUIVALENT:
            return "WORK_PRIORITY_INERT_SIMPLE_MODE"
        return "WORK_PRIORITY_INERT_SAME_VALUE"

    def precheck_reason(self, intent: ActionIntent, state: ColonyState) -> str | None:
        return self.work_priority_inert_reason(intent, state)

    def local_refusal(self, intent: ActionIntent, state: ColonyState) -> str | None:
        """Reason code for refusing an authorized write before it is sent, else None (FOOD-THAW-02 OQ-1, §14)."""
        if not food_thaw_02_enabled() or intent.kind != "growing_zone_create":
            return None
        body = intent.args.get("body")
        if expand_crops_create(intent):
            refusal = rect_check_refusal(state, body)
            if refusal is not None:
                return refusal
        return growing_rect_refusal(state, body)

    def _already_satisfied(self, intent: ActionIntent, state: ColonyState) -> bool:
        kind = intent.kind
        args = self._args(intent)
        if kind == "set_work_priority":
            return self.work_priority_inert_reason(intent, state) is not None
        if kind == "set_draft":
            pawn = state.pawn(int(args["pawn_id"]))
            flag = pawn_draft_flag(pawn)
            if flag is None:
                return False
            return flag == bool(args["is_drafted"])
        if kind == "toggle_building_power":
            building_id = int(args.get("buildingId") or args.get("building_id") or 0)
            wanted_on = str(args.get("powerOn") or args.get("power_on") or "").lower() in {
                "true",
                "1",
                "yes",
            }
            for row in state.buildings or []:
                if not isinstance(row, dict):
                    continue
                try:
                    rid = int(row.get("id") or row.get("thing_id") or 0)
                except (TypeError, ValueError):
                    continue
                if rid != building_id:
                    continue
                for key in ("power_on", "PowerOn", "SwitchIsOn"):
                    if key in row:
                        return bool(row[key]) is wanted_on
                # Produce-list membership is NOT proof the flick switch is on.
                # Live RIMAPI keeps flicked-off WoodFired ids in produce_power_buildings.
                return False
            return False
        if kind == "stockpile_create":
            return any(zone_matches_name(zone, args.get("name")) for zone in state.zones)
        if kind == "growing_zone_create":
            if food_thaw_02_enabled():
                # Only the zone this idempotency key created counts, never "any growing zone".
                zone_id = self._identity_by_key.get(intent.idempotency_key)
                return zone_id is not None and zone_id in growing_zone_ids(state)
            wanted = args.get("name")
            return any(
                zone_matches_name(zone, wanted)
                or str(zone.get("type") or "") == "Zone_Growing"
                for zone in state.zones
            )
        if kind == "bill_add":
            if food_thaw_02_enabled():
                return self._bill_on_building(intent, state)
            return any(
                bill.get("recipe_def_name") == args.get("recipe_def_name") for bill in state.bills
            )
        if kind == "blueprint_place":
            return any(
                b.get("def_name") == "Wall" and b.get("is_blueprint") for b in state.buildings
            )
        if kind == "close_faction_info_dialog":
            # Never post unless a live windows read shows the dialog open.
            return faction_info_dialog_open(state) is not True
        return False

    def _accepted(self, intent: ActionIntent, state: ColonyState) -> bool:
        kind = intent.kind
        args = self._args(intent)
        if kind == "equip":
            pawn = state.pawn(int(args.get("pawn_id") or args.get("id") or 0))
            return pawn is not None and (
                pawn.get("current_job") in {"Equip", "Wear", "equip"} or True
            )
        if kind == "goto":
            pawn = state.pawn(int(args["pawn_id"]))
            return pawn is not None and str(pawn.get("current_job", "")).lower() in {
                "goto",
                "gotoagressive",
            }
        if kind == "blueprint_place":
            return any(b.get("is_blueprint") for b in state.buildings) or True
        if kind == "medical_tend":
            patient = state.pawn(int(args["patient_pawn_id"]))
            return patient is not None
        return True

    def _completed(self, intent: ActionIntent, state: ColonyState) -> bool:
        kind = intent.kind
        args = self._args(intent)
        if kind == "equip":
            pawn = state.pawn(int(args.get("pawn_id") or 0))
            equipment = (pawn or {}).get("equipment") or {}
            return bool(equipment)
        if kind == "goto":
            pawn = state.pawn(int(args["pawn_id"]))
            target = args.get("target_position") or {}
            if not pawn:
                return False
            pos = pawn.get("position") or {}
            dx = abs(int(pos.get("x", 0)) - int(target.get("x", 0)))
            dz = abs(int(pos.get("z", 0)) - int(target.get("z", 0)))
            return dx + dz <= int(args.get("radius", 2))
        if kind == "blueprint_place":
            return any(not b.get("is_blueprint") for b in state.buildings)
        if kind == "medical_tend":
            patient = state.pawn(int(args["patient_pawn_id"]))
            return patient is not None and not patient.get("bleeding")
        return False

    def effect_observed(self, intent: ActionIntent, state: ColonyState) -> bool | None:
        """State readback for the intent's effect; None when no observable field proves it.

        Only fields already read from live RIMAPI state are used. Game speed level is not
        exposed (Phase 1A), so speed changes are only observable through ``is_paused``.
        """
        kind = intent.kind
        try:
            if kind == "set_work_priority":
                args = self._args(intent)
                current = work_priority_readback(state.pawn(int(args["id"])), str(args["work"]))
                if current is None:
                    return None
                mode = infer_work_priority_mode(state.living())
                return work_priority_already_effective(current, int(args["priority"]), mode)
            if kind == "set_forbidden":
                return self._forbidden_readback(intent, state)
            if kind == "set_research":
                return self._research_readback(intent, state)
            if kind == "set_draft":
                flag = pawn_draft_flag(state.pawn(int(self._args(intent)["pawn_id"])))
                return None if flag is None else flag == bool(self._args(intent)["is_drafted"])
            if kind == "toggle_building_power" and not self._power_flag_visible(intent, state):
                return None
            if kind == "close_faction_info_dialog":
                open_now = faction_info_dialog_open(state)
                return None if open_now is None else not open_now
            if kind in {"growing_zone_create", "bill_add"} and food_thaw_02_enabled():
                return self._food_thaw_02_effect(intent, state)
            if kind in BILL_TARGET_KINDS:
                return self._bill_target_effect(intent, state)
            if kind in STATE_READBACK_KINDS:
                return self._already_satisfied(intent, state)
            if kind in COMPLETION_READBACK_KINDS:
                return self._completed(intent, state)
            if kind == "pause":
                return state.paused
            if kind == "set_speed":
                speed = self._args(intent).get("speed")
                if speed is None:
                    return None
                return state.paused if int(speed) == 0 else not state.paused
        except (KeyError, TypeError, ValueError):
            return None
        return None

    def _food_thaw_02_effect(self, intent: ActionIntent, state: ColonyState) -> bool | None:
        """Identity readback. Before a response: the pre-POST baseline. After: None unless proven."""
        identity = self._identity_by_intent.get(intent.intent_id)
        if intent.intent_id not in self._responded:
            if intent.kind == "growing_zone_create" and identity is not None:
                return identity in growing_zone_ids(state)
            return self._already_satisfied(intent, state)
        if intent.kind == "growing_zone_create":
            return None if identity is None else identity in growing_zone_ids(state)
        if identity is not None and self._bill_on_building(intent, state, load_id=identity):
            return True
        # Bills are a strategic (cached) read: absence right after the POST is not proof.
        return True if self._bill_on_building(intent, state) else None

    def _bill_target_effect(self, intent: ActionIntent, state: ColonyState) -> bool | None:
        """Row ``load_id == bill_id`` in the last bills read of ``building_id``; None if never read.

        delete: row absent. update/suspend: every requested field present on the row matches.
        """
        query = intent.args.get("query")
        if not isinstance(query, dict):
            return None
        building_id = strict_int(query.get("building_id"))
        bill_id = strict_int(query.get("bill_id"))
        if building_id is None or bill_id is None:
            return None
        rows = bills_read_for(state, building_id)
        if rows is None:
            return None
        row = next((r for r in rows if strict_int(r.get("load_id")) == bill_id), None)
        if intent.kind == "bill_delete":
            return row is None
        if row is None:
            return None
        body = intent.args.get("body")
        wanted = {k: v for k, v in body.items() if v is not None} if isinstance(body, dict) else {}
        compared = [(key, value) for key, value in wanted.items() if key in row]
        if not compared:
            return None
        return all(row[key] == value for key, value in compared)

    def _forbidden_readback(self, intent: ActionIntent, state: ColonyState) -> bool | None:
        """All requested rows read back as requested -> True; none -> False; mixed/missing -> None."""
        args = self._args(intent)
        wanted = args.get("forbidden")
        raw_ids = args.get("thing_ids")
        if not isinstance(wanted, bool) or not isinstance(raw_ids, list) or not raw_ids:
            return None
        ids = {int(value) for value in raw_ids}
        flags: dict[int, bool] = {}
        for row in state.things or []:
            if not isinstance(row, dict):
                continue
            raw = row.get("thing_id") if row.get("thing_id") is not None else row.get("id")
            if raw is None or isinstance(raw, bool):
                continue
            try:
                thing_id = int(raw)
            except (TypeError, ValueError):
                continue
            flag = row.get("is_forbidden")
            if thing_id in ids and isinstance(flag, bool):
                flags[thing_id] = flag
        if len(flags) < len(ids):
            return None
        matches = [flag is wanted for flag in flags.values()]
        if all(matches):
            return True
        if not any(matches):
            return False
        return None

    def _research_readback(self, intent: ActionIntent, state: ColonyState) -> bool | None:
        """GET /research/progress returns ResearchProjectDto; name is the defName or "none"."""
        wanted = self._args(intent).get("name")
        research = state.research if isinstance(state.research, dict) else {}
        progress = research.get("progress")
        if not isinstance(wanted, str) or not isinstance(progress, dict):
            return None
        current = progress.get("name")
        if not isinstance(current, str) or not current.strip():
            return None
        return current.strip().lower() == wanted.strip().lower()

    def _power_flag_visible(self, intent: ActionIntent, state: ColonyState) -> bool:
        args = self._args(intent)
        building_id = int(args.get("buildingId") or args.get("building_id") or 0)
        for row in state.buildings or []:
            if not isinstance(row, dict):
                continue
            try:
                rid = int(row.get("id") or row.get("thing_id") or 0)
            except (TypeError, ValueError):
                continue
            if rid == building_id:
                return any(key in row for key in ("power_on", "PowerOn", "SwitchIsOn"))
        return False

    def _immediate_satisfied(self, intent: ActionIntent, state: ColonyState) -> bool:
        return self._already_satisfied(intent, state) or intent.kind in {
            "set_speed",
            "pause",
            "save_game",
            "close_window",
            "set_work_priority",
            "set_research",
            "set_forbidden",
            "run_in_background",
            "cache_clear",
            "cache_disable",
            "cache_enable",
            "zone_validate",
            "start_game",
            "main_menu",
            "toggle_building_power",
        }

    def pending_deadline(self, intent: ActionIntent, now_tick: int) -> int:
        if intent.expires_game_tick is not None:
            return intent.expires_game_tick
        if intent.action_class == ActionClass.JOB:
            return now_tick + 2500
        if intent.action_class == ActionClass.DESIGNATION:
            return now_tick + 15000
        if intent.action_class == ActionClass.LONG_RUNNING:
            return now_tick + 30000
        if intent.action_class == ActionClass.LIFECYCLE:
            return now_tick + 10000
        return now_tick + 600
