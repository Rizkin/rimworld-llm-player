"""STEWARD-BILLS-02: stock target for the controller's simple-meal bill (ADR-V2_1-STEWARD-BILLS-02 §3).

Never calls RIMAPI. The only write is ``bill_update`` of the CookMealSimple bill the controller itself
created with ``repeat_mode=Forever`` (Day-0 / Needle ``increase_meal_production``), turned into a
``TargetCount`` bill sized to the living colonists. Never adds, deletes or suspends a bill.
"""

from __future__ import annotations

from typing import Any

from rimplayer.food_thaw import MEAL_BILL_RECIPE, MEAL_BILL_TABLE_DEFS, WORK_TABLES_ROUTE, strict_int
from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.production import food_pressure_active
from rimplayer.state import ColonyState, bills_read_for
from rimplayer.steward.core import STEWARD_SOURCE, Proposal, RuleGuard, StewardDecision

RULE_ID = "STEWARD-BILLS-02"
BILL_KINDS = frozenset({"bill_add", "bill_update", "bill_suspend", "bill_delete"})
# The only repeat mode the controller writes when it creates a meal bill (crashlanded Day-0, Needle).
CONTROLLER_DEFAULT_MODE = "Forever"
TARGET_MODE = "TargetCount"
# Design constants (not game facts): about two game days of simple meals per colonist.
MEALS_PER_COLONIST = 4
TARGET_MIN = 4
TARGET_MAX = 40
BILLS_EVAL_TICKS = 2500
BILLS_COOLDOWN_TICKS = 2500
# One re-target at most every three in-game hours per bill, and a bounded number per run.
BILL_MIN_WRITE_INTERVAL_TICKS = 7500
BILL_MAX_WRITES_PER_RUN = 4
BILL_MAX_ATTEMPTS_PER_TARGET = 2
# A target returning to a value written within one game day is oscillation and is not written.
OSCILLATION_WINDOW_TICKS = 60000

BillKey = tuple[int, int]


def desired_target(living: int) -> int:
    return max(TARGET_MIN, min(TARGET_MAX, living * MEALS_PER_COLONIST))


def meal_table_ids(state: ColonyState) -> list[int]:
    """Meal work tables from the controller's ``/map/work-tables`` read, in selection preference order."""
    raw = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}
    rows = raw.get(WORK_TABLES_ROUTE)
    ranked: list[tuple[int, int]] = []
    if not isinstance(rows, list):
        return []
    for row in rows:
        if not isinstance(row, dict) or row.get("thing_def") not in MEAL_BILL_TABLE_DEFS:
            continue
        table_id = strict_int(row.get("id"))
        if table_id is not None and table_id > 0:
            ranked.append((MEAL_BILL_TABLE_DEFS.index(str(row["thing_def"])), table_id))
    return [table_id for _rank, table_id in sorted(ranked)]


def managed_meal_bill(state: ColonyState) -> tuple[int, dict[str, Any]] | None:
    """(building_id, bill row) of the first CookMealSimple bill on the preferred meal table that was read."""
    for table_id in meal_table_ids(state):
        rows = bills_read_for(state, table_id)
        if not rows:
            continue
        meal_rows = [
            row
            for row in rows
            if isinstance(row, dict)
            and row.get("recipe_def_name") == MEAL_BILL_RECIPE
            and strict_int(row.get("load_id")) is not None
        ]
        if meal_rows:
            return table_id, min(meal_rows, key=lambda row: int(row["load_id"]))
    return None


class BillTargetRule:
    rule_id = RULE_ID

    def __init__(self) -> None:
        self.guard = RuleGuard(RULE_ID, BILLS_EVAL_TICKS)
        self.written: dict[BillKey, int] = {}
        self.history: dict[BillKey, list[tuple[int, int]]] = {}
        self.writes: dict[BillKey, int] = {}
        self.last_write_tick: dict[BillKey, int] = {}
        self.attempts: dict[tuple[BillKey, int], int] = {}
        self.leased: set[BillKey] = set()
        self.stuck: set[BillKey] = set()
        self._last_living: int | None = None
        self._events: list[StewardDecision] = []

    def drain_events(self) -> list[StewardDecision]:
        events, self._events = self._events, []
        return events

    def _event(self, event: str, tick: int, key: BillKey, evidence: dict[str, Any]) -> None:
        self._events.append(
            StewardDecision(
                rule_id=RULE_ID,
                event=event,
                game_tick=tick,
                target={"building_id": key[0], "bill_id": key[1]},
                evidence=evidence,
                desired_effect="none (bill leased or stuck for the run)",
            )
        )

    def _owned_state(self, key: BillKey, row: dict[str, Any], tick: int) -> str:
        """``default`` (controller Forever bill), ``ours`` (exactly as last written), ``foreign`` or ``leased``."""
        if key in self.leased:
            return "leased"
        mode = row.get("repeat_mode")
        target = strict_int(row.get("target_count"))
        if key in self.written:
            if mode == TARGET_MODE and target == self.written[key]:
                return "ours"
            self.leased.add(key)
            self.guard.telemetry.manual_touch += 1
            self._event(
                "STEWARD_MANUAL_TOUCH",
                tick,
                key,
                {"repeat_mode": mode, "target_count": target, "last_written": self.written[key]},
            )
            return "leased"
        if mode == CONTROLLER_DEFAULT_MODE:
            return "default"
        return "foreign"

    def propose(self, state: ColonyState, stronger: list[ActionIntent], *, day0_active: bool) -> list[Proposal]:
        tick = state.game_tick
        if not self.guard.due(tick):
            return []
        living = int(state.derived.living_colonists or len(state.living()))
        previous, self._last_living = self._last_living, living
        if state.derived.hostile_presence or state.derived.under_attack:
            self.guard.skip("hostiles")
            return []
        if food_pressure_active(state):
            self.guard.skip("food_pressure")
            return []
        if living <= 0:
            self.guard.skip("no_colonists")
            return []
        found = managed_meal_bill(state)
        if found is None:
            self.guard.skip("no_meal_bill")
            return []
        self.guard.evaluated(tick)
        building_id, row = found
        key: BillKey = (building_id, int(row["load_id"]))
        owned = self._owned_state(key, row, tick)
        if owned in {"leased", "foreign"}:
            self.guard.skip(f"bill_{owned}")
            return []
        if row.get("suspended") is True:
            self.guard.skip("bill_suspended")
            return []
        if key in self.stuck:
            self.guard.skip("bill_stuck")
            return []
        target = desired_target(living)
        current = strict_int(row.get("target_count"))
        if owned == "ours":
            if current == target:
                return []
            if previous != living:
                self.guard.skip("population_unsettled")
                return []
            if any(
                value == target and tick - at <= OSCILLATION_WINDOW_TICKS for at, value in self.history.get(key, [])
            ):
                self.guard.skip("oscillation_suppressed")
                return []
        if self.writes.get(key, 0) >= BILL_MAX_WRITES_PER_RUN:
            self.guard.skip("write_budget_spent")
            return []
        last = self.last_write_tick.get(key)
        if last is not None and 0 <= tick - last < BILL_MIN_WRITE_INTERVAL_TICKS:
            self.guard.skip("write_interval")
            return []
        if any(item.kind in BILL_KINDS and _building_of(item) == building_id for item in stronger):
            self.guard.skip("contested")
            return []
        attempt = self.attempts.get((key, target), 0)
        idem = f"steward:bill-target:{building_id}:{key[1]}:{target}:n{attempt}"
        item = intent(
            source=STEWARD_SOURCE,
            priority=Priority.P9_OPTIONAL,
            kind="bill_update",
            semantic="bill_update",
            args={
                "body": {"repeat_mode": TARGET_MODE, "target_count": target},
                "query": {"building_id": building_id, "bill_id": key[1]},
            },
            created_game_tick=tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=idem,
            cooldown_game_ticks=BILLS_COOLDOWN_TICKS,
        )
        decision = StewardDecision(
            rule_id=RULE_ID,
            game_tick=tick,
            target={"building_id": building_id, "bill_id": key[1]},
            evidence={
                "recipe_def_name": row.get("recipe_def_name"),
                "repeat_mode": row.get("repeat_mode"),
                "target_count": current,
                "living_colonists": living,
                "food_days": round(float(state.derived.food_days or 0.0), 2),
                "owned": owned,
            },
            desired_effect=f"repeat_mode {TARGET_MODE}, target_count {target}",
            owning_commitment_id=None,
            intent_id=item.intent_id,
            idempotency_key=idem,
        )
        self.guard.telemetry.proposed += 1
        return [Proposal(item, decision)]

    def note(self, item: ActionIntent, result: ActionResult, outcome: MutationOutcome | None) -> str:
        label = self.guard.record(result, outcome)
        query = item.args.get("query")
        body = item.args.get("body")
        if not isinstance(query, dict) or not isinstance(body, dict):
            return label
        building_id, bill_id = strict_int(query.get("building_id")), strict_int(query.get("bill_id"))
        target = strict_int(body.get("target_count"))
        if building_id is None or bill_id is None or target is None:
            return label
        key: BillKey = (building_id, bill_id)
        if label == "not_sent":
            return label
        tick = item.created_game_tick
        self.last_write_tick[key] = tick
        self.writes[key] = self.writes.get(key, 0) + 1
        if label == "verified":
            self.written[key] = target
            self.history.setdefault(key, []).append((tick, target))
            return label
        attempts = self.attempts.get((key, target), 0) + 1
        self.attempts[(key, target)] = attempts
        if attempts >= BILL_MAX_ATTEMPTS_PER_TARGET and key not in self.stuck:
            self.stuck.add(key)
            self.guard.telemetry.stuck += 1
            self._event("STEWARD_STUCK", tick, key, {"target_count": target, "attempts": attempts})
        return label


def _building_of(item: ActionIntent) -> int | None:
    query = item.args.get("query")
    return strict_int(query.get("building_id")) if isinstance(query, dict) else None
