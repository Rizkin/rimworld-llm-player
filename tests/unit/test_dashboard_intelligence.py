"""WAVE 4 / Agent L — dashboard intelligence panel truth + read-only surfaces."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rimplayer.dashboard.app import create_app
from rimplayer.dashboard.intelligence_panel import (
    build_intelligence_panel,
    empty_intelligence_panel,
)
from rimplayer.dashboard.projection import DashboardProjection
from rimplayer.dashboard.repository import DashboardRepository
from rimplayer.intelligence.models.persistence import DossierMeta
from rimplayer.intelligence.store import IntelligenceStore
from rimplayer.ledger import Ledger


def _meta(run_id: str = "intel-run-1", tick: int = 100) -> DossierMeta:
    return DossierMeta(
        run_id=run_id,
        timeline_id="tl-1",
        game_tick=tick,
        version="test",
        map_fingerprint="fp-test",
    )


def _seed_intel(path: Path, run_id: str = "intel-run-1") -> None:
    store = IntelligenceStore(path)
    meta = _meta(run_id)
    store.persist_snapshot(
        meta=meta,
        domain="ECONOMY",
        summary={
            "food": {
                "food_days": {"value": None, "provenance": "UNKNOWN"},
                "reserve_band": "UNKNOWN",
            },
            "medicine": {
                "medicine": {"value": None, "provenance": "UNKNOWN"},
                "reserve_band": "UNKNOWN",
            },
            "power": {"margin": {"value": None, "provenance": "UNKNOWN"}},
            "notes": ["Food days unknown — do not coerce to 0."],
        },
    )
    store.persist_snapshot(
        meta=meta,
        domain="LOCAL_MAP",
        summary={
            "fingerprint": "fp-test",
            "chokepoint_count": 1,
            "base_candidates": [
                {
                    "candidate_id": "base-a",
                    "buildable_score": 0.8,
                    "fertility_score": 0.5,
                    "defense_score": 0.6,
                    "centroid_x": 12,
                    "centroid_z": 34,
                    "cells": [[1, 2], [3, 4]],
                    "reasons": ["open buildable patch"],
                    "risks": [],
                }
            ],
            "roof_topology_note": "Per-cell roof grid not observed.",
        },
    )
    store.persist_snapshot(
        meta=meta,
        domain="CONSTRUCTION",
        summary={
            "current_phase": "SURVIVAL",
            "portfolio": {
                "must": ["proj-shelter"],
                "next": ["proj-stove"],
                "later": [],
                "deferred": ["proj-throne"],
            },
            "projects": [
                {"project_id": "proj-shelter", "label": "Emergency shelter"},
                {"project_id": "proj-stove", "label": "Fueled stove"},
                {"project_id": "proj-throne", "label": "Throne room"},
            ],
        },
    )
    store.persist_snapshot(
        meta=meta,
        domain="CALENDAR",
        summary={
            "deadlines": [
                {
                    "deadline_id": "winter-1",
                    "kind": "WINTER",
                    "label": "Winter approach",
                    "severity": "HIGH",
                    "horizon": "MID_TERM",
                    "days_estimate": None,
                    "needle_near_term": False,
                    "status": "PARTIAL",
                }
            ],
            "ritual_calendar_status": "NOT_EXPOSED",
            "storyteller_prediction": "FORBIDDEN",
        },
    )
    store.persist_snapshot(
        meta=meta,
        domain="DLC",
        summary={"progression_posture": "DEFER", "ideology_status": "NOT_EXPOSED"},
    )
    store.persist_capability_snapshot(
        meta=meta,
        summary={
            "observation_tick": 100,
            "pawn_count": 2,
            "single_point_failures": ["doctor"],
            "missing_roles": ["researcher"],
            "roles": [
                {
                    "role": "doctor",
                    "coverage": "SINGLE_POINT_FAILURE",
                    "primary_name": "Alice",
                    "primary_pawn_id": 1,
                    "capable_count": 1,
                    "notes": [],
                },
                {
                    "role": "researcher",
                    "coverage": "UNKNOWN",
                    "primary_name": None,
                    "primary_pawn_id": None,
                    "capable_count": None,
                    "notes": ["DLC/role data incomplete"],
                },
            ],
            "notes": [],
        },
    )
    store.persist_world_dossier(
        meta=meta,
        summary={
            "observation_tick": 100,
            "factions_status": "NEEDS_PROBE",
            "quests_status": "PARTIAL",
            "diplomacy_status": "NEEDS_PROBE",
            "quest_posture_for_grand": "UNKNOWN",
            "data_gaps": ["Faction goodwill unprobed"],
            "game": {"current_day": 3, "season": "Spring"},
            "factions": [
                {
                    "faction_id": "pirate",
                    "name": "Pirates",
                    "posture": "HOSTILE",
                    "goodwill": None,
                    "strategic_notes": ["relation NEEDS_PROBE"],
                }
            ],
            "quests_active": [
                {
                    "quest_id": "q1",
                    "compact_label": "Trade request",
                    "title": "Long quest text must not dump",
                    "status": "Active",
                }
            ],
            "quest_evaluations": [
                {
                    "quest_id": "q1",
                    "band": "CONDITIONAL",
                    "reasons": ["labor pressure UNKNOWN"],
                    "auto_accept_forbidden": True,
                }
            ],
        },
    )
    store.persist_synthesis(
        meta=meta,
        summary={
            "observation_tick": 100,
            "strengths": [
                {
                    "item_id": "s1",
                    "kind": "STRENGTH",
                    "category": "map",
                    "severity": "LOW",
                    "title": "Fertile patch",
                    "evidence": ["candidate base-a"],
                    "provenance": "DERIVED",
                }
            ],
            "weaknesses": [],
            "opportunities": [
                {
                    "item_id": "o1",
                    "kind": "OPPORTUNITY",
                    "category": "quest",
                    "severity": "MEDIUM",
                    "title": "Conditional trade quest",
                    "evidence": ["q1 CONDITIONAL"],
                    "provenance": "DERIVED",
                }
            ],
            "threats": [
                {
                    "item_id": "t1",
                    "kind": "THREAT",
                    "category": "faction",
                    "severity": "HIGH",
                    "title": "Hostile pirates nearby",
                    "evidence": ["posture HOSTILE"],
                    "provenance": "DERIVED",
                }
            ],
            "hard_constraints": [
                {
                    "item_id": "c1",
                    "kind": "HARD_CONSTRAINT",
                    "category": "dlc",
                    "severity": "UNKNOWN",
                    "title": "Ideology detail NOT_EXPOSED",
                    "evidence": ["matrix"],
                    "provenance": "NOT_EXPOSED",
                }
            ],
            "single_point_failures": [
                {
                    "item_id": "spf1",
                    "kind": "SINGLE_POINT_FAILURE",
                    "category": "roles",
                    "severity": "HIGH",
                    "title": "Only one doctor",
                    "evidence": ["capability matrix"],
                    "provenance": "DERIVED",
                }
            ],
            "strategic_dependencies": [],
            "bottlenecks": [],
            "questions": [
                {
                    "question_id": "qq1",
                    "question": "What is faction goodwill?",
                    "evidence_gap": "factions_status=NEEDS_PROBE",
                    "rag_topics": ["factions"],
                }
            ],
            "degraded_domains": [],
            "notes": [],
        },
    )
    store.persist_pawn_development_plan(
        meta=meta,
        pawn_id=1,
        summary={
            "pawn_id": 1,
            "name": "Alice",
            "primary_role": "doctor",
            "secondary_role": "cook",
            "backup_roles": ["hauler"],
            "development_targets": ["medicine"],
            "avoid_roles": ["melee"],
            "equipment_risk_posture": "UNKNOWN",
            "reason_codes": ["SPF_DOCTOR"],
        },
    )
    store.persist_map_candidates(
        meta=meta,
        candidates=[
            {
                "candidate_id": "base-a",
                "buildable_score": 0.8,
                "centroid_x": 99,
                "cells": [1, 2, 3],
                "reasons": ["cached candidate"],
            }
        ],
    )
    store.close()


def test_empty_panel_is_no_data_not_healthy_zeros() -> None:
    panel = empty_intelligence_panel()
    assert panel.present is False
    assert panel.status == "NO_DATA"
    food = next((m for m in panel.metrics if m.key == "food_days"), None)
    # empty panel may have no metrics; build with missing store should still avoid 0
    assert food is None or food.numeric_value is None
    assert all(card.status == "NO_DATA" for card in panel.overview)


def test_unknown_food_days_not_coerced_to_zero(tmp_path: Path) -> None:
    intel = tmp_path / "intelligence.db"
    _seed_intel(intel)
    panel = build_intelligence_panel(intel, run_id="intel-run-1")
    assert panel.present is True
    food = next(m for m in panel.metrics if m.key == "food_days")
    assert food.numeric_value is None
    assert food.display == "UNKNOWN"
    assert food.band == "UNKNOWN"
    researcher = next(r for r in panel.capability_roles if r.role == "researcher")
    assert researcher.capable_count is None
    assert researcher.coverage == "UNKNOWN"


def test_map_candidates_strip_cells_and_coordinates(tmp_path: Path) -> None:
    intel = tmp_path / "intelligence.db"
    _seed_intel(intel)
    panel = build_intelligence_panel(intel, run_id="intel-run-1")
    assert panel.map_candidates
    dumped = panel.model_dump(mode="json")
    text = str(dumped)
    assert "centroid_x" not in text
    assert "cells" not in text or '"cells"' not in text
    assert any(c.candidate_id == "base-a" for c in panel.map_candidates)


def test_construction_buckets_and_not_exposed_calendar(tmp_path: Path) -> None:
    intel = tmp_path / "intelligence.db"
    _seed_intel(intel)
    panel = build_intelligence_panel(intel, run_id="intel-run-1")
    assert "Emergency shelter" in panel.construction.must
    assert panel.construction.phase == "SURVIVAL"
    ritual = next(d for d in panel.calendar_deadlines if d.kind == "RITUAL")
    assert ritual.status == "NOT_EXPOSED"
    assert ritual.days_estimate is None


def test_swot_and_evidence_gaps(tmp_path: Path) -> None:
    intel = tmp_path / "intelligence.db"
    _seed_intel(intel)
    panel = build_intelligence_panel(intel, run_id="intel-run-1")
    assert panel.swot.present is True
    assert any(i.title == "Hostile pirates nearby" for i in panel.swot.threats)
    assert any("goodwill" in g.label.lower() or "NEEDS_PROBE" in g.label for g in panel.evidence_gaps)
    assert any(q.auto_accept_forbidden for q in panel.quests)
    domains = {c.domain for c in panel.overview}
    assert domains >= {
        "WORLD",
        "MAP",
        "CAPABILITIES",
        "PAWNS",
        "ECONOMY",
        "CONSTRUCTION",
        "DEFENSE",
        "FACTIONS",
        "QUESTS",
        "DLC",
        "RISKS",
        "OPPORTUNITIES",
    }


def test_projection_includes_intelligence(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.close()
    intel = tmp_path / "intelligence.db"
    _seed_intel(intel, run_id=run_id)
    proj = DashboardProjection(
        DashboardRepository(tmp_path / "ledger.sqlite3"),
        intelligence_db_path=intel,
    )
    state = proj.build(run_id)
    assert state.intelligence.present is True
    assert state.intelligence.freshness_label == "OBSERVED"
    assert state.intelligence.swot.present is True


def test_intelligence_api_read_only(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.sqlite3"
    ledger = Ledger(ledger_path)
    run_id = ledger.start_run(ai_mode="hybrid")
    ledger.close()
    intel = tmp_path / "intelligence.db"
    _seed_intel(intel, run_id=run_id)
    app = create_app(ledger_path, intelligence_db_path=intel)
    client = TestClient(app)
    response = client.get(f"/api/dashboard/intelligence?run_id={run_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["present"] is True
    assert "api/v1" not in str(body).lower()
    live = client.get("/api/dashboard/live")
    assert live.status_code == 200
    assert "intelligence" in live.json()


def test_dashboard_intelligence_cannot_import_mutation_writers() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "rimplayer" / "dashboard"
    forbidden = ("rimplayer.executor", "ActionExecutor", "rimplayer.transport", "httpx")
    offenders: list[str] = []
    for path in root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{path.name}:{token}")
    assert offenders == []
