"""STEWARD-UNFORBID-01: post-Day-0 unforbid hygiene (ADR-V2_1-STEWARD-UNFORBID-01 §3). Never calls RIMAPI."""

from __future__ import annotations

from typing import Any

from rimplayer.intents import ActionIntent, intent
from rimplayer.models import ActionClass, ActionResult, Priority
from rimplayer.mutation_outcome import MutationOutcome
from rimplayer.playbooks.crashlanded import forbiddable_unforbid_target
from rimplayer.state import ColonyState
from rimplayer.steward.core import STEWARD_SOURCE, Proposal, RuleGuard, StewardDecision, digest_ids

RULE_ID = "STEWARD-UNFORBID-01"
# Category names observed live on the pinned build (ADR §2); anything else is never allowlisted.
UNFORBID_CATEGORIES = frozenset({"ResourcesRaw", "Leathers", "Manufactured", "Medicine"})
UNFORBID_RADIUS = 40
UNFORBID_MAX_IDS = 10
UNFORBID_EVAL_TICKS = 2500
UNFORBID_COOLDOWN_TICKS = 2500
UNFORBID_MAX_SUBMISSIONS = 2
# A sent id that still reads forbidden this long after the write is one no-flip confirmation
# (strategic things poll interval; same window as the Day-0 playbook).
UNFORBID_CONFIRM_TICKS = 3000


def _xz(position: object) -> tuple[int, int] | None:
    if not isinstance(position, dict):
        return None
    x, z = position.get("x"), position.get("z")
    if isinstance(x, bool) or isinstance(z, bool) or not isinstance(x, int | float) or not isinstance(z, int | float):
        return None
    return int(x), int(z)


def colonist_centroid(state: ColonyState) -> tuple[int, int] | None:
    points = [p for p in (_xz(pawn.get("position")) for pawn in state.living()) if p is not None]
    if not points:
        return None
    return (
        round(sum(p[0] for p in points) / len(points)),
        round(sum(p[1] for p in points) / len(points)),
    )


def unforbid_candidate(row: object, centroid: tuple[int, int]) -> tuple[int, dict[str, Any]] | None:
    """(thing id, evidence) when a live ``/map/things`` row satisfies the ADR §3.2 predicate."""
    thing_id = forbiddable_unforbid_target(row)
    if thing_id is None or not isinstance(row, dict):
        return None
    categories = row.get("categories")
    if not isinstance(categories, list) or not categories:
        return None
    if any(not isinstance(c, str) or c not in UNFORBID_CATEGORIES for c in categories):
        return None
    point = _xz(row.get("position"))
    if point is None:
        return None
    distance = abs(point[0] - centroid[0]) + abs(point[1] - centroid[1])
    if distance > UNFORBID_RADIUS:
        return None
    return thing_id, {
        "def_name": row.get("def_name"),
        "categories": list(categories),
        "distance": distance,
        "is_forbidden": True,
    }


def _forbidden_by_id(state: ColonyState) -> dict[int, bool | None]:
    out: dict[int, bool | None] = {}
    for row in state.things or []:
        if not isinstance(row, dict):
            continue
        raw = row.get("thing_id") if row.get("thing_id") is not None else row.get("id")
        if isinstance(raw, bool) or not isinstance(raw, int):
            continue
        flag = row.get("is_forbidden")
        out[raw] = flag if isinstance(flag, bool) else None
    return out


def _intent_ids(item: ActionIntent) -> list[int]:
    body = item.args.get("body")
    raw = body.get("thing_ids") if isinstance(body, dict) else None
    if not isinstance(raw, list):
        return []
    return [v for v in raw if isinstance(v, int) and not isinstance(v, bool)]


class UnforbidRule:
    rule_id = RULE_ID

    def __init__(self) -> None:
        self.guard = RuleGuard(RULE_ID, UNFORBID_EVAL_TICKS)
        self.submissions: dict[int, int] = {}
        self.posted_tick: dict[int, int] = {}
        self.verified: set[int] = set()
        self.leased: set[int] = set()
        self.stuck: set[int] = set()
        self._events: list[StewardDecision] = []

    def drain_events(self) -> list[StewardDecision]:
        events, self._events = self._events, []
        return events

    def _event(self, event: str, tick: int, thing_id: int, evidence: dict[str, Any], effect: str) -> None:
        self._events.append(
            StewardDecision(
                rule_id=RULE_ID,
                event=event,
                game_tick=tick,
                target={"thing_ids": [thing_id]},
                evidence=evidence,
                desired_effect=effect,
            )
        )

    def _refresh(self, state: ColonyState) -> None:
        """Manual-touch leases and no-flip confirmations from the current things snapshot."""
        tick = state.game_tick
        flags = _forbidden_by_id(state)
        for thing_id in sorted(self.verified):
            if flags.get(thing_id) is True:
                self.verified.discard(thing_id)
                self.leased.add(thing_id)
                self.guard.telemetry.manual_touch += 1
                self._event(
                    "STEWARD_MANUAL_TOUCH",
                    tick,
                    thing_id,
                    {"snapshot_tick": tick, "is_forbidden": True},
                    "none (leased for the run)",
                )
        for thing_id, posted in list(self.posted_tick.items()):
            if flags.get(thing_id) is not True:
                if flags.get(thing_id) is False:
                    self.verified.add(thing_id)
                self.posted_tick.pop(thing_id, None)
                continue
            if tick - posted < UNFORBID_CONFIRM_TICKS:
                continue
            self.posted_tick.pop(thing_id, None)
            if self.submissions.get(thing_id, 0) >= UNFORBID_MAX_SUBMISSIONS and thing_id not in self.stuck:
                self.stuck.add(thing_id)
                self.guard.telemetry.stuck += 1
                self._event(
                    "STEWARD_STUCK",
                    tick,
                    thing_id,
                    {"snapshot_tick": tick, "submissions": self.submissions[thing_id]},
                    "none (stuck for the run)",
                )

    def propose(self, state: ColonyState, stronger: list[ActionIntent], *, day0_active: bool) -> list[Proposal]:
        tick = state.game_tick
        if state.things is None:
            return []
        self._refresh(state)
        if not self.guard.due(tick):
            return []
        if day0_active:
            self.guard.skip("day0_active")
            return []
        if state.derived.hostile_presence or state.derived.under_attack:
            self.guard.skip("hostiles")
            return []
        centroid = colonist_centroid(state)
        if centroid is None:
            self.guard.skip("no_colonist_position")
            return []
        self.guard.evaluated(tick)
        contested = {tid for item in stronger if item.kind == "set_forbidden" for tid in _intent_ids(item)}
        in_flight = set(self.posted_tick)
        picked: list[tuple[int, dict[str, Any]]] = []
        for row in state.things:
            found = unforbid_candidate(row, centroid)
            if found is None:
                continue
            thing_id = found[0]
            if thing_id in self.leased or thing_id in self.stuck or thing_id in in_flight:
                continue
            if self.submissions.get(thing_id, 0) >= UNFORBID_MAX_SUBMISSIONS:
                continue
            if thing_id in contested:
                self.guard.skip("contested")
                continue
            picked.append(found)
        if not picked:
            return []
        picked.sort(key=lambda item: item[0])
        picked = picked[:UNFORBID_MAX_IDS]
        ids = [thing_id for thing_id, _ev in picked]
        attempt = max(self.submissions.get(thing_id, 0) for thing_id in ids)
        key = f"steward:unforbid:{digest_ids(ids)}:n{attempt}"
        item = intent(
            source=STEWARD_SOURCE,
            priority=Priority.P9_OPTIONAL,
            kind="set_forbidden",
            semantic="set_forbidden",
            args={"body": {"thing_ids": ids, "map_id": state.map_id or 0, "forbidden": False}},
            created_game_tick=tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=key,
            cooldown_game_ticks=UNFORBID_COOLDOWN_TICKS,
        )
        decision = StewardDecision(
            rule_id=RULE_ID,
            game_tick=tick,
            target={"thing_ids": ids},
            evidence={
                "snapshot_tick": state.observation.observed_game_tick or tick,
                "centroid": list(centroid),
                "things": {str(thing_id): ev for thing_id, ev in picked},
            },
            desired_effect="is_forbidden false",
            owning_commitment_id=None,
            intent_id=item.intent_id,
            idempotency_key=key,
        )
        self.guard.telemetry.proposed += 1
        return [Proposal(item, decision)]

    def note(self, item: ActionIntent, result: ActionResult, outcome: MutationOutcome | None) -> str:
        label = self.guard.record(result, outcome)
        if label == "not_sent":
            return label
        ids = _intent_ids(item)
        for thing_id in ids:
            if label == "verified":
                self.verified.add(thing_id)
                self.posted_tick.pop(thing_id, None)
                self.submissions[thing_id] = self.submissions.get(thing_id, 0) + 1
                continue
            self.submissions[thing_id] = self.submissions.get(thing_id, 0) + 1
            self.posted_tick[thing_id] = item.created_game_tick
        return label
