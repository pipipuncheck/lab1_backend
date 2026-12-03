"""Интеграционные тесты HTTP-адаптера ЛР 3."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport


@pytest.fixture
async def client(lab3_app_factory):
    app = lab3_app_factory()
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http, app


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
        "ai_used": False,
        "ai_declaration": None,
    }


async def _ingest(http, token="tok-student-1", **kwargs):
    return await http.post("/submissions", json=_record(**kwargs), headers=_headers(token))


async def test_ingest_idempotent_and_access_boundaries(client):
    http, _ = client
    first = await _ingest(http)
    assert first.status_code == 201
    assert first.json()["status"] == "accepted"

    duplicate = await _ingest(http)
    assert duplicate.status_code == 201
    assert duplicate.json()["status"] == "duplicate"

    other_student = await _ingest(http, token="tok-student-2")
    assert other_student.status_code == 404

    own = await http.get("/submissions/lab3-sub-1", headers=_headers("tok-student-1"))
    assert own.status_code == 200
    assert (
        await http.get("/submissions/lab3-sub-1", headers=_headers("tok-student-2"))
    ).status_code == 404
    foreign_teacher = await http.get(
        "/submissions/lab3-sub-1", headers=_headers("tok-teacher-2")
    )
    assert foreign_teacher.status_code == 404
    own_teacher = await http.get(
        "/submissions/lab3-sub-1", headers=_headers("tok-teacher-1")
    )
    assert own_teacher.status_code == 200

    no_token = await http.get("/submissions/lab3-sub-1")
    assert no_token.status_code == 401


async def test_analysis_lifecycle_reports_and_idempotency(client):
    http, app = client
    await _ingest(http)
    payload = {"idempotency_key": "key-1", "analyzer_id": "length", "config_hash": "cfg-1"}
    started = await http.post(
        "/submissions/lab3-sub-1/analysis", json=payload, headers=_headers("tok-student-1")
    )
    assert started.status_code == 202
    assert started.json()["created"] is True
    job_id = started.json()["job"]["job_id"]
    await app.state.service.executor.wait(job_id)

    job = await http.get(f"/jobs/{job_id}", headers=_headers("tok-student-1"))
    assert job.status_code == 200
    assert job.json()["job"]["status"] == "succeeded"
    assert job.json()["job"]["attempt_no"] == 1

    reports = await http.get(
        "/submissions/lab3-sub-1/reports", headers=_headers("tok-student-1")
    )
    assert reports.status_code == 200
    assert len(reports.json()["reports"]) == 1

    replay = await http.post(
        "/submissions/lab3-sub-1/analysis", json=payload, headers=_headers("tok-student-1")
    )
    assert replay.status_code == 202
    assert replay.json()["created"] is False
    assert replay.json()["job"]["job_id"] == job_id

    conflict = await http.post(
        "/submissions/lab3-sub-1/analysis",
        json={**payload, "config_hash": "cfg-other"},
        headers=_headers("tok-student-1"),
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "idempotency_conflict"


async def test_foreign_reads_are_not_disclosed(client):
    http, app = client
    await _ingest(http)
    started = await http.post(
        "/submissions/lab3-sub-1/analysis",
        json={"idempotency_key": "key-2", "analyzer_id": "length", "config_hash": "cfg-1"},
        headers=_headers("tok-student-1"),
    )
    job_id = started.json()["job"]["job_id"]

    assert (
        await http.get(f"/jobs/{job_id}", headers=_headers("tok-student-2"))
    ).status_code == 404
    assert (
        await http.get(f"/jobs/{job_id}", headers=_headers("tok-teacher-2"))
    ).status_code == 404
    assert (
        await http.get(
            "/submissions/lab3-sub-1/reports", headers=_headers("tok-student-2")
        )
    ).status_code == 404
    assert (
        await http.get(
            "/submissions/lab3-sub-1/reports", headers=_headers("tok-teacher-1")
        )
    ).status_code == 200


async def test_cancel_route_marks_job_cancelled(lab3_app_factory, controlled):
    app = lab3_app_factory(concurrency_limit=1, queue_limit=1)
    controlled.configure("lab3-sub-1", wait_for_release=True)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        await _ingest(http)
        started = await http.post(
            "/submissions/lab3-sub-1/analysis",
            json={
                "idempotency_key": "key-cancel",
                "analyzer_id": "controlled",
                "config_hash": "cfg-1",
            },
            headers=_headers("tok-student-1"),
        )
        assert started.status_code == 202
        job_id = started.json()["job"]["job_id"]
        cancelled = await http.post(
            f"/jobs/{job_id}/cancel", headers=_headers("tok-student-1")
        )
        assert cancelled.status_code == 202
        assert cancelled.json()["job"]["status"] == "cancelled"
        await app.state.service.executor.wait(job_id)
        controlled.release.set()
        await app.state.service.executor.stop()


async def test_queue_overflow_returns_explicit_503(lab3_app_factory, controlled):
    app = lab3_app_factory(concurrency_limit=1, queue_limit=0)
    controlled.configure("lab3-sub-1", wait_for_release=True)
    controlled.configure("lab3-sub-2", wait_for_release=True)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        await _ingest(http)
        await _ingest(
            http,
            token="tok-student-2",
            submission_id="lab3-sub-2",
            student_id="student-2",
        )
        body = {
            "idempotency_key": "key-q1",
            "analyzer_id": "controlled",
            "config_hash": "cfg-1",
        }
        first = await http.post(
            "/submissions/lab3-sub-1/analysis", json=body, headers=_headers("tok-student-1")
        )
        assert first.status_code == 202
        second = await http.post(
            "/submissions/lab3-sub-2/analysis",
            json={**body, "idempotency_key": "key-q2"},
            headers=_headers("tok-student-2"),
        )
        assert second.status_code == 503
        assert second.json()["code"] == "queue_full"
        controlled.release.set()
        await app.state.service.executor.stop()
