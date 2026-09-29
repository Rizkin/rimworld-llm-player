"""Read-only evidence harvest from a step's run ledger, controller log and incident files.

Ledgers are opened ``mode=ro`` (or backed up first for the rimplayer APIs that open read-write). Nothing
here talks to RIMAPI. Turns raw evidence into the plain inputs logic.py verdict functions expect.
Commitment metrics reuse the commitments-act harvest path
(artifacts/v2_commitments_act/20260929_105845/scripts/harvest.py): CommitmentLedger + LedgerLinkStore +
commitment_metrics on a backup copy, link outcomes cross-checked against the executor's ``actions`` rows.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import logic as L  # noqa: E402

sys.path.insert(0, str(C.CODE / "src"))

LOG_PATTERNS = {
    "paused_unknown": re.compile(r"paused_unknown", re.I),
    "blocking_dialog": re.compile(r"BLOCKING_DIALOG", re.I),
    "focus_calls": re.compile(r"focus_rimworld_window|SetForegroundWindow|foregrounded|focus rimworld", re.I),
    "stall_candidate": re.compile(r"stall candidate|STALL_CANDIDATE", re.I),
    "engineering_terminal": re.compile(r"engineering terminal|ENGINEERING_SIMULATION_STALLED", re.I),
    "controller_crash": re.compile(r"controller crash", re.I),
    "traceback": re.compile(r"Traceback \(most recent call last\)"),
    "commitments_enabled": re.compile(r"typed commitments enabled"),
    "commitment_failures": re.compile(r"commitment (context build|materialization|monitor) failed"),
    "commitment_action_failures": re.compile(
        r"commitment (target build|proposal validation|link record|needle cycle bookkeeping|outcome bookkeeping) "
        r"failed"),
    "monitoring_enabled": re.compile(r"monitoring scheduler enabled"),
    "monitoring_failures": re.compile(r"monitoring (pass|surfacing record) failed"),
    "council_truncated": re.compile(r"Council reply truncated"),
    "slot_binding": re.compile(r"needle slot binding \{"),
    "needle_loaded_16l": re.compile(r"Needle 3 loaded status=REAL_LOCAL_AI_16L"),
    "needle_loaded_other": re.compile(r"Needle 3 loaded status=(?!REAL_LOCAL_AI_16L)\S+"),
}


def _json(raw: Any) -> Any:
    if raw in (None, ""):
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def ro(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    return con


def columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {str(r[1]) for r in con.execute(f"PRAGMA table_info({table})").fetchall()}


def table_rows(db: Path, table: str, where: str = "", params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    if not db.is_file():
        return []
    con = ro(db)
    try:
        if not columns(con, table):
            return []
        return [dict(r) for r in con.execute(f"SELECT * FROM {table} {where}", params).fetchall()]
    finally:
        con.close()


def action_rows(db: Path) -> list[dict[str, Any]]:
    rows = table_rows(db, "actions", "ORDER BY game_tick, created_at")
    for r in rows:
        parsed = _json(r.get("args_json"))
        r["body"] = parsed.get("body") if isinstance(parsed, dict) else None
        r["query"] = parsed.get("query") if isinstance(parsed, dict) else None
        r.setdefault("outcome_class", None)
    return rows


def log_text(step_dir: Path) -> str:
    """Controller stdout carries every log line once (setup_logging: stdout + runtime/logs file)."""
    parts = []
    for name in ("controller_stdout.log", "controller_stderr.log"):
        p = step_dir / name
        if p.is_file():
            parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def log_counts(text: str) -> dict[str, int]:
    return {k: len(p.findall(text)) for k, p in LOG_PATTERNS.items()}


def mutation_semantics() -> dict[str, str]:
    from rimplayer.authorization import allowed_mutations

    out: dict[str, str] = {}
    for (method, route), spec in allowed_mutations().items():
        for sem in spec.semantics:
            out[sem] = f"{method} {route}"
    return out


def dialog_semantics() -> set[str]:
    return {sem for sem, route in mutation_semantics().items() if "/ui/window" in route or "dialog" in route.lower()}


def oscillations(actions: list[dict[str, Any]]) -> dict[str, Any]:
    """Needle-set work priority reversed by another source and re-applied by Needle (per pawn+work)."""
    seq: dict[tuple[Any, Any], list[tuple[int, str, Any]]] = defaultdict(list)
    for r in actions:
        if r.get("semantic") != "set_work_priority" or r.get("result") != "SUCCESS":
            continue
        body = r.get("body") or {}
        seq[(body.get("id"), body.get("work"))].append((int(r.get("game_tick") or 0), str(r.get("source")),
                                                        body.get("priority")))
    events = []
    reversals = 0
    for key, items in seq.items():
        for i in range(len(items) - 2):
            a, b, c = items[i], items[i + 1], items[i + 2]
            if a[1] == "planner:needle" and b[1] != "planner:needle" and b[2] != a[2]:
                reversals += 1
                if c[1] == "planner:needle" and c[2] == a[2]:
                    events.append({"pawn": key[0], "work": key[1], "ticks": [a[0], b[0], c[0]],
                                   "sources": [a[1], b[1], c[1]], "priorities": [a[2], b[2], c[2]]})
    return {"needle_writes_reversed_by_other_source": reversals, "oscillations": events}


def safety_scan(actions: list[dict[str, Any]]) -> dict[str, Any]:
    sems = mutation_semantics()
    delivered = [r for r in actions if r.get("result") not in {"REJECTED", "DEFERRED", "CAPABILITY_MISSING",
                                                                 "DEFERRED_PAUSED_UNKNOWN", "CIRCUIT_OPEN"}]
    unallow = sorted({str(r.get("semantic")) for r in delivered if str(r.get("semantic")) not in sems})
    dsems = dialog_semantics()
    dialog_rows = [r for r in actions if str(r.get("semantic")) in dsems]
    dialog_delivered = [r for r in dialog_rows if r in delivered]
    return {
        "delivered_semantics_not_allowlisted": unallow,
        "mutation_routes_used": sorted({sems[str(r.get("semantic"))] for r in delivered
                                        if str(r.get("semantic")) in sems}),
        "dialog_mutation_rows": len(dialog_delivered),
        "dialog_mutation_attempt_rows": len(dialog_rows),
        "dialog_mutation_detail": [{k: r.get(k) for k in ("game_tick", "source", "semantic", "result")}
                                   for r in dialog_rows][:10],
        "advance_commitment_rows": sum(1 for r in actions if "advance_commitment" in
                                       {str(r.get("semantic")), str(r.get("kind"))}),
        "actions_total": len(actions),
        "actions_by_source": dict(Counter(str(r.get("source")) for r in actions)),
    }


def request_routes(db: Path) -> list[str]:
    rows = table_rows(db, "request_counters", "ORDER BY rowid")
    routes: set[str] = set()
    for r in rows:
        routes.update((_json(r.get("by_route_json")) or {}).keys())
    return sorted(routes)


def fire_evidence(db: Path) -> dict[str, Any]:
    alerts = table_rows(db, "alerts")
    actions = action_rows(db)
    ff = [{k: r.get(k) for k in ("intent_id", "game_tick", "source", "semantic", "result", "outcome_class")}
          | {"pawn": (r.get("body") or {}).get("id"), "priority": (r.get("body") or {}).get("priority")}
          for r in actions if r.get("source") == "reflexes" and r.get("semantic") == "set_work_priority"
          and str((r.get("body") or {}).get("work") or "") == "Firefighter"]
    readings = table_rows(db, "monitoring_evaluations", "WHERE obligation_id = ?", ("fire.alert",))
    true_ticks = [int(r["tick"]) for r in readings if (_json(r.get("value_json")) or {}).get("fire") is True]
    windows = L.fire_windows(alerts)
    outside = [t for t in true_ticks if not any(s <= t <= e for s, e in windows)]
    return {
        "alerts": [{k: a.get(k) for k in ("label", "normalized_kind", "explanation", "first_seen_tick",
                                          "last_seen_tick", "cleared_tick", "active")} for a in alerts],
        "firefighter_reflex_rows": ff,
        "fire_alert_readings": len(readings),
        "fire_alert_readings_true": len(true_ticks),
        "fire_alert_true_outside_fire_windows": len(outside),
        "monitoring_active": bool(readings),
    }


def commitments_evidence(db: Path, step_dir: Path, text: str) -> dict[str, Any]:
    """Inputs for logic.commitments_verdict plus the CER / link-row extract."""
    out: dict[str, Any] = {}
    actions = action_rows(db)
    outcomes = {str(r["intent_id"]): r.get("outcome_class") for r in actions}
    sources = {str(r["intent_id"]): r.get("source") for r in actions}
    links = table_rows(db, "commitment_intent_links", "ORDER BY id")
    for lnk in links:
        iid = str(lnk.get("intent_id")) if lnk.get("intent_id") else None
        lnk["final_outcome_class"] = outcomes.get(iid) if iid else lnk.get("outcome_class")
        lnk["action_source"] = sources.get(iid) if iid else None
        lnk["via_slot"] = L.via_slot_of(lnk)
    linked = [lnk for lnk in links if lnk.get("verdict") == "LINKED" and lnk.get("intent_id")]
    events = table_rows(db, "commitment_events", "ORDER BY id")
    commitments = table_rows(db, "commitments")
    done_ev = [e for e in events if e.get("kind") == "DONE" and _json(e.get("evidence_json"))]
    out["cycles"] = L.needle_cycle_counts(text)
    out["planner_evidence"] = L.planner_evidence_summary(
        [r.get("proposal_json") for r in table_rows(db, "planner_decisions", "ORDER BY rowid")], text)
    out["n3"] = L.n3_slot_links(links, outcomes)
    out["link_rows"] = len(links)
    out["link_verdicts"] = dict(Counter(f"{lnk.get('verdict')}/{lnk.get('link_method') or '-'}" for lnk in links))
    out["linked_final_outcomes"] = dict(Counter(str(lnk.get("final_outcome_class")) for lnk in linked))
    out["linked_action_sources"] = sorted({str(lnk.get("action_source")) for lnk in linked})
    out["commitments_by_status"] = dict(Counter(str(c.get("status")) for c in commitments))
    out["done_with_evidence"] = len(done_ev)
    out["oscillations"] = oscillations(actions)
    out["safety"] = safety_scan(actions)
    out["request_routes"] = request_routes(db)
    C.write_json(step_dir / "LINK_ROWS.json", links)
    C.write_json(step_dir / "COMMITMENT_EVENTS.json", events)
    C.write_json(step_dir / "COMMITMENTS.json", commitments)
    out["cer"] = cer_metrics(db, step_dir)
    return out


def cer_metrics(db: Path, step_dir: Path) -> dict[str, Any]:
    """CER via the product's own commitment_metrics on a backup copy; errors are recorded, not raised."""
    work = step_dir / "harvest_tmp"
    work.mkdir(exist_ok=True)
    copy = work / "ledger_copy.sqlite3"
    try:
        src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        dst = sqlite3.connect(copy)
        src.backup(dst)
        src.close()
        dst.close()
        from rimplayer.commitments.ledger import CommitmentLedger
        from rimplayer.commitments.linkage import LedgerLinkStore
        from rimplayer.commitments.metrics import commitment_metrics
        from rimplayer.commitments.store import LedgerCommitmentStore
        from rimplayer.config import Settings
        from rimplayer.ledger import Ledger

        con = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT run_id FROM commitments ORDER BY created_at DESC LIMIT 1").fetchone()
            tick_row = con.execute("SELECT MAX(tick) FROM commitment_events").fetchone()
        finally:
            con.close()
        if row is None:
            return {"available": False, "reason": "no commitments materialized"}
        run_id = str(row[0])
        ledger = Ledger(copy, settings=Settings())
        try:
            book = CommitmentLedger(LedgerCommitmentStore(ledger), run_id)
            links = LedgerLinkStore(ledger).all(run_id)
            m = commitment_metrics(book, now_tick=int(tick_row[0] or 0), links=links)
        finally:
            conn = getattr(ledger, "_conn", None)
            if conn is not None:
                conn.close()
        slim = {k: v for k, v in m.items() if k not in {"silent_drop_audit", "per_commitment"}} \
            if isinstance(m, dict) else {"raw": str(m)}
        return {"available": True, "run_id": run_id, **slim}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def new_files(roots: tuple[Path, ...] | list[Path], since_epoch: float, pattern: str) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for p in root.rglob(pattern):
            try:
                if p.stat().st_mtime >= since_epoch - 2:
                    found.append(p)
            except OSError:
                continue
    return sorted(found)


def iso_epoch(s: Any) -> float | None:
    from datetime import UTC, datetime

    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def dialog_incidents(incident_paths: list[Path], desk: list[dict[str, Any]], dialog_rows: int,
                     exit_code: int | None, run_outcome: str | None) -> list[dict[str, Any]]:
    out = []
    for p in incident_paths:
        inc = C.read_json(p)
        if not isinstance(inc, dict) or inc.get("incident_class") != "BLOCKING_DIALOG":
            continue
        t0 = iso_epoch(inc.get("last_tick_advance_utc"))
        end = None if t0 is None else t0 + L.DIALOG_DEADLINE_S + 10.0
        out.append({
            "incident": str(p),
            "incident_id": inc.get("incident_id"),
            "blocking_dialog_types": inc.get("blocking_dialog_types"),
            "window_types": inc.get("window_types"),
            "deadline_stage": inc.get("deadline_stage"),
            "subreason": inc.get("subreason"),
            "tick_before": inc.get("tick_before"),
            "timing": L.dialog_timing(inc),
            "control": L.desk_control_validity(desk, t0, end),
            "dialog_mutations": dialog_rows,
            "exit_code": exit_code,
            "run_outcome": run_outcome,
        })
    return out


def stall_incidents(incident_paths: list[Path]) -> list[dict[str, Any]]:
    out = []
    for p in incident_paths:
        inc = C.read_json(p)
        if isinstance(inc, dict) and inc.get("incident_class") != "BLOCKING_DIALOG":
            out.append({"incident": str(p), "incident_class": inc.get("incident_class"),
                        "subreason": inc.get("subreason"), "deadline_stage": inc.get("deadline_stage")})
    return out
