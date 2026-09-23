"""50-day soak harness (Track I). Build/test offline; live run only after PRE50_READY.

Does not register ``soak50_lock.json`` until the coordinator sets PRE50_READY.
Does not inject scenarios. Production behavior after start.
"""

from __future__ import annotations

from rimplayer.qualification.soak.classify import SoakResultClass, classify_soak_result
from rimplayer.qualification.soak.constants import (
    CHECKPOINT_DAYS,
    DEFAULT_TARGET_DAYS,
    TARGET_ELAPSED_TICKS,
    TICK_STALL_WALL_SECONDS,
)
from rimplayer.qualification.soak.elapsed import elapsed_days, elapsed_ticks, target_reached
from rimplayer.qualification.soak.lock import (
    SoakLockError,
    build_lock_payload,
    load_lock,
    lock_path,
    register_soak50_lock,
    require_pre50_ready,
)
from rimplayer.qualification.soak.runner import (
    SoakHarnessRefused,
    run_soak_offline_self_check,
    run_soak_phase,
)

__all__ = [
    "CHECKPOINT_DAYS",
    "DEFAULT_TARGET_DAYS",
    "SoakHarnessRefused",
    "SoakLockError",
    "SoakResultClass",
    "TARGET_ELAPSED_TICKS",
    "TICK_STALL_WALL_SECONDS",
    "build_lock_payload",
    "classify_soak_result",
    "elapsed_days",
    "elapsed_ticks",
    "load_lock",
    "lock_path",
    "register_soak50_lock",
    "require_pre50_ready",
    "run_soak_offline_self_check",
    "run_soak_phase",
    "target_reached",
]
