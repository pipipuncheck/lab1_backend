"""Композиционный корень ЛР 3 без глобального изменяемого состояния."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI
from lab1.analyzers import LengthAnalyzer, TemplateAnalyzer
from lab1.models import Assignment

from lab3.adapters import Lab1AnalyzerAdapter
from lab3.api import create_app
from lab3.auth import AuthAdapter, auth_from_env
from lab3.executor import JobExecutor
from lab3.models import AnalyzerAdapter
from lab3.persistence import SqlJobStore, make_session_factory
from lab3.service import AnalysisJobService

DEFAULT_DSN = "postgresql+psycopg://lab3:lab3@127.0.0.1:55432/lab3"


@dataclass(frozen=True)
class Lab3App:
    service: AnalysisJobService
    http_app: FastAPI
    store: SqlJobStore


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


def build_app(
    dsn: str | None = None,
    auth: AuthAdapter | None = None,
    *,
    concurrency_limit: int = 3,
    queue_limit: int = 8,
    timeout_seconds: float = 5.0,
    recover_on_startup: bool = True,
    assignments_path: str | Path = "data/assignments.json",
) -> Lab3App:
    store = SqlJobStore(make_session_factory(dsn or os.getenv("LAB3_DATABASE_URL", DEFAULT_DSN)))
    analyzers: dict[str, AnalyzerAdapter] = {
        "length": Lab1AnalyzerAdapter(LengthAnalyzer()),
        "template": Lab1AnalyzerAdapter(TemplateAnalyzer()),
    }
    service = AnalysisJobService(
        store=store,
        executor=JobExecutor(
            analyzers,
            concurrency_limit=concurrency_limit,
            queue_limit=queue_limit,
            timeout_seconds=timeout_seconds,
        ),
        analyzers=analyzers,
        assignments=load_assignments(assignments_path),
    )
    service.executor.set_callbacks(service.on_start, service.on_complete)
    http_app = create_app(
        service, auth or auth_from_env(), recover_on_startup=recover_on_startup
    )
    return Lab3App(service=service, http_app=http_app, store=store)
