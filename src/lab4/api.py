"""HTTP-адаптер ЛР 4: задания, диагностика, readiness и решения преподавателя."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from lab1.errors import SubmissionConflictError
from lab1.models import SubmissionInput
from lab1.parser import parse_submission_line
from lab3.auth import AuthAdapter
from lab3.errors import (
    AccessDeniedError,
    DependencyUnavailableError,
    IdempotencyConflictError,
    JobError,
    JobNotFoundError,
    QueueFullError,
    UnknownAnalyzerError,
)
from lab3.models import AnalysisRequest, Principal
from lab3.service import _jsonable
from sqlalchemy.exc import SQLAlchemyError

from lab4.errors import DecisionValidationError, TeacherRequiredError
from lab4.logging import (
    CORRELATION_HEADER,
    StructuredLogger,
    correlation_scope,
)
from lab4.models import TeacherDecisionInput
from lab4.service import Lab4Service


def _bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return authorization.strip()


def _error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def create_app(
    service: Lab4Service,
    auth: AuthAdapter,
    *,
    recover_on_startup: bool = True,
    recovery_mode: str = "requeue",
    logger: StructuredLogger | None = None,
) -> FastAPI:
    log = logger or service.log

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.recovery = None
        if recover_on_startup:
            try:
                app.state.recovery = await service.startup_recover(recovery_mode)
            except Exception as exc:  # noqa: BLE001 - живой процесс может быть не готов
                log.error(
                    "recovery_failed",
                    status="not_ready",
                    error_code=getattr(exc, "code", type(exc).__name__),
                )
        yield

    app = FastAPI(title="Lab4 Backend", version="1.0.0", lifespan=lifespan)
    app.state.service = service
    app.state.auth = auth

    @app.middleware("http")
    async def correlation_middleware(request, call_next):  # noqa: ANN001
        with correlation_scope(request.headers.get(CORRELATION_HEADER)) as correlation_id:
            started = time.perf_counter()
            response = await call_next(request)
            response.headers[CORRELATION_HEADER] = correlation_id
            log.info(
                "http_request",
                method=request.method,
                path=request.url.path,
                http_status=response.status_code,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            return response

    def require_principal(authorization: str | None = Header(default=None)) -> Principal:
        principal = auth.authenticate(_bearer_token(authorization))
        if principal is None:
            raise HTTPException(status_code=401, detail="unauthorized")
        return principal

    def require_teacher(principal: Principal = Depends(require_principal)) -> Principal:
        if principal.role != "teacher":
            raise TeacherRequiredError("действие доступно только преподавателю")
        return principal

    @app.exception_handler(JobNotFoundError)
    @app.exception_handler(AccessDeniedError)
    async def not_found(request, exc: JobError):  # noqa: ANN001
        # Недоступный объект не раскрывается: тот же ответ, что и для отсутствующего.
        return _error_response(404, exc.code, "not found")

    @app.exception_handler(TeacherRequiredError)
    async def teacher_required(request, exc: TeacherRequiredError):  # noqa: ANN001
        return _error_response(403, exc.code, exc.message)

    @app.exception_handler(DecisionValidationError)
    async def decision_invalid(request, exc: DecisionValidationError):  # noqa: ANN001
        return _error_response(422, exc.code, exc.message)

    @app.exception_handler(IdempotencyConflictError)
    @app.exception_handler(SubmissionConflictError)
    async def conflict(request, exc):  # noqa: ANN001
        code = getattr(exc, "code", "conflict")
        message = getattr(exc, "message", str(exc))
        return _error_response(409, code, message)

    @app.exception_handler(QueueFullError)
    async def queue_full(request, exc: QueueFullError):  # noqa: ANN001
        return _error_response(503, exc.code, exc.message)

    @app.exception_handler(UnknownAnalyzerError)
    async def bad_analyzer(request, exc: UnknownAnalyzerError):  # noqa: ANN001
        return _error_response(422, exc.code, exc.message)

    @app.exception_handler(DependencyUnavailableError)
    @app.exception_handler(SQLAlchemyError)
    async def dependency_unavailable(request, exc):  # noqa: ANN001
        log.error(
            "dependency_unavailable",
            status="not_ready",
            error_code=getattr(exc, "code", type(exc).__name__),
        )
        return _error_response(
            503,
            "dependency_unavailable",
            "зависимость недоступна; запрос можно безопасно повторить",
        )

    # --- health -----------------------------------------------------------

    @app.get("/health")
    @app.get("/health/live")
    async def liveness() -> dict[str, str]:
        # Liveness не проверяет БД: живой процесс может быть не готов.
        return {"status": "alive"}

    @app.get("/health/ready")
    async def readiness() -> JSONResponse:
        ready, reason = await service.is_ready()
        status = 200 if ready else 503
        return JSONResponse(
            status_code=status,
            content={"status": "ready" if ready else "not_ready", "reason": reason},
        )

    # --- submissions/jobs -------------------------------------------------

    @app.post("/submissions")
    async def create_submission(
        data: SubmissionInput, principal: Principal = Depends(require_principal)
    ) -> JSONResponse:
        submission = parse_submission_line(data.model_dump_json())
        if not principal.can_create(submission):
            raise JobNotFoundError("сдача не найдена")
        status, stored = await service.ingest(data)
        return JSONResponse(
            status_code=201,
            content={"status": status.value, "submission": _jsonable(stored)},
        )

    @app.get("/submissions/{submission_id}")
    async def get_submission(
        submission_id: str, principal: Principal = Depends(require_principal)
    ) -> dict[str, object]:
        stored = await service.store.get_submission(submission_id)
        if stored is None or not principal.can_read(stored):
            raise JobNotFoundError("сдача не найдена")
        return {"submission": _jsonable(stored)}

    @app.post("/submissions/{submission_id}/analysis")
    async def start_analysis(
        submission_id: str,
        request: AnalysisRequest,
        principal: Principal = Depends(require_principal),
    ) -> JSONResponse:
        job, created = await service.submit(submission_id, request, principal)
        return JSONResponse(
            status_code=202, content={"job": job.as_dict(), "created": created}
        )

    @app.get("/jobs/{job_id}")
    async def get_job(
        job_id: str, principal: Principal = Depends(require_principal)
    ) -> dict[str, object]:
        job = await service.get_job(job_id, principal)
        return {"job": job.as_dict()}

    @app.get("/jobs/{job_id}/attempts")
    async def get_attempts(
        job_id: str, principal: Principal = Depends(require_principal)
    ) -> dict[str, object]:
        await service.get_job(job_id, principal)
        attempts = await service._lab4_store.list_attempts(job_id)
        return {"attempts": [attempt.as_dict() for attempt in attempts]}

    @app.get("/submissions/{submission_id}/reports")
    async def get_reports(
        submission_id: str, principal: Principal = Depends(require_principal)
    ) -> dict[str, object]:
        reports = await service.get_reports(submission_id, principal)
        return {"reports": [report.as_dict() for report in reports]}

    @app.get("/submissions/{submission_id}/feedback")
    async def get_feedback(
        submission_id: str, principal: Principal = Depends(require_principal)
    ) -> dict[str, object]:
        return {"feedback": await service.feedback(submission_id, principal)}

    @app.post("/jobs/{job_id}/cancel")
    async def cancel_job(
        job_id: str, principal: Principal = Depends(require_principal)
    ) -> JSONResponse:
        job = await service.cancel(job_id, principal)
        return JSONResponse(status_code=202, content={"job": job.as_dict()})

    # --- решения преподавателя -------------------------------------------

    @app.post("/reports/{report_id}/decisions")
    async def create_decision(
        report_id: str,
        data: TeacherDecisionInput,
        principal: Principal = Depends(require_teacher),
    ) -> JSONResponse:
        decision = await service.decide(report_id, data, principal)
        return JSONResponse(status_code=201, content={"decision": decision.as_dict()})

    @app.get("/reports/{report_id}/decisions")
    async def get_decisions(
        report_id: str, principal: Principal = Depends(require_teacher)
    ) -> dict[str, object]:
        decisions = await service.list_decisions(report_id, principal)
        return {"decisions": [decision.as_dict() for decision in decisions]}

    # --- диагностика ------------------------------------------------------

    @app.get("/diagnostics/summary")
    async def diagnostics_summary(
        principal: Principal = Depends(require_teacher),
    ) -> dict[str, object]:
        return {
            "summary": await service.summary(),
            "retry_policy": service.retry_description(),
        }

    return app
