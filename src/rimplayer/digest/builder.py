"""Deterministic StrategicDigest builder. Pure function of DigestInputs; no I/O, no model, no RIMAPI."""

from __future__ import annotations

from collections import Counter
from typing import Literal

from rimplayer.digest.models import (
    DIGEST_BYTE_BUDGET,
    DOMAIN_ORDER,
    EXECUTION_WINDOW_TICKS,
    MAX_ALERTS,
    MAX_COMMITMENTS,
    MAX_REPEATS,
    MAX_SOURCES,
    MAX_SUMMARY,
    MAX_THREATS,
    MAX_TRENDS,
    MIN_CRITICAL_ALERTS,
    OUTCOME_KEYS,
    TREND_MIN_SPAN_TICKS,
    TREND_WINDOW_TICKS,
    ActionFact,
    AlertLine,
    CommitmentCounts,
    CommitmentLine,
    DigestDomain,
    DigestInputs,
    DomainSummary,
    ExecutionSummary,
    Level,
    SafetyFlags,
    StrategicDigest,
    ThreatLine,
    TrendLine,
    semantic_text,
)

TICKS_PER_HOUR = 2500

FIRE_KINDS = frozenset({"FIRE_ACTIVE", "FIRE"})
HOSTILE_KINDS = frozenset({"HOSTILE_PRESENT", "RAID", "MANHUNTER", "ACTIVE_EXTERNAL_THREAT", "ACTIVE_LOCAL_THREAT"})
STARVATION_KINDS = frozenset({"STARVATION"})
FOOD_WATCH_KINDS = frozenset({"FOOD_LOW", "LOW_FOOD", "NO_FOOD_SOURCE"})
MEDICAL_CRITICAL_KINDS = frozenset({"MEDICAL_EMERGENCY", "BLEEDING", "COLONIST_DOWNED", "RESCUE_REQUIRED"})
MEDICAL_WATCH_KINDS = frozenset({"NEEDS_TREATMENT", "INFECTION", "NO_DOCTOR", "MEDICAL_REQUIRED"})
TEMPERATURE_KINDS = frozenset({"LETHAL_HEAT", "LETHAL_COLD", "TEMPERATURE"})
DIALOG_KINDS = frozenset({"BLOCKING_DIALOG", "BLOCKING_DIALOG_UNKNOWN"})
BREAK_KINDS = frozenset({"EXTREME_BREAK_RISK", "MAJOR_BREAK_RISK", "MENTAL_BREAK_RISK", "BREAK_RISK"})
POWER_KINDS = frozenset({"POWER_FAILURE", "POWER_SHORTAGE", "SOLAR_FLARE"})
WORLD_KINDS = frozenset({"QUEST_AVAILABLE", "COLONIST_KIDNAPPED"})
OPEN_COMMITMENT = frozenset({"PLANNED", "ACTIVE", "BLOCKED"})

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "OPPORTUNISTIC": 4}
_TREND_METRICS: tuple[tuple[str, float], ...] = (
    ("food_days", 0.25),
    ("population", 1.0),
    ("downed", 1.0),
    ("hostile_count", 1.0),
    ("medicine", 1.0),
    ("meals", 1.0),
    ("wealth", 250.0),
)
_ALWAYS_TREND = frozenset({"food_days"})


def _alert_severity_label(value: int) -> str:
    if value >= 60:
        return "CRITICAL"
    if value >= 50:
        return "HIGH"
    if value >= 40:
        return "MEDIUM"
    return "LOW"


def _num(value: float | int | None) -> str:
    if value is None:
        return "?"
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.1f}"


def _kinds(inputs: DigestInputs) -> set[str]:
    return {alert.kind for alert in inputs.alerts}


def _monitoring_hit(inputs: DigestInputs, obligation: str) -> bool:
    for fact in inputs.monitoring:
        if fact.obligation_id == obligation and fact.status == "FRESH" and fact.severity in ("CRITICAL", "HIGH"):
            return True
    return False


def build_safety(inputs: DigestInputs) -> SafetyFlags:
    s = inputs.scalars
    kinds = _kinds(inputs)
    unknown: list[str] = []
    if s.fire_emergency is None and not kinds:
        unknown.append("fire")
    if s.hostile_count is None:
        unknown.append("hostiles")
    if s.food_days is None:
        unknown.append("food")
    if s.downed is None and s.bleeding is None:
        unknown.append("medical")
    fire = bool(s.fire_emergency) or bool(kinds & FIRE_KINDS) or _monitoring_hit(inputs, "fire.alert")
    hostiles = int(s.hostile_count or 0)
    under_attack = bool(s.under_attack)
    if hostiles == 0 and (kinds & HOSTILE_KINDS or _monitoring_hit(inputs, "hostiles.presence")):
        hostiles = 1
    starvation = bool(s.starving) or bool(kinds & STARVATION_KINDS)
    food_critical = (
        starvation or (s.food_days is not None and s.food_days < 1.0) or _monitoring_hit(inputs, "food.days")
    )
    downed = int(s.downed or 0)
    bleeding = int(s.bleeding or 0)
    medical = (
        downed > 0
        or bleeding > 0
        or bool(kinds & MEDICAL_CRITICAL_KINDS)
        or _monitoring_hit(inputs, "population.downed")
    )
    temperature = bool(s.temperature_emergency) or bool(kinds & TEMPERATURE_KINDS)
    dialog = (
        inputs.blocking_windows > 0
        or bool(kinds & DIALOG_KINDS)
        or any(d.status.upper() not in ("RESOLVED", "CLOSED") for d in inputs.dialogs)
    )
    return SafetyFlags(
        fire=fire,
        hostiles=hostiles,
        under_attack=under_attack,
        starvation=starvation,
        food_critical=food_critical,
        medical_emergency=medical,
        downed=downed,
        bleeding=bleeding,
        temperature_emergency=temperature,
        blocking_dialog=dialog,
        engineering_terminal=None
        if inputs.engineering_terminal is None
        else semantic_text(inputs.engineering_terminal, 48),
        unknown=unknown,
    )


def _summary(text: str) -> str:
    return semantic_text(text, MAX_SUMMARY)


def build_domains(inputs: DigestInputs, safety: SafetyFlags) -> list[DomainSummary]:
    s = inputs.scalars
    kinds = _kinds(inputs)
    rows: dict[DigestDomain, DomainSummary] = {}

    def put(domain: DigestDomain, level: Level, parts: list[str]) -> None:
        rows[domain] = DomainSummary(domain=domain, level=level, summary=_summary("; ".join(parts)))

    # survival: food, fire, temperature
    if safety.starvation or safety.food_critical or safety.fire or safety.temperature_emergency:
        level = Level.CRITICAL
    elif (s.food_days is not None and s.food_days < 3.0) or kinds & FOOD_WATCH_KINDS:
        level = Level.WATCH
    elif s.food_days is None:
        level = Level.UNKNOWN
    else:
        level = Level.OK
    parts = [f"food {_num(s.food_days)}d"]
    if s.meals is not None:
        parts.append(f"meals {s.meals}")
    if safety.starvation:
        parts.append("starving")
    if "NO_FOOD_SOURCE" in kinds:
        parts.append("no meal source")
    if safety.fire:
        parts.append("FIRE")
    if safety.temperature_emergency:
        parts.append("temperature emergency")
    if s.outdoor_temp is not None:
        parts.append(f"outdoor {_num(s.outdoor_temp)}C")
    put(DigestDomain.SURVIVAL, level, parts)

    # security
    if safety.hostiles > 0 or safety.under_attack:
        level = Level.CRITICAL
    elif s.hostile_count is None:
        level = Level.UNKNOWN
    elif (s.population or 0) >= 2 and s.combat_capable is not None and s.combat_capable <= 1:
        level = Level.WATCH
    else:
        level = Level.OK
    parts = [f"hostiles {safety.hostiles}"]
    if safety.under_attack:
        parts.append("under attack")
    if s.combat_capable is not None:
        parts.append(f"combat-capable {s.combat_capable}")
    put(DigestDomain.SECURITY, level, parts)

    # medical
    if safety.medical_emergency:
        level = Level.CRITICAL
    elif kinds & MEDICAL_WATCH_KINDS or (s.medicine is not None and s.medicine <= 0 and (s.population or 0) > 0):
        level = Level.WATCH
    elif s.downed is None and s.bleeding is None and s.medicine is None:
        level = Level.UNKNOWN
    else:
        level = Level.OK
    parts = [f"downed {safety.downed}", f"bleeding {safety.bleeding}", f"medicine {_num(s.medicine)}"]
    if kinds & MEDICAL_WATCH_KINDS:
        parts.append("treatment needed")
    put(DigestDomain.MEDICAL, level, parts)

    # economy
    if s.wealth is None and s.meals is None and s.raw_food is None:
        level = Level.UNKNOWN
    elif s.meals == 0 and s.raw_food == 0:
        level = Level.WATCH
    else:
        level = Level.OK
    parts = [f"wealth {_num(s.wealth)}"]
    if s.raw_food is not None:
        parts.append(f"raw food {s.raw_food}")
    put(DigestDomain.ECONOMY, level, parts)

    # infrastructure: beds, power
    power_known = s.power_reliable and s.power_margin is not None
    if kinds & {"POWER_FAILURE"} or (power_known and s.power_margin is not None and s.power_margin < 0):
        level = Level.CRITICAL
    elif (
        (s.beds is not None and s.population is not None and s.beds < s.population)
        or kinds & POWER_KINDS
        or (s.critical_unpowered or 0) > 0
    ):
        level = Level.WATCH
    elif s.beds is None and not power_known:
        level = Level.UNKNOWN
    else:
        level = Level.OK
    parts = [f"beds {_num(s.beds)}/{_num(s.population)}"]
    parts.append(f"power {_num(s.power_margin)}W" if power_known else "power unknown")
    if s.critical_unpowered:
        parts.append(f"critical unpowered {s.critical_unpowered}")
    put(DigestDomain.INFRASTRUCTURE, level, parts)

    # research
    project = (s.research_project or "").strip()
    if not project:
        level, text = Level.UNKNOWN, "no data"
    elif project.lower() == "none":
        level, text = Level.WATCH, "idle"
    else:
        level, text = Level.OK, f"project {semantic_text(project, 48)}"
    put(DigestDomain.RESEARCH, level, [text])

    # population
    breaks = sorted(kinds & BREAK_KINDS)
    if s.population == 0:
        level = Level.CRITICAL
    elif "EXTREME_BREAK_RISK" in kinds or "MAJOR_BREAK_RISK" in kinds:
        level = Level.WATCH
    elif s.population is None:
        level = Level.UNKNOWN
    else:
        level = Level.OK
    parts = [f"colonists {_num(s.population)}"]
    if breaks:
        parts.append("break risk " + ",".join(b.split("_")[0].lower() for b in breaks))
    put(DigestDomain.POPULATION, level, parts)

    # world
    world = sorted(kinds & WORLD_KINDS)
    if "COLONIST_KIDNAPPED" in kinds:
        level, text = Level.WATCH, "colonist kidnapped"
    elif world:
        level, text = Level.WATCH, "quest available"
    else:
        level, text = Level.UNKNOWN, "no world signal"
    put(DigestDomain.WORLD, level, [text])

    return [rows[d] for d in DOMAIN_ORDER]


def build_threats(inputs: DigestInputs, safety: SafetyFlags) -> list[ThreatLine]:
    threats: list[ThreatLine] = []
    if safety.fire:
        threats.append(ThreatLine(kind="FIRE", level=Level.CRITICAL, summary="fire on the map"))
    if safety.hostiles or safety.under_attack:
        text = f"hostiles {safety.hostiles}" + (" attacking" if safety.under_attack else " present")
        threats.append(ThreatLine(kind="HOSTILES", level=Level.CRITICAL, summary=text))
    if safety.starvation:
        threats.append(ThreatLine(kind="STARVATION", level=Level.CRITICAL, summary="colonists starving"))
    elif safety.food_critical:
        threats.append(
            ThreatLine(kind="FOOD", level=Level.CRITICAL, summary=f"food {_num(inputs.scalars.food_days)} days")
        )
    if safety.medical_emergency:
        threats.append(
            ThreatLine(
                kind="MEDICAL",
                level=Level.CRITICAL,
                summary=f"downed {safety.downed} bleeding {safety.bleeding}",
            )
        )
    if safety.temperature_emergency:
        threats.append(ThreatLine(kind="TEMPERATURE", level=Level.CRITICAL, summary="lethal temperature"))
    if safety.blocking_dialog:
        threats.append(ThreatLine(kind="DIALOG", level=Level.CRITICAL, summary="blocking dialog open"))
    if safety.engineering_terminal:
        threats.append(
            ThreatLine(kind="TERMINAL", level=Level.CRITICAL, summary=f"terminal {safety.engineering_terminal}")
        )
    return threats


def build_alerts(inputs: DigestInputs) -> list[AlertLine]:
    rows: list[tuple[int, int, str, AlertLine]] = []
    for fact in inputs.monitoring:
        stale = fact.status != "FRESH"
        if fact.severity not in ("CRITICAL", "HIGH"):
            continue
        if fact.status == "UNAVAILABLE" and fact.severity != "CRITICAL":
            continue
        text = fact.signal or fact.obligation_id
        if stale:
            text = f"{fact.status.lower()}: {text}"
        line = AlertLine(
            source="monitoring",
            key=semantic_text(fact.obligation_id, 40),
            severity=fact.severity,
            text=semantic_text(text),
        )
        rows.append((SEVERITY_ORDER.get(fact.severity, 9), 0, fact.obligation_id, line))
    seen: set[str] = set()
    for alert in sorted(inputs.alerts, key=lambda a: (-a.severity, a.kind, a.label)):
        if alert.severity < 40 or alert.kind in seen:
            continue
        seen.add(alert.kind)
        label = _alert_severity_label(alert.severity)
        line = AlertLine(
            source="game",
            key=semantic_text(alert.kind, 40),
            severity=label,
            text=semantic_text(alert.label or alert.kind),
        )
        rows.append((SEVERITY_ORDER.get(label, 9), 1, alert.kind, line))
    rows.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in rows[:MAX_ALERTS]]


def build_commitments(inputs: DigestInputs) -> tuple[list[CommitmentLine], CommitmentCounts]:
    counts = CommitmentCounts()
    open_rows = []
    for fact in inputs.commitments:
        status = fact.status.upper()
        if status in OPEN_COMMITMENT:
            counts.open += 1
            if status == "BLOCKED":
                counts.blocked += 1
            open_rows.append(fact)
        elif status == "DONE":
            counts.done += 1
        elif status == "EXPIRED":
            counts.expired += 1
        elif status == "SUPERSEDED":
            counts.superseded += 1
        else:
            counts.other += 1
    open_rows.sort(key=lambda f: (f.due_tick if f.due_tick is not None else 1 << 62, f.objective_id))
    lines: list[CommitmentLine] = []
    for fact in open_rows[:MAX_COMMITMENTS]:
        due = None
        if fact.due_tick is not None:
            due = round(max(fact.due_tick - inputs.tick, 0) / TICKS_PER_HOUR, 1)
        lines.append(
            CommitmentLine(
                objective_id=semantic_text(fact.objective_id, 48),
                domain=fact.domain,
                status=fact.status.upper(),
                due_in_h=due,
            )
        )
    return lines, counts


def build_trends(inputs: DigestInputs) -> list[TrendLine]:
    window = [s for s in inputs.history if inputs.tick - TREND_WINDOW_TICKS <= s.tick <= inputs.tick]
    window.sort(key=lambda s: s.tick)
    trends: list[TrendLine] = []
    for metric, threshold in _TREND_METRICS:
        points = [(s.tick, getattr(s, metric)) for s in window if getattr(s, metric) is not None]
        if len(points) < 2:
            continue
        (t0, v0), (t1, v1) = points[0], points[-1]
        if t1 - t0 < TREND_MIN_SPAN_TICKS:
            continue
        delta = round(float(v1) - float(v0), 2)
        direction: Literal["UP", "DOWN", "FLAT"] = "FLAT" if abs(delta) < threshold else ("UP" if delta > 0 else "DOWN")
        if direction == "FLAT" and metric not in _ALWAYS_TREND:
            continue
        trends.append(
            TrendLine(
                metric=metric,
                window_h=round((t1 - t0) / TICKS_PER_HOUR, 1),
                start=round(float(v0), 2),
                end=round(float(v1), 2),
                delta=delta,
                direction=direction,
            )
        )
    return trends[:MAX_TRENDS]


def _outcome(action: ActionFact) -> str:
    raw = (action.outcome_class or "").upper()
    if raw in OUTCOME_KEYS:
        return raw
    if "REJECTED" in raw:
        return "REJECTED"
    if "FAIL" in raw or "ERROR" in raw:
        return "FAILED"
    result = action.result.upper()
    if result in ("REJECTED", "AUTHORIZATION_REJECTED", "GAME_REJECTED") or result.endswith("_REJECTED"):
        return "REJECTED"
    if result in ("FAILED", "ERROR", "TIMEOUT", "API_ERROR") or result.endswith("_FAILED"):
        return "FAILED"
    if result in ("UNCHANGED", "ALREADY_SATISFIED"):
        return "UNCHANGED"
    return "OTHER"


def _kind_token(value: str) -> str:
    return semantic_text(value.split(":", 1)[0], 32) or "unknown"


def build_execution(inputs: DigestInputs) -> ExecutionSummary:
    start = inputs.tick - EXECUTION_WINDOW_TICKS
    window = [a for a in inputs.actions if start <= a.tick <= inputs.tick]
    window.sort(key=lambda a: (a.tick, a.source, a.kind, a.result))
    outcomes = Counter(_outcome(a) for a in window)
    sources = Counter(_kind_token(a.source) for a in window)
    repeats = Counter((_kind_token(a.kind), _outcome(a)) for a in window)
    top_sources = sorted(sources.items(), key=lambda kv: (-kv[1], kv[0]))
    by_source = dict(top_sources[:MAX_SOURCES])
    rest = sum(count for _, count in top_sources[MAX_SOURCES:])
    if rest:
        by_source["other"] = rest
    repeat_lines = [
        f"{kind} {outcome} x{count}"
        for (kind, outcome), count in sorted(repeats.items(), key=lambda kv: (-kv[1], kv[0]))
        if count >= 3 and outcome != "VERIFIED_EFFECT"
    ][:MAX_REPEATS]
    verified = [a for a in window if _outcome(a) == "VERIFIED_EFFECT"]
    return ExecutionSummary(
        window_h=round(EXECUTION_WINDOW_TICKS / TICKS_PER_HOUR, 1),
        total=len(window),
        by_outcome={key: outcomes[key] for key in OUTCOME_KEYS if outcomes.get(key)},
        by_source=by_source,
        repeats=repeat_lines,
        last_verified=None if not verified else _kind_token(verified[-1].kind),
    )


def _trim(digest: StrategicDigest, budget: int) -> StrategicDigest:
    """Drop optional rows until under budget.

    Safety flags, all domains and CRITICAL threats are never dropped; CRITICAL alerts keep a floor of
    MIN_CRITICAL_ALERTS rows (the facts behind them are already carried by safety flags and threats).
    """
    truncated: list[str] = list(digest.truncated)

    def over(d: StrategicDigest) -> bool:
        return d.packet_bytes() > budget

    steps: list[tuple[str, str]] = [
        ("trends", "trends"),
        ("execution.repeats", "repeats"),
        ("execution.by_source", "by_source"),
        ("alerts", "alerts_noncritical"),
        ("commitments", "commitments"),
        ("threats", "threats_noncritical"),
        ("alerts", "alerts_critical"),
    ]
    for label, step in steps:
        while over(digest):
            updated = _drop_one(digest, step)
            if updated is None:
                break
            digest = updated
            if label not in truncated:
                truncated.append(label)
                digest = digest.model_copy(update={"truncated": list(truncated)})
    return digest


def _drop_one(digest: StrategicDigest, step: str) -> StrategicDigest | None:
    if step == "trends" and digest.trends:
        return digest.model_copy(update={"trends": digest.trends[:-1]})
    if step == "repeats" and digest.execution.repeats:
        return digest.model_copy(
            update={"execution": digest.execution.model_copy(update={"repeats": digest.execution.repeats[:-1]})}
        )
    if step == "by_source" and digest.execution.by_source:
        return digest.model_copy(update={"execution": digest.execution.model_copy(update={"by_source": {}})})
    if step == "alerts_noncritical":
        for index in range(len(digest.alerts) - 1, -1, -1):
            if digest.alerts[index].severity != "CRITICAL":
                alerts = digest.alerts[:index] + digest.alerts[index + 1 :]
                return digest.model_copy(update={"alerts": alerts})
        return None
    if step == "commitments" and digest.commitments:
        return digest.model_copy(update={"commitments": digest.commitments[:-1]})
    if step == "alerts_critical" and len(digest.alerts) > MIN_CRITICAL_ALERTS:
        return digest.model_copy(update={"alerts": digest.alerts[:-1]})
    if step == "threats_noncritical":
        for index in range(len(digest.threats) - 1, -1, -1):
            if digest.threats[index].level != Level.CRITICAL:
                rows = digest.threats[:index] + digest.threats[index + 1 :]
                return digest.model_copy(update={"threats": rows})
        return None
    return None


def build_strategic_digest(inputs: DigestInputs, *, byte_budget: int = DIGEST_BYTE_BUDGET) -> StrategicDigest:
    """Deterministic and order-insensitive: the same facts always give the same bytes."""
    safety = build_safety(inputs)
    threats = build_threats(inputs, safety)
    truncated: list[str] = []
    if len(threats) > MAX_THREATS:
        truncated.append("threats")
    alerts = build_alerts(inputs)
    commitments, counts = build_commitments(inputs)
    if counts.open > MAX_COMMITMENTS:
        truncated.append("commitments")
    digest = StrategicDigest(
        tick=int(inputs.tick),
        day=round(float(inputs.day), 2),
        safety=safety,
        domains=build_domains(inputs, safety),
        threats=threats[:MAX_THREATS],
        alerts=alerts,
        commitments=commitments,
        commitment_counts=counts,
        trends=build_trends(inputs),
        execution=build_execution(inputs),
        truncated=truncated,
    )
    return _trim(digest, byte_budget)
