"""Soak harness constants (Track I / plan §§16–37)."""

from __future__ import annotations

from rimplayer.grand_strategy.cadence import TICKS_PER_DAY

DEFAULT_TARGET_DAYS = 50
TARGET_ELAPSED_TICKS = DEFAULT_TARGET_DAYS * TICKS_PER_DAY  # 3_000_000
assert TARGET_ELAPSED_TICKS == 3_000_000

# Day milestones for checkpoint reports + production saves (I017–I019).
CHECKPOINT_DAYS: tuple[int, ...] = (0, 2, 5, 10, 20, 30, 40, 50)

# Production cadence for the 50-day soak (not hierarchy smoke).
SOAK_GRAND_DAYS = 10
SOAK_COMMANDER_DAYS = 2.0
SOAK_NEEDLE_HOURS = 6.0

# Tick stall / no-progress wall clock (I011–I012). Exclude intentional pause owners.
TICK_STALL_WALL_SECONDS_MIN = 30.0
TICK_STALL_WALL_SECONDS_MAX = 60.0
TICK_STALL_WALL_SECONDS = 45.0  # midpoint default

# Intentional pause owners that do not count as tick stall (I012).
INTENTIONAL_PAUSE_OWNERS = frozenset(
    {
        "NONE",
        "COMMANDER_REVIEW",
        "GRAND_STRATEGY_REVIEW",
        "BLOCKING_DIALOG",
    }
)
# Stall diagnosis excludes these owners from "stuck" (game is intentionally paused).
STALL_EXEMPT_PAUSE_OWNERS = frozenset(
    {
        "COMMANDER_REVIEW",
        "GRAND_STRATEGY_REVIEW",
        "BLOCKING_DIALOG",
    }
)

# Dashboard: one bounded restart allowed near start (I027).
DASHBOARD_HEALTH_TIMEOUT_S = 30.0
DASHBOARD_RESTART_BUDGET = 1
DEFAULT_DASHBOARD_PORT = 8787

# Action / planner spam windows.
ACTION_SPAM_REPEAT_LIMIT = 5
PLANNER_SPAM_REPEAT_LIMIT = 3
PENDING_VERIFICATION_HORIZON_TICKS = 15_000

ARTIFACT_ROOT_NAME = "soak50"
LOCK_FILENAME = "soak50_lock.json"
IN_FLIGHT_FILENAME = "IN_FLIGHT.json"
PROGRESS_FILENAME = "progress.jsonl"
MANIFEST_FILENAME = "manifest.json"
FINAL_STATE_FILENAME = "final_state.json"
REPORT_FILENAME = "SOAK50_REPORT.md"
METRICS_FILENAME = "metrics.json"
FAILURES_FILENAME = "failures.json"
DASHBOARD_HEALTH_FILENAME = "dashboard_health.jsonl"
CONTROLLER_HEALTH_FILENAME = "controller_health.jsonl"
CHECKPOINTS_DIRNAME = "checkpoints"
CRASH_ARTIFACT_FILENAME = "controller_crash.json"

# Result classes (plan §§20–28).
RESULT_CLEAN_PASS = "CLEAN_50D_PASS"
RESULT_COLONY_WIPE = "COLONY_WIPE"
RESULT_ENGINEERING_FAIL = "ENGINEERING_FAIL"
RESULT_COMPLETED_WITH_RECOVERY = "COMPLETED_WITH_RECOVERY"
RESULT_REFUSED = "REFUSED"
RESULT_HARNESS_ONLY = "HARNESS_OFFLINE_READY"

# Watchdog failure codes.
WD_TICK_STALL = "TICK_STALL"
WD_ACTION_NO_EFFECT_LOOP = "ACTION_NO_EFFECT_LOOP"
WD_PLANNER_SPAM = "PLANNER_SPAM"
WD_PENDING_HORIZON = "PENDING_ACTIONS_PAST_HORIZON"
WD_DB_UNHEALTHY = "DB_UNHEALTHY"
WD_DASHBOARD_UNHEALTHY = "DASHBOARD_UNHEALTHY"
WD_CLOUD_TIMEOUT = "CLOUD_TIMEOUT_BOUNDED"
WD_NEEDLE_TIMEOUT = "NEEDLE_TIMEOUT_BOUNDED"
WD_RAG_DEGRADED = "RAG_DEGRADED_CONTINUE"
