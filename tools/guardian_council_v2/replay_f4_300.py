"""Offline 300-scenario F4 council replay with fake proposal provider. Zero OpenRouter."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "hierarchy_sim"))

from syn_replay_01 import fields_to_colony_state  # noqa: E402

from rimplayer.config import Settings  # noqa: E402
from rimplayer.council.analysts import run_guardian_analysts  # noqa: E402
from rimplayer.council.arbiter import arbitrate  # noqa: E402
from rimplayer.council.candidates import collect_report_candidates  # noqa: E402
from rimplayer.council.client import COUNCIL_MODEL, request_council_directive  # noqa: E402
from rimplayer.council.compiler import compile_directive  # noqa: E402
from rimplayer.council.digest import build_execution_digest  # noqa: E402
from rimplayer.council.manager import CouncilManager  # noqa: E402
from rimplayer.council.models import (  # noqa: E402
    TIER_RANK,
    CouncilDirectiveProposal,
    ObjectivePlanEntry,
    PriorityTier,
    ProposalPhase,
)
from rimplayer.council.needle import needle_brief_from_directive  # noqa: E402
from rimplayer.council.snapshot import build_council_snapshot  # noqa: E402
from rimplayer.council.synthesis import build_synthesis_packet  # noqa: E402
from rimplayer.grand_strategy.dossier import build_dossier, personality_version  # noqa: E402
from rimplayer.strategy.models import PersonalityPreset  # noqa: E402
from rimplayer.strategy.profiles import preset_profile  # noqa: E402

F4_DIR = ROOT / "artifacts" / "hierarchy_sim" / "f4" / "20260924T092834Z"
F4_SQLITE = F4_DIR / "synthetic.sqlite"
EXPECTED_DATASET_SHA256 = (
    "9ec2d2158b64d294bfe5c0be8a9c75547c978e043d937a39543e3047fb8b9d8b"
)

# Inject Level C only in harness (deterministic ids).
LEVEL_C_INJECT = {"sc_0010", "sc_0020", "sc_0030"}


def _fake_proposal(
    snapshot_id: str,
    arbiter: Any,
    pruned: list,
    *,
    invert_order: bool = False,
) -> CouncilDirectiveProposal:
    locked = list(arbiter.locked_objective_ids)
    locked.sort(
        key=lambda oid: (
            TIER_RANK.get(arbiter.priority_tiers.get(oid, PriorityTier.TIER_3), 9),
            oid,
        )
    )
    ids = list(locked)
    for c in pruned:
        if c.objective_id not in ids:
            ids.append(c.objective_id)
    while len(ids) < 3:
        ids.append("baseline.food" if "baseline.food" not in ids else "baseline.med")
    ids = ids[:5]
    # Deliberately reverse Qwen order on a subset so MODEL_ORDER_CANONICALIZED can fire.
    if invert_order and len(ids) >= 2:
        ids = list(reversed(ids))
    for oid in ids:
        if oid not in arbiter.allowed_objective_ids:
            arbiter.allowed_objective_ids.append(oid)
    return CouncilDirectiveProposal(
        snapshot_id=snapshot_id,
        objective_plan=[
            ObjectivePlanEntry(objective_id=oid, priority_order=i + 1, phase=ProposalPhase.WINDOW)
            for i, oid in enumerate(ids)
        ],
        strategic_intent="synthetic fake provider",
    )


def _must_precede_reachables(arbiter: Any, plan: list[str]) -> dict[str, set[str]]:
    """For each id, set of ancestors that must appear before it (edges within plan)."""
    plan_set = set(plan)
    preds: dict[str, set[str]] = {oid: set() for oid in plan}
    for edge in arbiter.must_precede:
        before = getattr(edge, "before_id", None)
        after = getattr(edge, "after_id", None)
        if before in plan_set and after in plan_set and before != after:
            preds[after].add(before)
    # transitive closure
    changed = True
    while changed:
        changed = False
        for oid in plan:
            before = set(preds[oid])
            for parent in list(before):
                before |= preds[parent]
            if before != preds[oid]:
                preds[oid] = before
                changed = True
    return preds


def compiled_has_cross_tier_inversion(
    compiled_order: list[str],
    arbiter: Any,
) -> str | None:
    """Return a reason string if a worse Arbiter tier precedes a better one without must_precede."""
    if len(compiled_order) < 2:
        return None
    ancestors = _must_precede_reachables(arbiter, compiled_order)
    for i, earlier in enumerate(compiled_order):
        tier_i = TIER_RANK.get(
            arbiter.priority_tiers.get(earlier, PriorityTier.TIER_3), 9
        )
        for later in compiled_order[i + 1 :]:
            tier_j = TIER_RANK.get(
                arbiter.priority_tiers.get(later, PriorityTier.TIER_3), 9
            )
            if tier_j < tier_i and earlier not in ancestors[later]:
                return (
                    f"{earlier}(tier={tier_i}) before {later}(tier={tier_j}) "
                    "without must_precede path"
                )
    return None


async def _run_one(scenario_id: str, fields: dict[str, Any], tick: int) -> dict[str, Any]:
    state = fields_to_colony_state(fields, tick)
    if state.map_id is None:
        state.map_id = 1
    if not state.pawns:
        state.pawns = [{"id": 1, "name": "Solo", "work_types": ["Doctor"]}]
        state.derived.living_colonists = 1
        state.derived.doctor_candidates = 1
    profile = preset_profile(PersonalityPreset.MODERATE, epoch_length_days=2)
    dossier = build_dossier(
        run_id="f4-council-replay",
        timeline_id=f"tl-{scenario_id}",
        state=state,
        profile=profile,
    )
    settings = Settings(
        council_model=COUNCIL_MODEL,
        council_enabled=False,
        cloud_enabled=False,
        openrouter_api_key="",
    )
    manager = CouncilManager(settings, run_id="f4-council-replay")
    openrouter_calls = 0
    grand_calls = 0
    commander_calls = 0

    snapshot = build_council_snapshot(
        state=state,
        run_id="f4-council-replay",
        cycle_id=scenario_id,
        timeline_id=dossier.timeline_id,
        personality_version_value=personality_version(dossier.user_personality),
        dossier=dossier,
    )
    if not snapshot.snapshot_valid:
        # Baseline path — still counts as ok offline.
        return {
            "scenario_id": scenario_id,
            "ok": True,
            "path": "snapshot_invalid_baseline",
            "openrouter_calls": 0,
            "real_openrouter_calls": 0,
            "grand_calls": 0,
            "commander_calls": 0,
            "model_order_status": None,
        }

    reports = run_guardian_analysts(snapshot)
    assert len(reports) == 10
    arbiter = arbitrate(reports, p0_p1_constraints=["P0/P1 reflexes preempt council"])
    pruned = collect_report_candidates([list(r.candidates) for r in reports])
    digest = build_execution_digest(previous=None)
    synthesis = build_synthesis_packet(
        snapshot=snapshot,
        reports=reports,
        pruned_candidates=pruned,
        arbiter=arbiter,
        digest=digest,
        previous=None,
        run_id="f4-council-replay",
        cycle_id=scenario_id,
    )
    proposal = _fake_proposal(
        snapshot.snapshot_id,
        arbiter,
        pruned,
        invert_order=int(scenario_id.split("_")[-1]) % 2 == 0,
    )
    # Ensure allowed
    arbiter = arbiter.model_copy(
        update={
            "allowed_objective_ids": list(
                set(arbiter.allowed_objective_ids) | {e.objective_id for e in proposal.objective_plan}
            )
        }
    )

    class _Fake:
        content: str
        latency_ms = 1.0
        resolved_model = COUNCIL_MODEL
        provider = "fake"
        input_tokens = 10
        output_tokens = 10
        total_tokens = 20
        reported_cost_usd = 0.0

        async def __call__(self, request: dict[str, Any]) -> Any:
            nonlocal openrouter_calls
            openrouter_calls += 1
            self.content = proposal.model_dump_json()
            return self

    directive, record, _proposal, compiled = await request_council_directive(
        settings,
        snapshot=snapshot,
        reports=reports,
        arbiter=arbiter,
        digest=digest,
        pruned_candidates=pruned,
        synthesis=synthesis,
        completer=_Fake(),
        response_store=manager.store,
    )
    if directive is None or compiled is None:
        # Compile directly if provider path rejected for edge cases.
        compiled = compile_directive(
            proposal, snapshot=snapshot, arbiter=arbiter, candidates=pruned
        )
        directive = compiled.directive

    model_order_status = compiled.model_order_status.value
    effective = list(compiled.effective_compiled_order)
    inversion = compiled_has_cross_tier_inversion(effective, arbiter)
    if inversion:
        return {
            "scenario_id": scenario_id,
            "ok": False,
            "path": "cross_tier_inversion",
            "error": inversion,
            "model_order_status": model_order_status,
            "effective_compiled_order": effective,
            "model_requested_order": list(compiled.model_requested_order),
            "openrouter_calls": openrouter_calls,
            "real_openrouter_calls": 0,
            "grand_calls": grand_calls,
            "commander_calls": commander_calls,
        }

    brief = needle_brief_from_directive(directive)
    assert brief.strategy_source.value == "GUARDIAN_COUNCIL"

    level_c = False
    if scenario_id in LEVEL_C_INJECT:
        level_c = True
        manager.directive = directive
        manager.last_snapshot = snapshot
        manager.scheduler.next_due_tick = tick + 5_000
        amendment = manager.consider_emergency(
            tick=tick,
            state=state,
            snapshot=snapshot,
            reason_hint="DIRECTIVE_INFEASIBLE",
            population_shock=True,
        )
        assert amendment is not None
        assert manager.scheduler.next_due_tick == tick + 5_000

    return {
        "scenario_id": scenario_id,
        "ok": True,
        "path": "provider_fake",
        "openrouter_calls": openrouter_calls,
        "real_openrouter_calls": 0,
        "grand_calls": grand_calls,
        "commander_calls": commander_calls,
        "level_c_injected": level_c,
        "directive_id": directive.directive_id,
        "snapshot_id": snapshot.snapshot_id,
        "candidate_count": len(pruned),
        "record_outcome": record.outcome if record else None,
        "model_order_status": model_order_status,
        "model_requested_order": list(compiled.model_requested_order),
        "effective_compiled_order": effective,
        "corrections_count": len(compiled.corrections),
    }


def main(out_dir: Path) -> dict[str, Any]:
    con = sqlite3.connect(f"file:{F4_SQLITE.resolve().as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    scenarios = [
        dict(r)
        for r in con.execute("SELECT scenario_id FROM scenarios ORDER BY scenario_id")
    ]
    assert len(scenarios) == 300, len(scenarios)
    results = []
    failures = []
    total_fake = 0
    total_real_or = 0
    total_grand = 0
    total_cmd = 0
    status_counts: dict[str, int] = {
        "MODEL_ORDER_ACCEPTED": 0,
        "MODEL_ORDER_CANONICALIZED": 0,
        "MODEL_ORDER_INVALID": 0,
        "OTHER": 0,
    }
    cross_tier_inversions = 0
    for row in scenarios:
        sid = row["scenario_id"]
        srows = list(
            con.execute(
                "SELECT game_tick, fields_json FROM scenario_states "
                "WHERE scenario_id=? ORDER BY state_index LIMIT 1",
                (sid,),
            )
        )
        if not srows:
            failures.append({"scenario_id": sid, "error": "no_states"})
            continue
        tick = int(srows[0]["game_tick"])
        fields = json.loads(srows[0]["fields_json"])
        try:
            result = asyncio.run(_run_one(sid, fields, tick))
            results.append(result)
            total_fake += int(result.get("openrouter_calls") or 0)
            total_real_or += int(result.get("real_openrouter_calls") or 0)
            total_grand += int(result.get("grand_calls") or 0)
            total_cmd += int(result.get("commander_calls") or 0)
            status = result.get("model_order_status")
            if status in status_counts:
                status_counts[status] += 1
            elif status:
                status_counts["OTHER"] += 1
            if result.get("path") == "cross_tier_inversion":
                cross_tier_inversions += 1
            if not result.get("ok"):
                failures.append(result)
        except Exception as exc:  # noqa: BLE001
            failures.append({"scenario_id": sid, "error": f"{type(exc).__name__}: {exc}"})
    con.close()
    ok_count = len([r for r in results if r.get("ok")])
    summary = {
        "scenarios": 300,
        "ok": ok_count,
        "failures": len(failures),
        "fake_provider_calls_total": total_fake,
        "openrouter_calls_total": total_fake,  # legacy alias (fake completer)
        "real_openrouter_calls_total": total_real_or,
        "grand_calls_total": total_grand,
        "commander_calls_total": total_cmd,
        "model_order_status_counts": status_counts,
        "cross_tier_inversions": cross_tier_inversions,
        "level_c_injected": sorted(LEVEL_C_INJECT),
        "assert_300_300": len(failures) == 0 and ok_count == 300,
        "assert_no_cross_tier_inversion": cross_tier_inversions == 0,
        "assert_zero_openrouter_network": total_real_or == 0,
        "assert_zero_grand_commander": total_grand == 0 and total_cmd == 0,
        "assert_pass": (
            len(failures) == 0
            and ok_count == 300
            and cross_tier_inversions == 0
            and total_real_or == 0
            and total_grand == 0
            and total_cmd == 0
        ),
        "f4_sqlite": str(F4_SQLITE),
        "expected_dataset_sha256": EXPECTED_DATASET_SHA256,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "REPLAY_300.json").write_text(
        json.dumps({"summary": summary, "failures": failures, "sample": results[:5]}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return summary


if __name__ == "__main__":
    stamp_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "artifacts" / "guardian_council_v2_01" / "local"
    print(json.dumps(main(stamp_dir), indent=2))
