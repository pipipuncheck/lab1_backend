"""ЛР 4: структурированные журналы и отсутствие секретов."""

from __future__ import annotations

import json
import logging

from lab1.models import Submission
from lab3.errors import TransientAnalyzerError
from lab3.models import AnalysisRequest, Principal

from lab4.logging import StructuredLogger, correlation_scope


class LeakyAnalyzer:
    analyzer_id = "leaky"
    analyzer_version = "9.9.9"

    def __init__(self) -> None:
        self.calls = 0

    def analyze(self, submission: Submission, context):
        self.calls += 1
        if self.calls == 1:
            raise TransientAnalyzerError(
                "timeout while sending SECRET_CODE_123 with Authorization: Bearer tok-student-1"
            )
        from lab1.models import AnalysisReport

        return AnalysisReport(
            analyzer_id=self.analyzer_id,
            analyzer_version=self.analyzer_version,
            rubric_feedback=("ok",),
        )


async def test_logs_contain_required_fields_and_no_secrets(
    lab4_service_factory, lab3_submission, caplog
):
    caplog.set_level(logging.INFO, logger="lab4.events")
    analyzer = LeakyAnalyzer()
    service, store = lab4_service_factory(analyzers={"leaky": analyzer})
    await store.add_submission(lab3_submission)

    with correlation_scope("cor-fixed-for-test"):
        job, _ = await service.submit(
            lab3_submission.submission_id,
            AnalysisRequest(
                idempotency_key="key-logs", analyzer_id="leaky", config_hash="cfg"
            ),
            Principal(
                role="teacher", subject_id="teacher-1", assignment_id="assignment-demo"
            ),
        )
        await service.executor.wait(job.job_id)

    payloads = []
    for record in caplog.records:
        if record.name != "lab4.events":
            continue
        payloads.append(json.loads(record.message))

    assert payloads, "структурированные события не записаны"
    started = [item for item in payloads if item["event"] == "attempt_started"]
    assert len(started) == 2
    assert all(item["analyzer_version"] == "9.9.9" for item in started)
    finished = [item for item in payloads if item["event"] == "attempt_finished"]
    assert len(finished) == 2
    for item in finished:
        assert item["correlation_id"] == "cor-fixed-for-test"
        assert item["job_id"] == job.job_id
        assert item["attempt_no"] in (1, 2)
        assert item["status"] in ("failed", "succeeded")
        assert "duration_ms" in item
        assert "analyzer_version" not in item or item["analyzer_version"] == "9.9.9"

    job_finished = [item for item in payloads if item["event"] == "job_finished"]
    assert len(job_finished) == 1
    assert job_finished[0]["status"] == "succeeded"
    assert job_finished[0]["duration_ms"] >= 0
    assert job_finished[0]["correlation_id"] == "cor-fixed-for-test"

    raw = "\n".join(record.message for record in caplog.records if record.name == "lab4.events")
    assert "SECRET_CODE_123" not in raw
    assert "tok-student-1" not in raw
    assert "Authorization" not in raw
    assert lab3_submission.code not in raw

    # Диагностика в БД тоже не хранит токен.
    attempts = await store.list_attempts(job.job_id)
    stored_error = attempts[0].error_message or ""
    assert "tok-student-1" not in stored_error
    assert "Authorization" not in stored_error

    await service.executor.stop()


def test_logger_whitelist_drops_arbitrary_fields(caplog):
    caplog.set_level(logging.INFO, logger="lab4.events")
    logger = StructuredLogger("lab4.events")
    payload = logger.info(
        "custom_event",
        job_id="job-1",
        code="SECRET_CODE_123",
        token="tok-student-1",
        headers={"Authorization": "Bearer tok-student-1"},
    )
    assert payload["job_id"] == "job-1"
    assert "code" not in payload
    assert "token" not in payload
    assert "headers" not in payload
    assert "SECRET_CODE_123" not in caplog.text
