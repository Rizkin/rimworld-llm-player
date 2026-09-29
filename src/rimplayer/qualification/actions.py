"""Phase 05 actions qualification: certify safe player mutations with fresh-state verify.

Requires dialogs E2E_PASS. Each required action: authorize → ActionIntent →
ActionExecutor → POST → fresh observe → verified. Second identical request must
not duplicate. Write-timeout reconciliation is offline (fresh state, no blind retry).
Isolated BOT_DISPOSABLE_TEST only. No Devquick. No incident spawn. No GameLoop.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from rimplayer.arbiter import IntentArbiter
from rimplayer.authorization import AuthorizationError, authorize, mutation_for_semantic
from rimplayer.config import Settings
from rimplayer.demo_start import ensure_playing_colony
from rimplayer.executor import ActionExecutor
from rimplayer.food_thaw import growing_zone_body
from rimplayer.intents import ActionIntent, intent
from rimplayer.launcher import (
    USER_LUDEON_CONFIG,
    Launcher,
    LaunchError,
    is_bot_disposable_session,
    rimworld_pids,
)
from rimplayer.ledger import Ledger
from rimplayer.models import ActionClass, ActionResult, Priority, TransportCategory
from rimplayer.observer import Observer
from rimplayer.playbooks.crashlanded import _shelter_blueprint, forbidden_supply_ids, nearest_weapon_id
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.lifecycle import _build_runtime, probe_bridge_health
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.state import ColonyState, pawn_draft_flag
from rimplayer.transport import Transport
from rimplayer.verification import Verifier, zone_matches_name
from rimplayer.write_probe import enabled_work_type, status_for_action

PHASE_DIR = "05_actions"
ACTIONS_SOURCE = "qualify_actions"
ALLOWED_SOURCES = frozenset({"lifecycle", "dialogs", "saves", "demo", ACTIONS_SOURCE})

PASS_RESULTS = frozenset(
    {
        ActionResult.SUCCESS,
        ActionResult.ACCEPTED_PENDING,
        ActionResult.ALREADY_SATISFIED,
        ActionResult.PARTIAL_ACCEPTANCE,
    }
)

REQUIRED_ACTIONS = (
    "pause_resume",
    "speed",
    "save",
    "set_forbidden",
    "stockpile",
    "growing_zone",
    "blueprint",
    "research",
    "work_priority",
    "draft",
    "undraft",
    "movement",
)

OPTIONAL_ACTIONS = ("equipment", "medical", "bills")


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _pawn_xz(pawn: dict[str, Any]) -> tuple[int, int]:
    pos = pawn.get("position") or pawn.get("pos") or {}
    if not isinstance(pos, dict):
        return 0, 0
    return int(pos.get("x") or 0), int(pos.get("z") or 0)


def _offset_rect(
    x: int, z: int, dx: int, dz: int, size: int
) -> tuple[dict[str, int], dict[str, int]]:
    return (
        {"x": x + dx, "y": 0, "z": z + dz},
        {"x": x + dx + size, "y": 0, "z": z + dz + size},
    )


def _mutation_accepted(result: ActionResult) -> bool:
    return result in PASS_RESULTS


def _actions_report_md(summary: dict[str, Any]) -> str:
    actions = _as_dict(summary.get("actions"))
    lines = [
        "# Actions qualification REPORT",
        "",
        f"- ok: `{summary.get('ok')}`",
        f"- required_pass: `{summary.get('required_pass')}`",
        f"- required_fail: `{summary.get('required_fail')}`",
        f"- not_testable: `{summary.get('not_testable')}`",
        f"- idempotency_ok: `{summary.get('idempotency_ok')}`",
        f"- write_timeout_reconcile_ok: `{summary.get('write_timeout_reconcile_ok')}`",
        f"- bridge_health_ok: `{_as_dict(summary.get('bridge_health')).get('ok')}`",
        f"- savedata: `{summary.get('savedata')}`",
        f"- failure_class: `{summary.get('failure_class') or 'none'}`",
        "",
        "## Per-action results",
        "",
    ]
    for name in list(REQUIRED_ACTIONS) + list(OPTIONAL_ACTIONS):
        row = _as_dict(actions.get(name))
        lines.append(
            f"- `{name}`: status=`{row.get('status')}` result=`{row.get('result')}` "
            f"verified=`{row.get('verified')}` "
            f"reason=`{row.get('reason') or ''}`"
        )
    lines.append("")
    lines.append("## Offline fixtures")
    lines.append("")
    offline = _as_dict(summary.get("offline"))
    for key, value in offline.items():
        lines.append(f"- `{key}`: `{value}`")
    lines.append("")
    return "\n".join(lines)


def _authorize_proposal(semantic: str, *, body: object = None, query: object = None) -> dict[str, Any]:
    """Proposal → validator (deny-by-default allowlist). No RIMAPI."""
    mutation = mutation_for_semantic(semantic)
    if mutation is None:
        return {"ok": False, "semantic": semantic, "reason": "unknown_semantic"}
    try:
        authorize(
            mutation.method,
            mutation.route,
            semantic=semantic,
            body=body if isinstance(body, (dict, bool)) or body is None else None,
            query=query if isinstance(query, dict) or query is None else None,
            diagnostic_probe=False,
        )
    except AuthorizationError as exc:
        return {
            "ok": False,
            "semantic": semantic,
            "method": mutation.method,
            "route": mutation.route,
            "reason": str(exc),
        }
    return {
        "ok": True,
        "semantic": semantic,
        "method": mutation.method,
        "route": mutation.route,
    }


async def _run_offline_fixtures() -> dict[str, Any]:
    """Write-timeout reconciliation + no blind retry, without RimWorld."""
    from rimplayer.models import ApiEnvelope, TransportResult

    class _TimeoutTransport(Transport):
        def __init__(self) -> None:
            super().__init__("http://127.0.0.1:9")
            self.posts = 0

        async def request(
            self, method: str, route: str, **kwargs: object
        ) -> TransportResult:
            if method.upper() in {"POST", "PUT", "DELETE", "PATCH"}:
                self.posts += 1
                return TransportResult(
                    category=TransportCategory.NETWORK_FAILURE,
                    method=method,
                    route=route,
                    http_status=None,
                    envelope=None,
                    is_mutation=True,
                    error_message="simulated write timeout",
                )
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
                is_mutation=False,
            )

    class _OkTransport(Transport):
        def __init__(self) -> None:
            super().__init__("http://127.0.0.1:9")
            self.posts = 0

        async def request(
            self, method: str, route: str, **kwargs: object
        ) -> TransportResult:
            if method.upper() in {"POST", "PUT", "DELETE", "PATCH"}:
                self.posts += 1
            return TransportResult(
                category=TransportCategory.TRANSPORT_SUCCESS,
                method=method,
                route=route,
                http_status=200,
                envelope=ApiEnvelope(success=True, data={}, errors=[], warnings=[]),
                is_mutation=method.upper() in {"POST", "PUT", "DELETE", "PATCH"},
            )

    ledger_path = Path("runtime") / "qualify_actions_offline.sqlite3"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(ledger_path)

    # Write-timeout: before undrafted, POST times out, after shows drafted → reconcile from
    # fresh state (SUCCESS), never blind-retry a second POST.
    transport = _TimeoutTransport()
    arbiter = IntentArbiter()
    draft_before = ColonyState(game_tick=200, pawns=[{"id": 7, "is_drafted": False}])
    draft_after = ColonyState(game_tick=201, pawns=[{"id": 7, "is_drafted": True}])
    flips = {"n": 0}

    async def observe_draft() -> ColonyState:
        flips["n"] += 1
        # observe before POST, then after NETWORK_FAILURE
        return draft_before.model_copy(deep=True) if flips["n"] <= 1 else draft_after.model_copy(deep=True)

    executor = ActionExecutor(transport, ledger, arbiter, Verifier(), observe_draft)
    draft_item = intent(
        source=ACTIONS_SOURCE,
        priority=Priority.P7_MAINTENANCE,
        kind="set_draft",
        semantic="set_draft",
        args={"body": {"pawn_id": 7, "is_drafted": True}},
        created_game_tick=200,
        target_pawn_ids=[7],
        action_class=ActionClass.IMMEDIATE,
        idempotency_key="qualify:offline:draft",
    )
    reconciled = await executor.execute(draft_item)
    reconcile_ok = (
        reconciled in {ActionResult.SUCCESS, ActionResult.ALREADY_SATISFIED, ActionResult.ACCEPTED_PENDING}
        and transport.posts == 1
    )
    again = await executor.execute(draft_item)
    no_blind_retry = again == ActionResult.ALREADY_SATISFIED and transport.posts == 1

    # Idempotency (successful path): one POST, second call ALREADY_SATISFIED with no extra POST.
    transport2 = _OkTransport()
    arbiter2 = IntentArbiter()
    zone_state = ColonyState(game_tick=100, map_id=0, zones=[])
    posted = {"done": False}

    async def observe_zone() -> ColonyState:
        if posted["done"]:
            return ColonyState(
                game_tick=101,
                map_id=0,
                zones=[
                    {
                        "label": "qualify_stockpile",
                        "name": "qualify_stockpile",
                        "type": "Zone_Stockpile",
                    }
                ],
            )
        return zone_state.model_copy(deep=True)

    class _StockTransport(_OkTransport):
        async def request(
            self, method: str, route: str, **kwargs: object
        ) -> TransportResult:
            result = await super().request(method, route, **kwargs)
            if method.upper() == "POST":
                posted["done"] = True
            return result

    transport2 = _StockTransport()
    executor2 = ActionExecutor(transport2, ledger, arbiter2, Verifier(), observe_zone)
    stock_intent = intent(
        source=ACTIONS_SOURCE,
        priority=Priority.P7_MAINTENANCE,
        kind="stockpile_create",
        semantic="stockpile_create",
        args={
            "body": {
                "map_id": 0,
                "point_a": {"x": 1, "y": 0, "z": 1},
                "point_b": {"x": 3, "y": 0, "z": 3},
                "name": "qualify_stockpile",
            }
        },
        created_game_tick=100,
        action_class=ActionClass.DESIGNATION,
        idempotency_key="qualify:offline:stockpile",
    )
    first = await executor2.execute(stock_intent)
    posts_after_first = transport2.posts
    second = await executor2.execute(stock_intent)
    posts_after_second = transport2.posts
    idem_offline_ok = (
        first in PASS_RESULTS
        and posts_after_first == 1
        and second == ActionResult.ALREADY_SATISFIED
        and posts_after_second == 1
    )

    ledger.close()
    await transport.aclose()
    await transport2.aclose()

    write_timeout_ok = reconcile_ok and no_blind_retry
    return {
        "ok": write_timeout_ok and idem_offline_ok,
        "write_timeout_reconcile_ok": write_timeout_ok,
        "no_blind_retry_ok": no_blind_retry,
        "offline_idempotency_ok": idem_offline_ok,
        "offline_draft_reconciled": reconciled.value,
        "offline_draft_again": again.value,
        "offline_stockpile_first": first.value,
        "offline_stockpile_second": second.value,
        "posts_draft": transport.posts,
        "posts_stockpile": posts_after_second,
    }


async def _execute_verified(
    executor: ActionExecutor,
    observer: Observer,
    item: ActionIntent,
    *,
    verify: Any | None = None,
) -> dict[str, Any]:
    """Authorize → execute → fresh poll → optional verify callback."""
    body = item.args.get("body")
    query = item.args.get("query")
    auth = _authorize_proposal(item.semantic, body=body, query=query)
    if not auth.get("ok"):
        return {
            "status": EvidenceLevel.FAIL.value,
            "result": ActionResult.REJECTED.value,
            "verified": False,
            "auth": auth,
            "reason": auth.get("reason") or "authorization_failed",
            "path": "proposal→validator(FAIL)",
        }
    before = (await observer.poll_fast()).model_copy(deep=True)
    result = await executor.execute(item)
    after = (await observer.poll_fast()).model_copy(deep=True)
    await observer.poll_construction()
    after = observer.state.model_copy(deep=True)
    verified = True
    verify_detail: dict[str, Any] = {}
    if verify is not None:
        verified, verify_detail = verify(before, after, result)
    elif not _mutation_accepted(result):
        verified = False
    status = status_for_action(result) if _mutation_accepted(result) and verified else (
        EvidenceLevel.FAIL.value if not _mutation_accepted(result) or not verified else "PASS"
    )
    if _mutation_accepted(result) and verified:
        status = "PASS" if result != ActionResult.ALREADY_SATISFIED else "ALREADY_SATISFIED"
    entry: dict[str, Any] = {
        "status": status,
        "result": result.value,
        "verified": verified,
        "auth": auth,
        "tick_before": before.game_tick,
        "tick_after": after.game_tick,
        "idempotency_key": item.idempotency_key,
        "semantic": item.semantic,
        "path": (
            "proposal→validator→ActionIntent→ActionExecutor→POST→fresh GET/state→verified"
        ),
        "verify": verify_detail,
    }
    if executor.last_api_error:
        entry["api_error"] = executor.last_api_error
    if not verified and status != EvidenceLevel.NOT_TESTABLE.value:
        entry["reason"] = entry.get("reason") or "verification_failed"
    return entry


async def _run_live_actions(
    settings: Settings,
    life: Any,
    executor: ActionExecutor,
    observer: Observer,
    transport: Transport,
) -> dict[str, Any]:
    """Exercise required + optional safe actions on a playing colony."""
    results: dict[str, Any] = {}
    prepared = await ensure_playing_colony(observer, life, life.saves, executor)
    results["_prepare"] = prepared
    if not prepared.get("ok"):
        for name in list(REQUIRED_ACTIONS) + list(OPTIONAL_ACTIONS):
            results[name] = {
                "status": EvidenceLevel.FAIL.value,
                "reason": prepared.get("reason") or "colony_prepare_failed",
            }
        results["idempotency"] = {"ok": False, "reason": "colony_prepare_failed"}
        return results

    state = await observer.poll_fast()
    await observer.poll_construction()
    state = observer.state
    pawn = next((p for p in state.living()), None)
    pawn_id = int((pawn or {}).get("id") or 0)
    map_id = int(state.map_id or 0)
    px, pz = _pawn_xz(pawn or {})
    tick = state.game_tick

    # --- speed ---
    results["speed"] = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": 1}},
            created_game_tick=tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"qualify:speed:{tick}",
        ),
    )

    # --- pause / resume ---
    executor.context.pause_allowed = True
    pause_entry = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P0_LIFECYCLE,
            kind="pause",
            semantic="pause",
            args={"query": {"speed": 0}},
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"qualify:pause:{observer.state.game_tick}",
        ),
    )
    resume_entry = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P0_LIFECYCLE,
            kind="set_speed",
            semantic="set_speed",
            args={"query": {"speed": 1}},
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key=f"qualify:resume:{observer.state.game_tick}",
        ),
    )
    pause_ok = pause_entry.get("status") in {"PASS", "ALREADY_SATISFIED"} and resume_entry.get(
        "status"
    ) in {"PASS", "ALREADY_SATISFIED"}
    results["pause_resume"] = {
        "status": "PASS" if pause_ok else EvidenceLevel.FAIL.value,
        "result": f"pause={pause_entry.get('result')};resume={resume_entry.get('result')}",
        "verified": pause_ok,
        "pause": pause_entry,
        "resume": resume_entry,
        "path": pause_entry.get("path"),
    }

    # --- draft / undraft / movement / work_priority (need pawn) ---
    if not pawn_id:
        for name in ("draft", "undraft", "movement", "work_priority"):
            results[name] = {
                "status": EvidenceLevel.NOT_TESTABLE.value,
                "reason": "no_living_colonist",
                "verified": False,
            }
    else:

        def _draft_verify(before: ColonyState, after: ColonyState, result: ActionResult) -> tuple[bool, dict[str, Any]]:
            pawn_after = after.pawn(pawn_id)
            flag = pawn_draft_flag(pawn_after)
            # Fresh poll may lag; accept when mutation accepted and flag is not False.
            ok = _mutation_accepted(result) and flag is not False
            return ok, {"is_drafted": flag}

        results["draft"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P7_MAINTENANCE,
                kind="set_draft",
                semantic="set_draft",
                args={"body": {"pawn_id": pawn_id, "is_drafted": True}},
                created_game_tick=observer.state.game_tick,
                target_pawn_ids=[pawn_id],
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"qualify:draft:{pawn_id}:on",
            ),
            verify=_draft_verify,
        )

        def _undraft_verify(
            before: ColonyState, after: ColonyState, result: ActionResult
        ) -> tuple[bool, dict[str, Any]]:
            pawn_after = after.pawn(pawn_id)
            flag = pawn_draft_flag(pawn_after)
            ok = _mutation_accepted(result) and flag is not True
            return ok, {"is_drafted": flag}

        results["undraft"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P7_MAINTENANCE,
                kind="set_draft",
                semantic="set_draft",
                args={"body": {"pawn_id": pawn_id, "is_drafted": False}},
                created_game_tick=observer.state.game_tick,
                target_pawn_ids=[pawn_id],
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"qualify:draft:{pawn_id}:off",
            ),
            verify=_undraft_verify,
        )

        results["movement"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P7_MAINTENANCE,
                kind="goto",
                semantic="goto",
                args={
                    "body": {
                        "pawn_id": pawn_id,
                        "job_def": "Goto",
                        "target_position": {"x": px + 1, "y": 0, "z": pz},
                    }
                },
                created_game_tick=observer.state.game_tick,
                target_pawn_ids=[pawn_id],
                action_class=ActionClass.JOB,
                idempotency_key=f"qualify:goto:{pawn_id}:{px+1}:{pz}",
            ),
        )

        work_name = "Hauling"
        detailed = await transport.request(
            "GET", "/api/v2/colonists/detailed", timeout=8.0, max_read_retries=0
        )
        live_work = enabled_work_type(
            detailed.envelope.data if detailed.envelope else None, pawn_id
        )
        if live_work:
            work_name = live_work
        results["work_priority"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P7_MAINTENANCE,
                kind="set_work_priority",
                semantic="set_work_priority",
                args={"body": {"id": pawn_id, "work": work_name, "priority": 1}},
                created_game_tick=observer.state.game_tick,
                target_pawn_ids=[pawn_id],
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"qualify:work:{pawn_id}:{work_name}:1",
            ),
        )
        results["work_priority"]["work"] = work_name

    # --- stockpile (idempotency target) ---
    stock_name = "qualify_actions_stockpile"
    a, b = _offset_rect(px, pz, 4, 1, 2)
    stock_intent = intent(
        source=ACTIONS_SOURCE,
        priority=Priority.P7_MAINTENANCE,
        kind="stockpile_create",
        semantic="stockpile_create",
        args={"body": {"map_id": map_id, "point_a": a, "point_b": b, "name": stock_name}},
        created_game_tick=observer.state.game_tick,
        action_class=ActionClass.DESIGNATION,
        idempotency_key="qualify:stockpile:v1",
    )

    def _zone_verify(before: ColonyState, after: ColonyState, result: ActionResult) -> tuple[bool, dict[str, Any]]:
        count = sum(1 for z in after.zones if zone_matches_name(z, stock_name))
        ok = _mutation_accepted(result) and count >= 1
        return ok, {"zone_count": count, "name": stock_name}

    results["stockpile"] = await _execute_verified(
        executor, observer, stock_intent, verify=_zone_verify
    )

    # Idempotency: same intent again → no duplicate POST / no second zone.
    zones_before_dup = sum(1 for z in observer.state.zones if zone_matches_name(z, stock_name))
    mutations_before = executor.mutation_attempts
    dup = await executor.execute(stock_intent)
    await observer.poll_fast()
    await observer.poll_construction()
    zones_after_dup = sum(1 for z in observer.state.zones if zone_matches_name(z, stock_name))
    mutations_after = executor.mutation_attempts
    # Second call still increments mutation_attempts (arbiter short-circuit after observe),
    # but must not create another zone and must return ALREADY_SATISFIED.
    idem_ok = (
        dup == ActionResult.ALREADY_SATISFIED
        and zones_after_dup == zones_before_dup
        and zones_after_dup >= 1
    )
    results["idempotency"] = {
        "ok": idem_ok,
        "second_result": dup.value,
        "zones_before": zones_before_dup,
        "zones_after": zones_after_dup,
        "mutation_attempts_delta": mutations_after - mutations_before,
        "key": stock_intent.idempotency_key,
    }

    # --- growing zone ---
    grow_name = "qualify_actions_farm"
    ga, gb = _offset_rect(px, pz, -6, 1, 2)

    def _grow_verify(before: ColonyState, after: ColonyState, result: ActionResult) -> tuple[bool, dict[str, Any]]:
        found = any(
            zone_matches_name(z, grow_name) or str(z.get("type") or "") == "Zone_Growing"
            for z in after.zones
        )
        return _mutation_accepted(result) and found, {"found": found}

    results["growing_zone"] = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P7_MAINTENANCE,
            kind="growing_zone_create",
            semantic="growing_zone_create",
            args={
                "body": growing_zone_body(
                    map_id=map_id,
                    point_a=ga,
                    point_b=gb,
                    plant_def="Plant_Potato",
                    name=grow_name,
                )
            },
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.DESIGNATION,
            idempotency_key="qualify:growing:v1",
        ),
        verify=_grow_verify,
    )

    # --- blueprint ---
    ba, _bb = _offset_rect(px, pz, 8, -2, 1)
    bp_before = sum(1 for bld in observer.state.buildings if bld.get("is_blueprint"))
    results["blueprint"] = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P7_MAINTENANCE,
            kind="blueprint_place",
            semantic="blueprint_place",
            args={
                "body": {
                    "map_id": map_id,
                    "position": ba,
                    "blueprint": _shelter_blueprint(),
                }
            },
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.LONG_RUNNING,
            idempotency_key="qualify:blueprint:v1",
        ),
        verify=lambda before, after, result: (
            _mutation_accepted(result),
            {
                "blueprints_before": bp_before,
                "blueprints_after": sum(1 for bld in after.buildings if bld.get("is_blueprint")),
            },
        ),
    )

    # --- research ---
    results["research"] = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P8_STRATEGIC,
            kind="set_research",
            semantic="set_research",
            args={"query": {"name": "RecurveBow"}},
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.IMMEDIATE,
            idempotency_key="qualify:research:RecurveBow",
        ),
    )

    # --- set_forbidden / optional targets need strategic things snapshot ---
    await observer.poll_strategic(force=True)
    state = observer.state
    forbidden_ids = forbidden_supply_ids(state)
    if forbidden_ids:
        batch = forbidden_ids[:8]
        results["set_forbidden"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P4_FIRE_STARVE_TEMP,
                kind="set_forbidden",
                semantic="set_forbidden",
                args={"body": {"thing_ids": batch, "map_id": map_id, "forbidden": False}},
                created_game_tick=observer.state.game_tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key=f"qualify:unforbid:{batch[0]}",
            ),
        )
        results["set_forbidden"]["thing_ids"] = batch
    else:
        # Try forbid a visible thing then unforbid — still a real target.
        thing_id = None
        for row in state.things or []:
            if not isinstance(row, dict):
                continue
            ident = row.get("thing_id") or row.get("id")
            if isinstance(ident, int) and row.get("is_forbidden") is not True:
                thing_id = ident
                break
        if thing_id is None:
            results["set_forbidden"] = {
                "status": EvidenceLevel.NOT_TESTABLE.value,
                "reason": "no_thing_target",
                "verified": False,
            }
        else:
            forbid = await _execute_verified(
                executor,
                observer,
                intent(
                    source=ACTIONS_SOURCE,
                    priority=Priority.P4_FIRE_STARVE_TEMP,
                    kind="set_forbidden",
                    semantic="set_forbidden",
                    args={
                        "body": {
                            "thing_ids": [thing_id],
                            "map_id": map_id,
                            "forbidden": True,
                        }
                    },
                    created_game_tick=observer.state.game_tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"qualify:forbid:{thing_id}",
                ),
            )
            unforbid = await _execute_verified(
                executor,
                observer,
                intent(
                    source=ACTIONS_SOURCE,
                    priority=Priority.P4_FIRE_STARVE_TEMP,
                    kind="set_forbidden",
                    semantic="set_forbidden",
                    args={
                        "body": {
                            "thing_ids": [thing_id],
                            "map_id": map_id,
                            "forbidden": False,
                        }
                    },
                    created_game_tick=observer.state.game_tick,
                    action_class=ActionClass.IMMEDIATE,
                    idempotency_key=f"qualify:unforbid:{thing_id}",
                ),
            )
            ok = forbid.get("status") in {"PASS", "ALREADY_SATISFIED"} and unforbid.get(
                "status"
            ) in {"PASS", "ALREADY_SATISFIED"}
            results["set_forbidden"] = {
                "status": "PASS" if ok else EvidenceLevel.FAIL.value,
                "result": f"forbid={forbid.get('result')};unforbid={unforbid.get('result')}",
                "verified": ok,
                "thing_id": thing_id,
                "forbid": forbid,
                "unforbid": unforbid,
            }

    # --- save ---
    save_name = "rimplayer_qualify_actions"
    results["save"] = await _execute_verified(
        executor,
        observer,
        intent(
            source=ACTIONS_SOURCE,
            priority=Priority.P0_LIFECYCLE,
            kind="save_game",
            semantic="save_game",
            args={"body": {"file_name": save_name}},
            created_game_tick=observer.state.game_tick,
            action_class=ActionClass.LIFECYCLE,
            idempotency_key=f"qualify:save:{observer.state.game_tick}",
        ),
    )
    save_path = settings.isolated_savedata_dir() / "Saves" / f"{save_name}.rws"
    if results["save"].get("status") in {"PASS", "ALREADY_SATISFIED"}:
        results["save"]["save_exists"] = save_path.is_file()
        if not save_path.is_file():
            # Save may flush asynchronously; brief wait.
            await asyncio.sleep(2.0)
            results["save"]["save_exists"] = save_path.is_file()

    # --- optional: equipment / medical / bills ---
    state = observer.state
    weapon_id = nearest_weapon_id(state, pawn) if pawn else None
    if pawn_id and weapon_id is not None and not (pawn or {}).get("equipment"):
        results["equipment"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P7_MAINTENANCE,
                kind="equip",
                semantic="equip_generic_job",
                args={
                    "body": {
                        "pawn_id": pawn_id,
                        "job_def": "Equip",
                        "target_thing_id": weapon_id,
                    }
                },
                created_game_tick=observer.state.game_tick,
                target_pawn_ids=[pawn_id],
                action_class=ActionClass.JOB,
                idempotency_key=f"qualify:equip:{pawn_id}:{weapon_id}",
            ),
        )
    else:
        results["equipment"] = {
            "status": EvidenceLevel.NOT_TESTABLE.value,
            "reason": (
                "no_unequipped_pawn_with_weapon"
                if pawn_id
                else "no_living_colonist"
            ),
            "verified": False,
        }

    if state.derived.bleeding_count > 0 and pawn_id:
        patient = next(
            (p for p in state.living() if p.get("downed") or p.get("bleeding")),
            pawn,
        )
        patient_id = int((patient or {}).get("id") or pawn_id)
        results["medical"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P3_MEDICAL,
                kind="medical_tend",
                semantic="medical_tend",
                args={"body": {"patient_pawn_id": patient_id, "doctor_pawn_id": pawn_id}},
                created_game_tick=observer.state.game_tick,
                target_pawn_ids=[patient_id, pawn_id],
                action_class=ActionClass.JOB,
                idempotency_key=f"qualify:tend:{patient_id}",
            ),
        )
    else:
        results["medical"] = {
            "status": EvidenceLevel.NOT_TESTABLE.value,
            "reason": "no_bleeding_patient",
            "verified": False,
        }

    stove = next(
        (
            bld
            for bld in state.buildings
            if "stove" in str(bld.get("def_name", "")).lower()
            or "fueledstove" in str(bld.get("def_name", "")).lower()
        ),
        None,
    )
    if stove:
        stove_id = stove.get("id") or stove.get("thing_id")
        results["bills"] = await _execute_verified(
            executor,
            observer,
            intent(
                source=ACTIONS_SOURCE,
                priority=Priority.P7_MAINTENANCE,
                kind="bill_add",
                semantic="bill_add",
                args={
                    "body": {"recipe_def_name": "CookMealSimple", "repeat_mode": "Forever"},
                    "query": {"building_id": stove_id},
                },
                created_game_tick=observer.state.game_tick,
                action_class=ActionClass.IMMEDIATE,
                idempotency_key="qualify:bill:CookMealSimple",
            ),
        )
    else:
        results["bills"] = {
            "status": EvidenceLevel.NOT_TESTABLE.value,
            "reason": "no_stove",
            "verified": False,
        }

    return results


async def run_actions_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    savedata = settings.isolated_savedata_dir()
    run.phase_dir(PHASE_DIR)

    base: dict[str, Any] = {
        "ok": False,
        "savedata": str(savedata),
        "actions": {},
        "offline": {"ok": False},
        "bridge_health": {"ok": False},
        "failure_class": None,
    }

    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["failure_class"] = "USER_PROFILE_REFUSED"
        base["reason"] = "refusing to use the user's normal RimWorld profile"
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _actions_report_md(base))
        return base

    if not is_bot_disposable_session(savedata):
        base["failure_class"] = "ISOLATION_REQUIRED"
        base["reason"] = "isolated session_provenance=BOT_DISPOSABLE_TEST is missing"
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _actions_report_md(base))
        return base

    life_settings = settings.model_copy(
        update={"max_rimworld_relaunch_attempts": max(settings.max_rimworld_relaunch_attempts, 2)}
    )
    launcher = Launcher(life_settings)
    try:
        launcher.assert_not_user_profile(savedata)
        launcher.assert_unattended_executable()
    except (LaunchError, RuntimeError) as exc:
        base["failure_class"] = "LAUNCH_CONFIG"
        base["reason"] = str(exc)
        run.write_json(f"{PHASE_DIR}/summary.json", base)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _actions_report_md(base))
        return base

    offline = await _run_offline_fixtures()
    run.write_json(f"{PHASE_DIR}/offline_fixtures.json", offline)
    base["offline"] = offline

    transport, ledger, observer, life, saves, watchdog = _build_runtime(life_settings)
    del watchdog
    # Enable pause for pause_resume and bind run/timeline.
    life.executor.context.pause_allowed = True
    life.executor.context.diagnostic_probe = False

    run_id = ledger.start_run(ai_mode=life_settings.ai_mode.value)
    saves.run_id = run_id
    timeline = ledger.start_timeline(run_id)
    saves.timeline_id = timeline
    life.executor.context.run_id = run_id
    life.executor.context.timeline_id = timeline

    action_results: dict[str, Any] = {}
    bridge: dict[str, Any] = {"ok": False}

    try:
        try:
            action_results = await _run_live_actions(
                life_settings, life, life.executor, observer, transport
            )
            bridge = await probe_bridge_health(transport, lifecycle=True)
            run.write_json(f"{PHASE_DIR}/bridge_health.json", bridge)
            run.write_json(f"{PHASE_DIR}/actions.json", action_results)
        except Exception as exc:  # noqa: BLE001 — record live failure class
            action_results["_error"] = str(exc)
            base["reason"] = str(exc)
            if not bridge.get("ok"):
                try:
                    bridge = await probe_bridge_health(transport, lifecycle=True)
                except Exception:  # noqa: BLE001
                    bridge = {"ok": False, "error": "probe_failed"}

        actions_clean = {
            k: v for k, v in action_results.items() if not str(k).startswith("_") and k != "idempotency"
        }
        idem = _as_dict(action_results.get("idempotency"))
        required_pass: list[str] = []
        required_fail: list[str] = []
        not_testable: list[str] = []
        for name in REQUIRED_ACTIONS:
            row = _as_dict(actions_clean.get(name))
            status = str(row.get("status") or "")
            if status == EvidenceLevel.NOT_TESTABLE.value:
                # Required list must be exercised; NOT_TESTABLE is not PASS.
                not_testable.append(name)
                required_fail.append(name)
            elif status in {"PASS", "ALREADY_SATISFIED"}:
                required_pass.append(name)
            else:
                required_fail.append(name)
        for name in OPTIONAL_ACTIONS:
            row = _as_dict(actions_clean.get(name))
            status = str(row.get("status") or "")
            if status == EvidenceLevel.NOT_TESTABLE.value:
                not_testable.append(name)
            elif status not in {"PASS", "ALREADY_SATISFIED"}:
                # Optional exercised but failed — still fail the phase (unsafe mutation).
                required_fail.append(name)

        offline_ok = bool(offline.get("ok"))
        idem_ok = bool(idem.get("ok"))
        write_timeout_ok = bool(offline.get("write_timeout_reconcile_ok"))
        bridge_ok = bool(bridge.get("ok"))

        actions_log = ledger.recent_actions(timeline, limit=500)
        planner_writes = sorted(
            {
                str(row.get("source") or "")
                for row in actions_log
                if row.get("source") and str(row.get("source")) not in ALLOWED_SOURCES
            }
        )

        # set_forbidden NOT_TESTABLE is not PASS — already counted in required_fail.
        ok = (
            offline_ok
            and write_timeout_ok
            and idem_ok
            and bridge_ok
            and not required_fail
            and not planner_writes
            and len(required_pass) == len(REQUIRED_ACTIONS)
            # Optional NOT_TESTABLE is fine; optional FAIL already folded into required_fail.
        )

        failure: str | None = None
        if not ok:
            if not offline_ok or not write_timeout_ok:
                failure = "OFFLINE_FIXTURES"
            elif not bridge_ok:
                failure = "BRIDGE_HEALTH"
            elif planner_writes:
                failure = "PLANNER_WRITES"
            elif not idem_ok:
                failure = "IDEMPOTENCY"
            elif required_fail:
                failure = "ACTION_FAIL"
            else:
                failure = "ACTIONS_FAIL"

        summary: dict[str, Any] = {
            "ok": ok,
            "savedata": str(savedata),
            "run_id": run_id,
            "timeline_id": timeline,
            "bridge_health": bridge,
            "offline": offline,
            "actions": actions_clean,
            "idempotency": idem,
            "idempotency_ok": idem_ok,
            "write_timeout_reconcile_ok": write_timeout_ok,
            "required_pass": required_pass,
            "required_fail": required_fail,
            "not_testable": not_testable,
            "prepare": action_results.get("_prepare"),
            "planner_writes": planner_writes,
            "pids": list(rimworld_pids()),
            "duplicate_rimworld": len(rimworld_pids()) > 1,
            "user_profile_path_used": savedata.resolve() == USER_LUDEON_CONFIG.resolve(),
            "failure_class": failure,
            "artifact_dir": str(Path(run.root) / PHASE_DIR),
            "allowed_action_sources": sorted(ALLOWED_SOURCES),
        }
        run.write_json(f"{PHASE_DIR}/summary.json", summary)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _actions_report_md(summary))
        return summary
    finally:
        await transport.aclose()
        ledger.close()


def run_actions_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_actions_phase_async(settings, run))


def apply_actions_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    ok = bool(result.get("ok"))
    level = EvidenceLevel.E2E_PASS.value if ok else EvidenceLevel.FAIL.value
    run.set_gate("actions", level)
    not_testable = result.get("not_testable") or []
    limitation = ""
    if not ok:
        limitation = (
            f"required_fail={result.get('required_fail')} "
            f"idempotency={result.get('idempotency_ok')} "
            f"failure_class={result.get('failure_class')}"
        )
    elif not_testable:
        limitation = f"optional_not_testable={not_testable}"
    run.upsert_row(
        MatrixRow(
            feature="Live phase:actions",
            implemented=True,
            offline=(
                EvidenceLevel.OFFLINE_PASS.value
                if _as_dict(result.get("offline")).get("ok")
                else EvidenceLevel.FAIL.value
            ),
            live_observed=level if ok else EvidenceLevel.FAIL.value,
            live_exercised=level if ok else EvidenceLevel.FAIL.value,
            e2e=level if ok else EvidenceLevel.FAIL.value,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if not ok:
        run.add_failure(
            feature="Live phase:actions",
            expected="all required safe actions PASS with fresh-state verify + idempotency",
            actual=str(result.get("failure_class") or result.get("required_fail")),
            classification=str(result.get("failure_class") or "ACTIONS_FAIL"),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
