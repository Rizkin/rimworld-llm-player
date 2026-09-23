"""WORLD collectors — normalize already-observed payloads into dossiers.

Read-only. Never import Transport / ActionExecutor. Never emit ActionIntent.
Callers inject raw GET payloads (or leave None → NEEDS_PROBE gaps).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rimplayer.capabilities import extract_version
from rimplayer.intelligence.analyzers.world import (
    assess_caravan_readiness,
    derive_nearby_settlements,
    evaluate_quests,
    faction_posture_from_observed,
    grand_quest_posture,
)
from rimplayer.intelligence.models.common import AvailabilityStatus, FieldProvenance, ProvenanceMap
from rimplayer.intelligence.models.world import (
    FactionDossier,
    GameContext,
    QuestDossier,
    SettlementRef,
    TradeSummary,
    WorldDossier,
    WorldGeographySummary,
    WorldTileSummary,
)
from rimplayer.state import ColonyState
from rimplayer.tile_select import is_land_tile, tile_classes
from rimplayer.world_cache import WorldCache

# Official Ludeon DLC package_ids observed in live mods/list (capabilities_readonly).
KNOWN_DLC_PACKAGE_IDS = frozenset(
    {
        "ludeon.rimworld.royalty",
        "ludeon.rimworld.ideology",
        "ludeon.rimworld.biotech",
        "ludeon.rimworld.anomaly",
    }
)

# Season keys only accepted when present on live datetime payload (matrix: PARTIAL).
_SEASON_KEYS = ("season", "Season", "quadrum", "Quadrum", "season_name", "seasonName")


@dataclass
class WorldRawInputs:
    """Optional GET payloads for WORLD collection. Missing → NEEDS_PROBE / UNKNOWN."""

    version: Any = None
    mods: Any = None
    world_grid: Any = None
    world_tile: Any = None
    player_settlements: Any = None
    world_settlements: Any = None
    factions: Any = None
    faction_relations: Any = None
    sites: Any = None
    quests: Any = None
    caravans: Any = None
    caravan_path: Any = None
    traders_defs: Any = None
    datetime_payload: Any = None
    extra_gaps: list[str] = field(default_factory=list)

    @classmethod
    def from_colony_state(
        cls,
        state: ColonyState,
        cache: WorldCache | None = None,
    ) -> WorldRawInputs:
        """Pull whatever WORLD-relevant routes already sit on ColonyState / WorldCache."""
        raw_fast = state.raw_fast if isinstance(state.raw_fast, dict) else {}
        raw_strategic = state.raw_strategic if isinstance(state.raw_strategic, dict) else {}

        def _pick(*keys: str) -> Any:
            for key in keys:
                if key in raw_fast and raw_fast[key] is not None:
                    return raw_fast[key]
                if key in raw_strategic and raw_strategic[key] is not None:
                    return raw_strategic[key]
            return None

        tile = None
        if cache is not None and cache.tile is not None:
            tile = cache.tile
        else:
            tile = _pick("/api/v1/world/tile", "/api/v1/world/tile/details")

        return cls(
            version=_pick("/api/v1/version"),
            mods=_pick("/api/v1/mods/list"),
            world_grid=_pick("/api/v1/world/grid"),
            world_tile=tile,
            player_settlements=_pick("/api/v1/world/player/settlements"),
            world_settlements=_pick("/api/v1/world/settlements"),
            factions=_pick("/api/v1/factions", "/api/v1/faction"),
            faction_relations=_pick("/api/v1/faction/relations", "/api/v1/faction/relation-with"),
            sites=_pick("/api/v1/world/sites"),
            quests=_pick("/api/v1/quests"),
            caravans=_pick("/api/v1/world/caravans"),
            caravan_path=_pick("/api/v1/world/caravan/path"),
            traders_defs=_pick("/api/v1/traders/defs"),
            datetime_payload=_pick("/api/v1/datetime"),
        )


def _as_list(payload: object) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in (
            "settlements",
            "factions",
            "sites",
            "caravans",
            "traders",
            "defs",
            "data",
            "items",
            "tiles",
        ):
            nested = payload.get(key)
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, dict)]
        # Single faction object.
        if any(k in payload for k in ("id", "faction_id", "name", "def_name")):
            return [payload]
    return []


def _grid_rows(grid: object) -> list[dict[str, Any]]:
    if isinstance(grid, list):
        return [item for item in grid if isinstance(item, dict)]
    if isinstance(grid, dict):
        rows = grid.get("tiles") or grid.get("data") or []
        if isinstance(rows, list):
            return [item for item in rows if isinstance(item, dict)]
    return []


def _str_field(row: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text and text.lower() not in {"none", "null"}:
            return text
    return None


def _int_field(row: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = row.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _bool_field(row: dict[str, Any], *keys: str) -> bool | None:
    for key in keys:
        value = row.get(key)
        if isinstance(value, bool):
            return value
    return None


def _mod_package_ids(mods: object) -> list[str]:
    rows = mods
    if isinstance(mods, dict):
        rows = mods.get("mods") or mods.get("data") or mods.get("items") or []
    if not isinstance(rows, list):
        return []
    out: list[str] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        pid = item.get("package_id") or item.get("packageId") or item.get("id")
        if pid is None:
            continue
        text = str(pid).strip().lower()
        if text:
            out.append(text)
    return out


def _season_from_datetime(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return None
    for key in _SEASON_KEYS:
        value = payload.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def collect_game_context(
    state: ColonyState,
    raw: WorldRawInputs | None = None,
) -> GameContext:
    """B001 GameContext from ColonyState + optional version/mods/datetime payloads."""
    inputs = raw or WorldRawInputs()
    prov = ProvenanceMap()
    version = extract_version(inputs.version) if inputs.version is not None else None

    rimworld = version.rimworld_version if version else None
    rimapi = version.rimapi_version if version else None
    api = version.api_version if version else None
    if rimworld:
        prov.set("rimworld_version", FieldProvenance.OBSERVED)
    else:
        prov.set("rimworld_version", FieldProvenance.NEEDS_PROBE)
    if rimapi:
        prov.set("rimapi_version", FieldProvenance.OBSERVED)
    else:
        prov.set("rimapi_version", FieldProvenance.NEEDS_PROBE)

    packages = _mod_package_ids(inputs.mods)
    dlc = [pid for pid in packages if pid in KNOWN_DLC_PACKAGE_IDS]
    if packages:
        prov.set("mod_package_ids", FieldProvenance.OBSERVED)
        prov.set("dlc_package_ids", FieldProvenance.OBSERVED)
    else:
        prov.set("mod_package_ids", FieldProvenance.NEEDS_PROBE)
        prov.set("dlc_package_ids", FieldProvenance.NEEDS_PROBE)

    # Scenario DefName not observed in polled payloads (matrix PARTIAL).
    prov.set("scenario", FieldProvenance.NEEDS_PROBE)

    storyteller = state.storyteller
    if storyteller:
        prov.set("storyteller", FieldProvenance.OBSERVED)
    else:
        prov.set("storyteller", FieldProvenance.UNKNOWN)

    difficulty = state.difficulty
    if difficulty:
        prov.set("difficulty", FieldProvenance.OBSERVED)
    else:
        prov.set("difficulty", FieldProvenance.UNKNOWN)

    season = _season_from_datetime(inputs.datetime_payload)
    if season:
        prov.set("season", FieldProvenance.OBSERVED)
    else:
        # datetime is polled; season key names unconfirmed → leave null.
        prov.set("season", FieldProvenance.PARTIAL if inputs.datetime_payload is not None else FieldProvenance.UNKNOWN)

    current_day = int(state.day) if state.day is not None else None
    prov.set("current_day", FieldProvenance.OBSERVED if current_day is not None else FieldProvenance.UNKNOWN)

    if state.world_seed:
        prov.set("world_seed", FieldProvenance.OBSERVED)
    else:
        prov.set("world_seed", FieldProvenance.UNKNOWN)

    if state.starting_tile:
        prov.set("current_tile_id", FieldProvenance.OBSERVED)
    else:
        prov.set("current_tile_id", FieldProvenance.UNKNOWN)

    return GameContext(
        rimworld_version=rimworld,
        rimapi_version=rimapi,
        api_version=api,
        dlc_package_ids=dlc,
        mod_package_ids=packages,
        scenario=None,
        storyteller=str(storyteller) if storyteller else None,
        difficulty=str(difficulty) if difficulty else None,
        difficulty_source=state.difficulty_source,
        current_day=current_day,
        season=season,
        world_seed=state.world_seed,
        world_seed_source=state.world_seed_source,
        current_tile_id=str(state.starting_tile) if state.starting_tile is not None else None,
        map_id=state.map_id,
        observation_tick=int(state.game_tick or 0),
        provenance=prov,
    )


def _tile_summary_from_dict(tile: dict[str, Any], *, tile_id: str | None = None) -> WorldTileSummary:
    prov = ProvenanceMap()
    tid = tile_id or _str_field(tile, "id", "tile_id", "tile")
    if tid:
        prov.set("tile_id", FieldProvenance.OBSERVED)
    biome = _str_field(tile, "biome")
    if biome:
        prov.set("biome", FieldProvenance.OBSERVED)
    temp_raw = tile.get("temperature")
    temperature: float | None
    try:
        temperature = float(temp_raw) if temp_raw is not None else None
        if temperature is not None:
            prov.set("temperature", FieldProvenance.OBSERVED)
    except (TypeError, ValueError):
        temperature = None
        prov.set("temperature", FieldProvenance.UNKNOWN)
    rain_raw = tile.get("rainfall")
    rainfall: float | None
    try:
        rainfall = float(rain_raw) if rain_raw is not None else None
        if rainfall is not None:
            prov.set("rainfall", FieldProvenance.OBSERVED)
    except (TypeError, ValueError):
        rainfall = None
        prov.set("rainfall", FieldProvenance.UNKNOWN)
    hilliness = _str_field(tile, "hilliness")
    if hilliness:
        prov.set("hilliness", FieldProvenance.OBSERVED)
    classes = [item.value for item in tile_classes(tile)] if biome or temperature is not None else []
    if classes:
        prov.set("environment_classes", FieldProvenance.DERIVED)
    return WorldTileSummary(
        tile_id=tid,
        biome=biome,
        temperature=temperature,
        rainfall=rainfall,
        hilliness=hilliness,
        environment_classes=classes,
        provenance=prov,
    )


def collect_geography(
    state: ColonyState,
    cache: WorldCache | None = None,
    raw: WorldRawInputs | None = None,
) -> WorldGeographySummary:
    """B002–B004 geography; roads/rivers stay NOT_EXPOSED; sites NEEDS_PROBE."""
    inputs = raw or WorldRawInputs()
    prov = ProvenanceMap()
    rows = _grid_rows(inputs.world_grid)
    tile_count = len(rows) if rows else None
    land_count = sum(1 for row in rows if is_land_tile(row)) if rows else None
    if tile_count is not None:
        prov.set("tile_count", FieldProvenance.OBSERVED)
        prov.set("land_tile_count", FieldProvenance.DERIVED)
    else:
        prov.set("tile_count", FieldProvenance.NEEDS_PROBE)
        prov.set("land_tile_count", FieldProvenance.NEEDS_PROBE)

    current: WorldTileSummary | None = None
    tile_payload = inputs.world_tile
    if isinstance(tile_payload, dict) and tile_payload:
        tile_id = str(state.starting_tile) if state.starting_tile else None
        current = _tile_summary_from_dict(tile_payload, tile_id=tile_id)
        prov.set("current_tile", FieldProvenance.OBSERVED)
    elif state.starting_tile is not None and rows:
        for row in rows:
            if str(row.get("id")) == str(state.starting_tile):
                current = _tile_summary_from_dict(row)
                prov.set("current_tile", FieldProvenance.OBSERVED)
                break
    elif state.starting_tile is not None:
        current = WorldTileSummary(
            tile_id=str(state.starting_tile),
            provenance=ProvenanceMap(fields={"tile_id": FieldProvenance.OBSERVED}),
        )
        prov.set("current_tile", FieldProvenance.PARTIAL)

    # Roads/rivers: matrix forbids inventing from endpoint names alone.
    roads_status = AvailabilityStatus.NOT_EXPOSED
    sites_status = (
        AvailabilityStatus.PARTIAL
        if inputs.sites is not None
        else AvailabilityStatus.NEEDS_PROBE
    )
    if inputs.sites is not None:
        prov.set("sites", FieldProvenance.OBSERVED)
    else:
        prov.set("sites", FieldProvenance.NEEDS_PROBE)

    return WorldGeographySummary(
        tile_count=tile_count,
        land_tile_count=land_count,
        current_tile=current,
        roads_rivers_status=roads_status,
        sites_status=sites_status,
        expansion_candidates_status=AvailabilityStatus.DEFERRED,
        provenance=prov,
    )


def collect_settlements(payload: object, *, assume_player: bool | None = None) -> list[SettlementRef]:
    """Normalize settlement rows. Field set for /world/settlements is NEEDS_PROBE."""
    out: list[SettlementRef] = []
    for row in _as_list(payload):
        prov = ProvenanceMap()
        faction_raw = row.get("faction")
        faction = faction_raw if isinstance(faction_raw, dict) else {}
        is_player = _bool_field(row, "is_player")
        if is_player is None:
            is_player = _bool_field(faction, "is_player")
        if is_player is None and assume_player is not None:
            is_player = assume_player
        sid = _str_field(row, "id", "settlement_id", "Name", "name")
        tile = _str_field(row, "tile_id", "tile")
        if tile is None and row.get("tile_id") is not None:
            tile = str(row.get("tile_id"))
        if tile is None and row.get("tile") is not None:
            tile = str(row.get("tile"))
        fid = _str_field(row, "faction_id") or _str_field(faction, "id", "faction_id")
        fname = _str_field(row, "faction_name") or _str_field(faction, "name", "label")
        name = _str_field(row, "name", "label", "settlement_name")
        for field_name, present in (
            ("settlement_id", sid is not None),
            ("tile_id", tile is not None),
            ("faction_id", fid is not None),
            ("name", name is not None),
            ("is_player", is_player is not None),
        ):
            prov.set(field_name, FieldProvenance.OBSERVED if present else FieldProvenance.UNKNOWN)
        # tradeable / goodwill not claimed without verified keys
        tradeable = _bool_field(row, "can_trade", "tradeable", "has_trader")
        if tradeable is not None:
            prov.set("tradeable", FieldProvenance.OBSERVED)
        else:
            prov.set("tradeable", FieldProvenance.UNKNOWN)
        out.append(
            SettlementRef(
                settlement_id=sid,
                name=name,
                tile_id=tile,
                faction_id=fid,
                faction_name=fname,
                is_player=is_player,
                tradeable=tradeable,
                provenance=prov,
            )
        )
    return out


def collect_factions(
    factions_payload: object,
    relations_payload: object = None,
) -> tuple[list[FactionDossier], AvailabilityStatus, AvailabilityStatus]:
    """B005–B007 / B020. Empty + NEEDS_PROBE when payloads absent (no schema invention)."""
    if factions_payload is None:
        return [], AvailabilityStatus.NEEDS_PROBE, (
            AvailabilityStatus.NEEDS_PROBE if relations_payload is None else AvailabilityStatus.PARTIAL
        )

    relations_by_id: dict[str, dict[str, Any]] = {}
    if relations_payload is not None:
        for row in _as_list(relations_payload):
            key = _str_field(row, "faction_id", "id", "other_faction_id", "def_name")
            if key:
                relations_by_id[key] = row

    dossiers: list[FactionDossier] = []
    for row in _as_list(factions_payload):
        prov = ProvenanceMap()
        fid = _str_field(row, "id", "faction_id", "def_name")
        name = _str_field(row, "name", "label")
        ftype = _str_field(row, "type", "faction_type", "def_name", "category")
        relation = _str_field(row, "relation", "relation_kind", "goodwill_label")
        goodwill = _int_field(row, "goodwill", "Goodwill")
        if fid and fid in relations_by_id:
            rel = relations_by_id[fid]
            relation = relation or _str_field(rel, "relation", "relation_kind", "goodwill_label")
            if goodwill is None:
                goodwill = _int_field(rel, "goodwill", "Goodwill")
        for field_name, present in (
            ("faction_id", fid is not None),
            ("name", name is not None),
            ("faction_type", ftype is not None),
            ("relation", relation is not None),
            ("goodwill", goodwill is not None),
        ):
            prov.set(field_name, FieldProvenance.OBSERVED if present else FieldProvenance.UNKNOWN)
        posture = faction_posture_from_observed(relation=relation, goodwill=goodwill)
        dossiers.append(
            FactionDossier(
                faction_id=fid,
                name=name,
                faction_type=ftype,
                relation=relation,
                goodwill=goodwill,
                posture=posture,
                provenance=prov,
            )
        )

    factions_status = AvailabilityStatus.PARTIAL if dossiers else AvailabilityStatus.NEEDS_PROBE
    diplomacy_status = (
        AvailabilityStatus.PARTIAL
        if relations_payload is not None
        else AvailabilityStatus.NEEDS_PROBE
    )
    return dossiers, factions_status, diplomacy_status


def _quest_list_from_payload(payload: object, *, historical: bool) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    key = "historical_quests" if historical else "active_quests"
    nested = payload.get(key)
    if isinstance(nested, list):
        return [item for item in nested if isinstance(item, dict)]
    # Only claim observed container shape; do not invent alternate wrappers.
    return []


def _observed_string_list(row: dict[str, Any], *keys: str) -> list[str]:
    """Extract string lists only when a key is present — never invent rewards (B022)."""
    out: list[str] = []
    for key in keys:
        if key not in row:
            continue
        value = row[key]
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    out.append(item.strip())
                elif isinstance(item, dict):
                    label = _str_field(item, "label", "name", "def_name", "title", "description")
                    if label:
                        out.append(label)
        elif isinstance(value, str) and value.strip():
            out.append(value.strip())
    return out


def collect_quests(payload: object) -> tuple[list[QuestDossier], list[QuestDossier], AvailabilityStatus]:
    """B008–B009 / B021. Container keys known; nested schema stays conservative."""
    if payload is None:
        return [], [], AvailabilityStatus.PARTIAL

    if not isinstance(payload, dict) and not isinstance(payload, list):
        return [], [], AvailabilityStatus.PARTIAL

    active_rows = _quest_list_from_payload(payload, historical=False)
    hist_rows = _quest_list_from_payload(payload, historical=True)
    # Bare list with no wrapper: treat as active only if dicts present (still PARTIAL).
    if isinstance(payload, list):
        active_rows = [item for item in payload if isinstance(item, dict)]

    def _one(row: dict[str, Any], *, historical: bool) -> QuestDossier:
        prov = ProvenanceMap()
        qid = _str_field(row, "id", "quest_id", "name", "def_name")
        title = _str_field(row, "title", "name", "label", "description")
        status = _str_field(row, "status", "state", "quest_state")
        expiry = _str_field(row, "expiry", "expires", "expire_tick", "ticks_until_expiry", "deadline")
        faction_id = _str_field(row, "faction_id", "faction")
        if faction_id is None:
            faction_raw = row.get("faction")
            if isinstance(faction_raw, dict):
                faction_id = _str_field(faction_raw, "id", "faction_id", "name")
        faction_name = _str_field(row, "faction_name")
        rewards = _observed_string_list(row, "rewards", "reward", "Rewards")
        requirements = _observed_string_list(row, "requirements", "requirement", "accept_requirements")
        for field_name, present in (
            ("quest_id", qid is not None),
            ("title", title is not None),
            ("status", status is not None),
            ("expiry", expiry is not None),
            ("rewards_observed", bool(rewards)),
            ("requirements_observed", bool(requirements)),
            ("faction_id", faction_id is not None),
        ):
            if field_name in {"rewards_observed", "requirements_observed"}:
                if present:
                    prov.set(field_name, FieldProvenance.OBSERVED)
                elif any(k in row for k in ("rewards", "reward", "Rewards", "requirements", "requirement")):
                    prov.set(field_name, FieldProvenance.OBSERVED)
                else:
                    prov.set(field_name, FieldProvenance.UNKNOWN)
            else:
                prov.set(field_name, FieldProvenance.OBSERVED if present else FieldProvenance.UNKNOWN)
        compact = title or qid or "quest"
        if status:
            compact = f"{compact} [{status}]"
        return QuestDossier(
            quest_id=qid,
            title=title,
            status=status,
            expiry=expiry,
            rewards_observed=rewards,
            requirements_observed=requirements,
            faction_id=faction_id,
            faction_name=faction_name,
            historical=historical,
            compact_label=compact[:120],
            provenance=prov,
        )

    active = [_one(row, historical=False) for row in active_rows]
    historical = [_one(row, historical=True) for row in hist_rows]
    # Matrix: container verified PARTIAL; nested schema not fully dumped.
    status = AvailabilityStatus.PARTIAL
    return active, historical, status


def collect_world_dossier(
    state: ColonyState,
    cache: WorldCache | None = None,
    raw: WorldRawInputs | None = None,
) -> WorldDossier:
    """Assemble WorldDossier from observed state + optional injected GET payloads."""
    inputs = raw or WorldRawInputs.from_colony_state(state, cache)
    gaps: list[str] = list(inputs.extra_gaps)
    degraded: list[str] = []

    game = collect_game_context(state, inputs)
    geography = collect_geography(state, cache, inputs)

    climate: list[str] = []
    if geography.current_tile and geography.current_tile.environment_classes:
        climate = list(geography.current_tile.environment_classes)
    elif state.environment:
        climate = [item.value for item in state.environment]

    player_settlements = collect_settlements(inputs.player_settlements, assume_player=True)
    world_settlements = collect_settlements(inputs.world_settlements)
    if not player_settlements and state.starting_tile is not None:
        player_settlements = [
            SettlementRef(
                tile_id=str(state.starting_tile),
                is_player=True,
                provenance=ProvenanceMap(
                    fields={
                        "tile_id": FieldProvenance.OBSERVED,
                        "is_player": FieldProvenance.DERIVED,
                    }
                ),
            )
        ]
    settlements = player_settlements + [
        s for s in world_settlements if s.tile_id not in {p.tile_id for p in player_settlements}
    ]
    if inputs.world_settlements is None:
        settlements_status = (
            AvailabilityStatus.PARTIAL if player_settlements else AvailabilityStatus.NEEDS_PROBE
        )
        gaps.append("WORLD_SETTLEMENTS=NEEDS_PROBE")
    else:
        settlements_status = AvailabilityStatus.PARTIAL

    factions, factions_status, diplomacy_status = collect_factions(
        inputs.factions, inputs.faction_relations
    )
    if factions_status == AvailabilityStatus.NEEDS_PROBE:
        gaps.append("WORLD_FACTION_DATA=UNKNOWN")
        degraded.append("WORLD_FACTION_DATA=UNKNOWN")
    if diplomacy_status == AvailabilityStatus.NEEDS_PROBE:
        gaps.append("WORLD_DIPLOMACY=NEEDS_PROBE")

    active, historical, quests_status = collect_quests(inputs.quests)
    if inputs.quests is None:
        gaps.append("WORLD_QUESTS=PARTIAL_CONTAINER_UNPOLLED")
        degraded.append("WORLD_QUESTS=UNOBSERVED")

    evaluations = evaluate_quests(active)
    posture = grand_quest_posture(evaluations, active_count=len(active))
    opportunity_labels = [
        q.compact_label or q.quest_id or "quest"
        for q in active
        if q.compact_label or q.quest_id
    ]

    nearby = derive_nearby_settlements(
        origin_tile_id=game.current_tile_id,
        settlements=settlements,
        factions=factions,
        travel_costs=None,  # B013: never invent travel math
    )

    trade = TradeSummary(
        traders_defs_status=(
            AvailabilityStatus.PARTIAL
            if inputs.traders_defs is not None
            else AvailabilityStatus.NEEDS_PROBE
        ),
        survival_reserves_protected=True,
    )
    if inputs.traders_defs is None:
        gaps.append("TRADE_DEFS=NEEDS_PROBE")
    # Export candidates stay empty until economy Agent G + verified surplus — never fire-sale food.
    trade.export_candidates = []
    trade.trade_needs = []

    caravan = assess_caravan_readiness(
        caravans_payload=inputs.caravans,
        caravan_path_payload=inputs.caravan_path,
    )
    if caravan.status.value == "NEEDS_PROBE":
        gaps.append("CARAVAN_ROUTES=NEEDS_PROBE")

    if geography.roads_rivers_status == AvailabilityStatus.NOT_EXPOSED:
        gaps.append("ROADS_RIVERS=NOT_EXPOSED")
    if geography.sites_status == AvailabilityStatus.NEEDS_PROBE:
        gaps.append("WORLD_SITES=NEEDS_PROBE")
    if game.scenario is None:
        gaps.append("SCENARIO=NEEDS_PROBE")
    if game.rimworld_version is None:
        gaps.append("VERSION=NEEDS_PROBE")

    field_prov: dict[str, FieldProvenance] = {
        "game": FieldProvenance.PARTIAL,
        "geography": (
            FieldProvenance.OBSERVED
            if geography.current_tile and geography.current_tile.biome
            else FieldProvenance.PARTIAL
        ),
        "factions": (
            FieldProvenance.NEEDS_PROBE
            if factions_status == AvailabilityStatus.NEEDS_PROBE
            else FieldProvenance.PARTIAL
        ),
        "quests": FieldProvenance.PARTIAL,
        "caravan": FieldProvenance.NEEDS_PROBE,
        "trade": FieldProvenance.NEEDS_PROBE,
        "expansion": FieldProvenance.DEFERRED,
    }

    return WorldDossier(
        game=game,
        geography=geography,
        climate_classes=climate,
        factions=factions,
        factions_status=factions_status,
        diplomacy_status=diplomacy_status,
        settlements=settlements,
        settlements_status=settlements_status,
        quests_active=active,
        quests_historical=historical,
        quests_status=quests_status,
        quest_evaluations=evaluations,
        quest_posture_for_grand=posture,
        active_opportunity_labels=opportunity_labels,
        nearby=nearby,
        trade=trade,
        caravan=caravan,
        data_gaps=gaps,
        degraded_flags=degraded,
        observation_tick=int(state.game_tick or 0),
        field_provenance=field_prov,
    )
