"""Структурированные журналы ЛР 4.

Пишется только белый список полей. Полный код сдачи, текст, токены, заголовки
Authorization и секреты в события не попадают: у них нет поля в схеме.
Correlation id живёт в contextvar и переживает создание asyncio-задачи,
поэтому фоновая обработка job логируется с тем же идентификатором запроса.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Iterator

CORRELATION_HEADER = "X-Correlation-ID"

# Единственные поля, которые разрешено писать в журнал.
LOG_FIELDS: frozenset[str] = frozenset(
    {
        "event",
        "correlation_id",
        "job_id",
        "submission_id",
        "attempt_no",
        "status",
        "duration_ms",
        "error_code",
        "analyzer_id",
        "analyzer_version",
        "report_id",
        "decision_id",
        "teacher_id",
        "outcome",
        "recovered",
        "requeued",
        "retry_delay_ms",
        "http_status",
        "method",
        "path",
    }
)

_correlation: ContextVar[str | None] = ContextVar("lab4_correlation_id", default=None)


def new_correlation_id() -> str:
    return f"cor-{uuid.uuid4().hex}"


def current_correlation_id() -> str | None:
    return _correlation.get()


def set_correlation_id(value: str | None) -> str:
    correlation_id = value.strip() if value and value.strip() else new_correlation_id()
    _correlation.set(correlation_id)
    return correlation_id


@contextmanager
def correlation_scope(value: str | None = None) -> Iterator[str]:
    token = _correlation.set(value or new_correlation_id())
    try:
        yield _correlation.get() or ""
    finally:
        _correlation.reset(token)


class StructuredLogger:
    """JSON-события с полями из LOG_FIELDS и без произвольных данных."""

    def __init__(self, name: str = "lab4.events") -> None:
        self._logger = logging.getLogger(name)

    def emit(self, event: str, level: int = logging.INFO, **fields: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        correlation_id = fields.pop("correlation_id", None) or current_correlation_id()
        if correlation_id:
            payload["correlation_id"] = correlation_id
        for key, value in fields.items():
            # Всё, чего нет в белом списке, молча отбрасывается.
            if key in LOG_FIELDS and value is not None:
                payload[key] = value
        self._logger.log(
            level, json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
        )
        return payload

    def info(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.emit(event, logging.INFO, **fields)

    def warning(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.emit(event, logging.WARNING, **fields)

    def error(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.emit(event, logging.ERROR, **fields)


def configure_logging(level: int = logging.INFO) -> None:
    """Включить JSON-журнал приложения без дублирования handlers."""
    logger = logging.getLogger("lab4.events")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.propagate = True


_SECRET_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(token|password|secret|authorization|api[_-]?key)\s*[:=]\s*\S+"),
)


def redact_secrets(text: str) -> str:
    """Убрать типовые секреты из диагностического текста."""
    cleaned = " ".join(text.split())
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[redacted]", cleaned)
    return cleaned


def safe_error(exc: BaseException | str, *, limit: int = 200) -> str:
    """Короткий текст ошибки без секретов и управляющих символов."""
    text = redact_secrets(str(exc))
    return text[:limit]
