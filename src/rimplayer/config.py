from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AiMode(StrEnum):
    NONE = "none"
    NEEDLE = "needle"
    CLOUD = "cloud"
    HYBRID = "hybrid"


class LlmApiMode(StrEnum):
    AUTO = "auto"
    RESPONSES = "responses"
    CHAT_COMPLETIONS = "chat_completions"


class KbMode(StrEnum):
    OFF = "off"
    SHADOW = "shadow"
    ACTIVE = "active"


class RagMode(StrEnum):
    """Global/per-layer RAG ceiling. Reflex has no RAG setting by design."""

    OFF = "off"
    SHADOW = "shadow"
    ACTIVE = "active"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    rimapi_url: str = "http://127.0.0.1:8765"
    rimworld_version: str = "1.5.4063"
    rimworld_steam_app_id: int = 294100
    rimworld_executable: str = r"D:\Games\RimWorld\RimWorldWin64.exe"
    rimworld_steam_executable: str = ""
    rimworld_savedata_dir: Path = Path("runtime/rimworld_data")

    rimplayer_db: Path = Path("runtime/data/rimplayer.sqlite3")
    rimplayer_save_prefix: str = "rimplayer_"

    storyteller: str = "Randy"
    difficulty_display_name: str = "Adventure Story"
    difficulty_def_name: str = "Medium"
    map_size: int = 250

    fast_poll_seconds: float = 1.5
    strategic_min_wall_interval_seconds: float = 20.0
    strategic_refresh_game_ticks: int = 3000

    ai_mode: AiMode = AiMode.HYBRID

    needle_enabled: bool = True
    needle_generation: int = 3
    needle_layers: int = 16
    needle_model_path: str = "runtime/models/needle3_16L.cact"
    needle_weights: str = ""
    needle_min_confidence: float | None = None
    needle_telemetry: int = 0
    do_not_track: int = 1
    needle_context_max_chars: int = 2000
    needle_context_target_chars: int = 1750
    needle_max_new_tokens: int = 128
    needle_tool_index_path: str = "runtime/models/rimworld_needle_tools.idx"

    cloud_enabled: bool = True
    cloud_provider: str = "openrouter"
    openrouter_api_key: str = ""
    openrouter_model: str = "qwen/qwen3.7-flash"
    commander_model: str = "~deepseek/deepseek-flash-latest"
    grand_strategy_model: str = "openai/gpt-5.6-sol-pro"
    council_model: str = "qwen/qwen3.7-flash"
    council_enabled: bool = False
    # Phase 2 (ADR-V2_1-HIERARCHY-THAW-01): OFF until a separate GO after live evidence.
    commitments_enabled: bool = False
    monitoring_enabled: bool = False
    # ADR-V2_1-HIERARCHY-THAW-03: commitments become Needle targets. Needs commitments_enabled.
    commitment_actions_enabled: bool = False
    # ADR-V2_1-NEEDLE-SCHEMA-01: advance_commitment slot tool. Effective only with both flags above.
    needle_commitment_schema_enabled: bool = False
    # ADR-V2_1-FIRE-DOMAIN-01 §4.5: Firefighter guard, back-stop and no ownership claim.
    fire_thaw_enabled: bool = False
    # ADR-V2_1-FOOD-THAW-02: growing-zone identity verification + deterministic meal-bill table.
    food_thaw_02_enabled: bool = False
    # ADR-V2_1-HIERARCHY-THAW-05: offer increase_meal_production to Needle. Effective only with the flag above.
    needle_meal_bill_enabled: bool = False
    # HIERARCHY-THAW-05 §3.10: below this many food days the meal tool is added to Needle's candidates
    # whatever the retrieval domain (only while the flag is effective and a table without a meal bill exists).
    needle_meal_bill_trigger_food_days: float = 3.0
    # ADR-V2_1-HIERARCHY-THAW-07: typed domain-sectioned Council reply without prose fields.
    # Effective only with council_enabled and commitments_enabled (a commitment context is required).
    council_typed_domains_enabled: bool = False
    # ADR-V2_1-HIERARCHY-THAW-07 §3.4-3.5: digest-first packet + bounded read-only domain views.
    # Effective only with council_typed_domains_enabled.
    council_pull_detail_enabled: bool = False
    # Phase 3B Steward chores, one flag per admitted chore (ADR-V2_1-STEWARD-UNFORBID-01 / -BILLS-02).
    steward_unforbid_enabled: bool = False
    steward_bills_enabled: bool = False
    # ADR-V2_1-PHASE4-DIGEST-SCENEGRAPH-01: read-only context only; OFF keeps Council/Needle bytes identical.
    strategic_digest_enabled: bool = False
    scene_graph_enabled: bool = False
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_api_mode: LlmApiMode = LlmApiMode.AUTO
    llm_reasoning_effort: str = "low"

    strategic_epoch_days: float | None = None
    grand_strategy_days: int | None = None
    needle_interval_hours: float = 6.0
    allow_emergency_grand_strategy_reviews: bool = True

    planner_min_wall_interval_seconds: float = 20.0
    planner_game_ticks_interval: int = 15000
    planner_escalate_on_low_confidence: bool = True
    planner_escalate_on_empty_call: bool = True
    planner_escalate_on_validation_failure: bool = True

    save_interval_game_ticks: int = 30000

    max_rimworld_relaunch_attempts: int = 3
    max_load_attempts_per_save: int = 2

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    artifacts_dir: Path = Path("artifacts")
    runtime_dir: Path = Path("runtime")
    # Sibling of ledger DB by default; override via env / Settings (SCR-P50-01).
    intelligence_db_path: Path | None = None

    kb_mode: KbMode = KbMode.SHADOW
    kb_grand_enabled: bool = True
    kb_commander_enabled: bool = True
    kb_needle_enabled: bool = True
    kb_root: Path | None = None
    kb_snapshot_dir: Path | None = None
    kb_grand_context_chars: int = 12000
    kb_commander_context_chars: int = 4000
    kb_needle_context_chars: int = 350
    kb_top_k: int = 12

    # Hybrid strategy RAG (RAG-INTEGRATION-02). Read-only overlay; never reaches RIMAPI.
    # Global rag_mode is a ceiling; per-layer modes cannot exceed it at integration time.
    rag_mode: RagMode = RagMode.SHADOW
    rag_grand: RagMode = RagMode.SHADOW
    rag_commander: RagMode = RagMode.SHADOW
    rag_needle: RagMode = RagMode.OFF
    rag_runtime_dir: Path | None = None
    rag_lexical_top_n: int = 40
    rag_vector_top_n: int = 40
    rag_grand_top_k: int = 12
    rag_commander_top_k: int = 8
    rag_needle_top_k: int = 3
    rag_fusion_lexical_weight: float = 0.55
    rag_fusion_semantic_weight: float = 0.45
    rag_fusion_metadata_bonus: float = 0.1
    rag_fusion_confidence_bonus_scale: float = 0.1
    rag_recency_penalty: float = 0.05
    rag_grand_context_chars: int = 6000
    rag_commander_context_chars: int = 2000
    rag_needle_context_chars: int = 500
    rag_deadline_grand_ms: int = 250
    rag_deadline_commander_ms: int = 200
    rag_deadline_needle_ms: int = 100
    # Pinned to Agent C MiniLM ONNX identity (Xenova/all-MiniLM-L6-v2 @ 384-d).
    rag_embedding_model_id: str = "Xenova/all-MiniLM-L6-v2"
    rag_embedding_model_revision: str = "751bff37182d3f1213fa05d7196b954e230abad9"
    rag_embedding_dimension: int = 384
    rag_embedding_cache_dir: Path | None = None
    rag_vector_enabled: bool = False

    @field_validator("needle_min_confidence", mode="before")
    @classmethod
    def _empty_confidence_is_none(cls, value: object) -> object:
        if value == "" or value is None:
            return None
        return value

    @field_validator("ai_mode", mode="before")
    @classmethod
    def _normalize_ai_mode(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() == "none":
            return AiMode.NONE
        return value

    @field_validator("strategic_epoch_days", mode="before")
    @classmethod
    def _epoch_days(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError("strategic_epoch_days must be 0.5 to 60")
        days = float(value)
        if days < 0.5 or days > 60:
            raise ValueError("strategic_epoch_days must be 0.5 to 60")
        return days

    @field_validator("grand_strategy_days", mode="before")
    @classmethod
    def _grand_days(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("grand_strategy_days must be 1 to 360")
        days = int(value)
        if days < 1 or days > 360:
            raise ValueError("grand_strategy_days must be 1 to 360")
        return days

    @field_validator("needle_interval_hours", mode="before")
    @classmethod
    def _needle_hours(cls, value: object) -> object:
        if value is None or value == "":
            return 6.0
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError("needle_interval_hours must be 1 to 24")
        hours = float(value)
        if hours < 1 or hours > 24:
            raise ValueError("needle_interval_hours must be 1 to 24")
        return hours

    @field_validator("difficulty_def_name", mode="before")
    @classmethod
    def _difficulty_def_name_not_label(cls, value: object) -> object:
        text = str(value or "").strip()
        if not text or " " in text:
            return "Medium"
        return text

    def isolated_savedata_dir(self) -> Path:
        path = self.rimworld_savedata_dir
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()

    def db_path(self) -> Path:
        path = self.rimplayer_db
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()

    def intelligence_db(self) -> Path:
        """Resolved intelligence SQLite path (never touches Ludeon profile)."""
        path = self.intelligence_db_path
        if path is None:
            return self.db_path().parent / "intelligence.db"
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()


_SETTINGS: Settings | None = None


def get_settings() -> Settings:
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = Settings()
    return _SETTINGS


def reset_settings() -> None:
    global _SETTINGS
    _SETTINGS = None


def difficulty_def_name_for_start(settings: Settings | None = None) -> str:
    """DifficultyDef defName for POST /game/start. Never a display label."""
    cfg = settings or get_settings()
    raw = (cfg.difficulty_def_name or "").strip()
    if raw and " " not in raw:
        return raw
    return "Medium"


def rimapi_candidate_urls(configured_url: str) -> list[str]:
    """Probe order: configured RIMAPI_URL, then 127.0.0.1, [::1], localhost.

    Duplicates are skipped. The configured URL is never rewritten.
    """
    configured = configured_url.strip().rstrip("/")
    parsed = urlparse(configured)
    scheme = parsed.scheme or "http"
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    ordered = [
        configured,
        f"{scheme}://127.0.0.1:{port}",
        f"{scheme}://[::1]:{port}",
        f"{scheme}://localhost:{port}",
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for url in ordered:
        key = url.rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(url.rstrip("/"))
    return unique
