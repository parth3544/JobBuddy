"""
Centralised error logger. Writes to /app/logs/errors.log inside the container.
Use for server-side errors that should NOT be surfaced to the user.
"""
import logging
import os
from pathlib import Path

_LOG_DIR = Path("/app/logs")
_LOG_FILE = _LOG_DIR / "errors.log"

# Ensure the log directory exists at import time
_LOG_DIR.mkdir(parents=True, exist_ok=True)

_handler = logging.FileHandler(_LOG_FILE)
_handler.setFormatter(
    logging.Formatter("%(asctime)s  %(levelname)-8s  %(name)s  %(message)s")
)

error_log = logging.getLogger("job_applier.errors")
error_log.setLevel(logging.ERROR)
if not error_log.handlers:
    error_log.addHandler(_handler)


def log_error(context: str, exc: Exception) -> None:
    """Log an exception with context. Call this before returning a generic 500."""
    error_log.exception(f"[{context}] {type(exc).__name__}: {exc}")
