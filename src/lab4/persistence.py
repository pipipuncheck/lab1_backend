"""Хранилище ЛР 4: попытки, решения преподавателя, readiness и восстановление.

SQL-таблицы добавляются к метаданным ``lab3.persistence.Base`` отдельной
миграцией ``0002_reliability_and_decisions``. In-memory и SQL-хранилища
реализуют один контракт: канонический отчёт у job только один, попытки и
решения append-only, история не перезаписывается.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from lab1.models import Submission
from lab1.repository import IngestStatus
from lab3.errors import DependencyUnavailableError
from lab3.models import AnalysisJob, JobStatus, StoredReport
from lab3.persistence import (
    Base,
    InMemoryJobStore,
    JobRow,
    ReportRow,
    SqlJobStore,
    _job_from_row,
    _report_from_row,
    _submission_from_row,
)

from lab4.models import AttemptRecord, TeacherDecision


class AttemptRow(Base):
    __tablename__ = "analysis_attempts"
    __table_args__ = (
        UniqueConstraint("job_id", "attempt_no", name="uq_attempt_job_attempt_no"),
    )

    attempt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_jobs.job_id"), index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer)
    analyzer_id: Mapped[str] = mapped_column(String(64))
    analyzer_version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagnostics: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class TeacherDecisionRow(Base):
    __tablename__ = "teacher_decisions"

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_reports.report_id"), index=True
    )
    teacher_id: Mapped[str] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(32))
    rationale: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _attempt_from_row(row: AttemptRow) -> AttemptRecord:
    return AttemptRecord(
        attempt_id=row.attempt_id,
        job_id=row.job_id,
        attempt_no=row.attempt_no,
        analyzer_id=row.analyzer_id,
        analyzer_version=row.analyzer_version,
        status=row.status,
        started_at=row.started_at,
        finished_at=row.finished_at,
        duration_ms=row.duration_ms,
        error_code=row.error_code,
        error_message=row.error_message,
        diagnostics=row.diagnostics,
    )


def _decision_from_row(row: TeacherDecisionRow) -> TeacherDecision:
    return TeacherDecision(
        decision_id=row.decision_id,
        report_id=row.report_id,
        teacher_id=row.teacher_id,
        outcome=row.outcome,
        rationale=row.rationale,
        created_at=row.created_at,
    )


class Lab4InMemoryStore(InMemoryJobStore):
    """Та же семантика, что у SQL-хранилища, без внешней БД."""

    def __init__(self) -> None:
        super().__init__()
        self._attempts: dict[str, AttemptRecord] = {}
        self._decisions: list[TeacherDecision] = []
        self.available = True
        self.fail_next_commit = False

    def _check_available(self) -> None:
        if not self.available:
            raise DependencyUnavailableError("база данных недоступна")
        if self.fail_next_commit:
            self.fail_next_commit = False
            raise DependencyUnavailableError("commit не подтверждён; запрос можно повторить")

    async def add_submission(self, item: Submission) -> IngestStatus:
        self._check_available()
        return await super().add_submission(item)

    async def create_job(self, job: AnalysisJob) -> tuple[AnalysisJob, bool]:
        self._check_available()
        return await super().create_job(job)

    async def complete_success(
        self,
        job_id: str,
        payload: dict[str, Any],
        analyzer_version: str,
        finished_at: datetime,
    ) -> None:
        existing = await self.get_report_for_job(job_id)
        if existing is not None:
            job = self._jobs.get(job_id)
            if job is not None and job.status not in (
                JobStatus.SUCCEEDED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
                JobStatus.TIMED_OUT,
            ):
                self._jobs[job_id] = replace(
                    job, status=JobStatus.SUCCEEDED, finished_at=finished_at
                )
            return
        await super().complete_success(job_id, payload, analyzer_version, finished_at)

    async def ping(self) -> bool:
        return self.available

    async def get_report(self, report_id: str) -> StoredReport | None:
        return self._reports.get(report_id)

    async def get_report_for_job(self, job_id: str) -> StoredReport | None:
        for report in self._reports.values():
            if report.job_id == job_id:
                return report
        return None

    async def list_incomplete(self) -> tuple[AnalysisJob, ...]:
        return tuple(
            sorted(
                (
                    job
                    for job in self._jobs.values()
                    if job.status in (JobStatus.PENDING, JobStatus.RUNNING)
                ),
                key=lambda job: job.created_at,
            )
        )

    async def requeue(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if job is None or job.status not in (JobStatus.PENDING, JobStatus.RUNNING):
            return False
        self._jobs[job_id] = replace(
            job,
            status=JobStatus.PENDING,
            started_at=None,
            finished_at=None,
            error_code=None,
            error_message=None,
        )
        return True

    async def start_attempt(
        self,
        job_id: str,
        attempt_no: int,
        analyzer_id: str,
        analyzer_version: str,
        started_at: datetime,
    ) -> AttemptRecord:
        record = AttemptRecord(
            attempt_id=f"att-{uuid.uuid4().hex}",
            job_id=job_id,
            attempt_no=attempt_no,
            analyzer_id=analyzer_id,
            analyzer_version=analyzer_version,
            status="started",
            started_at=started_at,
        )
        self._attempts[record.attempt_id] = record
        return record

    async def finish_attempt(
        self,
        attempt_id: str,
        status: str,
        finished_at: datetime,
        duration_ms: int,
        error_code: str | None = None,
        error_message: str | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> AttemptRecord | None:
        record = self._attempts.get(attempt_id)
        if record is None:
            return None
        updated = replace(
            record,
            status=status,
            finished_at=finished_at,
            duration_ms=duration_ms,
            error_code=error_code,
            error_message=error_message,
            diagnostics=diagnostics,
        )
        self._attempts[attempt_id] = updated
        return updated

    async def list_attempts(self, job_id: str | None = None) -> tuple[AttemptRecord, ...]:
        items = self._attempts.values()
        if job_id is not None:
            items = [item for item in items if item.job_id == job_id]
        return tuple(sorted(items, key=lambda item: (item.started_at, item.attempt_no)))

    async def next_job_attempt_no(self, job_id: str) -> int:
        numbers = [
            item.attempt_no for item in self._attempts.values() if item.job_id == job_id
        ]
        return max(numbers, default=0) + 1

    async def add_decision(self, decision: TeacherDecision) -> TeacherDecision:
        self._decisions.append(decision)
        return decision

    async def list_decisions(self, report_id: str) -> tuple[TeacherDecision, ...]:
        items = [item for item in self._decisions if item.report_id == report_id]
        return tuple(sorted(items, key=lambda item: item.created_at))


class Lab4SqlStore(SqlJobStore):
    """PostgreSQL-хранилище ЛР 4."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        super().__init__(session_factory)
        self.available = True

    async def ping(self) -> bool:
        if not self.available:
            return False
        try:
            async with self._sessions() as session:
                await session.execute(select(1))
            return True
        except SQLAlchemyError:
            return False

    async def get_report(self, report_id: str) -> StoredReport | None:
        async with self._sessions() as session:
            row = await session.get(ReportRow, report_id)
            return _report_from_row(row) if row else None

    async def get_report_for_job(self, job_id: str) -> StoredReport | None:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(ReportRow).where(ReportRow.job_id == job_id)
                )
            ).scalar_one_or_none()
            return _report_from_row(row) if row else None

    async def complete_success(
        self,
        job_id: str,
        payload: dict[str, Any],
        analyzer_version: str,
        finished_at: datetime,
    ) -> None:
        # Идемпотентная повторная запись: канонический отчёт уже есть.
        existing = await self.get_report_for_job(job_id)
        if existing is not None:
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
                        status=JobStatus.SUCCEEDED.value,
                        finished_at=finished_at,
                        error_code=None,
                        error_message=None,
                    )
                )
                await session.commit()
            return
        await super().complete_success(job_id, payload, analyzer_version, finished_at)

    async def list_incomplete(self) -> tuple[AnalysisJob, ...]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(JobRow)
                    .where(
                        JobRow.status.in_(
                            [JobStatus.PENDING.value, JobStatus.RUNNING.value]
                        )
                    )
                    .order_by(JobRow.created_at)
                )
            ).scalars().all()
            return tuple(_job_from_row(row) for row in rows)

    async def requeue(self, job_id: str) -> bool:
        async with self._sessions() as session:
            result = await session.execute(
                update(JobRow)
                .where(
                    JobRow.job_id == job_id,
                    JobRow.status.in_(
                        [JobStatus.PENDING.value, JobStatus.RUNNING.value]
                    ),
                )
                .values(
                    status=JobStatus.PENDING.value,
                    started_at=None,
                    finished_at=None,
                    error_code=None,
                    error_message=None,
                )
            )
            await session.commit()
            return bool(result.rowcount)

    async def start_attempt(
        self,
        job_id: str,
        attempt_no: int,
        analyzer_id: str,
        analyzer_version: str,
        started_at: datetime,
    ) -> AttemptRecord:
        row = AttemptRow(
            attempt_id=f"att-{uuid.uuid4().hex}",
            job_id=job_id,
            attempt_no=attempt_no,
            analyzer_id=analyzer_id,
            analyzer_version=analyzer_version,
            status="started",
            started_at=started_at,
        )
        async with self._sessions() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                raise
        return _attempt_from_row(row)

    async def finish_attempt(
        self,
        attempt_id: str,
        status: str,
        finished_at: datetime,
        duration_ms: int,
        error_code: str | None = None,
        error_message: str | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> AttemptRecord | None:
        async with self._sessions() as session:
            row = await session.get(AttemptRow, attempt_id)
            if row is None:
                return None
            row.status = status
            row.finished_at = finished_at
            row.duration_ms = duration_ms
            row.error_code = error_code
            row.error_message = error_message
            row.diagnostics = diagnostics
            await session.commit()
            return _attempt_from_row(row)

    async def list_attempts(self, job_id: str | None = None) -> tuple[AttemptRecord, ...]:
        async with self._sessions() as session:
            statement = select(AttemptRow)
            if job_id is not None:
                statement = statement.where(AttemptRow.job_id == job_id)
            statement = statement.order_by(AttemptRow.started_at, AttemptRow.attempt_no)
            rows: Sequence[AttemptRow] = (await session.execute(statement)).scalars().all()
            return tuple(_attempt_from_row(row) for row in rows)

    async def next_job_attempt_no(self, job_id: str) -> int:
        async with self._sessions() as session:
            value = (
                await session.execute(
                    select(func.max(AttemptRow.attempt_no)).where(
                        AttemptRow.job_id == job_id
                    )
                )
            ).scalar_one_or_none()
            return int(value or 0) + 1

    async def add_decision(self, decision: TeacherDecision) -> TeacherDecision:
        async with self._sessions() as session:
            session.add(
                TeacherDecisionRow(
                    decision_id=decision.decision_id,
                    report_id=decision.report_id,
                    teacher_id=decision.teacher_id,
                    outcome=decision.outcome,
                    rationale=decision.rationale,
                    created_at=decision.created_at,
                )
            )
            await session.commit()
        return decision

    async def list_decisions(self, report_id: str) -> tuple[TeacherDecision, ...]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(TeacherDecisionRow)
                    .where(TeacherDecisionRow.report_id == report_id)
                    .order_by(TeacherDecisionRow.created_at, TeacherDecisionRow.decision_id)
                )
            ).scalars().all()
            return tuple(_decision_from_row(row) for row in rows)
