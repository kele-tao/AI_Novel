"""Structured (JSON) logging with rotation + console (REQ-OPS-04)."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from ...config import settings

CONTEXT_FIELDS = ("task_id", "project_id", "chapter_id", "purpose", "profile_id",
                  "model", "latency_ms", "error_code", "step")


class JsonFormatter(logging.Formatter):
    """Single-line JSON records — greppable and machine-parseable."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in CONTEXT_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info).splitlines()[0]
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(app=None, *, level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if getattr(root, "_ai_novel_configured", False):
        return
    root.setLevel(level)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(JsonFormatter())
    root.addHandler(console)
    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            settings.log_dir / "app.log", maxBytes=4_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(JsonFormatter())
        root.addHandler(file_handler)
    except OSError:  # pragma: no cover - read-only fs
        pass
    for noisy in ("werkzeug", "urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    root._ai_novel_configured = True
    if app is not None:
        app.logger.setLevel(level)
