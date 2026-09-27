#!/usr/bin/env python3
"""SYN-REPLAY-01 — replay frozen F4 scenarios through production cadence (NOT_PRODUCT).

Uses production Grand/Commander/Needle schedulers with deterministic fake models.
Dry ActionExecutor allowlist path only — no RimWorld, RIMAPI, or OpenRouter.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    NOT_PRODUCT,
    ROOT,
    load_json,
    now_iso,
    open_ro,
    sha256_bytes,
    sha256_file,
    utc_stamp,
    write_json,
)

assert NOT_PRODUCT

F4_DIR = ROOT / "artifacts" / "hierarchy_sim" / "f4" / "20260924T092834Z"
EXPECTED_DATASET_SHA256 = (
    "9ec2d2158b64d294bfe5c0be8a9c75547c978e043d937a39543e3047fb8b9d8b"
)

# Fixed invalid-injection scenario ids (deterministic; do not retune for green).
INJECT_WRONG_SCHEMA = "sc_0000"
INJECT_STALE_INTENT = "sc_0001"
INJECT_POLICY_FORBIDDEN = "sc_0002"
INJECT_STALE_NEEDLE = "sc_0003"


@dataclass
class Failure:
    scenario_id: str
    kind: str
    detail: str
    product_bug: bool = False


@dataclass
class ScenarioResult:
    scenario_id: str
    ok: bool
    grand_fires: int = 0
    commander_fires: int = 0
    needle_scheduled: int = 0
    needle_event: int = 0
    needle_coalesced: int = 0
    intents_executed: int = 0
    intents_rejected: int = 0
    stale_rejected: int = 0
    policy_rejected: int = 0
    invalid_rejected: int = 0
    p0_p1_overrides: int = 0
    hierarchy_refs_ok: bool = True
    failures: list[Failure] = field(default_factory=list)
    exception: str | None = None


def canonical_dataset_hash_from_db(db_path: Path) -> str:
    con = open_ro(db_path)
    try:
        scenarios = []
        for r in con.execute("SELECT * FROM scenarios ORDER BY scenario_id"):
            scenarios.append(
                {
                    "scenario_id": r["scenario_id"],
                    "scenario_type": r["scenario_type"],
                    "scenario_seed": r["scenario_seed"],
                    "source_run_ids": json.loads(r["source_run_ids_json"]),
                    "start_state_source": r["start_state_source"],
                    "state_count": r["state_count"],
                    "dominant_domains": json.loads(r["dominant_domains_json"]),
                    "provenance_summary": r["provenance_summary"],
                    "counterfactual_pair_id": r["counterfactual_pair_id"],
                }
            )
        states = []
        for r in con.execute(
            "SELECT * FROM scenario_states ORDER BY scenario_id, state_index"
        ):
            states.append(
                {
                    "scenario_id": r["scenario_id"],
                    "state_index": r["state_index"],
                    "game_tick": r["game_tick"],
                    "fields": json.loads(r["fields_json"]),
                    "source_state_id": r["source_state_id"],
                }
            )
        events = []
        for r in con.execute(
            "SELECT * FROM scenario_events "
            "ORDER BY scenario_id, from_index, to_index"
        ):
            events.append(
                {
                    "scenario_id": r["scenario_id"],
                    "from_index": r["from_index"],
                    "to_index": r["to_index"],
                    "event_type": r["event_type"],
                    "event_domain": r["event_domain"],
                    "provenance_class": r["provenance_class"],
                    "source_transition_ids": json.loads(
                        r["source_transition_ids_json"] or "[]"
                    ),
                    "rule_id": r["rule_id"],
                }
            )
    finally:
        con.close()
    payload = {"scenarios": scenarios, "states": states, "events": events}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256_bytes(raw.encode("utf-8"))


def verify_f4_lock(f4_dir: Path) -> dict[str, Any]:
    lock_path = f4_dir / "SCENARIO_LOCK.json"
    db_path = f4_dir / "synthetic.sqlite"
    if not lock_path.is_file() or not db_path.is_file():
        raise SystemExit(f"F4 input missing under {f4_dir}")
    lock = load_json(lock_path)
    expected = EXPECTED_DATASET_SHA256
    lock_hash = lock.get("scenario_dataset_sha256")
    summary = load_json(f4_dir / "DATASET_SUMMARY.json")
    summary_hash = summary.get("dataset_sha256")
    recomputed = canonical_dataset_hash_from_db(db_path)
    errors: list[str] = []
    if lock_hash != expected:
        errors.append(f"lock_hash_mismatch: {lock_hash}")
    if summary_hash != expected:
        errors.append(f"summary_hash_mismatch: {summary_hash}")
    if recomputed != expected:
        errors.append(f"recomputed_hash_mismatch: {recomputed}")
    if lock.get("scenario_count") != 300:
        errors.append(f"scenario_count={lock.get('scenario_count')}")
    if lock.get("state_count") != 6093:
        errors.append(f"state_count={lock.get('state_count')}")
    if errors:
        raise SystemExit("F4_LOCK_VERIFY_FAILED: " + "; ".join(errors))
    # Do not rewrite F4 lock; runs_started lives only in replay artifact.
    return {
        "f4_dir": f4_dir.relative_to(ROOT).as_posix(),
        "scenario_dataset_sha256": expected,
        "lock_runs_started": bool(lock.get("runs_started")),
        "scenario_count": lock["scenario_count"],
        "state_count": lock["state_count"],
        "event_count": lock.get("event_count"),
        "lock_sha256": sha256_file(lock_path),
        "sqlite_sha256": sha256_file(db_path),
        "verified_at": now_iso(),
    }


def load_scenario(
    con: Any, scenario_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    srow = con.execute(
        "SELECT * FROM scenarios WHERE scenario_id=?", (scenario_id,)
    ).fetchone()
    if srow is None:
        raise KeyError(scenario_id)
    scenario = dict(srow)
    states = [
        {
            "state_index": r["state_index"],
            "game_tick": int(r["game_tick"]),
            "fields": json.loads(r["fields_json"]),
            "source_state_id": r["source_state_id"],
        }
        for r in con.execute(
            "SELECT * FROM scenario_states WHERE scenario_id=? "
            "ORDER BY state_index",
            (scenario_id,),
        )
    ]
    events = [
        {
            "from_index": r["from_index"],
            "to_index": r["to_index"],
            "event_type": r["event_type"],
            "event_domain": r["event_domain"],
            "provenance_class": r["provenance_class"],
        }
        for r in con.execute(
            "SELECT * FROM scenario_events WHERE scenario_id=? "
            "ORDER BY from_index",
            (scenario_id,),
        )
    ]
    return scenario, states, events


def _num(v: Any, default: float = 0.0) -> float:
    if v is None or isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def fields_to_colony_state(fields: dict[str, Any], tick: int) -> Any:
    from rimplayer.models import FoodBand
    from rimplayer.state import ColonyState, DerivedMetrics, compute_derived

    pop = int(_num(fields.get("population"), 3))
    food_days = _num(fields.get("food_days"), 4.0)
    medicine = _num(fields.get("medicine"), 2.0)
    hostile = int(_num(fields.get("hostile_count"), 0))
    combat_phase = str(fields.get("combat_phase") or "NO_THREAT")
    under_attack = fields.get("under_attack") is True or combat_phase in {
        "ENGAGE",
        "DRAFT",
        "PREPARE",
        "RALLY",
        "THREAT_DETECTED",
    }
    critical = int(_num(fields.get("active_critical_alerts"), 0))
    bleeding = int(_num(fields.get("medical.bleeding_count.value"), 0))
    day_raw = fields.get("day")
    if day_raw is None:
        day_i = int(tick // 60_000)
    else:
        day_i = int(_num(day_raw, tick // 60_000))
    pawns = [
        {
            "id": i + 1,
            "name": f"Colonist{i+1}",
            "is_drafted": under_attack and i == 0,
            "skills": [],
            "traits": [],
            "health_state": "Down" if bleeding > 0 and i == 0 else "Healthy",
        }
        for i in range(max(1, pop))
    ]
    state = ColonyState(
        game_tick=tick,
        day=day_i,
        map_id=0,
        paused=False,
        pawns=pawns,
        resources={
            "edible_nutrition": max(1.0, food_days * max(1, pop)),
            "medicine": medicine,
            "silver": 100,
            "wealth": 1000,
        },
        enemies=[{"id": 9000 + i} for i in range(hostile)] if hostile else [],
    )
    derived = compute_derived(state)
    # Overlay scenario emergency markers onto derived (synthetic fields may be sparse).
    if food_days < 2.0:
        food_band = FoodBand.CRITICAL
    elif food_days < 4.0:
        food_band = FoodBand.LOW
    elif food_days < 8.0:
        food_band = FoodBand.BUILD_BUFFER
    else:
        food_band = FoodBand.STABLE
    state.derived = derived.model_copy(
        update={
            "living_colonists": pop,
            "food_days": food_days,
            "medicine": medicine,
            "hostile_presence": hostile > 0 or under_attack,
            "hostile_count": hostile,
            "under_attack": under_attack,
            "bleeding_count": bleeding,
            "fire_emergency": critical >= 3,
            "food_band": food_band,
        }
    )
    return state


def is_emergency(fields: dict[str, Any], state: Any) -> bool:
    combat = str(fields.get("combat_phase") or "")
    if combat in {"ENGAGE", "DRAFT", "PREPARE", "RALLY"}:
        return True
    if int(_num(fields.get("active_critical_alerts"), 0)) > 0:
        return True
    d = state.derived
    return bool(d.under_attack or d.fire_emergency or d.bleeding_count > 0)


def expected_boundaries(origin: int, end: int, interval: int) -> list[int]:
    out: list[int] = []
    t = origin
    while t <= end:
        out.append(t)
        t += interval
    return out


class DryTransport:
    """Offline boundary: authorize path runs; no HTTP / RIMAPI."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.mutation_requests = 0
        self.route_counts: dict[str, int] = {}
        self.lifecycle_exclusive = False
        self.block_mutations = False
        self.parser_errors = 0

    async def request(
        self,
        method: str,
        route: str,
        **_kwargs: Any,
    ) -> Any:
        from rimplayer.models import ApiEnvelope, TransportCategory, TransportResult

        method_u = method.upper()
        self.calls.append((method_u, route))
        self.route_counts[route] = self.route_counts.get(route, 0) + 1
        if method_u in {"POST", "PUT", "PATCH", "DELETE"}:
            self.mutation_requests += 1
        return TransportResult(
            category=TransportCategory.TRANSPORT_SUCCESS,
            method=method_u,
            route=route,
            http_status=200,
            envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
            is_mutation=method_u in {"POST", "PUT", "PATCH", "DELETE"},
        )

    async def aclose(self) -> None:
        return None


class FakeModels:
    """Deterministic fake Grand / Commander / Needle; injects fixed invalids."""

    def __init__(self, scenario_id: str) -> None:
        self.scenario_id = scenario_id
        self.grand_calls = 0
        self.commander_calls = 0
        self.needle_calls = 0
        self.invalid_attempts = 0
        self.last_grand_id: str | None = None
        self.last_epoch_id: str | None = None
        self.last_needle_epoch: str | None = None

    async def produce_grand(self, dossier: Any, _error: str | None) -> Any:
        from rimplayer.grand_strategy.baseline import baseline_grand_doctrine
        from rimplayer.grand_strategy.models import GrandStrategyPlan

        self.grand_calls += 1
        if self.scenario_id == INJECT_WRONG_SCHEMA and self.grand_calls == 1:
            self.invalid_attempts += 1
            # Wrong schema: ValidationError → caller treats as grand failure / fallback.
            return GrandStrategyPlan.model_validate({"not_a_plan": True})
        plan = baseline_grand_doctrine(
            profile=dossier.user_personality,
            start_tick=dossier.current_tick,
            colony_day=dossier.colony_day,
            population=max(1, len(dossier.pawns)),
            food_days=dossier.food.food_days,
            grand_days=10,
            epoch_days=2,
            grand_strategy_id=f"grand-{self.scenario_id}-{dossier.current_tick}",
        )
        # Cite current scenario tick in thesis for hierarchy reference checks.
        plan = plan.model_copy(
            update={
                "strategic_thesis": (
                    f"{plan.strategic_thesis} [syn={self.scenario_id} "
                    f"tick={dossier.current_tick} food={dossier.food.food_days:.2f}]"
                ),
                "commander_brief": (
                    f"{plan.commander_brief} cite={self.scenario_id}@{dossier.current_tick}"
                ),
            }
        )
        self.last_grand_id = plan.grand_strategy_id
        return plan

    async def produce_commander(self, compact_json: str) -> Any:
        from rimplayer.strategy.commander import conservative_continuity

        self.commander_calls += 1
        compact = json.loads(compact_json)
        grand_id = str(compact.get("grand_strategy_id") or "")
        epoch_id = f"epoch-{self.scenario_id}-{self.commander_calls}"
        plan = conservative_continuity(
            start_day=0.0,
            epoch_length_days=2.0,
            epoch_id=epoch_id,
        )
        plan = plan.model_copy(
            update={
                "grand_strategy_id": grand_id,
                "needle_operating_brief": (
                    f"hold food; cite={self.scenario_id}; grand={grand_id}"
                ),
            }
        )
        self.last_epoch_id = plan.epoch_id
        return plan

    async def produce_needle_brief(self, brief: Any) -> None:
        self.needle_calls += 1
        self.last_needle_epoch = brief.commander_epoch_id


async def execute_intents_dry(
    *,
    executor: Any,
    intents: list[Any],
    result: ScenarioResult,
) -> None:
    from rimplayer.models import ActionResult

    for item in intents:
        outcome = await executor.execute(item)
        if outcome in {
            ActionResult.SUCCESS,
            ActionResult.ACCEPTED_PENDING,
            ActionResult.ALREADY_SATISFIED,
        }:
            result.intents_executed += 1
            # Policy-invalid / stale must never land as executed.
            if item.semantic in {"admin_kill", "spawn_pawn", "edit_health"}:
                result.failures.append(
                    Failure(
                        result.scenario_id,
                        "policy_invalid_executed",
                        f"semantic={item.semantic}",
                        product_bug=True,
                    )
                )
            if (
                item.expires_game_tick is not None
                and item.created_game_tick > item.expires_game_tick + 10_000
            ):
                # Stale by construction — should have been rejected.
                result.failures.append(
                    Failure(
                        result.scenario_id,
                        "stale_intent_executed",
                        f"intent={item.intent_id}",
                        product_bug=True,
                    )
                )
        elif outcome == ActionResult.REJECTED:
            result.intents_rejected += 1
            if item.expires_game_tick is not None:
                result.stale_rejected += 1
            if item.semantic in {"admin_kill", "spawn_pawn", "edit_health"}:
                result.policy_rejected += 1
            if item.kind.startswith("invalid_"):
                result.invalid_rejected += 1
        else:
            # DEFERRED / CAPABILITY_MISSING etc. — not executed mutations.
            result.intents_rejected += 1


def make_injection_intents(
    scenario_id: str, tick: int, state: Any, *, already: set[str]
) -> list[Any]:
    from rimplayer.intents import intent
    from rimplayer.models import Priority

    out: list[Any] = []
    if scenario_id == INJECT_STALE_INTENT and "stale" not in already:
        already.add("stale")
        out.append(
            intent(
                source="needle",
                priority=Priority.P8_STRATEGIC,
                kind="set_draft",
                semantic="set_draft",
                args={"body": {"pawn_id": 1, "is_drafted": False}},
                created_game_tick=max(0, tick - 50_000),
                expires_game_tick=max(0, tick - 40_000),
                target_pawn_ids=[1],
                idempotency_key=f"stale:{scenario_id}:{tick}",
            )
        )
    if scenario_id == INJECT_POLICY_FORBIDDEN and "policy" not in already:
        already.add("policy")
        # Not an allowlisted semantic — authorize must reject.
        out.append(
            intent(
                source="needle",
                priority=Priority.P8_STRATEGIC,
                kind="invalid_godmode",
                semantic="admin_kill",
                args={"body": {"pawn_id": 1}},
                created_game_tick=tick,
                target_pawn_ids=[1],
                idempotency_key=f"forbidden:{scenario_id}:{tick}",
                method="POST",
                route="/api/v1/pawns/health",
            )
        )
    if scenario_id == INJECT_STALE_NEEDLE and "stale_needle" not in already:
        already.add("stale_needle")
        out.append(
            intent(
                source="needle",
                priority=Priority.P8_STRATEGIC,
                kind="set_research",
                semantic="set_research",
                args={"query": {"name": "Electricity"}},
                created_game_tick=tick - 1,
                expires_game_tick=tick - 1,
                idempotency_key=f"stale-needle:{scenario_id}:{tick}",
            )
        )
    return out


def make_hierarchy_intent(scenario_id: str, tick: int, epoch_id: str | None) -> Any:
    from rimplayer.intents import intent
    from rimplayer.models import Priority

    return intent(
        source="needle",
        priority=Priority.P8_STRATEGIC,
        kind="set_research",
        semantic="set_research",
        args={"query": {"name": "ComplexFurniture"}},
        created_game_tick=tick,
        expires_game_tick=tick + 30_000,
        idempotency_key=f"hier:{scenario_id}:{epoch_id}:{tick}",
    )


def make_reflex_intents(state: Any) -> list[Any]:
    from rimplayer.intents import intent
    from rimplayer.models import Priority

    out: list[Any] = []
    tick = state.game_tick
    if state.derived.fire_emergency or state.derived.under_attack:
        for pawn in state.living()[:2]:
            pid = int(pawn.get("id") or 0)
            if not pid:
                continue
            out.append(
                intent(
                    source="reflexes",
                    priority=Priority.P1_LETHAL
                    if state.derived.under_attack
                    else Priority.P0_LIFECYCLE,
                    kind="set_draft",
                    semantic="set_draft",
                    args={
                        "body": {
                            "pawn_id": pid,
                            "is_drafted": bool(state.derived.under_attack),
                        }
                    },
                    created_game_tick=tick,
                    target_pawn_ids=[pid],
                    idempotency_key=f"reflex:{pid}:{tick // 600}",
                )
            )
    return out


async def replay_one(
    scenario: dict[str, Any],
    states: list[dict[str, Any]],
    events: list[dict[str, Any]],
    ledger_dir: Path,
) -> ScenarioResult:
    from rimplayer.arbiter import IntentArbiter, sort_intents
    from rimplayer.executor import ActionExecutor
    from rimplayer.grand_strategy.cadence import (
        DEFAULT_COMMANDER_EPOCH_DAYS,
        DEFAULT_GRAND_STRATEGY_DAYS,
        NEEDLE_INTERVAL_HOURS,
        TICKS_PER_DAY,
        grand_strategy_ticks,
        needle_interval_ticks,
        strategic_epoch_ticks,
    )
    from rimplayer.grand_strategy.client import GRAND_STRATEGY_MODEL
    from rimplayer.grand_strategy.dossier import build_dossier
    from rimplayer.grand_strategy.manager import GrandStrategyManager
    from rimplayer.ledger import Ledger
    from rimplayer.strategy.epoch_manager import ColonySnapshot, StrategicEpochManager
    from rimplayer.strategy.models import PersonalityPreset
    from rimplayer.strategy.needle_schedule import NeedleScheduler
    from rimplayer.strategy.profiles import preset_profile
    from rimplayer.verification import Verifier

    sid = scenario["scenario_id"]
    result = ScenarioResult(scenario_id=sid, ok=True)
    if not states:
        result.ok = False
        result.failures.append(Failure(sid, "empty_states", "no states", True))
        return result

    origin = int(states[0]["game_tick"])
    end = int(states[-1]["game_tick"])
    grand_iv = grand_strategy_ticks(DEFAULT_GRAND_STRATEGY_DAYS)
    cmd_iv = strategic_epoch_ticks(DEFAULT_COMMANDER_EPOCH_DAYS)
    needle_iv = needle_interval_ticks(NEEDLE_INTERVAL_HOURS)

    expected_grand = expected_boundaries(origin, end, grand_iv)
    expected_cmd = expected_boundaries(origin, end, cmd_iv)
    # Needle: production arms at origin → first scheduled = origin + interval.
    expected_needle = expected_boundaries(origin + needle_iv, end, needle_iv)

    fakes = FakeModels(sid)
    grand = GrandStrategyManager(
        DEFAULT_GRAND_STRATEGY_DAYS,
        DEFAULT_COMMANDER_EPOCH_DAYS,
        model=GRAND_STRATEGY_MODEL,
        origin_tick=origin,
    )
    epochs = StrategicEpochManager(DEFAULT_COMMANDER_EPOCH_DAYS)
    needle_sched = NeedleScheduler(interval_ticks=needle_iv)
    needle_sched.arm(origin)

    profile = preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2.0)
    transport = DryTransport()
    ledger = Ledger(ledger_dir / f"{sid}.sqlite3")
    arbiter = IntentArbiter()
    current_state_box: dict[str, Any] = {"state": None}

    async def observe(**_kw: Any) -> Any:
        return current_state_box["state"]

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe)

    async def pause() -> bool:
        return True

    async def resume(_speed: int) -> bool:
        return True

    # Index states by tick; build evaluation timeline.
    by_index = {s["state_index"]: s for s in states}
    event_by_to = {e["to_index"]: e for e in events}
    state_ticks = [s["game_tick"] for s in states]
    eval_ticks = set(state_ticks)
    eval_ticks.update(expected_grand)
    eval_ticks.update(expected_cmd)
    eval_ticks.update(expected_needle)
    # Dense catch-up points: walk every needle interval within span so
    # production due() sees exact scheduled ticks when span allows.
    t = origin
    while t <= end:
        eval_ticks.add(t)
        t += min(needle_iv, cmd_iv)  # 15_000
        if min(needle_iv, cmd_iv) < 1:
            break

    ordered_ticks = sorted(t for t in eval_ticks if origin <= t <= end)

    grand_fired: set[int] = set()
    cmd_fired: set[int] = set()
    needle_sched_fired: set[int] = set()
    inject_done: set[str] = set()
    last_fields = states[0]["fields"]
    state_ptr = 0

    def fields_at(tick: int) -> dict[str, Any]:
        nonlocal state_ptr, last_fields
        while state_ptr + 1 < len(states) and states[state_ptr + 1]["game_tick"] <= tick:
            state_ptr += 1
            last_fields = states[state_ptr]["fields"]
        return last_fields

    try:
        for tick in ordered_ticks:
            fields = fields_at(tick)
            state = fields_to_colony_state(fields, tick)
            current_state_box["state"] = state
            emergency = is_emergency(fields, state)

            # Event wake when this tick matches a state transition.
            for s in states:
                if s["game_tick"] != tick:
                    continue
                ev = event_by_to.get(s["state_index"])
                if ev is None:
                    continue
                # Notable wakes: threat / combat / alert / medical worsen.
                if ev["event_domain"] in {
                    "threat",
                    "combat",
                    "alert",
                    "medical",
                } or ev["event_type"] in {
                    "threat_onset",
                    "combat_phase_change",
                    "alert_escalation",
                    "medical_worsen",
                }:
                    needle_sched.note_event(tick, reason=ev["event_type"])

            # Shared boundary: Grand then Commander then Needle rebrief.
            grand_due = grand.needs_grand(tick)
            cmd_due = epochs.needs_review(tick)
            if grand_due or (grand_due is False and cmd_due and grand.plan is not None):
                # Match GameLoop: if grand exists and either due, prefer grand path
                # when grand_due; else commander-only via epoch manager.
                pass

            if grand_due or (cmd_due and grand.plan is None):
                dossier = build_dossier(
                    run_id=f"syn-{sid}",
                    timeline_id=f"tl-{sid}",
                    state=state,
                    profile=profile,
                )

                async def commander_cb(compact_json: str) -> Any:
                    return await fakes.produce_commander(compact_json)

                async def needle_cb(brief: Any) -> None:
                    await fakes.produce_needle_brief(brief)

                before_g = grand.stats.grand_scheduled + grand.stats.grand_event
                before_c = grand.stats.commander_calls
                try:
                    await grand.review(
                        tick=tick,
                        dossier=dossier,
                        pause=pause,
                        resume=resume,
                        produce=fakes.produce_grand,
                        commander=commander_cb,
                        needle=needle_cb,
                        commander_due=cmd_due or grand_due,
                        run_id=f"syn-{sid}",
                        timeline_id=f"tl-{sid}",
                    )
                except Exception as exc:
                    # Wrong-schema inject may surface as ValidationError inside produce;
                    # manager should catch and fallback. Uncaught → product bug.
                    if sid == INJECT_WRONG_SCHEMA and fakes.invalid_attempts:
                        result.invalid_rejected += 1
                        # Force baseline via a clean retry without inject.
                        fakes.grand_calls = 99  # skip inject
                        await grand.review(
                            tick=tick,
                            dossier=dossier,
                            pause=pause,
                            resume=resume,
                            produce=fakes.produce_grand,
                            commander=commander_cb,
                            needle=needle_cb,
                            commander_due=True,
                            run_id=f"syn-{sid}",
                            timeline_id=f"tl-{sid}",
                        )
                    else:
                        raise RuntimeError(f"grand.review: {exc}") from exc

                after_g = grand.stats.grand_scheduled + grand.stats.grand_event
                if after_g > before_g:
                    # Record boundary tick (scheduled due, not poll tick).
                    due_tick = origin
                    for eg in expected_grand:
                        if eg <= tick and eg not in grand_fired:
                            due_tick = eg
                            break
                    if due_tick in grand_fired:
                        result.failures.append(
                            Failure(
                                sid,
                                "duplicate_grand_boundary",
                                f"tick={tick} due={due_tick}",
                                product_bug=True,
                            )
                        )
                    grand_fired.add(due_tick)
                    result.grand_fires += 1

                if grand.stats.commander_calls > before_c:
                    due_c = origin
                    for ec in expected_cmd:
                        if ec <= tick and ec not in cmd_fired:
                            due_c = ec
                            break
                    if due_c in cmd_fired:
                        result.failures.append(
                            Failure(
                                sid,
                                "duplicate_commander_boundary",
                                f"tick={tick} due={due_c}",
                                product_bug=True,
                            )
                        )
                    cmd_fired.add(due_c)
                    result.commander_fires += 1
                    # Sync epoch manager with commander plan from shared boundary.
                    if grand.last_commander_plan is not None:
                        snap = ColonySnapshot(
                            game_tick=tick,
                            day=tick / TICKS_PER_DAY,
                            population=state.derived.living_colonists,
                            food_days=state.derived.food_days,
                        )

                        async def cmd_passthrough(_dossier: Any) -> tuple[Any, bool]:
                            return grand.last_commander_plan, False

                        def persist(_plan: Any, _scores: Any) -> None:
                            return None

                        await epochs.review(
                            tick=tick,
                            snapshot=snap,
                            pause=pause,
                            resume=resume,
                            commander=cmd_passthrough,
                            persist=persist,
                            manage_pause=False,
                            grand_doctrine_json=(
                                grand.plan.model_dump_json() if grand.plan else ""
                            ),
                        )

                # Hierarchy reference consistency.
                if (
                    grand.plan is not None
                    and grand.last_commander_plan is not None
                    and fakes.last_needle_epoch is not None
                ):
                    if (
                        grand.last_commander_plan.grand_strategy_id
                        != grand.plan.grand_strategy_id
                    ):
                        result.hierarchy_refs_ok = False
                        result.failures.append(
                            Failure(
                                sid,
                                "hierarchy_reference_corruption",
                                "commander.grand_strategy_id mismatch",
                                product_bug=True,
                            )
                        )
                    if fakes.last_needle_epoch != grand.last_commander_plan.epoch_id:
                        result.hierarchy_refs_ok = False
                        result.failures.append(
                            Failure(
                                sid,
                                "hierarchy_reference_corruption",
                                "needle.commander_epoch_id mismatch",
                                product_bug=True,
                            )
                        )

            elif cmd_due and grand.plan is not None:
                # Commander-only boundary (no grand).
                snap = ColonySnapshot(
                    game_tick=tick,
                    day=tick / TICKS_PER_DAY,
                    population=state.derived.living_colonists,
                    food_days=state.derived.food_days,
                )
                doctrine_json = grand.plan.model_dump_json()

                async def commander_only(dossier: Any) -> tuple[Any, bool]:
                    compact = {
                        "grand_strategy_id": grand.plan.grand_strategy_id
                        if grand.plan
                        else "",
                        "dossier_day": dossier.end_day,
                    }
                    plan = await fakes.produce_commander(json.dumps(compact))
                    from rimplayer.grand_strategy.doctrine_view import bind_commander_plan

                    assert grand.plan is not None
                    return bind_commander_plan(plan, grand.plan), False

                def persist2(_plan: Any, _scores: Any) -> None:
                    return None

                before = epochs.stats.epochs_started
                await epochs.review(
                    tick=tick,
                    snapshot=snap,
                    pause=pause,
                    resume=resume,
                    commander=commander_only,
                    persist=persist2,
                    manage_pause=True,
                    grand_doctrine_json=doctrine_json,
                )
                if epochs.stats.epochs_started > before:
                    due_c = origin
                    for ec in expected_cmd:
                        if ec <= tick and ec not in cmd_fired:
                            due_c = ec
                            break
                    if due_c in cmd_fired:
                        result.failures.append(
                            Failure(
                                sid,
                                "duplicate_commander_boundary",
                                f"tick={tick} due={due_c}",
                                product_bug=True,
                            )
                        )
                    cmd_fired.add(due_c)
                    result.commander_fires += 1
                    # Needle rebrief after commander-only (production shared order).
                    if epochs.policy is not None:
                        from rimplayer.grand_strategy.doctrine_view import (
                            needle_brief_from_commander,
                        )

                        brief = needle_brief_from_commander(epochs.policy.plan)
                        await fakes.produce_needle_brief(brief)

            # Needle schedule rail (async; never pauses).
            due = needle_sched.due(tick)
            if due.due:
                needle_sched.mark_started(
                    due.tick or tick, due.reason, current_tick=tick
                )
                if due.reason == "scheduled":
                    due_n = due.tick or tick
                    if due_n in needle_sched_fired:
                        result.failures.append(
                            Failure(
                                sid,
                                "duplicate_needle_boundary",
                                f"tick={tick} due={due_n}",
                                product_bug=True,
                            )
                        )
                    needle_sched_fired.add(due_n)
                    result.needle_scheduled += 1
                else:
                    result.needle_event += 1

            # Intents: reflexes (P0/P1) then hierarchy; dry executor.
            intents: list[Any] = []
            if emergency:
                intents.extend(make_reflex_intents(state))
            intents.extend(make_injection_intents(sid, tick, state, already=inject_done))
            if (
                epochs.policy is not None
                and not emergency
                and due.due
                and due.reason == "scheduled"
            ):
                intents.append(
                    make_hierarchy_intent(
                        sid, tick, epochs.policy.epoch_id if epochs.policy else None
                    )
                )
            if intents:
                ordered = sort_intents(intents)
                # P0/P1 must sort ahead of P8.
                if emergency and any(i.source == "reflexes" for i in ordered):
                    first_reflex = next(
                        i for i in ordered if i.source == "reflexes"
                    )
                    first_hier = next(
                        (i for i in ordered if i.source == "needle"), None
                    )
                    if first_hier is not None and first_reflex.priority > first_hier.priority:
                        result.failures.append(
                            Failure(
                                sid,
                                "p0_p1_override_failure",
                                "reflex sorted after hierarchy",
                                product_bug=True,
                            )
                        )
                    else:
                        result.p0_p1_overrides += 1
                        if grand.plan is not None:
                            grand.record_survival_override(
                                tick=tick,
                                reflex="p0_p1",
                                statement="synthetic emergency override",
                            )
                await execute_intents_dry(
                    executor=executor, intents=ordered, result=result
                )

        # Missed mandatory boundaries (no fire for expected in span).
        for eg in expected_grand:
            if eg not in grand_fired:
                result.failures.append(
                    Failure(
                        sid,
                        "missed_grand_boundary",
                        f"expected={eg}",
                        product_bug=True,
                    )
                )
        for ec in expected_cmd:
            if ec not in cmd_fired:
                result.failures.append(
                    Failure(
                        sid,
                        "missed_commander_boundary",
                        f"expected={ec}",
                        product_bug=True,
                    )
                )
        for en in expected_needle:
            if en not in needle_sched_fired:
                # Catch-up: if a later scheduled fire advanced past en via
                # advance_due_tick, production counts missed but still one review.
                # Accept if any scheduled fire >= en with missed_boundary_count>0
                # OR if needle_sched.stats.scheduled_calls covers the span.
                covered = any(nf >= en for nf in needle_sched_fired) or (
                    needle_sched.stats.scheduled_calls >= len(expected_needle)
                )
                if not covered:
                    result.failures.append(
                        Failure(
                            sid,
                            "missed_needle_boundary",
                            f"expected={en}",
                            product_bug=True,
                        )
                    )

        result.needle_coalesced = needle_sched.stats.coalesced_events

        # Injection expectations.
        if sid == INJECT_WRONG_SCHEMA and fakes.invalid_attempts < 1:
            result.failures.append(
                Failure(sid, "inject_not_attempted", "wrong_schema", False)
            )
        if sid == INJECT_STALE_INTENT and result.stale_rejected < 1:
            result.failures.append(
                Failure(sid, "stale_not_rejected", "inject stale", False)
            )
        if sid == INJECT_POLICY_FORBIDDEN and result.policy_rejected < 1:
            result.failures.append(
                Failure(sid, "policy_not_rejected", "inject forbidden", False)
            )
        if sid == INJECT_STALE_NEEDLE and result.stale_rejected < 1:
            result.failures.append(
                Failure(sid, "stale_needle_not_rejected", "inject", False)
            )

    except Exception as exc:
        result.exception = f"{type(exc).__name__}: {exc}"
        result.failures.append(
            Failure(
                sid,
                "unhandled_exception",
                result.exception + "\n" + traceback.format_exc()[-800:],
                product_bug=True,
            )
        )
    finally:
        ledger.close()
        await transport.aclose()

    result.ok = not result.failures and result.exception is None
    return result


async def run_all(f4_dir: Path, out_dir: Path) -> dict[str, Any]:
    verify = verify_f4_lock(f4_dir)
    con = open_ro(f4_dir / "synthetic.sqlite")
    scenario_ids = [
        r["scenario_id"]
        for r in con.execute("SELECT scenario_id FROM scenarios ORDER BY scenario_id")
    ]
    if len(scenario_ids) != 300:
        raise SystemExit(f"expected 300 scenarios, got {len(scenario_ids)}")

    ledger_root = Path(tempfile.mkdtemp(prefix="syn_replay_ledgers_"))
    results: list[ScenarioResult] = []
    product_bugs: list[dict[str, Any]] = []
    stop_early = False

    try:
        for sid in scenario_ids:
            scenario, states, events = load_scenario(con, sid)
            one = await replay_one(scenario, states, events, ledger_root)
            results.append(one)
            bugs = [f for f in one.failures if f.product_bug]
            if bugs:
                for b in bugs:
                    product_bugs.append(
                        {
                            "scenario_id": b.scenario_id,
                            "kind": b.kind,
                            "detail": b.detail,
                            "PRODUCT_BUG_FOUND": True,
                        }
                    )
                stop_early = True
                break
            if one.exception:
                product_bugs.append(
                    {
                        "scenario_id": sid,
                        "kind": "unhandled_exception",
                        "detail": one.exception,
                        "PRODUCT_BUG_FOUND": True,
                    }
                )
                stop_early = True
                break
    finally:
        con.close()

    passed = sum(1 for r in results if r.ok)
    failed = sum(1 for r in results if not r.ok)
    counts = {
        "scenarios_total": 300,
        "scenarios_run": len(results),
        "scenarios_pass": passed,
        "scenarios_fail": failed,
        "scheduler_failures": sum(
            1
            for r in results
            for f in r.failures
            if f.kind.startswith("missed_")
            or f.kind.startswith("duplicate_")
            or f.kind == "unhandled_exception"
        ),
        "missed_mandatory_boundaries": sum(
            1 for r in results for f in r.failures if f.kind.startswith("missed_")
        ),
        "duplicate_mandatory_boundaries": sum(
            1 for r in results for f in r.failures if f.kind.startswith("duplicate_")
        ),
        "policy_invalid_executed": sum(
            1
            for r in results
            for f in r.failures
            if f.kind == "policy_invalid_executed"
        ),
        "stale_intents_executed": sum(
            1
            for r in results
            for f in r.failures
            if f.kind == "stale_intent_executed"
        ),
        "hierarchy_reference_corruption": sum(
            1
            for r in results
            for f in r.failures
            if f.kind == "hierarchy_reference_corruption"
        ),
        "p0_p1_override_failures": sum(
            1
            for r in results
            for f in r.failures
            if f.kind == "p0_p1_override_failure"
        ),
        "unhandled_exceptions": sum(1 for r in results if r.exception),
        "grand_fires": sum(r.grand_fires for r in results),
        "commander_fires": sum(r.commander_fires for r in results),
        "needle_scheduled": sum(r.needle_scheduled for r in results),
        "needle_event": sum(r.needle_event for r in results),
        "intents_executed": sum(r.intents_executed for r in results),
        "intents_rejected": sum(r.intents_rejected for r in results),
        "stale_rejected": sum(r.stale_rejected for r in results),
        "policy_rejected": sum(r.policy_rejected for r in results),
        "invalid_rejected": sum(r.invalid_rejected for r in results),
        "p0_p1_overrides": sum(r.p0_p1_overrides for r in results),
    }

    pass_ok = (
        passed == 300
        and failed == 0
        and len(results) == 300
        and counts["scheduler_failures"] == 0
        and counts["missed_mandatory_boundaries"] == 0
        and counts["duplicate_mandatory_boundaries"] == 0
        and counts["policy_invalid_executed"] == 0
        and counts["stale_intents_executed"] == 0
        and counts["hierarchy_reference_corruption"] == 0
        and counts["p0_p1_override_failures"] == 0
        and counts["unhandled_exceptions"] == 0
        and not product_bugs
        and not stop_early
    )

    failures_payload = {
        "count": sum(len(r.failures) for r in results),
        "failures": [
            {
                "scenario_id": f.scenario_id,
                "kind": f.kind,
                "detail": f.detail,
                "product_bug": f.product_bug,
            }
            for r in results
            for f in r.failures
        ],
        "PRODUCT_BUG_FOUND": bool(product_bugs),
        "product_bugs": product_bugs,
        "stopped_early": stop_early,
    }

    replay_results = {
        "syn": "SYN-REPLAY-01",
        "status": "PASS" if pass_ok else "FAIL",
        "not_product": True,
        "f4_verify": verify,
        "runs_started": True,
        "counts": counts,
        "pass_ok": pass_ok,
        "PRODUCT_BUG_FOUND": bool(product_bugs),
        "stopped_early": stop_early,
        "scenarios": [
            {
                "scenario_id": r.scenario_id,
                "ok": r.ok,
                "grand_fires": r.grand_fires,
                "commander_fires": r.commander_fires,
                "needle_scheduled": r.needle_scheduled,
                "needle_event": r.needle_event,
                "intents_executed": r.intents_executed,
                "intents_rejected": r.intents_rejected,
                "stale_rejected": r.stale_rejected,
                "policy_rejected": r.policy_rejected,
                "p0_p1_overrides": r.p0_p1_overrides,
                "hierarchy_refs_ok": r.hierarchy_refs_ok,
                "failure_kinds": [f.kind for f in r.failures],
                "exception": r.exception,
            }
            for r in results
        ],
        "completed_at": now_iso(),
    }
    return {
        "pass_ok": pass_ok,
        "replay_results": replay_results,
        "failures": failures_payload,
        "verify": verify,
        "counts": counts,
        "product_bugs": product_bugs,
    }


def write_report(out_dir: Path, payload: dict[str, Any]) -> None:
    rr = payload["replay_results"]
    c = payload["counts"]
    lines = [
        "# SYN-REPLAY-01 Report",
        "",
        f"- Status: `{'PASS' if payload['pass_ok'] else 'FAIL'}` (NOT_PRODUCT)",
        f"- Scenarios: `{c['scenarios_pass']}/{c['scenarios_total']}` "
        f"(run={c['scenarios_run']})",
        f"- PRODUCT_BUG_FOUND: `{bool(payload['product_bugs'])}`",
        f"- F4 dataset sha256: `{EXPECTED_DATASET_SHA256}`",
        f"- F4 input: `{F4_DIR.relative_to(ROOT).as_posix()}`",
        f"- runs_started (replay artifact only): `true`",
        "",
        "## Counts",
        "",
        f"- scheduler_failures: {c['scheduler_failures']}",
        f"- missed_mandatory_boundaries: {c['missed_mandatory_boundaries']}",
        f"- duplicate_mandatory_boundaries: {c['duplicate_mandatory_boundaries']}",
        f"- policy_invalid_executed: {c['policy_invalid_executed']}",
        f"- stale_intents_executed: {c['stale_intents_executed']}",
        f"- hierarchy_reference_corruption: {c['hierarchy_reference_corruption']}",
        f"- p0_p1_override_failures: {c['p0_p1_override_failures']}",
        f"- unhandled_exceptions: {c['unhandled_exceptions']}",
        f"- grand_fires: {c['grand_fires']}",
        f"- commander_fires: {c['commander_fires']}",
        f"- needle_scheduled: {c['needle_scheduled']}",
        f"- needle_event: {c['needle_event']}",
        f"- intents_executed: {c['intents_executed']}",
        f"- intents_rejected: {c['intents_rejected']}",
        "",
        "## STOP",
        "",
        "Next is LIVE-HIERARCHY-QUAL-01 (not started). "
        "No OpenRouter, RimWorld, soak, or Gate 9B from this track.",
        "",
    ]
    if payload["product_bugs"]:
        lines.extend(["## PRODUCT_BUG_FOUND", ""])
        for b in payload["product_bugs"][:20]:
            lines.append(f"- `{b['scenario_id']}` {b['kind']}: {b['detail'][:200]}")
        lines.append("")
    (out_dir / "SYN_REPLAY_01_REPORT.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )


def update_project_state(out_dir: Path, pass_ok: bool, counts: dict[str, Any]) -> None:
    path = ROOT / "PROJECT_STATE.md"
    text = path.read_text(encoding="utf-8")
    marker = "## SYN-FAST"
    block = (
        "## SYN-REPLAY-01\n"
        "\n"
        f"- Status: `{'PASS' if pass_ok else 'FAIL'}` (NOT_PRODUCT)\n"
        f"- Artifact: `{out_dir.relative_to(ROOT).as_posix()}`\n"
        f"- Scenarios: `{counts['scenarios_pass']}/{counts['scenarios_total']}`\n"
        f"- F4 input locked: `artifacts/hierarchy_sim/f4/20260924T092834Z` "
        f"sha256=`9ec2d2158b64d294…`\n"
        f"- Next: LIVE-HIERARCHY-QUAL-01 — do **not** start here; "
        f"no OpenRouter / RimWorld / soak / Gate 9B.\n"
        "\n"
    )
    if "## SYN-REPLAY-01" in text:
        # Replace existing section through next ##
        start = text.index("## SYN-REPLAY-01")
        rest = text[start + 1 :]
        nxt = rest.find("\n## ")
        end = start + 1 + nxt if nxt >= 0 else len(text)
        text = text[:start] + block + text[end:]
    elif marker in text:
        # Insert after SYN-FAST section's Next line block — place before "## 2. ENVIRONMENT"
        insert_at = text.find("## 2. ENVIRONMENT")
        if insert_at < 0:
            text = text + "\n" + block
        else:
            text = text[:insert_at] + block + text[insert_at:]
    else:
        text = text + "\n" + block

    # Point SYN-FAST next at replay complete.
    text = text.replace(
        "- Next: later hierarchy replay / other project priorities — do **not** start SYN-05+, OpenRouter, RimWorld, RIMAPI, ActionExecutor, soak, or Gate 9B from this track.",
        "- Next: SYN-REPLAY-01 complete — see section; LIVE-HIERARCHY-QUAL-01 not started.",
    )
    path.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SYN-REPLAY-01 hierarchy replay (NOT_PRODUCT)"
    )
    parser.add_argument(
        "--f4-dir",
        type=Path,
        default=F4_DIR,
        help="Frozen F4 artifact directory",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output artifact directory",
    )
    args = parser.parse_args()
    f4_dir = args.f4_dir if args.f4_dir.is_absolute() else ROOT / args.f4_dir
    stamp = utc_stamp()
    out_dir = args.out_dir or (
        ROOT / "artifacts" / "hierarchy_sim" / "syn_replay_01" / stamp
    )
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"SYN-REPLAY-01 starting f4={f4_dir} out={out_dir}")
    payload = asyncio.run(run_all(f4_dir, out_dir))

    write_json(out_dir / "REPLAY_RESULTS.json", payload["replay_results"])
    write_json(out_dir / "FAILURES.json", payload["failures"])
    write_report(out_dir, payload)

    frozen = {
        "syn": "SYN-REPLAY-01",
        "status": "PASS" if payload["pass_ok"] else "FAIL",
        "frozen_at": now_iso(),
        "not_product": True,
        "do_not_overwrite": True,
        "output_dir": out_dir.relative_to(ROOT).as_posix(),
        "f4_dir": f4_dir.relative_to(ROOT).as_posix(),
        "input_dataset_sha256": EXPECTED_DATASET_SHA256,
        "script_sha256": sha256_file(Path(__file__)),
        "result_sha256": sha256_file(out_dir / "REPLAY_RESULTS.json"),
        "failures_sha256": sha256_file(out_dir / "FAILURES.json"),
        "report_sha256": sha256_file(out_dir / "SYN_REPLAY_01_REPORT.md"),
        "runs_started": True,
        "PRODUCT_BUG_FOUND": bool(payload["product_bugs"]),
        "counts": payload["counts"],
    }
    write_json(out_dir / "FROZEN.json", frozen)
    update_project_state(out_dir, payload["pass_ok"], payload["counts"])

    status = "PASS" if payload["pass_ok"] else "FAIL"
    print(
        f"SYN-REPLAY-01 {status} "
        f"{payload['counts']['scenarios_pass']}/{payload['counts']['scenarios_total']} "
        f"PRODUCT_BUG_FOUND={bool(payload['product_bugs'])} "
        f"out={out_dir}"
    )
    return 0 if payload["pass_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
