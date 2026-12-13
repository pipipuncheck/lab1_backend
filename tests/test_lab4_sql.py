"""ЛР 4: SQL-специфичные проверки commit и идемпотентной записи."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from lab3.errors import DependencyUnavailableError
from lab3.models import JobStatus

from lab4.persistence import Lab4SqlStore


async def test_commit_error_then_retry_creates_single_job(
    sql_session_factory, lab3_submission, lab3_job_factory
):
    store = Lab4SqlStore(sql_session_factory)
    await store.add_submission(lab3_submission)
    job = lab3_job_factory("job-commit-retry")

    store.fail_next_commit = True
    with pytest.raises(DependencyUnavailableError):
        await store.create_job(job)
    assert await store.get_job(job.job_id) is None

    created, is_new = await store.create_job(job)
    assert is_new is True
    assert created.job_id == job.job_id
    assert len(await store.list_jobs()) == 1


async def test_repeated_success_write_is_idempotent(
    sql_session_factory, lab3_submission, lab3_job_factory
):
    store = Lab4SqlStore(sql_session_factory)
    await store.add_submission(lab3_submission)
    job = lab3_job_factory("job-idempotent-write")
    await store.create_job(job)
    now = datetime.now(timezone.utc)
    await store.mark_running(job.job_id, now)

    await store.complete_success(job.job_id, {"score": 1.0}, "1.0.0", now)
    await store.complete_success(job.job_id, {"score": 1.0}, "1.0.0", now)

    reports = await store.list_reports(lab3_submission.submission_id)
    assert len(reports) == 1
    assert (await store.get_job(job.job_id)).status == JobStatus.SUCCEEDED


async def test_attempts_and_decisions_survive_new_store_instance(
    sql_session_factory, lab3_submission, lab3_job_factory
):
    now = datetime.now(timezone.utc)
    store = Lab4SqlStore(sql_session_factory)
    await store.add_submission(lab3_submission)
    job = lab3_job_factory("job-persisted")
    await store.create_job(job)
    attempt = await store.start_attempt(
        job.job_id, 1, "controlled", "1.0.0", now
    )
    await store.finish_attempt(attempt.attempt_id, "succeeded", now, 5)

    restarted = Lab4SqlStore(sql_session_factory)
    attempts = await restarted.list_attempts(job.job_id)
    assert [item.attempt_id for item in attempts] == [attempt.attempt_id]
    assert attempts[0].duration_ms == 5
    assert await restarted.ping() is True
