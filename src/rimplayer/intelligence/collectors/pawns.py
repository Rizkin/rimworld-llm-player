"""Read-only pawn dossier collector (WAVE 1 / Agent E).

Consumes already-observed colonist payloads (ColonyState.pawns or raw
GET /api/v2/colonists/detailed lists). Never calls Transport / RIMAPI.
"""

from __future__ import annotations

from typing import Any

from rimplayer.intelligence.models.common import FieldProvenance, ProvenanceMap
from rimplayer.intelligence.models.pawns import (
    BodyPartMention,
    CombatCapabilitySnapshot,
    DirectRelationEntry,
    HealthSnapshot,
    HediffEntry,
    NeedsSnapshot,
    PawnDossier,
    PawnDossierBatch,
    PoliciesSnapshot,
    SkillEntry,
    SocialSnapshot,
    TraitEntry,
    WorkPriorityEntry,
)
from rimplayer.observer import flatten_colonist_rows


def _as_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _as_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _as_bool(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    return None


def _as_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _numeric_id_from_human_ref(ref: str | None) -> int | None:
    """Parse 'Human689' → 689 when present; otherwise None."""
    if not ref:
        return None
    digits = "".join(ch for ch in ref if ch.isdigit())
    if not digits:
        return None
    return _as_int(digits)


def _work_info(row: dict[str, Any]) -> dict[str, Any]:
    work = row.get("work_info") or row.get("colonist_work_info")
    return work if isinstance(work, dict) else {}


def _medical_info(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("medical_info", "colonist_medical_info"):
        holder = row.get(key)
        if isinstance(holder, dict):
            return holder
    return {}


def _social_info(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("social_info", "colonist_social_info"):
        holder = row.get(key)
        if isinstance(holder, dict):
            return holder
    return {}


def _policies_info(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("policies_info", "colonist_policies_info"):
        holder = row.get(key)
        if isinstance(holder, dict):
            return holder
    return {}


def _skill_entries(row: dict[str, Any], work: dict[str, Any]) -> list[SkillEntry]:
    raw = work.get("skills")
    if raw is None:
        raw = row.get("skills")
    entries: list[SkillEntry] = []
    if isinstance(raw, dict):
        for name, value in raw.items():
            if isinstance(value, dict):
                entries.append(_one_skill(value, fallback_name=str(name)))
            else:
                entries.append(
                    SkillEntry(
                        name=str(name),
                        level=_as_int(value),
                        passion=None,
                    )
                )
        return entries
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                entries.append(_one_skill(item))
    return entries


def _one_skill(item: dict[str, Any], *, fallback_name: str | None = None) -> SkillEntry:
    name = _as_str(item.get("name")) or fallback_name or "UNKNOWN"
    return SkillEntry(
        name=name,
        level=_as_int(item.get("level")),
        passion=_as_int(item.get("passion")),
        permanently_disabled=_as_bool(item.get("permanently_disabled")),
        totally_disabled=_as_bool(item.get("totally_disabled")),
        disabled_work_tags=_as_int(item.get("disabled_work_tags")),
        aptitude=_as_int(item.get("aptitude")),
        level_descriptor=_as_str(item.get("level_descriptor")),
        xp_progress_percent=_as_float(item.get("xp_progress_percent")),
    )


def _trait_entries(work: dict[str, Any], row: dict[str, Any]) -> list[TraitEntry]:
    raw = work.get("traits")
    if raw is None:
        raw = row.get("traits")
    if not isinstance(raw, list):
        return []
    out: list[TraitEntry] = []
    for item in raw:
        if isinstance(item, dict):
            name = _as_str(item.get("name"))
            if not name:
                continue
            out.append(
                TraitEntry(
                    name=name,
                    label=_as_str(item.get("label")),
                    disabled_work_tags=_as_int(item.get("disabled_work_tags")),
                    suppressed=_as_bool(item.get("suppressed")),
                )
            )
        elif isinstance(item, str) and item.strip():
            out.append(TraitEntry(name=item.strip()))
    return out


def _work_priorities(work: dict[str, Any], row: dict[str, Any]) -> list[WorkPriorityEntry]:
    raw = work.get("work_priorities")
    if raw is None:
        raw = row.get("work_priorities")
    if not isinstance(raw, list):
        return []
    out: list[WorkPriorityEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        work_type = _as_str(item.get("work_type") or item.get("work") or item.get("def_name"))
        if not work_type:
            continue
        out.append(
            WorkPriorityEntry(
                work_type=work_type,
                priority=_as_int(item.get("priority")),
                is_totally_disabled=_as_bool(item.get("is_totally_disabled")),
            )
        )
    return out


def _derive_disabled_work_types(
    priorities: list[WorkPriorityEntry],
    skills: list[SkillEntry],
) -> list[str]:
    """PARTIAL incapabilities: disabled work rows + disabled skill names (matrix #52)."""
    disabled: list[str] = []
    seen: set[str] = set()
    for row in priorities:
        if row.is_totally_disabled is True:
            key = row.work_type.lower()
            if key not in seen:
                seen.add(key)
                disabled.append(row.work_type)
    for skill in skills:
        if skill.totally_disabled is True or skill.permanently_disabled is True:
            key = f"skill:{skill.name.lower()}"
            if key not in seen:
                seen.add(key)
                disabled.append(f"skill:{skill.name}")
    return disabled


def _explicit_incapabilities(row: dict[str, Any]) -> list[str] | None:
    raw = row.get("incapabilities") or row.get("incapable_of") or row.get("disabled_work")
    if raw is None:
        return None
    if not isinstance(raw, list):
        return None
    names: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
        elif isinstance(item, dict):
            name = _as_str(item.get("def_name") or item.get("name") or item.get("label"))
            if name:
                names.append(name)
    return names


def _hediff_entries(medical: dict[str, Any], row: dict[str, Any]) -> list[HediffEntry]:
    raw = medical.get("hediffs")
    if raw is None:
        raw = row.get("hediffs")
    if not isinstance(raw, list):
        return []
    out: list[HediffEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        out.append(
            HediffEntry(
                def_name=_as_str(item.get("def_name")),
                label=_as_str(item.get("label") or item.get("label_cap")),
                severity=_as_float(item.get("severity")),
                part_label=_as_str(item.get("part_label")),
                part_def_name=_as_str(item.get("part_def_name")),
                is_permanent=_as_bool(item.get("is_permanent")),
                bleeding=_as_bool(item.get("bleeding")),
                bleed_rate=_as_float(item.get("bleed_rate")),
                is_tended=_as_bool(item.get("is_tended")),
                tendable_now=_as_bool(item.get("tendable_now")),
                is_lethal=_as_bool(item.get("is_lethal")),
                is_currently_life_threatening=_as_bool(
                    item.get("is_currently_life_threatening")
                ),
                age_ticks=_as_int(item.get("age_ticks")),
                load_id=_as_int(item.get("load_id")),
            )
        )
    return out


def _body_parts_from_hediffs(hediffs: list[HediffEntry]) -> list[BodyPartMention]:
    by_key: dict[tuple[str | None, str | None], list[str]] = {}
    for hediff in hediffs:
        if hediff.part_label is None and hediff.part_def_name is None:
            continue
        key = (hediff.part_label, hediff.part_def_name)
        by_key.setdefault(key, [])
        if hediff.def_name and hediff.def_name not in by_key[key]:
            by_key[key].append(hediff.def_name)
    return [
        BodyPartMention(
            part_label=part_label,
            part_def_name=part_def_name,
            hediff_def_names=defs,
        )
        for (part_label, part_def_name), defs in by_key.items()
    ]


def _needs(row: dict[str, Any]) -> NeedsSnapshot:
    return NeedsSnapshot(
        hunger=_as_float(row.get("hunger")),
        sleep=_as_float(row.get("sleep")),
        comfort=_as_float(row.get("comfort")),
        joy=_as_float(row.get("joy")),
        beauty=_as_float(row.get("beauty")),
        energy=_as_float(row.get("energy")),
        drugs_desire=_as_float(row.get("drugs_desire")),
        surrounding_beauty=_as_float(row.get("surrounding_beauty")),
        fresh_air=_as_float(row.get("fresh_air")),
    )


def _health(row: dict[str, Any], medical: dict[str, Any]) -> HealthSnapshot:
    hediffs = _hediff_entries(medical, row)
    permanent = [h for h in hediffs if h.is_permanent is True]
    health_val = _as_float(medical.get("health"))
    if health_val is None:
        health_val = _as_float(row.get("health"))
    return HealthSnapshot(
        health=health_val,
        is_downed=_as_bool(medical.get("is_downed")),
        is_dead=_as_bool(medical.get("is_dead")),
        consciousness=_as_float(medical.get("consciousness")),
        moving=_as_float(medical.get("moving")),
        manipulation=None,
        sight=None,
        hediffs=hediffs,
        body_parts=_body_parts_from_hediffs(hediffs),
        permanent_hediffs=permanent,
        medical_policy_id=_as_int(medical.get("medical_policy_id")),
        is_self_tend_allowed=_as_bool(medical.get("is_self_tend_allowed")),
    )


def _social(row: dict[str, Any], social: dict[str, Any]) -> SocialSnapshot:
    relations_raw = social.get("direct_relations")
    relations: list[DirectRelationEntry] = []
    if isinstance(relations_raw, list):
        for item in relations_raw:
            if not isinstance(item, dict):
                continue
            rel = _as_str(item.get("relation_def_name") or item.get("def_name"))
            if not rel:
                continue
            other_ref = _as_str(item.get("other_pawn_id"))
            relations.append(
                DirectRelationEntry(
                    relation_def_name=rel,
                    other_pawn_id=other_ref,
                    other_pawn_numeric_id=_numeric_id_from_human_ref(other_ref),
                    other_pawn_name=_as_str(item.get("other_pawn_name")),
                )
            )
    return SocialSnapshot(
        social_id=_as_str(social.get("id")),
        display_name=_as_str(social.get("name")),
        direct_relations=relations,
        children_count=_as_int(social.get("children_count")),
    )


def _policies(policies: dict[str, Any]) -> PoliciesSnapshot:
    return PoliciesSnapshot(
        food_policy_id=_as_int(policies.get("food_policy_id")),
        hostility_response=_as_int(policies.get("hostility_response")),
    )


def _combat(skills: list[SkillEntry], health: HealthSnapshot) -> CombatCapabilitySnapshot:
    by_name = {s.name: s for s in skills}
    shooting = by_name.get("Shooting")
    melee = by_name.get("Melee")
    return CombatCapabilitySnapshot(
        shooting_level=shooting.level if shooting else None,
        melee_level=melee.level if melee else None,
        health=health.health,
        is_downed=health.is_downed,
        equipment_known=False,
        note="skills/health only; equipment UNKNOWN until inventory probe",
    )


def _position(row: dict[str, Any]) -> tuple[float | None, float | None]:
    pos = row.get("position")
    if isinstance(pos, dict):
        return _as_float(pos.get("x")), _as_float(pos.get("z"))
    return _as_float(row.get("x")), _as_float(row.get("z"))


def _provenance_for(
    *,
    has_skills: bool,
    has_traits: bool,
    has_priorities: bool,
    has_medical: bool,
    has_social: bool,
    has_needs_detail: bool,
    explicit_incap: list[str] | None,
    derived_disabled: list[str],
) -> ProvenanceMap:
    prov = ProvenanceMap()
    prov.set("identity", FieldProvenance.OBSERVED)
    prov.set("age", FieldProvenance.OBSERVED)
    prov.set("mood", FieldProvenance.OBSERVED)
    prov.set("backstories", FieldProvenance.UNKNOWN)
    prov.set("equipment", FieldProvenance.UNKNOWN)
    prov.set("apparel", FieldProvenance.UNKNOWN)
    prov.set("species", FieldProvenance.UNKNOWN)
    prov.set("xenotype", FieldProvenance.UNKNOWN)
    prov.set("genes", FieldProvenance.UNKNOWN)
    prov.set("ideology", FieldProvenance.UNKNOWN)
    prov.set("royalty", FieldProvenance.UNKNOWN)
    prov.set("psylink", FieldProvenance.UNKNOWN)
    prov.set("mechanitor", FieldProvenance.UNKNOWN)
    prov.set("pregnancy", FieldProvenance.UNKNOWN)
    prov.set("growth_stage", FieldProvenance.UNKNOWN)
    prov.set("manipulation", FieldProvenance.UNKNOWN)
    prov.set("sight", FieldProvenance.UNKNOWN)
    prov.set("skills", FieldProvenance.OBSERVED if has_skills else FieldProvenance.UNKNOWN)
    prov.set("passions", FieldProvenance.OBSERVED if has_skills else FieldProvenance.UNKNOWN)
    prov.set("traits", FieldProvenance.OBSERVED if has_traits else FieldProvenance.UNKNOWN)
    prov.set(
        "work_priorities",
        FieldProvenance.OBSERVED if has_priorities else FieldProvenance.UNKNOWN,
    )
    prov.set(
        "current_job",
        FieldProvenance.OBSERVED if has_priorities or has_skills else FieldProvenance.UNKNOWN,
    )
    if explicit_incap is not None:
        prov.set("incapabilities", FieldProvenance.OBSERVED)
    elif derived_disabled:
        prov.set("incapabilities", FieldProvenance.DERIVED)
    else:
        prov.set("incapabilities", FieldProvenance.UNKNOWN)
    if has_medical:
        prov.set("health", FieldProvenance.OBSERVED)
        prov.set("hediffs", FieldProvenance.OBSERVED)
        prov.set("body_parts", FieldProvenance.OBSERVED)
        prov.set("chronic_permanent", FieldProvenance.DERIVED)
        prov.set("moving", FieldProvenance.OBSERVED)
        prov.set("consciousness", FieldProvenance.OBSERVED)
    else:
        prov.set("health", FieldProvenance.UNKNOWN)
        prov.set("hediffs", FieldProvenance.UNKNOWN)
        prov.set("body_parts", FieldProvenance.UNKNOWN)
        prov.set("chronic_permanent", FieldProvenance.UNKNOWN)
        prov.set("moving", FieldProvenance.UNKNOWN)
        prov.set("consciousness", FieldProvenance.UNKNOWN)
    prov.set("needs", FieldProvenance.OBSERVED if has_needs_detail else FieldProvenance.UNKNOWN)
    prov.set("social", FieldProvenance.OBSERVED if has_social else FieldProvenance.UNKNOWN)
    prov.set(
        "children_count",
        FieldProvenance.OBSERVED if has_social else FieldProvenance.UNKNOWN,
    )
    prov.set(
        "combat_capability",
        FieldProvenance.DERIVED if has_skills else FieldProvenance.UNKNOWN,
    )
    return prov


def collect_pawn_dossier(
    row: dict[str, Any],
    *,
    observation_tick: int | None = None,
) -> PawnDossier | None:
    """Build one PawnDossier from a flat or wrapped colonist row."""
    # Support single wrapped item.
    if "pawn" in row or "colonist" in row:
        flat_list = flatten_colonist_rows([row])
        if not flat_list:
            return None
        row = flat_list[0]

    pawn_id = _as_int(row.get("id") or row.get("pawn_id"))
    if pawn_id is None:
        return None

    work = _work_info(row)
    medical = _medical_info(row)
    social = _social_info(row)
    policies = _policies_info(row)

    skills = _skill_entries(row, work)
    traits = _trait_entries(work, row)
    priorities = _work_priorities(work, row)
    derived_disabled = _derive_disabled_work_types(priorities, skills)
    explicit_incap = _explicit_incapabilities(row)
    health = _health(row, medical)
    needs = _needs(row)
    social_snap = _social(row, social)
    pos_x, pos_z = _position(row)

    current_job = _as_str(work.get("current_job") or row.get("current_job") or row.get("job"))
    has_needs_detail = any(
        v is not None
        for v in (
            needs.sleep,
            needs.comfort,
            needs.joy,
            needs.beauty,
            needs.energy,
            needs.drugs_desire,
            needs.hunger,
        )
    )

    # current_job provenance: observed when string present
    provenance = _provenance_for(
        has_skills=bool(skills),
        has_traits=bool(traits),
        has_priorities=bool(priorities) or current_job is not None,
        has_medical=bool(medical) or bool(health.hediffs) or health.health is not None,
        has_social=bool(social) or bool(social_snap.direct_relations),
        has_needs_detail=has_needs_detail,
        explicit_incap=explicit_incap,
        derived_disabled=derived_disabled,
    )
    if current_job is not None:
        provenance.set("current_job", FieldProvenance.OBSERVED)
    if needs.hunger is not None and not has_needs_detail:
        provenance.set("needs", FieldProvenance.OBSERVED)

    return PawnDossier(
        pawn_id=pawn_id,
        name=_as_str(row.get("name")),
        gender=_as_str(row.get("gender")),
        age=_as_float(row.get("age")),
        position_x=pos_x,
        position_z=pos_z,
        body_size=_as_float(row.get("body_size")),
        mood=_as_float(row.get("mood")),
        needs=needs,
        skills=skills,
        traits=traits,
        work_priorities=priorities,
        current_job=current_job,
        disabled_work_types=derived_disabled,
        explicit_incapabilities=explicit_incap,
        health=health,
        social=social_snap,
        policies=_policies(policies),
        combat=_combat(skills, health),
        backstories=None,
        equipment=None,
        apparel=None,
        species=None,
        xenotype=None,
        genes=None,
        ideology_membership=None,
        ideology_role=None,
        royal_title=None,
        royal_honor=None,
        psylink_level=None,
        psycasts=None,
        mechanitor=None,
        pregnancy=None,
        growth_stage=None,
        observation_tick=observation_tick,
        provenance=provenance,
    )


def collect_pawn_dossiers(
    pawns: list[dict[str, Any]] | object,
    *,
    observation_tick: int | None = None,
) -> PawnDossierBatch:
    """Collect dossiers from ColonyState.pawns or a raw detailed payload list."""
    if isinstance(pawns, list) and pawns and isinstance(pawns[0], dict):
        first = pawns[0]
        if "pawn" in first or "colonist" in first or "detailes" in first:
            rows = flatten_colonist_rows(pawns)
        else:
            rows = [row for row in pawns if isinstance(row, dict)]
    else:
        rows = flatten_colonist_rows(pawns)

    dossiers: list[PawnDossier] = []
    for row in rows:
        dossier = collect_pawn_dossier(row, observation_tick=observation_tick)
        if dossier is not None:
            dossiers.append(dossier)
    dossiers.sort(key=lambda d: d.pawn_id)
    return PawnDossierBatch(
        observation_tick=observation_tick,
        dossiers=dossiers,
    )


def collect_pawn_dossiers_from_state(
    state: Any,
) -> PawnDossierBatch:
    """Collect from ColonyState (or duck-typed object with .pawns / .game_tick)."""
    pawns = getattr(state, "pawns", None) or []
    tick = getattr(state, "game_tick", None)
    tick_i = _as_int(tick)
    return collect_pawn_dossiers(pawns, observation_tick=tick_i)
