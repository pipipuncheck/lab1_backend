"""Постоянное и in-memory хранилище ЛР 3.

SQLAlchemy-реализация использует отдельную AsyncSession на каждую операцию:
сессия nunca не делится между параллельными задачами. Запись succeeds и
отчёта происходит в одной транзакции, поэтому готовый статус не может
существовать без результата.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from lab1.errors import SubmissionConflictError
from lab1.models import Provenance, Submission
from lab1.repository import IngestStatus
from lab3.errors import DependencyUnavailableError, IdempotencyConflictError
from lab3.models import AnalysisJob, JobStatus, StoredReport, utc_now


class Base(DeclarativeBase):
    pass


class SubmissionRow(Base):
    __tablename__ = "submissions"

    submission_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    student_id: Mapped[str] = mapped_column(String(128))
    assignment_id: Mapped[str] = mapped_column(String(128))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    text: Mapped[str] = mapped_column(Text)
    code: Mapped[str] = mapped_column(Text)
    ai_used: Mapped[bool] = mapped_column(Boolean)
    ai_declaration: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    family_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    version: Mapped[int] = mapped_column(Integer)
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class JobRow(Base):
    __tablename__ = "analysis_jobs"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_jobs_idempotency_key"),)

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    submission_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("submissions.submission_id")
    )
    submission_hash: Mapped[str] = mapped_column(String(64))
    analyzer_id: Mapped[str] = mapped_column(String(64))
    config_hash: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    payload_fingerprint: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    attempt_no: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class ReportRow(Base):
    __tablename__ = "analysis_reports"

    report_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_jobs.job_id"), unique=True
    )
    analyzer_id: Mapped[str] = mapped_column(String(64))
    analyzer_version: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _submission_from_row(row: SubmissionRow) -> Submission:
    provenance = Provenance(**row.provenance) if row.provenance else None
    return Submission(
        submission_id=row.submission_id,
        student_id=row.student_id,
        assignment_id=row.assignment_id,
        submitted_at=row.submitted_at,
        text=row.text,
        code=row.code,
        ai_used=row.ai_used,
        ai_declaration=row.ai_declaration,
        content_hash=row.content_hash,
        family_id=row.family_id,
        version=row.version,
        provenance=provenance,
    )


def _submission_to_values(item: Submission) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "submission_id": item.submission_id,
        "student_id": item.student_id,
        "assignment_id": item.assignment_id,
        "submitted_at": item.submitted_at,
        "text": item.text,
        "code": item.code,
        "ai_used": item.ai_used,
        "ai_declaration": item.ai_declaration,
        "content_hash": item.content_hash,
        "family_id": item.family_id,
        "version": item.version,
        "provenance": None,
    }
    if item.provenance is not None:
        payload["provenance"] = {
            "origin": item.provenance.origin,
            "parent_submission_id": item.provenance.parent_submission_id,
            "derivation_relation": item.provenance.derivation_relation,
            "uses_template": item.provenance.uses_template,
            "notes": item.provenance.notes,
        }
    return payload


def _job_from_row(row: JobRow) -> AnalysisJob:
    return AnalysisJob(
        job_id=row.job_id,
        submission_id=row.submission_id,
        submission_hash=row.submission_hash,
        analyzer_id=row.analyzer_id,
        config_hash=row.config_hash,
        idempotency_key=row.idempotency_key,
        payload_fingerprint=row.payload_fingerprint,
        status=JobStatus(row.status),
        attempt_no=row.attempt_no,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        error_code=row.error_code,
        error_message=row.error_message,
    )


def _report_from_row(row: ReportRow) -> StoredReport:
    return StoredReport(
        report_id=row.report_id,
        job_id=row.job_id,
        analyzer_id=row.analyzer_id,
        analyzer_version=row.analyzer_version,
        payload=row.payload,
        created_at=row.created_at,
    )


class JobStore(Protocol):
    async def add_submission(self, item: Submission) -> IngestStatus: ...

    async def get_submission(self, submission_id: str) -> Submission | None: ...

    async def create_job(self, job: AnalysisJob) -> tuple[AnalysisJob, bool]: ...

    async def get_job(self, job_id: str) -> AnalysisJob | None: ...

    async def list_jobs(self, submission_id: str | None = None) -> tuple[AnalysisJob, ...]: ...

    async def next_attempt_no(
        self, submission_id: str, analyzer_id: str, config_hash: str
    ) -> int: ...

    async def mark_running(self, job_id: str, started_at: datetime) -> None: ...

    async def complete_success(
        self,
        job_id: str,
        payload: dict[str, Any],
        analyzer_version: str,
        finished_at: datetime,
    ) -> None: ...

    async def complete_failure(
        self,
        job_id: str,
        status: JobStatus,
        error_code: str,
        error_message: str,
        finished_at: datetime,
    ) -> None: ...

    async def recover_incomplete(self) -> int: ...

    async def list_reports(self, submission_id: str) -> tuple[StoredReport, ...]: ...


class InMemoryJobStore:
    """Та же логика, что у SQL-хранилища, без внешних зависимостей."""

    def __init__(self) -> None:
        self._submissions: dict[str, Submission] = {}
        self._jobs: dict[str, AnalysisJob] = {}
        self._reports: dict[str, StoredReport] = {}
        self.fail_next_report_write = False

    async def add_submission(self, item: Submission) -> IngestStatus:
        existing = self._submissions.get(item.submission_id)
        if existing is None:
            self._submissions[item.submission_id] = item
            return IngestStatus.ACCEPTED
        if existing.content_hash == item.content_hash:
            return IngestStatus.DUPLICATE
        raise SubmissionConflictError(
            "submission_conflict", "submission_id", "сдачка с другим содержимым уже есть"
        )

    async def get_submission(self, submission_id: str) -> Submission | None:
        return self._submissions.get(submission_id)

    async def create_job(self, job: AnalysisJob) -> tuple[AnalysisJob, bool]:
        for existing in self._jobs.values():
            if existing.idempotency_key == job.idempotency_key:
                if existing.payload_fingerprint != job.payload_fingerprint:
                    raise IdempotencyConflictError("тот же idempotency_key с другой нагрузкой")
                return existing, False
        self._jobs[job.job_id] = job
        return job, True

    async def get_job(self, job_id: str) -> AnalysisJob | None:
        return self._jobs.get(job_id)

    async def list_jobs(self, submission_id: str | None = None) -> tuple[AnalysisJob, ...]:
        items = self._jobs.values()
        if submission_id is not None:
            items = [j for j in items if j.submission_id == submission_id]
        return tuple(sorted(items, key=lambda j: j.created_at))

    async def next_attempt_no(
        self, submission_id: str, analyzer_id: str, config_hash: str
    ) -> int:
        matches = [
            j
            for j in self._jobs.values()
            if j.submission_id == submission_id
            and j.analyzer_id == analyzer_id
            and j.config_hash == config_hash
        ]
        return max((j.attempt_no for j in matches), default=0) + 1

    async def mark_running(self, job_id: str, started_at: datetime) -> None:
        job = self._jobs.get(job_id)
        if job is not None and job.status == JobStatus.PENDING:
            self._jobs[job_id] = AnalysisJob(**{**job.__dict__, "status": JobStatus.RUNNING, "started_at": started_at})

    async def complete_success(
        self,
        job_id: str,
        payload: dict[str, Any],
        analyzer_version: str,
        finished_at: datetime,
    ) -> None:
        if self.fail_next_report_write:
            self.fail_next_report_write = False
            raise RuntimeError("injected report write failure")
        job = self._jobs.get(job_id)
        if job is None or job.status in (
            JobStatus.SUCCEEDED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.TIMED_OUT,
        ):
            return
        report = StoredReport(
            report_id=f"rep-{uuid.uuid4().hex}",
            job_id=job_id,
            analyzer_id=job.analyzer_id,
            analyzer_version=analyzer_version,
            payload=payload,
            created_at=finished_at,
        )
        self._reports[report.report_id] = report
        self._jobs[job_id] = AnalysisJob(
            **{
                **job.__dict__,
                "status": JobStatus.SUCCEEDED,
                "finished_at": finished_at,
                "error_code": None,
                "error_message": None,
            }
        )

    async def complete_failure(
        self,
        job_id: str,
        status: JobStatus,
        error_code: str,
        error_message: str,
        finished_at: datetime,
    ) -> None:
        job = self._jobs.get(job_id)
        if job is None or job.status not in (JobStatus.PENDING, JobStatus.RUNNING):
            return
        self._jobs[job_id] = AnalysisJob(
            **{
                **job.__dict__,
                "status": status,
                "finished_at": finished_at,
                "error_code": error_code,
                "error_message": error_message,
            }
        )

    async def recover_incomplete(self) -> int:
        changed = 0
        for job_id, job in list(self._jobs.items()):
            if job.status in (JobStatus.PENDING, JobStatus.RUNNING):
                self._jobs[job_id] = AnalysisJob(
                    **{
                        **job.__dict__,
                        "status": JobStatus.FAILED,
                        "finished_at": utc_now(),
                        "error_code": "interrupted_by_restart",
                        "error_message": "задание не завершено до перезапуска",
                    }
                )
                changed += 1
        return changed

    async def list_reports(self, submission_id: str) -> tuple[StoredReport, ...]:
        job_ids = {j.job_id for j in self._jobs.values() if j.submission_id == submission_id}
        items = [r for r in self._reports.values() if r.job_id in job_ids]
        return tuple(sorted(items, key=lambda r: r.created_at))


def make_session_factory(
    dsn: str, *, connect_timeout: float | None = None
) -> async_sessionmaker[AsyncSession]:
    options: dict[str, object] = {"pool_pre_ping": True}
    if connect_timeout is not None:
        options["connect_args"] = {"connect_timeout": int(connect_timeout)}
    engine = create_async_engine(dsn, **options)
    return async_sessionmaker(engine, expire_on_commit=False)


class SqlJobStore:
    """PostgreSQL/SQLAlchemy-хранилище. Одна сессия на операцию."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory
        self.fail_next_report_write = False
        self.fail_next_commit = False

    def _maybe_inject_commit_failure(self) -> None:
        if self.fail_next_commit:
            self.fail_next_commit = False
            raise DependencyUnavailableError(
                "commit не подтверждён; запрос можно безопасно повторить"
            )

    async def add_submission(self, item: Submission) -> IngestStatus:
        self._maybe_inject_commit_failure()
        async with self._sessions() as session:
            existing = await session.get(SubmissionRow, item.submission_id)
            if existing is not None:
                if existing.content_hash == item.content_hash:
                    return IngestStatus.DUPLICATE
                raise SubmissionConflictError(
                    "submission_conflict", "submission_id", "сдача с другим содержимым уже есть"
                )
            session.add(SubmissionRow(**_submission_to_values(item)))
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                other = await session.get(SubmissionRow, item.submission_id)
                if other is not None and other.content_hash == item.content_hash:
                    return IngestStatus.DUPLICATE
                raise SubmissionConflictError(
                    "submission_conflict", "submission_id", "сдача с другим содержимым уже есть"
                ) from None
            except OperationalError as exc:
                await session.rollback()
                raise DependencyUnavailableError(
                    "база данных недоступна; повторите запрос"
                ) from exc
            return IngestStatus.ACCEPTED

    async def get_submission(self, submission_id: str) -> Submission | None:
        async with self._sessions() as session:
            row = await session.get(SubmissionRow, submission_id)
            return _submission_from_row(row) if row else None

    async def create_job(self, job: AnalysisJob) -> tuple[AnalysisJob, bool]:
        self._maybe_inject_commit_failure()
        values = {
            "job_id": job.job_id,
            "submission_id": job.submission_id,
            "submission_hash": job.submission_hash,
            "analyzer_id": job.analyzer_id,
            "config_hash": job.config_hash,
            "idempotency_key": job.idempotency_key,
            "payload_fingerprint": job.payload_fingerprint,
            "status": job.status.value,
            "attempt_no": job.attempt_no,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "error_code": job.error_code,
            "error_message": job.error_message,
        }
        async with self._sessions() as session:
            session.add(JobRow(**values))
            try:
                await session.commit()
                return job, True
            except IntegrityError:
                await session.rollback()
            except OperationalError as exc:
                await session.rollback()
                raise DependencyUnavailableError(
                    "база данных недоступна; повторите запрос"
                ) from exc
        existing = await self._find_by_key(job.idempotency_key)
        if existing is None:
            raise RuntimeError("unknown integrity error on job insert")
        if existing.payload_fingerprint != job.payload_fingerprint:
            raise IdempotencyConflictError("тот же idempotency_key с другой нагрузкой")
        return existing, False

    async def _find_by_key(self, key: str) -> AnalysisJob | None:
        async with self._sessions() as session:
            row = (
                await session.execute(select(JobRow).where(JobRow.idempotency_key == key))
            ).scalar_one_or_none()
            return _job_from_row(row) if row else None

    async def get_job(self, job_id: str) -> AnalysisJob | None:
        async with self._sessions() as session:
            row = await session.get(JobRow, job_id)
            return _job_from_row(row) if row else None

    async def list_jobs(self, submission_id: str | None = None) -> tuple[AnalysisJob, ...]:
        async with self._sessions() as session:
            statement = select(JobRow)
            if submission_id is not None:
                statement = statement.where(JobRow.submission_id == submission_id)
            statement = statement.order_by(JobRow.created_at)
            rows: Sequence[JobRow] = (await session.execute(statement)).scalars().all()
            return tuple(_job_from_row(row) for row in rows)

    async def next_attempt_no(
        self, submission_id: str, analyzer_id: str, config_hash: str
    ) -> int:
        async with self._sessions() as session:
            count = (
                await session.execute(
                    select(func.count())
                    .select_from(JobRow)
                    .where(
                        JobRow.submission_id == submission_id,
                        JobRow.analyzer_id == analyzer_id,
                        JobRow.config_hash == config_hash,
                    )
                )
            ).scalar_one()
            return int(count) + 1

    async def mark_running(self, job_id: str, started_at: datetime) -> None:
        async with self._sessions() as session:
            await session.execute(
                update(JobRow)
                .where(JobRow.job_id == job_id, JobRow.status == JobStatus.PENDING.value)
                .values(status=JobStatus.RUNNING.value, started_at=started_at)
            )
            await session.commit()

    async def complete_success(
        self,
        job_id: str,
        payload: dict[str, Any],
        analyzer_version: str,
        finished_at: datetime,
    ) -> None:
        # Одна транзакция: отчёт и succeeded.commit рядом, либо ничего.
        async with self._sessions() as session:
            job = await session.get(JobRow, job_id)
            if job is None or job.status in {
                JobStatus.SUCCEEDED.value,
                JobStatus.FAILED.value,
                JobStatus.CANCELLED.value,
                JobStatus.TIMED_OUT.value,
            }:
                return
            if self.fail_next_report_write:
                self.fail_next_report_write = False
                raise RuntimeError("injected report write failure")
            session.add(
                ReportRow(
                    report_id=f"rep-{uuid.uuid4().hex}",
                    job_id=job_id,
                    analyzer_id=job.analyzer_id,
                    analyzer_version=analyzer_version,
                    payload=payload,
                    created_at=finished_at,
                )
            )
            job.status = JobStatus.SUCCEEDED.value
            job.finished_at = finished_at
            job.error_code = None
            job.error_message = None
            await session.commit()

    async def complete_failure(
        self,
        job_id: str,
        status: JobStatus,
        error_code: str,
        error_message: str,
        finished_at: datetime,
    ) -> None:
        async with self._sessions() as session:
            await session.execute(
                update(JobRow)
                .where(
                    JobRow.job_id == job_id,
                    JobRow.status.in_(
                        [JobStatus.PENDING.value, JobStatus.RUNNING.value]
                    ),
                )
                .values(
                    status=status.value,
                    finished_at=finished_at,
                    error_code=error_code,
                    error_message=error_message,
                )
            )
            await session.commit()

    async def recover_incomplete(self) -> int:
        async with self._sessions() as session:
            result = await session.execute(
                update(JobRow)
                .where(
                    JobRow.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value])
                )
                .values(
                    status=JobStatus.FAILED.value,
                    finished_at=utc_now(),
                    error_code="interrupted_by_restart",
                    error_message="задание не завершено до перезапуска",
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def list_reports(self, submission_id: str) -> tuple[StoredReport, ...]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(ReportRow)
                    .join(JobRow, ReportRow.job_id == JobRow.job_id)
                    .where(JobRow.submission_id == submission_id)
                    .order_by(ReportRow.created_at)
                )
            ).scalars().all()
            return tuple(_report_from_row(row) for row in rows)
