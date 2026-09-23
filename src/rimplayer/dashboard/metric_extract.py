"""Optional long-run metric values for dashboard_metric_samples.

Missing evidence → None (not recorded). A real observed zero stays 0.
Does not invent values from DerivedMetrics defaults.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from rimplayer.state import ColonyState

# Existing sampler cadence (F017–F018). 50 elapsed days = 3_000_000 ticks.
METRIC_GAP_TICKS = 500
SOAK50_TARGET_TICKS = 3_000_000
# Rough bytes per sample row once extended columns are present (nullable numerics + short text).
_BYTES_PER_SAMPLE_ESTIMATE = 280


@dataclass(frozen=True)
class MetricSampleValues:
    """Flat sample payload. None means omit / store SQL NULL."""

    population: int | None = None
    food_days: float | None = None
    outside_temperature: float | None = None
    active_critical_alerts: int | None = None
    active_high_alerts: int | None = None
    combat_phase: str | None = None
    power_generation: float | None = None
    power_demand: float | None = None
    power_margin: float | None = None
    critical_unpowered: int | None = None
    wealth: float | None = None
    research_project: str | None = None
    research_progress: float | None = None
    medicine: float | None = None
    meal_count: int | None = None
    raw_food_count: int | None = None
    population_downed: int | None = None
    hostile_count: int | None = None
    under_attack: int | None = None
    grand_status: str | None = None
    commander_status: str | None = None
    needle_runtime: str | None = None
    ai_mode: str | None = None
    grand_latency_ms: float | None = None
    commander_latency_ms: float | None = None
    needle_latency_ms: float | None = None
    rag_mode: str | None = None
    rag_latency_ms: float | None = None
    rag_selected_count: int | None = None
    loop_duration_ms: float | None = None
    controller_loop_ms: float | None = None
    intelligence_refresh_ms: float | None = None
    observer_poll_latency_ms: float | None = None
    get_count_per_min: float | None = None
    mutation_count_per_min: float | None = None
    controller_rss_mb: float | None = None
    dashboard_rss_mb: float | None = None
    sqlite_size_mb: float | None = None
    log_size_mb: float | None = None

    def as_record(self) -> dict[str, Any]:
        """Ledger-writable fields only. SCR-reserved keys stay out until integrator lands columns."""
        record = asdict(self)
        record.pop("controller_loop_ms", None)
        record.pop("intelligence_refresh_ms", None)
        return record


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _first_float(mapping: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        if key not in mapping:
            continue
        parsed = _as_float(mapping.get(key))
        if parsed is not None:
            return parsed
    return None


def _temperature(state: ColonyState) -> float | None:
    weather = state.weather
    for key in ("temperature", "outdoor_temperature", "outdoorTemp"):
        if key not in weather:
            continue
        value = _as_float(weather.get(key))
        if value is not None:
            return value
    return None


def _alert_counts(state: ColonyState) -> tuple[int, int]:
    critical = 0
    high = 0
    for row in state.alerts:
        if not isinstance(row, dict):
            continue
        label = str(row.get("priority") or "").lower()
        if "crit" in label:
            critical += 1
        elif "high" in label:
            high += 1
    return critical, high


def _power_generation(power: dict[str, Any]) -> float | None:
    return _first_float(power, "current_power", "total_possible_power", "current", "generation", "output")


def _power_demand(power: dict[str, Any]) -> float | None:
    return _first_float(power, "total_consumption", "needed", "demand", "consumption")


def _power_margin(power: dict[str, Any]) -> float | None:
    direct = _first_float(power, "margin", "net", "power_margin", "currentNetPower")
    if direct is not None:
        return direct
    generation = _power_generation(power)
    demand = _power_demand(power)
    if generation is not None and demand is not None:
        return generation - demand
    return None


def _critical_unpowered(power: dict[str, Any]) -> int | None:
    direct = _as_int(power.get("critical_unpowered"))
    if direct is not None:
        return direct
    direct = _as_int(power.get("unpowered_count"))
    if direct is not None:
        return direct
    consumers = _as_int(power.get("consume_power_buildings"))
    powered = _as_int(power.get("consumption_power_on"))
    if consumers is not None and powered is not None:
        return max(0, consumers - powered)
    return None


def _wealth(resources: dict[str, Any]) -> float | None:
    if "wealth" not in resources:
        return None
    return _as_float(resources.get("wealth"))


def _medicine(resources: dict[str, Any]) -> float | None:
    if "medicine" in resources:
        return _as_float(resources.get("medicine"))
    critical = resources.get("critical_resources")
    if isinstance(critical, dict) and "medicine_total" in critical:
        return _as_float(critical.get("medicine_total"))
    return None


def _research_project(research: dict[str, Any]) -> str | None:
    current = research.get("current")
    if isinstance(current, str) and current.strip():
        return current.strip()
    if isinstance(current, dict):
        for key in ("name", "def_name", "label", "project"):
            text = current.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
    progress = research.get("progress")
    if isinstance(progress, dict):
        for key in ("name", "def_name", "label", "project"):
            text = progress.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
    if isinstance(progress, str) and progress.strip():
        return progress.strip()
    return None


def _research_progress(research: dict[str, Any]) -> float | None:
    progress = research.get("progress")
    if isinstance(progress, int | float) and not isinstance(progress, bool):
        return float(progress)
    if isinstance(progress, dict):
        for key in ("progress", "percent", "fraction", "finishedPercent", "progress_pct"):
            if key not in progress:
                continue
            parsed = _as_float(progress.get(key))
            if parsed is not None:
                return parsed
    for key in ("percent", "fraction", "finishedPercent", "progress_pct"):
        if key not in research:
            continue
        parsed = _as_float(research.get(key))
        if parsed is not None:
            return parsed
    return None


def _meal_raw_counts(things: list[dict[str, Any]] | None) -> tuple[int | None, int | None]:
    if things is None:
        return None, None
    meals = 0
    raw = 0
    for row in things:
        if not isinstance(row, dict):
            continue
        name = str(row.get("def_name") or row.get("defName") or row.get("def") or "")
        lower = name.lower()
        stack = _as_int(row.get("stack_count") or row.get("stackCount") or row.get("count")) or 1
        if lower.startswith("meal") or "meal" in lower:
            meals += max(stack, 0)
        elif lower.startswith("raw") or lower.startswith("meat_"):
            raw += max(stack, 0)
    return meals, raw


def _downed_count(state: ColonyState) -> int | None:
    seen = False
    count = 0
    for pawn in state.living():
        if "downed" not in pawn or pawn.get("downed") is None:
            continue
        seen = True
        if pawn.get("downed") is True:
            count += 1
    return count if seen else None


def _extra_float(extra: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        if key not in extra:
            continue
        parsed = _as_float(extra.get(key))
        if parsed is not None:
            return parsed
    return None


def _extra_int(extra: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key not in extra:
            continue
        parsed = _as_int(extra.get(key))
        if parsed is not None:
            return parsed
    return None


def _extra_text(extra: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        raw = extra.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _file_size_mb(path: Path | None) -> float | None:
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        return path.stat().st_size / (1024.0 * 1024.0)
    except OSError:
        return None


def _process_rss_mb() -> float | None:
    try:
        import psutil  # type: ignore[import-untyped]

        rss = float(psutil.Process().memory_info().rss)
        return rss / (1024.0 * 1024.0)
    except Exception:
        pass
    try:
        # Unix-only; attribute presence varies by platform stubs.
        import resource as resource_mod

        getrusage = getattr(resource_mod, "getrusage", None)
        rusage_self = getattr(resource_mod, "RUSAGE_SELF", None)
        if getrusage is None or rusage_self is None:
            return None
        usage = float(getrusage(rusage_self).ru_maxrss)
        # Linux: kilobytes; macOS: bytes.
        if usage > 10_000_000:
            return usage / (1024.0 * 1024.0)
        return usage / 1024.0
    except Exception:
        return None


def projected_50d_sample_rows(*, gap_ticks: int = METRIC_GAP_TICKS) -> int:
    """F019: bounded cadence → row count for 50 elapsed days."""
    gap = max(1, int(gap_ticks))
    return SOAK50_TARGET_TICKS // gap


def estimate_metric_table_mb(
    *,
    rows: int | None = None,
    gap_ticks: int = METRIC_GAP_TICKS,
    bytes_per_row: int = _BYTES_PER_SAMPLE_ESTIMATE,
) -> float:
    """F020: rough SQLite growth for metric samples alone."""
    count = projected_50d_sample_rows(gap_ticks=gap_ticks) if rows is None else max(0, int(rows))
    return (count * max(1, bytes_per_row)) / (1024.0 * 1024.0)


def extract_metric_sample(
    state: ColonyState,
    *,
    extra: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
    log_path: Path | None = None,
    include_process_rss: bool = True,
) -> MetricSampleValues:
    """Build one metric sample. Absent evidence stays None."""
    extra = extra or {}
    power = state.power if isinstance(state.power, dict) else {}
    resources = state.resources if isinstance(state.resources, dict) else {}
    research = state.research if isinstance(state.research, dict) else {}
    critical, high = _alert_counts(state)
    meals, raw = _meal_raw_counts(state.things if isinstance(state.things, list) else None)

    under_attack: int | None
    if state.derived.under_attack is True:
        under_attack = 1
    elif state.derived.under_attack is False:
        # Only treat as observed zero when hostiles/alerts were part of this state shape.
        under_attack = 0
    else:
        under_attack = None

    return MetricSampleValues(
        population=state.derived.living_colonists,
        food_days=state.derived.food_days,
        outside_temperature=_temperature(state),
        active_critical_alerts=critical,
        active_high_alerts=high,
        combat_phase=state.combat_phase.value if state.combat_phase is not None else None,
        power_generation=_power_generation(power),
        power_demand=_power_demand(power),
        power_margin=_power_margin(power),
        critical_unpowered=_critical_unpowered(power),
        wealth=_wealth(resources),
        research_project=_research_project(research),
        research_progress=_research_progress(research),
        medicine=_medicine(resources),
        meal_count=meals,
        raw_food_count=raw,
        population_downed=_downed_count(state),
        hostile_count=state.derived.hostile_count,
        under_attack=under_attack,
        grand_status=_extra_text(extra, "grand_strategy_phase", "grand_status"),
        commander_status=_extra_text(extra, "commander_status"),
        needle_runtime=_extra_text(extra, "needle_runtime"),
        ai_mode=_extra_text(extra, "ai_health", "ai_mode"),
        grand_latency_ms=_extra_float(extra, "grand_latency_ms"),
        commander_latency_ms=_extra_float(extra, "commander_latency_ms"),
        needle_latency_ms=_extra_float(extra, "needle_latency_ms"),
        rag_mode=_extra_text(extra, "rag_mode"),
        rag_latency_ms=_extra_float(extra, "rag_latency_ms"),
        rag_selected_count=_extra_int(extra, "rag_selected_count"),
        loop_duration_ms=_extra_float(extra, "loop_duration_ms", "controller_loop_ms"),
        controller_loop_ms=_extra_float(extra, "controller_loop_ms", "loop_duration_ms"),
        intelligence_refresh_ms=_extra_float(extra, "intelligence_refresh_ms"),
        observer_poll_latency_ms=_extra_float(extra, "observer_poll_latency_ms"),
        get_count_per_min=_extra_float(extra, "get_count_per_min"),
        mutation_count_per_min=_extra_float(extra, "mutation_count_per_min"),
        controller_rss_mb=_process_rss_mb() if include_process_rss else _extra_float(extra, "controller_rss_mb"),
        dashboard_rss_mb=_extra_float(extra, "dashboard_rss_mb"),
        sqlite_size_mb=_file_size_mb(sqlite_path),
        log_size_mb=_file_size_mb(log_path),
    )
