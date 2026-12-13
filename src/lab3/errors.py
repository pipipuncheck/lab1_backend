"""Доменные ошибки управления заданиями и их коды для HTTP-адаптера.

ЛР 4 добавляет классификацию отказов и недоступность зависимости:
- ``PermanentAnalyzerError`` — повторять бессмысленно (неверная схема,
  недопустимый код, ошибка конфигурации);
- ``TransientAnalyzerError`` — временная недоступность, повтор допустим;
- ``DependencyUnavailableError`` — БД/внешняя зависимость недоступна или
  commit не подтверждён; запрос можно безопасно повторить.
"""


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


class DependencyUnavailableError(JobError):
    """Зависимость недоступна либо результат commit неизвестен."""

    code = "dependency_unavailable"


class PermanentAnalyzerError(Exception):
    """Ошибка анализатора, которую нельзя исправить повтором."""

    code = "permanent_analyzer_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class TransientAnalyzerError(Exception):
    """Временная ошибка анализатора: повтор с ограничением допустим."""

    code = "transient_analyzer_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
