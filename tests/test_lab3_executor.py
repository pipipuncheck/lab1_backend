"""Контракты исполнителя: лимиты, очередь, отмена, тайм-аут, ошибки."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from lab3.errors import QueueFullError
from lab3.executor import ExecutionOutcome, JobExecutor
from lab3.models import JobStatus


@pytest.fixture
def outcomes():
    return {}


@pytest.fixture
def make_executor(controlled, outcomes):
    def factory(**kwargs):
        kwargs.setdefault("concurrency_limit", 3)
        kwargs.setdefault("queue_limit", 2)
        kwargs.setdefault("timeout_seconds", 1.0)
        executor = JobExecutor({"controlled": controlled}, **kwargs)

        async def on_complete(job, outcome: ExecutionOutcome):
            outcomes[job.job_id] = outcome

        executor.set_callbacks(None, on_complete)
        return executor

    return factory


def _submission(base, submission_id):
    return replace(base, submission_id=submission_id, content_hash=f"hash-{submission_id}")


async def test_twenty_jobs_limit_three_and_bounded_queue(
    controlled, make_executor, lab3_submission, lab3_context, lab3_job_factory, outcomes
):
    executor = make_executor(concurrency_limit=3, queue_limit=2)
    started_three = asyncio.Event()
    max_running = 0

    async def on_start(job):
        nonlocal max_running
        max_running = max(max_running, executor.running_count)
        if executor.running_count >= 3:
            started_three.set()

    # Сохраняем callback из fixture и добавляем наблюдение за лимитом.
    original = executor._on_complete

    async def both(job, outcome):
        outcomes[job.job_id] = outcome
        await original(job, outcome)

    executor.set_callbacks(on_start, both)

    for index in range(20):
        controlled.configure(f"sub-{index}", wait_for_release=True)

    accepted = []
    rejected = 0
    try:
        for index in range(20):
            job = lab3_job_factory(f"job-{index}", f"sub-{index}")
            submission = _submission(lab3_submission, f"sub-{index}")
            try:
                executor.submit(job, submission, lab3_context)
                accepted.append(job)
            except QueueFullError:
                rejected += 1

        assert len(accepted) == 5
        assert rejected == 15
        await asyncio.wait_for(started_three.wait(), timeout=2)
        assert executor.running_count == 3
        assert executor.queued_count == 2
        controlled.release.set()
        for job in accepted:
            outcome = await executor.wait(job.job_id)
            assert outcome.status == JobStatus.SUCCEEDED
        assert max_running == 3
    finally:
        controlled.release.set()
        await executor.stop()

    assert executor.inflight_count == 0
    assert len(outcomes) == 5


async def test_cancel_before_start_never_runs_analyzer(
    controlled, make_executor, lab3_submission, lab3_context, lab3_job_factory, outcomes
):
    executor = make_executor(concurrency_limit=1, queue_limit=1)
    first_started = asyncio.Event()

    async def on_start(job):
        if job.job_id == "job-0":
            first_started.set()

    executor.set_callbacks(on_start, None)

    first = lab3_job_factory("job-0", "sub-0")
    second = lab3_job_factory("job-1", "sub-1")
    controlled.configure("sub-0", wait_for_release=True)
    controlled.configure("sub-1", wait_for_release=True)

    try:
        executor.submit(first, _submission(lab3_submission, "sub-0"), lab3_context)
        await asyncio.wait_for(first_started.wait(), timeout=2)
        executor.submit(second, _submission(lab3_submission, "sub-1"), lab3_context)
        assert executor.cancel("job-1") is True
        controlled.release.set()
        assert (await executor.wait("job-0")).status == JobStatus.SUCCEEDED
        assert (await executor.wait("job-1")).status == JobStatus.CANCELLED
        assert "sub-1" not in controlled.calls
    finally:
        controlled.release.set()
        await executor.stop()


async def test_cancel_during_execution(
    controlled, make_executor, lab3_submission, lab3_context, lab3_job_factory
):
    executor = make_executor(concurrency_limit=1, queue_limit=0)
    started = asyncio.Event()

    async def on_start(job):
        started.set()

    executor.set_callbacks(on_start, None)
    controlled.configure("sub-0", wait_for_release=True)
    job = lab3_job_factory("job-0", "sub-0")
    executor.submit(job, _submission(lab3_submission, "sub-0"), lab3_context)
    await asyncio.wait_for(started.wait(), timeout=2)
    assert executor.cancel("job-0") is True
    outcome = await executor.wait("job-0")
    assert outcome.status == JobStatus.CANCELLED
    await executor.stop()
    assert executor.inflight_count == 0
    assert executor.running_count == 0


async def test_timeout_moves_job_to_timed_out(
    controlled, make_executor, lab3_submission, lab3_context, lab3_job_factory
):
    executor = make_executor(concurrency_limit=1, queue_limit=0, timeout_seconds=0.1)
    controlled.configure("sub-0", hang_seconds=2.0, ignore_cancel=True)
    job = lab3_job_factory("job-0", "sub-0")
    executor.submit(job, _submission(lab3_submission, "sub-0"), lab3_context)
    outcome = await executor.wait("job-0")
    assert outcome.status == JobStatus.TIMED_OUT
    assert outcome.error_code == "timeout"
    await executor.stop()


async def test_adapter_error_does_not_lose_other_results(
    controlled, make_executor, lab3_submission, lab3_context, lab3_job_factory, outcomes
):
    executor = make_executor(concurrency_limit=3, queue_limit=0)
    controlled.configure("sub-0", error="boom")
    controlled.configure("sub-1", delay=0.02)
    controlled.configure("sub-2", delay=0.02)
    for index in range(3):
        job = lab3_job_factory(f"job-{index}", f"sub-{index}")
        executor.submit(job, _submission(lab3_submission, f"sub-{index}"), lab3_context)

    results = [await executor.wait(f"job-{index}") for index in range(3)]
    assert results[0].status == JobStatus.FAILED
    assert results[0].error_code == "RuntimeError"
    assert results[1].status == results[2].status == JobStatus.SUCCEEDED
    assert len(outcomes) == 3
    await executor.stop()
