from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config.settings import PROJECT_ROOT

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_CONFIGURED = False


def default_log_directory() -> Path:
    configured = os.getenv("GOLDEN_EYE_LOG_DIRECTORY")
    if configured:
        return Path(configured)
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        return base / "GoldenEye" / "logs"
    return PROJECT_ROOT / "logs"


LOG_DIRECTORY: Path = default_log_directory()
LOG_FILE: Path = LOG_DIRECTORY / "golden_eye.log"


def configure_logging(level: str = "INFO") -> logging.Logger:
    global _CONFIGURED, LOG_DIRECTORY, LOG_FILE
    LOG_DIRECTORY = default_log_directory()
    LOG_FILE = LOG_DIRECTORY / "golden_eye.log"
    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    if not _CONFIGURED:
        formatter = logging.Formatter(LOG_FORMAT)
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        file_handler = RotatingFileHandler(
            LOG_FILE, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(console)
        root.addHandler(file_handler)
        _CONFIGURED = True

    return root


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
