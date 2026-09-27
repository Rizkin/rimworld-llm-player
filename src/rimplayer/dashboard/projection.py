"""Format ledger rows into DashboardState. No gameplay decisions and no RIMAPI."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from rimplayer.dashboard.intelligence_panel import (
    build_intelligence_panel,
    default_intelligence_db_path,
    empty_intelligence_panel,
)
from rimplayer.dashboard.models import (
    ActionView,
    AlertPanelView,
    AlertView,
    ColonistView,
    ColonyMetrics,
    ConcernView,
    ControllerSummary,
    CouncilPanel,
    DashboardState,
    DataHealthView,
    DialogPanel,
    DoctrinePanel,
    EpochPanel,
    FailureView,
    GameSummary,
    IntelligencePanel,
    KnowledgeView,
    LifecycleView,
    MetricPoint,
    ObjectiveView,
    OpenRouterCallView,
    OwnershipView,
    PawnRoleView,
    PendingActionView,
    PlannerRoute,
    PlannerView,
    RagLayerModes,
    ResponseClass,
    RunBadge,
    RunListItem,
    RunSummary,
    SanitizedPayloadView,
    Severity,
    StrategyCardRef,
    StrategySummary,
    TimelineEvent,
    WatchdogView,
)
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.dashboard.truth import _data_health, build_truth

_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
_SKILL_ROLE = {
    "construction": "builder",
    "medicine": "doctor",
    "plants": "grower",
    "cooking": "cook",
    "intellectual": "researcher",
    "shooting": "ranged",
    "melee": "melee",
}
_FRESH_SECONDS = 20.0
# OpenRouter req/resp display cap (~128 KiB each side).
_OPENROUTER_PAYLOAD_CAP = 128 * 1024


def _loads(value: object, *, corrupt: list[str] | None = None, section: str = "json") -> Any:
    """Parse JSON. Corrupt payloads record DATA_ERROR sections — never silent healthy []."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        if corrupt is not None:
            corrupt.append(section)
        return None


def _int_list(value: object, *, corrupt: list[str] | None = None, section: str = "json") -> list[int]:
    parsed = _loads(value, corrupt=corrupt, section=section) if isinstance(value, str) else value
    if isinstance(value, str) and value and parsed is None and corrupt is not None and section in corrupt:
        # Corrupt JSON → empty list with DATA_ERROR marker already recorded; not "no targets".
        return []
    if not isinstance(parsed, list):
        return []
    found: list[int] = []
    for item in parsed:
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            found.append(item)
        elif isinstance(item, str) and item.lstrip("-").isdigit():
            found.append(int(item))
    return found


def _power_grid_status(row: dict[str, object]) -> Literal["OK", "NO_GRID", "NOT_RECORDED"]:
    gen = row.get("power_generation")
    demand = row.get("power_demand")
    margin = row.get("power_margin")
    if gen is None and demand is None and margin is None:
        return "NOT_RECORDED"
    if gen is None and demand is None:
        return "NO_GRID"
    return "OK"


def _wealth_status(row: dict[str, object]) -> Literal["OK", "UNKNOWN", "NOT_RECORDED"]:
    if "wealth" not in row:
        return "NOT_RECORDED"
    if row.get("wealth") is None:
        return "UNKNOWN"
    return "OK"


def _controller_loop_ms(row: dict[str, object]) -> float | None:
    """Prefer dedicated column (SCR); fall back to loop_duration_ms alias."""
    if row.get("controller_loop_ms") is not None:
        raw = row.get("controller_loop_ms")
        return float(raw) if isinstance(raw, int | float) else None
    raw = row.get("loop_duration_ms")
    return float(raw) if isinstance(raw, int | float) else None


def _intelligence_refresh_ms(row: dict[str, object]) -> float | None:
    raw = row.get("intelligence_refresh_ms")
    return float(raw) if isinstance(raw, int | float) else None


def _metric_point_from_row(row: dict[str, object]) -> MetricPoint:
    tick_raw = row["game_tick"]
    game_tick = int(tick_raw) if isinstance(tick_raw, int | float | str) else 0
    return MetricPoint(
        game_tick=game_tick,
        population=row.get("population"),  # type: ignore[arg-type]
        food_days=row.get("food_days"),  # type: ignore[arg-type]
        outside_temperature=row.get("outside_temperature"),  # type: ignore[arg-type]
        active_critical_alerts=row.get("active_critical_alerts"),  # type: ignore[arg-type]
        active_high_alerts=row.get("active_high_alerts"),  # type: ignore[arg-type]
        combat_phase=row.get("combat_phase"),  # type: ignore[arg-type]
        power_generation=row.get("power_generation"),  # type: ignore[arg-type]
        power_demand=row.get("power_demand"),  # type: ignore[arg-type]
        power_margin=row.get("power_margin"),  # type: ignore[arg-type]
        critical_unpowered=row.get("critical_unpowered"),  # type: ignore[arg-type]
        wealth=row.get("wealth"),  # type: ignore[arg-type]
        research_project=row.get("research_project"),  # type: ignore[arg-type]
        research_progress=row.get("research_progress"),  # type: ignore[arg-type]
        medicine=row.get("medicine"),  # type: ignore[arg-type]
        meal_count=row.get("meal_count"),  # type: ignore[arg-type]
        raw_food_count=row.get("raw_food_count"),  # type: ignore[arg-type]
        population_downed=row.get("population_downed"),  # type: ignore[arg-type]
        hostile_count=row.get("hostile_count"),  # type: ignore[arg-type]
        under_attack=row.get("under_attack"),  # type: ignore[arg-type]
        grand_status=row.get("grand_status"),  # type: ignore[arg-type]
        commander_status=row.get("commander_status"),  # type: ignore[arg-type]
        needle_runtime=row.get("needle_runtime"),  # type: ignore[arg-type]
        ai_mode=row.get("ai_mode"),  # type: ignore[arg-type]
        grand_latency_ms=row.get("grand_latency_ms"),  # type: ignore[arg-type]
        commander_latency_ms=row.get("commander_latency_ms"),  # type: ignore[arg-type]
        needle_latency_ms=row.get("needle_latency_ms"),  # type: ignore[arg-type]
        rag_mode=row.get("rag_mode"),  # type: ignore[arg-type]
        rag_latency_ms=row.get("rag_latency_ms"),  # type: ignore[arg-type]
        rag_selected_count=row.get("rag_selected_count"),  # type: ignore[arg-type]
        loop_duration_ms=row.get("loop_duration_ms"),  # type: ignore[arg-type]
        controller_loop_ms=_controller_loop_ms(row),
        intelligence_refresh_ms=_intelligence_refresh_ms(row),
        observer_poll_latency_ms=row.get("observer_poll_latency_ms"),  # type: ignore[arg-type]
        get_count_per_min=row.get("get_count_per_min"),  # type: ignore[arg-type]
        mutation_count_per_min=row.get("mutation_count_per_min"),  # type: ignore[arg-type]
        controller_rss_mb=row.get("controller_rss_mb"),  # type: ignore[arg-type]
        dashboard_rss_mb=row.get("dashboard_rss_mb"),  # type: ignore[arg-type]
        sqlite_size_mb=row.get("sqlite_size_mb"),  # type: ignore[arg-type]
        log_size_mb=row.get("log_size_mb"),  # type: ignore[arg-type]
        power_grid_status=_power_grid_status(row),
        wealth_status=_wealth_status(row),
    )


def _colony_metrics(rows: list[dict[str, object]]) -> ColonyMetrics:
    samples = [
        _metric_point_from_row(row)
        for row in rows
        if row.get("game_tick") is not None
    ]
    latest = samples[-1] if samples else None
    return ColonyMetrics(
        samples=samples,
        controller_loop_ms_latest=latest.controller_loop_ms if latest else None,
        intelligence_refresh_ms_latest=latest.intelligence_refresh_ms if latest else None,
        note=(
            "controller_loop_ms prefers dedicated column; aliases loop_duration_ms when absent; "
            "intelligence_refresh_ms is NULL / NOT_RECORDED until the controller writes it."
        ),
    )


def _route(value: object) -> PlannerRoute:
    text = str(value or "none").lower()
    if text == "deterministic" or "deterministic" in text:
        return "deterministic"
    if text == "hybrid" or "hybrid" in text:
        return "hybrid"
    if text == "cloud" or "cloud" in text:
        return "cloud"
    if text == "needle" or "needle" in text:
        return "needle"
    return "none"


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _age_seconds(updated_at: object, now: datetime) -> float | None:
    parsed = _parse_time(updated_at)
    if parsed is None:
        return None
    return max(0.0, (now - parsed).total_seconds())


def _target_label(
    args_json: object,
    *,
    corrupt: list[str] | None = None,
) -> str | None:
    parsed = _loads(args_json, corrupt=corrupt, section="action_args")
    if not isinstance(parsed, dict):
        return None
    body = parsed.get("body") if isinstance(parsed.get("body"), dict) else parsed
    if not isinstance(body, dict):
        return None
    parts: list[str] = []
    for key in ("pawn_id", "thing_ids", "name", "job_def", "is_drafted"):
        if key in body and body[key] is not None:
            text = str(body[key])
            if len(text) > 80:
                text = text[:77] + "..."
            parts.append(f"{key}={text}")
    return ", ".join(parts) if parts else None


def _role(skills: list[dict[str, Any]], incapabilities: list[str]) -> PawnRoleView:
    suitability: dict[str, float] = {}
    explanation: list[str] = []
    for row in skills:
        name = str(row.get("name") or "")
        role = _SKILL_ROLE.get(name.lower())
        level = row.get("level")
        if role is None or not isinstance(level, int):
            continue
        score = min(1.0, max(0.0, level / 20))
        passion = row.get("passion")
        if passion not in {None, "", 0, "None", "none"}:
            score = min(1.0, score + 0.1)
            explanation.append(f"{name} {level} with passion")
        else:
            explanation.append(f"{name} {level}")
        suitability[role] = round(score, 2)
    if not explanation and not skills:
        explanation.append("skills not in the latest snapshot")
    ranked = sorted(suitability, key=lambda key: suitability[key], reverse=True)
    blocked = [item.lower() for item in incapabilities]
    constraints = [f"incapable: {item}" for item in incapabilities]
    primary = [role for role in ranked if role not in blocked][:1]
    secondary = [role for role in ranked if role not in primary and role not in blocked][:2]
    return PawnRoleView(
        primary_roles=primary,
        secondary_roles=secondary,
        suitability=suitability,
        constraints=constraints,
        explanation=explanation,
    )


def _concerns(payload: dict[str, Any], alerts: list[AlertView], colonists: list[ColonistView]) -> list[ConcernView]:
    tick = int(payload.get("game_tick") or 0)
    found: list[ConcernView] = []
    food = payload.get("food_days")
    if isinstance(food, int | float) and food < 1.5:
        found.append(
            ConcernView(
                key="food_buffer",
                title="Food buffer low",
                severity="critical" if food < 0.5 else "high",
                category="food",
                summary=f"Current food buffer is {food:.1f} days.",
                first_seen_tick=tick,
                last_seen_tick=tick,
                controller_response="Food reflexes stay eligible while the buffer is low.",
            )
        )
    starving = payload.get("starving_colonists")
    if isinstance(starving, int) and starving > 0:
        found.append(
            ConcernView(
                key="starvation",
                title="Colonists starving",
                severity="critical",
                category="needs",
                summary=f"{starving} colonist(s) have a Starvation signal.",
                first_seen_tick=tick,
                last_seen_tick=tick,
            )
        )
    if payload.get("fire_emergency") is True:
        found.append(
            ConcernView(
                key="fire",
                title="Fire",
                severity="critical",
                category="fire",
                summary="The controller sees a fire emergency.",
                first_seen_tick=tick,
                last_seen_tick=tick,
            )
        )
    bleeding = payload.get("bleeding_count")
    if isinstance(bleeding, int) and bleeding > 0:
        found.append(
            ConcernView(
                key="bleeding",
                title="Bleeding colonists",
                severity="high",
                category="medical",
                summary=f"{bleeding} colonist(s) are bleeding.",
                first_seen_tick=tick,
                last_seen_tick=tick,
            )
        )
    if payload.get("hostile_presence") is True or payload.get("under_attack") is True:
        found.append(
            ConcernView(
                key="threat",
                title="Active threat",
                severity="high",
                category="combat",
                summary=(
                    f"Hostile count {payload.get('hostile_count')}, "
                    f"phase {payload.get('combat_phase')}."
                ),
                first_seen_tick=tick,
                last_seen_tick=tick,
            )
        )
    for colonist in colonists:
        owner = colonist.ownership
        if owner is not None and owner.unusually_long:
            found.append(
                ConcernView(
                    key=f"ownership-{colonist.pawn_id}",
                    title=f"{colonist.name} ownership is long",
                    severity="high",
                    category="ownership",
                    summary=f"Owner {owner.owner} for {owner.age_ticks} ticks.",
                    affected_pawn_ids=[colonist.pawn_id],
                    first_seen_tick=owner.granted_tick,
                    last_seen_tick=tick,
                    controller_response="Ownership TTL is 2500 ticks unless renewed.",
                )
            )
    for alert in alerts:
        if not alert.active:
            continue
        severity = _alert_severity(alert.priority)
        if severity in {"low", "info"}:
            continue
        found.append(
            ConcernView(
                key=f"alert-{alert.alert_key}",
                title=alert.label,
                severity=severity,
                category="alert",
                summary=alert.response_summary or alert.normalized_kind or alert.label,
                affected_pawn_ids=alert.target_pawn_ids,
                first_seen_tick=alert.opened_tick,
                last_seen_tick=alert.last_seen_tick,
            )
        )
    found.sort(key=lambda item: (_SEVERITY_RANK[item.severity], item.title))
    return found


def _alert_severity(priority: str) -> Severity:
    text = priority.lower()
    if "crit" in text:
        return "critical"
    if "high" in text:
        return "high"
    if "med" in text:
        return "medium"
    if "low" in text:
        return "low"
    return "info"


def _objectives(payload: dict[str, Any], planner_row: dict[str, Any] | None) -> list[ObjectiveView]:
    tick = int(payload.get("game_tick") or 0)
    stored = _loads(planner_row.get("objectives_json")) if planner_row else None
    views: list[ObjectiveView] = []
    if isinstance(stored, list):
        for index, item in enumerate(stored):
            if not isinstance(item, dict) or not item.get("title"):
                continue
            status = str(item.get("status") or "planned")
            if status not in {"planned", "active", "blocked", "completed", "failed", "cancelled"}:
                status = "planned"
            views.append(
                ObjectiveView(
                    objective_id=str(item.get("objective_id") or f"planner-{index}"),
                    title=str(item["title"]),
                    priority=int(item.get("priority") or index + 1),
                    status=status,  # type: ignore[arg-type]
                    created_tick=int(item.get("created_tick") or tick),
                    completion_description=item.get("completion_description")
                    if isinstance(item.get("completion_description"), str)
                    else None,
                    blocked_reason=item.get("blocked_reason")
                    if isinstance(item.get("blocked_reason"), str)
                    else None,
                    source="planner",
                )
            )
    if views:
        return views
    food = payload.get("food_days")
    food_status = "completed" if isinstance(food, int | float) and food >= 3 else "active"
    beds = payload.get("bed_capacity")
    bed_status = "completed" if isinstance(beds, int) and beds >= 3 else "active"
    forbidden = payload.get("forbidden_food_stacks")
    supply_status = "completed" if forbidden == 0 else "active"
    return [
        ObjectiveView(
            objective_id="derived-supplies",
            title="Starting supplies accessible",
            priority=1,
            status=supply_status,  # type: ignore[arg-type]
            created_tick=tick,
            source="derived",
            completion_description="No forbidden food stacks in the latest snapshot."
            if supply_status == "completed"
            else None,
        ),
        ObjectiveView(
            objective_id="derived-beds",
            title="Sleeping spaces",
            priority=2,
            status=bed_status,  # type: ignore[arg-type]
            created_tick=tick,
            source="derived",
            completion_description=f"Bed capacity {beds}." if isinstance(beds, int) else None,
        ),
        ObjectiveView(
            objective_id="derived-food",
            title="Food buffer at least 3 days",
            priority=3,
            status=food_status,  # type: ignore[arg-type]
            created_tick=tick,
            source="derived",
            completion_description=f"Food days {food}." if isinstance(food, int | float) else None,
        ),
    ]


def _colonists(payload: dict[str, Any], *, stale: bool) -> list[ColonistView]:
    raw = payload.get("colonists")
    if not isinstance(raw, list):
        return []
    long_after = int(payload.get("ownership_long_ticks") or 2500)
    cards: list[ColonistView] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("pawn_id"), int):
            continue
        skills_raw = item.get("skills")
        skills = skills_raw if isinstance(skills_raw, list) else []
        skill_rows = [row for row in skills if isinstance(row, dict)]
        incap_raw = item.get("incapabilities")
        incap_list = incap_raw if isinstance(incap_raw, list) else []
        incapabilities = [str(value) for value in incap_list if isinstance(value, str)]
        traits_raw = item.get("traits")
        traits_list = traits_raw if isinstance(traits_raw, list) else []
        traits = [str(value) for value in traits_list if isinstance(value, str)]
        owner_raw = item.get("ownership") if isinstance(item.get("ownership"), dict) else None
        ownership = None
        if owner_raw is not None and isinstance(owner_raw.get("owner"), str):
            age = int(owner_raw.get("age_ticks") or 0)
            ownership = OwnershipView(
                owner=str(owner_raw["owner"]),
                priority=int(owner_raw.get("priority") or 0),
                granted_tick=int(owner_raw.get("granted_tick") or 0),
                age_ticks=age,
                unusually_long=age >= long_after,
            )
        skill_labels = [
            f"{row.get('name')} {row.get('level')}"
            for row in skill_rows
            if row.get("name") is not None and row.get("level") is not None
        ]
        cards.append(
            ColonistView(
                pawn_id=int(item["pawn_id"]),
                name=str(item.get("name") or f"pawn {item['pawn_id']}"),
                downed=item.get("downed") if isinstance(item.get("downed"), bool) else None,
                bleeding=item.get("bleeding") if isinstance(item.get("bleeding"), bool) else None,
                hunger=item.get("hunger") if isinstance(item.get("hunger"), int | float) else None,
                rest=item.get("rest") if isinstance(item.get("rest"), int | float) else None,
                mood=item.get("mood") if isinstance(item.get("mood"), int | float) else None,
                current_job=item.get("current_job") if isinstance(item.get("current_job"), str) else None,
                drafted=item.get("drafted") if isinstance(item.get("drafted"), bool) else None,
                traits=traits,
                incapabilities=incapabilities,
                skills=skill_labels,
                role=_role(skill_rows, incapabilities),
                ownership=ownership,
                stale=stale,
            )
        )
    return cards


def _failure_view(row: dict[str, Any]) -> FailureView:
    recoverable = row.get("recoverable")
    recoverable_bool: bool | None
    if recoverable is None:
        recoverable_bool = None
    else:
        recoverable_bool = bool(recoverable)
    occurrence = row.get("occurrence_count")
    return FailureView(
        failure_id=str(row.get("failure_id") or ""),
        component=_text(row.get("component")),
        category=str(row.get("category") or "failure"),
        severity=_text(row.get("severity")),
        message=_text(row.get("message")),
        game_tick=_optional_int(row.get("game_tick")),
        recoverable=recoverable_bool,
        fallback_used=_text(row.get("fallback_used")),
        occurrence_count=int(occurrence) if occurrence is not None else 1,
        created_at=_text(row.get("created_at") or row.get("last_seen_at")),
    )


def _live_status(badge: RunBadge, failures: list[dict[str, Any]]) -> str | None:
    """Distinguish LIVE / HEALTHY from LIVE / DEGRADED when AI fallbacks fired."""
    if badge != "LIVE":
        return None
    degraded = False
    for row in failures:
        fallback = _text(row.get("fallback_used"))
        recoverable = row.get("recoverable")
        if fallback and (recoverable is None or bool(recoverable)):
            degraded = True
            break
    return "LIVE / DEGRADED" if degraded else "LIVE / HEALTHY"


def _badge(
    run: dict[str, Any] | None,
    payload: dict[str, Any],
    *,
    age: float | None,
    failure_count: int,
    heartbeat_age: float | None,
    heartbeat_state: str | None,
) -> RunBadge:
    if run is None:
        return "NO_RUN"
    outcome = str(run.get("outcome") or "")
    if outcome == "COLONY_WIPE":
        return "COLONY_WIPE"
    if outcome:
        return "FINISHED"
    if heartbeat_age is not None:
        if heartbeat_age > 15.0:
            return "CONTROLLER_DISCONNECTED"
        if heartbeat_state in {
            "GAME_PAUSED_AI_REVIEW",
            "GAME_PAUSED_DIALOG",
            "GAME_PAUSED_LIFECYCLE",
        }:
            return heartbeat_state  # type: ignore[return-value]
        if age is None or age > _FRESH_SECONDS:
            return "CONTROLLER_ALIVE_STATE_STALE"
        return "LIVE"
    if age is not None and age <= _FRESH_SECONDS:
        if payload.get("paused") is True:
            return "PAUSED"
        watchdog = str(payload.get("watchdog") or "").lower()
        if "recover" in watchdog:
            return "RECOVERING"
        return "RUNNING"
    if failure_count > 0 and age is None:
        return "CONTROLLER_ERROR"
    if age is None:
        return "FINISHED"
    return "GAME_DISCONNECTED"


class DashboardProjection:
    def __init__(
        self,
        repository: DashboardRepository,
        *,
        list_limit: int = 40,
        controller_db_path: Path | None = None,
        intelligence_db_path: Path | None = None,
    ) -> None:
        self.repository = repository
        self.list_limit = list_limit
        self.controller_db_path = controller_db_path
        self.intelligence_db_path = (
            intelligence_db_path
            if intelligence_db_path is not None
            else default_intelligence_db_path(repository.path)
        )

    def build_live(self) -> DashboardState:
        self.repository.clear_health()
        run_id = self.repository.latest_run_id()
        return self.build(run_id, _health_cleared=True)

    def build(self, run_id: str | None, *, _health_cleared: bool = False) -> DashboardState:
        now = datetime.now(UTC)
        if not _health_cleared:
            self.repository.clear_health()
        if run_id is None:
            return _empty(
                now,
                repository=self.repository,
                controller_db_path=self.controller_db_path,
                intelligence_db_path=self.intelligence_db_path,
            )
        run = self.repository.run(run_id)
        if run is None:
            return _empty(
                now,
                repository=self.repository,
                controller_db_path=self.controller_db_path,
                intelligence_db_path=self.intelligence_db_path,
            )
        timeline = self.repository.timeline(run_id) or {}
        snap = self.repository.snapshot(run_id) or {}
        corrupt_sections: list[str] = []
        payload_raw = snap.get("payload_json")
        payload = _loads(payload_raw, corrupt=corrupt_sections, section="snapshot") if payload_raw is not None else None
        corrupt_snapshot = bool(payload_raw) and payload is None and "snapshot" in corrupt_sections
        if not isinstance(payload, dict):
            payload = {}
        age = _age_seconds(snap.get("updated_at"), now)
        heartbeat = self.repository.controller_heartbeat(run_id) or {}
        heartbeat_age = _age_seconds(heartbeat.get("updated_at"), now)
        heartbeat_state = _text(heartbeat.get("state_hint"))
        stale = age is None or age > _FRESH_SECONDS
        actions = [
            ActionView(
                intent_id=str(row["intent_id"]),
                source=row.get("source"),
                priority=row.get("priority"),
                kind=str(row.get("kind") or ""),
                semantic=row.get("semantic"),
                target=_target_label(row.get("args_json"), corrupt=corrupt_sections),
                game_tick=row.get("game_tick"),
                result=str(row.get("result") or "UNKNOWN_RESULT"),
                category=row.get("category"),
                created_at=row.get("created_at"),
            )
            for row in self.repository.actions(run_id, limit=self.list_limit)
        ]
        pending = [
            PendingActionView(
                intent_id=str(row["intent_id"]),
                kind=str(row.get("kind") or ""),
                semantic=row.get("semantic"),
                created_game_tick=row.get("created_game_tick"),
                deadline_game_tick=row.get("deadline_game_tick"),
                invalidated=bool(row.get("invalidated")),
            )
            for row in self.repository.pending(run_id, limit=self.list_limit)
        ]
        alerts = [_alert(row) for row in self.repository.alerts(run_id, limit=self.list_limit)]
        alerts = sorted(
            alerts,
            key=lambda a: (
                -(a.severity_value or _severity_rank(a.priority)),
                a.opened_tick,
            ),
        )
        alert_panel = _alert_panel(alerts)
        decisions = self.repository.planner_decisions(run_id, limit=5)
        latest = decisions[0] if decisions else None
        failures = self.repository.failures(run_id, limit=20)
        failure_views = [_failure_view(row) for row in failures]
        saves = self.repository.saves(run_id, limit=5)
        doctrine = _doctrine(self.repository.latest_grand_cycle(run_id))
        epoch = _epoch(self.repository.latest_epoch(run_id))
        council = _council_panel(payload.get("council_status"))
        council = _enrich_council_openrouter(council, run_id=run_id, db_path=self.repository.path)
        if council.present:
            # Active Council: Grand/Commander panels are historical only.
            doctrine = doctrine.model_copy(
                update={
                    "summary": f"{council.legacy_label}: Grand Strategist is not the active strategy system.",
                    "status": council.grand_state,
                }
            )
            epoch = epoch.model_copy(
                update={
                    "summary": f"{council.legacy_label}: Commander is not the active strategy system.",
                    "status": council.commander_state,
                }
            )
        # Optional RAG rows: failure must not crash the page.
        rag_rows = self.repository.rag_retrievals(run_id, limit=20)
        colonists = _colonists(payload, stale=stale)
        concerns = _concerns(payload, alerts, colonists)
        route = _route(payload.get("planner_route") or (latest or {}).get("route"))
        last_save = payload.get("last_save")
        if not isinstance(last_save, str) and saves:
            last_save = saves[0].get("save_name")
        verified_tick = saves[0].get("game_tick") if saves else None
        badge = _badge(
            run,
            payload,
            age=age,
            failure_count=len(failures),
            heartbeat_age=heartbeat_age,
            heartbeat_state=heartbeat_state,
        )
        live_status = _live_status(badge, failures)
        cards = _cards(latest)
        dialog_events = self.repository.dialog_events(run_id)
        dialog_attempts = self.repository.dialog_attempts(run_id)
        dialog_resolutions = self.repository.dialog_resolutions(run_id)
        dialog_names = self.repository.dialog_names(run_id)
        dialog_panel = _dialog_panel(
            dialog_events,
            dialog_attempts,
            dialog_names,
            manager_on=payload.get("dialog_manager") is True,
        )
        data_health = _data_health(
            self.repository,
            controller_db_path=self.controller_db_path,
            corrupt_snapshot=corrupt_snapshot,
            corrupt_sections=[s for s in corrupt_sections if s != "snapshot"],
        )
        truth = build_truth(
            self.repository,
            state_run_id=run_id,
            timeline_id=timeline.get("timeline_id") if isinstance(timeline.get("timeline_id"), str) else None,
            snapshot_at=_text(snap.get("updated_at")),
            heartbeat_at=_text(heartbeat.get("updated_at")),
            projection=None,
            controller_db_path=self.controller_db_path,
            data_health=data_health,
            projection_row_counts={
                "actions": len(actions),
                "alerts": len(alerts),
                "failures": len(failures),
                "planner_decisions": len(decisions),
                "saves": len(saves),
            },
            websocket_status="N/A",
        )
        note = None if payload else "No live snapshot for this run. Ledger actions and alerts still show."
        if data_health.status in {
            "DATA_ERROR",
            "DEGRADED",
            "DB_MISMATCH",
            "DASHBOARD_DB_MISMATCH",
        }:
            note = data_health.note or f"Dashboard data health: {data_health.status}."
        elif corrupt_snapshot:
            note = "Snapshot payload was corrupt; colony fields may be incomplete. DATA_ERROR."
        intelligence = build_intelligence_panel(
            self.intelligence_db_path,
            run_id=run_id,
        )
        return DashboardState(
            generated_at=now,
            run=RunSummary(
                run_id=run_id,
                timeline_id=timeline.get("timeline_id") or snap.get("timeline_id"),
                ai_mode=run.get("ai_mode") or _text(payload.get("ai_mode")),
                storyteller=_text(payload.get("storyteller")),
                difficulty=_text(payload.get("difficulty")),
                world_seed=timeline.get("world_seed") or _text(payload.get("world_seed")),
                starting_tile=timeline.get("starting_tile") or _text(payload.get("starting_tile")),
                environment_classes=[str(item) for item in payload.get("environment") or [] if isinstance(item, str)],
                started_at=run.get("started_at"),
                game_day=_optional_int(payload.get("day")),
                game_tick=_optional_int(payload.get("game_tick") or snap.get("game_tick")),
                outcome=run.get("outcome"),
                badge=badge,
            ),
            game=GameSummary(
                day=_optional_int(payload.get("day")),
                game_tick=_optional_int(payload.get("game_tick") or snap.get("game_tick")),
                speed=_optional_int(payload.get("speed")),
                paused=payload.get("paused") if isinstance(payload.get("paused"), bool) else None,
                population=_optional_int(payload.get("population")),
                food_days=payload.get("food_days") if isinstance(payload.get("food_days"), int | float) else None,
                outside_temperature=payload.get("temperature")
                if isinstance(payload.get("temperature"), int | float)
                else None,
                combat_phase=_text(payload.get("combat_phase")),
                hostile_count=_optional_int(payload.get("hostile_count")),
                insectoid_count=_optional_int(payload.get("insectoid_count")),
                medicine=payload.get("medicine") if isinstance(payload.get("medicine"), int | float) else None,
                accessible_food_stacks=_optional_int(payload.get("accessible_food_stacks")),
                forbidden_food_stacks=_optional_int(payload.get("forbidden_food_stacks")),
                bed_capacity=_optional_int(payload.get("bed_capacity")),
                shelter_capacity=_optional_int(payload.get("shelter_capacity")),
                snapshot_age_seconds=age,
                snapshot_stale=stale,
            ),
            controller=ControllerSummary(
                ai_mode=run.get("ai_mode"),
                planner_route=route,
                needle_confidence=payload.get("needle_confidence")
                if isinstance(payload.get("needle_confidence"), int | float)
                else None,
                last_action=_text(payload.get("last_action")),
                last_verified_save=_text(last_save),
                watchdog=_text(payload.get("watchdog")),
                note=note,
                needle_runtime=_text(payload.get("needle_runtime")),
                needle_generation=_optional_int(payload.get("needle_generation")),
                needle_layers=_optional_int(payload.get("needle_layers")),
                needle_weights_path=_text(payload.get("needle_weights_path")),
                needle_weights_sha256=_text(payload.get("needle_weights_sha256")),
                epoch_phase=_text(payload.get("epoch_phase")),
                commander_status=_text(payload.get("commander_status")),
                grand_strategy_phase=_text(payload.get("grand_strategy_phase")),
                blocking_dialog=_dialog_status_line(dialog_panel),
                connectivity_state=badge,
                heartbeat_age_seconds=heartbeat_age,
                live_status=live_status,
            ),
            strategy=_strategy(payload, latest, route),
            concerns=concerns,
            objectives=_objectives(payload, latest),
            alerts=alerts,
            alert_panel=alert_panel,
            colonists=colonists,
            actions=actions,
            pending_actions=pending,
            planner=_planner(latest, route),
            knowledge=KnowledgeView(cards=cards),
            watchdog=WatchdogView(
                reason=_text(payload.get("watchdog")),
                failure_count=len(failures),
                live_status=live_status,
                recent_failures=failure_views,
                data_health=data_health,
            ),
            lifecycle=LifecycleView(
                last_verified_save=_text(last_save),
                last_save_tick=verified_tick if isinstance(verified_tick, int) else None,
                timeline_id=timeline.get("timeline_id"),
            ),
            metrics=_colony_metrics(self.repository.metrics(run_id, limit=120)),
            timeline=_timeline(alerts, actions, decisions, failures, saves, dialog_events, dialog_resolutions),
            doctrine=doctrine,
            epoch=epoch,
            council=council,
            dialogs=dialog_panel,
            data_health=data_health,
            truth=truth,
            rag=_rag_modes(rag_rows),
            intelligence=intelligence,
        )

    def list_runs(self, limit: int = 50) -> list[RunListItem]:
        items: list[RunListItem] = []
        for row in self.repository.list_runs(limit):
            run_id = str(row["run_id"])
            snap = self.repository.snapshot(run_id) or {}
            payload = _loads(snap.get("payload_json"))
            if not isinstance(payload, dict):
                payload = {}
            now = datetime.now(UTC)
            age = _age_seconds(snap.get("updated_at"), now)
            heartbeat = self.repository.controller_heartbeat(run_id) or {}
            heartbeat_age = _age_seconds(heartbeat.get("updated_at"), now)
            items.append(
                RunListItem(
                    run_id=run_id,
                    started_at=row.get("started_at"),
                    ai_mode=row.get("ai_mode"),
                    outcome=row.get("outcome"),
                    game_day=_optional_int(payload.get("day")),
                    game_tick=_optional_int(payload.get("game_tick")),
                    population=_optional_int(payload.get("population")),
                    starting_tile=_text(payload.get("starting_tile")),
                    world_seed=_text(payload.get("world_seed")),
                    badge=_badge(
                        row,
                        payload,
                        age=age,
                        failure_count=0,
                        heartbeat_age=heartbeat_age,
                        heartbeat_state=_text(heartbeat.get("state_hint")),
                    ),
                )
            )
        return items

    def alert_detail(self, alert_instance_id: str) -> AlertView | None:
        row = self.repository.alert_by_id(alert_instance_id)
        if row is None:
            return None
        return _alert(row)


def diary(state: DashboardState) -> str:
    lines = [
        f"run {state.run.run_id or 'none'}  badge {state.run.badge}  ai {state.run.ai_mode}",
        f"day {state.game.day}  tick {state.game.game_tick}  pop {state.game.population}  "
        f"food {state.game.food_days}  combat {state.game.combat_phase}",
        f"strategy: {state.strategy.title}",
        f"rationale: {state.strategy.rationale or 'none recorded'}",
        "concerns:",
    ]
    if not state.concerns:
        lines.append("  none")
    for concern in state.concerns[:8]:
        lines.append(f"  [{concern.severity}] {concern.title} — {concern.summary}")
    lines.append("alerts:")
    if not state.alerts:
        lines.append("  none")
    panel = state.alert_panel
    lines.append(
        f"  panel critical={panel.critical_count} warning={panel.warning_count} "
        f"watch={panel.watch_count} unknown={panel.unknown_count} "
        f"{'CLEAR' if panel.clear else 'ACTIVE'}"
    )
    for alert in state.alerts[:12]:
        mark = "open" if alert.active else "cleared"
        sev = alert.severity or alert.priority
        lines.append(
            f"  {mark} [{sev}] {alert.label} kind={alert.normalized_kind} "
            f"targets={alert.target_pawn_ids} tick={alert.opened_tick}"
        )
    lines.append("actions:")
    if not state.actions:
        lines.append("  none")
    for action in state.actions[:20]:
        lines.append(f"  {action.result} {action.kind} {action.target or ''} tick={action.game_tick}")
    lines.append("timeline:")
    for event in state.timeline[:20]:
        lines.append(f"  t{event.game_tick} {event.category}: {event.title}")
    return "\n".join(lines)


def _empty(
    now: datetime,
    *,
    repository: DashboardRepository | None = None,
    controller_db_path: Path | None = None,
    intelligence_db_path: Path | None = None,
) -> DashboardState:
    data_health = (
        _data_health(repository, controller_db_path=controller_db_path)
        if repository is not None
        else DataHealthView(status="NO_DATA", note="NO_DATA: ledger has no run.")
    )
    truth = None
    if repository is not None:
        truth = build_truth(
            repository,
            controller_db_path=controller_db_path,
            data_health=data_health,
        )
    note = "No run in the ledger."
    if data_health.status in {
        "DATA_ERROR",
        "DEGRADED",
        "DB_MISMATCH",
        "DASHBOARD_DB_MISMATCH",
    }:
        note = data_health.note or f"Dashboard data health: {data_health.status}."
    intel_path = intelligence_db_path
    if intel_path is None and repository is not None:
        intel_path = default_intelligence_db_path(repository.path)
    intelligence: IntelligencePanel = (
        build_intelligence_panel(intel_path, run_id=None)
        if intel_path is not None
        else empty_intelligence_panel()
    )
    return DashboardState(
        generated_at=now,
        run=RunSummary(),
        game=GameSummary(),
        controller=ControllerSummary(note=note),
        strategy=StrategySummary(
            title="No active strategy",
            summary="Start a controller run. The dashboard only reads the ledger.",
            planner_route="none",
        ),
        planner=PlannerView(),
        data_health=data_health,
        truth=truth,
        watchdog=WatchdogView(data_health=data_health),
        intelligence=intelligence,
    )


def _council_panel(raw: object) -> CouncilPanel:
    from rimplayer.council.dashboard_view import enrich_council_dashboard_block

    if not isinstance(raw, dict) or not raw:
        return CouncilPanel()
    block = enrich_council_dashboard_block(raw)
    truth = block.get("install_source_truth") if isinstance(block.get("install_source_truth"), dict) else {}
    needle = block.get("needle") if isinstance(block.get("needle"), dict) else {}
    guardians = block.get("guardians") if isinstance(block.get("guardians"), list) else []
    present = bool(
        block.get("directive_id")
        or block.get("enabled_setting")
        or block.get("strategy_system") == "GUARDIAN_COUNCIL"
    )
    # Full story (why / order / policy versions) stays on raw for GET /api/dashboard/council
    # and frontend Why-block; CouncilPanel keeps the compact live summary fields.
    return CouncilPanel(
        present=present,
        strategy_system=str(block.get("strategy_system") or "INACTIVE"),
        model=_text(block.get("model")),
        status_label=_text(block.get("status_label")),
        run_id=_text(block.get("run_id")),
        cycle_id=_text(block.get("cycle_id")),
        snapshot_id=_text(block.get("snapshot_id")),
        directive_id=_text(block.get("directive_id")),
        install_source=_text(block.get("install_source")),
        install_label=_text(truth.get("label")),
        is_qwen_success=bool(truth.get("is_qwen_success")),
        strategic_intent=_text(block.get("strategic_intent")),
        valid_until_tick=_optional_int(block.get("valid_until_tick")),
        guardians=[item for item in guardians if isinstance(item, dict)],
        guardian_count=int(block.get("guardian_count") or len(guardians)),
        arbiter_conflicts=[
            item
            for item in (block.get("arbiter_conflicts") or [])
            if isinstance(item, dict)
        ],
        needle_source=_text(needle.get("strategy_source")),
        needle_source_id=_text(needle.get("strategy_source_id")),
        model_order_status=_text(block.get("model_order_status")),
        failure_class=_text(block.get("failure_class")),
        grand_state=str(block.get("grand_state") or "DISABLED"),
        commander_state=str(block.get("commander_state") or "DISABLED"),
        legacy_label=str(block.get("legacy_label") or "LEGACY / HISTORICAL"),
        cost=block.get("cost") if isinstance(block.get("cost"), dict) else {},
        openrouter=_openrouter_call_view(block),
        raw={k: v for k, v in block.items() if k != "raw"},
    )


def _sanitize_payload(raw: object) -> SanitizedPayloadView:
    """Redact secrets, cap ~128 KiB, record size/sha256/truncated."""
    import hashlib

    from rimplayer.failures import redact_secrets

    if raw is None:
        return SanitizedPayloadView()
    if isinstance(raw, (dict, list)):
        cleaned = redact_secrets(raw)
        try:
            text = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"), default=str)
        except (TypeError, ValueError):
            text = str(cleaned)
    else:
        text = str(redact_secrets(str(raw)))
    encoded = text.encode("utf-8")
    size = len(encoded)
    digest = hashlib.sha256(encoded).hexdigest()
    truncated = size > _OPENROUTER_PAYLOAD_CAP
    if truncated:
        text = encoded[:_OPENROUTER_PAYLOAD_CAP].decode("utf-8", errors="replace")
    return SanitizedPayloadView(text=text, size=size, sha256=digest, truncated=truncated)


def _payload_from_stored(raw: object) -> SanitizedPayloadView | None:
    """Accept prior sanitized blob from call_record / provider_metadata when present."""
    if isinstance(raw, dict) and ("text" in raw or "sha256" in raw or "size" in raw):
        text = raw.get("text")
        size_raw = raw.get("size")
        size = int(size_raw) if isinstance(size_raw, int | float) else (len(str(text or "").encode("utf-8")))
        return SanitizedPayloadView(
            text=str(text) if text is not None else None,
            size=size,
            sha256=_text(raw.get("sha256")),
            truncated=bool(raw.get("truncated")),
        )
    if isinstance(raw, str) and raw.strip():
        return _sanitize_payload(raw)
    return None


def _openrouter_call_view(block: dict[str, Any], *, raw_response: str | None = None) -> OpenRouterCallView:
    """Project OpenRouter detail from council cycle / status fields into Feed rows."""
    provider_raw = block.get("provider_metadata")
    call_raw = block.get("call_record")
    cost_raw = block.get("cost")
    provider: dict[str, Any] = provider_raw if isinstance(provider_raw, dict) else {}
    call: dict[str, Any] = call_raw if isinstance(call_raw, dict) else {}
    cost: dict[str, Any] = cost_raw if isinstance(cost_raw, dict) else {}

    model = _text(call.get("model") or provider.get("model") or block.get("model"))
    logical = _text(
        call.get("logical_call_id") or provider.get("logical_call_id") or block.get("logical_call_id")
    )
    provider_call_id = _text(
        call.get("provider_call_id") or provider.get("provider_call_id") or block.get("provider_call_id")
    )
    failure = _text(call.get("failure_class") or provider.get("failure_class") or block.get("failure_class"))
    outcome = _text(call.get("outcome") or provider.get("outcome"))
    observability = _text(
        call.get("observability_status")
        or provider.get("observability_status")
        or call.get("request_storage")
        or provider.get("request_storage")
    )
    tokens_in = call.get("input_tokens")
    if tokens_in is None:
        tokens_in = provider.get("input_tokens", cost.get("input_tokens"))
    tokens_out = call.get("output_tokens")
    if tokens_out is None:
        tokens_out = provider.get("output_tokens", cost.get("output_tokens"))
    tokens_total = call.get("total_tokens")
    if tokens_total is None:
        tokens_total = provider.get("total_tokens", cost.get("total_tokens"))
    cost_usd = call.get("reported_cost_usd")
    if cost_usd is None:
        cost_usd = provider.get("reported_cost_usd", cost.get("reported_cost_usd"))
    latency = call.get("latency_ms")
    if latency is None:
        latency = provider.get("latency_ms", cost.get("latency_ms"))

    # Prefer already-persisted sanitized request; else derive only when source exists.
    request_view = _payload_from_stored(
        call.get("sanitized_request") or provider.get("sanitized_request") or block.get("sanitized_request")
    )
    request_persisted = request_view is not None
    if request_view is None:
        request_src = (
            call.get("request")
            or provider.get("request")
            or block.get("request_body")
            or block.get("request")
        )
        if request_src is not None:
            request_view = _sanitize_payload(request_src)
        else:
            request_view = SanitizedPayloadView()

    response_view = _payload_from_stored(
        call.get("sanitized_response") or provider.get("sanitized_response") or block.get("sanitized_response")
    )
    if response_view is None:
        resp_src = raw_response or call.get("raw_response") or block.get("raw_response") or provider.get("raw_response")
        if resp_src is not None:
            response_view = _sanitize_payload(resp_src)
        else:
            response_view = SanitizedPayloadView()

    parsed_bits = [
        f"schema_valid={call.get('schema_valid')}" if "schema_valid" in call else None,
        f"semantic_valid={call.get('semantic_valid')}" if "semantic_valid" in call else None,
        f"order={block.get('model_order_status')}" if block.get("model_order_status") else None,
        outcome,
        failure,
    ]
    if isinstance(call.get("parsed_result"), dict):
        parsed_bits.insert(0, json.dumps(call["parsed_result"], sort_keys=True)[:240])
    elif isinstance(provider.get("parsed_result"), dict):
        parsed_bits.insert(0, json.dumps(provider["parsed_result"], sort_keys=True)[:240])
    parsed_summary = " · ".join(str(b) for b in parsed_bits if b) or None

    product_bits = [
        f"install {block.get('install_source')}" if block.get("install_source") else None,
        f"directive {block.get('directive_id')}" if block.get("directive_id") else None,
        _text(block.get("strategic_intent")),
    ]
    if isinstance(call.get("product_result"), dict):
        product_bits.insert(0, json.dumps(call["product_result"], sort_keys=True)[:240])
    elif isinstance(provider.get("product_result"), dict):
        product_bits.insert(0, json.dumps(provider["product_result"], sort_keys=True)[:240])
    product_summary = " · ".join(str(b) for b in product_bits if b) or None

    present = bool(
        model
        or logical
        or provider_call_id
        or failure
        or tokens_in is not None
        or tokens_out is not None
        or response_view.size
        or request_view.size
        or block.get("reported_cost_usd") is not None
        or cost.get("reported_cost_usd") is not None
        or provider
        or call
    )
    if not present:
        return OpenRouterCallView()

    return OpenRouterCallView(
        present=True,
        model=model,
        requested_model=_text(call.get("requested_model") or provider.get("requested_model")),
        response_model=_text(call.get("response_model") or provider.get("response_model")),
        logical_call_id=logical,
        provider_call_id=provider_call_id,
        run_id=_text(block.get("run_id")),
        cycle_id=_text(block.get("cycle_id")),
        provider=str(call.get("provider") or provider.get("provider") or "openrouter"),
        provider_success=(
            bool(call["provider_success"])
            if isinstance(call.get("provider_success"), bool)
            else (
                bool(provider["provider_success"])
                if isinstance(provider.get("provider_success"), bool)
                else None
            )
        ),
        failure_class=failure,
        outcome=outcome,
        input_tokens=int(tokens_in) if isinstance(tokens_in, int | float) else None,
        output_tokens=int(tokens_out) if isinstance(tokens_out, int | float) else None,
        total_tokens=int(tokens_total) if isinstance(tokens_total, int | float) else None,
        reported_cost_usd=float(cost_usd) if isinstance(cost_usd, int | float) else None,
        latency_ms=float(latency) if isinstance(latency, int | float) else None,
        request=request_view,
        response=response_view,
        parsed_summary=parsed_summary,
        product_summary=product_summary,
        request_persisted=request_persisted,
        observability_status=observability,
    )


def _enrich_council_openrouter(
    panel: CouncilPanel,
    *,
    run_id: str,
    db_path: Path,
) -> CouncilPanel:
    """Read-only: fill OpenRouter detail from durable council_cycles when snapshot lacks it."""
    if panel.openrouter.present and panel.openrouter.response.size:
        # Already have response body; still fill cycle_id if missing.
        if panel.cycle_id:
            return panel
    try:
        from rimplayer.council.dashboard_view import council_block_from_cycle
        from rimplayer.council.store import LedgerCouncilStore
        from rimplayer.ledger import Ledger
    except ImportError:
        return panel

    try:
        ledger = Ledger(db_path)
    except Exception:
        return panel
    try:
        store = LedgerCouncilStore(ledger)
        cycle = store.latest_cycle(run_id)
        if cycle is None:
            return panel
        block = council_block_from_cycle(
            run_id=run_id,
            cycle=cycle,
            enabled_setting=panel.present or bool(panel.directive_id),
            status_label=panel.status_label or "STORED",
            view_label="HISTORICAL",
        )
        call_json = getattr(cycle, "call_record_json", None)
        if isinstance(call_json, str) and call_json.strip():
            parsed = _loads(call_json)
            if isinstance(parsed, dict):
                block["call_record"] = parsed
        raw_response = getattr(cycle, "raw_response", None)
        openrouter = _openrouter_call_view(
            block,
            raw_response=raw_response if isinstance(raw_response, str) else None,
        )
        updates: dict[str, Any] = {}
        if openrouter.present:
            updates["openrouter"] = openrouter
        cycle_id = _text(getattr(cycle, "cycle_id", None))
        if cycle_id and not panel.cycle_id:
            updates["cycle_id"] = cycle_id
        failure = _text(block.get("failure_class"))
        if failure and not panel.failure_class:
            updates["failure_class"] = failure
        order = _text(block.get("model_order_status"))
        if order and not panel.model_order_status:
            updates["model_order_status"] = order
        if not panel.present and (
            block.get("directive_id") or openrouter.present or getattr(cycle, "cycle_id", None)
        ):
            # Surface cycle-backed OpenRouter even when snapshot council_status is thin.
            updates["present"] = True
            if not panel.directive_id:
                updates["directive_id"] = _text(block.get("directive_id"))
            if not panel.install_source:
                updates["install_source"] = _text(block.get("install_source"))
            if not panel.strategic_intent:
                updates["strategic_intent"] = _text(block.get("strategic_intent"))
            if not panel.model:
                updates["model"] = _text(block.get("model"))
            if not panel.run_id:
                updates["run_id"] = run_id
            if not panel.needle_source:
                needle = block.get("needle") if isinstance(block.get("needle"), dict) else {}
                updates["needle_source"] = _text(needle.get("strategy_source"))
                updates["needle_source_id"] = _text(needle.get("strategy_source_id"))
        if not updates:
            return panel
        return panel.model_copy(update=updates)
    except Exception:
        return panel
    finally:
        try:
            ledger.close()
        except Exception:
            pass


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _rag_mode_label(raw: object) -> Literal["SHADOW", "ACTIVE", "OFF", "UNKNOWN"]:
    text = str(raw or "").strip().upper()
    if text in {"SHADOW", "ACTIVE", "OFF"}:
        return text  # type: ignore[return-value]
    return "UNKNOWN"


def _rag_modes(rows: list[dict[str, Any]]) -> RagLayerModes:
    """Latest rag_mode per layer; missing Needle → OFF (PRE50 default), others UNKNOWN."""
    latest: dict[str, str] = {}
    for row in rows:
        layer = str(row.get("layer") or "").strip().lower()
        if layer not in {"grand", "commander", "needle"}:
            continue
        if layer in latest:
            continue
        latest[layer] = _rag_mode_label(row.get("rag_mode"))
    return RagLayerModes(
        grand=_rag_mode_label(latest.get("grand")) if "grand" in latest else "UNKNOWN",
        commander=_rag_mode_label(latest.get("commander")) if "commander" in latest else "UNKNOWN",
        needle=_rag_mode_label(latest.get("needle")) if "needle" in latest else "OFF",
        note="Modes from latest rag_retrievals per layer; no retrieved prose.",
    )


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    return None


def _alert(row: dict[str, Any]) -> AlertView:
    raw = _loads(row.get("raw_payload_json"))
    caused_pause = isinstance(raw, dict) and raw.get("caused_pause") is True
    caused_replan = isinstance(raw, dict) and (
        raw.get("caused_review") is True or raw.get("caused_replan") is True
    )
    severity_value = row.get("severity") if isinstance(row.get("severity"), int) else None
    severity_word = None
    if severity_value is not None:
        from rimplayer.alerts.severity import severity_name

        severity_word = severity_name(severity_value)
    elif row.get("priority"):
        severity_word = _priority_to_severity_word(str(row.get("priority")))
    return AlertView(
        alert_key=str(row.get("alert_id") or row.get("label")),
        label=str(row.get("label") or ""),
        normalized_kind=row.get("normalized_kind"),
        category=row.get("category") if isinstance(row.get("category"), str) else None,
        priority=str(row.get("priority") or severity_word or "info"),
        severity=severity_word,
        severity_value=severity_value,
        active=bool(row.get("active")),
        target_pawn_ids=_int_list(row.get("targets_json")),
        opened_tick=int(row.get("first_seen_tick") or 0),
        last_seen_tick=int(row.get("last_seen_tick") or 0),
        cleared_tick=row.get("cleared_tick") if isinstance(row.get("cleared_tick"), int) else None,
        caused_pause=caused_pause,
        caused_replan=caused_replan,
        origin=_text(row.get("source_type")) or _text(row.get("normalized_kind")) or "ledger",
        response_class=_response_class(raw, caused_pause=caused_pause, caused_replan=caused_replan),
        source_type=_text(row.get("source_type")),
        lifecycle_state=_text(row.get("lifecycle_state")),
        fingerprint=_text(row.get("fingerprint")),
    )


def _alert_panel(alerts: list[AlertView]) -> AlertPanelView:
    active = [a for a in alerts if a.active]
    critical = sum(1 for a in active if (a.severity_value or 0) >= 60 or (a.severity or "").upper() == "CRITICAL")
    warning = sum(
        1
        for a in active
        if (40 <= (a.severity_value or 0) < 60)
        or (a.severity or "").upper() in {"WARNING", "DANGER"}
    )
    watch = sum(
        1
        for a in active
        if (30 <= (a.severity_value or 0) < 40) or (a.severity or "").upper() == "WATCH"
    )
    unknown = sum(1 for a in active if (a.normalized_kind or "") in {"UNKNOWN_RIMWORLD_ALERT", "OTHER"})
    compact: list[dict[str, object]] = [
        {
            "alert_instance_id": a.alert_key,
            "kind": a.normalized_kind,
            "category": a.category,
            "label": a.label,
            "severity": a.severity or a.priority,
            "age_ticks": max(0, a.last_seen_tick - a.opened_tick),
        }
        for a in active[:20]
    ]
    return AlertPanelView(
        active=compact,
        critical_count=critical,
        warning_count=warning,
        watch_count=watch,
        unknown_count=unknown,
        clear=not active,
    )


def _severity_rank(priority: str) -> int:
    return {
        "critical": 60,
        "danger": 50,
        "high": 50,
        "warning": 40,
        "medium": 40,
        "watch": 30,
        "low": 30,
        "notice": 20,
        "info": 10,
    }.get(priority.strip().lower(), 0)


def _priority_to_severity_word(priority: str) -> str:
    return {
        "critical": "CRITICAL",
        "high": "DANGER",
        "danger": "DANGER",
        "medium": "WARNING",
        "warning": "WARNING",
        "low": "WATCH",
        "watch": "WATCH",
        "info": "INFO",
        "notice": "NOTICE",
    }.get(priority.strip().lower(), "WATCH")


def _response_class(raw: object, *, caused_pause: bool, caused_replan: bool) -> ResponseClass:
    if caused_pause:
        return "pause"
    if caused_replan:
        return "review"
    if isinstance(raw, dict) and raw.get("caused_reflex") is True:
        return "reflex"
    if isinstance(raw, dict) and raw.get("log_only") is True:
        return "log-only"
    return "not_recorded"


def _clip(text: str, limit: int = 280) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _labeled(items: object, keys: tuple[str, ...], limit: int = 6) -> list[str]:
    if not isinstance(items, list):
        return []
    found: list[str] = []
    for item in items:
        label: str | None = None
        if isinstance(item, str) and item.strip():
            label = item
        elif isinstance(item, dict):
            for key in keys:
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    label = value
                    break
        if label is None:
            continue
        found.append(_clip(label, 160))
        if len(found) >= limit:
            break
    return found


def _doctrine(row: dict[str, Any] | None) -> DoctrinePanel:
    if not row:
        return DoctrinePanel()
    payload = _loads(row.get("doctrine_json"))
    if not isinstance(payload, dict):
        payload = {}
    goals = _labeled(payload.get("primary_goals"), ("title",))
    constraints = _labeled(payload.get("hard_constraints"), ("statement",))
    risks = _labeled(payload.get("strategic_risks"), ("title",))
    extra = _labeled(_loads(row.get("risk_register_json")), ("title", "statement"))
    for item in extra:
        if item not in risks and len(risks) < 6:
            risks.append(item)
    thesis = _text(row.get("strategic_thesis")) or "Grand doctrine"
    brief = _text(payload.get("commander_brief"))
    planned = row.get("planned_end_tick")
    return DoctrinePanel(
        present=True,
        title=thesis,
        summary=_clip(brief or thesis),
        goal=goals[0] if goals else thesis,
        constraints=constraints,
        risks=risks,
        objectives=goals,
        personality=_text(row.get("personality")),
        status=_text(row.get("status")),
        next_review=f"planned end tick {planned}" if isinstance(planned, int) else None,
    )


def _epoch(row: dict[str, Any] | None) -> EpochPanel:
    if not row:
        return EpochPanel()
    plan = _loads(row.get("plan_json"))
    if not isinstance(plan, dict):
        plan = {}
    objectives = _labeled(plan.get("objectives"), ("title",))
    constraints = _labeled(plan.get("hard_constraints"), ("statement",))
    risks = _labeled(plan.get("risk_register"), ("title",))
    start = row.get("start_day")
    end = row.get("planned_end_day")
    window = None
    if isinstance(start, int | float) and isinstance(end, int | float):
        window = f"day {start:g}–{end:g}"
    rationale = _text(row.get("short_rationale")) or "Commander epoch is open."
    needle = _text(plan.get("needle_operating_brief"))
    return EpochPanel(
        present=True,
        title=f"Epoch {window}" if window else "Commander epoch",
        summary=_clip(rationale),
        window=window,
        goal=objectives[0] if objectives else None,
        constraints=constraints,
        risks=risks,
        objectives=objectives,
        personality=_text(row.get("personality_name")),
        status=_text(row.get("status")),
        needle_focus=_clip(needle) if needle else None,
        next_review=f"planned end {window}" if window else None,
    )


def _strategy(payload: dict[str, Any], latest: dict[str, Any] | None, route: PlannerRoute) -> StrategySummary:
    title = _text((latest or {}).get("strategy_title")) or _text(payload.get("strategy")) or "Deterministic survival"
    summary = _text((latest or {}).get("strategy_summary")) or "Controller snapshot strategy."
    rationale = _text((latest or {}).get("short_rationale"))
    tick = _optional_int((latest or {}).get("game_tick") or payload.get("game_tick"))
    confidence = (latest or {}).get("confidence")
    needle = payload.get("needle_confidence")
    if not isinstance(confidence, int | float):
        confidence = needle if isinstance(needle, int | float) else None
    return StrategySummary(
        strategy_id=_text((latest or {}).get("decision_id")),
        title=title,
        summary=summary,
        rationale=rationale,
        created_tick=tick,
        updated_tick=tick,
        planner_route=route,
        review_trigger=_text((latest or {}).get("trigger")),
        confidence=float(confidence) if isinstance(confidence, int | float) else None,
    )


def _planner(latest: dict[str, Any] | None, route: PlannerRoute) -> PlannerView:
    if latest is None:
        return PlannerView(planner_route=route)
    proposal = _loads(latest.get("proposal_json"))
    rejected = _loads(latest.get("rejected_json"))
    result = _text(latest.get("result"))
    return PlannerView(
        decision_id=latest.get("decision_id"),
        observation_tick=latest.get("game_tick"),
        trigger=_text(latest.get("trigger")),
        planner_route=_route(latest.get("route") or route),
        confidence=latest.get("confidence") if isinstance(latest.get("confidence"), int | float) else None,
        result=result,
        short_rationale=_text(latest.get("short_rationale")),
        accepted_summary=_needle_tool_summary(proposal),
        rejected_summary=_validator_summary(rejected, result),
    )


def _extract_tool_dicts(value: object) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        items = (
            value.get("accepted")
            or value.get("tools")
            or value.get("proposals")
            or value.get("selected_tools")
        )
        if value.get("tool") and not isinstance(items, list):
            items = [value]
    elif isinstance(value, list):
        items = value
    else:
        return []
    if not isinstance(items, list):
        return []
    found: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            found.append({"tool": item.strip(), "args": {}})
        elif isinstance(item, dict) and item.get("tool"):
            args = item.get("args")
            found.append(
                {
                    "tool": str(item["tool"]),
                    "args": args if isinstance(args, dict) else {},
                }
            )
    return found


def _needle_tool_summary(proposal: object) -> str | None:
    """Plain tool/args line for the operator deck. Omits model rationales."""
    tools = _extract_tool_dicts(proposal)
    if not tools:
        return None
    first = tools[0]
    tool = str(first.get("tool") or "unknown")
    args = first.get("args") if isinstance(first.get("args"), dict) else {}
    if args:
        bits = ", ".join(f"{key}={value}" for key, value in list(args.items())[:6])
        line = f"Last chosen tool was {tool} with {bits}."
    else:
        line = f"Last chosen tool was {tool} with no arguments."
    if len(tools) > 1:
        line += f" {len(tools) - 1} additional tool(s) were also selected."
    return _clip(line, 320)


def _validator_summary(rejected: object, result: str | None) -> str | None:
    rejected_tools = _extract_tool_dicts(rejected) if rejected is not None else []
    if isinstance(rejected, list) and rejected and not rejected_tools:
        labels: list[str] = []
        for item in rejected[:3]:
            if isinstance(item, dict):
                label = item.get("reason") or item.get("kind") or item.get("tool")
                if label is not None:
                    labels.append(str(label))
            elif item:
                labels.append(str(item))
        if labels:
            return _clip("Validator rejected: " + "; ".join(labels) + ".", 320)
    if rejected_tools:
        names = ", ".join(str(item.get("tool") or "tool") for item in rejected_tools[:4])
        return _clip(f"Validator rejected {names}.", 320)
    if result:
        return f"Validator recorded result {result}."
    return None


def _brief(value: object) -> str | None:
    if value is None:
        return None
    text = json.dumps(value, default=str)
    if len(text) > 240:
        return text[:237] + "..."
    return text


def _cards(latest: dict[str, Any] | None) -> list[StrategyCardRef]:
    raw = _loads((latest or {}).get("strategy_card_ids_json")) if latest else None
    if not isinstance(raw, list):
        return []
    cards: list[StrategyCardRef] = []
    for item in raw:
        if isinstance(item, str) and item:
            cards.append(StrategyCardRef(card_id=item, title=item))
        elif isinstance(item, dict) and item.get("card_id"):
            cards.append(
                StrategyCardRef(
                    card_id=str(item["card_id"]),
                    title=str(item.get("title") or item["card_id"]),
                    category=str(item.get("category") or "unspecified"),
                )
            )
    return cards


def _dialog_status_line(panel: DialogPanel) -> str | None:
    if not panel.instrumented or panel.status in {"NONE", "NOT_INSTRUMENTED"}:
        return None
    return f"{panel.status} {panel.title or panel.dialog_class or ''}".strip()


def _panel_status(
    raw: str,
) -> Literal["NONE", "DETECTED", "RESOLVING", "RESOLVED", "ESCALATED", "FAILED_SAFE", "NOT_INSTRUMENTED"]:
    if raw == "RESOLVING":
        return "RESOLVING"
    if raw == "RESOLVED":
        return "RESOLVED"
    if raw == "ESCALATED":
        return "ESCALATED"
    if raw == "FAILED_SAFE":
        return "FAILED_SAFE"
    if raw in {"DETECTED", "CLASSIFIED"}:
        return "DETECTED"
    return "DETECTED"


def _dialog_panel(
    events: list[dict[str, Any]],
    attempts: list[dict[str, Any]],
    names: list[dict[str, Any]],
    *,
    manager_on: bool,
) -> DialogPanel:
    if not events and not manager_on:
        return DialogPanel()
    open_rows = [row for row in events if str(row.get("status") or "") not in {"RESOLVED", "NONE"}]
    current = open_rows[-1] if open_rows else None
    if current is None:
        return DialogPanel(instrumented=True, status="NONE", retries=0, note="No blocking dialog is open.")
    fingerprint = str(current.get("fingerprint") or "")
    retries = sum(
        1
        for row in attempts
        if row.get("fingerprint") == fingerprint and row.get("action") == "close_window"
    )
    assigned = next((row.get("assigned_name") for row in names if row.get("fingerprint") == fingerprint), None)
    title = _text(current.get("title"))
    if isinstance(assigned, str) and assigned:
        title = f"{title} ({assigned})" if title else assigned
    raw_status = str(current.get("status") or "DETECTED")
    return DialogPanel(
        instrumented=True,
        status=_panel_status(raw_status),
        dialog_type=_text(current.get("category")),
        title=title,
        dialog_class=_text(current.get("window_type")),
        first_seen_tick=_optional_int(current.get("first_seen_tick")),
        retries=retries,
        last_action=_text(current.get("action")),
        note=f"{raw_status} {current.get('category') or ''}".strip(),
    )


def _timeline(
    alerts: list[AlertView],
    actions: list[ActionView],
    decisions: list[dict[str, Any]],
    failures: list[dict[str, Any]],
    saves: list[dict[str, Any]],
    dialog_events: list[dict[str, Any]] | None = None,
    dialog_resolutions: list[dict[str, Any]] | None = None,
) -> list[TimelineEvent]:
    events: list[TimelineEvent] = []
    for alert in alerts:
        events.append(
            TimelineEvent(
                event_id=f"alert-open-{alert.alert_key}",
                game_tick=alert.opened_tick,
                category="alert",
                severity=alert.priority,
                title=f"Alert opened: {alert.label}",
                summary=alert.normalized_kind or alert.label,
                pawn_ids=alert.target_pawn_ids,
                actor="colony",
            )
        )
        if alert.cleared_tick is not None:
            events.append(
                TimelineEvent(
                    event_id=f"alert-clear-{alert.alert_key}",
                    game_tick=alert.cleared_tick,
                    category="alert",
                    severity="info",
                    title=f"Alert cleared: {alert.label}",
                    summary=alert.label,
                    pawn_ids=alert.target_pawn_ids,
                    actor="colony",
                )
            )
    for action in actions:
        events.append(
            TimelineEvent(
                event_id=f"action-{action.intent_id}",
                game_tick=action.game_tick or 0,
                wall_time=action.created_at,
                category="action",
                severity="info",
                title=f"{action.result} {action.kind}",
                summary=action.target or action.semantic or action.kind,
                related_action_id=action.intent_id,
                actor=action.source or "controller",
            )
        )
    for decision in decisions:
        events.append(
            TimelineEvent(
                event_id=f"plan-{decision.get('decision_id')}",
                game_tick=int(decision.get("game_tick") or 0),
                wall_time=decision.get("created_at"),
                category="planner",
                severity="info",
                title=str(decision.get("strategy_title") or decision.get("route") or "Planner decision"),
                summary=str(decision.get("short_rationale") or decision.get("result") or ""),
                related_planner_decision_id=str(decision.get("decision_id") or "") or None,
                actor=_text(decision.get("route")) or "needle",
            )
        )
    for failure in failures:
        component = _text(failure.get("component")) or "lifecycle"
        events.append(
            TimelineEvent(
                event_id=f"fail-{failure.get('failure_id')}",
                game_tick=int(failure.get("game_tick") or 0),
                wall_time=failure.get("created_at") or failure.get("last_seen_at"),
                category=component,
                severity=str(failure.get("severity") or "high"),
                title=str(failure.get("category") or "failure"),
                summary=str(failure.get("message") or ""),
                actor=component,
            )
        )
    for save in saves:
        events.append(
            TimelineEvent(
                event_id=f"save-{save.get('checkpoint_id')}",
                game_tick=int(save.get("game_tick") or 0),
                wall_time=save.get("created_at"),
                category="save",
                severity="info",
                title=f"Save {save.get('save_name')}",
                summary="verified" if save.get("verified") else "checkpoint",
                actor="lifecycle",
            )
        )
    for row in dialog_events or []:
        events.append(
            TimelineEvent(
                event_id=f"dialog-{row.get('event_id')}",
                game_tick=int(row.get("first_seen_tick") or row.get("game_tick") or 0),
                wall_time=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
                category="dialog",
                severity=str(row.get("severity") or "info").lower(),
                title=f"{row.get('status')} {row.get('category')}",
                summary=str(row.get("title") or row.get("window_type") or ""),
                actor="Blocking Dialog Manager",
            )
        )
    for row in dialog_resolutions or []:
        events.append(
            TimelineEvent(
                event_id=f"dialog-resolution-{row.get('resolution_id')}",
                game_tick=int(row.get("game_tick") or 0),
                wall_time=row.get("resolved_at") if isinstance(row.get("resolved_at"), str) else None,
                category="dialog",
                severity="critical" if row.get("escalated") else "info",
                title=f"{row.get('status')} {row.get('action')}",
                summary=str(row.get("title") or row.get("error") or ""),
                actor="Blocking Dialog Manager",
            )
        )
    events.sort(key=lambda item: (item.game_tick, item.wall_time or ""), reverse=True)
    return events[:100]
