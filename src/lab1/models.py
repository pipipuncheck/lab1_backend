"""Pydantic-модели входа и доменные модели."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SubmissionInput(BaseModel):
    """Строгая входная схема API/тестового адаптера."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    submission_id: str = Field(min_length=1)
    student_id: str = Field(min_length=1)
    assignment_id: str = Field(min_length=1)
    submitted_at: datetime
    text: str = ""
    code: str = ""
    ai_used: bool = False
    ai_declaration: str | None = None

    @field_validator("submission_id", "student_id", "assignment_id")
    @classmethod
    def identifiers_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Поле не должно быть пустым")
        return value

    @field_validator("submitted_at")
    @classmethod
    def timestamp_must_have_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamp должен содержать временную зону")
        return value

    @field_validator("ai_declaration")
    @classmethod
    def declaration_must_not_be_blank_when_present(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("AI-декларация не должна быть пустой, если указана")
        return value

    @model_validator(mode="after")
    def declaration_required_when_ai_used(self) -> "SubmissionInput":
        if self.ai_used and (self.ai_declaration is None or not self.ai_declaration.strip()):
            raise ValueError("При ai_used=true требуется непустая AI-декларация")
        return self


@dataclass(frozen=True)
class Submission:
    """Доменная сдача: неизменяемый объект, независимый от Pydantic."""

    submission_id: str
    student_id: str
    assignment_id: str
    submitted_at: datetime
    text: str
    code: str
    ai_used: bool
    ai_declaration: str | None
    content_hash: str

    @classmethod
    def from_input(cls, value: SubmissionInput, content_hash: str) -> "Submission":
        return cls(
            submission_id=value.submission_id,
            student_id=value.student_id,
            assignment_id=value.assignment_id,
            submitted_at=value.submitted_at,
            text=value.text,
            code=value.code,
            ai_used=value.ai_used,
            ai_declaration=value.ai_declaration,
            content_hash=content_hash,
        )


@dataclass(frozen=True)
class Assignment:
    assignment_id: str
    requirements: tuple[str, ...] = ()
    allowed_templates: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnalysisContext:
    assignment: Assignment
    metadata: dict[str, Any]


@dataclass(frozen=True)
class Evidence:
    line_start: int
    line_end: int
    explanation: str


@dataclass(frozen=True)
class AnalysisReport:
    analyzer_id: str
    analyzer_version: str
    rubric_feedback: tuple[str, ...] = ()
    score: float | None = None
    similarity: float | None = None
    evidence: tuple[Evidence, ...] = ()
