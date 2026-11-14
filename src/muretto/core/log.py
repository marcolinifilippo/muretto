"""Logging to console and to a rotating file, with secrets redacted.

Redaction is a safety net, not a licence: code must still never log keys or tokens.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "muretto.log"
REDACTED = "[REDACTED]"
_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_HANDLER_TAG = "_muretto_handler"


class RedactingFormatter(logging.Formatter):
    """Replaces every known secret in the final text, tracebacks included."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__(_FORMAT)
        # Longest first, so a secret containing another one is replaced whole.
        self._secrets = sorted((s for s in secrets if s), key=len, reverse=True)

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return text


def setup_logging(
    level: str = "INFO",
    directory: Path | str | None = "logs",
    secrets: Iterable[str] = (),
) -> Path | None:
    """Configure the root logger. Returns the log file path, or None without a file.

    Calling it again replaces the handlers installed by the previous call.
    """
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
        handler.close()

    formatter = RedactingFormatter(secrets)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    log_file: Path | None = None
    if directory is not None:
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        log_file = folder / LOG_FILE_NAME
        handlers.append(
            RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        )
    for handler in handlers:
        handler.setFormatter(formatter)
        setattr(handler, _HANDLER_TAG, True)
        root.addHandler(handler)
    root.setLevel(level)
    return log_file
