"""Контракты in-memory и SQLAlchemy/PostgreSQL хранилищ ЛР 3."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from lab1.errors import SubmissionConflictError
from lab1.repository import IngestStatus

from lab3.errors import IdempotencyConflictError
from lab3.models import JobStatus
from lab3.persistence import InMemoryJobStore, SqlJobStore


@pytest.mark.parametrize("kind", ["memory", "sql"])
async def test_store_contract(
    kind,
    sql_session_factory,
    lab3_submission,
    lab3_job_factory,
):
    store = InMemoryJobStore() if kind == "memory" else SqlJobStore(sql_session_factory)

    assert await store.add_submission(lab3_submission) == IngestStatus.ACCEPTED
    assert await store.add_submission(lab3_submission) == IngestStatus.DUPLICATE
    with pytest.raises(SubmissionConflictError):
        await store.add_submission(replace(lab3_submission, content_hash="other-hash"))

    job = lab3_job_factory("job-1")
    created_job, created = await store.create_job(job)
    assert created is True
    assert created_job.job_id == "job-1"

    replay, created = await store.create_job(job)
    assert created is False
    assert replay.job_id == job.job_id

    with pytest.raises(IdempotencyConflictError):
        await store.create_job(replace(job, job_id="job-other", payload_fingerprint="other-fp"))

    assert await store.next_attempt_no(
        job.submission_id, job.analyzer_id, job.config_hash
    ) == 2

    from datetime import datetime, timezone

    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    await store.mark_running(job.job_id, now)
    assert (await store.get_job(job.job_id)).status == JobStatus.RUNNING
    await store.complete_success(
        job.job_id, {"score": 1.0}, "1.0.0", now
    )
    final = await store.get_job(job.job_id)
    assert final.status == JobStatus.SUCCEEDED
    assert final.finished_at == now
    reports = await store.list_reports(job.submission_id)
    assert len(reports) == 1
    assert reports[0].payload == {"score": 1.0}

    stored_submission = await store.get_submission(lab3_submission.submission_id)
    assert stored_submission.code == lab3_submission.code
    assert stored_submission.content_hash == lab3_submission.content_hash


async def test_sql_unique_constraint_wins_concurrent_same_key(
    sql_session_factory, lab3_submission, lab3_job_factory
):
    store = SqlJobStore(sql_session_factory)
    await store.add_submission(lab3_submission)
    jobs = [
        replace(lab3_job_factory(f"job-{index}"), idempotency_key="shared-key")
        for index in range(20)
    ]
    results = await asyncio.gather(
        *(store.create_job(job) for job in jobs), return_exceptions=True
    )
    assert all(not isinstance(result, BaseException) for result in results)
    assert sum(1 for _, created in results if created) == 1
    assert len({job.job_id for job, _ in results}) == 1


async def test_sql_rollback_leaves_no_succeeded_without_report(
    sql_session_factory, lab3_submission, lab3_job_factory
):
    store = SqlJobStore(sql_session_factory)
    await store.add_submission(lab3_submission)
    job = lab3_job_factory("job-rollback")
    await store.create_job(job)
    from datetime import datetime, timezone

    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    await store.mark_running(job.job_id, now)

    store.fail_next_report_write = True
    with pytest.raises(RuntimeError, match="injected"):
        await store.complete_success(job.job_id, {"score": 1.0}, "1.0.0", now)

    assert (await store.get_job(job.job_id)).status == JobStatus.RUNNING
    assert await store.list_reports(job.submission_id) == ()

    await store.complete_success(job.job_id, {"score": 1.0}, "1.0.0", now)
    assert (await store.get_job(job.job_id)).status == JobStatus.SUCCEEDED
    assert len(await store.list_reports(job.submission_id)) == 1


async def test_restart_sees_history_and_marks_unfinished_attempt(
    sql_session_factory, lab3_submission, lab3_job_factory
):
    store = SqlJobStore(sql_session_factory)
    await store.add_submission(lab3_submission)
    await store.create_job(lab3_job_factory("job-pending"))

    restarted = SqlJobStore(sql_session_factory)
    assert await restarted.recover_incomplete() == 1
    job = await restarted.get_job("job-pending")
    assert job.status == JobStatus.FAILED
    assert job.error_code == "interrupted_by_restart"
    assert len(await restarted.list_jobs()) == 1
    assert (await restarted.get_submission(lab3_submission.submission_id)).code == (
        lab3_submission.code
    )
