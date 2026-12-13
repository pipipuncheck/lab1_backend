"""Сервис ЛР 4: восстановление, решения преподавателя, диагностика.

Сервис остаётся независимым от FastAPI. Он расширяет сервис ЛР 3:
наследует постановку/опрос/отмену и добавляет startup-восстановление
незавершённых queued/running job, append-only решения преподавателя и
сводку наблюдаемости.
"""

from __future__ import annotations

import dataclasses
import statistics
import uuid
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Protocol

from lab1.models import AnalysisContext, Assignment, Submission
from lab3.errors import JobNotFoundError
from lab3.executor import AttemptEnd, AttemptStart, ExecutionOutcome, JobExecutor
from lab3.models import AnalysisJob, JobStatus, Principal, StoredReport, utc_now
from lab3.persistence import JobStore
from lab3.service import AnalysisJobService

from lab4.errors import DecisionValidationError, TeacherRequiredError
from lab4.logging import StructuredLogger, safe_error
from lab4.models import (
    AttemptRecord,
    DecisionOutcome,
    RecoveryReport,
    TeacherDecision,
    TeacherDecisionInput,
)
from lab4.retry import RetryPolicy


class Lab4Store(JobStore, Protocol):
    async def ping(self) -> bool: ...

    async def get_report(self, report_id: str) -> StoredReport | None: ...

    async def get_report_for_job(self, job_id: str) -> StoredReport | None: ...

    async def list_incomplete(self) -> tuple[AnalysisJob, ...]: ...

    async def requeue(self, job_id: str) -> bool: ...

    async def start_attempt(
        self,
        job_id: str,
        attempt_no: int,
        analyzer_id: str,
        analyzer_version: str,
        started_at: datetime,
    ) -> AttemptRecord: ...

    async def finish_attempt(
        self,
        attempt_id: str,
        status: str,
        finished_at: datetime,
        duration_ms: int,
        error_code: str | None = None,
        error_message: str | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> AttemptRecord | None: ...

    async def list_attempts(self, job_id: str | None = None) -> tuple[AttemptRecord, ...]: ...

    async def next_job_attempt_no(self, job_id: str) -> int: ...

    async def add_decision(self, decision: TeacherDecision) -> TeacherDecision: ...

    async def list_decisions(self, report_id: str) -> tuple[TeacherDecision, ...]: ...


def _milliseconds(started: datetime | None, finished: datetime | None) -> int | None:
    if started is None or finished is None:
        return None
    return max(0, int((finished - started).total_seconds() * 1000))


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return round(ordered[index], 2)


class Lab4Service(AnalysisJobService):
    def __init__(
        self,
        store: Lab4Store,
        executor: JobExecutor,
        analyzers: Mapping[str, Any],
        assignments: Mapping[str, Assignment] | None = None,
        *,
        retry_policy: RetryPolicy | None = None,
        logger: StructuredLogger | None = None,
    ) -> None:
        super().__init__(store, executor, analyzers, assignments)
        self._lab4_store = store
        self.retry_policy = retry_policy or RetryPolicy()
        self.log = logger or StructuredLogger()

    # --- наблюдаемость попыток -------------------------------------------

    def wire_callbacks(self) -> None:
        self._executor.set_callbacks(
            self.on_start,
            self.on_complete,
            on_attempt_start=self.on_attempt_start,
            on_attempt_end=self.on_attempt_end,
            on_retry=self.on_retry,
        )

    async def on_attempt_start(self, event: AttemptStart) -> str | None:
        record = await self._lab4_store.start_attempt(
            event.job.job_id,
            event.attempt_no,
            event.analyzer_id,
            event.analyzer_version,
            event.started_at,
        )
        self.log.info(
            "attempt_started",
            job_id=event.job.job_id,
            submission_id=event.job.submission_id,
            attempt_no=event.attempt_no,
            status="started",
            analyzer_id=event.analyzer_id,
            analyzer_version=event.analyzer_version,
        )
        return record.attempt_id

    async def on_attempt_end(self, event: AttemptEnd) -> None:
        await self._lab4_store.finish_attempt(
            event.attempt_id or "",
            event.status,
            event.finished_at,
            event.duration_ms,
            event.error_code,
            safe_error(event.error_message) if event.error_message else None,
        )
        self.log.info(
            "attempt_finished",
            job_id=event.job.job_id,
            attempt_no=event.attempt_no,
            status=event.status,
            duration_ms=event.duration_ms,
            error_code=event.error_code,
            analyzer_id=event.job.analyzer_id,
        )

    async def on_retry(
        self, job: AnalysisJob, attempt_no: int, delay: float, error_code: str
    ) -> None:
        self.log.warning(
            "retry_scheduled",
            job_id=job.job_id,
            attempt_no=attempt_no + 1,
            status="retry",
            error_code=error_code,
            retry_delay_ms=int(delay * 1000),
            analyzer_id=job.analyzer_id,
        )

    async def on_start(self, job: AnalysisJob) -> None:
        await super().on_start(job)
        self.log.info(
            "job_started",
            job_id=job.job_id,
            attempt_no=job.attempt_no,
            status=JobStatus.RUNNING.value,
            analyzer_id=job.analyzer_id,
        )

    async def on_complete(self, job: AnalysisJob, outcome: ExecutionOutcome) -> None:
        if outcome.error_message:
            outcome = dataclasses.replace(
                outcome, error_message=safe_error(outcome.error_message)
            )
        try:
            await super().on_complete(job, outcome)
        except Exception as exc:  # noqa: BLE001 - фиксируем и пробрасываем
            self.log.error(
                "job_persist_failed",
                job_id=job.job_id,
                status="persist_failed",
                error_code=getattr(exc, "code", type(exc).__name__),
                analyzer_id=job.analyzer_id,
            )
            raise
        updated = await self.store.get_job(job.job_id)
        status = updated.status.value if updated else outcome.status.value
        self.log.info(
            "job_finished",
            job_id=job.job_id,
            attempt_no=job.attempt_no,
            status=status,
            duration_ms=_milliseconds(
                updated.started_at if updated else job.started_at,
                updated.finished_at if updated else utc_now(),
            ),
            error_code=updated.error_code if updated else outcome.error_code,
            analyzer_id=job.analyzer_id,
            analyzer_version=getattr(
                self._analyzers.get(job.analyzer_id), "analyzer_version", None
            ),
        )

    async def submit(self, submission_id: str, request: Any, principal: Principal):  # type: ignore[override]
        job, created = await super().submit(submission_id, request, principal)
        self.log.info(
            "job_accepted",
            job_id=job.job_id,
            submission_id=job.submission_id,
            status=job.status.value,
            analyzer_id=job.analyzer_id,
        )
        return job, created

    # --- восстановление ---------------------------------------------------

    async def startup_recover(self, mode: str = "requeue") -> RecoveryReport:
        """Startup-проход одного экземпляра сервиса.

        ``requeue`` — pending/running возвращаются в очередь, а не теряются.
        ``fail`` — прежняя политика ЛР 3 (``interrupted_by_restart``).
        """
        if mode == "fail":
            changed = await self._lab4_store.recover_incomplete()
            self.log.warning("recovery_completed", recovered=changed, requeued=0)
            return RecoveryReport(
                scanned=changed, requeued=0, already_saved=0, failed_mode=changed
            )

        incomplete = await self._lab4_store.list_incomplete()
        requeued = 0
        already_saved = 0
        for job in incomplete:
            report = await self._lab4_store.get_report_for_job(job.job_id)
            now = utc_now()
            attempt_no = await self._lab4_store.next_job_attempt_no(job.job_id)
            if report is not None:
                # Остановка после сохранения, но до подтверждения клиенту:
                # отчёт уже канонический, дубль не создаётся.
                await self._lab4_store.complete_success(
                    job.job_id, report.payload, report.analyzer_version, now
                )
                record = await self._lab4_store.start_attempt(
                    job.job_id,
                    attempt_no,
                    job.analyzer_id,
                    report.analyzer_version,
                    now,
                )
                await self._lab4_store.finish_attempt(
                    record.attempt_id,
                    "recovered_after_save",
                    now,
                    0,
                    diagnostics={"phase": "after_save_before_ack"},
                )
                already_saved += 1
                self.log.warning(
                    "recovery_after_save",
                    job_id=job.job_id,
                    status=JobStatus.SUCCEEDED.value,
                    analyzer_id=job.analyzer_id,
                    analyzer_version=report.analyzer_version,
                )
                continue

            submission = await self._lab4_store.get_submission(job.submission_id)
            if submission is None:
                await self._lab4_store.complete_failure(
                    job.job_id,
                    JobStatus.FAILED,
                    "submission_missing",
                    "сдача задания отсутствует",
                    now,
                )
                continue

            # Остановка после вычисления, но до сохранения, либо job из
            # очереди: диагностическая попытка сохраняется, job ставится заново.
            record = await self._lab4_store.start_attempt(
                job.job_id,
                attempt_no,
                job.analyzer_id,
                getattr(self._analyzers.get(job.analyzer_id), "analyzer_version", "unknown"),
                now,
            )
            await self._lab4_store.finish_attempt(
                record.attempt_id,
                "interrupted",
                now,
                0,
                error_code="interrupted_by_restart",
                error_message="задание не завершено до перезапуска",
                diagnostics={"phase": "before_save", "previous_status": job.status.value},
            )
            await self._lab4_store.requeue(job.job_id)
            updated = await self._lab4_store.get_job(job.job_id)
            if updated is None:
                continue
            assignment = self._assignments.get(
                submission.assignment_id,
                Assignment(assignment_id=submission.assignment_id),
            )
            context = AnalysisContext(
                assignment=assignment,
                metadata={"submission_hash": submission.content_hash},
            )
            self._executor.submit(
                updated, submission, context, attempt_offset=attempt_no
            )
            requeued += 1
            self.log.warning(
                "recovery_requeued",
                job_id=job.job_id,
                status=JobStatus.PENDING.value,
                analyzer_id=job.analyzer_id,
                recovered=True,
            )

        self.log.info(
            "recovery_completed",
            recovered=requeued + already_saved,
            requeued=requeued,
        )
        return RecoveryReport(
            scanned=len(incomplete),
            requeued=requeued,
            already_saved=already_saved,
        )

    # --- решения преподавателя -------------------------------------------

    async def _report_context(
        self, report_id: str
    ) -> tuple[StoredReport, AnalysisJob, Submission]:
        report = await self._lab4_store.get_report(report_id)
        if report is None:
            raise JobNotFoundError("отчёт не найден")
        job = await self._lab4_store.get_job(report.job_id)
        if job is None:
            raise JobNotFoundError("отчёт не найден")
        submission = await self._lab4_store.get_submission(job.submission_id)
        if submission is None:
            raise JobNotFoundError("отчёт не найден")
        return report, job, submission

    async def decide(
        self, report_id: str, data: TeacherDecisionInput, principal: Principal
    ) -> TeacherDecision:
        # Решение создаёт только человек-преподаватель, не анализатор.
        if principal.role != "teacher":
            raise TeacherRequiredError("решение принимает только преподаватель")
        report, _job, submission = await self._report_context(report_id)
        if principal.assignment_id is None or not principal.can_read(submission):
            raise JobNotFoundError("отчёт не найден")
        if data.outcome is DecisionOutcome.POLICY_VIOLATION and not data.rationale.strip():
            raise DecisionValidationError(
                "policy_violation требует непустое rationale; score его не заполняет"
            )
        decision = TeacherDecision(
            decision_id=f"dec-{uuid.uuid4().hex}",
            report_id=report.report_id,
            teacher_id=principal.subject_id,
            outcome=data.outcome.value,
            rationale=data.rationale.strip(),
            created_at=utc_now(),
        )
        await self._lab4_store.add_decision(decision)
        self.log.info(
            "teacher_decision_saved",
            report_id=report.report_id,
            decision_id=decision.decision_id,
            teacher_id=principal.subject_id,
            outcome=decision.outcome,
        )
        return decision

    async def list_decisions(
        self, report_id: str, principal: Principal
    ) -> tuple[TeacherDecision, ...]:
        if principal.role != "teacher":
            raise TeacherRequiredError("история решений доступна преподавателю")
        _report, _job, submission = await self._report_context(report_id)
        if principal.assignment_id is None or not principal.can_read(submission):
            raise JobNotFoundError("отчёт не найден")
        return await self._lab4_store.list_decisions(report_id)

    async def feedback(
        self, submission_id: str, principal: Principal
    ) -> list[dict[str, Any]]:
        submission = await self._lab4_store.get_submission(submission_id)
        if submission is None or not principal.can_read(submission):
            raise JobNotFoundError("сдача не найдена")
        reports = await self._lab4_store.list_reports(submission_id)
        result: list[dict[str, Any]] = []
        for report in reports:
            decisions = await self._lab4_store.list_decisions(report.report_id)
            latest = decisions[-1] if decisions else None
            result.append(
                {
                    "report": report.as_dict(),
                    "decision": latest.as_dict() if latest else None,
                }
            )
        return result

    # --- диагностика ------------------------------------------------------

    async def is_ready(self) -> tuple[bool, str]:
        if self._executor.stopping:
            return False, "shutting_down"
        try:
            ok = await self._lab4_store.ping()
        except Exception:  # noqa: BLE001 - readiness не должен падать
            ok = False
        return (True, "ok") if ok else (False, "database_unavailable")

    async def summary(self) -> dict[str, Any]:
        jobs = await self._lab4_store.list_jobs()
        attempts = await self._lab4_store.list_attempts()
        statuses = Counter(job.status.value for job in jobs)
        durations = [
            value
            for job in jobs
            if (value := _milliseconds(job.started_at, job.finished_at)) is not None
        ]
        attempts_by_job: Counter[str] = Counter(item.job_id for item in attempts)
        retry_count = sum(max(0, count - 1) for count in attempts_by_job.values())
        error_codes = Counter(
            item.error_code for item in attempts if item.error_code is not None
        )
        return {
            "jobs_total": len(jobs),
            "jobs_by_status": {
                status.value: statuses.get(status.value, 0) for status in JobStatus
            },
            "attempts_total": len(attempts),
            "retries": retry_count,
            "retried_jobs": sum(1 for count in attempts_by_job.values() if count > 1),
            "processing_ms": {
                "avg": round(statistics.fmean(durations), 2) if durations else None,
                "median": round(statistics.median(durations), 2) if durations else None,
                "p95": _p95([float(value) for value in durations]),
                "max": max(durations) if durations else None,
            },
            "error_codes": dict(sorted(error_codes.items())),
        }

    def retry_description(self) -> dict[str, Any]:
        return self.retry_policy.describe()


__all__ = ["Lab4Service", "Lab4Store", "_milliseconds", "safe_error"]
