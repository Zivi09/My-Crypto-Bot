"""
Logging configuration for the trading bot.

Sets up dual logging:
  - File handler: Detailed logs to logs/trading_bot.log (rotating, 5MB max)
  - Console handler: Minimal INFO+ output via Rich for colored display

Security: API keys are masked to show only the last 4 characters.
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Try to use Rich console logging for colored output
try:
    from rich.logging import RichHandler
    HAS_RICH = True
except ImportError:
    HAS_RICH = False


# ─── Constants ────────────────────────────────────────────────────────────────

LOG_DIR = Path(__file__).parent.parent / "logs"
LOG_FILE = LOG_DIR / "trading_bot.log"
LOG_FORMAT = "[%(asctime)s] %(levelname)s - %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_LOG_SIZE = 5 * 1024 * 1024  # 5 MB
BACKUP_COUNT = 3
LOGGER_NAME = "trading_bot"


def mask_api_key(key: str) -> str:
    """
    Mask an API key, showing only the last 4 characters.

    Args:
        key: The full API key string.

    Returns:
        Masked string like '****abcd'.
    """
    if not key or len(key) <= 4:
        return "****"
    return f"****{key[-4:]}"


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """
    Configure and return the application logger.

    Creates a logger with both file and console handlers:
    - File: RotatingFileHandler writing to logs/trading_bot.log
    - Console: RichHandler (if available) or StreamHandler

    Args:
        level: Logging level (default: logging.INFO).

    Returns:
        Configured logger instance.
    """
    # Ensure log directory exists
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # Get or create the logger
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG)  # Capture everything; handlers filter

    # Avoid duplicate handlers on repeated calls
    if logger.handlers:
        return logger

    # ── File Handler ─────────────────────────────────────────────────────
    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=MAX_LOG_SIZE,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    # ── Console Handler ──────────────────────────────────────────────────
    if HAS_RICH:
        console_handler = RichHandler(
            level=level,
            show_time=False,
            show_path=False,
            markup=True,
            rich_tracebacks=True,
        )
    else:
        console_handler = logging.StreamHandler()
        console_formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
        console_handler.setFormatter(console_formatter)

    console_handler.setLevel(level)
    logger.addHandler(console_handler)

    return logger


def get_logger() -> logging.Logger:
    """
    Get the existing trading bot logger.

    Returns:
        The trading_bot logger instance.
    """
    return logging.getLogger(LOGGER_NAME)


def set_log_level(level: int) -> None:
    """
    Update the console handler's logging level at runtime.

    Args:
        level: New logging level (e.g., logging.DEBUG).
    """
    logger = logging.getLogger(LOGGER_NAME)
    for handler in logger.handlers:
        # Only update the console handler, not the file handler
        if isinstance(handler, (logging.StreamHandler,)) and not isinstance(
            handler, RotatingFileHandler
        ):
            handler.setLevel(level)
            break
