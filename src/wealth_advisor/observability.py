"""Structured logging.

Logs go to a JSON Lines file for machines and to stderr for people. Every record carries
the run id, so one run can be followed across agents and tools. Log client ids, never
names or transaction details.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

run_id_var: ContextVar[str] = ContextVar("run_id", default="-")

_ROOT = "wealth_advisor"


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"{_ROOT}.{name}")


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Log a named event with structured fields."""
    logger.log(level, event, extra={"fields": fields, "run_id": run_id_var.get()})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "run_id": getattr(record, "run_id", "-"),
            "logger": record.name,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = " ".join(f"{k}={v}" for k, v in getattr(record, "fields", {}).items())
        source = record.name.removeprefix(f"{_ROOT}.")
        return f"{record.levelname:<7} {source:<14} {record.getMessage()} {fields}".rstrip()


def configure_logging(log_file: Path | None = None, verbose: bool = False) -> None:
    """Set up handlers. An unwritable log file is reported but never stops a run."""
    root = logging.getLogger(_ROOT)
    root.setLevel(logging.DEBUG)
    root.propagate = False
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.INFO if verbose else logging.WARNING)
    console.setFormatter(ConsoleFormatter())
    root.addHandler(console)

    if log_file is not None:
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
        except OSError as exc:
            log_event(root, "log_file_unavailable", logging.WARNING, error=str(exc))
            return
        file_handler.setFormatter(JsonFormatter())
        root.addHandler(file_handler)
