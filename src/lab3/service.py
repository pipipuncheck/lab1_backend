"""Сервисный слой постановки, опроса и отмены заданий."""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from lab1.errors import SubmissionError
from lab1.models import AnalysisContext, Assignment, SubmissionInput
from lab1.parser import parse_submission_line
from lab1.repository import IngestStatus

from lab3.errors import AccessDeniedError, JobNotFoundError, UnknownAnalyzerError
from lab3.executor import ExecutionOutcome, JobExecutor
from lab3.models import (
    AnalyzerAdapter,
    AnalysisJob,
    AnalysisRequest,
    JobStatus,
    Principal,
    StoredReport,
    payload_hash,
    utc_now,
)
from lab3.persistence import JobStore


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, datetime):
        return value.isoformat()
    return value


class AnalysisJobService:
    def __init__(
        self,
        store: JobStore,
        executor: JobExecutor,
        analyzers: Mapping[str, AnalyzerAdapter],
        assignments: Mapping[str, Assignment] | None = None,
    ) -> None:
        self._store = store
        self._executor = executor
        self._analyzers = dict(analyzers)
        self._assignments = dict(assignments or {})

    @property
    def store(self) -> JobStore:
        return self._store

    @property
    def executor(self) -> JobExecutor:
        return self._executor

    async def ingest(self, data: SubmissionInput) -> tuple[IngestStatus, Any]:
        submission = parse_submission_line(data.model_dump_json())
        status = await self._store.add_submission(submission)
        return status, submission

    async def submit(
        self, submission_id: str, request: AnalysisRequest, principal: Principal
    ) -> tuple[AnalysisJob, bool]:
        submission = await self._store.get_submission(submission_id)
        if submission is None:
            raise JobNotFoundError("сдача не найдена")
        if not principal.can_read(submission):
            raise AccessDeniedError("нет доступа к сдаче")
        if request.analyzer_id not in self._analyzers:
            raise UnknownAnalyzerError(f"неизвестный анализатор: {request.analyzer_id}")

        attempt_no = await self._store.next_attempt_no(
            submission_id, request.analyzer_id, request.config_hash
        )
        fingerprint = payload_hash(
            submission.content_hash, request.analyzer_id, request.config_hash
        )
        job = AnalysisJob(
            job_id=f"job-{uuid.uuid4().hex}",
            submission_id=submission_id,
            submission_hash=submission.content_hash,
            analyzer_id=request.analyzer_id,
            config_hash=request.config_hash,
            idempotency_key=request.idempotency_key,
            payload_fingerprint=fingerprint,
            status=JobStatus.PENDING,
            attempt_no=attempt_no,
            created_at=utc_now(),
        )
        stored, created = await self._store.create_job(job)
        if created:
            assignment = self._assignments.get(
                submission.assignment_id, Assignment(assignment_id=submission.assignment_id)
            )
            context = AnalysisContext(
                assignment=assignment,
                metadata={"submission_hash": submission.content_hash},
            )
            self._executor.submit(stored, submission, context)
        return stored, created

    async def get_job(self, job_id: str, principal: Principal) -> AnalysisJob:
        job = await self._store.get_job(job_id)
        if job is None:
            raise JobNotFoundError("задание не найдено")
        submission = await self._store.get_submission(job.submission_id)
        if submission is None or not principal.can_read(submission):
            raise JobNotFoundError("задание не найдено")
        return job

    async def get_reports(
        self, submission_id: str, principal: Principal
    ) -> tuple[StoredReport, ...]:
        submission = await self._store.get_submission(submission_id)
        if submission is None or not principal.can_read(submission):
            raise JobNotFoundError("сдача не найдена")
        return await self._store.list_reports(submission_id)

    async def cancel(self, job_id: str, principal: Principal) -> AnalysisJob:
        job = await self.get_job(job_id, principal)
        if job.status in (
            JobStatus.SUCCEEDED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.TIMED_OUT,
        ):
            return job
        self._executor.cancel(job_id)
        await self._store.complete_failure(
            job_id,
            JobStatus.CANCELLED,
            "cancelled_by_request",
            "отменено пользователем",
            utc_now(),
        )
        updated = await self._store.get_job(job_id)
        return updated or job

    async def recover_incomplete(self) -> int:
        """Незавершённые попытки после рестарта получают явный статус failed."""
        return await self._store.recover_incomplete()

    async def on_start(self, job: AnalysisJob) -> None:
        await self._store.mark_running(job.job_id, utc_now())

    async def on_complete(self, job: AnalysisJob, outcome: ExecutionOutcome) -> None:
        finished = utc_now()
        if outcome.status == JobStatus.SUCCEEDED and outcome.report is not None:
            await self._store.complete_success(
                job.job_id,
                _jsonable(outcome.report),
                outcome.report.analyzer_version,
                finished,
            )
            return
        await self._store.complete_failure(
            job.job_id,
            outcome.status,
            outcome.error_code or outcome.status.value,
            outcome.error_message or "",
            finished,
        )
