"""Structured logging for UniClaw.

Usage:
    from uniclaw.logging import configure_logging, get_logger

    configure_logging()  # Call once at startup (main.py)
    logger = get_logger(__name__)  # In each module
"""

import logging
import os
import sys

from .filters import RedactSecretsFilter
from .formatters import ConsoleFormatter, JSONFormatter


def configure_logging(
    level: str | None = None,
    json_output: bool | None = None,
) -> None:
    """Configure root logging for the application.

    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR). Defaults to
               LOG_LEVEL env var, then INFO.
        json_output: If True, use JSON lines format. Defaults to
                     LOG_FORMAT=json env var, otherwise console format.
    """
    if level is None:
        level = os.environ.get("LOG_LEVEL", "INFO").upper()
    if json_output is None:
        json_output = os.environ.get("LOG_FORMAT", "").lower() == "json"

    root = logging.getLogger()
    root.setLevel(getattr(logging, level, logging.INFO))

    # Remove any existing handlers
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RedactSecretsFilter())

    if json_output:
        handler.setFormatter(JSONFormatter())
    else:
        handler.setFormatter(ConsoleFormatter())

    root.addHandler(handler)

    # Quiet down noisy third-party loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("aiohttp").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Get a named logger. Thin wrapper for consistency and future extension."""
    return logging.getLogger(name)
