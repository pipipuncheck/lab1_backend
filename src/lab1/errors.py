"""Доменные ошибки с единым публичным форматом."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    field: str
    message: str


class SubmissionError(Exception):
    """Базовая ошибка обработки сдачи."""

    def __init__(self, code: str, field: str, message: str) -> None:
        super().__init__(message)
        self.issue = ValidationIssue(code=code, field=field, message=message)


class InvalidJSONError(SubmissionError):
    """Входная строка не является корректным JSON."""


class SchemaValidationError(SubmissionError):
    """JSON корректен, но не соответствует схеме."""


class SubmissionConflictError(SubmissionError):
    """Идентификатор уже занят сдачей с другим содержимым."""
