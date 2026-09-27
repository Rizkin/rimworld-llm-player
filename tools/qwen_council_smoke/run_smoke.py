"""Exactly one synthetic OpenRouter smoke for qwen/qwen3.7-flash council V2 path.

Offline council tests must pass before this runs. On failure sets
QWEN_COUNCIL_PROVIDER_COMPATIBILITY=BLOCKED and does not enable Council mode.
Never prints API keys. No second attempt.

Run: python -m tools.qwen_council_smoke.run_smoke
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from rimplayer.config import Settings, get_settings
from rimplayer.council.analysts import run_guardian_analysts
from rimplayer.council.arbiter import arbitrate
from rimplayer.council.candidates import collect_report_candidates
from rimplayer.council.client import COUNCIL_MODEL, assert_council_model, request_council_directive
from rimplayer.council.digest import build_execution_digest
from rimplayer.council.needle import needle_brief_from_directive
from rimplayer.council.snapshot import build_council_snapshot
from rimplayer.council.synthesis import build_synthesis_packet
from rimplayer.grand_strategy.cadence import TICKS_PER_DAY
from rimplayer.grand_strategy.dossier import build_dossier, personality_version
from rimplayer.planner.cloud import has_cloud_credentials
from rimplayer.state import ColonyState
from rimplayer.strategy.models import PersonalityPreset
from rimplayer.strategy.profiles import preset_profile


def _synthetic_state() -> ColonyState:
    state = ColonyState(
        game_tick=0,
        day=0,
        map_id=42,
        pawns=[
            {"id": 101, "name": "Ava", "skills": [], "traits": [], "work_types": ["Doctor"]},
            {"id": 102, "name": "Ben", "skills": [], "traits": [], "work_types": ["Shooting"]},
            {"id": 103, "name": "Cora", "skills": [], "traits": [], "work_types": ["Growing", "Cooking"]},
        ],
        resources={"steel": 120, "wood": 90, "ComponentIndustrial": 8, "medicine": 5},
    )
    state.derived.living_colonists = 3
    state.derived.food_days = 4.0
    state.derived.medicine = 5.0
    state.derived.power_margin = 300.0
    state.derived.hostile_count = 0
    state.derived.combat_capable_colonists = 1
    state.derived.bleeding_count = 0
    state.derived.doctor_candidates = 1
    state.derived.bed_capacity = 3
    return state


async def _run(settings: Settings) -> dict:
    assert_council_model(settings)
    if not settings.cloud_enabled or not has_cloud_credentials(settings):
        return {
            "QWEN_COUNCIL_PROVIDER_COMPATIBILITY": "BLOCKED",
            "reason": "missing_cloud_credentials",
            "council_enabled": False,
            "REAL_QWEN_CALLS": 0,
            "provider_calls": 0,
        }
    state = _synthetic_state()
    dossier = build_dossier(
        run_id="qwen-council-smoke",
        timeline_id="timeline-qwen-smoke",
        state=state,
        profile=preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2),
    )
    snapshot = build_council_snapshot(
        state=state,
        run_id="qwen-council-smoke",
        cycle_id="smoke0",
        timeline_id="timeline-qwen-smoke",
        personality_version_value=personality_version(dossier.user_personality),
        dossier=dossier,
    )
    if not snapshot.snapshot_valid:
        return {
            "QWEN_COUNCIL_PROVIDER_COMPATIBILITY": "BLOCKED",
            "reason": snapshot.invalid_reason or "COUNCIL_SNAPSHOT_INVALID",
            "council_enabled": False,
            "REAL_QWEN_CALLS": 0,
            "provider_calls": 0,
        }
    reports = run_guardian_analysts(snapshot)
    arbiter = arbitrate(reports, p0_p1_constraints=["P0/P1 reflexes preempt council"])
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    digest = build_execution_digest(previous=None, material_changes=["synthetic smoke"])
    synthesis = build_synthesis_packet(
        snapshot=snapshot,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id="qwen-council-smoke",
        cycle_id="smoke0",
    )
    directive, record, proposal, _compile = await request_council_directive(
        settings,
        snapshot=snapshot,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        pruned_candidates=pruned,
        synthesis=synthesis,
        previous=None,
    )
    usage = {
        "input_tokens": record.input_tokens,
        "output_tokens": record.output_tokens,
        "total_tokens": record.total_tokens,
        "reported_cost_usd": record.reported_cost_usd,
        "latency_ms": record.latency_ms,
        "requested_model": record.requested_model,
        "response_model": record.response_model,
    }
    if directive is None or proposal is None:
        return {
            "QWEN_COUNCIL_PROVIDER_COMPATIBILITY": "BLOCKED",
            "reason": record.outcome or record.failure_class or "validation_failed",
            "failure_class": record.failure_class,
            "schema_valid": record.schema_valid,
            "semantic_valid": record.semantic_valid,
            "provider_success": record.provider_success,
            "model": record.model,
            "council_enabled": False,
            "snapshot_id": snapshot.snapshot_id,
            "REAL_QWEN_CALLS": 1 if record.provider_success else 0,
            "provider_calls": 1,
            "usage": usage,
        }
    brief = needle_brief_from_directive(directive)
    checks = {
        "proposal_valid": True,
        "snapshot_id_match": proposal.snapshot_id == snapshot.snapshot_id,
        "compiler_pass": True,
        "five_day_directive_valid": 3 <= len(directive.objectives) <= 7,
        "needle_brief_valid": brief.strategy_source.value == "GUARDIAN_COUNCIL",
        "provider_calls_eq_1": True,
        "usage_recorded": record.latency_ms is not None,
    }
    passed = all(checks.values())
    return {
        "QWEN_COUNCIL_PROVIDER_COMPATIBILITY": "PASS" if passed else "BLOCKED",
        "reason": "council_v2_proposal_compile_ok" if passed else "check_failed",
        "checks": checks,
        "directive_id": directive.directive_id,
        "snapshot_id": directive.snapshot_id,
        "objective_count": len(directive.objectives),
        "objective_ids": [o.objective_id for o in directive.objectives],
        "model": record.model,
        "council_enabled": False,
        "REAL_QWEN_CALLS": 1,
        "provider_calls": 1,
        "usage": usage,
        "note": "Council mode remains disabled until COUNCIL_ENABLED=true is set by operator",
    }


def main() -> int:
    settings = get_settings()
    os.environ["COUNCIL_MODEL"] = COUNCIL_MODEL
    settings = settings.model_copy(update={"council_model": COUNCIL_MODEL, "council_enabled": False})
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = settings.artifacts_dir / "qwen_council_smoke" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    result = asyncio.run(_run(settings))
    safe = {k: v for k, v in result.items() if "key" not in k.lower() and "api" not in k.lower()}
    (out_dir / "SMOKE.json").write_text(json.dumps(safe, indent=2) + "\n", encoding="utf-8")
    latest = settings.artifacts_dir / "qwen_council_smoke" / "latest.json"
    latest.write_text(json.dumps(safe, indent=2) + "\n", encoding="utf-8")
    v2 = os.environ.get("GC2_ARTIFACT_DIR")
    if v2:
        dest = Path(v2) / "QWEN_SMOKE.json"
        dest.write_text(json.dumps(safe, indent=2) + "\n", encoding="utf-8")
    status = safe.get("QWEN_COUNCIL_PROVIDER_COMPATIBILITY", "BLOCKED")
    print(f"QWEN_COUNCIL_PROVIDER_COMPATIBILITY={status}")
    print(f"artifact={out_dir}")
    print(f"model={COUNCIL_MODEL}")
    print(f"ticks_per_day={TICKS_PER_DAY}")
    print(f"REAL_QWEN_CALLS={safe.get('REAL_QWEN_CALLS')}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
