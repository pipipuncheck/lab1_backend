"""Модели ЛР 4: попытки, решения преподавателя, сводки."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DecisionOutcome(str, Enum):
    NO_ISSUE = "no_issue"
    NEEDS_CLARIFICATION = "needs_clarification"
    POLICY_VIOLATION = "policy_violation"


@dataclass(frozen=True)
class AttemptRecord:
    """Одна попытка выполнения job (включая восстановление после рестарта)."""

    attempt_id: str
    job_id: str
    attempt_no: int
    analyzer_id: str
    analyzer_version: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    diagnostics: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "attempt_id": self.attempt_id,
            "job_id": self.job_id,
            "attempt_no": self.attempt_no,
            "analyzer_id": self.analyzer_id,
            "analyzer_version": self.analyzer_version,
            "status": self.status,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_ms": self.duration_ms,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "diagnostics": self.diagnostics,
        }


@dataclass(frozen=True)
class TeacherDecision:
    """Решение человека по отчёту. Анализатор его не создаёт."""

    decision_id: str
    report_id: str
    teacher_id: str
    outcome: str
    rationale: str
    created_at: datetime

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "report_id": self.report_id,
            "teacher_id": self.teacher_id,
            "outcome": self.outcome,
            "rationale": self.rationale,
            "created_at": self.created_at.isoformat(),
        }


class TeacherDecisionInput(BaseModel):
    """Тело POST /reports/{report_id}/decisions."""

    model_config = ConfigDict(extra="forbid")

    outcome: DecisionOutcome
    rationale: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def policy_violation_requires_rationale(self) -> "TeacherDecisionInput":
        if self.outcome is DecisionOutcome.POLICY_VIOLATION and not self.rationale.strip():
            raise ValueError(
                "policy_violation требует непустое rationale; score не заполняет его"
            )
        return self


@dataclass(frozen=True)
class RecoveryReport:
    """Итог startup-прохода восстановления."""

    scanned: int
    requeued: int
    already_saved: int
    failed_mode: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "scanned": self.scanned,
            "requeued": self.requeued,
            "already_saved": self.already_saved,
            "failed_mode": self.failed_mode,
        }
