"""Независимый сервис приёма сдач."""

from __future__ import annotations

from dataclasses import dataclass

from lab1.models import Submission
from lab1.parser import parse_submission_line
from lab1.repository import InMemorySubmissionRepository, IngestStatus


@dataclass(frozen=True)
class IngestResult:
    status: IngestStatus
    submission: Submission


class SubmissionIngestionService:
    def __init__(self, repository: InMemorySubmissionRepository) -> None:
        self._repository = repository

    def ingest_line(self, line: str) -> IngestResult:
        submission = parse_submission_line(line)
        status, stored = self._repository.add_idempotently(submission)
        return IngestResult(status=status, submission=stored)
