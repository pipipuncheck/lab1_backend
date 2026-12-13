"""ЛР 4: crash в двух точках, восстановление и идемпотентная запись."""

from __future__ import annotations

from datetime import datetime, timezone

from lab3.models import AnalysisRequest, JobStatus, Principal


def _principal() -> Principal:
    return Principal(role="teacher", subject_id="teacher-1", assignment_id="assignment-demo")


async def _submit(service, submission_id="lab3-sub-1", key="idem-recovery"):
    job, created = await service.submit(
        submission_id,
        AnalysisRequest(
            idempotency_key=key, analyzer_id="controlled", config_hash="cfg"
        ),
        _principal(),
    )
    return job, created


async def test_pending_job_is_requeued_and_history_is_preserved(
    lab4_service_factory, lab3_submission, lab3_job_factory
):
    service, store = lab4_service_factory()
    await store.add_submission(lab3_submission)
    job = lab3_job_factory("job-pending")
    await store.create_job(job)

    report = await service.startup_recover()
    assert report.scanned == 1
    assert report.requeued == 1
    assert report.already_saved == 0

    outcome = await service.executor.wait(job.job_id)
    assert outcome.status == JobStatus.SUCCEEDED
    final = await store.get_job(job.job_id)
    assert final.status == JobStatus.SUCCEEDED
    assert len(await store.list_reports(lab3_submission.submission_id)) == 1

    attempts = await store.list_attempts(job.job_id)
    assert [attempt.status for attempt in attempts] == ["interrupted", "succeeded"]
    assert [attempt.attempt_no for attempt in attempts] == [1, 2]
    assert attempts[0].error_code == "interrupted_by_restart"
    await service.executor.stop()


async def test_crash_after_compute_before_save_is_recovered(
    lab4_service_factory, lab3_submission
):
    service, store = lab4_service_factory()
    await store.add_submission(lab3_submission)
    store.fail_next_report_write = True

    job, _ = await _submit(service, key="idem-crash-before-save")
    await service.executor.wait(job.job_id)

    after_crash = await store.get_job(job.job_id)
    assert after_crash.status == JobStatus.RUNNING
    assert await store.list_reports(lab3_submission.submission_id) == ()

    report = await service.startup_recover()
    assert report.requeued == 1
    await service.executor.wait(job.job_id)

    final = await store.get_job(job.job_id)
    assert final.status == JobStatus.SUCCEEDED
    assert len(await store.list_reports(lab3_submission.submission_id)) == 1
    attempts = await store.list_attempts(job.job_id)
    assert [attempt.status for attempt in attempts] == [
        "succeeded",
        "interrupted",
        "succeeded",
    ]
    assert attempts[1].diagnostics == {
        "phase": "before_save",
        "previous_status": "running",
    }
    await service.executor.stop()


async def test_crash_after_save_does_not_duplicate_canonical_report(
    lab4_service_factory, lab3_submission
):
    service, store = lab4_service_factory()
    await store.add_submission(lab3_submission)

    job, _ = await _submit(service, key="idem-crash-after-save")
    await service.executor.wait(job.job_id)
    assert (await store.get_job(job.job_id)).status == JobStatus.SUCCEEDED
    first_reports = await store.list_reports(lab3_submission.submission_id)
    assert len(first_reports) == 1
    report = first_reports[0]

    # Повторная запись того же результата после «потерянного» подтверждения.
    now = datetime.now(timezone.utc)
    await store.complete_success(
        job.job_id, report.payload, report.analyzer_version, now
    )
    assert len(await store.list_reports(lab3_submission.submission_id)) == 1

    # Новый экземпляр сервиса на той же БД не видит незавершённых заданий.
    service2, _ = lab4_service_factory(store=store)
    recovery = await service2.startup_recover()
    assert recovery.scanned == 0

    replay, created = await service2.submit(
        "lab3-sub-1",
        AnalysisRequest(
            idempotency_key="idem-crash-after-save",
            analyzer_id="controlled",
            config_hash="cfg",
        ),
        _principal(),
    )
    assert created is False
    assert replay.job_id == job.job_id
    assert len(await store.list_reports(lab3_submission.submission_id)) == 1
    await service.executor.stop()
    await service2.executor.stop()


async def test_fail_recovery_mode_keeps_lab3_policy(
    lab4_service_factory, lab3_submission, lab3_job_factory
):
    service, store = lab4_service_factory()
    await store.add_submission(lab3_submission)
    await store.create_job(lab3_job_factory("job-fail-mode"))

    report = await service.startup_recover("fail")
    assert report.failed_mode == 1
    assert report.requeued == 0
    job = await store.get_job("job-fail-mode")
    assert job.status == JobStatus.FAILED
    assert job.error_code == "interrupted_by_restart"
    await service.executor.stop()


async def test_requeued_job_gets_new_attempt_numbers_without_overwrite(
    lab4_service_factory, lab3_submission, lab3_job_factory
):
    service, store = lab4_service_factory()
    await store.add_submission(lab3_submission)
    await store.create_job(lab3_job_factory("job-twice"))

    await service.startup_recover()
    await service.executor.wait("job-twice")

    # Повторный startup-проход видит уже succeeded job и не трогает историю.
    second = await service.startup_recover()
    assert second.scanned == 0
    attempts = await store.list_attempts("job-twice")
    assert [attempt.attempt_no for attempt in attempts] == [1, 2]
    assert len(await store.list_reports(lab3_submission.submission_id)) == 1
    await service.executor.stop()
