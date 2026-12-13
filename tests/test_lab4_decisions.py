"""ЛР 4: TeacherDecision отдельно от AnalysisReport, история и доступ."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from lab3.errors import JobNotFoundError
from lab3.models import AnalysisRequest, Principal

from lab4.errors import DecisionValidationError, TeacherRequiredError
from lab4.models import DecisionOutcome, TeacherDecisionInput


def _teacher(assignment="assignment-demo") -> Principal:
    return Principal(role="teacher", subject_id="teacher-1", assignment_id=assignment)


def _student() -> Principal:
    return Principal(role="student", subject_id="student-1")


async def _prepared(service, store, submission):
    await store.add_submission(submission)
    job, _ = await service.submit(
        submission.submission_id,
        AnalysisRequest(idempotency_key="key-decisions", analyzer_id="length", config_hash="cfg"),
        _teacher(),
    )
    await service.executor.wait(job.job_id)
    reports = await store.list_reports(submission.submission_id)
    assert len(reports) == 1
    return job, reports[0]


async def test_analyzer_does_not_create_teacher_decision(
    lab4_service_factory, lab3_submission
):
    service, store = lab4_service_factory()
    _job, report = await _prepared(service, store, lab3_submission)

    assert await store.list_decisions(report.report_id) == ()
    await service.executor.stop()


async def test_teacher_decisions_are_append_only_history(
    lab4_service_factory, lab3_submission
):
    service, store = lab4_service_factory()
    _job, report = await _prepared(service, store, lab3_submission)

    first = await service.decide(
        report.report_id,
        TeacherDecisionInput(
            outcome=DecisionOutcome.NEEDS_CLARIFICATION,
            rationale="Не хватает декларации об использовании ИИ.",
        ),
        _teacher(),
    )
    second = await service.decide(
        report.report_id,
        TeacherDecisionInput(
            outcome=DecisionOutcome.POLICY_VIOLATION,
            rationale="Обнаружено совпадение с работой другого студента.",
        ),
        _teacher(),
    )

    history = await store.list_decisions(report.report_id)
    assert [decision.decision_id for decision in history] == [
        first.decision_id,
        second.decision_id,
    ]
    assert [decision.outcome for decision in history] == [
        "needs_clarification",
        "policy_violation",
    ]
    assert history[0].rationale.startswith("Не хватает")
    await service.executor.stop()


async def test_policy_violation_requires_nonempty_rationale(
    lab4_service_factory, lab3_submission
):
    with pytest.raises(ValidationError):
        TeacherDecisionInput(
            outcome=DecisionOutcome.POLICY_VIOLATION, rationale="   "
        )

    service, store = lab4_service_factory()
    _job, report = await _prepared(service, store, lab3_submission)
    # Обход pydantic-валидатора показывает, что сервис проверяет правило сам.
    raw = TeacherDecisionInput.model_construct(
        outcome=DecisionOutcome.POLICY_VIOLATION, rationale="  "
    )
    with pytest.raises(DecisionValidationError):
        await service.decide(report.report_id, raw, _teacher())
    assert await store.list_decisions(report.report_id) == ()
    await service.executor.stop()


async def test_student_and_foreign_teacher_cannot_decide(
    lab4_service_factory, lab3_submission
):
    service, store = lab4_service_factory()
    _job, report = await _prepared(service, store, lab3_submission)
    decision = TeacherDecisionInput(
        outcome=DecisionOutcome.NO_ISSUE, rationale="Замечаний нет."
    )

    with pytest.raises(TeacherRequiredError):
        await service.decide(report.report_id, decision, _student())
    with pytest.raises(JobNotFoundError):
        await service.decide(report.report_id, decision, _teacher("other-assignment"))
    with pytest.raises(TeacherRequiredError):
        await service.list_decisions(report.report_id, _student())
    with pytest.raises(JobNotFoundError):
        await service.list_decisions(report.report_id, _teacher("other-assignment"))
    assert await store.list_decisions(report.report_id) == ()
    await service.executor.stop()


async def test_student_feedback_contains_report_and_latest_decision(
    lab4_service_factory, lab3_submission
):
    service, store = lab4_service_factory()
    _job, report = await _prepared(service, store, lab3_submission)
    decision = await service.decide(
        report.report_id,
        TeacherDecisionInput(
            outcome=DecisionOutcome.NO_ISSUE, rationale="Работа зачтена."
        ),
        _teacher(),
    )

    feedback = await service.feedback(lab3_submission.submission_id, _student())
    assert len(feedback) == 1
    assert feedback[0]["report"]["report_id"] == report.report_id
    assert feedback[0]["decision"]["decision_id"] == decision.decision_id
    assert feedback[0]["decision"]["outcome"] == "no_issue"
    await service.executor.stop()


@pytest.mark.parametrize("kind", ["memory", "sql"])
async def test_store_persists_attempts_and_decisions(
    kind, lab4_service_factory, sql_session_factory, lab3_submission
):
    from lab4.persistence import Lab4InMemoryStore, Lab4SqlStore

    store = Lab4InMemoryStore() if kind == "memory" else Lab4SqlStore(sql_session_factory)
    service, _ = lab4_service_factory(store=store)
    assert await store.ping() is True
    _job, report = await _prepared(service, store, lab3_submission)

    attempts = await store.list_attempts(report.job_id)
    assert len(attempts) == 1
    assert attempts[0].status == "succeeded"
    assert attempts[0].duration_ms is not None

    decision = await service.decide(
        report.report_id,
        TeacherDecisionInput(
            outcome=DecisionOutcome.NO_ISSUE, rationale="Без нарушений."
        ),
        _teacher(),
    )
    loaded = await store.list_decisions(report.report_id)
    assert [item.decision_id for item in loaded] == [decision.decision_id]
    assert await store.get_report_for_job(report.job_id) is not None
    await service.executor.stop()
