"""Phase 17 DLC observation/planning compatibility (PENDING-12).

Royalty / Ideology / Biotech / Anomaly — offline fixtures first; optional
LIVE_OBSERVED from an attached isolated colony. No cheats, no rare-event E2E.
Artifacts under 17_dlc/.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from rimplayer.alerts.models import AlertKind
from rimplayer.alerts.normalizer import AlertNormalizer, classify_label
from rimplayer.alerts.tracker import AlertTracker
from rimplayer.config import Settings
from rimplayer.dashboard.app import create_app
from rimplayer.grand_strategy.baseline import baseline_grand_doctrine
from rimplayer.grand_strategy.dossier import build_dossier
from rimplayer.grand_strategy.wire import plan_to_wire, wire_to_grand_plan
from rimplayer.launcher import USER_LUDEON_CONFIG, is_bot_disposable_session, rimworld_pids
from rimplayer.planner.capability_router import route_semantic_proposal
from rimplayer.planner.semantic_registry import get_tool
from rimplayer.planner.state import PlannerDecision, PlannerObservation, SemanticProposal
from rimplayer.planner.tool_retrieval import retrieve_semantic_tools
from rimplayer.planner.validators import validate_decision
from rimplayer.qualification.levels import EvidenceLevel
from rimplayer.qualification.run import MatrixRow, QualificationRun
from rimplayer.state import ColonyState, DerivedMetrics
from rimplayer.strategy.commander import conservative_continuity, validate_epoch_plan
from rimplayer.strategy.models import Doctrine, PersonalityPreset, StrategyProfile
from rimplayer.strategy.needle_context import (
    NeedleContextBuilder,
    NeedleContextRequest,
    OperationalDomain,
)
from rimplayer.strategy.profiles import all_presets, preset_profile

PHASE_DIR = "17_dlc"

DLC_NAMES = ("royalty", "ideology", "biotech", "anomaly")

_DLC_TOOLS: dict[str, tuple[str, ...]] = {
    "royalty": (
        "advance_royalty_goal",
        "prepare_royal_requirements",
        "prioritize_psycast_development",
    ),
    "ideology": (
        "prepare_ritual",
        "resolve_ideology_pressure",
        "improve_ideology_facilities",
    ),
    "biotech": (
        "advance_mechanitor_goal",
        "improve_mech_capacity",
        "advance_gene_goal",
        "prepare_biotech_infrastructure",
    ),
    "anomaly": (
        "increase_containment",
        "reduce_anomaly_risk",
        "advance_anomaly_research",
        "prepare_anomaly_response",
    ),
}

_DLC_DOMAIN: dict[str, OperationalDomain] = {
    "royalty": OperationalDomain.ROYALTY,
    "ideology": OperationalDomain.IDEOLOGY,
    "biotech": OperationalDomain.BIOTECH,
    "anomaly": OperationalDomain.ANOMALY,
}

_DLC_PLAN_FLAG: dict[str, str] = {
    "royalty": "plan_royalty",
    "ideology": "plan_ideology",
    "biotech": "plan_biotech",
    "anomaly": "plan_anomaly",
}

_DLC_PAWN: dict[str, dict[str, Any]] = {
    "royalty": {
        "id": 101,
        "name": "RoyalPawn",
        "title": "Freeholder",
        "royalty": "Freeholder",
        "skills": [],
        "traits": [],
    },
    "ideology": {
        "id": 102,
        "name": "IdeoPawn",
        "ideology_role": "MoralGuide",
        "ideo_role": "MoralGuide",
        "skills": [],
        "traits": [],
    },
    "biotech": {
        "id": 103,
        "name": "GenePawn",
        "xenotype": "Baseliner",
        "mechanitor": "none",
        "skills": [],
        "traits": [],
    },
    "anomaly": {
        "id": 104,
        "name": "AnomalyPawn",
        "skills": [],
        "traits": [],
    },
}

_UNKNOWN_ALERTS: dict[str, tuple[str, ...]] = {
    "royalty": ("Need throne room for Freeholder", "Royal title apparel missing"),
    "ideology": ("Ideoligion conversion target unsettled", "Ritual spot unavailable"),
    "biotech": ("Gene processor offline", "Mechanitor bandwidth strained"),
    "anomaly": ("Strange gray flesh growth", "Unknown containment spike"),
}

_BRIEF: dict[str, str] = {
    "royalty": "Commander policy. Objectives: Advance royalty title requirements.",
    "ideology": "Commander policy. Objectives: Prepare ideology ritual.",
    "biotech": "Commander policy. Objectives: Advance biotech mechanitor and gene goals.",
    "anomaly": "Commander policy. Objectives: Reduce anomaly risk and prepare response.",
}


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _profile(*, dlc: str) -> StrategyProfile:
    base = preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2)
    updates = {flag: False for flag in _DLC_PLAN_FLAG.values()}
    updates[_DLC_PLAN_FLAG[dlc]] = True
    return base.model_copy(update=updates)


def _colony_for(dlc: str) -> ColonyState:
    pawns = [_DLC_PAWN[dlc]]
    derived = DerivedMetrics(living_colonists=1, combat_capable_colonists=1)
    if dlc == "anomaly":
        derived = derived.model_copy(update={"insectoid_count": 2, "hostile_count": 0})
    return ColonyState(
        game_tick=60_000,
        day=1,
        map_id=0,
        pawns=pawns,
        resources={"silver": 100, "wealth": 2500},
        research={"current": "Gunsmithing"},
        derived=derived,
        alerts=[{"label": _UNKNOWN_ALERTS[dlc][0]}],
    )


def _obs(dlc: str) -> PlannerObservation:
    return PlannerObservation(
        planner_request_id=f"dlc-{dlc}",
        observation_game_tick=60_000,
        day=1,
        population=1,
        food_days=5.0,
        combat_capable=1,
        commander_brief=_BRIEF[dlc],
        hard_constraints=["No god-mode. No cheat mutations."],
    )


def _check_observation(dlc: str) -> dict[str, Any]:
    raw = {
        "game_tick": 60_000,
        "day": 1,
        "map_id": 0,
        "pawns": [_DLC_PAWN[dlc]],
        "resources": {"silver": 50},
        "alerts": [{"label": label} for label in _UNKNOWN_ALERTS[dlc]],
        "extra_dlc_blob": {"kind": dlc, "note": "unknown nested payload must not crash"},
    }
    if dlc == "anomaly":
        raw["derived"] = {"insectoid_count": 2, "living_colonists": 1}
    state = ColonyState.model_validate(raw)
    ok = True
    detail: dict[str, Any] = {"pawn_keys": sorted(_DLC_PAWN[dlc].keys())}
    if dlc == "royalty":
        ok = bool(state.pawns and state.pawns[0].get("title") == "Freeholder")
    elif dlc == "ideology":
        ok = bool(state.pawns and state.pawns[0].get("ideology_role") == "MoralGuide")
    elif dlc == "biotech":
        ok = bool(state.pawns and state.pawns[0].get("xenotype") == "Baseliner")
    elif dlc == "anomaly":
        ok = state.derived.insectoid_count == 2 or bool(state.alerts)
    detail["ok_parse"] = ok
    return {"ok": ok, "detail": detail}


def _check_grand_dossier(dlc: str) -> dict[str, Any]:
    profile = _profile(dlc=dlc)
    state = _colony_for(dlc)
    dossier = build_dossier(
        run_id="run-dlc",
        timeline_id="timeline-dlc",
        state=state,
        profile=profile,
    )
    section = getattr(dossier, dlc, None)
    pawn = dossier.pawns[0] if dossier.pawns else None
    field_ok = section is not None and section.enabled
    if dlc == "royalty" and pawn is not None:
        field_ok = field_ok and pawn.royalty == "Freeholder"
    elif dlc == "ideology" and pawn is not None:
        field_ok = field_ok and pawn.ideology_role == "MoralGuide"
    elif dlc == "biotech" and pawn is not None:
        field_ok = field_ok and pawn.xenotype == "Baseliner"
    elif dlc == "anomaly" and section is not None:
        field_ok = field_ok and ("insect" in section.summary.lower() or section.enabled)

    plan = baseline_grand_doctrine(
        profile=profile,
        start_tick=0,
        colony_day=1.0,
        population=1,
        food_days=5.0,
        grand_days=10,
        epoch_days=2,
        grand_strategy_id=f"grand-dlc-{dlc}",
    )
    doctrine_attr = f"{dlc}_doctrine"
    doctrine = getattr(plan, doctrine_attr, None)
    baseline_ok = doctrine is not None

    # Round-trip baseline → wire → plan with an explicit DLC doctrine string.
    annotated = plan.model_copy(
        update={
            doctrine_attr: Doctrine(
                title=dlc.title(),
                bullets=[f"{dlc} doctrine: observe only; do not invent a DLC path."],
            )
        }
    )
    wire = plan_to_wire(annotated)
    converted = wire_to_grand_plan(
        wire,
        start_tick=0,
        grand_days=10,
        epoch_days=2,
        grand_strategy_id=f"wire-dlc-{dlc}",
    )
    wire_ok = getattr(converted, doctrine_attr, None) is not None

    ok = bool(field_ok and baseline_ok and wire_ok)
    return {
        "ok": ok,
        "detail": {
            "section_enabled": None if section is None else section.enabled,
            "section_summary": None if section is None else section.summary,
            "baseline_doctrine": None if doctrine is None else doctrine.title,
            "wire_ok": wire_ok,
        },
    }


def _check_commander(dlc: str) -> dict[str, Any]:
    plan = conservative_continuity(
        start_day=0.0,
        epoch_length_days=2.0,
        epoch_id=f"epoch-dlc-{dlc}",
    ).model_copy(
        update={
            "dlc_doctrine": Doctrine(
                title=dlc.title(),
                bullets=[f"Observe {dlc} compatibility. Do not invent a DLC path."],
            ),
            "needle_operating_brief": _BRIEF[dlc],
            "short_rationale": f"DLC {dlc} doctrine acceptance fixture.",
            "fallback": None,
        }
    )
    problems = validate_epoch_plan(plan)
    ok = problems == [] and plan.dlc_doctrine.title == dlc.title()
    return {"ok": ok, "detail": {"problems": problems, "dlc_doctrine": plan.dlc_doctrine.title}}


def _check_needle_domain(dlc: str) -> dict[str, Any]:
    obs = _obs(dlc)
    domain = _DLC_DOMAIN[dlc]
    built = NeedleContextBuilder().build(
        NeedleContextRequest(
            observation=obs,
            hard_constraints=list(obs.hard_constraints),
            strategic_goal=f"Observe {dlc} without inventing a path",
            domain_override=domain,
            dlc_permissions={dlc.title(): True},
            candidate_tools=["hold_current_plan", "request_strategic_review"],
        )
    )
    retrieval = retrieve_semantic_tools(obs, domain=domain, colony=_colony_for(dlc))
    ok = (
        built.domain == domain
        and built.context_chars == len(built.text)
        and not (built.oversize and built.call_needle)
        and "hold_current_plan" in retrieval.names
        and all(tool not in retrieval.names for tool in _DLC_TOOLS[dlc])
    )
    return {
        "ok": ok,
        "detail": {
            "domain": built.domain.value,
            "context_chars": built.context_chars,
            "retrieval_names": retrieval.names,
            "stripped_unrouted_ok": all(tool not in retrieval.names for tool in _DLC_TOOLS[dlc]),
        },
    }


def _check_semantic_tools(dlc: str) -> dict[str, Any]:
    colony = _colony_for(dlc)
    rows: list[dict[str, Any]] = []
    ok = True
    for name in _DLC_TOOLS[dlc]:
        spec = get_tool(name)
        if spec is None or spec.routed:
            ok = False
            rows.append({"tool": name, "ok": False, "reason": "missing_or_routed"})
            continue
        proposal = SemanticProposal(tool=name)
        intents = route_semantic_proposal(proposal, colony, "needle")
        issues = validate_decision(
            PlannerDecision(proposals=[proposal], source="needle"),
            colony,
            candidate_tools=None,
        )
        # Legal registry name, unrouted stub → no intents; validator may flag out_of_candidates only when limited.
        tool_ok = intents == [] and not any(i.startswith("illegal_tool:") for i in issues)
        ok = ok and tool_ok
        rows.append({"tool": name, "ok": tool_ok, "intents": len(intents), "issues": issues})
    return {"ok": ok, "detail": {"tools": rows}}


def _check_dashboard(dlc: str) -> dict[str, Any]:
    flag = _DLC_PLAN_FLAG[dlc]
    presets = all_presets()
    flag_present = all(hasattr(p, flag) for p in presets)
    dumped = [p.model_dump(mode="json") for p in presets]
    flag_in_json = all(flag in row for row in dumped)

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "dlc_dash.sqlite3"
        app = create_app(db_path, config_dir=None)
        client = TestClient(app)
        response = client.get("/api/dashboard/strategy/profiles")
        body = response.json() if response.status_code == 200 else []
        api_ok = response.status_code == 200 and isinstance(body, list) and bool(body)
        api_flag = api_ok and all(isinstance(row, dict) and flag in row for row in body)
        api_status = response.status_code

    dossier = build_dossier(
        run_id="run-dlc-dash",
        timeline_id="timeline-dlc-dash",
        state=_colony_for(dlc),
        profile=_profile(dlc=dlc),
    )
    payload = dossier.model_dump(mode="json")
    section = payload.get(dlc)
    render_ok = isinstance(section, dict) and section.get("enabled") is True

    ok = bool(flag_present and flag_in_json and api_flag and render_ok)
    return {
        "ok": ok,
        "detail": {
            "flag": flag,
            "presets_have_flag": flag_present,
            "api_status": api_status,
            "api_flag": api_flag,
            "dossier_section": section,
        },
    }


def _check_unknown_alerts(dlc: str) -> dict[str, Any]:
    normalizer = AlertNormalizer()
    tracker = AlertTracker(None)
    kinds: list[str] = []
    for index, label in enumerate(_UNKNOWN_ALERTS[dlc]):
        kind = classify_label(label)
        kinds.append(kind.value)
        row = normalizer.normalize_row({"label": label}, map_id=0, game_tick=1000 + index)
        if row is None:
            return {"ok": False, "detail": {"reason": "normalize_returned_none", "label": label}}
        state = ColonyState(
            game_tick=1000 + index,
            map_id=0,
            pawns=[{"id": 1}],
            alerts=[{"label": label, "priority": "Medium"}],
        )
        tracker.observe(state)
    panel = tracker.panel_projection()
    ok = panel is not None and len(kinds) == len(_UNKNOWN_ALERTS[dlc])
    # Avoid substrings that map to known kinds (e.g. "anomaly" → ANOMALY_THREAT).
    unknown_label = f"Completely novel {dlc.upper()}-pack controller signal XYZ-999"
    if dlc == "anomaly":
        unknown_label = "Completely novel void-flesh controller signal XYZ-999"
    if classify_label(unknown_label) is not AlertKind.UNKNOWN_RIMWORLD_ALERT:
        return {
            "ok": False,
            "detail": {"reason": "novel_label_not_unknown", "label": unknown_label},
        }
    tracker.observe(
        ColonyState(
            game_tick=2000,
            map_id=0,
            pawns=[{"id": 1}],
            alerts=[{"label": unknown_label, "priority": "Medium"}],
        )
    )
    panel2 = tracker.panel_projection()
    ok = ok and panel2.unknown_count >= 1
    return {
        "ok": ok,
        "detail": {
            "classified": kinds,
            "unknown_count": panel2.unknown_count,
            "active": len(panel2.active),
        },
    }


def qualify_dlc_offline(dlc: str) -> dict[str, Any]:
    checks = {
        "observation_parses": _check_observation(dlc),
        "grand_dossier_accepts": _check_grand_dossier(dlc),
        "commander_doctrine_accepts": _check_commander(dlc),
        "needle_domain_builds": _check_needle_domain(dlc),
        "semantic_tools_validate": _check_semantic_tools(dlc),
        "dashboard_renders": _check_dashboard(dlc),
        "unknown_alerts_no_crash": _check_unknown_alerts(dlc),
    }
    ok = all(bool(_as_dict(row).get("ok")) for row in checks.values())
    return {
        "dlc": dlc,
        "ok": ok,
        "level": EvidenceLevel.OFFLINE_PASS.value if ok else EvidenceLevel.FAIL.value,
        "checks": checks,
    }


def _live_probe(settings: Settings) -> dict[str, Any]:
    """Optional LIVE_OBSERVED: read colonists if RIMAPI is already up. No mutations."""
    base = str(settings.rimapi_url).rstrip("/")
    out: dict[str, Any] = {
        "ok": False,
        "reachable": False,
        "pids": list(rimworld_pids()),
        "per_dlc": {name: {"observed": False, "signals": []} for name in DLC_NAMES},
    }
    try:
        with httpx.Client(timeout=5.0) as client:
            health = client.get(f"{base}/api/health")
            out["health_status"] = health.status_code
            if health.status_code >= 400:
                return out
            colonists = client.get(f"{base}/api/v1/colonists")
            out["colonists_status"] = colonists.status_code
            if colonists.status_code >= 400:
                return out
            payload = colonists.json()
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return out

    out["reachable"] = True
    rows: list[dict[str, Any]] = []
    if isinstance(payload, list):
        rows = [r for r in payload if isinstance(r, dict)]
    elif isinstance(payload, dict):
        for key in ("colonists", "pawns", "items", "data"):
            maybe = payload.get(key)
            if isinstance(maybe, list):
                rows = [r for r in maybe if isinstance(r, dict)]
                break
        if not rows and payload:
            rows = [payload]

    signals: dict[str, list[str]] = {name: [] for name in DLC_NAMES}
    for row in rows:
        if row.get("title") or row.get("royalty") or row.get("royalTitle"):
            signals["royalty"].append("title_or_royalty_field")
        if row.get("ideology_role") or row.get("ideo_role") or row.get("ideo"):
            signals["ideology"].append("ideology_role_field")
        if row.get("xenotype") or row.get("genes") or row.get("mechanitor"):
            signals["biotech"].append("xenotype_genes_or_mechanitor")
        # Anomaly: insectoid/entity markers if present on pawn/hostiles elsewhere — note absence honestly.
        if row.get("is_entity") or row.get("anomaly") or row.get("containment"):
            signals["anomaly"].append("entity_or_containment_field")

    # Also try alerts for anomaly-ish labels without claiming exercise.
    try:
        with httpx.Client(timeout=5.0) as client:
            alerts = client.get(f"{base}/api/v1/alerts")
            if alerts.status_code < 400:
                raw_alerts = alerts.json()
                alert_rows = raw_alerts if isinstance(raw_alerts, list) else []
                if isinstance(raw_alerts, dict):
                    maybe = raw_alerts.get("alerts") or raw_alerts.get("items") or []
                    alert_rows = maybe if isinstance(maybe, list) else []
                for item in alert_rows:
                    if not isinstance(item, dict):
                        continue
                    label = str(item.get("label") or "").lower()
                    if any(tok in label for tok in ("anomaly", "entity", "metalhorror", "gorehulk")):
                        signals["anomaly"].append("alert_label")
                    if "throne" in label or "royal" in label or "title" in label:
                        signals["royalty"].append("alert_label")
                    if "ritual" in label or "ideol" in label:
                        signals["ideology"].append("alert_label")
                    if "gene" in label or "mech" in label or "gestator" in label:
                        signals["biotech"].append("alert_label")
    except Exception as exc:  # noqa: BLE001
        out["alerts_error"] = f"{type(exc).__name__}: {exc}"[:200]

    for name in DLC_NAMES:
        seen = sorted(set(signals[name]))
        out["per_dlc"][name] = {"observed": bool(seen), "signals": seen}
    out["ok"] = True
    out["pawn_rows"] = len(rows)
    return out


def _dlc_report_md(summary: dict[str, Any]) -> str:
    lines = [
        "# DLC qualification",
        "",
        f"- ok: `{str(summary.get('ok')).lower()}`",
        f"- result_level: `{summary.get('result_level')}`",
        f"- failure_class: `{summary.get('failure_class')}`",
        f"- run_id: `{summary.get('run_id')}`",
        f"- offline_ok: `{summary.get('offline_ok')}`",
        f"- live_ok: `{summary.get('live_ok')}`",
        f"- failure_reasons: `{summary.get('failure_reasons')}`",
        "",
        "## Per-DLC levels",
        "",
    ]
    per = _as_dict(summary.get("dlcs"))
    for name in DLC_NAMES:
        row = _as_dict(per.get(name))
        lines.append(
            f"- `{name}`: level=`{row.get('level')}` offline_ok=`{row.get('ok')}` "
            f"live_observed=`{row.get('live_observed')}`"
        )
        checks = _as_dict(row.get("checks"))
        for check_name, check_row in checks.items():
            cr = _as_dict(check_row)
            lines.append(f"  - `{check_name}`: ok=`{cr.get('ok')}`")
    lines.extend(
        [
            "",
            "No E2E claimed without a natural DLC gameplay target. No cheats.",
            "READY_FOR_GATE_9B remains false. Next: `python -m rimplayer qualify five-day`.",
            "",
        ]
    )
    return "\n".join(lines)


async def run_dlc_phase_async(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    phase = run.phase_dir(PHASE_DIR)
    (phase / "NOT_RUN.json").unlink(missing_ok=True)

    def _finish(payload: dict[str, Any]) -> dict[str, Any]:
        run.write_json(f"{PHASE_DIR}/summary.json", payload)
        run.write_text(f"{PHASE_DIR}/REPORT.md", _dlc_report_md(payload))
        return payload

    savedata = settings.rimworld_savedata_dir
    base: dict[str, Any] = {
        "ok": False,
        "run_id": run.run_id,
        "result_level": EvidenceLevel.FAIL.value,
        "failure_class": None,
        "failure_reasons": [],
        "offline_ok": False,
        "live_ok": False,
        "dlcs": {},
        "isolation_ok": True,
        "artifact_dir": str(phase),
    }
    if savedata.resolve() == USER_LUDEON_CONFIG.resolve():
        base["isolation_ok"] = False
        base["failure_class"] = "LUDEON_PROFILE"
        base["failure_reasons"] = ["refusing to run dlc qualify against Ludeon profile"]
        return _finish(base)
    if not is_bot_disposable_session(savedata):
        base["isolation_warning"] = "session not marked BOT_DISPOSABLE_TEST"

    try:
        offline_rows: dict[str, Any] = {}
        for name in DLC_NAMES:
            row = qualify_dlc_offline(name)
            offline_rows[name] = row
            run.write_json(f"{PHASE_DIR}/{name}_offline.json", row)

        live = await asyncio.to_thread(_live_probe, settings)
        run.write_json(f"{PHASE_DIR}/live_probe.json", live)
        base["live_ok"] = bool(live.get("ok") and live.get("reachable"))

        merged: dict[str, Any] = {}
        reasons: list[str] = []
        for name in DLC_NAMES:
            row = dict(offline_rows[name])
            live_row = _as_dict(_as_dict(live.get("per_dlc")).get(name))
            live_observed = bool(base["live_ok"] and live_row.get("observed"))
            row["live_observed"] = live_observed
            row["live_signals"] = live_row.get("signals") or []
            if not row.get("ok"):
                reasons.append(f"{name}_OFFLINE_FAIL")
                row["level"] = EvidenceLevel.FAIL.value
            elif live_observed:
                # Observed DLC-related fields live; not exercised (no mutation / rare event).
                row["level"] = EvidenceLevel.LIVE_OBSERVED.value
            else:
                row["level"] = EvidenceLevel.OFFLINE_PASS.value
            merged[name] = row

        base["dlcs"] = merged
        base["offline_ok"] = all(bool(_as_dict(merged[n]).get("ok")) for n in DLC_NAMES)
        base["pids"] = list(rimworld_pids())

        if not base["offline_ok"]:
            base["ok"] = False
            base["failure_reasons"] = reasons
            base["failure_class"] = reasons[0] if reasons else "DLC_FAIL"
            base["result_level"] = EvidenceLevel.FAIL.value
        else:
            base["ok"] = True
            levels = [str(_as_dict(merged[n]).get("level")) for n in DLC_NAMES]
            if all(level == EvidenceLevel.LIVE_OBSERVED.value for level in levels):
                base["result_level"] = EvidenceLevel.LIVE_OBSERVED.value
            elif any(level == EvidenceLevel.LIVE_OBSERVED.value for level in levels):
                # Mixed: overall stays OFFLINE_PASS with live notes on individual rows.
                base["result_level"] = EvidenceLevel.OFFLINE_PASS.value
                base["mixed_live_note"] = (
                    "some DLC rows LIVE_OBSERVED; overall gate remains OFFLINE_PASS "
                    "until all four are live-observed or exercised"
                )
            else:
                base["result_level"] = EvidenceLevel.OFFLINE_PASS.value
            base["failure_class"] = None
            base["failure_reasons"] = []

        return _finish(base)
    except Exception as exc:  # noqa: BLE001
        base["failure_class"] = type(exc).__name__
        base["failure_reasons"] = [f"{type(exc).__name__}: {exc}"[:500]]
        base["result_level"] = EvidenceLevel.FAIL.value
        return _finish(base)


def run_dlc_phase(settings: Settings, run: QualificationRun) -> dict[str, Any]:
    return asyncio.run(run_dlc_phase_async(settings, run))


def apply_dlc_gate(run: QualificationRun, result: dict[str, Any]) -> None:
    level = str(result.get("result_level") or EvidenceLevel.FAIL.value)
    run.set_gate("dlc", level)
    per = _as_dict(result.get("dlcs"))
    limitation_bits = [
        f"{name}={_as_dict(per.get(name)).get('level')}" for name in DLC_NAMES
    ]
    limitation = (
        f"offline_ok={result.get('offline_ok')} live_ok={result.get('live_ok')} "
        + " ".join(limitation_bits)
    )
    if result.get("mixed_live_note"):
        limitation = f"{limitation}; {result.get('mixed_live_note')}"
    if not result.get("ok"):
        limitation = (
            f"failure_class={result.get('failure_class')} "
            f"reasons={result.get('failure_reasons')}"
        )

    # One matrix row per DLC plus an aggregate live-phase row.
    for name in DLC_NAMES:
        row = _as_dict(per.get(name))
        dlc_level = str(row.get("level") or EvidenceLevel.FAIL.value)
        live_obs = (
            EvidenceLevel.LIVE_OBSERVED.value
            if row.get("live_observed")
            else EvidenceLevel.NOT_RUN.value
        )
        run.upsert_row(
            MatrixRow(
                feature=f"DLC:{name}",
                implemented=True,
                offline=(
                    EvidenceLevel.OFFLINE_PASS.value
                    if row.get("ok")
                    else EvidenceLevel.FAIL.value
                ),
                live_observed=live_obs,
                live_exercised=EvidenceLevel.NOT_RUN.value,
                e2e=EvidenceLevel.NOT_RUN.value,
                artifact=f"{PHASE_DIR}/{name}_offline.json",
                run_id=run.run_id,
                result=dlc_level,
                known_limitation=(
                    f"signals={row.get('live_signals')}"
                    if row.get("live_observed")
                    else "offline fixtures; no natural E2E target"
                ),
            )
        )

    run.upsert_row(
        MatrixRow(
            feature="Live phase:dlc",
            implemented=True,
            offline=(
                EvidenceLevel.OFFLINE_PASS.value
                if result.get("offline_ok")
                else EvidenceLevel.FAIL.value
            ),
            live_observed=(
                EvidenceLevel.LIVE_OBSERVED.value
                if result.get("live_ok")
                else EvidenceLevel.NOT_RUN.value
            ),
            live_exercised=EvidenceLevel.NOT_RUN.value,
            e2e=EvidenceLevel.NOT_RUN.value,
            artifact=f"{PHASE_DIR}/REPORT.md",
            run_id=run.run_id,
            result=level,
            known_limitation=limitation,
        )
    )
    if not result.get("ok"):
        run.add_failure(
            feature="Live phase:dlc",
            expected=(
                "Per-DLC offline: observation parse, Grand dossier, Commander doctrine, "
                "Needle domain, semantic stubs, dashboard render, unknown alerts survive"
            ),
            actual=str(result.get("failure_class") or result.get("failure_reasons") or level),
            classification=str(result.get("failure_class") or level),
            artifact=f"{PHASE_DIR}/REPORT.md",
        )
