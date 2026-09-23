from __future__ import annotations

import logging
import sys
from pathlib import Path

from rimplayer.config import Settings, get_settings

_CONFIGURED = False


def setup_logging(settings: Settings | None = None, *, level: str | None = None) -> None:
    global _CONFIGURED
    cfg = settings or get_settings()
    log_level = (level or cfg.log_level).upper()
    log_dir = Path("runtime/logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_dir / "rimplayer.log", encoding="utf-8"),
    ]
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    if not _CONFIGURED:
        setup_logging()
    return logging.getLogger(name)
