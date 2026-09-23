"""MAP_RESOURCES derivation from observed things/resources — no DefName invention."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from rimplayer.intelligence.models.common import (
    FieldProvenance,
    ResourceAccessClass,
    ResourceBand,
)
from rimplayer.intelligence.models.resources import (
    ResourceCategorySummary,
    ResourceCluster,
    ResourceDossier,
)
from rimplayer.state import FOOD_CATEGORY_PREFIX, is_food_thing

# Exact DefNames confirmed in live fixtures / playbooks. Do not invent others.
_EXACT_CATEGORY: dict[str, str] = {
    "Steel": "steel",
    "WoodLog": "wood",
    "ComponentIndustrial": "components",
    "Silver": "silver",
    "Chemfuel": "fuel",
    "MedicineIndustrial": "medicine",
    "MedicineHerbal": "medicine",
    "MedicineUltratech": "medicine",
    "SteamGeyser": "geothermal",
}

# Prefix rules only for families already observed (Chunk*, Medicine*).
_PREFIX_CATEGORY: tuple[tuple[str, str], ...] = (
    ("Chunk", "stone"),
    ("Medicine", "medicine"),
)

# Category tags observed on /map/things rows.
_THING_CATEGORY_MAP: tuple[tuple[str, str], ...] = (
    ("StoneChunks", "stone"),
    ("Medicine", "medicine"),
    ("ResourcesRaw", ""),  # needs DefName disambiguation
)

# resources/summary keys (grand dossier aliases) → category.
_SUMMARY_KEYS: dict[str, tuple[str, ...]] = {
    "steel": ("steel",),
    "wood": ("wood", "wood_count", "WoodLog"),
    "components": ("components", "component"),
    "medicine": ("medicine", "medicine_total"),
    "stone": ("stone", "blocks", "stone_blocks"),
    "fuel": ("chemfuel",),
    "silver": ("silver",),
}

_DISTANT_HAUL = 80.0
_CLUSTER_CELL = 8


def analyze_resources(
    *,
    things: list[dict[str, Any]] | None,
    resources: dict[str, Any] | None,
    ore: object = None,
    buildings: list[dict[str, Any]] | None = None,
    farms: dict[str, Any] | None = None,
    fertile_cell_count: int | None = None,
    colony_origin: tuple[int, int] | None = None,
    map_id: int | None = None,
    observation_tick: int | None = None,
) -> ResourceDossier:
    dossier = ResourceDossier(
        map_id=map_id,
        observation_tick=observation_tick,
        plants_polled=False,
        notes=["/map/plants deliberately not polled (C003)"],
    )

    if fertile_cell_count is not None:
        dossier.fertile_farmland_cells = fertile_cell_count
        dossier.fertile_farmland_provenance = FieldProvenance.DERIVED
    elif isinstance(farms, dict) and farms:
        growable = farms.get("growable_cells") or farms.get("growable") or farms.get("cells")
        if isinstance(growable, int):
            dossier.fertile_farmland_cells = growable
            dossier.fertile_farmland_provenance = FieldProvenance.OBSERVED
        elif isinstance(growable, list):
            dossier.fertile_farmland_cells = len(growable)
            dossier.fertile_farmland_provenance = FieldProvenance.OBSERVED
        else:
            dossier.fertile_farmland_provenance = FieldProvenance.UNKNOWN
            dossier.notes.append("farm/summary present but growable field shape UNKNOWN")
    else:
        dossier.fertile_farmland_provenance = FieldProvenance.UNKNOWN

    dossier.ore_labels, dossier.ore_status, dossier.ore_provenance = _parse_ore(ore)

    geothermal = _count_geothermal(things, buildings)
    if geothermal is None:
        dossier.geothermal_count = None
        dossier.geothermal_status = "NEEDS_PROBE"
        dossier.geothermal_provenance = FieldProvenance.UNKNOWN
        dossier.notes.append("SteamGeyser/geothermal DefName not observed in things/buildings")
    else:
        dossier.geothermal_count = geothermal
        dossier.geothermal_status = "AVAILABLE"
        dossier.geothermal_provenance = FieldProvenance.OBSERVED

    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unknown_defs: set[str] = set()

    for row in things or []:
        if not isinstance(row, dict):
            continue
        cat = _classify_thing(row)
        if cat is None:
            def_name = _def_name(row)
            if def_name:
                unknown_defs.add(def_name)
            continue
        if cat == "geothermal":
            continue  # handled above
        by_cat[cat].append(row)

    # Cap unknown list for dossier size.
    dossier.unknown_thing_def_names = sorted(unknown_defs)[:40]

    ox, oz = colony_origin if colony_origin is not None else (None, None)
    categories: dict[str, ResourceCategorySummary] = {}

    for cat, rows in sorted(by_cat.items()):
        categories[cat] = _summarize_category(
            cat,
            rows,
            resources=resources or {},
            origin=(ox, oz),
        )

    # Include summary-only categories when things missed them but summary has amounts.
    for cat, keys in _SUMMARY_KEYS.items():
        if cat in categories:
            continue
        amount = _summary_amount(resources or {}, keys)
        if amount is None:
            continue
        categories[cat] = ResourceCategorySummary(
            category=cat,
            band=_band_for_amounts(accessible=amount, forbidden=0.0, total=amount),
            total_amount=amount,
            accessible_amount=amount,
            forbidden_amount=0.0,
            summary_amount=amount,
            provenance=FieldProvenance.OBSERVED,
            notes=["from resources/summary only — no matching /map/things rows"],
        )

    # Mineable steel deposits remain UNKNOWN until ore schema probed.
    if "steel" in categories and dossier.ore_status == "NEEDS_PROBE":
        categories["steel"].notes.append(
            "stored steel observed; mineable steel deposits UNKNOWN until /map/ore schema probed"
        )

    if "components" in categories:
        if "ComponentIndustrial" not in categories["components"].observed_def_names:
            categories["components"].notes.append(
                "compact machinery DefName presence UNKNOWN until things sample confirms"
            )

    dossier.categories = categories
    _apply_relative_bands(dossier)
    return dossier


def _def_name(row: dict[str, Any]) -> str:
    raw = row.get("def_name") or row.get("defName") or row.get("def") or ""
    return str(raw).strip()


def _classify_thing(row: dict[str, Any]) -> str | None:
    def_name = _def_name(row)
    if def_name in _EXACT_CATEGORY:
        return _EXACT_CATEGORY[def_name]
    if is_food_thing(row) or (
        isinstance(row.get("categories"), list)
        and any(str(c).startswith(FOOD_CATEGORY_PREFIX) for c in row["categories"])
    ):
        # Wild food via things only — plants dump avoided.
        return "food"
    cats = row.get("categories")
    if isinstance(cats, list):
        for tag, mapped in _THING_CATEGORY_MAP:
            if any(str(c) == tag for c in cats):
                if mapped:
                    return mapped
                # ResourcesRaw without exact DefName → leave unclassified unless exact match.
                break
    for prefix, mapped in _PREFIX_CATEGORY:
        if def_name.startswith(prefix):
            return mapped
    return None


def _stack_count(row: dict[str, Any]) -> int:
    for key in ("stack_count", "stackCount", "count", "quantity"):
        raw = row.get(key)
        if raw is None:
            continue
        try:
            return max(int(raw), 0)
        except (TypeError, ValueError):
            continue
    return 1


def _position(row: dict[str, Any]) -> tuple[int, int] | None:
    raw = row.get("position") or row.get("pos")
    if isinstance(raw, dict):
        x = raw.get("x")
        z = raw.get("z")
        if x is None or z is None:
            return None
        try:
            return int(x), int(z)
        except (TypeError, ValueError):
            return None
    x = row.get("x")
    z = row.get("z")
    if x is None or z is None:
        return None
    try:
        return int(x), int(z)
    except (TypeError, ValueError):
        return None


def _summarize_category(
    cat: str,
    rows: list[dict[str, Any]],
    *,
    resources: dict[str, Any],
    origin: tuple[int | None, int | None],
) -> ResourceCategorySummary:
    total = 0.0
    accessible = 0.0
    forbidden = 0.0
    distant = 0.0
    stack_total = stack_acc = stack_forb = 0
    defs: set[str] = set()
    # Spatial buckets for clusters.
    buckets: dict[tuple[int, int, str], list[dict[str, Any]]] = defaultdict(list)
    ox, oz = origin

    for row in rows:
        amount = float(_stack_count(row))
        stack_total += 1
        total += amount
        name = _def_name(row)
        if name:
            defs.add(name)
        forbidden_flag = row.get("is_forbidden") is True
        pos = _position(row)
        haul: float | None = None
        if pos is not None and ox is not None and oz is not None:
            haul = float(abs(pos[0] - ox) + abs(pos[1] - oz))
        access = ResourceAccessClass.ACCESSIBLE
        if forbidden_flag:
            access = ResourceAccessClass.FORBIDDEN
            forbidden += amount
            stack_forb += 1
        elif haul is not None and haul >= _DISTANT_HAUL:
            access = ResourceAccessClass.DISTANT
            distant += amount
            accessible += amount  # still accessible, also distant
            stack_acc += 1
        else:
            accessible += amount
            stack_acc += 1
        if pos is None:
            bx, bz = 0, 0
        else:
            bx, bz = pos[0] // _CLUSTER_CELL, pos[1] // _CLUSTER_CELL
        buckets[(bx, bz, access.value)].append(row)

    clusters: list[ResourceCluster] = []
    for idx, ((_bx, _bz, access_v), group) in enumerate(
        sorted(buckets.items(), key=lambda i: i[0])
    ):
        xs: list[int] = []
        zs: list[int] = []
        amt = 0.0
        gdefs: set[str] = set()
        for row in group:
            amt += float(_stack_count(row))
            dn = _def_name(row)
            if dn:
                gdefs.add(dn)
            p = _position(row)
            if p is not None:
                xs.append(p[0])
                zs.append(p[1])
        cx = sum(xs) // len(xs) if xs else None
        cz = sum(zs) // len(zs) if zs else None
        haul = None
        if cx is not None and cz is not None and ox is not None and oz is not None:
            haul = float(abs(cx - ox) + abs(cz - oz))
        clusters.append(
            ResourceCluster(
                cluster_id=f"{cat}_{idx:03d}",
                category=cat,
                def_names=sorted(gdefs),
                stack_count=len(group),
                amount=amt,
                access=ResourceAccessClass(access_v),
                centroid_x=cx,
                centroid_z=cz,
                approx_haul_distance=haul,
                provenance=FieldProvenance.OBSERVED,
            )
        )

    summary_amt = _summary_amount(resources, _SUMMARY_KEYS.get(cat, (cat,)))
    notes: list[str] = []
    if stack_forb and stack_acc == 0:
        notes.append("starting_forbidden_supplies_or_all_forbidden")
    provenance = FieldProvenance.OBSERVED if rows else FieldProvenance.UNKNOWN

    return ResourceCategorySummary(
        category=cat,
        band=ResourceBand.UNKNOWN,  # filled by relative pass
        total_amount=total,
        accessible_amount=accessible,
        forbidden_amount=forbidden,
        distant_amount=distant if distant else None,
        dangerous_amount=None,  # danger not claimed without wildlife/hostiles overlay
        stack_total=stack_total,
        stack_accessible=stack_acc,
        stack_forbidden=stack_forb,
        clusters=clusters,
        observed_def_names=sorted(defs),
        summary_amount=summary_amt,
        provenance=provenance,
        notes=notes,
    )


def _summary_amount(resources: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    bags: list[dict[str, Any]] = [resources]
    critical = resources.get("critical_resources")
    if isinstance(critical, dict):
        bags.append(critical)
    for key in keys:
        for bag in bags:
            raw = bag.get(key)
            if isinstance(raw, int | float) and not isinstance(raw, bool):
                return float(raw)
    return None


def _band_for_amounts(
    *,
    accessible: float | None,
    forbidden: float,
    total: float | None,
) -> ResourceBand:
    if accessible is None and total is None:
        return ResourceBand.UNKNOWN
    acc = accessible if accessible is not None else 0.0
    if acc <= 0:
        if forbidden > 0:
            return ResourceBand.SCARCE
        return ResourceBand.CRITICAL
    return ResourceBand.ADEQUATE


def _apply_relative_bands(dossier: ResourceDossier) -> None:
    """Relative bands across observed categories — no universal invented thresholds (C113)."""
    positives = [
        s.accessible_amount
        for s in dossier.categories.values()
        if s.accessible_amount is not None and s.accessible_amount > 0
    ]
    median = 0.0
    if positives:
        ordered = sorted(positives)
        median = ordered[len(ordered) // 2]

    for summary in dossier.categories.values():
        acc = summary.accessible_amount
        forb = summary.forbidden_amount or 0.0
        if acc is None:
            summary.band = ResourceBand.UNKNOWN
            continue
        if acc <= 0:
            summary.band = ResourceBand.SCARCE if forb > 0 else ResourceBand.CRITICAL
            continue
        if median > 0 and acc >= median * 2.0 and acc == max(positives):
            summary.band = ResourceBand.ABUNDANT
            summary.notes.append("relative_abundant_vs_peer_categories")
        elif median > 0 and acc < median * 0.25:
            summary.band = ResourceBand.SCARCE
            summary.notes.append("relative_scarce_vs_peer_categories")
        else:
            summary.band = ResourceBand.ADEQUATE


def _parse_ore(ore: object) -> tuple[list[str], str, FieldProvenance]:
    if ore is None:
        return [], "NEEDS_PROBE", FieldProvenance.UNKNOWN
    labels: list[str] = []
    if isinstance(ore, list):
        for item in ore:
            if isinstance(item, str) and item.strip():
                labels.append(item.strip())
            elif isinstance(item, dict):
                for key in ("def_name", "defName", "name", "label", "kind"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        labels.append(val.strip())
                        break
    elif isinstance(ore, dict):
        for key in ("ores", "deposits", "items", "entries"):
            inner = ore.get(key)
            if isinstance(inner, list):
                sub_labels, status, prov = _parse_ore(inner)
                if sub_labels:
                    return sub_labels[:24], "PARTIAL", FieldProvenance.OBSERVED
                if status == "NEEDS_PROBE":
                    continue
        # Unknown dict shape — do not invent fields.
        return [], "NEEDS_PROBE", FieldProvenance.UNKNOWN
    if labels:
        return sorted(set(labels))[:24], "PARTIAL", FieldProvenance.OBSERVED
    return [], "NEEDS_PROBE", FieldProvenance.UNKNOWN


def _count_geothermal(
    things: list[dict[str, Any]] | None,
    buildings: list[dict[str, Any]] | None,
) -> int | None:
    count = 0
    found = False
    for collection in (things or []), (buildings or []):
        for row in collection:
            if not isinstance(row, dict):
                continue
            name = _def_name(row).lower()
            if name == "steamgeyser" or name == "geothermal":
                found = True
                count += 1
    return count if found else None
