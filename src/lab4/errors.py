"""Ошибки прикладного слоя ЛР 4."""

from __future__ import annotations

from lab3.errors import JobError


class TeacherRequiredError(JobError):
    """Действие доступно только преподавателю."""

    code = "teacher_required"


class DecisionValidationError(JobError):
    """Решение преподавателя нарушает предметные правила."""

    code = "decision_invalid"


class ReportNotFoundError(JobError):
    code = "report_not_found"
