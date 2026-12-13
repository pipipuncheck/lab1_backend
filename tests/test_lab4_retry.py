"""ЛР 4: классификация ошибок, max_attempts, backoff и jitter."""

from __future__ import annotations

import threading
import time

import pytest
from lab1.models import AnalysisReport, Evidence, Submission
from lab3.errors import PermanentAnalyzerError, TransientAnalyzerError
from lab3.models import AnalysisRequest, JobStatus, Principal

from lab4.retry import RetryPolicy, classify_error


class FlakyAnalyzer:
    analyzer_id = "flaky"
    analyzer_version = "1.0.0"

    def __init__(self, fail_times: int, error_factory) -> None:
        self.fail_times = fail_times
        self.error_factory = error_factory
        self.calls = 0
        self._lock = threading.Lock()

    def analyze(self, submission: Submission, context) -> AnalysisReport:
        with self._lock:
            self.calls += 1
            call = self.calls
        if call <= self.fail_times:
            raise self.error_factory(f"временный отказ #{call}")
        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=("ok",),
            evidence=(Evidence(1, 1, "строка"),),
        )


DEFERRED: list[float] = []


async def _fake_sleep(delay: float) -> None:
    DEFERRED.append(delay)


@pytest.fixture(autouse=True)
def clear_deferred():
    DEFERRED.clear()
    yield
    DEFERRED.clear()


def _principal() -> Principal:
    return Principal(role="teacher", subject_id="teacher-1", assignment_id="assignment-demo")


async def _run_service(service, store, submission, analyzer_id="flaky"):
    await store.add_submission(submission)
    job, _ = await service.submit(
        submission.submission_id,
        AnalysisRequest(
            idempotency_key=f"key-{analyzer_id}-{submission.submission_id}",
            analyzer_id=analyzer_id,
            config_hash="cfg",
        ),
        _principal(),
    )
    outcome = await service.executor.wait(job.job_id)
    final = await store.get_job(job.job_id)
    attempts = await store.list_attempts(job.job_id)
    await service.executor.stop()
    return outcome, final, attempts


def test_delay_is_exponential_with_bounded_seeded_jitter():
    first = RetryPolicy(max_attempts=4, base_delay=0.1, max_delay=0.25, jitter_ratio=0.2, seed=7)
    second = RetryPolicy(max_attempts=4, base_delay=0.1, max_delay=0.25, jitter_ratio=0.2, seed=7)
    assert [first.delay(index) for index in range(1, 5)] == [
        second.delay(index) for index in range(1, 5)
    ]
    for index, raw in zip(range(1, 5), [0.1, 0.2, 0.25, 0.25]):
        value = first.delay(index)
        assert raw <= value <= raw * 1.2


def test_classification_is_conservative():
    assert classify_error(TransientAnalyzerError("нет сети")) == "transient"
    assert classify_error(PermanentAnalyzerError("неверная схема")) == "permanent"
    assert classify_error(RuntimeError("неизвестно")) == "permanent"
    assert classify_error(SyntaxError("недопустимый код")) == "permanent"


async def test_transient_error_retried_then_succeeds(
    lab4_service_factory, lab4_retry, lab3_submission
):
    analyzer = FlakyAnalyzer(2, TransientAnalyzerError)
    service, store = lab4_service_factory(
        analyzers={"flaky": analyzer}, policy=lab4_retry, sleep=_fake_sleep
    )
    outcome, final, attempts = await _run_service(service, store, lab3_submission)

    assert outcome.status == JobStatus.SUCCEEDED
    assert final.status == JobStatus.SUCCEEDED
    assert analyzer.calls == 3
    assert len(DEFERRED) == 2
    assert [attempt.status for attempt in attempts] == ["failed", "failed", "succeeded"]
    assert [attempt.error_code for attempt in attempts[:2]] == [
        "transient_analyzer_error",
        "transient_analyzer_error",
    ]
    assert len(await store.list_reports(lab3_submission.submission_id)) == 1


async def test_permanent_error_is_not_retried(
    lab4_service_factory, lab4_retry, lab3_submission
):
    analyzer = FlakyAnalyzer(10, PermanentAnalyzerError)
    service, store = lab4_service_factory(
        analyzers={"flaky": analyzer}, policy=lab4_retry, sleep=_fake_sleep
    )
    outcome, final, attempts = await _run_service(service, store, lab3_submission)

    assert outcome.status == JobStatus.FAILED
    assert final.error_code == "permanent_analyzer_error"
    assert analyzer.calls == 1
    assert DEFERRED == []
    assert len(attempts) == 1
    assert await store.list_reports(lab3_submission.submission_id) == ()


async def test_unknown_error_is_not_retried(
    lab4_service_factory, lab4_retry, lab3_submission
):
    analyzer = FlakyAnalyzer(10, RuntimeError)
    service, store = lab4_service_factory(
        analyzers={"flaky": analyzer}, policy=lab4_retry, sleep=_fake_sleep
    )
    outcome, final, _ = await _run_service(service, store, lab3_submission)

    assert outcome.status == JobStatus.FAILED
    assert final.error_code == "RuntimeError"
    assert analyzer.calls == 1
    assert DEFERRED == []


async def test_retry_exhaustion_is_explicit(
    lab4_service_factory, lab4_retry, lab3_submission
):
    analyzer = FlakyAnalyzer(10, TransientAnalyzerError)
    service, store = lab4_service_factory(
        analyzers={"flaky": analyzer}, policy=lab4_retry, sleep=_fake_sleep
    )
    outcome, final, attempts = await _run_service(service, store, lab3_submission)

    assert outcome.status == JobStatus.FAILED
    assert final.error_code == "retry_exhausted"
    assert "3" in (final.error_message or "")
    assert analyzer.calls == 3
    assert len(DEFERRED) == 2
    assert len(attempts) == 3
    assert await store.list_reports(lab3_submission.submission_id) == ()


class SlowFirstAnalyzer:
    analyzer_id = "slow"
    analyzer_version = "1.0.0"

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def analyze(self, submission: Submission, context) -> AnalysisReport:
        with self._lock:
            self.calls += 1
            call = self.calls
        if call == 1:
            time.sleep(0.15)
        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=("ok",),
        )


async def test_timeout_is_retried_and_write_stays_single(
    lab4_service_factory, lab4_retry, lab3_submission
):
    analyzer = SlowFirstAnalyzer()
    service, store = lab4_service_factory(
        analyzers={"slow": analyzer},
        policy=lab4_retry,
        sleep=_fake_sleep,
        timeout_seconds=0.05,
    )
    outcome, final, attempts = await _run_service(
        service, store, lab3_submission, analyzer_id="slow"
    )

    assert outcome.status == JobStatus.SUCCEEDED
    assert analyzer.calls == 2
    assert [attempt.status for attempt in attempts] == ["timed_out", "succeeded"]
    reports = await store.list_reports(lab3_submission.submission_id)
    assert len(reports) == 1


async def test_timeout_exhaustion_reports_retry_exhausted(
    lab4_service_factory, lab3_submission
):
    class Hang:
        analyzer_id = "hang"
        analyzer_version = "1.0.0"

        def analyze(self, submission, context):
            time.sleep(0.05)
            raise AssertionError("не должно выполниться")

    policy = RetryPolicy(max_attempts=2, base_delay=0.001, max_delay=0.001, seed=1)
    service, store = lab4_service_factory(
        analyzers={"hang": Hang()},
        policy=policy,
        sleep=_fake_sleep,
        timeout_seconds=0.001,
    )
    outcome, final, attempts = await _run_service(
        service, store, lab3_submission, analyzer_id="hang"
    )

    assert outcome.status == JobStatus.TIMED_OUT
    assert final.error_code == "retry_exhausted"
    assert len(attempts) == 2
    assert all(attempt.status == "timed_out" for attempt in attempts)
