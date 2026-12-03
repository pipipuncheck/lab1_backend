"""HTTP-адаптер ЛР 3: тонкий слой над сервисом заданий."""

from __future__ import annotations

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
    IdempotencyConflictError,
    JobError,
    JobNotFoundError,
    QueueFullError,
    UnknownAnalyzerError,
)
from lab3.models import AnalysisRequest, Principal
from lab3.service import AnalysisJobService, _jsonable


def _bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return authorization.strip()


def _error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def create_app(
    service: AnalysisJobService,
    auth: AuthAdapter,
    *,
    recover_on_startup: bool = False,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if recover_on_startup:
            await service.recover_incomplete()
        yield

    app = FastAPI(title="Lab3 Backend", version="1.0.0", lifespan=lifespan)
    app.state.service = service
    app.state.auth = auth

    def require_principal(authorization: str | None = Header(default=None)) -> Principal:
        principal = auth.authenticate(_bearer_token(authorization))
        if principal is None:
            raise HTTPException(status_code=401, detail="unauthorized")
        return principal

    @app.exception_handler(JobNotFoundError)
    @app.exception_handler(AccessDeniedError)
    async def not_found(request, exc: JobError):  # noqa: ANN001
        # Недоступный объект не раскрывается: тот же ответ, что и для отсутствующего.
        return _error_response(404, exc.code, "not found")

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

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/submissions")
    async def create_submission(
        data: SubmissionInput, principal: Principal = Depends(require_principal)
    ) -> JSONResponse:
        submission = parse_submission_line(data.model_dump_json())
        if not principal.can_create(submission):
            raise JobNotFoundError("сдача не найдена")
        status, stored = await service.ingest(data)
        payload = {"status": status.value, "submission": _jsonable(stored)}
        return JSONResponse(status_code=201, content=payload)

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

    @app.get("/submissions/{submission_id}/reports")
    async def get_reports(
        submission_id: str, principal: Principal = Depends(require_principal)
    ) -> dict[str, object]:
        reports = await service.get_reports(submission_id, principal)
        return {"reports": [report.as_dict() for report in reports]}

    @app.post("/jobs/{job_id}/cancel")
    async def cancel_job(
        job_id: str, principal: Principal = Depends(require_principal)
    ) -> JSONResponse:
        job = await service.cancel(job_id, principal)
        return JSONResponse(status_code=202, content={"job": job.as_dict()})

    return app
