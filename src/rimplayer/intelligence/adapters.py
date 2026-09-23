"""Production brief adapters for Grand / Commander (P50-01 Track E).

``grand_brief_for`` / ``commander_brief_for`` attach snapshot + synthesis IDs,
degraded-domain statements, and freshness check (intel tick ≤ planner tick).
Prompt-builder consumption in grand_strategy / commander = SCR only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rimplayer.intelligence.context import build_commander_brief, build_grand_startup_brief
from rimplayer.intelligence.diagnostics import INTEL_STALE_FOR_PLANNER
from rimplayer.intelligence.models.briefs import CommanderBrief, GrandStartupBrief
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.synthesis import StrategicSynthesis


@dataclass(frozen=True)
class IntelligenceSnapshotRef:
    """Handle for a persisted / in-memory intelligence snapshot."""

    intelligence_snapshot_id: str
    strategic_synthesis_id: str | None
    observation_tick: int
    game_tick: int
    bundle: IntelligenceBundle | None
    synthesis: StrategicSynthesis | None
    degraded_domains: tuple[str, ...] = ()
    refresh_reason: str | None = None
    run_id: str | None = None
    timeline_id: str | None = None


def check_freshness(*, intel_tick: int, planner_tick: int) -> tuple[bool, str | None]:
    """Intel observation must not be ahead of planner tick (stale planner / clock skew)."""
    if intel_tick <= planner_tick:
        return True, None
    return False, INTEL_STALE_FOR_PLANNER


def _degraded_from_synthesis(synthesis: StrategicSynthesis | None) -> list[str]:
    if synthesis is None:
        return ["ALL"]
    return list(synthesis.degraded_domains)


def grand_brief_for(
    snapshot: IntelligenceSnapshotRef,
    *,
    planner_tick: int | None = None,
    kb_reference_ids: list[str] | None = None,
) -> GrandStartupBrief:
    """Build GrandStartupBrief carrying snapshot/synthesis IDs + freshness."""
    brief = build_grand_startup_brief(
        snapshot.bundle,
        synthesis=snapshot.synthesis,
        kb_reference_ids=kb_reference_ids,
    )
    degraded = list(snapshot.degraded_domains) or _degraded_from_synthesis(snapshot.synthesis)
    planner = planner_tick if planner_tick is not None else snapshot.game_tick
    fresh_ok, fresh_code = check_freshness(
        intel_tick=snapshot.observation_tick, planner_tick=planner
    )
    brief.intelligence_snapshot_id = snapshot.intelligence_snapshot_id
    brief.strategic_synthesis_id = snapshot.strategic_synthesis_id
    brief.degraded_domains = degraded
    brief.freshness_ok = fresh_ok
    brief.freshness_code = fresh_code
    if not fresh_ok:
        brief.degraded = True
        brief.notes = list(brief.notes) + [f"freshness={fresh_code}"]
    if degraded:
        brief.degraded = True
        brief.notes = list(brief.notes) + [f"degraded_domains={degraded}"]
    return brief


def commander_brief_for(
    snapshot: IntelligenceSnapshotRef,
    *,
    planner_tick: int | None = None,
    kb_reference_ids: list[str] | None = None,
) -> CommanderBrief:
    """Build CommanderBrief carrying snapshot/synthesis IDs + freshness."""
    brief = build_commander_brief(
        snapshot.bundle,
        synthesis=snapshot.synthesis,
        kb_reference_ids=kb_reference_ids,
    )
    degraded = list(snapshot.degraded_domains) or _degraded_from_synthesis(snapshot.synthesis)
    planner = planner_tick if planner_tick is not None else snapshot.game_tick
    fresh_ok, fresh_code = check_freshness(
        intel_tick=snapshot.observation_tick, planner_tick=planner
    )
    brief.intelligence_snapshot_id = snapshot.intelligence_snapshot_id
    brief.strategic_synthesis_id = snapshot.strategic_synthesis_id
    brief.degraded_domains = degraded
    brief.freshness_ok = fresh_ok
    brief.freshness_code = fresh_code
    if not fresh_ok:
        brief.degraded = True
        brief.notes = list(brief.notes) + [f"freshness={fresh_code}"]
    if degraded:
        brief.degraded = True
        brief.notes = list(brief.notes) + [f"degraded_domains={degraded}"]
    return brief


def snapshot_ref_from_parts(
    *,
    intelligence_snapshot_id: str,
    strategic_synthesis_id: str | None,
    observation_tick: int,
    game_tick: int,
    bundle: IntelligenceBundle | None,
    synthesis: StrategicSynthesis | None,
    refresh_reason: str | None = None,
    run_id: str | None = None,
    timeline_id: str | None = None,
) -> IntelligenceSnapshotRef:
    degraded: tuple[str, ...] = ()
    if synthesis is not None:
        degraded = tuple(synthesis.degraded_domains)
    elif bundle is None:
        degraded = ("ALL",)
    return IntelligenceSnapshotRef(
        intelligence_snapshot_id=intelligence_snapshot_id,
        strategic_synthesis_id=strategic_synthesis_id,
        observation_tick=observation_tick,
        game_tick=game_tick,
        bundle=bundle,
        synthesis=synthesis,
        degraded_domains=degraded,
        refresh_reason=refresh_reason,
        run_id=run_id,
        timeline_id=timeline_id,
    )


def brief_identity_dict(brief: GrandStartupBrief | CommanderBrief) -> dict[str, Any]:
    """Compact identity fields for SCR consumers / tests."""
    return {
        "intelligence_snapshot_id": brief.intelligence_snapshot_id,
        "strategic_synthesis_id": brief.strategic_synthesis_id,
        "observation_tick": brief.observation_tick,
        "degraded_domains": list(brief.degraded_domains),
        "freshness_ok": brief.freshness_ok,
        "freshness_code": brief.freshness_code,
        "degraded": brief.degraded,
    }
