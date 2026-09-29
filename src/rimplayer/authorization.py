from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, RootModel, ValidationError

from rimplayer.food_thaw import food_thaw_02_enabled
from rimplayer.models import (
    FACTION_INFO_DIALOG_TYPE,
    BedRestRequest,
    BillAddMealRequest,
    BillAddQuery,
    BillAddRequest,
    BillSuspendRequest,
    BillTargetQuery,
    BillUpdateRequest,
    BlueprintPlaceRequest,
    BuildingPowerQuery,
    DesignateAreaRequest,
    DraftStatusRequest,
    EmptyJsonBody,
    EquipJobQuery,
    FactionInfoDialogCloseRequest,
    ForbiddenToggleRequest,
    GameLoadRequest,
    GameSaveRequest,
    GameSpeedQuery,
    GameStartRequest,
    GrowingZoneCreateRequest,
    GrowingZoneCreateWireRequest,
    JsonBoolBody,
    MedicalTendRequest,
    NameFactionAndSettlementRequest,
    NameFactionRequest,
    NameSettlementRequest,
    PawnJobRequest,
    ResearchTargetQuery,
    StockpileCreateRequest,
    StockpileDeleteQuery,
    StockpileUpdateRequest,
    WindowCloseRequest,
    WorkPriorityRequest,
    ZoneCheckRequest,
)


class AuthorizationError(ValueError):
    pass


class AllowedMutation:
    def __init__(
        self,
        *,
        method: str,
        route: str,
        request_model: type[BaseModel],
        semantics: set[str],
        query_model: type[BaseModel] | None = None,
        allowed_enums: Mapping[str, set[str]] | None = None,
        diagnostic_only: bool = False,
        semantic_request_models: Mapping[str, type[BaseModel]] | None = None,
        semantic_sources: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        self.method = method.upper()
        self.route = route
        self.request_model = request_model
        self.semantics = frozenset(semantics)
        self.query_model = query_model
        self.allowed_enums = dict(allowed_enums or {})
        self.diagnostic_only = diagnostic_only
        self.semantic_request_models = dict(semantic_request_models or {})
        self.semantic_sources = dict(semantic_sources or {})

    def key(self) -> tuple[str, str]:
        return (self.method, self.route)

    def request_model_for(self, semantic: str) -> type[BaseModel]:
        return self.semantic_request_models.get(semantic, self.request_model)


FORBIDDEN_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/v1/pawn/edit/health"),
        ("POST", "/api/extensions/rimplayer-test/injure"),
        ("POST", "/api/extensions/rimplayer-test/fire"),
        ("POST", "/api/extensions/rimplayer-test/extinguish-fire"),
        ("POST", "/api/extensions/rimplayer-test/food-deplete"),
        ("POST", "/api/extensions/rimplayer-test/clear-manhunters"),
        ("POST", "/api/extensions/rimplayer-test/set-temperature"),
        ("POST", "/api/extensions/rimplayer-test/clear-temperature"),
        ("POST", "/api/extensions/rimplayer-test/create-power-fixture"),
        ("POST", "/api/extensions/rimplayer-test/destroy-power-fixture"),
        ("POST", "/api/extensions/rimplayer-test/create-temperature-shelter-fixture"),
        ("POST", "/api/extensions/rimplayer-test/destroy-temperature-shelter-fixture"),
        ("POST", "/api/v1/pawn/edit/needs"),
        ("POST", "/api/v1/pawn/edit/skills"),
        ("POST", "/api/v1/pawn/edit/traits"),
        ("POST", "/api/v1/pawn/edit/basic"),
        ("POST", "/api/v1/pawn/edit/inventory"),
        ("POST", "/api/v1/pawn/edit/apparel"),
        ("POST", "/api/v1/pawn/edit/position"),
        ("POST", "/api/v1/pawn/edit/faction"),
        ("POST", "/api/v1/pawn/spawn"),
        ("POST", "/api/v1/item/spawn"),
        ("POST", "/api/v1/incident/trigger"),
        ("POST", "/api/v1/map/weather/change"),
        ("POST", "/api/v1/faction/change/goodwill"),
        ("POST", "/api/v1/faction/goodwill"),
        ("POST", "/api/v1/builder/paste"),
        ("POST", "/api/v1/builder/copy"),
        ("POST", "/api/v1/map/destroy/corpses"),
        ("POST", "/api/v1/map/destroy/forbidden"),
        ("POST", "/api/v1/map/destroy/rect"),
        ("POST", "/api/v1/map/repair/positions"),
        ("POST", "/api/v1/map/repair/rect"),
        ("POST", "/api/v1/map/droppod"),
        ("POST", "/api/v1/dev/console"),
        ("POST", "/api/v1/dev/stuff/color"),
        ("POST", "/api/v1/dev/materials-atlas/clear"),
        ("POST", "/api/v1/mods/configure"),
        ("POST", "/api/v1/game/start/devquick"),
        ("POST", "/api/v1/pawns/interactions/force"),
        ("POST", "/api/v1/pawns/relations/add"),
        ("DELETE", "/api/v1/pawns/relations/remove"),
        ("POST", "/api/v1/item/change/image"),
        ("POST", "/api/v1/lords/create"),
    }
)

FORBIDDEN_STATUS_FIELDS = frozenset({"kill", "resurrect", "health", "needs", "stats", "skills"})

ALLOWED_DIRECT_JOBS = frozenset(
    {"Goto", "Equip", "AttackMelee", "AttackStatic", "Wait_Combat"}
)

_MUTATIONS: dict[tuple[str, str], AllowedMutation] = {}
_BY_SEMANTIC: dict[str, AllowedMutation] = {}


def _register(mutation: AllowedMutation) -> AllowedMutation:
    _MUTATIONS[mutation.key()] = mutation
    for semantic in mutation.semantics:
        _BY_SEMANTIC[semantic] = mutation
    return mutation


_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/pawn/edit/status",
        request_model=DraftStatusRequest,
        semantics={"set_draft"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/colonist/work-priority",
        request_model=WorkPriorityRequest,
        semantics={"set_work_priority"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/jobs/make/equip",
        request_model=EmptyJsonBody,
        query_model=EquipJobQuery,
        semantics={"equip_specialized"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/pawn/job",
        request_model=PawnJobRequest,
        semantics={"direct_pawn_job", "equip_generic_job", "goto", "seek_temperature_safety", "attack"},
        allowed_enums={"job_def": set(ALLOWED_DIRECT_JOBS)},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/pawn/medical/tend",
        request_model=MedicalTendRequest,
        semantics={"medical_tend"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/pawn/medical/bed-rest",
        request_model=BedRestRequest,
        semantics={"bed_rest"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/map/zone/stockpile",
        request_model=StockpileCreateRequest,
        semantics={"stockpile_create"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/map/zone/stockpile/update",
        request_model=StockpileUpdateRequest,
        semantics={"stockpile_update"},
    )
)
_register(
    AllowedMutation(
        method="DELETE",
        route="/api/v1/map/zone/stockpile/delete",
        request_model=EmptyJsonBody,
        query_model=StockpileDeleteQuery,
        semantics={"stockpile_delete"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/map/zone/growing",
        request_model=GrowingZoneCreateRequest,
        semantics={"growing_zone_create"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/builder/blueprint",
        request_model=BlueprintPlaceRequest,
        semantics={"blueprint_place"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/builder/check-zone",
        request_model=ZoneCheckRequest,
        semantics={"zone_validate"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/order/designate/area",
        request_model=DesignateAreaRequest,
        semantics={"designate_area", "tree_harvest", "safe_hunt"},
        allowed_enums={"type": {"harvest", "hunt", "mine", "deconstruct"}},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/buildings/bills/add",
        request_model=BillAddRequest,
        query_model=BillAddQuery,
        semantics={"bill_add"},
    )
)
_register(
    AllowedMutation(
        method="PUT",
        route="/api/v1/buildings/bill/update",
        request_model=BillUpdateRequest,
        query_model=BillTargetQuery,
        semantics={"bill_update"},
    )
)
_register(
    AllowedMutation(
        method="PUT",
        route="/api/v1/buildings/bill/suspend",
        request_model=BillSuspendRequest,
        query_model=BillTargetQuery,
        semantics={"bill_suspend"},
    )
)
_register(
    AllowedMutation(
        method="DELETE",
        route="/api/v1/buildings/bill/remove",
        request_model=EmptyJsonBody,
        query_model=BillTargetQuery,
        semantics={"bill_delete"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/speed",
        request_model=EmptyJsonBody,
        query_model=GameSpeedQuery,
        semantics={"set_speed", "pause"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/save",
        request_model=GameSaveRequest,
        semantics={"save_game"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/load",
        request_model=GameLoadRequest,
        semantics={"load_game"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/start",
        request_model=GameStartRequest,
        semantics={"start_game"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/main-menu",
        request_model=EmptyJsonBody,
        semantics={"main_menu"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/quit",
        request_model=EmptyJsonBody,
        semantics={"quit_game"},
    )
)
# ADR-V2_1-DIALOGS-THAW-01: only these sources may close the faction-info dialog.
FACTION_INFO_DIALOG_CLOSE_SOURCES: frozenset[str] = frozenset({"lifecycle", "dialog_qualification"})

_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/ui/window/close",
        request_model=WindowCloseRequest,
        semantics={"close_window", "close_faction_info_dialog"},
        semantic_request_models={"close_faction_info_dialog": FactionInfoDialogCloseRequest},
        semantic_sources={"close_faction_info_dialog": FACTION_INFO_DIALOG_CLOSE_SOURCES},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/extensions/rimplayer-bridge/naming/faction",
        request_model=NameFactionRequest,
        semantics={"name_faction"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/extensions/rimplayer-bridge/naming/settlement",
        request_model=NameSettlementRequest,
        semantics={"name_settlement"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/extensions/rimplayer-bridge/naming/faction-and-settlement",
        request_model=NameFactionAndSettlementRequest,
        semantics={"name_faction_and_settlement"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/research/target",
        request_model=EmptyJsonBody,
        query_model=ResearchTargetQuery,
        semantics={"set_research"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/research/stop",
        request_model=EmptyJsonBody,
        semantics={"stop_research"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/map/building/power",
        request_model=EmptyJsonBody,
        query_model=BuildingPowerQuery,
        semantics={"toggle_building_power"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/things/set-forbidden",
        request_model=ForbiddenToggleRequest,
        semantics={"set_forbidden"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/game/settings/toggle/run-in-background",
        request_model=JsonBoolBody,
        semantics={"run_in_background"},
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/cache/clear",
        request_model=EmptyJsonBody,
        semantics={"cache_clear"},
        diagnostic_only=True,
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/cache/disable",
        request_model=EmptyJsonBody,
        semantics={"cache_disable"},
        diagnostic_only=True,
    )
)
_register(
    AllowedMutation(
        method="POST",
        route="/api/v1/cache/enable",
        request_model=EmptyJsonBody,
        semantics={"cache_enable"},
        diagnostic_only=True,
    )
)

# ADR-V2_1-FOOD-THAW-02 §3.2/§3.4: stricter wire DTOs, active only with food_thaw_02_enabled.
_FOOD_THAW_02_MODELS: dict[str, type[BaseModel]] = {
    "growing_zone_create": GrowingZoneCreateWireRequest,
    "bill_add": BillAddMealRequest,
}

DIAGNOSTIC_GET_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {("GET", "/api/v1/cache/status")}
)


def allowed_mutations() -> dict[tuple[str, str], AllowedMutation]:
    return dict(_MUTATIONS)


def mutation_for_semantic(semantic: str) -> AllowedMutation | None:
    return _BY_SEMANTIC.get(semantic)


def _generic_close_reaches_faction_info_dialog(body: Mapping[str, Any]) -> bool:
    """RIMAPI closes every force-pause window on an empty list and matches types by substring."""
    types = body.get("window_types")
    if not types:
        return True
    target = FACTION_INFO_DIALOG_TYPE.lower()
    return any(str(item).strip().lower() in target for item in types)


def authorize(
    method: str,
    route: str,
    *,
    semantic: str,
    body: Mapping[str, Any] | bool | None = None,
    query: Mapping[str, Any] | None = None,
    diagnostic_probe: bool = False,
    source: str | None = None,
) -> tuple[AllowedMutation, Any, dict[str, Any] | None]:
    method_u = method.upper()
    key = (method_u, route)
    if key in FORBIDDEN_ROUTES:
        raise AuthorizationError(f"forbidden route {method_u} {route}")
    allowed = _MUTATIONS.get(key)
    if allowed is None:
        raise AuthorizationError(f"route not in allowlist: {method_u} {route}")
    if semantic not in allowed.semantics:
        raise AuthorizationError(
            f"semantic {semantic!r} is not permitted for {method_u} {route}"
        )
    if allowed.diagnostic_only and not diagnostic_probe:
        raise AuthorizationError(
            f"diagnostic-only route {method_u} {route} is not permitted in gameplay"
        )
    permitted_sources = allowed.semantic_sources.get(semantic)
    if permitted_sources is not None and source not in permitted_sources:
        raise AuthorizationError(
            f"source {source!r} may not emit {semantic!r}; permitted {sorted(permitted_sources)}"
        )
    request_model = allowed.request_model_for(semantic)
    if food_thaw_02_enabled():
        request_model = _FOOD_THAW_02_MODELS.get(semantic, request_model)
    query_payload = dict(query or {})
    dumped_query: dict[str, Any] | None = None
    if issubclass(request_model, RootModel):
        try:
            typed_root = request_model.model_validate(body)
            dumped_body: Any = typed_root.model_dump()
        except ValidationError as exc:
            raise AuthorizationError(str(exc)) from exc
    else:
        if body is not None and not isinstance(body, Mapping):
            raise AuthorizationError("JSON object body required")
        payload = dict(body or {})
        for forbidden in FORBIDDEN_STATUS_FIELDS:
            if forbidden in payload:
                raise AuthorizationError(f"forbidden field {forbidden!r}")
        try:
            typed_body = request_model.model_validate(payload or {})
            dumped_body = typed_body.model_dump(exclude_none=True)
            extra_check = set(payload) - set(type(typed_body).model_fields)
            if extra_check:
                raise AuthorizationError(f"unknown fields: {sorted(extra_check)}")
        except ValidationError as exc:
            raise AuthorizationError(str(exc)) from exc
        if semantic == "close_window" and _generic_close_reaches_faction_info_dialog(dumped_body):
            raise AuthorizationError(
                f"close_window may not reach {FACTION_INFO_DIALOG_TYPE}; "
                "name explicit window types (ADR-V2_1-DIALOGS-THAW-01)"
            )
    if allowed.query_model is not None:
        try:
            typed_query = allowed.query_model.model_validate(query_payload)
            dumped_query = typed_query.model_dump(exclude_none=True)
        except ValidationError as exc:
            raise AuthorizationError(str(exc)) from exc
    elif query_payload:
        raise AuthorizationError(f"query not permitted for {method_u} {route}")
    if isinstance(dumped_body, dict):
        for field, values in allowed.allowed_enums.items():
            current = dumped_body.get(field)
            if current is not None and current not in values:
                raise AuthorizationError(f"{field}={current!r} is not in {sorted(values)}")
    return allowed, dumped_body, dumped_query
