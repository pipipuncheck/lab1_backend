"""Композиционный корень ЛР 4 без глобального изменяемого состояния."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from lab1.analyzers import LengthAnalyzer, TemplateAnalyzer
from lab1.models import Assignment

from lab3.adapters import Lab1AnalyzerAdapter
from lab3.auth import AuthAdapter, auth_from_env
from lab3.executor import JobExecutor
from lab3.models import AnalyzerAdapter
from lab3.persistence import make_session_factory

from lab4.api import create_app
from lab4.logging import StructuredLogger, configure_logging
from lab4.persistence import Lab4SqlStore
from lab4.retry import RetryPolicy, policy_from_env
from lab4.service import Lab4Service

DEFAULT_DSN = "postgresql+psycopg://lab3:lab3@127.0.0.1:55432/lab3"


@dataclass(frozen=True)
class Lab4App:
    service: Lab4Service
    http_app: FastAPI
    store: Lab4SqlStore


def load_assignments(path: str | Path = "data/assignments.json") -> dict[str, Assignment]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        key: Assignment(
            assignment_id=key,
            requirements=tuple(value.get("requirements", ())),
            allowed_templates=tuple(value.get("allowed_templates", ())),
        )
        for key, value in data.items()
    }


def build_service(
    store: Any,
    analyzers: dict[str, AnalyzerAdapter],
    *,
    assignments: dict[str, Assignment] | None = None,
    concurrency_limit: int = 3,
    queue_limit: int = 8,
    timeout_seconds: float = 5.0,
    retry_policy: RetryPolicy | None = None,
    logger: StructuredLogger | None = None,
    executor: JobExecutor | None = None,
    sleep: Any = None,
) -> Lab4Service:
    """Собрать сервис из готовых зависимостей (используется и тестами)."""
    policy = retry_policy or RetryPolicy()
    executor = executor or JobExecutor(
        analyzers,
        concurrency_limit=concurrency_limit,
        queue_limit=queue_limit,
        timeout_seconds=timeout_seconds,
        retry_policy=policy,
        **({"sleep": sleep} if sleep is not None else {}),
    )
    service = Lab4Service(
        store=store,
        executor=executor,
        analyzers=analyzers,
        assignments=assignments or {},
        retry_policy=policy,
        logger=logger or StructuredLogger(),
    )
    service.wire_callbacks()
    return service


def build_app(
    dsn: str | None = None,
    auth: AuthAdapter | None = None,
    *,
    concurrency_limit: int = 3,
    queue_limit: int = 8,
    timeout_seconds: float = 5.0,
    recover_on_startup: bool = True,
    recovery_mode: str | None = None,
    assignments_path: str | Path = "data/assignments.json",
    retry_policy: RetryPolicy | None = None,
) -> Lab4App:
    configure_logging()
    store = Lab4SqlStore(
        make_session_factory(
            dsn or os.getenv("LAB3_DATABASE_URL", DEFAULT_DSN),
            connect_timeout=float(os.getenv("LAB4_DB_CONNECT_TIMEOUT", "3")),
        )
    )
    analyzers: dict[str, AnalyzerAdapter] = {
        "length": Lab1AnalyzerAdapter(LengthAnalyzer()),
        "template": Lab1AnalyzerAdapter(TemplateAnalyzer()),
    }
    service = build_service(
        store,
        analyzers,
        assignments=load_assignments(assignments_path),
        concurrency_limit=concurrency_limit,
        queue_limit=queue_limit,
        timeout_seconds=timeout_seconds,
        retry_policy=retry_policy or policy_from_env(),
    )
    http_app = create_app(
        service,
        auth or auth_from_env(),
        recover_on_startup=recover_on_startup,
        recovery_mode=recovery_mode or os.getenv("LAB4_RECOVERY_MODE", "requeue"),
    )
    return Lab4App(service=service, http_app=http_app, store=store)
