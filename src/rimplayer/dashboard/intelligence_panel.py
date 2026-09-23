"""Project intelligence SQLite into dashboard views (WAVE 4 / Agent L).

READ-ONLY. Never mutates RimWorld. Never exposes raw RIMAPI routes, arbitrary
JSON bodies, cell grids, or unrestricted DefName dumps to Needle/cloud.
UNKNOWN / NOT_EXPOSED stay labeled — never silent zero/healthy fill.
Blueprint placement remains outside this panel (controller mutation path only).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from rimplayer.dashboard.models import (
    CapabilityRoleView,
    ColonistStrategicCard,
    ConstructionBucketView,
    EvidenceGapView,
    IntelDomainCard,
    IntelligencePanel,
    IntelligenceSwotView,
    MapCandidateView,
    ProvenancedMetricView,
    QuestOpportunityView,
    RecruitmentNeedView,
    StrategicItemView,
    UpcomingDeadlineView,
    WorldFactionView,
)
from rimplayer.intelligence.store import IntelligenceStore

IntelStatus = Literal[
    "OK",
    "PARTIAL",
    "NO_DATA",
    "DEGRADED",
    "DATA_ERROR",
    "UNKNOWN",
]

_OVERVIEW_DOMAINS = (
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
)

_BANNED_KEYS = frozenset(
    {
        "cells",
        "grid",
        "walkable_grid",
        "fertility_grid",
        "terrain_grid",
        "cell_list",
        "raw_grid",
        "centroid_x",
        "centroid_z",
    }
)


def default_intelligence_db_path(ledger_db: Path) -> Path:
    """Sibling default until coordinator wires Settings.intelligence_db_path."""
    return ledger_db.resolve().parent / "intelligence.db"


def empty_intelligence_panel(
    *,
    status: IntelStatus = "NO_DATA",
    store_path: str | None = None,
    store_reachable: bool = False,
    note: str | None = None,
) -> IntelligencePanel:
    cards = [
        IntelDomainCard(
            domain=domain,
            status="NO_DATA" if status == "NO_DATA" else status,
            title=domain.title(),
            summary=_no_data_summary(domain, status),
            highlights=[],
            evidence_gaps=[],
            observation_tick=None,
            freshness_label="NO_DATA" if status == "NO_DATA" else "UNKNOWN",
            provenance_note="Intelligence store not loaded.",
        )
        for domain in _OVERVIEW_DOMAINS
    ]
    return IntelligencePanel(
        present=False,
        status=status,
        store_path=store_path,
        store_reachable=store_reachable,
        observation_tick=None,
        freshness_label="NO_DATA" if status == "NO_DATA" else "UNKNOWN",
        overview=cards,
        swot=IntelligenceSwotView(),
        capability_roles=[],
        recruitment_needs=[],
        colonist_cards=[],
        map_candidates=[],
        factions=[],
        quests=[],
        construction=ConstructionBucketView(),
        calendar_deadlines=[],
        evidence_gaps=[
            EvidenceGapView(
                gap_id="intel-store",
                domain="SYSTEM",
                label=note or "Intelligence SQLite not configured or empty.",
                status=status,
            )
        ],
        metrics=[],
        truth_note=note
        or "NO_DATA: intelligence.db has no rows for this run (not a healthy empty colony).",
        combat_frozen_note="Combat remains FROZEN — defense panel is analysis only.",
    )


def build_intelligence_panel(
    store_path: Path | None,
    *,
    run_id: str | None = None,
) -> IntelligencePanel:
    """Load compact intelligence views from IntelligenceStore (if present)."""
    if store_path is None:
        return empty_intelligence_panel(
            status="NO_DATA",
            note="NO_DATA: intelligence_db_path not configured.",
        )
    path = store_path.resolve()
    if not path.exists():
        return empty_intelligence_panel(
            status="NO_DATA",
            store_path=str(path),
            store_reachable=False,
            note=f"NO_DATA: intelligence store missing at {path}.",
        )
    try:
        store = IntelligenceStore(path)
    except Exception as exc:  # noqa: BLE001 — surface as DATA_ERROR, never invent
        return empty_intelligence_panel(
            status="DATA_ERROR",
            store_path=str(path),
            store_reachable=False,
            note=f"DATA_ERROR: cannot open intelligence store ({exc}).",
        )
    try:
        return _project_from_store(store, run_id=run_id, store_path=str(path))
    except Exception as exc:  # noqa: BLE001
        return empty_intelligence_panel(
            status="DATA_ERROR",
            store_path=str(path),
            store_reachable=True,
            note=f"DATA_ERROR: intelligence projection failed ({exc}).",
        )
    finally:
        store.close()


def _no_data_summary(domain: str, status: IntelStatus) -> str:
    if status == "DATA_ERROR":
        return f"{domain}: DATA_ERROR — do not treat empty as healthy."
    return f"{domain}: UNKNOWN / NO_DATA — not observed yet."


def _project_from_store(
    store: IntelligenceStore,
    *,
    run_id: str | None,
    store_path: str,
) -> IntelligencePanel:
    snapshots = store.latest_domain_snapshots(run_id=run_id)
    synthesis_row = store.latest_table_row("strategic_synthesis", run_id=run_id)
    capability_row = store.latest_table_row("capability_snapshots", run_id=run_id)
    world_row = store.latest_table_row("world_dossiers", run_id=run_id)
    construction_rows = store.latest_table_rows(
        "construction_projects", run_id=run_id, limit=40
    )
    pawn_plan_rows = store.latest_table_rows(
        "pawn_development_plans", run_id=run_id, limit=40
    )
    quest_rows = store.latest_table_rows("quest_evaluations", run_id=run_id, limit=20)
    map_rows = store.latest_table_rows("map_candidate_regions", run_id=run_id, limit=20)
    deltas = store.recent_deltas(limit=20)

    if not snapshots and synthesis_row is None and world_row is None and not construction_rows:
        return empty_intelligence_panel(
            status="NO_DATA",
            store_path=store_path,
            store_reachable=True,
            note="NO_DATA: intelligence store reachable but empty for this run.",
        )

    world = _summary(world_row) or _domain_summary(snapshots, "WORLD")
    local_map = _domain_summary(snapshots, "LOCAL_MAP") or _domain_summary(snapshots, "MAP")
    resources = _domain_summary(snapshots, "RESOURCES")
    economy = _domain_summary(snapshots, "ECONOMY")
    defense = _domain_summary(snapshots, "DEFENSE")
    construction = _domain_summary(snapshots, "CONSTRUCTION")
    human_capital = _domain_summary(snapshots, "HUMAN_CAPITAL")
    calendar = _domain_summary(snapshots, "CALENDAR")
    dlc = _domain_summary(snapshots, "DLC")
    wildlife = _domain_summary(snapshots, "WILDLIFE")
    synthesis = _summary(synthesis_row)

    capability = _summary(capability_row)
    if capability is None and isinstance(human_capital, dict):
        raw = human_capital.get("capability_matrix")
        capability = raw if isinstance(raw, dict) else None

    observation_tick = _max_tick(
        [
            _row_tick(synthesis_row),
            _row_tick(capability_row),
            _row_tick(world_row),
            *[meta.get("game_tick") for meta in snapshots.values()],
        ]
    )
    freshness = _freshness_label(observation_tick, snapshots)

    overview = _build_overview(
        world=world,
        local_map=local_map,
        resources=resources,
        economy=economy,
        defense=defense,
        construction=construction,
        human_capital=human_capital,
        capability=capability,
        calendar=calendar,
        dlc=dlc,
        wildlife=wildlife,
        synthesis=synthesis,
        snapshots=snapshots,
    )
    swot = _swot(synthesis)
    roles = _capability_roles(capability)
    recruitment = _recruitment(human_capital)
    colonist_cards = _colonist_cards(pawn_plan_rows, human_capital)
    map_candidates = _map_candidates(map_rows, local_map)
    factions = _factions(world)
    quests = _quests(world, quest_rows)
    construction_view = _construction_buckets(construction, construction_rows)
    deadlines = _calendar_deadlines(calendar)
    metrics = _economy_metrics(economy)
    gaps = _collect_gaps(overview, synthesis, world, dlc, calendar)
    if deltas:
        gaps.append(
            EvidenceGapView(
                gap_id="recent-deltas",
                domain="DELTAS",
                label=f"{len(deltas)} recent strategic delta(s) recorded (meaningful changes only).",
                status="OK",
            )
        )

    degraded = any(card.status in {"DEGRADED", "DATA_ERROR", "PARTIAL"} for card in overview)
    status: IntelStatus = "PARTIAL" if degraded else "OK"
    if any(card.status == "DATA_ERROR" for card in overview):
        status = "DATA_ERROR"
    present = True
    truth_note = (
        f"Intelligence freshness={freshness}; tick={observation_tick if observation_tick is not None else 'UNKNOWN'}. "
        "UNKNOWN/NOT_EXPOSED shown explicitly — zeros are not invented."
    )
    return IntelligencePanel(
        present=present,
        status=status,
        store_path=store_path,
        store_reachable=True,
        observation_tick=observation_tick,
        freshness_label=freshness,
        overview=overview,
        swot=swot,
        capability_roles=roles,
        recruitment_needs=recruitment,
        colonist_cards=colonist_cards,
        map_candidates=map_candidates,
        factions=factions,
        quests=quests,
        construction=construction_view,
        calendar_deadlines=deadlines,
        evidence_gaps=gaps,
        metrics=metrics,
        truth_note=truth_note,
        combat_frozen_note="Combat remains FROZEN — defense panel is analysis only.",
    )


def _summary(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    summary = row.get("summary")
    return summary if isinstance(summary, dict) else None


def _domain_summary(
    snapshots: dict[str, dict[str, Any]], domain: str
) -> dict[str, Any] | None:
    row = snapshots.get(domain)
    if row is None:
        return None
    summary = row.get("summary")
    return summary if isinstance(summary, dict) else None


def _row_tick(row: dict[str, Any] | None) -> int | None:
    if row is None:
        return None
    tick = row.get("game_tick")
    return int(tick) if isinstance(tick, int) else None


def _max_tick(values: list[Any]) -> int | None:
    ticks = [int(v) for v in values if isinstance(v, int)]
    return max(ticks) if ticks else None


def _freshness_label(
    observation_tick: int | None,
    snapshots: dict[str, dict[str, Any]],
) -> str:
    if observation_tick is None and not snapshots:
        return "NO_DATA"
    if observation_tick is None:
        return "UNKNOWN"
    return "OBSERVED"


def _status_from_availability(raw: object, *, default: str = "UNKNOWN") -> str:
    text = str(raw or default).upper()
    allowed = {
        "AVAILABLE",
        "PARTIAL",
        "NEEDS_PROBE",
        "NOT_EXPOSED",
        "DEFERRED",
        "UNKNOWN",
        "NO_DATA",
        "DEGRADED",
        "DATA_ERROR",
        "OK",
    }
    return text if text in allowed else "UNKNOWN"


def _build_overview(**kwargs: Any) -> list[IntelDomainCard]:
    world = kwargs["world"]
    local_map = kwargs["local_map"]
    resources = kwargs["resources"]
    economy = kwargs["economy"]
    defense = kwargs["defense"]
    construction = kwargs["construction"]
    human_capital = kwargs["human_capital"]
    capability = kwargs["capability"]
    calendar = kwargs["calendar"]
    dlc = kwargs["dlc"]
    wildlife = kwargs["wildlife"]
    synthesis = kwargs["synthesis"]
    snapshots: dict[str, dict[str, Any]] = kwargs["snapshots"]

    cards: list[IntelDomainCard] = []

    cards.append(
        _domain_card(
            "WORLD",
            present=world is not None,
            tick=_snap_tick(snapshots, "WORLD") or (world or {}).get("observation_tick"),
            highlights=_world_highlights(world),
            gaps=_list_str((world or {}).get("data_gaps")) if world else ["World dossier not persisted."],
            status=_status_from_availability(
                (world or {}).get("factions_status") if world else "NO_DATA",
                default="NO_DATA" if world is None else "PARTIAL",
            ),
            summary=_world_summary(world),
        )
    )
    cards.append(
        _domain_card(
            "MAP",
            present=local_map is not None or resources is not None,
            tick=_snap_tick(snapshots, "LOCAL_MAP") or _snap_tick(snapshots, "MAP"),
            highlights=_map_highlights(local_map, resources),
            gaps=_map_gaps(local_map),
            status="OK" if local_map else "NO_DATA",
            summary=_map_summary(local_map, resources),
        )
    )
    cards.append(
        _domain_card(
            "CAPABILITIES",
            present=capability is not None,
            tick=(capability or {}).get("observation_tick"),
            highlights=_capability_highlights(capability),
            gaps=_capability_gaps(capability),
            status="OK" if capability else "NO_DATA",
            summary=_capability_summary(capability),
        )
    )
    cards.append(
        _domain_card(
            "PAWNS",
            present=human_capital is not None,
            tick=(human_capital or {}).get("observation_tick"),
            highlights=_pawn_highlights(human_capital),
            gaps=[] if human_capital else ["Human-capital dossier not persisted."],
            status="OK" if human_capital else "NO_DATA",
            summary=(
                f"{len((human_capital or {}).get('development_plans') or [])} development plan(s)."
                if human_capital
                else "PAWNS: UNKNOWN — no human-capital snapshot."
            ),
        )
    )
    cards.append(
        _domain_card(
            "ECONOMY",
            present=economy is not None,
            tick=_snap_tick(snapshots, "ECONOMY"),
            highlights=_economy_highlights(economy),
            gaps=_economy_gaps(economy),
            status="OK" if economy else "NO_DATA",
            summary=_economy_summary(economy),
        )
    )
    cards.append(
        _domain_card(
            "CONSTRUCTION",
            present=construction is not None,
            tick=_snap_tick(snapshots, "CONSTRUCTION")
            or (construction or {}).get("observation_tick"),
            highlights=_construction_highlights(construction),
            gaps=_list_str((construction or {}).get("notes"))[:4] if construction else [
                "Construction master plan not persisted."
            ],
            status="DEGRADED" if (construction or {}).get("degraded") else ("OK" if construction else "NO_DATA"),
            summary=_construction_summary(construction),
        )
    )
    cards.append(
        _domain_card(
            "DEFENSE",
            present=defense is not None,
            tick=_snap_tick(snapshots, "DEFENSE") or (defense or {}).get("observation_tick"),
            highlights=_defense_highlights(defense),
            gaps=["Combat FROZEN — intelligence does not fight."]
            + (_list_str((defense or {}).get("notes"))[:2] if defense else ["Defense dossier missing."]),
            status="OK" if defense else "NO_DATA",
            summary=_defense_summary(defense),
        )
    )
    factions_status = _status_from_availability(
        (world or {}).get("factions_status") if world else "NO_DATA",
        default="NO_DATA",
    )
    cards.append(
        _domain_card(
            "FACTIONS",
            present=bool(world and (world.get("factions") or [])),
            tick=(world or {}).get("observation_tick"),
            highlights=_faction_highlights(world),
            gaps=["Faction goodwill/relation often NEEDS_PROBE until live GET."]
            if factions_status in {"NEEDS_PROBE", "NOT_EXPOSED", "UNKNOWN", "NO_DATA"}
            else [],
            status=factions_status,
            summary=f"Factions status={factions_status}.",
        )
    )
    quests_status = _status_from_availability(
        (world or {}).get("quests_status") if world else "NO_DATA",
        default="NO_DATA",
    )
    cards.append(
        _domain_card(
            "QUESTS",
            present=bool(world and ((world.get("quests_active") or []) or (world.get("quest_evaluations") or []))),
            tick=(world or {}).get("observation_tick"),
            highlights=_quest_highlights(world),
            gaps=["Quest rewards never invented; UNKNOWN when unobserved."],
            status=quests_status,
            summary=f"Quests status={quests_status}. Auto-accept forbidden.",
        )
    )
    dlc_status = _dlc_status(dlc)
    cards.append(
        _domain_card(
            "DLC",
            present=dlc is not None,
            tick=_snap_tick(snapshots, "DLC"),
            highlights=_dlc_highlights(dlc),
            gaps=["Ideology/Royalty/Biotech/Anomaly detail often NOT_EXPOSED."]
            if dlc_status != "AVAILABLE"
            else [],
            status=dlc_status,
            summary=_dlc_summary(dlc),
        )
    )
    cards.append(
        _domain_card(
            "RISKS",
            present=synthesis is not None,
            tick=(synthesis or {}).get("observation_tick"),
            highlights=_item_titles(synthesis, "threats")
            + _item_titles(synthesis, "weaknesses")
            + _item_titles(synthesis, "single_point_failures"),
            gaps=_question_gaps(synthesis),
            status="OK" if synthesis else "NO_DATA",
            summary=_risks_summary(synthesis, wildlife),
        )
    )
    cards.append(
        _domain_card(
            "OPPORTUNITIES",
            present=synthesis is not None,
            tick=(synthesis or {}).get("observation_tick"),
            highlights=_item_titles(synthesis, "opportunities")
            + _item_titles(synthesis, "strengths"),
            gaps=[],
            status="OK" if synthesis else "NO_DATA",
            summary=_opportunities_summary(synthesis),
        )
    )
    # Calendar surfaces under evidence + dedicated panel; include as CAPABILITIES adjunct note via METRICS missing.
    _ = calendar
    return cards


def _domain_card(
    domain: str,
    *,
    present: bool,
    tick: Any,
    highlights: list[str],
    gaps: list[str],
    status: str,
    summary: str,
) -> IntelDomainCard:
    obs = int(tick) if isinstance(tick, int) else None
    if not present and status not in {"DATA_ERROR", "DEGRADED"}:
        status = "NO_DATA"
    return IntelDomainCard(
        domain=domain,
        status=status,  # type: ignore[arg-type]
        title=domain.replace("_", " ").title(),
        summary=summary,
        highlights=[h for h in highlights if h][:8],
        evidence_gaps=[g for g in gaps if g][:8],
        observation_tick=obs,
        freshness_label="OBSERVED" if obs is not None else ("NO_DATA" if not present else "UNKNOWN"),
        provenance_note=None if present else "Missing dossier — not a zeroed healthy default.",
    )


def _snap_tick(snapshots: dict[str, dict[str, Any]], domain: str) -> int | None:
    row = snapshots.get(domain)
    if row is None:
        return None
    tick = row.get("game_tick")
    return int(tick) if isinstance(tick, int) else None


def _list_str(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if item is not None][:12]


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _world_summary(world: dict[str, Any] | None) -> str:
    if world is None:
        return "WORLD: UNKNOWN — dossier not persisted."
    game = _as_dict(world.get("game"))
    day = game.get("current_day")
    season = game.get("season")
    parts = [
        f"day={day if day is not None else 'UNKNOWN'}",
        f"season={season or 'UNKNOWN'}",
        f"factions={_status_from_availability(world.get('factions_status'))}",
    ]
    return "World · " + " · ".join(parts)


def _world_highlights(world: dict[str, Any] | None) -> list[str]:
    if not world:
        return []
    out: list[str] = []
    if world.get("quest_posture_for_grand"):
        out.append(f"Quest posture: {world['quest_posture_for_grand']}")
    for label in _list_str(world.get("active_opportunity_labels"))[:3]:
        out.append(label)
    return out


def _map_summary(
    local_map: dict[str, Any] | None, resources: dict[str, Any] | None
) -> str:
    if local_map is None and resources is None:
        return "MAP: UNKNOWN — no local map / resource snapshot."
    candidates: list[Any] = []
    if local_map:
        raw = local_map.get("base_candidates") or []
        candidates = raw if isinstance(raw, list) else []
    n = len(candidates)
    choke = local_map.get("chokepoint_count") if local_map else None
    return (
        f"Map candidates={n} · chokepoints="
        f"{choke if isinstance(choke, int) else 'UNKNOWN'} · cell grids omitted."
    )


def _map_highlights(
    local_map: dict[str, Any] | None, resources: dict[str, Any] | None
) -> list[str]:
    out: list[str] = []
    if local_map:
        for cand in (local_map.get("base_candidates") or [])[:4]:
            if isinstance(cand, dict) and cand.get("candidate_id"):
                out.append(f"Candidate {cand['candidate_id']}")
        if local_map.get("fingerprint"):
            out.append(f"Fingerprint {str(local_map['fingerprint'])[:12]}…")
    if resources:
        bands = resources.get("bands") or resources.get("resource_bands")
        if isinstance(bands, dict):
            for key, val in list(bands.items())[:4]:
                out.append(f"{key}={val}")
        notes = _list_str(resources.get("notes"))[:2]
        out.extend(notes)
    return out


def _map_gaps(local_map: dict[str, Any] | None) -> list[str]:
    if local_map is None:
        return ["Local map dossier not persisted."]
    gaps = [
        str(local_map.get("roof_topology_note") or ""),
        str(local_map.get("buildability_note") or ""),
    ]
    return [g for g in gaps if g][:4]


def _capability_summary(capability: dict[str, Any] | None) -> str:
    if capability is None:
        return "CAPABILITIES: UNKNOWN — matrix not persisted."
    spf = capability.get("single_point_failures") or []
    missing = capability.get("missing_roles") or []
    return (
        f"SPF={len(spf) if isinstance(spf, list) else 'UNKNOWN'} · "
        f"missing={len(missing) if isinstance(missing, list) else 'UNKNOWN'} · "
        f"pawns={capability.get('pawn_count') if capability.get('pawn_count') is not None else 'UNKNOWN'}"
    )


def _capability_highlights(capability: dict[str, Any] | None) -> list[str]:
    if not capability:
        return []
    out: list[str] = []
    for role in capability.get("single_point_failures") or []:
        out.append(f"SPF:{role}")
    for role in capability.get("missing_roles") or []:
        out.append(f"MISSING:{role}")
    return out[:8]


def _capability_gaps(capability: dict[str, Any] | None) -> list[str]:
    if capability is None:
        return ["Capability matrix not persisted."]
    return _list_str(capability.get("notes"))[:4]


def _pawn_highlights(human_capital: dict[str, Any] | None) -> list[str]:
    if not human_capital:
        return []
    out: list[str] = []
    for plan in (human_capital.get("development_plans") or [])[:4]:
        if not isinstance(plan, dict):
            continue
        name = plan.get("name") or f"pawn:{plan.get('pawn_id')}"
        primary = plan.get("primary_role") or "UNKNOWN"
        out.append(f"{name} → {primary}")
    return out


def _economy_summary(economy: dict[str, Any] | None) -> str:
    if economy is None:
        return "ECONOMY: UNKNOWN — dossier not persisted."
    food = _as_dict(economy.get("food"))
    band = food.get("reserve_band") or food.get("food_band") or "UNKNOWN"
    days = _provenanced_value(food.get("food_days"))
    days_label = "UNKNOWN" if days is None else str(days)
    return f"Food reserve={band} · food_days={days_label} (null stays UNKNOWN, never coerced to 0)."


def _economy_highlights(economy: dict[str, Any] | None) -> list[str]:
    if not economy:
        return []
    out: list[str] = []
    for key in ("food", "medicine", "power", "wealth"):
        slice_ = economy.get(key)
        if isinstance(slice_, dict):
            band = slice_.get("reserve_band") or slice_.get("posture") or slice_.get("band")
            if band:
                out.append(f"{key}:{band}")
    for item in economy.get("bottlenecks") or []:
        if isinstance(item, dict):
            out.append(str(item.get("kind") or item.get("label") or "bottleneck"))
        elif item:
            out.append(str(item))
    return out[:8]


def _economy_gaps(economy: dict[str, Any] | None) -> list[str]:
    if economy is None:
        return ["Economy dossier not persisted."]
    return _list_str(economy.get("notes"))[:4]


def _construction_summary(construction: dict[str, Any] | None) -> str:
    if construction is None:
        return "CONSTRUCTION: UNKNOWN — master plan not persisted."
    phase = construction.get("current_phase") or "UNKNOWN"
    portfolio = _as_dict(construction.get("portfolio"))
    must = portfolio.get("must") or []
    return f"Phase={phase} · MUST={len(must) if isinstance(must, list) else 'UNKNOWN'}"


def _construction_highlights(construction: dict[str, Any] | None) -> list[str]:
    if not construction:
        return []
    portfolio = _as_dict(construction.get("portfolio"))
    out: list[str] = []
    for bucket in ("must", "next", "later", "deferred"):
        ids = portfolio.get(bucket) or []
        if isinstance(ids, list) and ids:
            out.append(f"{bucket.upper()}: {', '.join(str(i) for i in ids[:3])}")
    return out


def _defense_summary(defense: dict[str, Any] | None) -> str:
    if defense is None:
        return "DEFENSE: UNKNOWN — dossier not persisted."
    prog = defense.get("progression") or "UNKNOWN"
    hostiles = _provenanced_value(_as_dict(defense.get("hostile_count")))
    capable = _provenanced_value(_as_dict(defense.get("combat_capable_count")))
    return (
        f"Progression={prog} · hostiles={hostiles if hostiles is not None else 'UNKNOWN'} · "
        f"fighters={capable if capable is not None else 'UNKNOWN'}"
    )


def _defense_highlights(defense: dict[str, Any] | None) -> list[str]:
    if not defense:
        return []
    out: list[str] = []
    geom = _as_dict(defense.get("geometry"))
    if geom.get("raid_path_claim"):
        out.append(f"Raid paths: {geom['raid_path_claim']}")
    fire = _as_dict(defense.get("fire_safety"))
    if fire.get("fire_spread_map_status"):
        out.append(f"Fire map: {fire['fire_spread_map_status']}")
    return out


def _faction_highlights(world: dict[str, Any] | None) -> list[str]:
    if not world:
        return []
    out: list[str] = []
    for fac in (world.get("factions") or [])[:5]:
        if not isinstance(fac, dict):
            continue
        name = fac.get("name") or fac.get("faction_id") or "faction"
        posture = fac.get("posture") or fac.get("relation") or "UNKNOWN"
        out.append(f"{name}:{posture}")
    return out


def _quest_highlights(world: dict[str, Any] | None) -> list[str]:
    if not world:
        return []
    out: list[str] = []
    for q in (world.get("quests_active") or [])[:4]:
        if isinstance(q, dict):
            out.append(str(q.get("compact_label") or q.get("title") or q.get("quest_id") or "quest"))
    for ev in (world.get("quest_evaluations") or [])[:3]:
        if isinstance(ev, dict):
            out.append(f"{ev.get('quest_id')}:{ev.get('band') or 'UNKNOWN'}")
    return out


def _dlc_status(dlc: dict[str, Any] | None) -> str:
    if dlc is None:
        return "NO_DATA"
    # Prefer explicit availability enums on nested surfaces.
    for key in ("ideology_status", "royalty_status", "biotech_status", "anomaly_status"):
        if key in dlc:
            return _status_from_availability(dlc.get(key), default="NOT_EXPOSED")
    surfaces = dlc.get("surfaces") or dlc.get("install_status") or dlc.get("dlcs")
    if isinstance(surfaces, list) and surfaces:
        return "PARTIAL"
    return "NOT_EXPOSED"


def _dlc_summary(dlc: dict[str, Any] | None) -> str:
    if dlc is None:
        return "DLC: UNKNOWN — surfaces not persisted."
    posture = dlc.get("progression_posture") or "DEFER"
    return f"DLC detail mostly NOT_EXPOSED · posture={posture}."


def _dlc_highlights(dlc: dict[str, Any] | None) -> list[str]:
    if not dlc:
        return []
    out: list[str] = []
    for item in dlc.get("install_status") or dlc.get("dlcs") or []:
        if isinstance(item, dict):
            name = item.get("dlc") or item.get("package_id") or "dlc"
            installed = item.get("installed")
            avail = item.get("availability") or "UNKNOWN"
            if installed is True:
                out.append(f"{name}:installed/{avail}")
            elif installed is False:
                out.append(f"{name}:not_installed")
            else:
                out.append(f"{name}:{avail}")
    return out[:6]


def _item_titles(synthesis: dict[str, Any] | None, key: str) -> list[str]:
    if not synthesis:
        return []
    out: list[str] = []
    for item in synthesis.get(key) or []:
        if isinstance(item, dict) and item.get("title"):
            out.append(str(item["title"]))
    return out[:6]


def _question_gaps(synthesis: dict[str, Any] | None) -> list[str]:
    if not synthesis:
        return ["Strategic synthesis not persisted."]
    out: list[str] = []
    for q in synthesis.get("questions") or []:
        if isinstance(q, dict):
            out.append(str(q.get("question") or q.get("evidence_gap") or ""))
    out.extend(_list_str(synthesis.get("degraded_domains")))
    return [x for x in out if x][:8]


def _risks_summary(
    synthesis: dict[str, Any] | None, wildlife: dict[str, Any] | None
) -> str:
    if synthesis is None:
        return "RISKS: UNKNOWN — synthesis missing."
    n = len(synthesis.get("threats") or []) + len(synthesis.get("single_point_failures") or [])
    wild = ""
    if wildlife:
        wild = f" · wildlife notes={len(_list_str(wildlife.get('notes')))}"
    return f"{n} risk item(s) from evidence{wild}."


def _opportunities_summary(synthesis: dict[str, Any] | None) -> str:
    if synthesis is None:
        return "OPPORTUNITIES: UNKNOWN — synthesis missing."
    n = len(synthesis.get("opportunities") or [])
    return f"{n} opportunity item(s) from evidence."


def _swot(synthesis: dict[str, Any] | None) -> IntelligenceSwotView:
    if synthesis is None:
        return IntelligenceSwotView(
            present=False,
            note="Strategic synthesis not available — SWOT stays UNKNOWN.",
        )
    return IntelligenceSwotView(
        present=True,
        strengths=_items(synthesis.get("strengths")),
        weaknesses=_items(synthesis.get("weaknesses")),
        opportunities=_items(synthesis.get("opportunities")),
        threats=_items(synthesis.get("threats")),
        hard_constraints=_items(synthesis.get("hard_constraints")),
        single_point_failures=_items(synthesis.get("single_point_failures")),
        bottlenecks=_items(synthesis.get("bottlenecks")),
        note="; ".join(_list_str(synthesis.get("notes"))[:2]) or None,
    )


def _items(raw: object) -> list[StrategicItemView]:
    if not isinstance(raw, list):
        return []
    out: list[StrategicItemView] = []
    for item in raw[:12]:
        if not isinstance(item, dict):
            continue
        out.append(
            StrategicItemView(
                item_id=str(item.get("item_id") or item.get("title") or "item"),
                kind=str(item.get("kind") or "UNKNOWN"),
                category=str(item.get("category") or "unspecified"),
                severity=str(item.get("severity") or "UNKNOWN"),
                title=str(item.get("title") or "Untitled"),
                evidence=_list_str(item.get("evidence"))[:4],
                provenance=str(item.get("provenance") or "DERIVED"),
            )
        )
    return out


def _capability_roles(capability: dict[str, Any] | None) -> list[CapabilityRoleView]:
    if not capability:
        return []
    out: list[CapabilityRoleView] = []
    for entry in capability.get("roles") or []:
        if not isinstance(entry, dict):
            continue
        capable = entry.get("capable_count")
        # Honest UNKNOWN: if coverage UNKNOWN and capable_count missing, keep null.
        coverage = str(entry.get("coverage") or "UNKNOWN")
        capable_out: int | None
        if isinstance(capable, int):
            capable_out = capable
        else:
            capable_out = None
        out.append(
            CapabilityRoleView(
                role=str(entry.get("role") or "UNKNOWN"),
                coverage=coverage,
                primary_name=str(entry["primary_name"]) if entry.get("primary_name") else None,
                primary_pawn_id=entry.get("primary_pawn_id")
                if isinstance(entry.get("primary_pawn_id"), int)
                else None,
                capable_count=capable_out,
                fragility=entry.get("fragility")
                if isinstance(entry.get("fragility"), int | float)
                else None,
                notes=_list_str(entry.get("notes"))[:3],
            )
        )
    return out


def _recruitment(human_capital: dict[str, Any] | None) -> list[RecruitmentNeedView]:
    if not human_capital:
        return []
    needs_block = human_capital.get("recruitment_needs")
    needs = needs_block.get("needs") if isinstance(needs_block, dict) else needs_block
    if not isinstance(needs, list):
        return []
    out: list[RecruitmentNeedView] = []
    for need in needs[:20]:
        if not isinstance(need, dict):
            continue
        out.append(
            RecruitmentNeedView(
                role=str(need.get("role") or "UNKNOWN"),
                priority=str(need.get("priority") or "P2"),
                coverage=str(need.get("coverage") or "UNKNOWN"),
                reason_codes=_list_str(need.get("reason_codes"))[:4],
            )
        )
    return out


def _colonist_cards(
    pawn_plan_rows: list[dict[str, Any]],
    human_capital: dict[str, Any] | None,
) -> list[ColonistStrategicCard]:
    plans: list[dict[str, Any]] = []
    for row in pawn_plan_rows:
        summary = row.get("summary")
        if isinstance(summary, dict):
            plans.append(summary)
    if not plans and human_capital:
        for plan in human_capital.get("development_plans") or []:
            if isinstance(plan, dict):
                plans.append(plan)
    out: list[ColonistStrategicCard] = []
    for plan in plans[:24]:
        pawn_id = plan.get("pawn_id")
        if not isinstance(pawn_id, int):
            continue
        secondary = plan.get("secondary_role")
        backups = plan.get("backup_roles") or []
        out.append(
            ColonistStrategicCard(
                pawn_id=pawn_id,
                name=str(plan["name"]) if plan.get("name") else None,
                primary_role=str(plan["primary_role"]) if plan.get("primary_role") else None,
                secondary_role=str(secondary) if secondary else None,
                backup_roles=[str(r) for r in backups][:4] if isinstance(backups, list) else [],
                development_targets=_list_str(plan.get("development_targets"))[:4],
                avoid_roles=[str(r) for r in (plan.get("avoid_roles") or [])][:4],
                equipment_risk_posture=str(plan["equipment_risk_posture"])
                if plan.get("equipment_risk_posture")
                else "UNKNOWN",
                reason_codes=_list_str(plan.get("reason_codes"))[:4],
            )
        )
    return out


def _map_candidates(
    map_rows: list[dict[str, Any]],
    local_map: dict[str, Any] | None,
) -> list[MapCandidateView]:
    raw: list[dict[str, Any]] = []
    for row in map_rows:
        summary = row.get("summary")
        if isinstance(summary, dict):
            raw.append(summary)
    if not raw and local_map:
        for cand in local_map.get("base_candidates") or []:
            if isinstance(cand, dict):
                raw.append(cand)
    out: list[MapCandidateView] = []
    for cand in raw[:12]:
        candidate_id = str(cand.get("candidate_id") or "")
        if not candidate_id:
            continue
        # Strip coordinates / grids — dashboard operators get IDs + scores only.
        cleaned = {k: v for k, v in cand.items() if k not in _BANNED_KEYS}
        out.append(
            MapCandidateView(
                candidate_id=candidate_id,
                buildable_score=_optional_float(cleaned.get("buildable_score")),
                fertility_score=_optional_float(cleaned.get("fertility_score")),
                defense_score=_optional_float(cleaned.get("defense_score")),
                reasons=_list_str(cleaned.get("reasons"))[:4],
                risks=_list_str(cleaned.get("risks"))[:4],
            )
        )
    return out


def _factions(world: dict[str, Any] | None) -> list[WorldFactionView]:
    if not world:
        return []
    out: list[WorldFactionView] = []
    for fac in (world.get("factions") or [])[:16]:
        if not isinstance(fac, dict):
            continue
        goodwill = fac.get("goodwill")
        out.append(
            WorldFactionView(
                faction_id=str(fac["faction_id"]) if fac.get("faction_id") else None,
                name=str(fac["name"]) if fac.get("name") else None,
                posture=str(fac.get("posture") or fac.get("relation") or "UNKNOWN"),
                goodwill=int(goodwill) if isinstance(goodwill, int) else None,
                trade_relevant=fac.get("trade_relevant")
                if isinstance(fac.get("trade_relevant"), bool)
                else None,
                notes=_list_str(fac.get("strategic_notes"))[:3],
            )
        )
    return out


def _quests(
    world: dict[str, Any] | None, quest_rows: list[dict[str, Any]]
) -> list[QuestOpportunityView]:
    out: list[QuestOpportunityView] = []
    evals: list[dict[str, Any]] = []
    if world:
        for ev in world.get("quest_evaluations") or []:
            if isinstance(ev, dict):
                evals.append(ev)
        for q in world.get("quests_active") or []:
            if isinstance(q, dict):
                out.append(
                    QuestOpportunityView(
                        quest_id=str(q["quest_id"]) if q.get("quest_id") else None,
                        label=str(q.get("compact_label") or q.get("title") or "quest"),
                        band="UNKNOWN",
                        status=str(q.get("status") or "UNKNOWN"),
                        reasons=[],
                        auto_accept_forbidden=True,
                    )
                )
    for row in quest_rows:
        summary = row.get("summary")
        if isinstance(summary, dict):
            evals.append(summary)
    # Merge evaluations onto existing or append.
    by_id = {q.quest_id: q for q in out if q.quest_id}
    for ev in evals:
        qid = str(ev["quest_id"]) if ev.get("quest_id") else None
        band = str(ev.get("band") or "UNKNOWN")
        reasons = _list_str(ev.get("reasons"))[:4]
        if qid and qid in by_id:
            existing = by_id[qid]
            by_id[qid] = existing.model_copy(
                update={"band": band, "reasons": reasons or existing.reasons}
            )
        else:
            view = QuestOpportunityView(
                quest_id=qid,
                label=qid or "quest",
                band=band,
                status="EVALUATED",
                reasons=reasons,
                auto_accept_forbidden=bool(ev.get("auto_accept_forbidden", True)),
            )
            out.append(view)
            if qid:
                by_id[qid] = view
    return list(by_id.values()) if by_id else out[:12]


def _construction_buckets(
    construction: dict[str, Any] | None,
    construction_rows: list[dict[str, Any]],
) -> ConstructionBucketView:
    portfolio = _as_dict(construction.get("portfolio") if construction else None)
    labels: dict[str, str] = {}
    for row in construction_rows:
        summary = row.get("summary")
        if isinstance(summary, dict) and summary.get("project_id"):
            labels[str(summary["project_id"])] = str(
                summary.get("label") or summary["project_id"]
            )
    if construction and isinstance(construction.get("projects"), list):
        for proj in construction["projects"]:
            if isinstance(proj, dict) and proj.get("project_id"):
                labels[str(proj["project_id"])] = str(proj.get("label") or proj["project_id"])

    def _bucket(key: str) -> list[str]:
        ids = portfolio.get(key) or []
        if not isinstance(ids, list):
            return []
        return [labels.get(str(i), str(i)) for i in ids[:12]]

    phase = (
        str(construction.get("current_phase"))
        if isinstance(construction, dict) and construction.get("current_phase")
        else "UNKNOWN"
    )
    return ConstructionBucketView(
        phase=phase,
        must=_bucket("must"),
        next=_bucket("next"),
        later=_bucket("later"),
        deferred=_bucket("deferred"),
        material_note=str(portfolio["material_constraint"])
        if portfolio.get("material_constraint")
        else None,
        labor_note=str(portfolio["labor_constraint"])
        if portfolio.get("labor_constraint")
        else None,
        note=(
            "Project IDs only — blueprints stay on the controller mutation path. "
            "Missing plan → UNKNOWN, not empty MUST."
            if construction is None
            else None
        ),
    )


def _calendar_deadlines(calendar: dict[str, Any] | None) -> list[UpcomingDeadlineView]:
    if not calendar:
        return []
    out: list[UpcomingDeadlineView] = []
    for item in calendar.get("deadlines") or []:
        if not isinstance(item, dict):
            continue
        days = item.get("days_estimate")
        out.append(
            UpcomingDeadlineView(
                deadline_id=str(item.get("deadline_id") or item.get("label") or "deadline"),
                kind=str(item.get("kind") or "OTHER"),
                label=str(item.get("label") or "Deadline"),
                severity=str(item.get("severity") or "UNKNOWN"),
                horizon=str(item.get("horizon") or "UNKNOWN"),
                days_estimate=float(days) if isinstance(days, int | float) else None,
                needle_near_term=bool(item.get("needle_near_term")),
                status=str(item.get("status") or "PARTIAL"),
            )
        )
    # Surface ritual NOT_EXPOSED honestly when present.
    ritual = calendar.get("ritual_calendar_status")
    if ritual and str(ritual).upper() == "NOT_EXPOSED":
        out.append(
            UpcomingDeadlineView(
                deadline_id="ritual-calendar",
                kind="RITUAL",
                label="Ritual calendar",
                severity="UNKNOWN",
                horizon="UNKNOWN",
                days_estimate=None,
                needle_near_term=False,
                status="NOT_EXPOSED",
            )
        )
    return out[:16]


def _economy_metrics(economy: dict[str, Any] | None) -> list[ProvenancedMetricView]:
    if not economy:
        return [
            ProvenancedMetricView(
                key="food_days",
                label="Food days",
                display="UNKNOWN",
                numeric_value=None,
                band="UNKNOWN",
                provenance="UNKNOWN",
            )
        ]
    out: list[ProvenancedMetricView] = []
    food = _as_dict(economy.get("food"))
    days = _provenanced_value(food.get("food_days"))
    prov = _provenanced_provenance(food.get("food_days"))
    out.append(
        ProvenancedMetricView(
            key="food_days",
            label="Food days",
            display="UNKNOWN" if days is None else str(days),
            numeric_value=float(days) if isinstance(days, int | float) else None,
            band=str(food.get("reserve_band") or food.get("food_band") or "UNKNOWN"),
            provenance=prov,
        )
    )
    med = _as_dict(economy.get("medicine"))
    med_val = _provenanced_value(med.get("medicine"))
    out.append(
        ProvenancedMetricView(
            key="medicine",
            label="Medicine",
            display="UNKNOWN" if med_val is None else str(med_val),
            numeric_value=float(med_val) if isinstance(med_val, int | float) else None,
            band=str(med.get("reserve_band") or "UNKNOWN"),
            provenance=_provenanced_provenance(med.get("medicine")),
        )
    )
    power = _as_dict(economy.get("power"))
    margin = _provenanced_value(power.get("margin"))
    out.append(
        ProvenancedMetricView(
            key="power_margin",
            label="Power margin",
            display="UNKNOWN" if margin is None else str(margin),
            numeric_value=float(margin) if isinstance(margin, int | float) else None,
            band="UNKNOWN",
            provenance=_provenanced_provenance(power.get("margin")),
        )
    )
    return out


def _collect_gaps(
    overview: list[IntelDomainCard],
    synthesis: dict[str, Any] | None,
    world: dict[str, Any] | None,
    dlc: dict[str, Any] | None,
    calendar: dict[str, Any] | None,
) -> list[EvidenceGapView]:
    gaps: list[EvidenceGapView] = []
    for card in overview:
        for i, text in enumerate(card.evidence_gaps[:3]):
            gaps.append(
                EvidenceGapView(
                    gap_id=f"{card.domain.lower()}-{i}",
                    domain=card.domain,
                    label=text,
                    status=card.status,
                )
            )
    for q in _question_gaps(synthesis)[:6]:
        gaps.append(
            EvidenceGapView(
                gap_id=f"synth-{len(gaps)}",
                domain="SYNTHESIS",
                label=q,
                status="PARTIAL",
            )
        )
    if world and world.get("diplomacy_status"):
        gaps.append(
            EvidenceGapView(
                gap_id="diplomacy",
                domain="FACTIONS",
                label=f"Diplomacy status={world['diplomacy_status']}",
                status=_status_from_availability(world.get("diplomacy_status")),
            )
        )
    if dlc is None:
        gaps.append(
            EvidenceGapView(
                gap_id="dlc-missing",
                domain="DLC",
                label="DLC surfaces not persisted (treat as NOT_EXPOSED).",
                status="NOT_EXPOSED",
            )
        )
    if calendar and calendar.get("storyteller_prediction") == "FORBIDDEN":
        gaps.append(
            EvidenceGapView(
                gap_id="storyteller",
                domain="CALENDAR",
                label="Storyteller prediction forbidden — no invented raid timing.",
                status="NOT_EXPOSED",
            )
        )
    # Dedup by label
    seen: set[str] = set()
    unique: list[EvidenceGapView] = []
    for gap in gaps:
        if gap.label in seen:
            continue
        seen.add(gap.label)
        unique.append(gap)
    return unique[:24]


def _provenanced_value(raw: object) -> float | int | None:
    if raw is None:
        return None
    if isinstance(raw, int | float) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, dict):
        value = raw.get("value")
        if isinstance(value, int | float) and not isinstance(value, bool):
            return value
        return None
    return None


def _provenanced_provenance(raw: object) -> str:
    if isinstance(raw, dict):
        return str(raw.get("provenance") or "UNKNOWN")
    if raw is None:
        return "UNKNOWN"
    return "OBSERVED"


def _optional_float(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None
