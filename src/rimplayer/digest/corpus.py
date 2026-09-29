"""Offline ledger adapter: rebuild DigestInputs at a tick from a recorded run ledger (read-only SQLite).

Used to freeze the Phase 4 snapshot corpus. Everything is point-in-time at ``tick``: alerts active at the
tick, the latest monitoring evaluation per obligation, commitment status from commitment_events, the nearest
metric sample, and the trailing game day of samples/actions. Nothing here writes to the ledger.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rimplayer.digest.models import (
    EXECUTION_WINDOW_TICKS,
    TREND_WINDOW_TICKS,
    ActionFact,
    AlertFact,
    CommitmentFact,
    DialogFact,
    DigestInputs,
    DigestScalars,
    MetricSample,
    MonitoringFact,
)

SAMPLE_TOLERANCE_TICKS = 2_500
DIALOG_WINDOW_TICKS = 2_500
SAFETY_EVENT_KINDS: tuple[str, ...] = (
    "FIRE_ACTIVE",
    "STARVATION",
    "MEDICAL_EMERGENCY",
    "COLONIST_DOWNED",
    "BLOCKING_DIALOG",
    "LETHAL_COLD",
    "LETHAL_HEAT",
    "RAID",
    "MANHUNTER",
    "HOSTILE_PRESENT",
)


def open_ledger(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in conn.execute("select name from sqlite_master where type='table'")}


@dataclass(frozen=True)
class RecordedPacket:
    run_id: str
    cycle_id: str
    tick: int
    day: float
    user_text: str
    system_bytes: int
    user_bytes: int
    request_bytes: int
    input_tokens: int | None
    truncated: bool


def recorded_packets(conn: sqlite3.Connection) -> list[RecordedPacket]:
    if "council_cycles" not in _tables(conn):
        return []
    rows: list[RecordedPacket] = []
    sql = "select run_id, cycle_id, game_tick, game_day, call_record_json, usage_json from council_cycles"
    for row in conn.execute(sql + " order by game_tick, cycle_id"):
        try:
            record = json.loads(row["call_record_json"] or "{}")
        except json.JSONDecodeError:
            continue
        request = record.get("sanitized_request")
        if not isinstance(request, dict) or not isinstance(request.get("text"), str):
            continue
        try:
            body = json.loads(request["text"])
        except json.JSONDecodeError:
            continue
        messages = body.get("messages") if isinstance(body, dict) else None
        if not isinstance(messages, list) or not messages:
            continue
        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        user = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
        usage = json.loads(row["usage_json"] or "{}") if row["usage_json"] else {}
        tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
        rows.append(
            RecordedPacket(
                run_id=str(row["run_id"]),
                cycle_id=str(row["cycle_id"]),
                tick=int(row["game_tick"] or 0),
                day=float(row["game_day"] or 0.0),
                user_text=str(user),
                system_bytes=len(str(system).encode("utf-8")),
                user_bytes=len(str(user).encode("utf-8")),
                request_bytes=len(request["text"].encode("utf-8")),
                input_tokens=int(tokens) if isinstance(tokens, int | float) else None,
                truncated=bool(request.get("truncated")),
            )
        )
    return rows


def safety_event_ticks(conn: sqlite3.Connection, *, per_kind: int = 1) -> list[tuple[int, str, str | None]]:
    """(tick, tag, run_id) at the first live occurrence of each safety-critical condition in the ledger."""
    tables = _tables(conn)
    events: list[tuple[int, str, str | None]] = []
    if "alerts" in tables:
        for kind in SAFETY_EVENT_KINDS:
            sql = (
                "select first_seen_tick, run_id from alerts where normalized_kind=? "
                "and (cleared_tick is null or cleared_tick > first_seen_tick) order by first_seen_tick limit ?"
            )
            for row in conn.execute(sql, (kind, per_kind)):
                events.append((int(row[0]), f"alert:{kind}", str(row[1])))
    if "dashboard_metric_samples" in tables:
        for column, tag in (("hostile_count", "hostiles_peak"), ("population_downed", "downed_peak")):
            sql = (
                f"select game_tick, run_id from dashboard_metric_samples where {column} > 0 "
                f"order by {column} desc, game_tick limit 1"
            )
            for row in conn.execute(sql):
                events.append((int(row[0]), tag, str(row[1])))
    if "blocking_dialog_events" in tables:
        for row in conn.execute("select game_tick, run_id from blocking_dialog_events order by game_tick limit 1"):
            events.append((int(row[0]), "dialog_event", str(row[1])))
    return sorted(set(events))


def _nearest_sample(conn: sqlite3.Connection, tick: int, run_id: str | None) -> sqlite3.Row | None:
    where = "run_id=? and " if run_id else ""
    args: tuple[Any, ...] = (run_id,) if run_id else ()
    before = conn.execute(
        f"select * from dashboard_metric_samples where {where}game_tick<=? order by game_tick desc limit 1",
        (*args, tick),
    ).fetchone()
    if before is not None and tick - int(before["game_tick"]) <= SAMPLE_TOLERANCE_TICKS:
        return before  # type: ignore[no-any-return]
    after = conn.execute(
        f"select * from dashboard_metric_samples where {where}game_tick>? order by game_tick limit 1",
        (*args, tick),
    ).fetchone()
    if after is not None and int(after["game_tick"]) - tick <= SAMPLE_TOLERANCE_TICKS:
        return after  # type: ignore[no-any-return]
    return None


def _opt_int(value: object) -> int | None:
    return None if value is None else int(value)  # type: ignore[call-overload]


def _opt_float(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


def _scalars(row: sqlite3.Row | None) -> DigestScalars:
    if row is None:
        return DigestScalars()
    generation = _opt_float(row["power_generation"])
    reliable = generation is not None and generation > 0
    under_attack = row["under_attack"]
    return DigestScalars(
        population=_opt_int(row["population"]),
        food_days=None if row["food_days"] is None else round(float(row["food_days"]), 2),
        medicine=_opt_float(row["medicine"]),
        meals=_opt_int(row["meal_count"]),
        raw_food=_opt_int(row["raw_food_count"]),
        power_margin=_opt_float(row["power_margin"]) if reliable else None,
        power_reliable=reliable,
        critical_unpowered=_opt_int(row["critical_unpowered"]),
        hostile_count=_opt_int(row["hostile_count"]),
        under_attack=None if under_attack is None else bool(under_attack),
        downed=_opt_int(row["population_downed"]),
        outdoor_temp=_opt_float(row["outside_temperature"]),
        research_project=row["research_project"],
        wealth=_opt_float(row["wealth"]),
    )


def _history(conn: sqlite3.Connection, tick: int, run_id: str | None) -> list[MetricSample]:
    where = "run_id=? and " if run_id else ""
    args: tuple[Any, ...] = (run_id,) if run_id else ()
    sql = (
        "select game_tick, food_days, population, medicine, meal_count, hostile_count, population_downed, wealth "
        f"from dashboard_metric_samples where {where}game_tick between ? and ? order by game_tick"
    )
    return [
        MetricSample(
            tick=int(r["game_tick"]),
            food_days=_opt_float(r["food_days"]),
            population=_opt_int(r["population"]),
            medicine=_opt_float(r["medicine"]),
            meals=_opt_int(r["meal_count"]),
            hostile_count=_opt_int(r["hostile_count"]),
            downed=_opt_int(r["population_downed"]),
            wealth=_opt_float(r["wealth"]),
        )
        for r in conn.execute(sql, (*args, tick - TREND_WINDOW_TICKS, tick))
    ]


def _alerts(conn: sqlite3.Connection, tick: int, run_id: str | None) -> list[AlertFact]:
    where = "run_id=? and " if run_id else ""
    args: tuple[Any, ...] = (run_id,) if run_id else ()
    sql = (
        "select normalized_kind, severity, label from alerts where "
        f"{where}first_seen_tick<=? and (cleared_tick is null or cleared_tick>?)"
    )
    return [
        AlertFact(kind=str(r[0] or "UNKNOWN_RIMWORLD_ALERT"), severity=int(r[1] or 0), label=str(r[2] or ""))
        for r in conn.execute(sql, (*args, tick, tick))
    ]


def _monitoring(conn: sqlite3.Connection, tick: int, run_id: str | None) -> list[MonitoringFact]:
    where = "run_id=? and " if run_id else ""
    args: tuple[Any, ...] = (run_id,) if run_id else ()
    sql = (
        "select m.obligation_id, m.domain, m.status, m.severity, m.signal from monitoring_evaluations m join ("
        f"select obligation_id, max(id) as mid from monitoring_evaluations where {where}tick<=? and tick>=? "
        "group by obligation_id) latest on m.id = latest.mid"
    )
    return [
        MonitoringFact(
            obligation_id=str(r[0]),
            domain=str(r[1] or ""),
            status=str(r[2] or "FRESH"),
            severity=None if r[3] is None else str(r[3]),
            signal=None if r[4] is None else str(r[4]),
        )
        for r in conn.execute(sql, (*args, tick, tick - TREND_WINDOW_TICKS))
    ]


def _commitments(conn: sqlite3.Connection, tick: int, run_id: str | None) -> list[CommitmentFact]:
    tables = _tables(conn)
    if "commitments" not in tables:
        return []
    where = "where run_id=?" if run_id else ""
    args: tuple[Any, ...] = (run_id,) if run_id else ()
    rows = conn.execute(
        "select commitment_id, objective_id, domain, status, created_tick, due_tick, closed_tick "
        f"from commitments {where}",
        args,
    ).fetchall()
    status_at: dict[str, tuple[int, str]] = {}
    if "commitment_events" in tables:
        for ev in conn.execute(
            "select commitment_id, tick, to_status, id from commitment_events where to_status is not null and tick<=? "
            "order by tick, id",
            (tick,),
        ):
            status_at[str(ev[0])] = (int(ev[1]), str(ev[2]))
    facts: list[CommitmentFact] = []
    for r in rows:
        cid = str(r["commitment_id"])
        created = r["created_tick"]
        if created is not None and int(created) > tick:
            continue
        if cid in status_at:
            status = status_at[cid][1]
        elif r["closed_tick"] is not None and int(r["closed_tick"]) <= tick:
            status = str(r["status"])
        else:
            status = "ACTIVE"
        closed = r["closed_tick"]
        facts.append(
            CommitmentFact(
                objective_id=str(r["objective_id"]),
                domain=str(r["domain"] or ""),
                status=status,
                due_tick=_opt_int(r["due_tick"]),
                closed_tick=_opt_int(closed) if closed is not None and int(closed) <= tick else None,
            )
        )
    return facts


def _actions(conn: sqlite3.Connection, tick: int) -> list[ActionFact]:
    sql = "select game_tick, source, kind, result, outcome_class from actions where game_tick between ? and ?"
    return [
        ActionFact(
            tick=int(r[0] or 0),
            source=str(r[1] or ""),
            kind=str(r[2] or ""),
            result=str(r[3] or ""),
            outcome_class=None if r[4] is None else str(r[4]),
        )
        for r in conn.execute(sql, (tick - EXECUTION_WINDOW_TICKS, tick))
    ]


def _dialogs(conn: sqlite3.Connection, tick: int) -> list[DialogFact]:
    sql = "select game_tick, category, status from blocking_dialog_events where game_tick between ? and ?"
    return [
        DialogFact(tick=int(r[0] or 0), kind=str(r[1] or ""), status=str(r[2] or ""))
        for r in conn.execute(sql, (tick - DIALOG_WINDOW_TICKS, tick))
    ]


def inputs_from_ledger(conn: sqlite3.Connection, tick: int, *, run_id: str | None = None) -> DigestInputs:
    tables = _tables(conn)
    missing: list[str] = []
    sample = _nearest_sample(conn, tick, run_id) if "dashboard_metric_samples" in tables else None
    if sample is None:
        missing.append("metric_sample")
    for name in ("alerts", "monitoring_evaluations", "commitments", "actions", "blocking_dialog_events"):
        if name not in tables:
            missing.append(name)
    return DigestInputs(
        tick=max(int(tick), 0),
        day=round(int(tick) / 60000, 2),
        scalars=_scalars(sample),
        alerts=_alerts(conn, tick, run_id) if "alerts" in tables else [],
        monitoring=_monitoring(conn, tick, run_id) if "monitoring_evaluations" in tables else [],
        commitments=_commitments(conn, tick, run_id),
        history=_history(conn, tick, run_id) if "dashboard_metric_samples" in tables else [],
        actions=_actions(conn, tick) if "actions" in tables else [],
        dialogs=_dialogs(conn, tick) if "blocking_dialog_events" in tables else [],
        missing_sources=missing,
    )
