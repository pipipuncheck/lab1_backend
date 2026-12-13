"""ЛР 4: readiness/liveness, недоступность БД, решения через HTTP."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from lab3.models import JobStatus


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _record(submission_id="lab3-sub-1", student_id="student-1"):
    return {
        "submission_id": submission_id,
        "student_id": student_id,
        "assignment_id": "assignment-demo",
        "submitted_at": "2026-12-01T12:00:00+00:00",
        "text": "Текст сдачи",
        "code": "x = 1\nprint(x)\n",
        "ai_used": True,
        "ai_declaration": "Использовал ИИ для проверки синтаксиса.",
    }


async def _client(app):
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _analyze(http, token="tok-student-1", key="key-api"):
    await http.post("/submissions", json=_record(), headers=_headers(token))
    started = await http.post(
        "/submissions/lab3-sub-1/analysis",
        json={"idempotency_key": key, "analyzer_id": "length", "config_hash": "cfg"},
        headers=_headers(token),
    )
    assert started.status_code == 202, started.text
    return started.json()["job"]["job_id"]


async def test_liveness_and_readiness_are_separate(lab4_service_factory, lab4_app_factory):
    service, store = lab4_service_factory()
    app = lab4_app_factory(service)
    async with await _client(app) as http:
        live = await http.get("/health/live")
        ready = await http.get("/health/ready")
        assert live.status_code == 200
        assert live.json()["status"] == "alive"
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"

        store.available = False
        live = await http.get("/health/live")
        ready = await http.get("/health/ready")
        assert live.status_code == 200
        assert ready.status_code == 503
        assert ready.json() == {
            "status": "not_ready",
            "reason": "database_unavailable",
        }

        store.available = True
        assert (await http.get("/health/ready")).status_code == 200
    await service.executor.stop()


async def test_database_unavailable_then_request_retry_succeeds(
    lab4_service_factory, lab4_app_factory
):
    service, store = lab4_service_factory()
    app = lab4_app_factory(service)
    store.available = False
    async with await _client(app) as http:
        first = await http.post("/submissions", json=_record(), headers=_headers("tok-student-1"))
        assert first.status_code == 503
        assert first.json()["code"] == "dependency_unavailable"

        store.available = True
        retry = await http.post("/submissions", json=_record(), headers=_headers("tok-student-1"))
        assert retry.status_code == 201
        assert retry.json()["status"] == "accepted"

        duplicate = await http.post(
            "/submissions", json=_record(), headers=_headers("tok-student-1")
        )
        assert duplicate.status_code == 201
        assert duplicate.json()["status"] == "duplicate"
    assert (await store.get_submission("lab3-sub-1")) is not None
    await service.executor.stop()


async def test_commit_error_is_503_and_retry_is_idempotent(
    lab4_service_factory, lab4_app_factory
):
    service, store = lab4_service_factory()
    app = lab4_app_factory(service)
    store.fail_next_commit = True
    async with await _client(app) as http:
        failed = await http.post("/submissions", json=_record(), headers=_headers("tok-student-1"))
        assert failed.status_code == 503
        assert failed.json()["code"] == "dependency_unavailable"
        assert await store.get_submission("lab3-sub-1") is None

        retried = await http.post(
            "/submissions", json=_record(), headers=_headers("tok-student-1")
        )
        assert retried.status_code == 201
        assert retried.json()["status"] == "accepted"
        assert await store.get_submission("lab3-sub-1") is not None
    await service.executor.stop()


async def test_teacher_decision_route_and_access_boundaries(
    lab4_service_factory, lab4_app_factory
):
    service, store = lab4_service_factory()
    app = lab4_app_factory(service)
    async with await _client(app) as http:
        job_id = await _analyze(http)
        await service.executor.wait(job_id)

        reports = await http.get(
            "/submissions/lab3-sub-1/reports", headers=_headers("tok-student-1")
        )
        report_id = reports.json()["reports"][0]["report_id"]

        # Анализатор решение не создаёт.
        empty = await http.get(
            f"/reports/{report_id}/decisions", headers=_headers("tok-teacher-1")
        )
        assert empty.status_code == 200
        assert empty.json()["decisions"] == []

        student = await http.post(
            f"/reports/{report_id}/decisions",
            json={"outcome": "no_issue", "rationale": "ok"},
            headers=_headers("tok-student-1"),
        )
        assert student.status_code == 403
        assert student.json()["code"] == "teacher_required"

        foreign = await http.post(
            f"/reports/{report_id}/decisions",
            json={"outcome": "no_issue", "rationale": "ok"},
            headers=_headers("tok-teacher-2"),
        )
        assert foreign.status_code == 404

        invalid = await http.post(
            f"/reports/{report_id}/decisions",
            json={"outcome": "policy_violation", "rationale": "   "},
            headers=_headers("tok-teacher-1"),
        )
        assert invalid.status_code == 422

        created = await http.post(
            f"/reports/{report_id}/decisions",
            json={
                "outcome": "policy_violation",
                "rationale": "Совпадение с чужой работой подтверждено.",
            },
            headers=_headers("tok-teacher-1"),
        )
        assert created.status_code == 201
        assert created.json()["decision"]["teacher_id"] == "teacher-1"

        history = await http.get(
            f"/reports/{report_id}/decisions", headers=_headers("tok-teacher-1")
        )
        assert len(history.json()["decisions"]) == 1

        feedback = await http.get(
            "/submissions/lab3-sub-1/feedback", headers=_headers("tok-student-1")
        )
        assert feedback.status_code == 200
        payload = feedback.json()["feedback"][0]
        assert payload["decision"]["outcome"] == "policy_violation"
        assert "Совпадение" in payload["decision"]["rationale"]

        foreign_feedback = await http.get(
            "/submissions/lab3-sub-1/feedback", headers=_headers("tok-student-2")
        )
        assert foreign_feedback.status_code == 404
    await service.executor.stop()


async def test_summary_and_attempts_require_access(
    lab4_service_factory, lab4_app_factory
):
    service, store = lab4_service_factory()
    app = lab4_app_factory(service)
    async with await _client(app) as http:
        job_id = await _analyze(http)
        await service.executor.wait(job_id)

        attempts = await http.get(
            f"/jobs/{job_id}/attempts", headers=_headers("tok-student-1")
        )
        assert attempts.status_code == 200
        assert attempts.json()["attempts"][0]["status"] == "succeeded"

        assert (
            await http.get("/diagnostics/summary", headers=_headers("tok-student-1"))
        ).status_code == 403
        summary = await http.get(
            "/diagnostics/summary", headers=_headers("tok-teacher-1")
        )
        assert summary.status_code == 200
        body = summary.json()
        assert body["summary"]["jobs_total"] == 1
        assert body["summary"]["jobs_by_status"]["succeeded"] == 1
        assert body["summary"]["retries"] == 0
        assert body["retry_policy"]["max_attempts"] == 3
    await service.executor.stop()


async def test_startup_recovery_runs_in_lifespan(
    lab4_service_factory, lab4_app_factory, lab3_submission, lab3_job_factory
):
    service, store = lab4_service_factory()
    await store.add_submission(lab3_submission)
    await store.create_job(lab3_job_factory("job-lifespan"))
    app = lab4_app_factory(service, recover_on_startup=True)

    async with app.router.lifespan_context(app):
        assert app.state.recovery is not None
        assert app.state.recovery.requeued == 1
        await service.executor.wait("job-lifespan")
        assert (await store.get_job("job-lifespan")).status == JobStatus.SUCCEEDED
    await service.executor.stop()


async def test_correlation_id_is_returned_and_optional(
    lab4_service_factory, lab4_app_factory
):
    service, _store = lab4_service_factory()
    app = lab4_app_factory(service)
    async with await _client(app) as http:
        response = await http.get("/health/live")
        assert response.headers["X-Correlation-ID"].startswith("cor-")
        supplied = await http.get(
            "/health/live", headers={"X-Correlation-ID": "cor-test-fixed"}
        )
        assert supplied.headers["X-Correlation-ID"] == "cor-test-fixed"
    await service.executor.stop()
