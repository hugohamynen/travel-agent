"""Minimal logging configuration for CLI runs.

Kept intentionally simple — stdlib logging with readable stderr output and a
rolling `logs/ascraper.log` file. Can be swapped for JSON / structlog later
without touching callers.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys

from ascraper import config

_configured = False

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATEFMT = "%H:%M:%S"


def setup_logging(*, level: str = "INFO", log_to_file: bool = True) -> None:
    """Configure root logger once. Safe to call multiple times."""
    global _configured
    if _configured:
        return
    _configured = True

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = logging.Formatter(_FORMAT, datefmt=_DATEFMT)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(formatter)
    root.addHandler(stderr_handler)

    if log_to_file:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            config.LOG_DIR / "ascraper.log",
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    # Tone down noisy libraries.
    for noisy in ("httpx", "httpcore", "playwright"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
