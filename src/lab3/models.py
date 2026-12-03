"""Публичные модели ЛР 3: задания, статусы, принципалы и запросы."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from lab1.models import AnalysisContext, AnalysisReport, Submission


class AnalyzerAdapter(Protocol):
    """Синхронный контракт анализатора, адаптированный к исполнителю."""

    analyzer_id: str
    analyzer_version: str

    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport: ...


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


TERMINAL_STATUSES = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.TIMED_OUT}
)


def payload_hash(submission_hash: str, analyzer_id: str, config_hash: str) -> str:
    """Стабильный хеш нагрузки запроса для проверки idempotency_key."""
    payload = {
        "submission_hash": submission_hash,
        "analyzer_id": analyzer_id,
        "config_hash": config_hash,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class AnalysisJob:
    """Задание исполнителя. Неизменяемая доменная модель."""

    job_id: str
    submission_id: str
    submission_hash: str
    analyzer_id: str
    config_hash: str
    idempotency_key: str
    payload_fingerprint: str
    status: JobStatus
    attempt_no: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "submission_id": self.submission_id,
            "submission_hash": self.submission_hash,
            "analyzer_id": self.analyzer_id,
            "config_hash": self.config_hash,
            "idempotency_key": self.idempotency_key,
            "status": self.status.value,
            "attempt_no": self.attempt_no,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


@dataclass(frozen=True)
class StoredReport:
    """Сохранённый отчёт анализатора, привязанный к заданию."""

    report_id: str
    job_id: str
    analyzer_id: str
    analyzer_version: str
    payload: dict[str, Any]
    created_at: datetime

    def as_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "job_id": self.job_id,
            "analyzer_id": self.analyzer_id,
            "analyzer_version": self.analyzer_version,
            "payload": self.payload,
            "created_at": self.created_at.isoformat(),
        }


class AnalysisRequest(BaseModel):
    """Тело запроса POST /submissions/{id}/analysis."""

    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(min_length=1, max_length=128)
    analyzer_id: str = Field(min_length=1, max_length=64)
    config_hash: str = Field(min_length=1, max_length=64)


@dataclass(frozen=True)
class Principal:
    """Principal тестового auth-адаптера: роль и граница доступа."""

    role: Literal["student", "teacher"]
    subject_id: str
    assignment_id: str | None = None

    def can_create(self, submission: Submission) -> bool:
        if self.role == "student":
            return submission.student_id == self.subject_id
        return submission.assignment_id == self.assignment_id

    def can_read(self, submission: Submission) -> bool:
        return self.can_create(submission)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
