"""In-memory репозиторий с идемпотентным приёмом."""

from __future__ import annotations

from collections.abc import Iterator
from enum import Enum

from lab1.errors import SubmissionConflictError
from lab1.models import Submission


class IngestStatus(str, Enum):
    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"


class InMemorySubmissionRepository:
    def __init__(self) -> None:
        self._items: dict[str, Submission] = {}
        self._version = 0

    @property
    def version(self) -> int:
        """Версия содержимого репозитория для инвалидирования кеша."""
        return self._version

    def get(self, submission_id: str) -> Submission | None:
        return self._items.get(submission_id)

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[Submission]:
        return iter(self._items.values())

    def list_all(self) -> tuple[Submission, ...]:
        return tuple(self._items.values())

    def list_by_assignment(self, assignment_id: str) -> tuple[Submission, ...]:
        return tuple(
            item for item in self._items.values() if item.assignment_id == assignment_id
        )

    def add_idempotently(self, submission: Submission) -> tuple[IngestStatus, Submission]:
        existing = self._items.get(submission.submission_id)
        if existing is None:
            self._items[submission.submission_id] = submission
            self._version += 1
            return IngestStatus.ACCEPTED, submission
        if existing.content_hash == submission.content_hash:
            return IngestStatus.DUPLICATE, existing
        raise SubmissionConflictError(
            "submission_conflict",
            "submission_id",
            f"submission_id={submission.submission_id!r} уже существует с другим содержимым",
        )
