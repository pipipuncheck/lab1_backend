"""Доменные ошибки ЛР 3 и их коды для HTTP-адаптера."""


class JobError(Exception):
    """Базовая ошибка управления заданиями."""

    code = "job_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class JobNotFoundError(JobError):
    code = "job_not_found"


class SubmissionNotFoundError(JobError):
    code = "submission_not_found"


class AccessDeniedError(JobError):
    code = "access_denied"


class QueueFullError(JobError):
    code = "queue_full"


class IdempotencyConflictError(JobError):
    code = "idempotency_conflict"


class UnknownAnalyzerError(JobError):
    code = "unknown_analyzer"
