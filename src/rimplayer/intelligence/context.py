"""Grand / Commander / Needle brief builders (WAVE 3 / Agent K — K101–K303).

Intelligence-local only. No ActionIntent, no RIMAPI, no cell coordinates.
Grand output is doctrine input text; Commander proposes semantic objectives;
Needle gets compact deltas/blockers/capability labels.
Shared grand_strategy / planner / loop wiring → SHARED_CHANGE_REQUESTS.
"""

from __future__ import annotations

from rimplayer.intelligence.analyzers.calendar import (
    commander_deadline_list,
    needle_near_term_deadlines,
)
from rimplayer.intelligence.analyzers.construction import planner_construction_view
from rimplayer.intelligence.analyzers.defense import planner_defense_view
from rimplayer.intelligence.analyzers.synthesis import synthesize
from rimplayer.intelligence.analyzers.topology import planner_candidate_views
from rimplayer.intelligence.models.briefs import (
    DEFAULT_COMMANDER_BRIEF_CHARS,
    DEFAULT_GRAND_BRIEF_CHARS,
    DEFAULT_NEEDLE_BRIEF_CHARS,
    BriefSection,
    BriefSectionId,
    CommanderBrief,
    CommanderObjective,
    GrandStartupBrief,
    NeedleCompactBrief,
)
from rimplayer.intelligence.models.bundle import IntelligenceBundle
from rimplayer.intelligence.models.common import FieldProvenance, SeverityBand
from rimplayer.intelligence.models.human_capital import RoleCoverage
from rimplayer.intelligence.models.synthesis import StrategicSynthesis

# Drop order when over Grand character budget (lowest priority first).
_GRAND_DROP_ORDER: tuple[BriefSectionId, ...] = (
    BriefSectionId.KB_REFERENCES,
    BriefSectionId.DLC,
    BriefSectionId.QUESTS,
    BriefSectionId.FACTIONS,
    BriefSectionId.PAWN_DEVELOPMENT,
    BriefSectionId.CALENDAR,
    BriefSectionId.OPPORTUNITIES,
    BriefSectionId.MAP,
    BriefSectionId.RESOURCES,
    BriefSectionId.DEFENSE,
    BriefSectionId.CONSTRUCTION,
)


def build_grand_startup_brief(
    bundle: IntelligenceBundle | None,
    *,
    synthesis: StrategicSynthesis | None = None,
    kb_reference_ids: list[str] | None = None,
    char_budget: int = DEFAULT_GRAND_BRIEF_CHARS,
) -> GrandStartupBrief:
    """K101–K107 GrandStartupBrief with hard character budget + baseline fallback."""
    if bundle is None:
        return _baseline_grand(char_budget=char_budget, reason="IntelligenceBundle missing")

    synth = synthesis or synthesize(bundle)
    if not synth.all_items() and not synth.questions and "ALL" in synth.degraded_domains:
        brief = _baseline_grand(char_budget=char_budget, reason="Empty synthesis")
        brief.degraded = True
        brief.notes.append(f"degraded_domains={synth.degraded_domains}")
        return brief

    sections = _grand_sections(bundle, synth, kb_reference_ids=kb_reference_ids or [])
    kept, truncated, text, used = _fit_sections(sections, char_budget=char_budget)
    return GrandStartupBrief(
        observation_tick=bundle.observation_tick or synth.observation_tick,
        sections=kept,
        truncated_section_ids=truncated,
        char_budget=char_budget,
        char_used=used,
        degraded=bool(synth.degraded_domains),
        baseline_fallback=False,
        synthesis_item_ids=[i.item_id for i in synth.all_items()],
        kb_reference_ids=list(kb_reference_ids or []),
        text=text,
        notes=[
            "Doctrine input only — no ActionIntent / cells / work priorities.",
            *synth.notes[:3],
        ],
        provenance=FieldProvenance.DERIVED,
    )


def build_commander_brief(
    bundle: IntelligenceBundle | None,
    *,
    synthesis: StrategicSynthesis | None = None,
    kb_reference_ids: list[str] | None = None,
    char_budget: int = DEFAULT_COMMANDER_BRIEF_CHARS,
) -> CommanderBrief:
    """K201–K204 CommanderBrief with ~48h semantic objectives."""
    if bundle is None:
        text = "## Commander\n- Intelligence unavailable — hold survival posture."
        return CommanderBrief(
            degraded=True,
            char_budget=char_budget,
            text=text,
            notes=["IntelligenceBundle missing"],
            char_used=len(text),
        )

    synth = synthesis or synthesize(bundle)
    objectives = _commander_objectives(bundle, synth)
    risks = [t.title for t in synth.threats[:8]]
    opportunities = [o.title for o in synth.opportunities[:8]]
    deadlines: list[str] = []
    if bundle.calendar is not None:
        for row in commander_deadline_list(bundle.calendar)[:8]:
            deadlines.append(str(row.get("label") or row.get("deadline_id") or row))
    gaps = [s.title for s in synth.single_point_failures[:6]]
    gaps.extend(w.title for w in synth.weaknesses if w.category == "capability")

    text = _render_commander(objectives, risks, opportunities, deadlines, gaps)
    truncated = False
    if len(text) > char_budget:
        text = text[: max(0, char_budget - 20)].rstrip() + "\n…[truncated]"
        truncated = True

    return CommanderBrief(
        observation_tick=bundle.observation_tick or synth.observation_tick,
        objectives=objectives,
        risks=risks,
        opportunities=opportunities,
        deadlines=deadlines,
        capability_gaps=gaps[:8],
        kb_reference_ids=list(kb_reference_ids or []),
        char_budget=char_budget,
        char_used=len(text),
        truncated=truncated,
        degraded=bool(synth.degraded_domains),
        text=text,
        notes=[
            "Semantic objectives only — no RIMAPI writes / ActionIntent from this package.",
            "Map references use candidate_id / project_id only.",
        ],
        provenance=FieldProvenance.DERIVED,
    )


def build_needle_compact_brief(
    bundle: IntelligenceBundle | None,
    *,
    synthesis: StrategicSynthesis | None = None,
    commander: CommanderBrief | None = None,
    char_budget: int = DEFAULT_NEEDLE_BRIEF_CHARS,
) -> NeedleCompactBrief:
    """K301–K303 Needle compact context — not full dossiers."""
    if bundle is None:
        text = "objective=unknown; blockers=intel_missing"
        return NeedleCompactBrief(
            degraded=True,
            text=text,
            char_budget=char_budget,
            char_used=len(text),
            blockers=["intel_missing"],
        )

    synth = synthesis or synthesize(bundle)
    objective = None
    if commander and commander.objectives:
        objective = commander.objectives[0].title
    elif synth.threats:
        objective = synth.threats[0].title
    elif synth.opportunities:
        objective = synth.opportunities[0].title

    deltas = list(bundle.recent_delta_labels)[:6]
    blockers = [w.title for w in synth.weaknesses[:4]]
    blockers.extend(t.title for t in synth.threats[:3])
    blockers.extend(b.title for b in synth.bottlenecks[:3])
    blockers = _uniq(blockers)[:8]

    candidate_actions: list[str] = []
    if commander:
        for obj in commander.objectives[:4]:
            candidate_actions.append(f"pursue:{obj.objective_id}")
    for item in synth.opportunities[:4]:
        candidate_actions.append(f"consider:{item.category}")

    capability_summary: list[str] = []
    if bundle.human_capital is not None:
        matrix = bundle.human_capital.capability_matrix
        for entry in matrix.roles:
            if entry.coverage in {
                RoleCoverage.NONE,
                RoleCoverage.SINGLE_POINT_FAILURE,
                RoleCoverage.WEAK_BACKUP,
            }:
                capability_summary.append(f"{entry.role.value}={entry.coverage.value}")
            if len(capability_summary) >= 8:
                break

    near_term: list[str] = []
    if bundle.calendar is not None:
        for row in needle_near_term_deadlines(bundle.calendar)[:5]:
            near_term.append(str(row.get("label") or row.get("deadline_id") or row))

    outcomes = list(bundle.recent_outcome_labels)[:5]
    text = _render_needle(
        objective=objective,
        deltas=deltas,
        blockers=blockers,
        candidate_actions=candidate_actions,
        outcomes=outcomes,
        capability_summary=capability_summary,
        near_term=near_term,
    )
    truncated = False
    if len(text) > char_budget:
        text = text[: max(0, char_budget - 12)].rstrip() + "…"
        truncated = True

    return NeedleCompactBrief(
        observation_tick=bundle.observation_tick or synth.observation_tick,
        objective=objective,
        deltas=deltas,
        blockers=blockers,
        candidate_actions=candidate_actions,
        recent_outcomes=outcomes,
        capability_summary=capability_summary,
        near_term_deadlines=near_term,
        char_budget=char_budget,
        char_used=len(text),
        truncated=truncated,
        degraded=bool(synth.degraded_domains),
        text=text,
        provenance=FieldProvenance.DERIVED,
    )


def build_all_briefs(
    bundle: IntelligenceBundle | None,
    *,
    kb_reference_ids: list[str] | None = None,
) -> tuple[StrategicSynthesis, GrandStartupBrief, CommanderBrief, NeedleCompactBrief]:
    """Convenience: synthesize once, build all three briefs."""
    synth = synthesize(bundle) if bundle is not None else StrategicSynthesis(
        notes=["empty"],
        degraded_domains=["ALL"],
    )
    grand = build_grand_startup_brief(
        bundle, synthesis=synth, kb_reference_ids=kb_reference_ids
    )
    commander = build_commander_brief(
        bundle, synthesis=synth, kb_reference_ids=kb_reference_ids
    )
    needle = build_needle_compact_brief(bundle, synthesis=synth, commander=commander)
    return synth, grand, commander, needle


def _baseline_grand(*, char_budget: int, reason: str) -> GrandStartupBrief:
    section = BriefSection(
        section_id=BriefSectionId.CONSTRAINTS,
        title="CONSTRAINTS",
        lines=[
            "BASELINE_FALLBACK active — intelligence recon incomplete.",
            reason,
            "WORLD_FACTION_DATA=UNKNOWN until WorldDossier present.",
            "Do not invent DLC/ideology/quest rewards.",
            "Hold survival-first doctrine; no ActionIntent from this brief.",
        ],
    )
    text = section.text
    return GrandStartupBrief(
        sections=[section],
        char_budget=char_budget,
        char_used=len(text),
        degraded=True,
        baseline_fallback=True,
        text=text,
        notes=[reason, "baseline_grand_doctrine consumer should apply if needed"],
        provenance=FieldProvenance.UNKNOWN,
    )


def _grand_sections(
    bundle: IntelligenceBundle,
    synth: StrategicSynthesis,
    *,
    kb_reference_ids: list[str],
) -> list[BriefSection]:
    sections: list[BriefSection] = []

    game_lines: list[str] = []
    if bundle.world is not None:
        g = bundle.world.game
        game_lines = [
            f"day={g.current_day} season={g.season}",
            f"storyteller={g.storyteller} difficulty={g.difficulty}",
            f"rimworld={g.rimworld_version} tile={g.current_tile_id}",
            f"dlc_packages={len(g.dlc_package_ids)} (install ids only)",
        ]
    else:
        game_lines = ["GAME context UNKNOWN"]
    sections.append(BriefSection(section_id=BriefSectionId.GAME, title="GAME", lines=game_lines))

    world_lines = ["WORLD dossier missing"]
    if bundle.world is not None:
        w = bundle.world
        world_lines = [
            f"factions_status={w.factions_status.value}",
            f"quests_status={w.quests_status.value}",
            f"quest_posture={w.quest_posture_for_grand}",
            f"settlements_status={w.settlements_status.value}",
            f"data_gaps={len(w.data_gaps)}",
        ]
    sections.append(BriefSection(section_id=BriefSectionId.WORLD, title="WORLD", lines=world_lines))

    map_lines = ["LOCAL_MAP missing"]
    if bundle.local_map is not None:
        views = planner_candidate_views(bundle.local_map)[:5]
        map_lines = [
            f"fingerprint={bundle.local_map.fingerprint}",
            f"candidates={len(bundle.local_map.base_candidates)}",
            *[f"candidate={v.get('candidate_id')} reasons={v.get('reasons')}" for v in views],
        ]
    sections.append(BriefSection(section_id=BriefSectionId.MAP, title="MAP", lines=map_lines))

    res_lines = ["RESOURCES missing"]
    if bundle.resources is not None:
        res_lines = [
            f"{name}={summary.band.value}"
            for name, summary in list(bundle.resources.categories.items())[:8]
        ] or ["no categorized resources"]
        if bundle.resources.geothermal_status:
            res_lines.append(f"geothermal={bundle.resources.geothermal_status}")
    sections.append(
        BriefSection(section_id=BriefSectionId.RESOURCES, title="RESOURCES", lines=res_lines)
    )

    cap_lines = ["CAPABILITIES missing"]
    if bundle.human_capital is not None:
        matrix = bundle.human_capital.capability_matrix
        cap_lines = [
            f"pawns={matrix.pawn_count}",
            f"spf={[r.value for r in matrix.single_point_failures]}",
            f"missing={[r.value for r in matrix.missing_roles]}",
        ]
        for entry in matrix.roles:
            if entry.coverage != RoleCoverage.UNKNOWN:
                name = entry.primary_name or entry.primary_pawn_id
                cap_lines.append(
                    f"{entry.role.value}: {entry.coverage.value} primary={name}"
                )
            if len(cap_lines) > 14:
                break
    sections.append(
        BriefSection(section_id=BriefSectionId.CAPABILITIES, title="CAPABILITIES", lines=cap_lines)
    )

    dev_lines = ["no development plans"]
    if bundle.human_capital is not None and bundle.human_capital.development_plans:
        dev_lines = [
            f"{p.name or p.pawn_id}: primary={p.primary_role} secondary={p.secondary_role}"
            for p in bundle.human_capital.development_plans[:8]
        ]
    sections.append(
        BriefSection(
            section_id=BriefSectionId.PAWN_DEVELOPMENT,
            title="PAWN DEVELOPMENT",
            lines=dev_lines,
        )
    )

    eco_lines = ["ECONOMY missing"]
    if bundle.economy is not None:
        eco = bundle.economy
        eco_lines = [
            f"food_band={eco.food.food_band} days={eco.food.food_days.value}",
            f"medicine_band={eco.medical.reserve_band.value}",
            f"power_margin={eco.power.margin.value}",
            f"bottlenecks={len(eco.bottlenecks)}",
            f"wealth={eco.wealth.current.value} posture={eco.wealth_defense.posture.value}",
        ]
    sections.append(BriefSection(section_id=BriefSectionId.ECONOMY, title="ECONOMY", lines=eco_lines))

    cons_lines = ["CONSTRUCTION missing"]
    if bundle.construction is not None:
        view = planner_construction_view(bundle.construction)
        cons_lines = [
            f"phase={view.get('current_phase')}",
            f"must={len(view.get('must') or [])}",
            f"next={len(view.get('next') or [])}",
            f"later={len(view.get('later') or [])}",
            f"deferred={len(view.get('deferred') or [])}",
        ]
        for row in (view.get("must") or [])[:5]:
            cons_lines.append(
                f"MUST {row.get('project_id')} candidate={row.get('candidate_id')}"
            )
    sections.append(
        BriefSection(section_id=BriefSectionId.CONSTRUCTION, title="CONSTRUCTION", lines=cons_lines)
    )

    def_lines = ["DEFENSE missing"]
    if bundle.defense is not None:
        view = planner_defense_view(bundle.defense)
        def_lines = [
            f"progression={view.get('progression')}",
            f"combat_capable={view.get('combat_capable')}",
            f"hostiles={view.get('hostile_count')}",
            "CombatDirector owns runtime combat (FROZEN controller).",
        ]
    sections.append(BriefSection(section_id=BriefSectionId.DEFENSE, title="DEFENSE", lines=def_lines))

    faction_lines = ["factions UNKNOWN"]
    if bundle.world is not None:
        faction_lines = [
            f"{f.name or f.faction_id}: posture={f.posture.value}"
            for f in bundle.world.factions[:8]
        ] or [f"status={bundle.world.factions_status.value}"]
    sections.append(
        BriefSection(section_id=BriefSectionId.FACTIONS, title="FACTIONS", lines=faction_lines)
    )

    quest_lines = ["quests UNKNOWN"]
    if bundle.world is not None:
        quest_lines = [
            f"posture={bundle.world.quest_posture_for_grand}",
            *[f"opp={label}" for label in bundle.world.active_opportunity_labels[:6]],
        ]
    sections.append(BriefSection(section_id=BriefSectionId.QUESTS, title="QUESTS", lines=quest_lines))

    dlc_lines = ["DLC surfaces missing — treat detail as NOT_EXPOSED"]
    if bundle.dlc is not None:
        dlc_lines = [
            f"ideology={bundle.dlc.ideology.availability.value} "
            f"posture={bundle.dlc.ideology.progression_posture.value}",
            f"royalty={bundle.dlc.royalty.availability.value} "
            f"posture={bundle.dlc.royalty.progression_posture.value}",
            f"biotech={bundle.dlc.biotech.availability.value} "
            f"posture={bundle.dlc.biotech.progression_posture.value}",
            f"anomaly={bundle.dlc.anomaly.availability.value} "
            f"posture={bundle.dlc.anomaly.progression_posture.value}",
            "Never invent memes/titles/genes/rituals.",
        ]
    sections.append(BriefSection(section_id=BriefSectionId.DLC, title="DLC", lines=dlc_lines))

    cal_lines = ["calendar missing"]
    if bundle.calendar is not None:
        cal_lines = [
            f"season={bundle.calendar.growing.season.value}",
            f"deadlines={len(bundle.calendar.deadlines)}",
            "storyteller_prediction=FORBIDDEN",
        ]
    sections.append(
        BriefSection(section_id=BriefSectionId.CALENDAR, title="CALENDAR", lines=cal_lines)
    )

    sections.append(
        BriefSection(
            section_id=BriefSectionId.RISKS,
            title="RISKS",
            lines=[f"[{t.severity.value}] {t.title}" for t in synth.threats[:10]]
            or ["no evidenced threats"],
        )
    )
    sections.append(
        BriefSection(
            section_id=BriefSectionId.OPPORTUNITIES,
            title="OPPORTUNITIES",
            lines=[o.title for o in synth.opportunities[:10]] or ["no evidenced opportunities"],
        )
    )
    constraint_lines = [c.title for c in synth.hard_constraints[:8]]
    constraint_lines.extend(s.title for s in synth.single_point_failures[:6])
    constraint_lines.extend(f"Q: {q.question}" for q in synth.questions[:5])
    if synth.degraded_domains:
        constraint_lines.append(f"degraded_domains={synth.degraded_domains}")
    sections.append(
        BriefSection(
            section_id=BriefSectionId.CONSTRAINTS,
            title="CONSTRAINTS",
            lines=constraint_lines or ["no hard constraints evidenced"],
        )
    )
    sections.append(
        BriefSection(
            section_id=BriefSectionId.KB_REFERENCES,
            title="KB REFERENCES",
            lines=[f"card_id={cid}" for cid in kb_reference_ids[:12]]
            or ["lexical RAG SHADOW — no card ids injected yet"],
        )
    )
    return sections


def _fit_sections(
    sections: list[BriefSection],
    *,
    char_budget: int,
) -> tuple[list[BriefSection], list[BriefSectionId], str, int]:
    kept = list(sections)
    truncated: list[BriefSectionId] = []
    text = _render_sections(kept)
    if len(text) <= char_budget:
        return kept, truncated, text, len(text)

    droppable = {s.section_id: i for i, s in enumerate(kept)}
    for section_id in _GRAND_DROP_ORDER:
        if section_id not in droppable:
            continue
        # Recompute kept list after whole-section drop.
        kept = [s for s in kept if s.section_id != section_id]
        truncated.append(section_id)
        droppable = {s.section_id: i for i, s in enumerate(kept)}
        text = _render_sections(kept)
        if len(text) <= char_budget:
            return kept, truncated, text, len(text)

    # Still over: hard-trim text.
    text = text[: max(0, char_budget - 20)].rstrip() + "\n…[truncated]"
    return kept, truncated, text, len(text)


def _render_sections(sections: list[BriefSection]) -> str:
    return "\n\n".join(s.text for s in sections)


def _commander_objectives(
    bundle: IntelligenceBundle,
    synth: StrategicSynthesis,
) -> list[CommanderObjective]:
    objectives: list[CommanderObjective] = []
    idx = 0

    def _add(
        *,
        title: str,
        why: str,
        priority: str,
        role_class: str | None = None,
        prerequisites: list[str] | None = None,
        resources: list[str] | None = None,
        success: list[str] | None = None,
        abort: list[str] | None = None,
        candidates: list[str] | None = None,
        projects: list[str] | None = None,
        source_ids: list[str] | None = None,
    ) -> None:
        nonlocal idx
        idx += 1
        objectives.append(
            CommanderObjective(
                objective_id=f"cmd-{idx:02d}",
                title=title,
                why=why,
                priority=priority,
                prerequisites=prerequisites or [],
                resources=resources or [],
                role_class=role_class,
                success_criteria=success or [],
                abort_criteria=abort or ["colony survival threatened"],
                candidate_ids=candidates or [],
                project_ids=projects or [],
                source_item_ids=source_ids or [],
            )
        )

    for threat in synth.threats:
        if threat.severity in {SeverityBand.CRITICAL, SeverityBand.HIGH}:
            _add(
                title=f"Mitigate: {threat.title}",
                why="; ".join(threat.evidence[:3]) or threat.category,
                priority="P0" if threat.severity == SeverityBand.CRITICAL else "P1",
                role_class=_role_for_category(threat.category),
                success=[f"{threat.category} pressure reduced"],
                source_ids=[threat.item_id],
            )

    for spf in synth.single_point_failures[:3]:
        _add(
            title=f"Reduce SPF: {spf.title}",
            why="; ".join(spf.evidence[:3]),
            priority="P0",
            role_class=spf.source_refs[0] if spf.source_refs else "capability",
            success=["backup coverage exists or risk accepted in doctrine"],
            source_ids=[spf.item_id],
        )

    if bundle.construction is not None:
        view = planner_construction_view(bundle.construction)
        for row in (view.get("must") or [])[:4]:
            _add(
                title=f"Advance MUST project {row.get('label') or row.get('project_id')}",
                why="Construction portfolio MUST bucket",
                priority="P0",
                role_class="builder",
                projects=[str(row.get("project_id"))],
                candidates=[str(row["candidate_id"])] if row.get("candidate_id") else [],
                prerequisites=list(row.get("depends_on") or []),
                success=["project no longer MUST / unfinished backlog reduced"],
                abort=list(row.get("impossible_reasons") or []) or ["blocked by materials"],
            )

    for opp in synth.opportunities:
        if opp.category in {"recruitment", "quests", "map", "calendar"} and len(objectives) < 10:
            _add(
                title=opp.title,
                why="; ".join(opp.evidence[:3]) or opp.category,
                priority="P1" if opp.severity != SeverityBand.HIGH else "P0",
                role_class=_role_for_category(opp.category),
                candidates=[r for r in opp.source_refs if r.startswith("cand") or "candidate" in r][
                    :3
                ],
                source_ids=[opp.item_id],
                success=["opportunity evaluated; no auto-accept"],
            )

    if not objectives:
        _add(
            title="Hold survival posture",
            why="No high-severity synthesis items",
            priority="P2",
            success=["food/medicine/power not worsening"],
        )
    return objectives[:12]


def _role_for_category(category: str) -> str | None:
    mapping = {
        "food": "grower",
        "medical": "doctor",
        "capability": None,
        "defense": "ranged",
        "construction": "builder",
        "power": "builder",
        "recruitment": "social_warden",
        "wildlife": "hunter",
    }
    return mapping.get(category)


def _render_commander(
    objectives: list[CommanderObjective],
    risks: list[str],
    opportunities: list[str],
    deadlines: list[str],
    gaps: list[str],
) -> str:
    lines = ["## Commander ~48h", "### Objectives"]
    for obj in objectives:
        lines.append(
            f"- [{obj.priority}] {obj.objective_id} {obj.title} "
            f"(role={obj.role_class}; candidates={obj.candidate_ids}; projects={obj.project_ids})"
        )
        lines.append(f"  why: {obj.why}")
    if risks:
        lines.append("### Risks")
        lines.extend(f"- {r}" for r in risks)
    if opportunities:
        lines.append("### Opportunities")
        lines.extend(f"- {o}" for o in opportunities)
    if deadlines:
        lines.append("### Deadlines")
        lines.extend(f"- {d}" for d in deadlines)
    if gaps:
        lines.append("### Capability gaps")
        lines.extend(f"- {g}" for g in gaps)
    return "\n".join(lines)


def _render_needle(
    *,
    objective: str | None,
    deltas: list[str],
    blockers: list[str],
    candidate_actions: list[str],
    outcomes: list[str],
    capability_summary: list[str],
    near_term: list[str],
) -> str:
    parts = [
        f"objective={objective or 'none'}",
        "deltas=" + ",".join(deltas) if deltas else "deltas=none",
        "blockers=" + ",".join(blockers) if blockers else "blockers=none",
        "actions=" + ",".join(candidate_actions) if candidate_actions else "actions=none",
        "outcomes=" + ",".join(outcomes) if outcomes else "outcomes=none",
        "caps=" + ",".join(capability_summary) if capability_summary else "caps=none",
        "deadlines=" + ",".join(near_term) if near_term else "deadlines=none",
    ]
    return "; ".join(parts)


def _uniq(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


__all__ = [
    "build_all_briefs",
    "build_commander_brief",
    "build_grand_startup_brief",
    "build_needle_compact_brief",
]
