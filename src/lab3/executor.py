"""Ограниченный асинхронный исполнитель заданий с повторами.

Постановка и выполнение разделены: submit() только кладёт задание в
ограниченную очередь, а _run()/'worker' исполняет его. Синхронный analyze
ЛР 1 вызывается в ThreadPoolExecutor, поэтому event loop не блокируется.
Отмена кооперативная: синхронный адаптер может проверять событие через
cancellation_requested(); асинхронная задача при этом всегда отменяется и
не остаётся без управления.

ЛР 4 добавляет ограниченные повторы: политика передаётся снаружи
(duck-typed объект с max_attempts/retry_on_timeout/is_retryable/delay),
а каждая попытка отдельно наблюдаема через on_attempt_start/on_attempt_end.
Тайм-аут не отменяет внешнюю операцию: результат пишется идемпотентно.
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from lab1.models import AnalysisContext, AnalysisReport, Submission

from lab3.errors import QueueFullError
from lab3.models import AnalyzerAdapter, AnalysisJob, JobStatus, utc_now

_CANCEL_CONTEXT: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "lab3_cancel_event", default=None
)


def cancellation_requested() -> bool:
    """True, если исполняемому адаптеру запрошена отмена."""
    event = _CANCEL_CONTEXT.get()
    return event is not None and event.is_set()


@dataclass(frozen=True)
class ExecutionOutcome:
    status: JobStatus
    report: AnalysisReport | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class AttemptStart:
    """Наблюдаемое начало одной попытки job."""

    job: AnalysisJob
    attempt_no: int
    analyzer_id: str
    analyzer_version: str
    started_at: datetime


@dataclass(frozen=True)
class AttemptEnd:
    """Наблюдаемый конец одной попытки job."""

    job: AnalysisJob
    attempt_id: str | None
    attempt_no: int
    status: str
    started_at: datetime
    finished_at: datetime
    duration_ms: int
    error_code: str | None = None
    error_message: str | None = None


OnStart = Callable[[AnalysisJob], Awaitable[None]]
OnComplete = Callable[[AnalysisJob, ExecutionOutcome], Awaitable[None]]
OnAttemptStart = Callable[[AttemptStart], Awaitable[str | None]]
OnAttemptEnd = Callable[[AttemptEnd], Awaitable[None]]
OnRetry = Callable[[AnalysisJob, int, float, str], Awaitable[None]]


class JobExecutor:
    def __init__(
        self,
        analyzers: Mapping[str, AnalyzerAdapter],
        *,
        concurrency_limit: int = 3,
        queue_limit: int = 2,
        timeout_seconds: float = 2.0,
        pool: ThreadPoolExecutor | None = None,
        on_start: OnStart | None = None,
        on_complete: OnComplete | None = None,
        retry_policy: Any | None = None,
        on_attempt_start: OnAttemptStart | None = None,
        on_attempt_end: OnAttemptEnd | None = None,
        on_retry: OnRetry | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if concurrency_limit < 1 or queue_limit < 0:
            raise ValueError("concurrency_limit >= 1 and queue_limit >= 0 required")
        self._analyzers = dict(analyzers)
        self.concurrency_limit = concurrency_limit
        self.queue_limit = queue_limit
        self.timeout_seconds = timeout_seconds
        self._sem = asyncio.Semaphore(concurrency_limit)
        self._pool = pool or ThreadPoolExecutor(
            max_workers=concurrency_limit, thread_name_prefix="lab3-analyzer"
        )
        self._own_pool = pool is None
        self._on_start = on_start
        self._on_complete = on_complete
        self._retry_policy = retry_policy
        self._on_attempt_start = on_attempt_start
        self._on_attempt_end = on_attempt_end
        self._on_retry = on_retry
        self._sleep = sleep
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._futures: set[asyncio.Future[AnalysisReport]] = set()
        self._notifications: set[asyncio.Task[None]] = set()
        self._events: dict[str, threading.Event] = {}
        self._outcomes: dict[str, ExecutionOutcome] = {}
        self._attempt_offsets: dict[str, int] = {}
        self._cancelled_ids: set[str] = set()
        self._started_ids: set[str] = set()
        self._inflight = 0
        self._running = 0
        self._stopping = False

    def set_callbacks(
        self,
        on_start: OnStart | None,
        on_complete: OnComplete | None,
        *,
        on_attempt_start: OnAttemptStart | None = None,
        on_attempt_end: OnAttemptEnd | None = None,
        on_retry: OnRetry | None = None,
    ) -> None:
        """Подключить персистентность и наблюдаемость после создания сервиса."""
        self._on_start = on_start
        self._on_complete = on_complete
        if on_attempt_start is not None:
            self._on_attempt_start = on_attempt_start
        if on_attempt_end is not None:
            self._on_attempt_end = on_attempt_end
        if on_retry is not None:
            self._on_retry = on_retry

    @property
    def retry_policy(self) -> Any | None:
        return self._retry_policy

    @property
    def running_count(self) -> int:
        return self._running

    @property
    def queued_count(self) -> int:
        return max(0, self._inflight - self._running)

    @property
    def inflight_count(self) -> int:
        return self._inflight

    @property
    def stopping(self) -> bool:
        return self._stopping

    def outcome(self, job_id: str) -> ExecutionOutcome | None:
        return self._outcomes.get(job_id)

    def submit(
        self,
        job: AnalysisJob,
        submission: Submission,
        context: AnalysisContext,
        *,
        attempt_offset: int = 0,
    ) -> asyncio.Task[None]:
        """Постановка задания. Переполнение очереди — явный отказ."""
        if self._stopping:
            raise RuntimeError("executor is stopped")
        if job.analyzer_id not in self._analyzers:
            raise KeyError(job.analyzer_id)
        if self._inflight >= self.concurrency_limit + self.queue_limit:
            raise QueueFullError(
                f"очередь переполнена: in-flight={self._inflight}, "
                f"лимит={self.concurrency_limit + self.queue_limit}"
            )
        self._inflight += 1
        self._events[job.job_id] = threading.Event()
        self._attempt_offsets[job.job_id] = max(0, attempt_offset)
        task = asyncio.create_task(
            self._run(job, submission, context), name=f"lab3-job-{job.job_id}"
        )
        self._tasks[job.job_id] = task
        task.add_done_callback(lambda done, jid=job.job_id: self._forget(jid, done))
        return task

    def cancel(self, job_id: str) -> bool:
        """Отмена до старта и во время выполнения. Возвращает True, если запрос принят."""
        event = self._events.get(job_id)
        task = self._tasks.get(job_id)
        if event is None or task is None or task.done():
            return False
        event.set()
        self._cancelled_ids.add(job_id)
        if job_id in self._started_ids:
            # Асинхронная задача уже в работе: прерываем wait_for.
            task.cancel()
        # До старта достаточно события: задача сама перейдёт в cancelled,
        # когда дождётся семафора. Так не теряется запись результата.
        return True

    async def wait(self, job_id: str) -> ExecutionOutcome:
        task = self._tasks.get(job_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        return self._outcomes.get(
            job_id, ExecutionOutcome(JobStatus.FAILED, error_code="unknown_job")
        )

    async def stop(self) -> None:
        """Остановить все задачи и дождаться завершения всех потоков."""
        self._stopping = True
        for event in self._events.values():
            event.set()
        for task in list(self._tasks.values()):
            task.cancel()
        pending = [
            *list(self._tasks.values()),
            *list(self._futures),
            *list(self._notifications),
        ]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        # Дай done-callback'ам счётчика in-flight выполниться.
        await asyncio.sleep(0)
        if self._own_pool:
            self._pool.shutdown(wait=True, cancel_futures=True)

    def _forget(self, job_id: str, task: asyncio.Task[None]) -> None:
        if self._tasks.get(job_id) is task:
            self._tasks.pop(job_id, None)
        self._attempt_offsets.pop(job_id, None)
        self._inflight = max(0, self._inflight - 1)

    async def _notify(
        self, job: AnalysisJob, outcome: ExecutionOutcome
    ) -> None:
        self._outcomes[job.job_id] = outcome
        if self._on_complete is None:
            return
        # shield: завершающая запись в БД не должна быть отменена вместе с job.
        inner = asyncio.create_task(self._on_complete(job, outcome))
        self._notifications.add(inner)
        inner.add_done_callback(self._notifications.discard)
        await asyncio.shield(inner)

    def _max_attempts(self) -> int:
        policy = self._retry_policy
        return max(1, int(getattr(policy, "max_attempts", 1) or 1))

    def _retryable(self, exc: BaseException) -> bool:
        policy = self._retry_policy
        if policy is None:
            return False
        checker = getattr(policy, "is_retryable", None)
        return bool(checker(exc)) if checker is not None else False

    def _timeout_retryable(self) -> bool:
        policy = self._retry_policy
        return bool(getattr(policy, "retry_on_timeout", False))

    async def _record_attempt_start(
        self, job: AnalysisJob, attempt_no: int, started_at: datetime
    ) -> str | None:
        if self._on_attempt_start is None:
            return None
        analyzer_id = job.analyzer_id
        analyzer_version = getattr(
            self._analyzers.get(analyzer_id), "analyzer_version", "unknown"
        )
        try:
            return await self._on_attempt_start(
                AttemptStart(
                    job=job,
                    attempt_no=attempt_no,
                    analyzer_id=analyzer_id,
                    analyzer_version=analyzer_version,
                    started_at=started_at,
                )
            )
        except Exception:  # noqa: BLE001 - диагностика не должна ронять job
            return None

    async def _record_attempt_end(self, end: AttemptEnd) -> None:
        if self._on_attempt_end is None:
            return
        try:
            await self._on_attempt_end(end)
        except Exception:  # noqa: BLE001 - диагностика не должна ронять job
            return

    async def _run_once(
        self,
        job: AnalysisJob,
        submission: Submission,
        context: AnalysisContext,
        attempt_no: int,
    ) -> tuple[ExecutionOutcome, bool]:
        """Одна попытка. Возвращает итог и признак возможности повтора."""
        started_at = utc_now()
        started_clock = time.perf_counter()
        attempt_id = await self._record_attempt_start(job, attempt_no, started_at)
        analyzer = self._analyzers[job.analyzer_id]
        outcome = ExecutionOutcome(JobStatus.FAILED, error_code="internal_error")
        retryable = False
        try:
            loop = asyncio.get_running_loop()
            future = loop.run_in_executor(self._pool, analyzer.analyze, submission, context)
            self._futures.add(future)
            future.add_done_callback(self._futures.discard)
            try:
                report = await asyncio.wait_for(
                    asyncio.shield(future), self.timeout_seconds
                )
                outcome = ExecutionOutcome(JobStatus.SUCCEEDED, report=report)
            except asyncio.TimeoutError:
                outcome = ExecutionOutcome(
                    JobStatus.TIMED_OUT,
                    error_code="timeout",
                    error_message=f"превышен тайм-аут {self.timeout_seconds}s",
                )
                retryable = self._timeout_retryable()
            except asyncio.CancelledError:
                future.cancel()
                outcome = ExecutionOutcome(
                    JobStatus.CANCELLED, error_code="cancelled"
                )
                raise
            except Exception as exc:  # noqa: BLE001 - ошибка адаптера = статус job
                outcome = ExecutionOutcome(
                    JobStatus.FAILED,
                    error_code=getattr(exc, "code", type(exc).__name__),
                    error_message=str(exc),
                )
                retryable = self._retryable(exc)
        finally:
            finished_at = utc_now()
            duration_ms = int((time.perf_counter() - started_clock) * 1000)
            await self._record_attempt_end(
                AttemptEnd(
                    job=job,
                    attempt_id=attempt_id,
                    attempt_no=attempt_no,
                    status=outcome.status.value,
                    started_at=started_at,
                    finished_at=finished_at,
                    duration_ms=duration_ms,
                    error_code=outcome.error_code,
                    error_message=outcome.error_message,
                )
            )
        return outcome, retryable

    async def _run(
        self, job: AnalysisJob, submission: Submission, context: AnalysisContext
    ) -> None:
        outcome = ExecutionOutcome(JobStatus.FAILED, error_code="internal_error")
        started = False
        try:
            async with self._sem:
                event = self._events.get(job.job_id)
                if job.job_id in self._cancelled_ids or (event and event.is_set()):
                    outcome = ExecutionOutcome(
                        JobStatus.CANCELLED, error_code="cancelled_before_start"
                    )
                    return
                started = True
                self._running += 1
                self._started_ids.add(job.job_id)
                if self._on_start is not None:
                    await asyncio.shield(asyncio.create_task(self._on_start(job)))
                token = _CANCEL_CONTEXT.set(event)
                try:
                    max_attempts = self._max_attempts()
                    offset = self._attempt_offsets.get(job.job_id, 0)
                    for local_attempt in range(1, max_attempts + 1):
                        attempt_no = offset + local_attempt
                        outcome, retryable = await self._run_once(
                            job, submission, context, attempt_no
                        )
                        if retryable and local_attempt >= max_attempts:
                            outcome = ExecutionOutcome(
                                outcome.status,
                                error_code="retry_exhausted",
                                error_message=(
                                    f"исчерпаны попытки ({max_attempts}); "
                                    f"последняя ошибка: {outcome.error_code}"
                                ),
                            )
                            break
                        if not retryable or local_attempt >= max_attempts:
                            break
                        delay = float(
                            getattr(self._retry_policy, "delay", lambda _n: 0.0)(
                                local_attempt
                            )
                        )
                        if self._on_retry is not None:
                            try:
                                await self._on_retry(
                                    job,
                                    attempt_no,
                                    delay,
                                    outcome.error_code or "unknown",
                                )
                            except Exception:  # noqa: BLE001
                                pass
                        await self._sleep(delay)
                finally:
                    _CANCEL_CONTEXT.reset(token)
        except asyncio.CancelledError:
            if outcome.status not in (JobStatus.CANCELLED, JobStatus.TIMED_OUT):
                outcome = ExecutionOutcome(JobStatus.CANCELLED, error_code="cancelled")
            raise
        finally:
            if started:
                self._running -= 1
                self._started_ids.discard(job.job_id)
            await self._notify(job, outcome)
